"""
Walk-ins and dining sessions (docs/RESTAURANT_OPERATIONS.md §12-13).

A dining session is a party at a table now: a walk-in (a name is optional)
or a seated reservation. Seating holds the tables from now until the
expected end plus the buffer - through the same allocation engine, so a
walk-in can never be put on a table promised to a reservation - and marks
them OCCUPIED. Ending the session frees the remaining time and marks the
tables CLEANING; staff mark them available when ready.
"""
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from . import RestaurantError, availability, config
from .menu import _text

BLOCKED = ('OCCUPIED', 'CLEANING', 'OUT_OF_SERVICE')


def _table_ids(value):
    if value in (None, []):
        return None
    if not isinstance(value, list) or any(isinstance(i, bool) or not isinstance(i, int) for i in value):
        raise RestaurantError('Choose tables by id.', fields={'tables': 'A list of table ids.'})
    return value


def _check_floor(business, table_ids):
    from ..models import RestaurantTable
    busy = RestaurantTable.objects.filter(business=business, pk__in=table_ids, status__in=BLOCKED)
    if busy.exists():
        t = busy.first()
        raise RestaurantError(f'Table {t.number} is {t.get_status_display().lower()}.', 'table_busy', 409)


def _occupy(business, table_ids, status):
    from ..models import RestaurantTable
    RestaurantTable.objects.filter(business=business, pk__in=table_ids).update(status=status,
                                                                             status_changed_at=timezone.now())


def _allocate_now(business, location, party, end, *, session, table_ids):
    """Hold tables from now to `end` (+ buffer) for a session; with no
    tables chosen, the best free unit that is physically free too."""
    settings = config.get(business)
    now = timezone.now()
    hold_end = end + timedelta(minutes=settings.buffer_minutes)
    if table_ids:
        _check_floor(business, table_ids)
        return availability.allocate(business, location, now, hold_end, party, session=session,
                                     table_ids=table_ids, staff=True)
    for unit in availability.units_for(business, location, party, reservable_only=False):
        if any(t.status in BLOCKED for t in unit.tables):
            continue
        try:
            return availability.allocate(business, location, now, hold_end, party, session=session,
                                         table_ids=unit.table_ids, staff=True)
        except RestaurantError:
            continue
    raise RestaurantError('No table is free right now for that party.', 'no_table', 409)


def walk_in(business, data, *, user):
    from ..models import DiningSession, WaitlistEntry
    settings = config.get(business)
    if not settings.walk_ins_enabled:
        raise RestaurantError('Walk-ins are turned off in the restaurant settings.', 'walk_ins_off', 409)
    errors = {}
    name = _text(data, 'name', 150, errors)
    notes = _text(data, 'notes', 500, errors)
    party = data.get('party_size')
    if isinstance(party, bool) or not isinstance(party, int) or not 1 <= party <= 200:
        errors['party_size'] = 'A whole number of guests.'
    location = config.default_location(business)
    try:
        if data.get('location') not in (None, ''):
            location = config._location(business, data['location'])
        table_ids = _table_ids(data.get('tables'))
    except RestaurantError as exc:
        errors.update(exc.fields)
        table_ids = None
    entry = None
    if data.get('waitlist_entry') not in (None, ''):
        entry = WaitlistEntry.objects.filter(business=business, pk=data['waitlist_entry'],
                                             status__in=('WAITING', 'NOTIFIED')).first() \
            if str(data['waitlist_entry']).isdigit() else None
        if entry is None:
            errors['waitlist_entry'] = 'Unknown or closed waitlist entry.'
    if errors:
        raise RestaurantError('Please check the highlighted fields.', fields=errors)
    now = timezone.now()
    with transaction.atomic():
        session = DiningSession.objects.create(
            business=business, location=location, customer=entry.customer if entry else None,
            name=name or (entry.name if entry else ''), party_size=party, seated_at=now,
            expected_end_at=now + timedelta(minutes=settings.default_duration_minutes), notes=notes,
            waiter=user, created_by=user)
        unit = _allocate_now(business, location, party, session.expected_end_at, session=session, table_ids=table_ids)
        _occupy(business, unit.table_ids, 'OCCUPIED')
        if entry is not None:
            from . import waitlist
            waitlist.set_status(entry, 'SEATED', user=user, outcome=f'Seated at {unit.label}')
    return session


