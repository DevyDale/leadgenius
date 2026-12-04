"""
Phase 2 CRM tools (docs/CRM.md). Same contract as handlers.py: real records
only, ToolFailure instead of a pretend success, the business and the acting
person's scope taken from the trusted ExecutionContext.

Read-only (staff):  get_sales_summary, list_deals, get_deal, list_follow_ups
Customer-facing:    get_qualification_gaps (the current chat's lead only)
Actions (staff, approval by default): create_deal_from_lead, move_deal_stage

None of these return customer memory, consent evidence or internal customer
notes: customer profiles reach the AI only through the Phase 3 tools.
"""
from datetime import timedelta

from django.db.models import Max
from django.utils import timezone

from ..crm import CrmError, deals as crm_deals, followups, reports
from ..models import Deal
from ..platform import entitlements
from .agent_tools import QUALIFICATION_FIELDS
from .handlers import LEAD_ID, ToolFailure, _lead
from .registry import ToolSpec, register

MAX_LIST = 25


def _need(context, capability):
    ev = entitlements.Evaluator(context.business)
    if not (ev.allowed(capability) and ev.active(capability)):
        raise ToolFailure('not_available', 'This business\'s plan does not include that.')


def _failure(e):
    return ToolFailure(e.code, e.message)


def _deal_row(d):
    return {'deal_id': d.pk, 'title': d.title, 'status': d.status, 'stage': d.stage.name,
            'customer': (d.customer.display_name or f'Customer {d.customer_id}') if d.customer_id else '',
            'estimated_value': str(d.estimated_value) if d.estimated_value is not None else None,
            'currency': d.currency, 'probability': crm_deals.effective_probability(d),
            'expected_close_date': d.expected_close_date.isoformat() if d.expected_close_date else None,
            'assigned_to': crm_deals._who(d.assigned_to), 'last_activity': getattr(d, 'last_activity', None) and
            d.last_activity.isoformat()}


def get_sales_summary(context, args):
    _need(context, 'sales_reports')
    days = args.get('days', 30)
    end = timezone.now().astimezone(followups.business_zone(context.business)).date()
    try:
        data = reports.sales_report(context.business, context.scope,
                                    {'start': (end - timedelta(days=days - 1)).isoformat(), 'end': end.isoformat()})
    except CrmError as e:
        raise _failure(e)
    data['follow_ups']['by_assignee'] = data['follow_ups']['by_assignee'][:10]
    data['by_location'] = data['by_location'][:10]
    return {'summary': f'Sales figures for the last {days} days.', 'data': data, 'lead': None}


def list_deals(context, args):
    _need(context, 'deal_management')
    limit, status = args.get('limit', 10), args.get('status', 'OPEN')
    qs = (Deal.objects.filter(context.scope.records_q(), business=context.business, status=status)
          .select_related('stage', 'customer', 'assigned_to').annotate(last_activity=Max('activities__created_at')))
    note = ''
    if args.get('inactive_days'):
        since = timezone.now() - timedelta(days=args['inactive_days'])
        qs = qs.filter(last_activity__lt=since)
        note = f'Open deals with no recorded activity for {args["inactive_days"]} days or more.'
    if args.get('closing_within_days') is not None:
        today = timezone.now().date()
        qs = qs.filter(expected_close_date__isnull=False,
                       expected_close_date__lte=today + timedelta(days=args['closing_within_days']))
    rows = [_deal_row(d) for d in qs.order_by('last_activity')[:limit]]
    return {'summary': f'{len(rows)} deal{"s" if len(rows) != 1 else ""}.',
            'data': {'deals': rows, 'total': qs.count(), 'note': note,
                     'values_note': 'Estimated values are estimates, not revenue.'}, 'lead': None}


