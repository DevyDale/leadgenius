"""
Orders, the kitchen and payment states (docs/RESTAURANT_OPERATIONS.md
§14-17).

An order is built only from current menu items the backend says are
orderable, with modifier rules checked here. Each line keeps a snapshot
(name, unit price, chosen options), so changing the menu never changes an
existing order. Money comes only from pricing.compute().

Order flow (staff, or the kitchen through line statuses):
  DRAFT -> SUBMITTED -> ACCEPTED -> IN_PREPARATION -> READY -> SERVED -> COMPLETED
  and CANCELLED from any state before SERVED.
Line flow (kitchen): PENDING -> PREPARING -> READY -> SERVED, or CANCELLED.
The first line started moves an accepted order to IN_PREPARATION; when every
remaining line is ready the order becomes READY.

Payment status is derived only from PaymentRecords. With no payment provider
connected, a payment exists only when a staff member with the payments duty
records one received outside LeadGenius (cash, own card terminal, mobile
money...): offline=True, verified=False, with who recorded it. Nothing marks
an order paid otherwise; PENDING and FAILED are reserved for a future
provider integration. A refund is likewise only a record of money a person
gave back offline - nothing here moves money.
"""
import secrets
from datetime import timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from . import RestaurantError, config, notify, pricing
from .menu import _text, item_state, money

FLOW = {
    'DRAFT': ('SUBMITTED', 'CANCELLED'),
    'SUBMITTED': ('ACCEPTED', 'CANCELLED'),
    'ACCEPTED': ('IN_PREPARATION', 'READY', 'CANCELLED'),
    'IN_PREPARATION': ('READY', 'CANCELLED'),
    'READY': ('SERVED', 'CANCELLED'),
    'SERVED': ('COMPLETED',),
    'COMPLETED': (), 'CANCELLED': (),
}
LINE_FLOW = {
    'PENDING': ('PREPARING', 'READY', 'CANCELLED'),
    'PREPARING': ('READY', 'CANCELLED'),
    'READY': ('SERVED', 'PREPARING'),
    'SERVED': (), 'CANCELLED': (),
}
KITCHEN_STATES = ('ACCEPTED', 'IN_PREPARATION', 'READY')
LIVE = ('SUBMITTED', 'ACCEPTED', 'IN_PREPARATION', 'READY', 'SERVED')
PUBLIC_SOURCES = ('CUSTOMER_PAGE', 'PORTAL', 'APP')
OFFLINE_METHODS = ('CASH', 'CARD_TERMINAL', 'MOBILE_MONEY', 'BANK_TRANSFER', 'OTHER')
MAX_LINES = 50
MAX_QTY = 50
ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
CUSTOMER_EVENT = {'ACCEPTED': 'ORDER_ACCEPTED', 'IN_PREPARATION': 'ORDER_PREPARING', 'READY': 'ORDER_READY',
                  'COMPLETED': 'ORDER_COMPLETED', 'CANCELLED': 'ORDER_CANCELLED'}


def _reference():
    from ..models import Order
    for _ in range(10):
        ref = 'K' + ''.join(secrets.choice(ALPHABET) for _ in range(7))
        if not Order.objects.filter(reference=ref).exists():
            return ref
    raise RuntimeError('Could not allocate an order reference')


def _event(order, kind, actor, user=None, from_status='', to_status='', note='', data=None):
    from ..models import OrderEvent
    return OrderEvent.objects.create(business_id=order.business_id, order=order, kind=kind, actor=actor, user=user,
                                     from_status=from_status, to_status=to_status, note=(note or '')[:500],
                                     data=data or {})


# ── lines ────────────────────────────────────────────────────────────────

