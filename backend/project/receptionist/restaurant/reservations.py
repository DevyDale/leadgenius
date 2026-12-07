"""
Reservations (docs/RESTAURANT_OPERATIONS.md §8-10).

A reservation exists only with tables held for it. Creation checks the
availability engine, then - in one transaction with the location's tables
locked - writes the reservation, holds tables and records history. If no
table can be held, nothing is created and the nearest free times are
returned instead.

Status after creation:
* staff (and phone bookings entered by staff): CONFIRMED;
* customers and the AI: CONFIRMED when the restaurant confirms
  automatically, else PENDING (tables held until staff confirm or decline).

Every change is a ReservationEvent. Terminal states (COMPLETED, CANCELLED,
NO_SHOW, DECLINED) release the tables. Customers may cancel or change only
before the cancellation cut-off; staff may at any time before seating.
"""
import secrets
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from . import RestaurantError, availability, config, notify
from .menu import _text

TRANSITIONS = {
    'REQUESTED': ('PENDING', 'CONFIRMED', 'DECLINED', 'CANCELLED'),
    'PENDING': ('CONFIRMED', 'DECLINED', 'CANCELLED'),
    'CONFIRMED': ('CHECKED_IN', 'SEATED', 'CANCELLED', 'NO_SHOW'),
    'CHECKED_IN': ('SEATED', 'CANCELLED', 'NO_SHOW'),
    'SEATED': ('COMPLETED',),
    'COMPLETED': (), 'CANCELLED': (), 'NO_SHOW': (), 'DECLINED': (),
}
TERMINAL = ('COMPLETED', 'CANCELLED', 'NO_SHOW', 'DECLINED')
OPEN = ('REQUESTED', 'PENDING', 'CONFIRMED', 'CHECKED_IN')
ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
CUSTOMER_SOURCES = ('CUSTOMER_PAGE', 'PORTAL', 'AI')


def new_reference():
    from ..models import Reservation
    for _ in range(10):
        ref = 'T' + ''.join(secrets.choice(ALPHABET) for _ in range(7))
        if not Reservation.objects.filter(reference=ref).exists():
            return ref
    raise RuntimeError('Could not allocate a reservation reference')


def _event(res, kind, actor, user=None, from_status='', to_status='', note='', data=None):
    from ..models import ReservationEvent
    return ReservationEvent.objects.create(business_id=res.business_id, reservation=res, kind=kind, actor=actor,
                                           user=user, from_status=from_status, to_status=to_status,
                                           note=(note or '')[:500], data=data or {})


def _party(value):
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value.strip())
    if isinstance(value, bool) or not isinstance(value, int):
        raise RestaurantError('Give the number of guests.', fields={'party_size': 'A whole number.'})
    return value


def _when(business, data, location):
    day = config.parse_day(data.get('date'))
    at = config.parse_clock(data.get('time'))
    return day, config.local_dt(business, location, day, at)


def _contact(data, errors, need_contact):
    name = _text(data, 'name', 150, errors, required=True)
    phone = _text(data, 'phone', 40, errors)
    email = _text(data, 'email', 254, errors)
    if email and ('@' not in email or ' ' in email):
        errors['email'] = 'Enter a valid email address.'
    if need_contact and not phone and not email:
        errors['phone'] = 'Give a phone number or an email address so the restaurant can reach you.'
    return name, phone, email


def _area(business, location, value):
    from ..models import DiningArea
    if value in (None, ''):
        return None
    area = DiningArea.objects.filter(business=business, location=location, active=True, visible=True,
                                     pk=value).first() if str(value).isdigit() else None
    if area is None:
        raise RestaurantError('Unknown dining area.', fields={'area': 'Unknown dining area.'})
    return area


def _covers(business, location, period, day, party, exclude=None):
    if period is not None and period.max_covers:
        used = availability._covers_used(business, location, period, day, exclude)
        if used + party > period.max_covers:
            raise RestaurantError(f'{period.name} is fully booked on that day.', 'full', 409)


