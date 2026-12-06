"""
Restaurant configuration (docs/RESTAURANT_OPERATIONS.md §2): settings,
service periods and closures, plus the restaurant's clock.

Business-level facts are not copied: name, description, phone and address
stay on Business.profile / BusinessLocation; the time zone is the
location's, else the business profile's.
"""
import re
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.utils import timezone

from . import RestaurantError

DAYS = ('mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun')
ORDER_TYPES = ('DINE_IN', 'TAKEAWAY', 'COLLECTION')
CURRENCY = re.compile(r'^[A-Z]{3}$')

# field -> (min, max) for integer policy numbers
INT_LIMITS = {
    'default_duration_minutes': (15, 480), 'buffer_minutes': (0, 120), 'slot_interval_minutes': (5, 120),
    'min_advance_minutes': (0, 60 * 24 * 14), 'max_advance_days': (1, 365), 'max_party_size': (1, 200),
    'cancellation_cutoff_minutes': (0, 60 * 24 * 14), 'late_arrival_grace_minutes': (0, 120),
    'kitchen_delay_minutes': (1, 240),
}
BOOLS = ('reservations_enabled', 'walk_ins_enabled', 'waitlist_enabled', 'orders_enabled', 'online_orders_enabled',
         'tax_inclusive', 'service_charge_dine_in_only')
TEXTS = {'cuisine': 150, 'reservation_policy': 2000, 'cancellation_policy': 2000, 'late_arrival_policy': 1000,
         'tax_label': 40}
RATES = ('tax_rate', 'service_charge_rate')


def get(business):
    """The settings row (cached on the Business instance for the request)."""
    from ..models import RestaurantSettings
    cached = getattr(business, '_restaurant_settings', None)
    if cached is not None:
        return cached
    row, _ = RestaurantSettings.objects.get_or_create(
        business=business, defaults={'cuisine': str((business.profile or {}).get('cuisine') or '')[:150],
                                     'max_party_size': _profile_party(business),
                                     'reservation_policy': str((business.profile or {}).get('reservation_policy')
                                                               or '')[:2000],
                                     'order_types': ['DINE_IN', 'TAKEAWAY']})
    business._restaurant_settings = row
    return row


def _profile_party(business):
    value = (business.profile or {}).get('max_party_size')
    return value if isinstance(value, int) and 1 <= value <= 200 else 12


def apply(row, data, user):
    """Validate and save settings. Returns the changed field names."""
    if not isinstance(data, dict):
        raise RestaurantError('Send the settings as an object.')
    errors, changed = {}, []
    for key, value in data.items():
        if key in INT_LIMITS:
            lo, hi = INT_LIMITS[key]
            if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
                errors[key] = f'A whole number from {lo} to {hi}.'
                continue
        elif key in BOOLS:
            if not isinstance(value, bool):
                errors[key] = 'Must be true or false.'
                continue
        elif key in TEXTS:
            if not isinstance(value, str) or len(value) > TEXTS[key]:
                errors[key] = f'Text of up to {TEXTS[key]} characters.'
                continue
            value = value.strip()
        elif key in RATES:
            try:
                value = Decimal(str(value))
            except (InvalidOperation, ValueError):
                errors[key] = 'A percentage such as 18 or 12.5.'
                continue
            if not Decimal('0') <= value <= Decimal('100') or value != value.quantize(Decimal('0.001')):
                errors[key] = 'A percentage from 0 to 100 (up to 3 decimals).'
                continue
        elif key == 'currency':
            if not isinstance(value, str) or not CURRENCY.match(value.upper()):
                errors[key] = 'A three-letter currency code such as UGX or USD.'
                continue
            value = value.upper()
        elif key == 'confirmation_mode':
            if value not in ('AUTO', 'MANUAL'):
                errors[key] = 'AUTO or MANUAL.'
                continue
        elif key == 'order_types':
            if not isinstance(value, list) or not value or any(v not in ORDER_TYPES for v in value):
                errors[key] = 'Choose one or more of DINE_IN, TAKEAWAY and COLLECTION.'
                continue
            value = [t for t in ORDER_TYPES if t in value]
        else:
            errors[key] = 'Unknown setting.'
            continue
        if getattr(row, key) != value:
            setattr(row, key, value)
            changed.append(key)
    if errors:
        raise RestaurantError('Please check the highlighted fields.', fields=errors)
    if changed:
        row.updated_by = user
        row.save()
    return changed


