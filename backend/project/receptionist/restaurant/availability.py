"""
The availability engine and table allocation (docs/RESTAURANT_OPERATIONS.md
§8-9). Every client - website, Flutter, the AI - asks here; nothing else
decides whether a table is free.

A "unit" is something a party can sit at: one table, or one of the
combinations the restaurant defined. A slot is free for a party when some
unit seats them and none of the unit's tables has an ACTIVE allocation
overlapping [start, start + duration + buffer). Allocations already include
the buffer, so the comparison is a plain interval overlap.

Allocation (allocate()) runs inside the caller's transaction: it locks the
location's table rows in id order (SELECT ... FOR UPDATE), re-checks, and
writes ReservationTable rows. Two bookings at the same location therefore
run one after the other; on PostgreSQL an exclusion constraint also refuses
any overlapping active rows for a table, so a double booking cannot be
stored even by a bug.
"""
from dataclasses import dataclass, field
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from . import RestaurantError, config

HOLDING = ('REQUESTED', 'PENDING', 'CONFIRMED', 'CHECKED_IN', 'SEATED')   # count against period covers
TABLE_HOLDING = ('PENDING', 'CONFIRMED', 'CHECKED_IN', 'SEATED')


@dataclass
class Unit:
    tables: list
    min_seats: int
    max_seats: int
    combination: object = None
    area_id: int = None

    @property
    def table_ids(self):
        return [t.pk for t in self.tables]

    @property
    def label(self):
        return self.combination.name if self.combination else f'Table {self.tables[0].number}'


@dataclass
class Slot:
    start: object
    end: object
    period: object
    units: list = field(default_factory=list)


def units_for(business, location, party_size, reservable_only=True, area=None):
    """Tables and defined combinations that seat the party, best fit first
    (fewest spare seats, single tables before combinations)."""
    from ..models import RestaurantTable, TableCombination
    tables = RestaurantTable.objects.filter(business=business, location=location, active=True, area__active=True)\
        .exclude(status='OUT_OF_SERVICE').select_related('area')
    if reservable_only:
        tables = tables.filter(reservable=True)
    usable = {t.pk: t for t in tables}
    units = [Unit([t], t.min_seats, t.max_seats, area_id=t.area_id) for t in usable.values()
             if t.min_seats <= party_size <= t.max_seats]
    for combo in TableCombination.objects.filter(business=business, location=location, active=True)\
            .prefetch_related('tables'):
        members = list(combo.tables.all())
        if len(members) < 2 or any(m.pk not in usable for m in members):
            continue
        if combo.min_seats <= party_size <= combo.max_seats:
            units.append(Unit([usable[m.pk] for m in members], combo.min_seats, combo.max_seats, combo,
                              area_id=members[0].area_id))
    if area is not None:
        preferred = [u for u in units if u.area_id == area.pk]
        units = preferred + [u for u in units if u.area_id != area.pk]
    units.sort(key=lambda u: (area is not None and u.area_id != area.pk, u.max_seats - party_size,
                              len(u.tables), u.tables[0].pk))
    return units


def _busy(business, table_ids, start, end, exclude_reservation=None, exclude_session=None):
    from ..models import ReservationTable
    qs = ReservationTable.objects.filter(business=business, table_id__in=table_ids, active=True,
                                         start_at__lt=end, end_at__gt=start)
    if exclude_reservation is not None:
        qs = qs.exclude(reservation=exclude_reservation)
    if exclude_session is not None:
        qs = qs.exclude(session=exclude_session)
    return qs


def _covers_used(business, location, period, day, exclude_reservation=None):
    from django.db.models import Sum
    from ..models import Reservation
    qs = Reservation.objects.filter(business=business, location=location, service_period=period, date=day,
                                    status__in=HOLDING)
    if exclude_reservation is not None:
        qs = qs.exclude(pk=exclude_reservation.pk)
    return qs.aggregate(n=Sum('party_size'))['n'] or 0


def check_request(business, location, day, party_size, settings=None, staff=False):
    """Policy checks that do not depend on tables. Raises RestaurantError."""
    settings = settings or config.get(business)
    if not staff and not settings.reservations_enabled:
        raise RestaurantError('This restaurant is not taking reservations here at the moment.', 'reservations_off', 409)
    if isinstance(party_size, bool) or not isinstance(party_size, int) or party_size < 1:
        raise RestaurantError('Give the number of guests.', fields={'party_size': 'At least 1.'})
    if party_size > settings.max_party_size and not staff:
        raise RestaurantError(f'Groups larger than {settings.max_party_size} need to be arranged with the '
                              f'restaurant directly.', 'party_too_large', 409)
    today = config.local_now(business, location).date()
    if day < today:
        raise RestaurantError('That date has already passed.', 'in_the_past', 409)
    if day > today + timedelta(days=settings.max_advance_days) and not staff:
        raise RestaurantError(f'Reservations can be made up to {settings.max_advance_days} days ahead.',
                              'too_far_ahead', 409)