def _period_for(business, location, start, staff):
    windows = config.windows_for(business, location, start.astimezone(config.zone_for(business, location)).date(),
                                 reservable_only=not staff)
    for period, w_start, w_end in windows:
        if w_start <= start < w_end:
            return period
    return None


def unavailable(business, location, day, party, start, staff=False, exclude=None):
    """RestaurantError('no_table') carrying the nearest free times."""
    try:
        options = availability.slots(business, location, day, party, staff=staff, exclude_reservation=exclude)
    except RestaurantError:
        options = []
    alternatives = [availability.slot_dict(s) for s in sorted(availability.nearest(options, start), key=lambda s: s.start)]
    message = 'No table is free for that party at that time.'
    if alternatives:
        message += ' Free times that day: ' + ', '.join(a['time'] for a in alternatives) + '.'
    return RestaurantError(message, 'no_table', 409, data={'alternatives': alternatives})


def create(business, data, *, source, actor, user=None, access=None, conversation=None, customer=None,
           lead=None):
    """Create a reservation. Returns (reservation, created, access_token|None).
    Raises RestaurantError (with data.alternatives when no table is free)."""
    from ..models import Reservation
    if not isinstance(data, dict):
        raise RestaurantError('Send the reservation details.')
    staff = actor == 'STAFF'
    settings = config.get(business)
    key = str(data.get('idempotency_key') or '')[:64]
    if key:
        existing = Reservation.objects.filter(business=business, idempotency_key=key).first()
        if existing is not None:
            return existing, False, None
    errors = {}
    location = config.default_location(business)
    try:
        if data.get('location') not in (None, ''):
            location = config._location(business, data.get('location'))
    except RestaurantError as exc:
        errors.update(exc.fields)
    name, phone, email = _contact(data, errors, need_contact=not staff)
    special = _text(data, 'special_requests', 500, errors)
    occasion = _text(data, 'occasion', 100, errors)
    staff_notes = _text(data, 'staff_notes', 2000, errors) if staff else ''
    try:
        party = _party(data.get('party_size'))
    except RestaurantError as exc:
        errors.update(exc.fields)
        party = None
    try:
        day, start = _when(business, data, location)
    except RestaurantError as exc:
        errors.update(exc.fields)
        day = start = None
    area = None
    try:
        area = _area(business, location, data.get('area'))
    except RestaurantError as exc:
        errors.update(exc.fields)
    if errors:
        raise RestaurantError('Please check the highlighted fields.', fields=errors)
    availability.check_request(business, location, day, party, settings, staff)
    duration = settings.default_duration_minutes
    if staff and data.get('duration_minutes') not in (None, ''):
        duration = data['duration_minutes']
        if isinstance(duration, bool) or not isinstance(duration, int) or not 15 <= duration <= 480:
            raise RestaurantError('Duration from 15 to 480 minutes.', fields={'duration_minutes': 'From 15 to 480.'})
    end = start + timedelta(minutes=duration)
    hold_end = end + timedelta(minutes=settings.buffer_minutes)
    period = _period_for(business, location, start, staff)
    if not staff:
        # Only a time the engine offers may be booked (periods, advance
        # notice, last seating, covers and tables all checked there).
        offered = availability.slots(business, location, day, party, settings=settings, area=area)
        if not any(s.start == start for s in offered):
            raise unavailable(business, location, day, party, start)
    elif period is None:
        raise RestaurantError('That time is outside the restaurant\'s service hours.', 'closed', 409)
    if not staff and start < timezone.now() + timedelta(minutes=settings.min_advance_minutes):
        raise unavailable(business, location, day, party, start)
    table_ids = data.get('tables') if staff else None
    if table_ids is not None and (not isinstance(table_ids, list) or any(not isinstance(i, int) for i in table_ids)):
        raise RestaurantError('Choose tables by id.', fields={'tables': 'A list of table ids.'})

    token = None
    try:
        with transaction.atomic():
            if customer is None and source in ('CUSTOMER_PAGE', 'PORTAL'):
                customer = _customer(business, name, phone, email, location, access)
            res = Reservation.objects.create(
                business=business, location=location, customer=customer, conversation=conversation, lead=lead,
                reference=new_reference(), date=day, start_at=start, end_at=end, party_size=party,
                service_period=period, area_preference=area, name=name, phone=phone, email=email,
                special_requests=special, occasion=occasion, staff_notes=staff_notes, status='REQUESTED',
                source=source, created_by=user if staff else None, idempotency_key=key)
            _event(res, 'CREATED', actor, user, to_status='REQUESTED', data={'source': source})
            try:
                unit = availability.allocate(business, location, start, hold_end, party, reservation=res,
                                             table_ids=table_ids, staff=staff, area=area,
                                             reservable_only=not staff)
                if not staff:
                    _covers(business, location, period, day, party, exclude=res)   # re-checked under the lock
            except RestaurantError as exc:
                if exc.code in ('no_table', 'full') and not staff:
                    raise unavailable(business, location, day, party, start)
                raise
            status = 'CONFIRMED' if staff or settings.confirmation_mode == 'AUTO' else 'PENDING'
            res.status = status
            if status == 'CONFIRMED':
                res.confirmed_at = timezone.now()
                res.confirmed_by = user if staff else None
            res.save(update_fields=['status', 'confirmed_at', 'confirmed_by', 'updated_at'])
            _event(res, 'STATUS', 'SYSTEM' if not staff else actor, user, 'REQUESTED', status,
                   note='Confirmed automatically: a table was free.' if status == 'CONFIRMED' and not staff else '',
                   data={'tables': unit.table_ids})
            _event(res, 'TABLES', 'SYSTEM', None, data={'tables': unit.table_ids, 'label': unit.label})
            if source in ('CUSTOMER_PAGE', 'PORTAL') and (access is None or access.scope != 'PORTAL'):
                token = _issue_access(business, res)
            notify.reservation_event(res, 'RES_CONFIRMED' if status == 'CONFIRMED' else 'RES_REQUESTED')
    except IntegrityError:
        if key:
            existing = Reservation.objects.filter(business=business, idempotency_key=key).first()
            if existing is not None:
                return existing, False, None
        raise
    return res, True, token


