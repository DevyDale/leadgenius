"""Deals: one commercial opportunity each. Every change is recorded in
DealActivity; stage history is never overwritten.

Money is Decimal end to end (DecimalField, parsed from strings), never float
arithmetic. A deal's estimated value is an estimate; won_value is what the
team recorded at closing - neither is verified revenue.

Concurrency: every mutation locks the deal row (select_for_update) and bumps
`version`; callers may pass the version or the stage they saw and get a 409
`stale` instead of silently overwriting someone else's change.
"""
from datetime import date
from decimal import Decimal, InvalidOperation

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.dateparse import parse_date

from .. import roles
from ..customers import identity
from ..customers.access import visible_customers
from ..models import (BusinessLocation, CapturedLead, CrmSettings, Customer, Deal, DealActivity, DealContact,
                      Department, FollowUp, LeadNote, LostReason, Pipeline, PipelineStage)
from ..platform import access
from . import CrmError, pipelines

MAX_VALUE = Decimal('999999999999.99')
EDITABLE = {'title', 'description', 'customer', 'assigned_to', 'estimated_value', 'currency', 'expected_close_date',
            'probability', 'source', 'priority', 'location', 'department', 'pipeline', 'stage', 'version'}
CLOSED_EDITABLE = {'title', 'description', 'assigned_to', 'source', 'priority', 'version'}


# ── helpers ───────────────────────────────────────────────────────────────

def log(deal, kind, actor=None, from_stage=None, to_stage=None, **detail):
    return DealActivity.objects.create(business_id=deal.business_id, deal=deal, kind=kind, actor=actor,
                                       from_stage=from_stage, to_stage=to_stage, detail=detail)


def money(value, field='estimated_value'):
    if value in (None, ''):
        return None
    if isinstance(value, bool):
        raise CrmError('Enter an amount like 1500 or 1500.50.', fields={field: 'Invalid amount.'})
    try:
        amount = Decimal(str(value).replace(',', '').strip())
    except (InvalidOperation, ValueError):
        raise CrmError('Enter an amount like 1500 or 1500.50.', fields={field: 'Invalid amount.'})
    if not amount.is_finite() or amount < 0 or amount > MAX_VALUE:
        raise CrmError('Enter an amount of zero or more.', fields={field: 'Out of range.'})
    return amount.quantize(Decimal('0.01'))


def _currency(value):
    value = str(value or '').strip().upper()
    if value and (len(value) != 3 or not value.isalpha()):
        raise CrmError('Use a three-letter currency code, e.g. UGX or USD.', fields={'currency': 'Invalid.'})
    return value


def _date(value, field):
    if value in (None, ''):
        return None
    parsed = parse_date(str(value)) if not isinstance(value, date) else value
    if parsed is None:
        raise CrmError('Use a date like 2026-12-31.', fields={field: 'Invalid date.'})
    return parsed


def _probability(value):
    return pipelines._clean_probability(value, 'Deal')


def _choice(value, choices, field):
    if value not in dict(choices):
        raise CrmError(f'{field.replace("_", " ").capitalize()} must be one of: {", ".join(dict(choices))}.',
                       fields={field: 'Invalid.'})
    return value


def location_for(business, scope, value, field='location'):
    if value in (None, ''):
        return None
    loc = BusinessLocation.objects.filter(pk=value, business=business).first() if str(value).isdigit() else None
    if loc is None or not scope.can_see_location(loc.pk):
        raise CrmError('Choose one of your locations.', fields={field: 'Not one of your locations.'})
    return loc


def department_for(business, scope, value, field='department'):
    if value in (None, ''):
        return None
    dept = Department.objects.filter(pk=value, business=business).first() if str(value).isdigit() else None
    if dept is None or (scope.department_ids is not None and dept.pk not in scope.department_ids):
        raise CrmError('Choose one of your departments.', fields={field: 'Not one of your departments.'})
    return dept