def seat(reservation, *, user, table_ids=None):
    """Seat a confirmed (or checked-in) reservation: its tables (or others
    the staff choose) are held from now as a dining session."""
    from ..models import DiningSession
    from .reservations import _event, _lock
    table_ids = _table_ids(table_ids)
    settings = config.get(reservation.business)
    with transaction.atomic():
        res = _lock(reservation)
        if res.status not in ('CONFIRMED', 'CHECKED_IN'):
            raise RestaurantError(f'A {res.get_status_display().lower()} reservation cannot be seated.',
                                  'not_allowed', 409)
        held = list(res.allocations.filter(active=True).values_list('table_id', flat=True))
        chosen = table_ids or held or None
        now = timezone.now()
        end = max(res.end_at, now + timedelta(minutes=settings.default_duration_minutes))
        availability.release(reservation=res)
        session = DiningSession.objects.create(
            business=res.business, location=res.location, reservation=res, customer=res.customer, name=res.name,
            party_size=res.party_size, seated_at=now, expected_end_at=end, waiter=user, created_by=user)
        try:
            unit = _allocate_now(res.business, res.location, res.party_size, end, session=session, table_ids=chosen)
        except RestaurantError as exc:
            if exc.code == 'table_busy' or table_ids or not held:
                raise
            raise RestaurantError('The reserved tables are not free yet. Choose other tables to seat the party.',
                                  'table_busy', 409)
        _occupy(res.business, unit.table_ids, 'OCCUPIED')
        from_status = res.status
        res.status = 'SEATED'
        res.save(update_fields=['status', 'updated_at'])
        _event(res, 'STATUS', 'STAFF', user, from_status, 'SEATED', data={'tables': unit.table_ids})
    return session


def _lock_session(session):
    from ..models import DiningSession
    return DiningSession.objects.select_for_update().get(pk=session.pk)


def move(session, table_ids, *, user):
    table_ids = _table_ids(table_ids)
    if not table_ids:
        raise RestaurantError('Choose the tables to move to.', fields={'tables': 'Required.'})
    with transaction.atomic():
        session = _lock_session(session)
        if session.status != 'SEATED':
            raise RestaurantError('This party has left.', 'not_allowed', 409)
        old = list(session.allocations.filter(active=True).values_list('table_id', flat=True))
        now = timezone.now()
        availability.release(session=session, end_at=now)
        _occupy(session.business, old, 'CLEANING')
        unit = _allocate_now(session.business, session.location, session.party_size, session.expected_end_at,
                             session=session, table_ids=[t for t in table_ids])
        _occupy(session.business, unit.table_ids, 'OCCUPIED')
        if session.reservation_id:
            from .reservations import _event
            _event(session.reservation, 'TABLES', 'STAFF', user, data={'before': old, 'after': unit.table_ids})
    return session


def end(session, *, user):
    """The party left: the reservation (if any) is completed, the tables
    are freed from now and go to CLEANING."""
    with transaction.atomic():
        session = _lock_session(session)
        if session.status != 'SEATED':
            return session
        now = timezone.now()
        tables = list(session.allocations.filter(active=True).values_list('table_id', flat=True))
        availability.release(session=session, end_at=now)
        _occupy(session.business, tables, 'CLEANING')
        session.status, session.ended_at = 'ENDED', now
        session.save(update_fields=['status', 'ended_at'])
        if session.reservation_id:
            from .reservations import _event, _lock
            res = _lock(session.reservation)
            if res.status == 'SEATED':
                res.status = 'COMPLETED'
                res.save(update_fields=['status', 'updated_at'])
                _event(res, 'STATUS', 'STAFF', user, 'SEATED', 'COMPLETED')
    return session


def extend(session, minutes, *, user):
    """Give a party more time (if the tables are free for it)."""
    if isinstance(minutes, bool) or not isinstance(minutes, int) or not 5 <= minutes <= 240:
        raise RestaurantError('From 5 to 240 minutes.', fields={'minutes': 'From 5 to 240.'})
    settings = config.get(session.business)
    with transaction.atomic():
        session = _lock_session(session)
        if session.status != 'SEATED':
            raise RestaurantError('This party has left.', 'not_allowed', 409)
        new_end = session.expected_end_at + timedelta(minutes=minutes)
        tables = list(session.allocations.filter(active=True).values_list('table_id', flat=True))
        availability._lock_location_tables(session.business, session.location)
        hold_end = new_end + timedelta(minutes=settings.buffer_minutes)
        clash = availability._busy(session.business, tables, timezone.now(), hold_end, exclude_session=session)
        if clash.exists():
            raise RestaurantError('A reservation is due on this table; move the party or the reservation first.',
                                  'table_busy', 409)
        session.allocations.filter(active=True).update(end_at=hold_end)
        session.expected_end_at = new_end
        session.save(update_fields=['expected_end_at'])
    return session


def session_dict(s):
    return {'id': s.pk, 'name': s.name or 'Walk-in', 'party_size': s.party_size, 'status': s.status,
            'seated_at': s.seated_at.isoformat(), 'expected_end_at': s.expected_end_at.isoformat(),
            'ended_at': s.ended_at.isoformat() if s.ended_at else None, 'location': s.location_id,
            'reservation': s.reservation.reference if s.reservation_id else None,
            'waiter': (s.waiter.get_full_name() or s.waiter.username) if s.waiter_id else None, 'notes': s.notes,
            'tables': [{'id': a.table_id, 'number': a.table.number}
                       for a in s.allocations.filter(active=True).select_related('table')]
            if s.status == 'SEATED' else []}