def _customer(business, name, phone, email, location, access):
    """The booker's customer profile: the one their portal access proves, else
    a new one with the typed details unverified (never matched to another)."""
    from ..customers import identity
    from ..experience.requests import _customer_for
    customer, _ = _customer_for(business, {'name': name, 'location': location}, access)
    for kind, value in (('EMAIL', email), ('PHONE', phone)):
        if value:
            try:
                identity.add_contact(customer, kind, value, source='CUSTOMER_PAGE')
            except identity.IdentityError:
                pass
    return customer


def _issue_access(business, res):
    from ..experience import access
    token, row = access.issue(business, 'REQUEST', 'SUBMISSION', customer=res.customer)
    row.reservation = res
    row.save(update_fields=['reservation'])
    return token


def _lock(res):
    from ..models import Reservation
    return Reservation.objects.select_for_update(of=('self',)).select_related('business', 'location').get(pk=res.pk)


def transition(res, to_status, *, actor, user=None, note='', reason='', notify_customer=True):
    """A plain status change (confirm, decline, cancel, check in, no-show).
    Seating and completing go through sessions.py."""
    settings = config.get(res.business)
    with transaction.atomic():
        res = _lock(res)
        current = res.status
        if to_status == current:
            return res
        if to_status not in TRANSITIONS.get(current, ()):
            raise RestaurantError(f'A {res.get_status_display().lower()} reservation cannot become '
                                  f'{dict(type(res).STATUS_CHOICES).get(to_status, to_status).lower()}.',
                                  'not_allowed', 409)
        if to_status in ('SEATED', 'COMPLETED'):
            raise RestaurantError('Use seat or complete for this.', 'use_seating', 409)
        now = timezone.now()
        if actor in ('CUSTOMER', 'AI'):
            if to_status != 'CANCELLED':
                raise RestaurantError('Only the restaurant can do that.', 'forbidden', 403)
            cutoff = res.start_at - timedelta(minutes=settings.cancellation_cutoff_minutes)
            if now > cutoff:
                raise RestaurantError('It is too late to cancel online. Please call the restaurant.', 'too_late', 409,
                                      data={'cutoff': cutoff.isoformat()})
        if to_status == 'NO_SHOW':
            grace = res.start_at + timedelta(minutes=settings.late_arrival_grace_minutes)
            if now < grace:
                raise RestaurantError('A reservation can be marked as a no-show only after the late-arrival grace '
                                      'period.', 'too_early', 409, data={'from': grace.isoformat()})
        if to_status == 'CONFIRMED' and not res.allocations.filter(active=True).exists():
            hold_end = res.end_at + timedelta(minutes=settings.buffer_minutes)
            try:
                availability.allocate(res.business, res.location, res.start_at, hold_end, res.party_size,
                                      reservation=res, staff=True, reservable_only=False)
            except RestaurantError:
                raise RestaurantError('No table is free for this reservation any more. Move it to another time '
                                      'or choose tables.', 'no_table', 409)
        res.status = to_status
        fields = ['status', 'updated_at']
        if to_status == 'CONFIRMED':
            res.confirmed_at, res.confirmed_by = now, user
            fields += ['confirmed_at', 'confirmed_by']
        if to_status in ('CANCELLED', 'DECLINED'):
            res.cancellation_reason = (reason or '')[:300]
            fields.append('cancellation_reason')
        res.save(update_fields=fields)
        if to_status in TERMINAL:
            availability.release(reservation=res)
        _event(res, 'STATUS', actor, user, current, to_status, note=note or reason)
        if notify_customer:
            event = {'CONFIRMED': 'RES_CONFIRMED', 'CANCELLED': 'RES_CANCELLED', 'DECLINED': 'RES_DECLINED'}.get(to_status)
            if event:
                notify.reservation_event(res, event, note if actor == 'STAFF' else '')
    return res


