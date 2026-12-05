"""
The unified inbox (docs/OMNICHANNEL.md §3): one list of conversations from
every channel, filtered on the server and always inside the person's
location/department scope (platform/access.py).
"""
from datetime import datetime, time, timedelta

from django.db.models import Case, CharField, F, IntegerField, Max, OuterRef, Q, Subquery, When
from django.utils import timezone
from django.utils.dateparse import parse_date

from ..models import (CHANNEL_TYPE_CHOICES, URGENCY_RANK, AgentActivity, AgentHandover, CapturedLead, ChatConversation,
                      ChatMessage, ConversationRead, Deal, FollowUp)
from . import policy, registry

CHANNEL_TYPES = [c for c, _ in CHANNEL_TYPE_CHOICES]
STATUSES = ('ACTIVE', 'ESCALATED', 'CLOSED')
PRIORITIES = [p for p, _ in ChatConversation.PRIORITY_CHOICES]
PAGE = 50


class FilterError(ValueError):
    pass


def _int(value, name):
    try:
        return int(value)
    except (TypeError, ValueError):
        raise FilterError(f'{name} must be an id.')


def _name(user):
    if user is None:
        return None
    return {'id': user.pk, 'name': user.get_full_name() or user.username}


def queryset(business, scope, user, params):
    qs = ChatConversation.objects.filter(scope.records_q(), business=business)
    channel = params.get('channel') or ''
    if channel:
        if channel.upper() in CHANNEL_TYPES:
            qs = qs.filter(channel_type=channel.upper())
        else:
            qs = qs.filter(channel_id=_int(channel, 'channel'))
    for key, field in (('location', 'business_location_id'), ('department', 'department_id')):
        if params.get(key):
            qs = qs.filter(**{field: _int(params[key], key)})
    assignee = params.get('assignee') or ''
    if assignee == 'me':
        qs = qs.filter(assigned_to=user)
    elif assignee == 'none':
        qs = qs.filter(assigned_to__isnull=True)
    elif assignee:
        qs = qs.filter(assigned_to_id=_int(assignee, 'assignee'))
    if params.get('agent'):
        qs = qs.filter(active_agent=params['agent'][:40])
    status = (params.get('status') or '').upper()
    if status == 'OPEN':
        qs = qs.exclude(status='CLOSED')
    elif status == 'WAITING':
        qs = qs.filter(status='ESCALATED', handled_by__isnull=True)
    elif status in STATUSES:
        qs = qs.filter(status=status)
    elif status:
        raise FilterError('Unknown status.')
    priority = (params.get('priority') or '').upper()
    if priority:
        if priority not in PRIORITIES:
            raise FilterError('Unknown priority.')
        qs = qs.filter(priority=priority)
    from ..crm.followups import business_zone
    zone = business_zone(business)
    for key, op in (('date_from', 'gte'), ('date_to', 'lt')):
        raw = params.get(key)
        if raw:
            day = parse_date(raw)
            if day is None:
                raise FilterError('Dates must look like 2026-12-05.')
            if key == 'date_to':
                day += timedelta(days=1)
            qs = qs.filter(**{f'updated_at__{op}': datetime.combine(day, time.min, tzinfo=zone)})
    q = (params.get('q') or '').strip()[:100]
    if q:
        qs = qs.filter(Q(contact_name__icontains=q) | Q(contact_address__icontains=q) | Q(subject__icontains=q)
                       | Q(customer__display_name__icontains=q))
    last = ChatMessage.objects.filter(conversation=OuterRef('pk')).order_by('-created_at', '-id')
    rank = Case(*[When(messages__urgency=level, then=r) for level, r in URGENCY_RANK.items()], default=0,
                output_field=IntegerField())
    qs = qs.annotate(
        last_visitor_at=Max('messages__created_at', filter=Q(messages__role='VISITOR')),
        my_read_at=Subquery(ConversationRead.objects.filter(conversation=OuterRef('pk'), user=user).values('read_at')[:1]),
        last_text=Subquery(last.values('text')[:1], output_field=CharField()),
        last_role=Subquery(last.values('role')[:1], output_field=CharField()),
        last_at=Subquery(last.values('created_at')[:1]),
        max_urgency=Max(rank),
    )
    if params.get('unread') in ('1', 'true'):
        qs = qs.filter(last_visitor_at__isnull=False).filter(Q(my_read_at__isnull=True) | Q(last_visitor_at__gt=F('my_read_at')))
    sort = params.get('sort') or 'recent'
    if sort == 'urgency':
        qs = qs.order_by('-max_urgency', '-updated_at', '-id')
    else:
        qs = qs.order_by('-updated_at', '-id')
    return qs.select_related('customer', 'channel', 'assigned_to', 'handled_by', 'business_location', 'department')


