"""The one follow-up system.

A follow-up can be linked to a customer, a lead and/or a deal. Its location
and department come from what it is about (deal, then lead, then customer),
so the same scope rules as leads apply. CapturedLead.follow_up_at is kept as
a mirror of the lead's earliest open follow-up, so screens and agents that
read it keep working; nothing writes that field directly any more.

Completing a follow-up never changes a deal's stage or status.
"""
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db import transaction
from django.db.models import Min
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from ..customers.access import visible_customers
from ..models import CapturedLead, Deal, FollowUp
from . import CrmError
from .deals import _who, assignee_for, department_for, location_for, log

FIELDS = {'title', 'description', 'kind', 'priority', 'due_at', 'remind_at', 'assigned_to', 'customer', 'lead', 'deal',
          'location', 'department'}


def business_zone(business):
    try:
        return ZoneInfo((business.profile or {}).get('timezone') or 'UTC')
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo('UTC')


def day_bounds(business, now=None):
    zone = business_zone(business)
    local = (now or timezone.now()).astimezone(zone)
    start = datetime.combine(local.date(), time.min, tzinfo=zone)
    return start, start + timedelta(days=1)


def _when(value, field, required=False):
    if value in (None, ''):
        if required:
            raise CrmError('Choose when it is due.', fields={field: 'Required.'})
        return None
    parsed = value if isinstance(value, datetime) else parse_datetime(str(value))
    if parsed is None:
        raise CrmError('Use a date and time like 2026-12-31T09:00.', fields={field: 'Invalid date and time.'})
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed)
    return parsed


def _choice(value, choices, field):
    if value not in dict(choices):
        raise CrmError(f'Choose a valid {field}.', fields={field: 'Invalid.'})
    return value


def visible(business, scope):
    return FollowUp.objects.filter(scope.records_q(), business=business)


def sync_lead_mirror(lead_id):
    """CapturedLead.follow_up_at := the lead's earliest open follow-up (or none)."""
    if not lead_id:
        return
    due = FollowUp.objects.filter(lead_id=lead_id, status='OPEN').aggregate(d=Min('due_at'))['d']
    CapturedLead.objects.filter(pk=lead_id).exclude(follow_up_at=due).update(follow_up_at=due)


@transaction.atomic
def create(business, user, scope, data, source='STAFF'):
    unknown = set(data) - FIELDS
    if unknown:
        raise CrmError(f'Unknown fields: {", ".join(sorted(unknown))}.')
    title = str(data.get('title') or '').strip()[:200]
    if not title:
        raise CrmError('Say what needs to be done.', fields={'title': 'Required.'})
    fu = FollowUp(business=business, title=title, description=str(data.get('description') or '')[:2000],
                  kind=_choice(data.get('kind') or 'TASK', FollowUp.KIND_CHOICES, 'kind'),
                  priority=_choice(data.get('priority') or 'MEDIUM', FollowUp.PRIORITY_CHOICES, 'priority'),
                  due_at=_when(data.get('due_at'), 'due_at', required=True),
                  remind_at=_when(data.get('remind_at'), 'remind_at'), created_by=user, source=source)
    if fu.due_at < timezone.now() - timedelta(days=1):
        raise CrmError('The due date is in the past.', fields={'due_at': 'In the past.'})
    if fu.remind_at and fu.remind_at > fu.due_at:
        raise CrmError('Set the reminder before the due time.', fields={'remind_at': 'After the due time.'})
    _link(fu, business, scope, data)
    if 'location' in data:
        fu.business_location = location_for(business, scope, data['location'])
    if 'department' in data:
        fu.department = department_for(business, scope, data['department'])
    if not scope.can_see(fu):
        raise CrmError('Place the follow-up in one of your locations or departments.',
                       fields={'location': 'Outside your access.'})
    if 'assigned_to' in data:
        fu.assigned_to = assignee_for(business, data['assigned_to'], fu)
    elif fu.deal_id and fu.deal.assigned_to_id:
        fu.assigned_to_id = fu.deal.assigned_to_id
    elif fu.lead_id and fu.lead.assigned_to_id:
        fu.assigned_to_id = fu.lead.assigned_to_id
    else:
        fu.assigned_to = user
    fu.save()
    if fu.deal_id:
        log(fu.deal, 'FOLLOW_UP_SCHEDULED', user, follow_up_id=fu.pk, title=fu.title, due_at=fu.due_at.isoformat())
    sync_lead_mirror(fu.lead_id)
    return fu