def as_dict(row):
    out = {k: getattr(row, k) for k in (*INT_LIMITS, *BOOLS, *TEXTS, 'currency', 'confirmation_mode', 'order_types')}
    for k in RATES:
        out[k] = str(getattr(row, k).normalize()) if getattr(row, k) else '0'
    out['updated_at'] = row.updated_at.isoformat() if row.updated_at else None
    return out


# ── clock ────────────────────────────────────────────────────────────────

def zone_for(business, location=None):
    name = (getattr(location, 'timezone', '') or '') or (business.profile or {}).get('timezone') or 'UTC'
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo('UTC')


def local_now(business, location=None):
    return timezone.now().astimezone(zone_for(business, location))


def local_dt(business, location, day, at):
    """An aware datetime for a local date and time at the location."""
    return datetime.combine(day, at, tzinfo=zone_for(business, location))


def parse_day(value, field='date'):
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise RestaurantError('Use a date like 2027-01-31.', fields={field: 'Use a date like 2027-01-31.'})


def parse_clock(value, field='time'):
    if isinstance(value, time):
        return value.replace(second=0, microsecond=0)
    if not isinstance(value, str) or not re.fullmatch(r'([01]\d|2[0-3]):[0-5]\d', value.strip()):
        raise RestaurantError('Use a time like 19:30.', fields={field: 'Use a time like 19:30.'})
    h, m = value.strip().split(':')
    return time(int(h), int(m))


# ── service periods and closures ─────────────────────────────────────────

def _location(business, value, field='location'):
    if value in (None, ''):
        return None
    loc = business.locations.filter(pk=value, status='ACTIVE').first() if str(value).isdigit() else None
    if loc is None:
        raise RestaurantError('Choose one of your locations.', fields={field: 'Unknown location.'})
    return loc


def save_period(business, data, period=None):
    from ..models import Menu, ServicePeriod
    errors = {}
    name = str(data.get('name', period.name if period else '')).strip()
    if not name or len(name) > 60:
        errors['name'] = 'A name of up to 60 characters.'
    days = data.get('days', period.days if period else [])
    if not isinstance(days, list) or not days or any(d not in DAYS for d in days):
        errors['days'] = 'Choose one or more days.'
    try:
        start = parse_clock(data.get('start_time', period.start_time.strftime('%H:%M') if period else ''), 'start_time')
        end = parse_clock(data.get('end_time', period.end_time.strftime('%H:%M') if period else ''), 'end_time')
        if end <= start:
            errors['end_time'] = 'Must be after the start (periods that cross midnight are not supported).'
    except RestaurantError as exc:
        errors.update(exc.fields)
        start = end = None
    max_covers = data.get('max_covers', period.max_covers if period else None)
    if max_covers not in (None, '') and (isinstance(max_covers, bool) or not isinstance(max_covers, int)
                                         or not 1 <= max_covers <= 5000):
        errors['max_covers'] = 'A whole number from 1, or empty for no limit.'
    for key in ('reservable', 'active'):
        if key in data and not isinstance(data[key], bool):
            errors[key] = 'Must be true or false.'
    try:
        location = _location(business, data['location']) if 'location' in data else (period.location if period else None)
    except RestaurantError as exc:
        errors.update(exc.fields)
        location = None
    if errors:
        raise RestaurantError('Please check the highlighted fields.', fields=errors)
    period = period or ServicePeriod(business=business)
    period.name, period.days, period.start_time, period.end_time = name, [d for d in DAYS if d in days], start, end
    period.max_covers = max_covers or None
    period.location = location
    for key in ('reservable', 'active'):
        if key in data:
            setattr(period, key, data[key])
    if 'sort_order' in data and isinstance(data['sort_order'], int):
        period.sort_order = data['sort_order']
    period.save()
    return period


