"""
Dining areas, tables, table combinations and the floor (docs/RESTAURANT_
OPERATIONS.md §6-7).

A table's `status` is its live state on the floor. Whether it is free at a
future time is decided only by allocations (ReservationTable). OCCUPIED is
set by seating a party (sessions.py) and left by ending it; it cannot be
typed in by hand, so the floor never shows a party that is not there.
"""
from datetime import time, timedelta

from django.db import transaction
from django.utils import timezone

from . import RestaurantError, config
from .menu import _bool, _fail, _int, _text

# Manual status changes (staff). OCCUPIED comes only from seating a party.
MANUAL = {
    'AVAILABLE': ('RESERVED', 'CLEANING', 'OUT_OF_SERVICE'),
    'RESERVED': ('AVAILABLE', 'OUT_OF_SERVICE'),
    'CLEANING': ('AVAILABLE', 'OUT_OF_SERVICE'),
    'OUT_OF_SERVICE': ('AVAILABLE',),
    'OCCUPIED': (),
}


def save_area(business, data, area=None):
    from ..models import DiningArea
    errors = {}
    name = _text(data, 'name', 80, errors, required=True, current=area.name if area else '')
    description = _text(data, 'description', 300, errors, current=area.description if area else '')
    visible = _bool(data, 'visible', errors, area.visible if area else True)
    active = _bool(data, 'active', errors, area.active if area else True)
    order = _int(data, 'sort_order', errors, area.sort_order if area else 0)
    location = area.location if area else config.default_location(business)
    if 'location' in data:
        try:
            location = config._location(business, data['location'])
        except RestaurantError as exc:
            errors.update(exc.fields)
    _fail(errors)
    area = area or DiningArea(business=business)
    area.name, area.description, area.visible, area.active, area.sort_order = name, description, visible, active, order
    area.location = location
    area.save()
    return area


def save_table(business, data, table=None):
    from ..models import DiningArea, RestaurantTable
    errors = {}
    area = table.area if table else None
    if 'area' in data or table is None:
        area = DiningArea.objects.filter(business=business, pk=data.get('area')).first() \
            if str(data.get('area', '')).isdigit() else None
        if area is None:
            errors['area'] = 'Choose a dining area.'
    number = _text(data, 'number', 20, errors, required=True, current=table.number if table else '')
    lo = _int(data, 'min_seats', errors, table.min_seats if table else 1, 1, 100)
    hi = _int(data, 'max_seats', errors, table.max_seats if table else 2, 1, 100)
    if lo > hi:
        errors['min_seats'] = 'Cannot be more than the maximum.'
    reservable = _bool(data, 'reservable', errors, table.reservable if table else True)
    active = _bool(data, 'active', errors, table.active if table else True)
    notes = _text(data, 'notes', 300, errors, current=table.notes if table else '')
    x = _int(data, 'pos_x', errors, table.pos_x if table else 0, 0, 60)
    y = _int(data, 'pos_y', errors, table.pos_y if table else 0, 0, 60)
    if area is not None and number and not errors:
        clash = RestaurantTable.objects.filter(business=business, location=area.location, number__iexact=number)
        if table is not None:
            clash = clash.exclude(pk=table.pk)
        if clash.exists():
            errors['number'] = 'There is already a table with this number at this location.'
    _fail(errors)
    table = table or RestaurantTable(business=business)
    table.area, table.location, table.number = area, area.location, number
    table.min_seats, table.max_seats, table.reservable, table.active, table.notes = lo, hi, reservable, active, notes
    table.pos_x, table.pos_y = x, y
    table.save()
    return table


def save_combination(business, data, combo=None):
    from ..models import RestaurantTable, TableCombination
    errors = {}
    name = _text(data, 'name', 60, errors, required=True, current=combo.name if combo else '')
    ids = data.get('tables', [t.pk for t in combo.tables.all()] if combo else [])
    tables = []
    if not isinstance(ids, list) or len(set(ids)) < 2 or any(not isinstance(i, int) for i in ids):
        errors['tables'] = 'Choose at least two tables.'
    else:
        tables = list(RestaurantTable.objects.filter(business=business, pk__in=ids))
        if len(tables) != len(set(ids)):
            errors['tables'] = 'Unknown table.'
        elif len({t.location_id for t in tables}) > 1:
            errors['tables'] = 'All tables must be at the same location.'
    seats = sum(t.max_seats for t in tables)
    lo = _int(data, 'min_seats', errors, combo.min_seats if combo else 1, 1, 400)
    hi = _int(data, 'max_seats', errors, combo.max_seats if combo else seats, 1, 400)
    if tables and hi > seats:
        errors['max_seats'] = f'These tables seat at most {seats} together.'
    if lo > hi:
        errors['min_seats'] = 'Cannot be more than the maximum.'
    active = _bool(data, 'active', errors, combo.active if combo else True)
    _fail(errors)
    with transaction.atomic():
        combo = combo or TableCombination(business=business)
        combo.name, combo.min_seats, combo.max_seats, combo.active = name, lo, hi, active
        combo.location_id = tables[0].location_id if tables else combo.location_id
        combo.save()
        combo.tables.set(tables)
    return combo