def _link(fu, business, scope, data):
    """Customer / lead / deal links, each checked against the user's scope;
    placement is inherited from the most specific record."""
    if data.get('deal') not in (None, ''):
        deal = Deal.objects.filter(scope.records_q(), pk=data['deal'], business=business).first() \
            if str(data['deal']).isdigit() else None
        if deal is None:
            raise CrmError('Choose a deal you can see.', fields={'deal': 'Not found.'})
        fu.deal = deal
    if data.get('lead') not in (None, ''):
        lead = CapturedLead.objects.filter(scope.records_q(), pk=data['lead'], business=business).first() \
            if str(data['lead']).isdigit() else None
        if lead is None:
            raise CrmError('Choose a lead you can see.', fields={'lead': 'Not found.'})
        fu.lead = lead
    if data.get('customer') not in (None, ''):
        customer = visible_customers(business, scope).filter(pk=data['customer']).first() \
            if str(data['customer']).isdigit() else None
        if customer is None:
            raise CrmError('Choose a customer you can see.', fields={'customer': 'Not found.'})
        fu.customer = customer
    if fu.deal_id and fu.lead_id is None and fu.deal.lead_id:
        fu.lead_id = fu.deal.lead_id
    if fu.customer_id is None:
        fu.customer_id = (fu.deal.customer_id if fu.deal_id else None) or (fu.lead.customer_id if fu.lead_id else None)
    source = fu.deal if fu.deal_id else fu.lead if fu.lead_id else None
    if source is not None:
        fu.business_location_id, fu.department_id = source.business_location_id, source.department_id
    elif fu.customer_id:
        fu.business_location_id = fu.customer.primary_location_id
    elif scope.location_ids:
        fu.business_location_id = sorted(scope.location_ids)[0]


@transaction.atomic
def update(fu, user, scope, data):
    fu = FollowUp.objects.select_for_update().get(pk=fu.pk)
    allowed = {'title', 'description', 'kind', 'priority', 'due_at', 'remind_at', 'assigned_to'}
    unknown = set(data) - allowed
    if unknown:
        raise CrmError(f'These cannot be changed here: {", ".join(sorted(unknown))}.')
    if fu.status != 'OPEN':
        raise CrmError('This follow-up is closed.', 'closed', 409)
    if 'title' in data:
        fu.title = str(data['title'] or '').strip()[:200]
        if not fu.title:
            raise CrmError('Say what needs to be done.', fields={'title': 'Required.'})
    if 'description' in data:
        fu.description = str(data['description'] or '')[:2000]
    if 'kind' in data:
        fu.kind = _choice(data['kind'], FollowUp.KIND_CHOICES, 'kind')
    if 'priority' in data:
        fu.priority = _choice(data['priority'], FollowUp.PRIORITY_CHOICES, 'priority')
    if 'due_at' in data:
        fu.due_at = _when(data['due_at'], 'due_at', required=True)
    if 'remind_at' in data:
        fu.remind_at = _when(data['remind_at'], 'remind_at')
    if fu.remind_at and fu.remind_at > fu.due_at:
        raise CrmError('Set the reminder before the due time.', fields={'remind_at': 'After the due time.'})
    if 'assigned_to' in data:
        fu.assigned_to = assignee_for(fu.business, data['assigned_to'], fu)
    fu.save()
    sync_lead_mirror(fu.lead_id)
    return fu


