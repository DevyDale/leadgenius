"""
Phase 6 restaurant tools for the AI (docs/RESTAURANT_OPERATIONS.md §19).

Each tool calls the restaurant services - the same code the website, the
app and the team use. The AI never decides availability, prices, totals or
statuses: it passes what the customer said and reports what came back.

* get_menu                  - dishes, prices, options, dietary labels and the
                              allergens the restaurant stated (never inferred)
* check_table_availability  - free times for a party on a date
* create_reservation        - books a table only if one is free; the result
                              says CONFIRMED or PENDING (restaurant confirms)
* get_reservation_status    - a reservation made in this conversation / by
                              this customer
* cancel_reservation        - within the restaurant's cancellation cut-off
* reschedule_reservation    - only to a time the engine offers
* join_waitlist             - a place on the waitlist (never a booking)
* create_order              - a takeaway / collection order when the
                              restaurant takes online orders; priced by the
                              backend, accepted only by the restaurant
"""
import re

from django.db.models import Q

from .handlers import ToolFailure
from .registry import ToolSpec, register

RESTAURANT = ('restaurant',)


def _fail(exc):
    message = exc.message
    alternatives = (exc.data or {}).get('alternatives') or []
    if alternatives and 'Free times' not in message:
        message += ' Free times that day: ' + ', '.join(a['time'] for a in alternatives) + '.'
    if exc.fields:
        message += ' ' + ' '.join(f'{k}: {v}' for k, v in exc.fields.items())
    raise ToolFailure(exc.code if exc.code != 'invalid' else 'invalid_details', message[:500])


def _call(fn, *args, **kwargs):
    from ..restaurant import RestaurantError
    try:
        return fn(*args, **kwargs)
    except RestaurantError as exc:
        _fail(exc)


def _customer(context):
    conversation = context.conversation
    return conversation.customer if conversation is not None and conversation.customer_id else None


def _own_reservation(context, reference):
    """A reservation the AI may act on: made in this conversation or by this
    conversation's customer. Anything else is 'not found'."""
    from ..models import Reservation
    ref = str(reference or '').strip().upper()
    if not re.fullmatch(r'[A-Z0-9]{4,12}', ref):
        raise ToolFailure('not_found', 'No reservation with that reference was made in this conversation.')
    scope = Q(conversation=context.conversation)
    customer = _customer(context)
    if customer is not None:
        scope |= Q(customer=customer)
    res = Reservation.objects.filter(scope, business=context.business, reference=ref).first()
    if res is None:
        raise ToolFailure('not_found', 'No reservation with that reference was made in this conversation.')
    return res


def _res_data(res):
    from ..restaurant import reservations
    d = reservations.customer_dict(res)
    return {k: d[k] for k in ('reference', 'status', 'status_label', 'confirmed', 'date', 'time', 'party_size',
                              'can_cancel', 'change_until')}


def price_text(price, currency):
    """'UGX 25,000' / 'USD 12.50': the exact words to quote. The model was
    seen live writing '₦25,000 (UGX)' from a bare amount and code (production
    readiness audit AI-02), so the text is built here, not by the model."""
    from decimal import Decimal, InvalidOperation
    if price in (None, ''):
        return None
    try:
        return f'{currency} {Decimal(str(price)):,}'
    except (InvalidOperation, ValueError):
        return f'{currency} {price}'


def get_menu(context, args):
    from ..restaurant import config, menu
    business = context.business
    loc = config.default_location(business)
    query = args.get('query', '')
    items = menu.find_items(business, query, loc, limit=15)
    # AI reliability overhaul: a search word that is not in any name or
    # description ("fish" for Grilled Tilapia, "vegetarian", "spicy") used to
    # return nothing, and the AI told the customer the dish did not exist.
    # Now the whole menu comes back, marked as not matched by name, so the
    # answer is decided from the real items, allergens and dietary labels.
    matched_by_name = bool(items) or not query
    if not items and query:
        items = menu.find_items(business, '', loc, limit=40)
    currency = config.get(business).currency
    out = []
    for item in items:
        d = menu.item_dict(item, business, loc)
        out.append({'id': d['id'], 'name': d['name'], 'description': d['description'][:300], 'price': d['price'],
                    'price_text': price_text(d['price'], currency), 'currency': currency, 'available_now': d['available'], 'availability': d['availability'],
                    'dietary': d['dietary'], 'allergens': d['allergens']['text'],
                    'allergens_stated': d['allergens']['known'],
                    'options': [{'group': g['name'], 'group_id': g['id'], 'choose_at_least': g['min_select'],
                                 'choose_at_most': g['max_select'],
                                 'choices': [{'id': o['id'], 'name': o['name'], 'price_delta': o['price_delta']}
                                             for o in g['options']]} for g in d['modifier_groups']]})
    if not out:
        return {'summary': 'The menu has no items yet.', 'data': {'items': [], 'currency': currency}}
    if not matched_by_name:
        return {'summary': f'No item name or description contains "{query}". The full menu ({len(out)} item(s)) is '
                           f'below: decide from the items, their allergens and dietary labels whether any fits. '
                           f'Quote prices exactly as price_text.',
                'data': {'items': out, 'currency': currency, 'matched_by_name': False}}
    return {'summary': f'{len(out)} menu item(s). Quote prices exactly as price_text (currency code, never a '
                       f'currency symbol). Allergen text is exactly what the restaurant stated.',
            'data': {'items': out, 'currency': currency}}