def assignee_for(business, value, record, field='assigned_to'):
    """An active team member who may see the record, or None to unassign."""
    if value in (None, ''):
        return None
    user = get_user_model().objects.filter(pk=value, is_active=True).first() if str(value).isdigit() else None
    if user is None or roles.business_role(user, business) is None:
        raise CrmError('Choose an active member of this team.', fields={field: 'Not a team member.'})
    if not access.can_receive(user, business, record):
        raise CrmError(f'{user.get_full_name() or user.username} cannot see this location or department.',
                       fields={field: 'Outside their access.'})
    return user


def customer_for(business, scope, value):
    if value in (None, ''):
        return None
    customer = visible_customers(business, scope).filter(pk=value).first() if str(value).isdigit() else None
    if customer is None:
        raise CrmError('Choose a customer you can see.', fields={'customer': 'Not found.'})
    return customer


def _check_version(deal, version):
    if version not in (None, '') and str(version) != str(deal.version):
        raise CrmError('Someone else changed this deal. Reload it and try again.', 'stale', 409,
                       deal=deal_dict(deal))


def _bump(deal, fields):
    deal.version += 1
    deal.save(update_fields=list(set(fields)) + ['version', 'updated_at'])


def _lock(deal):
    # No joins in the locking query: when Postgres re-checks a row it waited
    # for, a join to the deal's *old* stage would make the deal vanish
    # (found by ConcurrentStageMoveTests). Related rows load afterwards.
    return Deal.objects.select_for_update().get(pk=deal.pk)


def _first_stage(pipeline, category='OPEN'):
    stage = pipeline.stages.filter(category=category, is_active=True).order_by('position', 'pk').first()
    if stage is None:
        raise CrmError('This pipeline has no active stage of that kind.', 'invalid')
    return stage


def _stage_in(pipeline, stage_id):
    stage = PipelineStage.objects.filter(pk=stage_id, pipeline=pipeline).first() if str(stage_id).isdigit() else None
    if stage is None or not stage.is_active:
        raise CrmError('Choose an active stage of this pipeline.', fields={'stage': 'Not in this pipeline.'})
    return stage


def _pipeline(business, value):
    if value in (None, ''):
        return pipelines.default_pipeline(business)
    pipeline = Pipeline.objects.filter(pk=value, business=business).first() if str(value).isdigit() else None
    if pipeline is None or pipeline.status != 'ACTIVE':
        raise CrmError('Choose an active pipeline.', fields={'pipeline': 'Not available.'})
    return pipeline


def default_currency(business):
    settings = CrmSettings.objects.filter(business=business).first()
    return settings.currency if settings else ''


# ── create / update ───────────────────────────────────────────────────────

@transaction.atomic
def create_deal(business, user, scope, data, lead=None, customer=None):
    unknown = set(data) - (EDITABLE - {'version'})
    if unknown:
        raise CrmError(f'Unknown fields: {", ".join(sorted(unknown))}.')
    pipelines.ensure_defaults(business)
    pipeline = _pipeline(business, data.get('pipeline'))
    stage = _stage_in(pipeline, data['stage']) if data.get('stage') not in (None, '') else _first_stage(pipeline)
    if stage.category != 'OPEN':
        raise CrmError('A new deal starts in an in-progress stage.', 'use_close_action', fields={'stage': 'Not open.'})
    customer = customer or customer_for(business, scope, data.get('customer'))
    title = str(data.get('title') or '').strip()[:150]
    if not title:
        if customer is None:
            raise CrmError('Give the deal a title.', fields={'title': 'Required.'})
        title = f'Opportunity: {customer.display_name or "customer " + str(customer.pk)}'[:150]
    deal = Deal(business=business, title=title, description=str(data.get('description') or '')[:2000],
                customer=customer, lead=lead, pipeline=pipeline, stage=stage, created_by=user,
                estimated_value=money(data.get('estimated_value')),
                currency=_currency(data['currency']) if 'currency' in data else default_currency(business),
                expected_close_date=_date(data.get('expected_close_date'), 'expected_close_date'),
                probability=_probability(data.get('probability')), source=str(data.get('source') or 'MANUAL')[:40],
                priority=_choice(data.get('priority') or 'MEDIUM', Deal.PRIORITY_CHOICES, 'priority'))
    if 'location' in data:
        deal.business_location = location_for(business, scope, data.get('location'))
    elif lead is not None:
        deal.business_location_id = lead.business_location_id
    elif scope.location_ids:
        deal.business_location_id = sorted(scope.location_ids)[0]
    if 'department' in data:
        deal.department = department_for(business, scope, data.get('department'))
    elif lead is not None:
        deal.department_id = lead.department_id
    if not scope.can_see(deal):
        raise CrmError('Place the deal in one of your locations or departments.', fields={'location': 'Outside your access.'})
    if 'assigned_to' in data:
        deal.assigned_to = assignee_for(business, data.get('assigned_to'), deal)
    elif lead is not None and lead.assigned_to_id:
        deal.assigned_to_id = lead.assigned_to_id
    else:
        deal.assigned_to = user if user and roles.business_role(user, business) else None
    try:
        with transaction.atomic():
            deal.save()
    except IntegrityError:
        existing = Deal.objects.filter(lead=lead).first() if lead else None
        raise CrmError('This lead has already been converted.', 'already_converted', 409,
                       deal_id=existing.pk if existing else None)
    log(deal, 'CONVERTED' if lead else 'CREATED', user, to_stage=stage,
        **({'lead_id': lead.pk, 'conversation_id': lead.conversation_id, 'lead_status': lead.status} if lead else {}),
        value=str(deal.estimated_value) if deal.estimated_value is not None else None)
    return deal