@transaction.atomic
def complete(fu, user, scope, notes='', next_follow_up=None):
    """Record completion and, optionally, schedule the next one with the same links."""
    fu = FollowUp.objects.select_for_update().get(pk=fu.pk)
    if fu.status != 'OPEN':
        raise CrmError('This follow-up is already closed.', 'closed', 409)
    fu.status, fu.completed_at, fu.completed_by = 'DONE', timezone.now(), user
    fu.completion_notes = str(notes or '').strip()[:2000]
    fu.save(update_fields=['status', 'completed_at', 'completed_by', 'completion_notes', 'updated_at'])
    if fu.deal_id:
        log(fu.deal, 'FOLLOW_UP_COMPLETED', user, follow_up_id=fu.pk, title=fu.title, notes=fu.completion_notes)
    nxt = None
    if next_follow_up:
        if not isinstance(next_follow_up, dict):
            raise CrmError('Describe the next follow-up.', fields={'next': 'Invalid.'})
        data = {k: v for k, v in next_follow_up.items() if k in ('title', 'description', 'kind', 'priority', 'due_at',
                                                                 'remind_at', 'assigned_to')}
        data.setdefault('kind', fu.kind)
        for link in ('deal', 'lead', 'customer'):
            if getattr(fu, f'{link}_id'):
                data[link] = getattr(fu, f'{link}_id')
        nxt = create(fu.business, user, scope, data)
    sync_lead_mirror(fu.lead_id)
    return fu, nxt


@transaction.atomic
def cancel(fu, user):
    fu = FollowUp.objects.select_for_update().get(pk=fu.pk)
    if fu.status != 'OPEN':
        raise CrmError('This follow-up is already closed.', 'closed', 409)
    fu.status, fu.completed_by, fu.completed_at = 'CANCELLED', user, timezone.now()
    fu.save(update_fields=['status', 'completed_by', 'completed_at', 'updated_at'])
    sync_lead_mirror(fu.lead_id)
    return fu


# ── the older lead-level follow-up date ───────────────────────────────────

@transaction.atomic
def set_lead_follow_up(lead, when, user, title=None, source='STAFF', kind='TASK'):
    """What 'set the lead's follow-up date' means now: move the lead's next
    open follow-up, or create one; clearing the date cancels the lead's open
    follow-ups. Returns the follow-up (or None)."""
    when = _when(when, 'follow_up_at') if not isinstance(when, datetime) and when is not None else when
    open_qs = FollowUp.objects.select_for_update().filter(lead=lead, status='OPEN').order_by('due_at', 'pk')
    if when is None:
        open_qs.update(status='CANCELLED', completed_by=user, completed_at=timezone.now())
        sync_lead_mirror(lead.pk)
        return None
    fu = open_qs.first()
    if fu is not None:
        fu.due_at = when
        if title:
            fu.title = title[:200]
        fu.save(update_fields=['due_at', 'title', 'updated_at'])
    else:
        fu = FollowUp.objects.create(
            business_id=lead.business_id, lead=lead, customer_id=lead.customer_id, deal=lead.deals.first(),
            title=(title or lead.recommended_action or 'Follow up with the customer')[:200], kind=kind, due_at=when,
            assigned_to_id=lead.assigned_to_id, business_location_id=lead.business_location_id,
            department_id=lead.department_id, created_by=user, source=source)
    sync_lead_mirror(lead.pk)
    return fu


def ensure_for_lead(lead, title, user=None, source='AI', kind='TASK', due=None):
    """For requests the AI records (appointment, table): make sure the team
    has an open follow-up for the lead. Leaves an existing one alone."""
    if FollowUp.objects.filter(lead=lead, status='OPEN').exists():
        return None
    return set_lead_follow_up(lead, due or timezone.now(), user, title=title, source=source, kind=kind)


# ── queue ─────────────────────────────────────────────────────────────────

VIEWS = ('overdue', 'today', 'upcoming', 'completed', 'open', 'all')