def resolve_lines(business, raw, *, location=None, public=False, moment=None):
    """Validate requested lines against the live menu. Returns a list of
    dicts: item, name, unit_price, deltas, modifiers (snapshot), quantity,
    note, station. Raises RestaurantError naming the problem line."""
    from ..models import MenuItem, ModifierOption
    if not isinstance(raw, list) or not raw:
        raise RestaurantError('Add at least one item.', fields={'lines': 'Add at least one item.'})
    if len(raw) > MAX_LINES:
        raise RestaurantError(f'At most {MAX_LINES} lines per order.', fields={'lines': 'Too many lines.'})
    ids = [r.get('item') for r in raw if isinstance(r, dict)]
    items = {i.pk: i for i in MenuItem.objects.filter(business=business, pk__in=[i for i in ids if isinstance(i, int)])
             .select_related('category__menu', 'station')
             .prefetch_related('modifier_groups__options', 'service_periods', 'category__menu__service_periods')}
    out = []
    settings_currency = config.get(business).currency
    for n, r in enumerate(raw, 1):
        label = f'Line {n}'
        if not isinstance(r, dict) or not isinstance(r.get('item'), int) or r['item'] not in items:
            raise RestaurantError(f'{label}: unknown menu item.', 'bad_item', fields={'lines': f'{label}: unknown item.'})
        item = items[r['item']]
        menu = item.category.menu
        if public and (not menu.visible or (menu.location_id and location and menu.location_id != location.pk)):
            raise RestaurantError(f'{item.name} is not on the menu here.', 'bad_item')
        ok, reason = item_state(item, business, location, moment)
        if not ok:
            from .menu import STATE_TEXT
            raise RestaurantError(f'{item.name}: {STATE_TEXT.get(reason, "not available").lower()}.', 'unavailable',
                                  409, data={'item': item.pk, 'reason': reason})
        qty = r.get('quantity', 1)
        if isinstance(qty, bool) or not isinstance(qty, int) or not 1 <= qty <= MAX_QTY:
            raise RestaurantError(f'{label}: a quantity from 1 to {MAX_QTY}.', fields={'lines': 'Bad quantity.'})
        chosen = r.get('options') or []
        if not isinstance(chosen, list) or any(isinstance(o, bool) or not isinstance(o, int) for o in chosen) \
                or len(set(chosen)) != len(chosen):
            raise RestaurantError(f'{label}: choose options by id, once each.', fields={'lines': 'Bad options.'})
        groups = list(item.modifier_groups.all())
        valid = {o.pk: (g, o) for g in groups for o in g.options.all()}
        if any(o not in valid for o in chosen):
            raise RestaurantError(f'{item.name}: that option does not belong to this item.', 'bad_option')
        snapshot, deltas = [], []
        for g in groups:
            picked = [valid[o][1] for o in chosen if valid[o][0].pk == g.pk]
            if len(picked) < g.min_select:
                raise RestaurantError(f'{item.name}: choose at least {g.min_select} for "{g.name}".', 'options_required')
            if len(picked) > g.max_select:
                raise RestaurantError(f'{item.name}: choose at most {g.max_select} for "{g.name}".', 'too_many_options')
            for o in picked:
                if not o.available:
                    raise RestaurantError(f'{item.name}: "{o.name}" is not available.', 'unavailable', 409)
                snapshot.append({'group': g.name, 'option': o.pk, 'name': o.name, 'price_delta': pricing.fmt(o.price_delta, settings_currency)})
                deltas.append(o.price_delta)
        note = r.get('note') or ''
        if not isinstance(note, str) or len(note) > 300:
            raise RestaurantError(f'{label}: a note of up to 300 characters.', fields={'lines': 'Note too long.'})
        out.append({'item': item, 'name': item.name, 'unit_price': item.price, 'deltas': deltas,
                    'modifiers': snapshot, 'quantity': qty, 'note': note.strip(), 'station': item.station})
    return out


def _priced(business, resolved, order_type, discount=None, settings=None):
    settings = settings or config.get(business)
    return pricing.compute([(r['unit_price'], r['deltas'], r['quantity']) for r in resolved], settings=settings,
                           order_type=order_type, discount=discount)


def quote(business, data, *, public=False, staff=False):
    """Price a basket without saving it."""
    settings = config.get(business)
    location = _location(business, data)
    order_type = _order_type(settings, data, public)
    resolved = resolve_lines(business, data.get('lines'), location=location, public=public)
    discount = data.get('discount') if staff else None
    amounts = _priced(business, resolved, order_type, discount, settings)
    return {'currency': amounts['currency'], 'order_type': order_type,
            'lines': [{'item': r['item'].pk, 'name': r['name'], 'quantity': r['quantity'],
                       'unit_price': pricing.fmt(unit, amounts['currency']), 'modifiers': r['modifiers'],
                       'line_total': pricing.fmt(total, amounts['currency'])}
                      for r, (unit, total) in zip(resolved, amounts['lines'])],
            **pricing.as_text({k: amounts[k] for k in ('subtotal', 'discount_total', 'service_charge', 'tax_total',
                                                       'total')}, amounts['currency']),
            'pricing': amounts['pricing']}