def unread(c):
    return bool(c.last_visitor_at and (c.my_read_at is None or c.last_visitor_at > c.my_read_at))


RANK_LABEL = {v: k for k, v in URGENCY_RANK.items()}


def row(c):
    return {
        'id': c.id, 'channel_type': c.channel_type,
        'channel': {'id': c.channel_id, 'name': c.channel.name} if c.channel_id else None,
        'subject': c.subject, 'contact_name': c.contact_name, 'contact_address': c.contact_address,
        'customer': {'id': c.customer_id, 'name': c.customer.display_name} if c.customer_id else None,
        'display_name': ((c.customer.display_name if c.customer_id else '') or c.contact_name or c.contact_address
                         or 'Website visitor'),
        'last_message': {'text': (c.last_text or '')[:160], 'role': c.last_role or '',
                         'at': c.last_at.isoformat() if c.last_at else None},
        'last_activity': c.updated_at.isoformat(),
        'assigned_to': _name(c.assigned_to), 'handled_by': _name(c.handled_by),
        'location': {'id': c.business_location_id, 'name': c.business_location.name} if c.business_location_id else None,
        'department': {'id': c.department_id, 'name': c.department.name} if c.department_id else None,
        'status': c.status, 'waiting': c.status == 'ESCALATED' and not c.handled_by_id,
        'priority': c.priority, 'urgency': RANK_LABEL.get(c.max_urgency or 0, 'LOW'),
        'unread': unread(c), 'active_agent': c.active_agent,
    }


def page(qs, params):
    try:
        offset = max(0, int(params.get('offset', 0)))
    except (TypeError, ValueError):
        offset = 0
    items = list(qs[offset:offset + PAGE + 1])
    return [row(c) for c in items[:PAGE]], (offset + PAGE if len(items) > PAGE else None)


# ── one conversation ─────────────────────────────────────────────────────

def _sender(m, names):
    if m.role == 'STAFF':
        return (m.sent_by.get_full_name() or m.sent_by.username) if m.sent_by_id else 'Team'
    if m.role == 'ASSISTANT':
        if (m.metadata or {}).get('auto'):
            return 'Automatic message'
        return names.get(m.agent) or 'AI'
    return (m.metadata or {}).get('name') or ''


def message_dict(m, names):
    meta = m.metadata or {}
    return {
        'id': m.id, 'role': m.role, 'text': m.text, 'created_at': m.created_at.isoformat(), 'urgency': m.urgency,
        'channel_type': m.channel_type, 'channel_id': m.channel_id, 'sender': _sender(m, names), 'agent': m.agent,
        'delivery_status': m.delivery_status, 'delivery_error': m.delivery_error,
        'status_updated_at': m.status_updated_at.isoformat() if m.status_updated_at else None,
        'subject': meta.get('subject', '') if m.channel_type == 'EMAIL' else '',
        'auto': meta.get('auto', ''), 'template': (meta.get('template') or {}).get('name', ''),
        'sender_authenticated': meta.get('sender_authenticated') if m.channel_type == 'EMAIL' and m.role == 'VISITOR' else None,
        'attachments': [{'id': a.id, 'filename': a.filename, 'content_type': a.content_type, 'size': a.size,
                         'status': a.status, 'reject_reason': a.reject_reason, 'scan_status': a.scan_status}
                        for a in m.attachment_files.all()],
    }


def reply_options(conversation):
    """What the team can send now, and why not when they cannot."""
    if conversation.channel_type == 'WEBSITE':
        return {'channel_type': 'WEBSITE', 'channel_name': 'Website chat', 'can_reply': True, 'code': '', 'message': '', 'attachments': False, 'templates': [], 'max_length': 4000,
                'window_closes_at': None}
    channel, address = policy.reply_target(conversation)
    decision = policy.check(conversation, channel, address, role='STAFF')
    adapter = registry.get(channel.provider) if channel else None
    closes = None
    if channel and adapter and adapter.reply_window_hours:
        last = policy.last_customer_message_at(conversation, channel)
        if last:
            closes = (last + timedelta(hours=adapter.reply_window_hours)).isoformat()
    templates = []
    if channel and adapter and decision.code == 'outside_window' and adapter.capabilities.get('templates'):
        templates = adapter.templates(channel)
    return {'channel_type': channel.channel_type if channel else conversation.channel_type,
            'channel_id': channel.pk if channel else None, 'channel_name': channel.name if channel else '',
            'to': address, 'can_reply': decision.ok, 'code': decision.code, 'message': decision.message,
            'attachments': bool(adapter and adapter.capabilities.get('attachments_out')), 'templates': templates,
            'max_length': adapter.max_text_length if adapter else 4000, 'window_closes_at': closes}