def slots(business, location, day, party_size, *, settings=None, staff=False, area=None,
          exclude_reservation=None, duration=None):
    """Free start times on a local date for a party. Returns [Slot] (each
    with the units still free at that time, best first)."""
    from ..models import ReservationTable
    settings = settings or config.get(business)
    check_request(business, location, day, party_size, settings, staff)
    duration = timedelta(minutes=duration or settings.default_duration_minutes)
    hold = duration + timedelta(minutes=settings.buffer_minutes)
    step = timedelta(minutes=settings.slot_interval_minutes)
    earliest = timezone.now() + (timedelta(0) if staff else timedelta(minutes=settings.min_advance_minutes))
    units = units_for(business, location, party_size, area=area)
    windows = config.windows_for(business, location, day)
    if not units or not windows:
        return []
    table_ids = sorted({tid for u in units for tid in u.table_ids})
    first, last = windows[0][1], windows[-1][2] + hold
    allocs = list(ReservationTable.objects.filter(business=business, table_id__in=table_ids, active=True,
                                                  start_at__lt=last, end_at__gt=first)
                  .exclude(reservation=exclude_reservation) if exclude_reservation is not None else
                  ReservationTable.objects.filter(business=business, table_id__in=table_ids, active=True,
                                                  start_at__lt=last, end_at__gt=first))
    busy = {}
    for a in allocs:
        busy.setdefault(a.table_id, []).append((a.start_at, a.end_at))
    out = []
    for period, w_start, w_end in windows:
        if period.max_covers:
            used = _covers_used(business, location, period, day, exclude_reservation)
            if used + party_size > period.max_covers:
                continue
        t = w_start
        while t + duration <= w_end:
            if t >= earliest:
                end = t + hold
                free = [u for u in units
                        if not any(s < end and e > t for tid in u.table_ids for s, e in busy.get(tid, ()))]
                if free:
                    out.append(Slot(t, t + duration, period, free))
            t += step
    return out


def slot_dict(slot, staff=False):
    d = {'start': slot.start.isoformat(), 'time': slot.start.strftime('%H:%M'), 'end': slot.end.isoformat(),
         'period': slot.period.name}
    if staff:
        d['options'] = [{'label': u.label, 'tables': u.table_ids, 'seats': u.max_seats} for u in slot.units[:5]]
    return d


def nearest(slots_list, wanted, limit=3):
    """Alternatives closest to a wanted time."""
    return sorted(slots_list, key=lambda s: abs((s.start - wanted).total_seconds()))[:limit]


def _lock_location_tables(business, location):
    from ..models import RestaurantTable
    # Lock every table of the location in a stable order: concurrent
    # allocations at one location are serialised (no deadlock: same order).
    return list(RestaurantTable.objects.select_for_update().filter(business=business, location=location)
                .order_by('pk').values_list('pk', flat=True))


def allocate(business, location, start, end_with_buffer, party_size, *, reservation=None, session=None,
             table_ids=None, staff=False, area=None, reservable_only=True):
    """Hold tables for [start, end_with_buffer). Must be called inside a
    transaction. table_ids: a specific unit chosen by staff (must be a
    single table or a defined combination that seats the party, unless
    staff override seating). Returns the Unit, or raises RestaurantError
    ('no_table') when nothing is free - nothing is written in that case."""
    from ..models import RestaurantTable, ReservationTable
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError('allocate() must run inside a transaction')
    _lock_location_tables(business, location)
    if table_ids:
        tables = list(RestaurantTable.objects.filter(business=business, location=location, pk__in=table_ids,
                                                     active=True).exclude(status='OUT_OF_SERVICE'))
        if len(tables) != len(set(table_ids)):
            raise RestaurantError('One of those tables is not available for use.', 'bad_table', 409)
        seats = sum(t.max_seats for t in tables)
        if len(tables) > 1 and not staff:
            raise RestaurantError('Choose a single table or a defined combination.', 'bad_table', 409)
        if seats < party_size and not staff:
            raise RestaurantError('Those tables do not seat the party.', 'too_small', 409)
        candidates = [Unit(tables, 1, seats)]
    else:
        candidates = units_for(business, location, party_size, reservable_only=reservable_only, area=area)
    for unit in candidates:
        if _busy(business, unit.table_ids, start, end_with_buffer, reservation, session).exists():
            continue
        try:
            with transaction.atomic():           # savepoint: a constraint refusal leaves the outer transaction usable
                for t in unit.tables:
                    ReservationTable.objects.create(business=business, table=t, reservation=reservation,
                                                    session=session, start_at=start, end_at=end_with_buffer)
        except IntegrityError:
            continue                              # the database refused an overlap: try the next unit
        return unit
    raise RestaurantError('No table is free for that party at that time.', 'no_table', 409)


def release(reservation=None, session=None, end_at=None):
    """Free a reservation's or session's tables (optionally only from end_at on)."""
    from ..models import ReservationTable
    qs = ReservationTable.objects.filter(active=True)
    qs = qs.filter(reservation=reservation) if reservation is not None else qs.filter(session=session)
    if end_at is None:
        return qs.update(active=False)
    n = 0
    for a in qs:
        if a.start_at >= end_at:
            a.active = False
            a.save(update_fields=['active'])
        else:
            a.end_at = end_at
            a.save(update_fields=['end_at'])
        n += 1
    return n


def free_tables_now(business, location, party_size, minutes=None):
    """Units free from now for a walk-in (any table, reservable or not)."""
    settings = config.get(business)
    now = timezone.now()
    hold = timedelta(minutes=(minutes or settings.default_duration_minutes) + settings.buffer_minutes)
    out = []
    for unit in units_for(business, location, party_size, reservable_only=False):
        if any(t.status in ('OCCUPIED', 'CLEANING') for t in unit.tables):
            continue
        if not _busy(business, unit.table_ids, now, now + hold).exists():
            out.append(unit)
    return out