def _location(business, data):
    loc = config.default_location(business)
    if data.get('location') not in (None, ''):
        loc = config._location(business, data['location'])
    return loc


def _order_type(settings, data, public):
    order_type = data.get('order_type') or ('TAKEAWAY' if public else 'DINE_IN')
    allowed = settings.order_types or []
    if order_type not in config.ORDER_TYPES or order_type not in allowed:
        raise RestaurantError('This restaurant does not take that kind of order.', 'bad_type',
                              fields={'order_type': 'Not offered.'})
    if public and order_type == 'DINE_IN':
        raise RestaurantError('Dine-in orders are taken at the table.', 'bad_type',
                              fields={'order_type': 'Choose takeaway or collection.'})
    return order_type


def _next_number(business):
    from ..models import Order, RestaurantSettings
    RestaurantSettings.objects.select_for_update().filter(business=business).first()   # serialises numbering
    n = Order.objects.filter(business=business).count() + 1
    while Order.objects.filter(business=business, number=str(n)).exists():
        n += 1
    return str(n)


def create(business, data, *, source, actor, user=None, customer=None, conversation=None, access=None):
    """Create an order. Returns (order, created, access_token|None)."""
    from ..models import DiningSession, Order, OrderLine
    if not isinstance(data, dict):
        raise RestaurantError('Send the order details.')
    settings = config.get(business)
    public = source in PUBLIC_SOURCES or actor == 'AI'
    staff = actor == 'STAFF'
    if not settings.orders_enabled:
        raise RestaurantError('This restaurant is not taking orders through LeadGenius.', 'orders_off', 409)
    if public and not settings.online_orders_enabled:
        raise RestaurantError('This restaurant is not taking online orders.', 'online_orders_off', 409)
    key = str(data.get('idempotency_key') or '')[:64]
    if key:
        existing = Order.objects.filter(business=business, idempotency_key=key).first()
        if existing is not None:
            return existing, False, None
    errors = {}
    try:
        location = _location(business, data)
    except RestaurantError as exc:
        errors.update(exc.fields)
        location = None
    order_type = _order_type(settings, data, public)
    name = _text(data, 'name', 150, errors, required=public)
    phone = _text(data, 'phone', 40, errors)
    email = _text(data, 'email', 254, errors)
    notes = _text(data, 'notes', 500, errors)
    if email and '@' not in email:
        errors['email'] = 'Enter a valid email address.'
    if public and not phone and not email:
        errors['phone'] = 'Give a phone number or an email address.'
    pickup = None
    if order_type != 'DINE_IN' and data.get('pickup_at'):
        try:
            day = config.parse_day(str(data['pickup_at'])[:10])
            pickup = config.local_dt(business, location, day, config.parse_clock(str(data['pickup_at'])[11:16]))
        except (RestaurantError, IndexError):
            errors['pickup_at'] = 'Use a date and time like 2027-01-31T12:30.'
        else:
            earliest = timezone.now() + timedelta(minutes=settings.kitchen_delay_minutes)
            if pickup < earliest - timedelta(minutes=1):
                errors['pickup_at'] = f'At least {settings.kitchen_delay_minutes} minutes from now.'
            elif pickup > timezone.now() + timedelta(days=7):
                errors['pickup_at'] = 'Within the next 7 days.'
    session = None
    if data.get('session') not in (None, ''):
        if not staff:
            errors['session'] = 'Not allowed.'
        else:
            session = DiningSession.objects.filter(business=business, pk=data['session'], status='SEATED').first() \
                if str(data['session']).isdigit() else None
            if session is None:
                errors['session'] = 'Unknown or ended table session.'
    if errors:
        raise RestaurantError('Please check the highlighted fields.', fields=errors)
    resolved = resolve_lines(business, data.get('lines'), location=location, public=public)
    discount = data.get('discount') if staff else None
    reason = ''
    if discount:
        reason = str(data.get('discount_reason') or '').strip()[:200]
        if not reason:
            raise RestaurantError('Give a reason for the discount.', fields={'discount_reason': 'Required.'})
    amounts = _priced(business, resolved, order_type, discount, settings)
    status = 'DRAFT' if staff and data.get('draft') is True else 'SUBMITTED'
    now = timezone.now()
    token = None
    try:
        with transaction.atomic():
            if customer is None and source in PUBLIC_SOURCES:
                from .reservations import _customer
                customer = _customer(business, name, phone, email, location, access)
            if customer is None and session is not None:
                customer = session.customer
            order = Order.objects.create(
                business=business, location=location, number=_next_number(business), reference=_reference(),
                order_type=order_type, customer=customer, session=session,
                reservation=session.reservation if session else None, conversation=conversation,
                name=name or (session.name if session else ''), phone=phone, email=email, pickup_at=pickup,
                notes=notes, status=status, payment_status='UNPAID', currency=amounts['currency'],
                subtotal=amounts['subtotal'], discount_total=amounts['discount_total'], discount_reason=reason,
                service_charge=amounts['service_charge'], tax_total=amounts['tax_total'], total=amounts['total'],
                pricing=amounts['pricing'], source=source, idempotency_key=key, created_by=user if staff else None,
                submitted_at=now if status == 'SUBMITTED' else None)
            for r, (unit, total) in zip(resolved, amounts['lines']):
                OrderLine.objects.create(business=business, order=order, menu_item=r['item'], name=r['name'],
                                         unit_price=unit, modifiers=r['modifiers'], quantity=r['quantity'],
                                         line_total=total, note=r['note'], station=r['station'])
            _event(order, 'CREATED', actor, user, to_status=status, data={'source': source})
            if source in PUBLIC_SOURCES and (access is None or access.scope != 'PORTAL'):
                from ..experience import access as access_service
                token, row = access_service.issue(business, 'REQUEST', 'SUBMISSION', customer=customer)
                row.order = order
                row.save(update_fields=['order'])
    except IntegrityError:
        if key:
            existing = Order.objects.filter(business=business, idempotency_key=key).first()
            if existing is not None:
                return existing, False, None
        raise
    return order, True, token