def set_status(table, to_status, user, force=False):
    """A manual status change on the floor."""
    from ..models import RestaurantTable
    if to_status not in dict(RestaurantTable.STATUS_CHOICES):
        raise RestaurantError('Unknown status.', fields={'status': 'Unknown status.'})
    with transaction.atomic():
        table = RestaurantTable.objects.select_for_update().get(pk=table.pk)
        if to_status == table.status:
            return table, []
        if to_status not in MANUAL.get(table.status, ()):
            if table.status == 'OCCUPIED':
                raise RestaurantError('This table has a party seated. End or move the party first.', 'occupied', 409)
            if to_status == 'OCCUPIED':
                raise RestaurantError('Seat a party (walk-in or reservation) to mark a table occupied.',
                                      'use_seating', 409)
            raise RestaurantError(f'A table cannot go from {table.get_status_display().lower()} to '
                                  f'{dict(RestaurantTable.STATUS_CHOICES)[to_status].lower()}.', 'not_allowed', 409)
        affected = []
        if to_status == 'OUT_OF_SERVICE':
            upcoming = table.allocations.filter(active=True, end_at__gt=timezone.now()).select_related('reservation')
            affected = [{'reservation': a.reservation.reference, 'start_at': a.start_at.isoformat()}
                        for a in upcoming if a.reservation_id]
            if affected and not force:
                raise RestaurantError('Reservations are booked on this table. Move them first, or confirm to take '
                                      'it out of service anyway.', 'has_bookings', 409, data={'affected': affected})
        table.status, table.status_changed_at = to_status, timezone.now()
        table.save(update_fields=['status', 'status_changed_at'])
    return table, affected


def table_dict(t):
    return {'id': t.pk, 'number': t.number, 'area': t.area_id, 'location': t.location_id, 'min_seats': t.min_seats,
            'max_seats': t.max_seats, 'status': t.status, 'status_label': t.get_status_display(),
            'reservable': t.reservable, 'active': t.active, 'notes': t.notes, 'pos_x': t.pos_x, 'pos_y': t.pos_y,
            'allowed_status': list(MANUAL.get(t.status, ()))}


def floor(business, location, user=None, day=None):
    """Areas with their tables, each with what is on it now and next today."""
    from ..models import DiningArea, ReservationTable, TableCombination
    now = timezone.now()
    zone = config.zone_for(business, location)
    day = day or now.astimezone(zone).date()
    day_start = config.local_dt(business, location, day, time(0, 0))
    day_end = day_start + timedelta(days=1)
    areas = DiningArea.objects.filter(business=business, location=location).prefetch_related('tables')
    allocations = (ReservationTable.objects.filter(business=business, active=True, table__location=location,
                                                   start_at__lt=day_end, end_at__gt=max(now, day_start))
                   .select_related('reservation', 'session').order_by('start_at'))
    by_table = {}
    for a in allocations:
        by_table.setdefault(a.table_id, []).append(a)
    out = []
    for area in areas:
        rows = []
        for t in area.tables.all():
            d = table_dict(t)
            current = next((a for a in by_table.get(t.pk, []) if a.start_at <= now < a.end_at), None)
            upcoming = [a for a in by_table.get(t.pk, []) if a.start_at > now]
            d['now'] = _alloc(current) if current else None
            d['next'] = _alloc(upcoming[0]) if upcoming else None
            d['later_today'] = len(upcoming)
            rows.append(d)
        out.append({'id': area.pk, 'name': area.name, 'description': area.description, 'visible': area.visible,
                    'active': area.active, 'tables': rows})
    combos = [{'id': c.pk, 'name': c.name, 'tables': [t.pk for t in c.tables.all()], 'min_seats': c.min_seats,
               'max_seats': c.max_seats, 'active': c.active}
              for c in TableCombination.objects.filter(business=business, location=location).prefetch_related('tables')]
    return {'location': location.pk if location else None, 'date': day.isoformat(), 'areas': out,
            'combinations': combos}


def _alloc(a):
    if a.session_id:
        s = a.session
        return {'kind': 'session', 'id': s.pk, 'name': s.name or 'Walk-in', 'party_size': s.party_size,
                'since': s.seated_at.isoformat(), 'until': a.end_at.isoformat(),
                'reservation': s.reservation.reference if s.reservation_id else None}
    r = a.reservation
    return {'kind': 'reservation', 'id': r.pk, 'reference': r.reference, 'name': r.name, 'party_size': r.party_size,
            'status': r.status, 'start_at': r.start_at.isoformat(), 'end_at': r.end_at.isoformat()}