def detail(conversation, scope, user):
    from ..agents import registry as agent_registry
    from ..customers import access as customer_access, privacy
    from ..customers.memory import active, as_dict as memory_dict
    from ..agents.observability import turn_rows
    names = {s.id: s.name for s in agent_registry.all_agents()}
    messages = (conversation.messages.select_related('sent_by').prefetch_related('attachment_files')
                .order_by('created_at', 'id'))
    customer = conversation.customer
    customer_panel = None
    if customer is not None and customer.status != 'ERASED':
        consent = privacy.current_consent(customer)
        customer_panel = {
            'id': customer.pk, 'name': customer.display_name, 'status': customer.status,
            'contacts': [{'id': c.pk, 'kind': c.kind, 'value': c.value, 'verified': c.verified}
                         for c in customer.contacts.order_by('kind', '-is_primary', 'pk')],
            'consent': [{'channel': ch, 'purpose': pu, 'status': r.status} for (ch, pu), r in sorted(consent.items())],
            'facts': [memory_dict(m) for m in active(customer_access.memories_in_scope(customer, scope))[:10]],
            'identities': [{'channel_type': i.channel_type, 'address': i.address, 'verified': i.verified,
                            'link_method': i.link_method} for i in customer.channel_identities.all()[:10]],
        }
    lead_q = Q(conversation=conversation)
    if customer is not None:
        lead_q |= Q(customer=customer)
    leads = CapturedLead.objects.filter(scope.records_q(), lead_q, business=conversation.business).order_by('-created_at')[:10]
    deals = (Deal.objects.filter(scope.records_q(), business=conversation.business, customer=customer)
             .select_related('stage').order_by('-updated_at')[:10]) if customer is not None else []
    follow_q = Q(lead__in=[l.pk for l in leads])
    if customer is not None:
        follow_q |= Q(customer=customer)
    follow_ups = (FollowUp.objects.filter(scope.records_q(), follow_q, business=conversation.business, status='OPEN')
                  .select_related('assigned_to').order_by('due_at')[:10])
    data = {
        'id': conversation.id, 'channel_type': conversation.channel_type,
        'channel': {'id': conversation.channel_id, 'name': conversation.channel.name,
                    'status': conversation.channel.status} if conversation.channel_id else None,
        'subject': conversation.subject, 'contact_name': conversation.contact_name,
        'contact_address': conversation.contact_address, 'status': conversation.status, 'priority': conversation.priority,
        'assigned_to': _name(conversation.assigned_to), 'handled_by': _name(conversation.handled_by),
        'taken_over_at': conversation.taken_over_at.isoformat() if conversation.taken_over_at else None,
        'location': {'id': conversation.business_location_id, 'name': conversation.business_location.name}
        if conversation.business_location_id else None,
        'department': {'id': conversation.department_id, 'name': conversation.department.name}
        if conversation.department_id else None,
        'active_agent': conversation.active_agent, 'created_at': conversation.created_at.isoformat(),
        'messages': [message_dict(m, names) for m in messages],
        'notes': [{'id': n.id, 'text': n.text, 'author': _name(n.author), 'created_at': n.created_at.isoformat()}
                  for n in conversation.notes.select_related('author')],
        'history': [{'kind': e.kind, 'actor': _name(e.actor), 'assigned_to': _name(e.assigned_to), 'detail': e.detail,
                     'created_at': e.created_at.isoformat()}
                    for e in conversation.events.select_related('actor', 'assigned_to')],
        'customer': customer_panel,
        'leads': [{'id': l.pk, 'name': l.name, 'status': l.status, 'urgency': l.urgency,
                   'created_at': l.created_at.isoformat()} for l in leads],
        'deals': [{'id': d.pk, 'title': d.title, 'stage': d.stage.name, 'status': d.status,
                   'estimated_value': str(d.estimated_value) if d.estimated_value is not None else None,
                   'currency': d.currency} for d in deals],
        'follow_ups': [{'id': f.pk, 'title': f.title, 'due_at': f.due_at.isoformat(), 'priority': f.priority,
                        'assigned_to': _name(f.assigned_to)} for f in follow_ups],
        'reply': reply_options(conversation),
        'ai': None,
    }
    if scope.is_manager_role:
        data['ai'] = {
            'turns': turn_rows(AgentActivity.objects.filter(conversation=conversation).order_by('-created_at'), limit=20),
            'handovers': [{'from_agent': h.from_agent, 'to_agent': h.to_agent, 'reason': h.reason,
                           'created_at': h.created_at.isoformat()}
                          for h in AgentHandover.objects.filter(conversation=conversation).order_by('-created_at')[:20]],
        }
    return data
