"""
Milestone 5 tools for the specialised agents (docs/AGENTS.md). Same
contract as handlers.py: real models only, ToolFailure instead of a pretend
success, scope enforced by the trusted ExecutionContext.

* record_qualification      - sales: what the customer said about budget, timing, needs
* record_support_issue      - support: the customer's problem, for the team to resolve
* create_reservation_request - restaurants: a table request, checked against the
                               restaurant's own opening hours and reservation policy;
                               never a confirmed booking
* get_business_summary, list_leads_needing_attention, list_pending_approvals,
  list_unanswered_questions - read-only insight queries for staff-facing agents.
  Fixed, parameterised queries over this business only: no free-form querying.
"""
from datetime import timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_time

from .. import roles
from ..knowledge.entries import DAY_NAMES, DAYS
from ..models import URGENCY_RANK, CapturedLead, KnowledgeEntry, LeadNote, ToolExecution
from .handlers import LEAD_ID, ToolFailure, _lead, _lead_data, _only_what_the_customer_gave, _person
from .registry import ToolSpec, register

MAX_LIST = 25


def _merge_details(lead, key, values):
    details = dict(lead.details or {})
    current = dict(details.get(key) or {})
    current.update(values)
    details[key] = current
    lead.details = details


# ── Sales ────────────────────────────────────────────────────────────────

from .qualification_fields import CATALOGUE as QUALIFICATION_CATALOGUE  # noqa: E402

QUALIFICATION_FIELDS = tuple(QUALIFICATION_CATALOGUE)
RULES_SOURCE = 'rules'   # ExecutionContext.model of the code safety net (chatbot._qualification_safety_net)


def record_qualification(context, args):
    from ..agents import qualification
    values = {k: args[k] for k in QUALIFICATION_FIELDS if k in args and args[k] not in ('', None)}
    if not values:
        raise ToolFailure('nothing_to_record', 'Give at least one detail the customer stated.')
    lead = _lead(context, args, create=context.conversation is not None)
    by_rules = context.model == RULES_SOURCE
    current = dict((lead.details or {}).get('qualification') or {})
    if by_rules:
        # The safety net only fills gaps: it never overwrites what the agent recorded.
        values = {k: v for k, v in values.items() if not current.get(k)}
        if not values:
            raise ToolFailure('nothing_to_record', 'Those details were already recorded.')
    sources = dict(current.get('_sources') or {})
    sources.update({k: 'message_rules' if by_rules else 'agent' for k in values})
    _merge_details(lead, 'qualification', {**values, '_sources': sources, 'updated_at': timezone.now().isoformat()})
    profile = qualification.profile_for(context.business)
    details = dict(lead.details)
    details['qualification_score'] = qualification.score(lead, profile)
    lead.details = details
    fields = ['details']
    if 'requirements' in values and not lead.interest:
        lead.interest = values['requirements'][:200]
        fields.append('interest')
    lead.save(update_fields=fields + ['updated_at'])
    summary = '; '.join(f"{k.replace('_', ' ')}: {v}" for k, v in values.items())
    origin = 'Qualification (picked up from the customer\'s message by rules)' if by_rules else 'Qualification'
    LeadNote.objects.create(business=context.business, lead=lead, author=context.user, kind='QUALIFICATION',
                            text=f'{origin}: {summary}'[:2000], execution_id=context._lead_cache.get('execution_id'))
    scored = details['qualification_score']
    return {'summary': f"Recorded what the customer is looking for (completeness {scored['score']}/100).",
            'data': {'lead_id': lead.pk, 'qualification': {k: v for k, v in lead.details['qualification'].items()
                                                           if not k.startswith('_')},
                     'completeness': {k: scored[k] for k in ('score', 'band', 'missing', 'next_step', 'note')}},
            'lead': lead}


# ── Support ──────────────────────────────────────────────────────────────

ESCALATION_REASONS = ('safety', 'financial', 'human_request', 'repeated_dissatisfaction', 'unresolved', 'complaint',
                      'no_verified_answer', 'urgent')