def check_table_availability(context, args):
    from ..restaurant import availability, config
    business = context.business
    loc = config.default_location(business)
    day = _call(config.parse_day, args['date'])
    slots = _call(availability.slots, business, loc, day, args['party_size'])
    times = [s.start.astimezone(config.zone_for(business, loc)).strftime('%H:%M') for s in slots]
    wanted = args.get('time')
    if wanted:
        wanted = _call(config.parse_clock, wanted).strftime('%H:%M')
        if wanted in times:
            return {'summary': f'A table for {args["party_size"]} is free on {day.isoformat()} at {wanted}. '
                               'It is not booked until create_reservation succeeds.',
                    'data': {'date': day.isoformat(), 'time': wanted, 'available': True}}
        near = sorted(times, key=lambda t: abs(int(t[:2]) * 60 + int(t[3:]) - int(wanted[:2]) * 60 - int(wanted[3:])))[:4]
        return {'summary': f'No table at {wanted}. ' + (f'Free times: {", ".join(sorted(near))}.' if near else
                                                        'Nothing is free that day.'),
                'data': {'date': day.isoformat(), 'time': wanted, 'available': False, 'alternatives': sorted(near)}}
    return {'summary': (f'Free times on {day.isoformat()}: {", ".join(times[:12])}.' if times else
                        'Nothing is free that day for that party.'),
            'data': {'date': day.isoformat(), 'available': bool(times), 'times': times[:24]}}


def create_reservation(context, args):
    from ..restaurant import reservations
    payload = {k: args.get(k, '') for k in ('name', 'phone', 'email', 'date', 'time', 'occasion', 'special_requests')}
    payload['party_size'] = args['party_size']
    res, created, _ = _call(reservations.create, context.business, payload, source='AI', actor='AI',
                            conversation=context.conversation, customer=_customer(context))
    data = _res_data(res)
    if res.status == 'CONFIRMED':
        summary = f'Reservation {res.reference} is CONFIRMED.'
    else:
        summary = f'Reservation {res.reference} is PENDING: a table is held and the restaurant will confirm it.'
    return {'summary': summary, 'data': data}


def get_reservation_status(context, args):
    res = _own_reservation(context, args['reference'])
    return {'summary': f'Reservation {res.reference}: {res.get_status_display()}.', 'data': _res_data(res)}


def cancel_reservation(context, args):
    from ..restaurant import reservations
    res = _own_reservation(context, args['reference'])
    res = _call(reservations.transition, res, 'CANCELLED', actor='AI',
                reason=(args.get('reason') or 'Cancelled by the customer in a chat')[:300])
    return {'summary': f'Reservation {res.reference} is cancelled.', 'data': _res_data(res)}


def reschedule_reservation(context, args):
    from ..restaurant import reservations
    res = _own_reservation(context, args['reference'])
    change = {k: args[k] for k in ('date', 'time', 'party_size') if args.get(k) not in (None, '')}
    if not change:
        raise ToolFailure('nothing_to_change', 'Give the new date, time or number of guests.')
    res = _call(reservations.reschedule, res, change, actor='AI')
    state = 'CONFIRMED' if res.status == 'CONFIRMED' else 'PENDING (the restaurant will confirm the change)'
    return {'summary': f'Reservation {res.reference} changed; it is {state}.', 'data': _res_data(res)}