def reschedule(res, data, *, actor, user=None):
    """Change date, time or party size (and, for staff, tables). The old
    tables are kept unless the new ones can be held: on failure nothing
    changes."""
    staff = actor == 'STAFF'
    business = res.business
    settings = config.get(business)
    if res.status not in OPEN:
        raise RestaurantError('Only an upcoming reservation can be changed.', 'not_allowed', 409)
    now = timezone.now()
    if not staff:
        if actor not in ('CUSTOMER', 'AI'):
            raise RestaurantError('Not allowed.', 'forbidden', 403)
        if now > res.start_at - timedelta(minutes=settings.cancellation_cutoff_minutes):
            raise RestaurantError('It is too late to change this online. Please call the restaurant.', 'too_late', 409)
    location = res.location
    merged = {'date': res.date.isoformat(),
              'time': res.start_at.astimezone(config.zone_for(business, location)).strftime('%H:%M'),
              'party_size': res.party_size}
    merged.update({k: data[k] for k in ('date', 'time', 'party_size') if k in data})
    party = _party(merged['party_size'])
    day, start = _when(business, merged, location)
    availability.check_request(business, location, day, party, settings, staff)
    duration = res.end_at - res.start_at if staff else timedelta(minutes=settings.default_duration_minutes)
    if not staff:
        offered = availability.slots(business, location, day, party, settings=settings, exclude_reservation=res)
        if not any(s.start == start for s in offered):
            raise unavailable(business, location, day, party, start, exclude=res)
    period = _period_for(business, location, start, staff)
    if staff and period is None:
        raise RestaurantError('That time is outside the restaurant\'s service hours.', 'closed', 409)
    table_ids = data.get('tables') if staff else None
    with transaction.atomic():
        res = _lock(res)
        if res.status not in OPEN:
            raise RestaurantError('Only an upcoming reservation can be changed.', 'not_allowed', 409)
        before = {'date': res.date.isoformat(), 'start_at': res.start_at.isoformat(), 'party_size': res.party_size,
                  'tables': list(res.allocations.filter(active=True).values_list('table_id', flat=True))}
        availability.release(reservation=res)
        try:
            unit = availability.allocate(business, location, start, start + duration +
                                         timedelta(minutes=settings.buffer_minutes), party, reservation=res,
                                         table_ids=table_ids, staff=staff, area=res.area_preference,
                                         reservable_only=not staff)
            if not staff:
                _covers(business, location, period, day, party, exclude=res)
        except RestaurantError as exc:
            if exc.code in ('no_table', 'full') and not staff:
                raise unavailable(business, location, day, party, start, exclude=res)
            raise
        from_status = res.status
        res.date, res.start_at, res.end_at, res.party_size, res.service_period = \
            day, start, start + duration, party, period
        if not staff and settings.confirmation_mode == 'MANUAL' and res.status == 'CONFIRMED':
            res.status = 'PENDING'          # the restaurant reviews customer changes
        res.save()
        _event(res, 'RESCHEDULED', actor, user, from_status, res.status,
               data={'before': before, 'after': {'date': day.isoformat(), 'start_at': start.isoformat(),
                                                 'party_size': party, 'tables': unit.table_ids}})
        notify.reservation_event(res, 'RES_CHANGED')
    return res