def record_support_issue(context, args):
    """Support history lives on the enquiry (CapturedLead.details
    ['support_issues']) and the team's to-do is the lead's FollowUp - no
    separate ticket system. Each issue records category, severity, the
    conversation, customer, team (department/location), its follow-up and,
    when a person must take over, the escalation reason."""
    lead = _lead(context, args, create=context.conversation is not None)
    severity = args.get('severity', 'MEDIUM')
    reason = args.get('escalation_reason') or ''
    lead.refresh_from_db(fields=['customer', 'department', 'business_location'])
    recent = [i for i in (lead.details or {}).get('support_issues') or []
              if i.get('issue') == args['issue'] and i.get('status') != 'RESOLVED']
    if recent:
        # The same problem again (e.g. the agent and the escalation policy both
        # recorded it): update the existing issue instead of adding a duplicate.
        issue = recent[-1]
        if reason and not issue.get('escalation_reason'):
            issue.update(status='ESCALATED', escalation_reason=reason)
        duplicate = True
    else:
        issue = {'issue': args['issue'], 'category': args.get('category', 'OTHER'), 'severity': severity,
                 'reported_at': timezone.now().isoformat(), 'status': 'ESCALATED' if reason else 'OPEN',
                 'escalation_reason': reason, 'conversation_id': lead.conversation_id,
                 'customer_id': lead.customer_id, 'department_id': lead.department_id,
                 'location_id': lead.business_location_id,
                 'recorded_by': 'rules' if context.model == RULES_SOURCE else (context.agent or context.actor.lower())}
        duplicate = False
    details = dict(lead.details or {})
    issues = [i for i in (details.get('support_issues') or []) if i is not issue]
    details['support_issues'] = (issues + [issue])[-10:]
    lead.details = details
    lead.recommended_action = f"Resolve: {args['issue']}"[:200]
    fields = ['details', 'recommended_action']
    if severity == 'HIGH' and URGENCY_RANK[lead.urgency] < URGENCY_RANK['HIGH']:
        lead.urgency = 'HIGH'
        fields.append('urgency')
    # Phase 2: the team's to-do is a FollowUp (it also sets lead.follow_up_at).
    from ..crm import followups
    from ..models import FollowUp
    followups.ensure_for_lead(lead, lead.recommended_action, user=context.user, source='AI', kind='TASK')
    issue['follow_up_id'] = (FollowUp.objects.filter(lead=lead, status='OPEN').order_by('-created_at')
                             .values_list('pk', flat=True).first())
    lead.save(update_fields=fields + ['updated_at'])
    if not duplicate:
        LeadNote.objects.create(business=context.business, lead=lead, author=context.user, kind='SUPPORT_ISSUE',
                                text=(f"Support issue ({issue['category'].lower()}, {severity.lower()}"
                                      f"{', escalated: ' + reason.replace('_', ' ') if reason else ''}): "
                                      f"{args['issue']}")[:2000],
                                execution_id=context._lead_cache.get('execution_id'))
    return {'summary': 'Recorded the problem for the team to resolve.' if not duplicate else
            'That problem was already recorded; it is up to date.',
            'data': {'lead_id': lead.pk, 'category': issue['category'], 'severity': issue['severity'],
                     'status': issue['status'], 'escalation_reason': issue.get('escalation_reason', '')}, 'lead': lead}


def support_history(leads):
    """Support issues across enquiries, newest first, with the resolution
    status the team's follow-up shows (done = resolved)."""
    from ..models import FollowUp
    rows = []
    for lead in leads:
        for issue in (lead.details or {}).get('support_issues') or []:
            rows.append({**issue, 'lead_id': lead.pk})
    ids = {r['follow_up_id'] for r in rows if r.get('follow_up_id')}
    done = dict(FollowUp.objects.filter(pk__in=ids).values_list('pk', 'status'))
    for r in rows:
        r.setdefault('status', 'OPEN')
        if done.get(r.get('follow_up_id')) == 'DONE' and r['status'] != 'RESOLVED':
            r['status'] = 'RESOLVED'
    return sorted(rows, key=lambda r: r.get('reported_at', ''), reverse=True)


# ── Restaurants ──────────────────────────────────────────────────────────

def _business_today(business):
    try:
        zone = ZoneInfo((business.profile or {}).get('timezone') or 'UTC')
    except (ZoneInfoNotFoundError, ValueError):
        zone = ZoneInfo('UTC')
    return timezone.now().astimezone(zone).date()


def _opening_hours(business):
    """{'mon': [{'open','close'}], ...} from the business's verified (else any) hours entry, or None."""
    entries = KnowledgeEntry.objects.filter(business=business, kind='HOURS').select_related('source')
    entry = next((e for e in entries if e.source.verified_at), None) or entries.first()
    return (entry.data or {}).get('days') if entry else None