def period_dict(p):
    return {'id': p.pk, 'name': p.name, 'days': p.days, 'start_time': p.start_time.strftime('%H:%M'),
            'end_time': p.end_time.strftime('%H:%M'), 'reservable': p.reservable, 'max_covers': p.max_covers,
            'active': p.active, 'location': p.location_id, 'sort_order': p.sort_order}


def save_closure(business, data):
    from ..models import RestaurantClosure
    errors = {}
    try:
        day = parse_day(data.get('date'))
    except RestaurantError as exc:
        errors.update(exc.fields)
        day = None
    closed = data.get('closed', True)
    if not isinstance(closed, bool):
        errors['closed'] = 'Must be true or false.'
    open_t = close_t = None
    if closed is False:
        try:
            open_t = parse_clock(data.get('open_time'), 'open_time')
            close_t = parse_clock(data.get('close_time'), 'close_time')
            if close_t <= open_t:
                errors['close_time'] = 'Must be after the opening time.'
        except RestaurantError as exc:
            errors.update(exc.fields)
    note = data.get('note') or ''
    if not isinstance(note, str) or len(note) > 200:
        errors['note'] = 'Up to 200 characters.'
    try:
        location = _location(business, data.get('location'))
    except RestaurantError as exc:
        errors.update(exc.fields)
        location = None
    if errors:
        raise RestaurantError('Please check the highlighted fields.', fields=errors)
    return RestaurantClosure.objects.create(business=business, location=location, date=day, closed=closed,
                                            open_time=open_t, close_time=close_t, note=note.strip())


def closure_dict(c):
    return {'id': c.pk, 'date': c.date.isoformat(), 'closed': c.closed,
            'open_time': c.open_time.strftime('%H:%M') if c.open_time else None,
            'close_time': c.close_time.strftime('%H:%M') if c.close_time else None, 'note': c.note,
            'location': c.location_id}


def windows_for(business, location, day, reservable_only=True):
    """[(period, start_dt, end_dt)] the restaurant is serving on a local date
    at a location, after closures and special hours. Periods with no location
    apply to every location."""
    from django.db.models import Q
    from ..models import RestaurantClosure, ServicePeriod
    loc_q = (Q(location__isnull=True) | Q(location=location)) if location else Q(location__isnull=True)
    closure = (RestaurantClosure.objects.filter(business=business, date=day).filter(loc_q)
               .order_by('-location_id').first())          # a location's own entry wins over a business-wide one
    if closure is not None and closure.closed:
        return []
    periods = ServicePeriod.objects.filter(business=business, active=True).filter(loc_q)
    if reservable_only:
        periods = periods.filter(reservable=True)
    key = DAYS[day.weekday()]
    out = []
    for p in periods:
        if key not in (p.days or []):
            continue
        start, end = p.start_time, p.end_time
        if closure is not None:                              # special hours: clip to them
            start, end = max(start, closure.open_time), min(end, closure.close_time)
            if end <= start:
                continue
        out.append((p, local_dt(business, location, day, start), local_dt(business, location, day, end)))
    return sorted(out, key=lambda w: w[1])


def period_at(business, location, moment):
    """The serving period (any, not only reservable) that contains a moment."""
    local = moment.astimezone(zone_for(business, location))
    for period, start, end in windows_for(business, location, local.date(), reservable_only=False):
        if start <= moment < end:
            return period
    return None


def default_location(business):
    return business.locations.filter(status='ACTIVE').order_by('-is_primary', 'pk').first()


def minutes(n):
    return timedelta(minutes=n)