@transaction.atomic
def update_deal(deal, user, scope, data):
    deal = _lock(deal)
    unknown = set(data) - EDITABLE
    if unknown:
        raise CrmError(f'Unknown fields: {", ".join(sorted(unknown))}.')
    _check_version(deal, data.get('version'))
    if deal.status != 'OPEN':
        blocked = set(data) - CLOSED_EDITABLE
        if blocked:
            raise CrmError('This deal is closed. Reopen it to change its stage, value or dates.', 'deal_closed', 409)
    business, changed = deal.business, []
    if 'title' in data:
        title = str(data['title'] or '').strip()[:150]
        if not title:
            raise CrmError('Give the deal a title.', fields={'title': 'Required.'})
        deal.title = title
        changed.append('title')
    for field in ('description', 'source'):
        if field in data:
            setattr(deal, field, str(data[field] or '')[:2000 if field == 'description' else 40])
            changed.append(field)
    if 'priority' in data:
        deal.priority = _choice(data['priority'], Deal.PRIORITY_CHOICES, 'priority')
        changed.append('priority')
    if 'customer' in data:
        deal.customer = customer_for(business, scope, data['customer'])
        changed.append('customer')
    if 'location' in data:
        deal.business_location = location_for(business, scope, data['location'])
        changed.append('business_location')
    if 'department' in data:
        deal.department = department_for(business, scope, data['department'])
        changed.append('department')
    if not scope.can_see(deal):
        raise CrmError('Keep the deal in one of your locations or departments.', fields={'location': 'Outside your access.'})
    if 'estimated_value' in data or 'currency' in data:
        before = (deal.estimated_value, deal.currency)
        if 'estimated_value' in data:
            deal.estimated_value = money(data['estimated_value'])
        if 'currency' in data:
            deal.currency = _currency(data['currency'])
        if before != (deal.estimated_value, deal.currency):
            changed += ['estimated_value', 'currency']
            log(deal, 'VALUE_CHANGED', user, previous=str(before[0]) if before[0] is not None else None,
                value=str(deal.estimated_value) if deal.estimated_value is not None else None, currency=deal.currency)
    if 'probability' in data:
        deal.probability = _probability(data['probability'])
        changed.append('probability')
    if 'expected_close_date' in data:
        before = deal.expected_close_date
        deal.expected_close_date = _date(data['expected_close_date'], 'expected_close_date')
        if before != deal.expected_close_date:
            changed.append('expected_close_date')
            log(deal, 'CLOSE_DATE_CHANGED', user, previous=before.isoformat() if before else None,
                value=deal.expected_close_date.isoformat() if deal.expected_close_date else None)
    if 'pipeline' in data and str(data['pipeline']) != str(deal.pipeline_id):
        new_pipeline = _pipeline(business, data['pipeline'])
        new_stage = _stage_in(new_pipeline, data['stage']) if data.get('stage') else _first_stage(new_pipeline)
        if new_stage.category != 'OPEN':
            raise CrmError('Move the deal to an in-progress stage; use Won or Lost to close it.', 'use_close_action')
        log(deal, 'PIPELINE_CHANGED', user, from_stage=deal.stage, to_stage=new_stage,
            previous_pipeline=deal.pipeline.name, pipeline=new_pipeline.name)
        deal.pipeline, deal.stage = new_pipeline, new_stage
        changed += ['pipeline', 'stage']
    elif data.get('stage') not in (None, '') and str(data['stage']) != str(deal.stage_id):
        _apply_move(deal, user, _stage_in(deal.pipeline, data['stage']))
        changed.append('stage')
    if 'assigned_to' in data:
        before = deal.assigned_to
        deal.assigned_to = assignee_for(business, data['assigned_to'], deal)
        if before != deal.assigned_to:
            changed.append('assigned_to')
            log(deal, 'ASSIGNED', user, previous=_who(before), assigned_to=_who(deal.assigned_to))
    other = [f for f in changed if f in ('title', 'description', 'source', 'priority', 'customer', 'business_location',
                                         'department', 'probability')]
    if other:
        log(deal, 'UPDATED', user, fields=sorted(set(other)))
    if changed:
        _bump(deal, changed)
    return deal