def _clock(value):
    return value.strftime('%H:%M')


def create_reservation_request(context, args):
    """Records a table request for the restaurant to confirm. Checks what can
    be checked (date not past, the restaurant's own opening hours and
    reservation policy); LeadGenius has no table inventory, so it is never
    a booking."""
    profile = context.business.profile or {}
    if profile.get('takes_reservations') is False:
        raise ToolFailure('no_reservations', 'This restaurant does not take reservations.')
    day = parse_date(args['date'])
    at = parse_time(args['time'])
    today = _business_today(context.business)
    if day < today:
        raise ToolFailure('in_the_past', 'That date has already passed.')
    if day > today + timedelta(days=365):
        raise ToolFailure('too_far_ahead', 'Requests can be made up to a year ahead.')
    max_party = profile.get('max_party_size')
    if isinstance(max_party, int) and args['party_size'] > max_party:
        raise ToolFailure('party_too_large', f'Groups larger than {max_party} need to be arranged with the team directly.')
    hours = _opening_hours(context.business)
    day_key = DAYS[day.weekday()]
    if hours is not None and day_key in hours:
        periods = hours[day_key]
        if not periods:
            raise ToolFailure('closed', f'The restaurant is closed on {DAY_NAMES[day_key]}s.')
        hhmm = _clock(at)
        if not any(p['open'] <= hhmm < p['close'] for p in periods):
            opening = ', '.join(f"{p['open']}-{p['close']}" for p in periods)
            raise ToolFailure('outside_hours', f'That time is outside opening hours on {DAY_NAMES[day_key]} ({opening}).')
    _, dropped = _only_what_the_customer_gave(context, args)
    if 'phone' in dropped:
        raise ToolFailure('phone_not_given', 'Ask the customer for their phone number first; only use a number they '
                                             'typed in this chat.')
    lead = _lead(context, args, create=True)
    fields = []
    for key in ('name', 'phone'):
        if not getattr(lead, key):
            setattr(lead, key, args[key])
            fields.append(key)
    when = f"{day.strftime('%a %d %b %Y')} at {_clock(at)}"
    request = {'date': day.isoformat(), 'time': _clock(at), 'party_size': args['party_size'],
               'special_requests': args.get('special_requests', ''), 'occasion': args.get('occasion', ''),
               'status': 'REQUESTED', 'confirmed': False, 'requested_at': timezone.now().isoformat()}
    _merge_details(lead, 'reservation', request)
    lead.action_intent = 'REQUEST_RESERVATION'
    lead.preferred_time = f"{when}, party of {args['party_size']}"[:150]
    lead.recommended_action = f"Confirm or decline table for {args['party_size']} on {when}"[:200]
    fields += ['details', 'action_intent', 'preferred_time', 'recommended_action']
    lead.save(update_fields=fields + ['updated_at'])
    # Phase 2: the team's to-do is a FollowUp (it also sets lead.follow_up_at).
    from ..crm import followups
    followups.ensure_for_lead(lead, lead.recommended_action, user=context.user, source='AI', kind='APPOINTMENT')
    extra = ' — '.join(filter(None, [args.get('occasion', ''), args.get('special_requests', '')]))
    LeadNote.objects.create(business=context.business, lead=lead, author=context.user,
                            text=f"Table request (not confirmed): {args['party_size']} guests, {when}"
                                 f"{' — ' + extra if extra else ''}. Contact: {args['name']}, {args['phone']}"[:2000],
                            execution_id=context._lead_cache.get('execution_id'))
    # Phase 5: the same request in the customer request queue (status REQUESTED;
    # only a person can accept it).
    from ..experience import requests as customer_requests
    customer_requests.record_from_ai(lead, 'BOOKING', preferred_date=day, preferred_time=_clock(at),
                                     party_size=args['party_size'], note=extra)
    from .. import tasks
    conversation_id = context.conversation.pk
    transaction.on_commit(lambda: tasks.enqueue(
        tasks.send_priority_push_notification, context.business.pk, conversation_id, 'MEDIUM',
        f"Table request: {args['party_size']} guests, {when}. Please confirm with the customer."))
    return {'summary': 'Table request passed to the restaurant. It is not confirmed until they reply.',
            'data': {'lead_id': lead.pk, 'date': request['date'], 'time': request['time'],
                     'party_size': args['party_size'], 'confirmed': False}, 'lead': lead}


