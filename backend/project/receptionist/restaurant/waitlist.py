"""
The waitlist (docs/RESTAURANT_OPERATIONS.md §11).

Guests wait for a table on a date (today for people at the door). Being on
the waitlist is never a booking. Staff see, for each waiting party, whether
a table is free right now and the nearest bookable times; they decide whom
to tell or seat. Telling a guest goes through customer notifications (sent
only when a channel is really connected - otherwise staff call them).
"""
from django.db import transaction
from django.utils import timezone

from . import RestaurantError, availability, config, notify
from .menu import _text

FLOW = {
    'WAITING': ('NOTIFIED', 'SEATED', 'CANCELLED', 'EXPIRED'),
    'NOTIFIED': ('WAITING', 'SEATED', 'CANCELLED', 'EXPIRED'),
    'SEATED': (), 'CANCELLED': (), 'EXPIRED': (),
}
ACTIVE = ('WAITING', 'NOTIFIED')


def join(business, data, *, source, actor, user=None, customer=None, conversation=None, access=None):
    from ..models import WaitlistEntry
    staff = actor == 'STAFF'
    settings = config.get(business)
    if not settings.waitlist_enabled:
        raise RestaurantError('This restaurant is not keeping a waitlist at the moment.', 'waitlist_off', 409)
    errors = {}
    name = _text(data, 'name', 150, errors, required=True)
    phone = _text(data, 'phone', 40, errors)
    email = _text(data, 'email', 254, errors)
    if not staff and not phone and not email:
        errors['phone'] = 'Give a phone number or an email address.'
    location = config.default_location(business)
    try:
        if data.get('location') not in (None, ''):
            location = config._location(business, data['location'])
    except RestaurantError as exc:
        errors.update(exc.fields)
    party = data.get('party_size')
    if isinstance(party, str) and party.strip().isdigit():
        party = int(party)
    if isinstance(party, bool) or not isinstance(party, int) or not 1 <= party <= 200:
        errors['party_size'] = 'A whole number of guests.'
    elif party > settings.max_party_size and not staff:
        errors['party_size'] = f'Up to {settings.max_party_size} guests.'
    today = config.local_now(business, location).date()
    try:
        day = config.parse_day(data['date']) if data.get('date') else today
        if day < today:
            errors['date'] = 'That date has passed.'
    except RestaurantError as exc:
        errors.update(exc.fields)
        day = today
    preferred = None
    if data.get('time'):
        try:
            preferred = config.parse_clock(data['time'])
        except RestaurantError as exc:
            errors.update(exc.fields)
    notify_by = data.get('notify_by') or ''
    if notify_by not in ('', 'EMAIL', 'SMS'):
        errors['notify_by'] = 'EMAIL, SMS or empty.'
    elif notify_by == 'EMAIL' and not email or notify_by == 'SMS' and not phone:
        errors['notify_by'] = 'Give the contact detail for this.'
    if errors:
        raise RestaurantError('Please check the highlighted fields.', fields=errors)
    with transaction.atomic():
        if customer is None and source in ('CUSTOMER_PAGE', 'PORTAL'):
            from .reservations import _customer
            customer = _customer(business, name, phone, email, location, access)
        return WaitlistEntry.objects.create(
            business=business, location=location, customer=customer, conversation=conversation, name=name,
            phone=phone, email=email, party_size=party, date=day, preferred_time=preferred, notify_by=notify_by,
            source=source, created_by=user if staff else None)


def set_status(entry, to_status, *, user=None, actor='STAFF', outcome=''):
    from ..models import WaitlistEntry
    with transaction.atomic():
        entry = WaitlistEntry.objects.select_for_update().get(pk=entry.pk)
        if to_status == entry.status:
            return entry
        if to_status not in FLOW.get(entry.status, ()):
            raise RestaurantError('That change is not possible for this waitlist entry.', 'not_allowed', 409)
        if actor != 'STAFF' and to_status != 'CANCELLED':
            raise RestaurantError('Only the restaurant can do that.', 'forbidden', 403)
        entry.status = to_status
        if outcome:
            entry.outcome = outcome[:300]
        entry.save(update_fields=['status', 'outcome', 'updated_at'])
        if to_status == 'NOTIFIED':
            notify.waitlist_event(entry, f'A table for {entry.party_size} is free now at {entry.business.name}. '
                                         'Please come to the host stand or reply to keep your place.')
    return entry


def options(entry):
    """What could be offered now: a table free right away (today) and the
    nearest bookable times on the date. Computed, never stored."""
    business, location = entry.business, entry.location
    now_units = []
    if entry.date == config.local_now(business, location).date():
        now_units = availability.free_tables_now(business, location, entry.party_size)
    try:
        times = availability.slots(business, location, entry.date, entry.party_size, staff=True)
    except RestaurantError:
        times = []
    if entry.preferred_time:
        wanted = config.local_dt(business, location, entry.date, entry.preferred_time)
        times = sorted(availability.nearest(times, wanted), key=lambda s: s.start)
    else:
        times = times[:3]
    return {'free_now': [{'label': u.label, 'tables': u.table_ids, 'seats': u.max_seats} for u in now_units[:3]],
            'times': [availability.slot_dict(s) for s in times]}


def entry_dict(entry, with_options=False):
    d = {'id': entry.pk, 'name': entry.name, 'phone': entry.phone, 'email': entry.email,
         'party_size': entry.party_size, 'date': entry.date.isoformat(),
         'time': entry.preferred_time.strftime('%H:%M') if entry.preferred_time else None,
         'status': entry.status, 'status_label': entry.get_status_display(), 'notify_by': entry.notify_by,
         'priority': entry.priority, 'outcome': entry.outcome, 'source': entry.source,
         'reservation': entry.reservation.reference if entry.reservation_id else None,
         'waiting_minutes': int((timezone.now() - entry.created_at).total_seconds() // 60),
         'joined_at': entry.created_at.isoformat(), 'allowed': list(FLOW.get(entry.status, ()))}
    if with_options and entry.status in ACTIVE:
        d['options'] = options(entry)
    return d


def customer_dict(entry):
    from ..models import WaitlistEntry
    ahead = WaitlistEntry.objects.filter(business=entry.business, location=entry.location, date=entry.date,
                                         status__in=ACTIVE, created_at__lt=entry.created_at).count() \
        if entry.status in ACTIVE else None
    return {'id': entry.pk, 'status': entry.status, 'status_label': entry.get_status_display(),
            'party_size': entry.party_size, 'date': entry.date.isoformat(), 'ahead': ahead,
            'note': 'Being on the waitlist is not a reservation.'}