def get_deal(context, args):
    _need(context, 'deal_management')
    deal = (Deal.objects.filter(context.scope.records_q(), business=context.business, pk=args['deal_id'])
            .select_related('stage', 'pipeline', 'customer', 'assigned_to', 'lost_reason').first())
    if deal is None:
        raise ToolFailure('not_found', 'That deal does not exist or you cannot see it.')
    data = crm_deals.deal_dict(deal)
    data['description'] = deal.description
    data['recent_activity'] = [{'what': a.get_kind_display(), 'at': a.created_at.isoformat(),
                                'from_stage': a.from_stage.name if a.from_stage_id else '',
                                'to_stage': a.to_stage.name if a.to_stage_id else ''}
                               for a in deal.activities.select_related('from_stage', 'to_stage')[:15]]
    data['open_follow_ups'] = [{'title': f.title, 'due_at': f.due_at.isoformat(), 'assigned_to': crm_deals._who(f.assigned_to)}
                               for f in deal.follow_ups.filter(status='OPEN').select_related('assigned_to')[:10]]
    data['stages'] = [s.name for s in deal.pipeline.stages.filter(is_active=True, category='OPEN')]
    return {'summary': f'Deal: {deal.title}.', 'data': data, 'lead': None}


def list_follow_ups(context, args):
    _need(context, 'follow_ups')
    params = {'view': args.get('view', 'overdue')}
    if args.get('mine'):
        params['assigned'] = 'me'
    try:
        qs = followups.queue(context.business, context.scope, context.user, params)
    except CrmError as e:
        raise _failure(e)
    limit = args.get('limit', 10)
    rows = [{'follow_up_id': f.pk, 'title': f.title, 'kind': f.get_kind_display(), 'priority': f.priority,
             'due_at': f.due_at.isoformat(), 'assigned_to': crm_deals._who(f.assigned_to) or 'Unassigned',
             'deal': f.deal.title if f.deal_id else '', 'lead_id': f.lead_id} for f in qs[:limit]]
    counts = followups.counts(context.business, context.scope, context.user)
    return {'summary': f'{qs.count()} follow-up{"s" if qs.count() != 1 else ""} ({params["view"]}).',
            'data': {'follow_ups': rows, 'counts': counts}, 'lead': None}


def get_qualification_gaps(context, args):
    """What the sales conversation has not established yet - from what was
    actually recorded, under this business's qualification profile, so the
    agent asks instead of assuming."""
    from ..agents import qualification
    lead = _lead(context, args)
    profile = qualification.profile_for(context.business)
    known = (lead.details or {}).get('qualification') or {}
    scored = qualification.score(lead, profile)
    contact_missing = [k for k in ('name', 'phone', 'email') if not getattr(lead, k)]
    return {'summary': 'Qualification details still missing.' if scored['missing'] else 'Qualification looks complete.',
            'data': {'lead_id': lead.pk, 'known': {k: v for k, v in known.items() if k in QUALIFICATION_FIELDS},
                     'missing': [m['id'] for m in scored['missing']], 'ask_next': scored['missing'][:1],
                     'contact_details_missing': contact_missing,
                     'completeness': {k: scored[k] for k in ('score', 'band', 'next_step', 'note')}},
            'lead': lead}


def create_deal_from_lead(context, args):
    _need(context, 'deal_management')
    if context.user is None:
        raise ToolFailure('not_permitted', 'Only a team member can turn a lead into a deal.')
    data = {k: args[k] for k in ('title', 'estimated_value') if args.get(k) not in (None, '')}
    try:
        deal = crm_deals.convert_lead(context.business, context.user, context.scope, args['lead_id'], data)
    except CrmError as e:
        raise _failure(e)
    return {'summary': f'Deal created: {deal.title} ({deal.stage.name}).',
            'data': {'deal_id': deal.pk, 'title': deal.title, 'stage': deal.stage.name}, 'lead': None}


def move_deal_stage(context, args):
    _need(context, 'deal_management')
    if context.user is None:
        raise ToolFailure('not_permitted', 'Only a team member can move a deal.')
    deal = Deal.objects.filter(context.scope.records_q(), business=context.business, pk=args['deal_id']).first()
    if deal is None:
        raise ToolFailure('not_found', 'That deal does not exist or you cannot see it.')
    stage = deal.pipeline.stages.filter(name__iexact=args['stage'].strip(), is_active=True).first()
    if stage is None:
        raise ToolFailure('unknown_stage', 'That stage is not in this deal\'s pipeline.')
    try:
        deal = crm_deals.move_stage(deal, context.user, stage.pk)
    except CrmError as e:
        raise _failure(e)
    return {'summary': f'Moved "{deal.title}" to {deal.stage.name}.',
            'data': {'deal_id': deal.pk, 'stage': deal.stage.name}, 'lead': None}