# ── Insights (staff-facing, read-only) ───────────────────────────────────

def report_meta(context, since=None, until=None, filters=None, source='', limitations=''):
    """Phase 3: what a reported figure covers, so the assistant (and the
    person reading it) can say where a number came from: the period, the
    filters, whose view it is, when it was read, and known limitations."""
    now = timezone.now()
    scope = context.scope
    if scope.unrestricted:
        seen = 'the whole business'
    else:
        from ..models import BusinessLocation, Department
        parts = []
        if scope.location_ids is not None:
            names = BusinessLocation.objects.filter(pk__in=scope.location_ids).values_list('name', flat=True)
            parts.append('locations: ' + (', '.join(sorted(names)) or 'none'))
        if scope.department_ids is not None:
            names = Department.objects.filter(pk__in=scope.department_ids).values_list('name', flat=True)
            parts.append('departments: ' + (', '.join(sorted(names)) or 'none'))
        seen = 'only what you can see (' + '; '.join(parts) + ', plus records without one)'
    return {'period': {'from': since.isoformat() if since else None, 'to': (until or now).isoformat()},
            'filters': filters or {}, 'scope': seen, 'as_of': now.isoformat(), 'source': source,
            'limitations': limitations}


def get_day_summary(context, args):
    """One calendar day in the business's own timezone ("yesterday")."""
    from django.utils.dateparse import parse_date as _parse_date

    from ..crm.followups import business_zone, day_bounds
    from ..models import ChatConversation, Deal, FollowUp
    day = (args.get('day') or 'yesterday').strip().lower()
    today_start, _ = day_bounds(context.business)
    if day == 'today':
        start = today_start
    elif day == 'yesterday':
        start = today_start - timedelta(days=1)
    else:
        parsed = _parse_date(day)
        if parsed is None:
            raise ToolFailure('bad_day', 'Give "today", "yesterday" or a date like 2026-12-03.')
        from datetime import datetime, time
        start = datetime.combine(parsed, time.min, tzinfo=business_zone(context.business))
        if start > today_start:
            raise ToolFailure('future_day', 'That day has not happened yet.')
    end = start + timedelta(days=1)
    records = context.scope.records_q()
    window = {'created_at__gte': start, 'created_at__lt': end}
    conversations = ChatConversation.objects.filter(records, business=context.business, **window)
    leads = CapturedLead.objects.filter(records, business=context.business, **window)
    deals_won = Deal.objects.filter(records, business=context.business, status='WON', closed_at__gte=start,
                                    closed_at__lt=end)
    data = {
        'day': start.date().isoformat(),
        'conversations_started': conversations.count(),
        'conversations_handed_to_team': conversations.filter(status='ESCALATED').count()
        + conversations.filter(status='CLOSED', agent_handovers__to_agent='human').distinct().count(),
        'enquiries_captured': leads.count(),
        'table_requests': leads.filter(action_intent='REQUEST_RESERVATION').count(),
        'appointment_requests': leads.filter(action_intent='REQUEST_APPOINTMENT').count(),
        'deals_created': Deal.objects.filter(records, business=context.business, **window).count(),
        'deals_won': deals_won.count(),
        'follow_ups_completed': FollowUp.objects.filter(records, business=context.business, status='DONE',
                                                        completed_at__gte=start, completed_at__lt=end).count(),
    }
    data['meta'] = report_meta(context, since=start, until=end, filters={'day': data['day']},
                               source='Records created or closed that day (business timezone)',
                               limitations='Counts only what was recorded in LeadGenius; deal values are not '
                                           'included here (see the sales report).' + (
                                   ' Today is not over yet.' if day == 'today' else ''))
    return {'summary': f"Activity on {data['day']}.", 'data': data, 'lead': None}