def join_waitlist(context, args):
    from ..restaurant import waitlist
    payload = {k: args.get(k) for k in ('name', 'phone', 'email', 'date', 'time') if args.get(k)}
    payload['party_size'] = args['party_size']
    if args.get('phone'):
        payload['notify_by'] = 'SMS'
    elif args.get('email'):
        payload['notify_by'] = 'EMAIL'
    entry = _call(waitlist.join, context.business, payload, source='AI', actor='AI', customer=_customer(context),
                  conversation=context.conversation)
    return {'summary': 'Added to the waitlist. This is not a reservation; the restaurant contacts them if a table '
                       'frees up.', 'data': {'waitlist_id': entry.pk, 'date': entry.date.isoformat(),
                                             'party_size': entry.party_size, 'reservation': False}}


ITEMS = re.compile(r'^\s*(\d{1,9})\s*[xX]\s*(\d{1,2})\s*(?::\s*([\d,\s]*))?\s*$')


def _parse_items(text):
    lines = []
    for part in str(text or '').split(';'):
        if not part.strip():
            continue
        m = ITEMS.match(part)
        if not m:
            raise ToolFailure('invalid_items', 'Write items as "<item id> x <quantity>: <option ids>" separated by ";", '
                                               'using ids from get_menu.')
        options = [int(o) for o in (m.group(3) or '').replace(' ', '').split(',') if o]
        lines.append({'item': int(m.group(1)), 'quantity': int(m.group(2)), 'options': options})
    if not lines:
        raise ToolFailure('invalid_items', 'Say which dishes to order.')
    return lines


def create_order(context, args):
    from ..restaurant import orders
    payload = {'order_type': args['order_type'], 'name': args['name'], 'phone': args.get('phone', ''),
               'email': args.get('email', ''), 'notes': args.get('notes', ''), 'lines': _parse_items(args['items'])}
    if args.get('pickup_at'):
        payload['pickup_at'] = args['pickup_at']
    order, created, _ = _call(orders.create, context.business, payload, source='AI', actor='AI',
                              customer=_customer(context), conversation=context.conversation)
    lines = [{'name': line.name, 'quantity': line.quantity, 'line_total': str(line.line_total)}
             for line in order.lines.order_by('pk')]
    from ..restaurant.pricing import fmt
    return {'summary': f'Order {order.reference} sent to the restaurant (SUBMITTED, not yet accepted). Total '
                       f'{fmt(order.total, order.currency)} {order.currency}, to pay at the restaurant (UNPAID).',
            'data': {'reference': order.reference, 'status': order.status, 'payment_status': order.payment_status,
                     'total': fmt(order.total, order.currency), 'currency': order.currency, 'lines': lines}}


_DATE = {'type': 'string', 'format': 'date', 'max_length': 10, 'description': 'Date, YYYY-MM-DD.'}
_TIME = {'type': 'string', 'format': 'time', 'max_length': 5, 'description': 'Time, 24-hour HH:MM.'}
_PARTY = {'type': 'integer', 'min': 1, 'max': 200, 'description': 'Number of guests.'}
_REF = {'type': 'string', 'max_length': 12, 'description': 'The reservation reference, e.g. T7KX2M4Q.'}
_NAME = {'type': 'string', 'max_length': 150, 'description': 'Name, as they gave it.'}
_PHONE = {'type': 'string', 'max_length': 30, 'format': 'phone', 'description': 'Their phone number.'}
_EMAIL = {'type': 'string', 'max_length': 254, 'format': 'email', 'description': 'Their email address.'}

register(ToolSpec(
    'get_menu', 'Read the menu', 'Look up dishes on the restaurant\'s menu: price, options, whether it is available '
    'now, dietary labels and the allergens the restaurant stated. Use it for any menu, price or allergen question.',
    'Restaurant', {'query': {'type': 'string', 'max_length': 100, 'description': 'Dish, ingredient or section, '
                             'e.g. "burger" or "vegan". Empty for the whole menu.'}},
    (), 'LOW', get_menu, 'Menu items with prices and stated allergens.', idempotency='none', industries=RESTAURANT,
    customer_message_hint='Use only the prices and allergen text returned. If allergens are not stated, say so and '
                          'suggest checking with the staff; never say a dish is safe for an allergy.'))
register(ToolSpec(
    'check_table_availability', 'Check table availability', 'Free reservation times for a party on a date, from the '
    'restaurant\'s real tables and bookings.', 'Restaurant',
    {'date': _DATE, 'party_size': _PARTY, 'time': _TIME}, ('date', 'party_size'), 'LOW', check_table_availability,
    'Whether the time is free, or the free times that day.', idempotency='none', industries=RESTAURANT,
    customer_message_hint='A free time is not a booking until create_reservation succeeds.'))