def _apply_move(deal, user, stage):
    if stage.category != 'OPEN':
        raise CrmError('Use Mark as won or Mark as lost to close a deal.', 'use_close_action',
                       fields={'stage': 'Closing stage.'})
    log(deal, 'STAGE_CHANGED', user, from_stage=deal.stage, to_stage=stage)
    deal.stage = stage


@transaction.atomic
def move_stage(deal, user, stage_id, from_stage=None, version=None):
    """Drag-and-drop. `from_stage` is the stage the person saw; if the deal has
    moved since, the move is refused rather than silently overwriting."""
    deal = _lock(deal)
    _check_version(deal, version)
    if from_stage not in (None, '') and str(from_stage) != str(deal.stage_id):
        raise CrmError('Someone else moved this deal. Reload it and try again.', 'stale', 409, deal=deal_dict(deal))
    if deal.status != 'OPEN':
        raise CrmError('This deal is closed. Reopen it first.', 'deal_closed', 409)
    stage = _stage_in(deal.pipeline, stage_id)
    if stage.pk == deal.stage_id:
        return deal
    _apply_move(deal, user, stage)
    _bump(deal, ['stage'])
    return deal


@transaction.atomic
def win(deal, user, won_value=None, stage_id=None, note=''):
    deal = _lock(deal)
    if deal.status != 'OPEN':
        raise CrmError('This deal is already closed.', 'deal_closed', 409)
    stage = _stage_in(deal.pipeline, stage_id) if stage_id else _first_stage(deal.pipeline, 'WON')
    if stage.category != 'WON':
        raise CrmError('Choose a won stage.', fields={'stage': 'Not a won stage.'})
    value = money(won_value, 'won_value') if won_value not in (None, '') else deal.estimated_value
    previous = deal.stage
    deal.status, deal.closed_from_stage, deal.stage = 'WON', previous, stage
    deal.closed_at, deal.closed_by, deal.won_value = timezone.now(), user, value
    log(deal, 'WON', user, from_stage=previous, to_stage=stage, won_value=str(value) if value is not None else None,
        currency=deal.currency, note=str(note or '')[:500])
    _bump(deal, ['status', 'closed_from_stage', 'stage', 'closed_at', 'closed_by', 'won_value'])
    return deal