def _lock(order):
    from ..models import Order
    return Order.objects.select_for_update(of=('self',)).select_related('business').get(pk=order.pk)


def replace_lines(order, data, *, user):
    """Staff change the items (or discount) before the kitchen starts and
    before any payment."""
    from ..models import OrderLine
    with transaction.atomic():
        order = _lock(order)
        if order.status not in ('DRAFT', 'SUBMITTED', 'ACCEPTED') or \
                order.lines.exclude(kitchen_status__in=('PENDING', 'CANCELLED')).exists():
            raise RestaurantError('The kitchen has started this order; add a new order instead.', 'not_allowed', 409)
        if order.payments.exists():
            raise RestaurantError('Payments are recorded on this order; it cannot be repriced.', 'paid', 409)
        resolved = resolve_lines(order.business, data.get('lines'), location=order.location)
        discount = data.get('discount')
        reason = str(data.get('discount_reason') or '').strip()[:200]
        if discount and not reason:
            raise RestaurantError('Give a reason for the discount.', fields={'discount_reason': 'Required.'})
        amounts = _priced(order.business, resolved, order.order_type, discount)
        before = str(order.total)
        order.lines.all().delete()
        for r, (unit, total) in zip(resolved, amounts['lines']):
            OrderLine.objects.create(business=order.business, order=order, menu_item=r['item'], name=r['name'],
                                     unit_price=unit, modifiers=r['modifiers'], quantity=r['quantity'],
                                     line_total=total, note=r['note'], station=r['station'])
        for k in ('subtotal', 'discount_total', 'service_charge', 'tax_total', 'total', 'pricing'):
            setattr(order, k, amounts[k])
        order.discount_reason = reason if discount else ''
        order.save()
        _event(order, 'LINES', 'STAFF', user, data={'total_before': before, 'total_after': str(order.total)})
    return order