def assign_tables(res, table_ids, *, user):
    """Staff move a reservation to other tables (same time)."""
    settings = config.get(res.business)
    if res.status not in OPEN:
        raise RestaurantError('Only an upcoming reservation can be moved.', 'not_allowed', 409)
    if not isinstance(table_ids, list) or not table_ids or any(not isinstance(i, int) for i in table_ids):
        raise RestaurantError('Choose tables by id.', fields={'tables': 'A list of table ids.'})
    with transaction.atomic():
        res = _lock(res)
        before = list(res.allocations.filter(active=True).values_list('table_id', flat=True))
        availability.release(reservation=res)
        try:
            unit = availability.allocate(res.business, res.location, res.start_at,
                                         res.end_at + timedelta(minutes=settings.buffer_minutes), res.party_size,
                                         reservation=res, table_ids=table_ids, staff=True)
        except RestaurantError:
            raise RestaurantError('Those tables are not free for this reservation.', 'no_table', 409)
        _event(res, 'TABLES', 'STAFF', user, data={'before': before, 'after': unit.table_ids})
    return res


def add_note(res, note, user):
    if not isinstance(note, str) or not note.strip() or len(note) > 2000:
        raise RestaurantError('A note of up to 2000 characters.', fields={'note': 'Required.'})
    with transaction.atomic():
        res = _lock(res)
        res.staff_notes = (res.staff_notes + '\n' + note.strip()).strip()[:2000]
        res.save(update_fields=['staff_notes', 'updated_at'])
        _event(res, 'NOTE', 'STAFF', user, note=note.strip()[:500])
    return res


def convert_request(customer_request, data, *, user):
    """Turn a Phase 5 table request (CustomerRequest BOOKING) into a real
    reservation for the same customer, and mark the request accepted."""
    from ..experience import requests as customer_requests
    if customer_request.kind != 'BOOKING':
        raise RestaurantError('Only table requests can become reservations.', 'not_allowed', 409)
    if customer_request.reservation_id:
        raise RestaurantError('This request already has a reservation.', 'exists', 409)
    if customer_request.status not in customer_requests.OPEN:
        raise RestaurantError('This request is closed.', 'not_allowed', 409)
    payload = {'date': customer_request.preferred_date.isoformat() if customer_request.preferred_date else None,
               'time': customer_request.preferred_time or None, 'party_size': customer_request.party_size,
               'name': customer_request.name, 'phone': customer_request.phone, 'email': customer_request.email,
               'special_requests': (customer_request.message or '')[:500],
               'location': customer_request.business_location_id}
    payload.update({k: v for k, v in (data or {}).items()
                    if k in ('date', 'time', 'party_size', 'tables', 'staff_notes', 'duration_minutes')})
    with transaction.atomic():
        res, _, _ = create(customer_request.business, payload, source='REQUEST', actor='STAFF', user=user,
                           customer=customer_request.customer, conversation=customer_request.conversation,
                           lead=customer_request.lead)
        customer_request.reservation = res
        customer_request.save(update_fields=['reservation'])
        _event(res, 'CONVERTED', 'STAFF', user, data={'request': customer_request.reference})
        customer_requests.transition(customer_request, 'ACCEPTED', user=user,
                                     response_note=f'Your table is booked: reference {res.reference}.')
    return res