@transaction.atomic
def lose(deal, user, reason_id, note='', stage_id=None):
    deal = _lock(deal)
    if deal.status != 'OPEN':
        raise CrmError('This deal is already closed.', 'deal_closed', 409)
    reason = LostReason.objects.filter(pk=reason_id, business_id=deal.business_id, is_active=True).first() \
        if str(reason_id or '').isdigit() else None
    if reason is None:
        raise CrmError('Choose why the deal was lost.', 'reason_required', fields={'reason': 'Required.'})
    note = str(note or '').strip()[:500]
    if reason.requires_note and not note:
        raise CrmError(f'Add a short explanation for "{reason.label}".', 'note_required', fields={'note': 'Required.'})
    stage = _stage_in(deal.pipeline, stage_id) if stage_id else _first_stage(deal.pipeline, 'LOST')
    if stage.category != 'LOST':
        raise CrmError('Choose a lost stage.', fields={'stage': 'Not a lost stage.'})
    previous = deal.stage
    deal.status, deal.closed_from_stage, deal.stage = 'LOST', previous, stage
    deal.closed_at, deal.closed_by, deal.lost_reason, deal.lost_note = timezone.now(), user, reason, note
    log(deal, 'LOST', user, from_stage=previous, to_stage=stage, reason=reason.label, note=note)
    _bump(deal, ['status', 'closed_from_stage', 'stage', 'closed_at', 'closed_by', 'lost_reason', 'lost_note'])
    return deal


@transaction.atomic
def reopen(deal, user, stage_id=None):
    deal = _lock(deal)
    if deal.status == 'OPEN':
        raise CrmError('This deal is already open.', 'deal_open', 409)
    if stage_id:
        stage = _stage_in(deal.pipeline, stage_id)
    elif deal.closed_from_stage and deal.closed_from_stage.is_active and deal.closed_from_stage.category == 'OPEN' \
            and deal.closed_from_stage.pipeline_id == deal.pipeline_id:
        stage = deal.closed_from_stage
    else:
        stage = _first_stage(deal.pipeline)
    if stage.category != 'OPEN':
        raise CrmError('Reopen into an in-progress stage.', fields={'stage': 'Not open.'})
    log(deal, 'REOPENED', user, from_stage=deal.stage, to_stage=stage, previous_status=deal.status,
        reason=deal.lost_reason.label if deal.lost_reason_id else None, note=deal.lost_note,
        won_value=str(deal.won_value) if deal.won_value is not None else None,
        closed_at=deal.closed_at.isoformat() if deal.closed_at else None)
    deal.status, deal.stage = 'OPEN', stage
    deal.closed_at = deal.closed_by = deal.lost_reason = deal.won_value = deal.closed_from_stage = None
    deal.lost_note = ''
    _bump(deal, ['status', 'stage', 'closed_at', 'closed_by', 'lost_reason', 'won_value', 'closed_from_stage',
                 'lost_note'])
    return deal


def add_note(deal, user, text, kind='NOTE'):
    text = str(text or '').strip()
    if not text or len(text) > 2000:
        raise CrmError('Write a note of up to 2,000 characters.', fields={'text': 'Required, up to 2,000.'})
    return log(deal, kind if kind in ('NOTE', 'PROPOSAL') else 'NOTE', user, text=text)


@transaction.atomic
def add_contact(deal, user, scope, customer_id, role=''):
    customer = customer_for(deal.business, scope, customer_id)
    if customer.pk == deal.customer_id:
        raise CrmError('That customer is already the main contact.', fields={'customer': 'Already on the deal.'})
    link, created = DealContact.objects.get_or_create(deal=deal, customer=customer,
                                                      defaults={'role': str(role or '')[:60]})
    if not created:
        raise CrmError('That customer is already on the deal.', fields={'customer': 'Already on the deal.'})
    log(deal, 'CONTACT_ADDED', user, customer_id=customer.pk, role=link.role)
    return link


# ── lead conversion ───────────────────────────────────────────────────────