def list_conversations_needing_attention(context, args):
    """Conversations handed to the team where the customer is still waiting
    for a person: escalated, not closed, and the last message is the
    customer's. Oldest wait first."""
    from django.db.models import OuterRef, Subquery

    from ..models import ChatConversation, ChatMessage
    limit = args.get('limit', 10)
    last = ChatMessage.objects.filter(conversation=OuterRef('pk')).order_by('-created_at', '-id')
    qs = (ChatConversation.objects.filter(context.scope.records_q(), business=context.business, status='ESCALATED')
          .annotate(last_role=Subquery(last.values('role')[:1]), last_at=Subquery(last.values('created_at')[:1]),
                    last_text=Subquery(last.values('text')[:1]))
          .filter(last_role='VISITOR').order_by('last_at'))
    now = timezone.now()
    rows = [{'conversation_id': c.pk, 'waiting_since': c.last_at.isoformat() if c.last_at else None,
             'waiting_minutes': int((now - c.last_at).total_seconds() // 60) if c.last_at else None,
             'last_customer_message': (c.last_text or '')[:150],
             'assigned_to': _person(c.handled_by) if c.handled_by_id else 'Nobody yet'}
            for c in qs.select_related('handled_by')[:limit]]
    total = qs.count()
    return {'summary': f'{total} conversation{"s" if total != 1 else ""} waiting for a person.',
            'data': {'conversations': rows, 'total': total,
                     'meta': report_meta(context, source='Conversations handed to the team whose last message is '
                                         "the customer's", limitations=f'At most {limit} listed.')},
            'lead': None}


def get_business_summary(context, args):
    from ..agents import metrics
    days = args.get('days', 7)
    data = metrics.business_summary(context.business, days, scope=context.scope)
    data['meta'] = report_meta(context, since=timezone.now() - timedelta(days=days), source='Conversations, enquiries, '
                               'follow-ups and actions recorded in LeadGenius',
                               limitations='Pending approvals are counted for the whole business.')
    return {'summary': f'Activity for the last {days} days.', 'data': data, 'lead': None}


def list_leads_needing_attention(context, args):
    limit = args.get('limit', 10)
    now = timezone.now()
    open_leads = CapturedLead.objects.filter(context.scope.records_q(), business=context.business).exclude(
        status__in=('WON', 'LOST'))
    picked, rows = set(), []

    def add(queryset, reason):
        for lead in queryset.select_related('assigned_to')[:limit]:
            if lead.pk in picked or len(rows) >= limit:
                continue
            picked.add(lead.pk)
            rows.append({'lead_id': lead.pk, 'name': lead.name or lead.email or lead.phone or 'Unnamed customer',
                         'status': lead.status, 'urgency': lead.urgency, 'reason': reason,
                         'follow_up_at': lead.follow_up_at.isoformat() if lead.follow_up_at else None,
                         'next_step': lead.recommended_action, 'assigned_to': _person(lead.assigned_to)})

    add(open_leads.filter(follow_up_at__lt=now).order_by('follow_up_at'), 'Follow-up is overdue')
    add(open_leads.filter(urgency__in=('HIGH', 'CRITICAL'), assigned_to__isnull=True).order_by('-created_at'),
        'Urgent and not assigned to anyone')
    add(open_leads.filter(status='NEW', created_at__lt=now - timedelta(hours=24), follow_up_at__isnull=True)
        .order_by('created_at'), 'New for over a day with no follow-up planned')
    return {'summary': f'{len(rows)} lead{"s" if len(rows) != 1 else ""} need attention.',
            'data': {'leads': rows, 'checked_at': now.isoformat(),
                     'meta': report_meta(context, source='Open enquiries', limitations=f'At most {limit} listed.')},
            'lead': None}


def list_pending_approvals(context, args):
    if not roles.can_manage_ai(context.user, context.business):
        raise ToolFailure('not_permitted', 'Only the owner or an admin can see actions waiting for approval.')
    pending = ToolExecution.objects.filter(business=context.business, status='AWAITING_APPROVAL').order_by('created_at')
    rows = [{'tool': e.tool, 'requested_at': e.created_at.isoformat(), 'details': e.arguments} for e in pending[:MAX_LIST]]
    return {'summary': f'{pending.count()} action{"s" if pending.count() != 1 else ""} waiting for approval.',
            'data': {'count': pending.count(), 'approvals': rows}, 'lead': None}


def list_unanswered_questions(context, args):
    limit = args.get('limit', 10)
    gaps = context.business.knowledge_gaps.filter(resolved_at__isnull=True).order_by('-occurrence_count', '-last_seen_at')
    rows = [{'question': g.representative_question, 'times_asked': g.occurrence_count,
             'last_asked': g.last_seen_at.isoformat()} for g in gaps[:limit]]
    return {'summary': f'{len(rows)} question{"s" if len(rows) != 1 else ""} customers asked that the receptionist could not answer.',
            'data': {'questions': rows, 'note': 'Only questions the receptionist could not answer are tracked.'}, 'lead': None}


def list_recent_requests(context, args):
    """Table and appointment requests customers left recently - as recorded,
    with whether anyone has confirmed them (the AI never confirms)."""
    days, limit, kind = args.get('days', 7), args.get('limit', 10), args.get('kind', 'all')
    intents = {'reservation': ('REQUEST_RESERVATION',), 'appointment': ('REQUEST_APPOINTMENT',)}.get(
        kind, ('REQUEST_RESERVATION', 'REQUEST_APPOINTMENT'))
    since = timezone.now() - timedelta(days=days)
    # Phase 3 (gap G1): only requests this person may see.
    leads = (CapturedLead.objects.filter(context.scope.records_q(), business=context.business, action_intent__in=intents,
                                         created_at__gte=since).order_by('-created_at'))
    rows = []
    for lead in leads[:limit]:
        reservation = (lead.details or {}).get('reservation') or {}
        rows.append({'lead_id': lead.pk, 'name': lead.name or lead.phone or lead.email or 'Unnamed customer',
                     'type': 'table' if lead.action_intent == 'REQUEST_RESERVATION' else 'appointment',
                     'requested_for': ' '.join(filter(None, [reservation.get('date'), reservation.get('time')]))
                     or lead.preferred_time or '',
                     'party_size': reservation.get('party_size'), 'special_requests': reservation.get('special_requests', ''),
                     'confirmed': bool(reservation.get('confirmed')) if reservation else False,
                     'lead_status': lead.status, 'received_at': lead.created_at.isoformat()})
    total = leads.count()
    return {'summary': f'{total} request{"s" if total != 1 else ""} in the last {days} days.',
            'data': {'requests': rows, 'total': total,
                     'note': 'Requests are not confirmed bookings until your team confirms them with the customer.',
                     'meta': report_meta(context, since=since, filters={'kind': kind}, source='Table and appointment '
                                         'requests recorded on enquiries')},
            'lead': None}


# ── Registration ─────────────────────────────────────────────────────────

register(ToolSpec(
    'get_day_summary', 'One day\'s activity', 'Counts for one calendar day in the business\'s timezone: conversations, '
    'hand-overs, enquiries, table and appointment requests, deals created and won, follow-ups completed.', 'Insights',
    {'day': {'type': 'string', 'max_length': 10, 'description': '"today", "yesterday" (default) or YYYY-MM-DD.'}},
    (), 'LOW', get_day_summary, 'The day\'s counts with period and scope.', roles=('STAFF',), idempotency='none'))
register(ToolSpec(
    'list_conversations_needing_attention', 'Conversations waiting for a person', 'Conversations handed to the team '
    'where the customer wrote last and is still waiting, oldest first.', 'Insights',
    {'limit': {'type': 'integer', 'min': 1, 'max': MAX_LIST, 'description': 'How many (default 10).'}},
    (), 'LOW', list_conversations_needing_attention, 'Waiting conversations.', roles=('STAFF',), idempotency='none'))

_QUALIFICATION_HELP = {
    'budget': 'Budget in their words, e.g. "around 2 million UGX".', 'timeline': 'When they want it.',
    'requirements': 'What they need.', 'quantity': 'How many (guests, units...), e.g. "40 guests".',
    'decision_maker': 'Are they the one deciding?', 'purchase_intent': 'Your impression of how ready they are '
    '(kept as an impression, never as something they said).',
}
register(ToolSpec(
    'record_qualification', 'Record what the customer needs', 'Save details the customer stated about what they want '
    "to buy (the business's qualification details), to qualify a sales opportunity. Only record what they actually "
    'said. Returns a completeness score and what is still missing.', 'Sales',
    {**{k: {k2: v2 for k2, v2 in {'type': spec['type'], 'max_length': spec.get('max_length'), 'enum': spec.get('enum'),
                                  'description': _QUALIFICATION_HELP.get(k, spec['label'] + '.')}.items()
            if v2 is not None} for k, spec in QUALIFICATION_CATALOGUE.items()},
     'lead_id': LEAD_ID}, (), 'LOW', record_qualification, 'The qualification and completeness saved on the lead.'))
register(ToolSpec(
    'record_support_issue', 'Record a support issue', 'Record a problem the customer reports (an order, a product, a '
    'service) so the team can resolve it.', 'Support',
    {'issue': {'type': 'string', 'max_length': 500, 'description': 'The problem, in a sentence.'},
     'category': {'type': 'string', 'enum': ['ORDER', 'BILLING', 'PRODUCT', 'SERVICE', 'DELIVERY', 'SAFETY', 'OTHER'], 'description': 'Kind of problem.'},
     'severity': {'type': 'string', 'enum': ['LOW', 'MEDIUM', 'HIGH'], 'description': 'How serious it is for the customer.'},
     'escalation_reason': {'type': 'string', 'enum': list(ESCALATION_REASONS), 'description': 'Only if a person must '
                           'take over, why (then also hand over).'},
     'lead_id': LEAD_ID}, ('issue',), 'LOW', record_support_issue, 'The recorded issue.',
    customer_message_hint='Say the team has the details and will follow up. Do not promise a refund or a fix.'))
register(ToolSpec(
    'create_reservation_request', 'Request a table', 'Pass a table reservation request to the restaurant to confirm. '
    'Needs the customer\'s name, phone number, date, time and number of guests - ask for anything missing first. '
    'This is a request, not a booking.', 'Reservations',
    {'name': {'type': 'string', 'max_length': 150, 'description': 'Name for the booking, as they gave it.'},
     'phone': {'type': 'string', 'max_length': 30, 'format': 'phone', 'description': 'Their phone number.'},
     'date': {'type': 'string', 'format': 'date', 'max_length': 10, 'description': 'Date, YYYY-MM-DD.'},
     'time': {'type': 'string', 'format': 'time', 'max_length': 5, 'description': 'Time, 24-hour HH:MM.'},
     'party_size': {'type': 'integer', 'min': 1, 'max': 200, 'description': 'Number of guests.'},
     'occasion': {'type': 'string', 'max_length': 100, 'description': 'e.g. birthday dinner, if mentioned.'},
     'special_requests': {'type': 'string', 'max_length': 300, 'description': 'Seating, dietary needs, etc.'}},
    ('name', 'phone', 'date', 'time', 'party_size'), 'LOW', create_reservation_request,
    'Request details; confirmed is always false.', needs_conversation=True, industries=('restaurant',),
    customer_message_hint='Say the request was passed to the restaurant, who will confirm. Never say the table is '
                          'booked, reserved or confirmed. If it failed, explain why in plain words.'))

_DAYS = {'type': 'integer', 'min': 1, 'max': 90, 'description': 'How many days back to look (default 7).'}
_LIMIT = {'type': 'integer', 'min': 1, 'max': MAX_LIST, 'description': 'How many to list (default 10).'}
register(ToolSpec(
    'get_business_summary', 'Business activity summary', 'Counts from this business\'s real records for a period: '
    'conversations, leads by stage, escalations, conversations resolved by AI, pending approvals, overdue follow-ups.',
    'Insights', {'days': _DAYS}, (), 'LOW', get_business_summary, 'Counts for the period.', roles=('STAFF',),
    idempotency='none'))
register(ToolSpec(
    'list_leads_needing_attention', 'Leads needing attention', 'Open leads with overdue follow-ups, urgent unassigned '
    'leads, and new leads with no follow-up planned.', 'Insights', {'limit': _LIMIT}, (), 'LOW',
    list_leads_needing_attention, 'Leads and why each needs attention.', roles=('STAFF',), idempotency='none'))
register(ToolSpec(
    'list_pending_approvals', 'Actions waiting for approval', 'AI actions waiting for an owner or admin to approve.',
    'Insights', {}, (), 'LOW', list_pending_approvals, 'Pending actions.', roles=('STAFF',), idempotency='none'))
register(ToolSpec(
    'list_unanswered_questions', 'Questions the receptionist could not answer', 'The questions customers asked most '
    'often that the receptionist could not answer from the business\'s information.', 'Insights', {'limit': _LIMIT},
    (), 'LOW', list_unanswered_questions, 'Questions with how often they were asked.', roles=('STAFF',),
    idempotency='none'))
register(ToolSpec(
    'list_recent_requests', 'Recent table and appointment requests', 'Table reservation and appointment requests '
    'customers left recently, with the requested date, time and group size, and whether they are confirmed.',
    'Insights', {'kind': {'type': 'string', 'enum': ('all', 'reservation', 'appointment'),
                          'description': 'Which requests to list.'},
                 'days': _DAYS,
                 'limit': _LIMIT},
    (), 'LOW', list_recent_requests, 'Requests with their details and confirmation state.', roles=('STAFF',),
    idempotency='none'))