# ── output ───────────────────────────────────────────────────────────────

def active_allocations_prefetch():
    """For lists: load every row's active tables in one query
    (production readiness audit PERF-01); tables_of() uses it when present."""
    from django.db.models import Prefetch
    from ..models import ReservationTable
    return Prefetch('allocations', to_attr='prefetched_active_allocations',
                    queryset=ReservationTable.objects.filter(active=True).select_related('table')
                    .order_by('table__number'))


def tables_of(res):
    allocations = getattr(res, 'prefetched_active_allocations', None)
    if allocations is None:
        allocations = res.allocations.filter(active=True).select_related('table').order_by('table__number')
    return [{'id': a.table_id, 'number': a.table.number} for a in allocations]


def staff_dict(res, events=False):
    zone = config.zone_for(res.business, res.location)
    d = {'id': res.pk, 'reference': res.reference, 'status': res.status, 'status_label': res.get_status_display(),
         'source': res.source, 'date': res.date.isoformat(), 'start_at': res.start_at.isoformat(),
         'end_at': res.end_at.isoformat(), 'time': res.start_at.astimezone(zone).strftime('%H:%M'),
         'party_size': res.party_size, 'name': res.name, 'phone': res.phone, 'email': res.email,
         'special_requests': res.special_requests, 'occasion': res.occasion, 'staff_notes': res.staff_notes,
         'location': res.location_id, 'period': res.service_period.name if res.service_period_id else None,
         'area_preference': res.area_preference_id, 'customer': res.customer_id,
         'conversation': res.conversation_id, 'tables': tables_of(res),
         'allowed': [s for s in TRANSITIONS.get(res.status, ()) if s not in ('SEATED', 'COMPLETED')],
         'can_seat': res.status in ('CONFIRMED', 'CHECKED_IN'), 'can_complete': res.status == 'SEATED',
         'cancellation_reason': res.cancellation_reason, 'created_at': res.created_at.isoformat(),
         'confirmed_at': res.confirmed_at.isoformat() if res.confirmed_at else None}
    if events:
        d['events'] = [{'kind': e.kind, 'from': e.from_status, 'to': e.to_status, 'actor': e.actor,
                        'user': (e.user.get_full_name() or e.user.username) if e.user_id else None, 'note': e.note,
                        'data': e.data, 'at': e.created_at.isoformat()}
                       for e in res.events.select_related('user').order_by('pk')]
    return d


def customer_dict(res):
    settings = config.get(res.business)
    zone = config.zone_for(res.business, res.location)
    now = timezone.now()
    cutoff = res.start_at - timedelta(minutes=settings.cancellation_cutoff_minutes)
    can_change = res.status in OPEN and now <= cutoff
    return {'reference': res.reference, 'status': res.status, 'status_label': res.get_status_display(),
            'confirmed': res.status in ('CONFIRMED', 'CHECKED_IN', 'SEATED', 'COMPLETED'),
            'date': res.date.isoformat(), 'time': res.start_at.astimezone(zone).strftime('%H:%M'),
            'start_at': res.start_at.isoformat(), 'party_size': res.party_size, 'name': res.name,
            'special_requests': res.special_requests, 'occasion': res.occasion,
            'location': res.location.name if res.location_id else None,
            'can_cancel': can_change, 'can_change': can_change, 'change_until': cutoff.isoformat(),
            'cancellation_policy': settings.cancellation_policy,
            'history': [{'status': e.to_status, 'at': e.created_at.isoformat()}
                        for e in res.events.filter(kind__in=('STATUS', 'RESCHEDULED')).order_by('pk')]}