register(ToolSpec(
    'create_reservation', 'Book a table', 'Book a table at a free time. Needs name, phone (or email), date, time and '
    'number of guests. The result says CONFIRMED, or PENDING when the restaurant confirms bookings itself.',
    'Restaurant',
    {'name': _NAME, 'phone': _PHONE, 'email': _EMAIL, 'date': _DATE, 'time': _TIME, 'party_size': _PARTY,
     'occasion': {'type': 'string', 'max_length': 100, 'description': 'e.g. birthday, if mentioned.'},
     'special_requests': {'type': 'string', 'max_length': 300, 'description': 'Seating, high chair, dietary needs.'}},
    ('name', 'date', 'time', 'party_size'), 'LOW', create_reservation, 'Reference and status.',
    needs_conversation=True, industries=RESTAURANT,
    customer_message_hint='Say the table is confirmed only if the status is CONFIRMED; for PENDING say the table is '
                          'held and the restaurant will confirm. Give the reference. If no table was free, offer the '
                          'free times returned or the waitlist.'))
register(ToolSpec(
    'get_reservation_status', 'Reservation status', 'The status of a reservation made in this conversation or by this '
    'customer.', 'Restaurant', {'reference': _REF}, ('reference',), 'LOW', get_reservation_status, 'Status.',
    idempotency='none', needs_conversation=True, industries=RESTAURANT))
register(ToolSpec(
    'cancel_reservation', 'Cancel a reservation', 'Cancel the customer\'s reservation, if still before the '
    'restaurant\'s cancellation cut-off.', 'Restaurant',
    {'reference': _REF, 'reason': {'type': 'string', 'max_length': 300, 'description': 'Why, if they said.'}},
    ('reference',), 'LOW', cancel_reservation, 'The cancelled reservation.', needs_conversation=True,
    industries=RESTAURANT,
    customer_message_hint='Say it is cancelled only if the result says so; if too late, tell them to call.'))
register(ToolSpec(
    'reschedule_reservation', 'Change a reservation', 'Move the customer\'s reservation to another date or time, or '
    'change the number of guests, if a table is free.', 'Restaurant',
    {'reference': _REF, 'date': _DATE, 'time': _TIME, 'party_size': _PARTY}, ('reference',), 'LOW',
    reschedule_reservation, 'The changed reservation.', needs_conversation=True, industries=RESTAURANT,
    customer_message_hint='Report the new status exactly as returned. If nothing changed, say so and offer the '
                          'free times returned.'))
register(ToolSpec(
    'join_waitlist', 'Join the waitlist', 'Put the customer on the restaurant\'s waitlist when no table is free. Not '
    'a reservation.', 'Restaurant',
    {'name': _NAME, 'phone': _PHONE, 'email': _EMAIL, 'party_size': _PARTY, 'date': _DATE, 'time': _TIME},
    ('name', 'party_size'), 'LOW', join_waitlist, 'The waitlist place.', needs_conversation=True,
    industries=RESTAURANT,
    customer_message_hint='Say they are on the waitlist and it is not a booking.'))
register(ToolSpec(
    'create_order', 'Place a takeaway order', 'Send a takeaway or collection order to the restaurant. Items use ids '
    'from get_menu: "<item id> x <quantity>: <option ids>" separated by ";", e.g. "12 x 2: 31,35; 14 x 1".',
    'Restaurant',
    {'order_type': {'type': 'string', 'enum': ['TAKEAWAY', 'COLLECTION'], 'description': 'Takeaway or collection.'},
     'items': {'type': 'string', 'max_length': 500, 'description': 'Items as described above.'},
     'name': _NAME, 'phone': _PHONE, 'email': _EMAIL,
     'pickup_at': {'type': 'string', 'max_length': 16, 'description': 'Collection time, YYYY-MM-DDTHH:MM, if given.'},
     'notes': {'type': 'string', 'max_length': 300, 'description': 'Notes for the kitchen, if any.'}},
    ('order_type', 'items', 'name'), 'LOW', create_order, 'Reference, total and status.', needs_conversation=True,
    industries=RESTAURANT,
    customer_message_hint='Give the total exactly as returned. Say the restaurant still has to accept the order and '
                          'that payment is made at the restaurant. Never say it is paid or ready.'))