def queue(business, scope, user, params):
    qs = visible(business, scope).select_related('assigned_to', 'customer', 'deal', 'lead')
    now = timezone.now()
    start, end = day_bounds(business, now)
    view = params.get('view') or 'open'
    if view not in VIEWS:
        raise CrmError(f'View must be one of: {", ".join(VIEWS)}.', fields={'view': 'Invalid.'})
    if view == 'overdue':
        qs = qs.filter(status='OPEN', due_at__lt=now)
    elif view == 'today':
        qs = qs.filter(status='OPEN', due_at__gte=start, due_at__lt=end)
    elif view == 'upcoming':
        qs = qs.filter(status='OPEN', due_at__gte=end)
    elif view == 'completed':
        qs = qs.filter(status='DONE').order_by('-completed_at')
    elif view == 'open':
        qs = qs.filter(status='OPEN')
    who = params.get('assigned')
    if who == 'me':
        qs = qs.filter(assigned_to=user)
    elif who == 'unassigned':
        qs = qs.filter(assigned_to__isnull=True)
    elif who == 'my_departments':
        from ..models import DepartmentMembership
        depts = DepartmentMembership.objects.filter(user=user, department__business=business).values_list(
            'department_id', flat=True)
        qs = qs.filter(department_id__in=list(depts))
    elif who and str(who).isdigit():
        qs = qs.filter(assigned_to_id=int(who))
    for param, field in (('location', 'business_location_id'), ('department', 'department_id'),
                         ('customer', 'customer_id'), ('deal', 'deal_id'), ('lead', 'lead_id')):
        value = params.get(param)
        if value and str(value).isdigit():
            qs = qs.filter(**{field: int(value)})
    if params.get('priority') in dict(FollowUp.PRIORITY_CHOICES):
        qs = qs.filter(priority=params['priority'])
    for param, lookup in (('due_from', 'due_at__gte'), ('due_to', 'due_at__lt')):
        if params.get(param):
            when = parse_datetime(params[param]) or (
                datetime.combine(datetime.fromisoformat(params[param]).date(), time.min, tzinfo=business_zone(business))
                if _is_date(params[param]) else None)
            if when is None:
                raise CrmError('Use a date like 2026-12-31.', fields={param: 'Invalid.'})
            qs = qs.filter(**{lookup: when if not timezone.is_naive(when) else timezone.make_aware(when)})
    return qs


def _is_date(value):
    try:
        datetime.fromisoformat(value)
        return True
    except ValueError:
        return False


def counts(business, scope, user):
    base = visible(business, scope).filter(status='OPEN')
    now = timezone.now()
    start, end = day_bounds(business, now)
    return {'overdue': base.filter(due_at__lt=now).count(),
            'today': base.filter(due_at__gte=start, due_at__lt=end).count(),
            'upcoming': base.filter(due_at__gte=end).count(),
            'mine_open': base.filter(assigned_to=user).count(),
            'unassigned': base.filter(assigned_to__isnull=True).count()}


def follow_up_dict(f):
    now = timezone.now()
    return {
        'id': f.id, 'title': f.title, 'description': f.description, 'kind': f.kind, 'kind_label': f.get_kind_display(),
        'priority': f.priority, 'status': f.status, 'source': f.source,
        'due_at': f.due_at.isoformat(), 'remind_at': f.remind_at.isoformat() if f.remind_at else None,
        'overdue': f.status == 'OPEN' and f.due_at < now,
        'customer': f.customer_id, 'customer_name': (f.customer.display_name or f'Customer {f.customer_id}')
        if f.customer_id else '',
        'lead': f.lead_id, 'deal': f.deal_id, 'deal_title': f.deal.title if f.deal_id else '',
        'location': f.business_location_id, 'department': f.department_id,
        'assigned_to': f.assigned_to_id, 'assigned_to_name': _who(f.assigned_to),
        'completed_at': f.completed_at.isoformat() if f.completed_at else None,
        'completed_by': _who(f.completed_by), 'completion_notes': f.completion_notes,
        'created_at': f.created_at.isoformat(),
    }