_LIMIT = {'type': 'integer', 'min': 1, 'max': MAX_LIST, 'description': 'How many to list (default 10).'}
_DEAL_ID = {'type': 'integer', 'min': 1, 'max': 2**31, 'description': 'Deal id.'}

register(ToolSpec(
    'get_sales_summary', 'Sales summary', 'Sales figures from this business\'s records for a period: new and '
    'qualified leads, active, won and lost deals, win rate, estimated and weighted pipeline value, won value, why '
    'deals were lost, follow-up completion, overdue follow-ups by person, qualified leads by location. Estimated '
    'values are not revenue; verified revenue is not available.', 'Sales',
    {'days': {'type': 'integer', 'min': 1, 'max': 366, 'description': 'How many days back (default 30).'}}, (), 'LOW',
    get_sales_summary, 'Sales metrics with definitions.', roles=('STAFF',), idempotency='none'))
register(ToolSpec(
    'list_deals', 'List deals', 'Deals you can see: open, won or lost; optionally only open deals with no activity '
    'for some days (neglected), or closing soon.', 'Sales',
    {'status': {'type': 'string', 'enum': ['OPEN', 'WON', 'LOST'], 'description': 'Which deals (default OPEN).'},
     'inactive_days': {'type': 'integer', 'min': 1, 'max': 365, 'description': 'Only deals idle this many days.'},
     'closing_within_days': {'type': 'integer', 'min': 0, 'max': 365, 'description': 'Expected to close within.'},
     'limit': _LIMIT}, (), 'LOW', list_deals, 'Deals with stage, value and owner.', roles=('STAFF',),
    idempotency='none'))
register(ToolSpec(
    'get_deal', 'Look up a deal', 'One deal: stage, value, owner, recent activity, open follow-ups and the stages it '
    'can move to.', 'Sales', {'deal_id': _DEAL_ID}, ('deal_id',), 'LOW', get_deal, 'The deal.', roles=('STAFF',),
    idempotency='none'))
register(ToolSpec(
    'list_follow_ups', 'List follow-ups', 'Follow-ups you can see: overdue, due today, upcoming or open; optionally '
    'only yours. Includes counts.', 'Follow-ups',
    {'view': {'type': 'string', 'enum': ['overdue', 'today', 'upcoming', 'open'], 'description': 'Which (default overdue).'},
     'mine': {'type': 'boolean', 'description': 'Only follow-ups assigned to me.'}, 'limit': _LIMIT}, (), 'LOW',
    list_follow_ups, 'Follow-ups and counts.', roles=('STAFF',), idempotency='none'))
register(ToolSpec(
    'get_qualification_gaps', 'What is still unknown', 'Which qualification details (budget, timing, needs, '
    'preferences, decision maker, purchase intent) and contact details have not been recorded yet for this lead.',
    'Sales', {'lead_id': LEAD_ID}, (), 'LOW', get_qualification_gaps, 'Known and missing details.',
    idempotency='none'))
register(ToolSpec(
    'create_deal_from_lead', 'Turn a lead into a deal', 'Create a sales deal from a lead, linked to its customer '
    'profile, in the default pipeline. A lead can only be converted once.', 'Sales',
    {'lead_id': {**LEAD_ID, 'description': 'The lead to convert.'},
     'title': {'type': 'string', 'max_length': 150, 'description': 'Deal title (optional).'},
     'estimated_value': {'type': 'string', 'max_length': 20, 'description': 'Estimated value, digits only (optional).'}},
    ('lead_id',), 'MEDIUM', create_deal_from_lead, 'The new deal.', roles=('STAFF',), default_approval=True))
register(ToolSpec(
    'move_deal_stage', 'Move a deal to another stage', 'Move an open deal to another in-progress stage of its '
    'pipeline. Cannot mark a deal won or lost.', 'Sales',
    {'deal_id': _DEAL_ID, 'stage': {'type': 'string', 'max_length': 60, 'description': 'Stage name.'}},
    ('deal_id', 'stage'), 'MEDIUM', move_deal_stage, 'The deal\'s new stage.', roles=('STAFF',), default_approval=True))