@transaction.atomic
def convert_lead(business, user, scope, lead_id, data):
    """Lead -> deal, in one transaction: resolve (or create) the customer
    profile from the lead's own evidence, create the deal linked to the lead,
    keep the lead and its conversation untouched, move the lead's open
    follow-ups onto the deal and record the conversion. A lead converts once."""
    lead = CapturedLead.objects.select_for_update().filter(scope.records_q(), pk=lead_id, business=business).first() \
        if str(lead_id).isdigit() else None
    if lead is None:
        raise CrmError('Lead not found.', 'not_found', 404)
    existing = Deal.objects.filter(lead=lead).first()
    if existing is not None:
        raise CrmError('This lead has already been converted.', 'already_converted', 409, deal_id=existing.pk)
    customer = identity.resolve(Customer.objects.filter(pk=lead.customer_id).first()) if lead.customer_id else None
    if customer is None:
        customer = identity.sync_from_lead(lead.pk)        # same evidence rules as Phase 1; never by name
    if customer is not None and customer.status == 'ERASED':
        customer = None
    data = dict(data)
    if not data.get('title'):
        who = lead.name or (customer.display_name if customer else '') or 'customer'
        data['title'] = f'{lead.interest or "Enquiry"} – {who}'[:150]
    if data.get('estimated_value') in (None, '') and lead.estimated_value is not None:
        data['estimated_value'] = str(lead.estimated_value)
    data.setdefault('source', 'WEBSITE_CHAT')
    deal = create_deal(business, user, scope, data, lead=lead, customer=customer)
    FollowUp.objects.filter(lead=lead, deal__isnull=True, status='OPEN').update(deal=deal)
    LeadNote.objects.create(business=business, lead=lead, author=user, text=f'Converted to deal #{deal.pk}: {deal.title}')
    return deal


@transaction.atomic
def delete_deal(deal, user):
    """Owners/admins only (checked by the caller). The deal and its activity go;
    the customer's audit trail keeps a record that it existed."""
    if deal.customer_id:
        identity.record_event(deal.customer, 'DEAL_DELETED', user, deal_id=deal.pk, title=deal.title,
                              status=deal.status)
    FollowUp.objects.filter(deal=deal).update(deal=None)
    deal.delete()


# ── output ────────────────────────────────────────────────────────────────

def _who(user):
    return (user.get_full_name() or user.username).strip() if user else ''


def effective_probability(deal):
    if deal.status == 'WON':
        return 100
    if deal.status == 'LOST':
        return 0
    return deal.probability if deal.probability is not None else deal.stage.probability


def deal_dict(d, detail=False):
    customer = d.customer
    data = {
        'id': d.id, 'title': d.title, 'status': d.status, 'priority': d.priority, 'source': d.source,
        'pipeline': d.pipeline_id, 'pipeline_name': d.pipeline.name,
        'stage': d.stage_id, 'stage_name': d.stage.name, 'stage_category': d.stage.category,
        'customer': d.customer_id, 'customer_name': (customer.display_name or f'Customer {customer.pk}') if customer else '',
        'lead': d.lead_id, 'location': d.business_location_id, 'department': d.department_id,
        'assigned_to': d.assigned_to_id, 'assigned_to_name': _who(d.assigned_to),
        'estimated_value': str(d.estimated_value) if d.estimated_value is not None else None,
        'currency': d.currency, 'probability': d.probability, 'effective_probability': effective_probability(d),
        'expected_close_date': d.expected_close_date.isoformat() if d.expected_close_date else None,
        'closed_at': d.closed_at.isoformat() if d.closed_at else None,
        'won_value': str(d.won_value) if d.won_value is not None else None,
        'lost_reason': d.lost_reason.label if d.lost_reason_id else '', 'lost_note': d.lost_note,
        'version': d.version, 'created_at': d.created_at.isoformat(), 'updated_at': d.updated_at.isoformat(),
    }
    if detail:
        data['description'] = d.description
        data['contacts'] = [{'customer': c.customer_id, 'name': c.customer.display_name or f'Customer {c.customer_id}',
                             'role': c.role} for c in d.contacts.select_related('customer')]
        data['activity'] = [activity_dict(a) for a in d.activities.select_related('actor', 'from_stage', 'to_stage')[:100]]
        data['closed_from_stage'] = d.closed_from_stage.name if d.closed_from_stage_id else ''
        data['closed_by'] = _who(d.closed_by)
    return data


def activity_dict(a):
    return {'id': a.id, 'kind': a.kind, 'title': a.get_kind_display(), 'at': a.created_at.isoformat(),
            'by': _who(a.actor), 'from_stage': a.from_stage.name if a.from_stage_id else '',
            'to_stage': a.to_stage.name if a.to_stage_id else '', 'detail': a.detail}