def transition(order, to_status, *, actor, user=None, reason=''):
    with transaction.atomic():
        order = _lock(order)
        current = order.status
        if to_status == current:
            return order
        if to_status not in FLOW.get(current, ()):
            raise RestaurantError(f'An order that is {order.get_status_display().lower()} cannot become '
                                  f'{dict(type(order).STATUS_CHOICES).get(to_status, to_status).lower()}.',
                                  'not_allowed', 409)
        if actor in ('CUSTOMER', 'AI') and not (to_status == 'CANCELLED' and current in ('DRAFT', 'SUBMITTED')):
            raise RestaurantError('Only the restaurant can change this order now.', 'forbidden', 403)
        now = timezone.now()
        order.status = to_status
        stamp = {'SUBMITTED': 'submitted_at', 'ACCEPTED': 'accepted_at', 'READY': 'ready_at',
                 'COMPLETED': 'completed_at', 'CANCELLED': 'cancelled_at'}.get(to_status)
        fields = ['status', 'updated_at']
        if stamp:
            setattr(order, stamp, now)
            fields.append(stamp)
        if to_status == 'CANCELLED':
            order.cancellation_reason = (reason or '')[:300]
            fields.append('cancellation_reason')
            order.lines.exclude(kitchen_status='SERVED').update(kitchen_status='CANCELLED')
        if to_status == 'READY':
            order.lines.filter(kitchen_status__in=('PENDING', 'PREPARING')).update(kitchen_status='READY', ready_at=now)
        if to_status == 'SERVED':
            order.lines.filter(kitchen_status__in=('PENDING', 'PREPARING', 'READY')).update(kitchen_status='SERVED')
        order.save(update_fields=fields)
        _event(order, 'STATUS', actor, user, current, to_status, note=reason)
        if to_status in CUSTOMER_EVENT:
            notify.order_event(order, CUSTOMER_EVENT[to_status])
    return order


def set_line_status(line, to_status, *, user):
    """The kitchen moves one line; the order follows."""
    from ..models import OrderLine
    with transaction.atomic():
        order = _lock(line.order)
        line = OrderLine.objects.select_for_update().get(pk=line.pk)
        if order.status not in KITCHEN_STATES:
            raise RestaurantError('Accept the order before the kitchen works on it.', 'not_accepted', 409)
        current = line.kitchen_status
        if to_status == current:
            return line
        if to_status not in LINE_FLOW.get(current, ()):
            raise RestaurantError('That change is not possible for this item.', 'not_allowed', 409)
        now = timezone.now()
        line.kitchen_status = to_status
        if to_status == 'PREPARING' and not line.started_at:
            line.started_at = now
        if to_status == 'READY':
            line.ready_at = now
        line.save(update_fields=['kitchen_status', 'started_at', 'ready_at'])
        _event(order, 'LINE', 'STAFF', user, current, to_status, data={'line': line.pk, 'name': line.name})
        _roll_up(order, user)
        type(order).objects.filter(pk=order.pk).update(updated_at=now)   # the kitchen board's change marker
    return line


def _roll_up(order, user):
    states = list(order.lines.values_list('kitchen_status', flat=True))
    remaining = [s for s in states if s != 'CANCELLED']
    target = None
    if remaining and all(s in ('READY', 'SERVED') for s in remaining) and order.status in ('ACCEPTED', 'IN_PREPARATION'):
        target = 'READY'
    elif order.status == 'ACCEPTED' and any(s in ('PREPARING', 'READY') for s in remaining):
        target = 'IN_PREPARATION'
    elif order.status == 'READY' and any(s in ('PENDING', 'PREPARING') for s in remaining):
        target = 'IN_PREPARATION'          # a line was sent back
    if not remaining and order.status in KITCHEN_STATES:
        target = None                       # all cancelled: staff decide (cancel the order)
    if target:
        current = order.status
        order.status = target
        fields = ['status', 'updated_at']
        if target == 'READY':
            order.ready_at = timezone.now()
            fields.append('ready_at')
        order.save(update_fields=fields)
        _event(order, 'STATUS', 'SYSTEM', None, current, target, note='Kitchen progress')
        if target in CUSTOMER_EVENT and not (target == 'IN_PREPARATION' and current == 'READY'):
            notify.order_event(order, CUSTOMER_EVENT[target])


# ── payments ─────────────────────────────────────────────────────────────

def _totals(order):
    paid = order.payments.filter(kind='PAYMENT').aggregate(s=Sum('amount'))['s'] or Decimal('0')
    refunded = order.payments.filter(kind='REFUND').aggregate(s=Sum('amount'))['s'] or Decimal('0')
    return paid, refunded


def payment_status_for(total, paid, refunded):
    if refunded > 0:
        return 'REFUNDED' if refunded >= paid else 'PARTIALLY_REFUNDED'
    if paid <= 0:
        return 'UNPAID'
    return 'PAID' if paid >= total else 'PARTIALLY_PAID'


def record_payment(order, data, *, user, kind='PAYMENT'):
    """A staff member records money received (or given back) outside
    LeadGenius. This is a record, not a transaction: offline=True,
    verified=False."""
    from ..models import PaymentRecord
    errors = {}
    method = data.get('method')
    if method not in OFFLINE_METHODS:
        errors['method'] = 'Choose cash, card terminal, mobile money, bank transfer or other.'
    amount = money(data.get('amount'), 'amount', errors)
    reference = _text(data, 'reference', 100, errors)
    note = _text(data, 'note', 300, errors)
    if amount is not None and amount <= 0:
        errors['amount'] = 'Must be more than zero.'
    if errors:
        raise RestaurantError('Please check the highlighted fields.', fields=errors)
    with transaction.atomic():
        order = _lock(order)
        if amount != amount.quantize(pricing.quantum(order.currency)):
            raise RestaurantError('Too many decimals for this currency.', fields={'amount': 'Too many decimals.'})
        paid, refunded = _totals(order)
        if kind == 'PAYMENT':
            if order.status in ('DRAFT', 'CANCELLED'):
                raise RestaurantError('Payments can be recorded only on a live order.', 'not_allowed', 409)
            outstanding = order.total - paid + refunded
            if amount > outstanding:
                raise RestaurantError(f'Only {pricing.fmt(outstanding, order.currency)} {order.currency} is outstanding.',
                                      'overpaid', 409,
                                      fields={'amount': 'More than is owed.'})
        else:
            if amount > paid - refunded:
                raise RestaurantError('A refund cannot be more than what was paid.', 'over_refund', 409,
                                      fields={'amount': 'More than was paid.'})
            if not note:
                raise RestaurantError('Say why the money was given back.', fields={'note': 'Required.'})
        PaymentRecord.objects.create(business=order.business, order=order, kind=kind, method=method, amount=amount,
                                     currency=order.currency, reference=reference, offline=True, verified=False,
                                     recorded_by=user, note=note)
        paid, refunded = _totals(order)
        before = order.payment_status
        order.payment_status = payment_status_for(order.total, paid, refunded)
        order.amount_paid = paid - refunded
        order.save(update_fields=['payment_status', 'amount_paid', 'updated_at'])
        _event(order, 'PAYMENT' if kind == 'PAYMENT' else 'REFUND', 'STAFF', user, before, order.payment_status,
               note=note, data={'amount': str(amount), 'method': method, 'offline': True, 'verified': False})
    return order


# ── output ───────────────────────────────────────────────────────────────

def line_dict(line, currency=None):
    currency = currency or line.order.currency
    return {'id': line.pk, 'name': line.name, 'quantity': line.quantity,
            'unit_price': pricing.fmt(line.unit_price, currency), 'modifiers': line.modifiers,
            'line_total': pricing.fmt(line.line_total, currency), 'note': line.note,
            'station': line.station.name if line.station_id else None, 'station_id': line.station_id,
            'kitchen_status': line.kitchen_status, 'kitchen_label': line.get_kitchen_status_display(),
            'allowed': list(LINE_FLOW.get(line.kitchen_status, ())),
            'started_at': line.started_at.isoformat() if line.started_at else None,
            'ready_at': line.ready_at.isoformat() if line.ready_at else None}


def _money(order):
    return {k: pricing.fmt(getattr(order, k), order.currency)
            for k in ('subtotal', 'discount_total', 'service_charge', 'tax_total', 'total', 'amount_paid')}


def staff_dict(order, detail=False):
    d = {'id': order.pk, 'number': order.number, 'reference': order.reference, 'order_type': order.order_type,
         'type_label': order.get_order_type_display(), 'status': order.status,
         'status_label': order.get_status_display(), 'payment_status': order.payment_status,
         'payment_label': order.get_payment_status_display(), 'currency': order.currency, **_money(order),
         'discount_reason': order.discount_reason, 'name': order.name, 'phone': order.phone, 'email': order.email,
         'pickup_at': order.pickup_at.isoformat() if order.pickup_at else None, 'notes': order.notes,
         'source': order.source, 'session': order.session_id, 'customer': order.customer_id,
         'location': order.location_id, 'allowed': list(FLOW.get(order.status, ())),
         'created_at': order.created_at.isoformat(),
         'submitted_at': order.submitted_at.isoformat() if order.submitted_at else None,
         'tables': [a.table.number for a in order.session.allocations.filter(active=True).select_related('table')]
         if order.session_id else []}
    if detail:
        d['lines'] = [line_dict(line, order.currency) for line in order.lines.select_related('station').order_by('pk')]
        d['pricing'] = order.pricing
        d['payments'] = [{'kind': p.kind, 'method': p.method, 'method_label': p.get_method_display(),
                          'amount': pricing.fmt(p.amount, p.currency), 'reference': p.reference, 'offline': p.offline,
                          'verified': p.verified, 'note': p.note, 'at': p.created_at.isoformat(),
                          'recorded_by': (p.recorded_by.get_full_name() or p.recorded_by.username)
                          if p.recorded_by_id else None} for p in order.payments.select_related('recorded_by')]
        d['events'] = [{'kind': e.kind, 'from': e.from_status, 'to': e.to_status, 'actor': e.actor, 'note': e.note,
                        'data': e.data, 'at': e.created_at.isoformat(),
                        'user': (e.user.get_full_name() or e.user.username) if e.user_id else None}
                       for e in order.events.select_related('user').order_by('pk')]
    return d


def customer_dict(order):
    return {'reference': order.reference, 'order_type': order.order_type, 'type_label': order.get_order_type_display(),
            'status': order.status, 'status_label': order.get_status_display(),
            'payment_status': order.payment_status, 'payment_label': order.get_payment_status_display(),
            'currency': order.currency, **{k: v for k, v in _money(order).items() if k != 'amount_paid'},
            'pricing': order.pricing, 'pickup_at': order.pickup_at.isoformat() if order.pickup_at else None,
            'can_cancel': order.status in ('DRAFT', 'SUBMITTED'), 'created_at': order.created_at.isoformat(),
            'lines': [{'name': line.name, 'quantity': line.quantity, 'modifiers': [m['name'] for m in line.modifiers],
                       'line_total': pricing.fmt(line.line_total, order.currency), 'note': line.note}
                      for line in order.lines.order_by('pk')],
            'payment_note': 'Pay at the restaurant. Online payment is not available.'}


def kitchen_board(business, *, location=None, station=None):
    """Orders the kitchen is working on, oldest first, lines filtered to a
    station. `version` changes whenever any order changes, so a polling
    screen can skip redrawing."""
    from ..models import Order
    settings = config.get(business)
    qs = Order.objects.filter(business=business, status__in=KITCHEN_STATES).prefetch_related('lines__station')
    if location is not None:
        qs = qs.filter(location=location)
    changed = timezone.now()
    out = []
    late_after = timedelta(minutes=settings.kitchen_delay_minutes)
    now = timezone.now()
    for order in qs.order_by('accepted_at', 'pk'):
        lines = [line for line in order.lines.all() if station is None or line.station_id == station]
        if not lines:
            continue
        started = order.accepted_at or order.submitted_at or order.created_at
        out.append({'id': order.pk, 'number': order.number, 'order_type': order.order_type,
                    'type_label': order.get_order_type_display(), 'status': order.status,
                    'name': order.name, 'notes': order.notes,
                    'tables': [a.table.number for a in order.session.allocations.filter(active=True)
                               .select_related('table')] if order.session_id else [],
                    'pickup_at': order.pickup_at.isoformat() if order.pickup_at else None,
                    'accepted_at': started.isoformat(), 'minutes': int((now - started).total_seconds() // 60),
                    'late': order.status != 'READY' and now - started > late_after,
                    'lines': [line_dict(line, order.currency) for line in sorted(lines, key=lambda x: x.pk)]})
    last = Order.objects.filter(business=business).order_by('-updated_at').values_list('updated_at', flat=True).first()
    version = f'{int(last.timestamp() * 1_000_000)}-{len(out)}' if last else '0'
    return {'orders': out, 'version': version, 'at': changed.isoformat()}
