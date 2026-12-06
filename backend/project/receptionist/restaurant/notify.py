"""
Customer updates for reservations, the waitlist and orders. They go through
the Phase 5 notification service (experience/notifications.py), so the same
rules hold: always shown in the customer's portal; sent by email or SMS only
when the business allows it, a channel is connected and the customer has not
opted out; the stored status is what really happened. One row per (record,
event, change), so a retry cannot send twice.
"""
from ..experience import notifications

RESERVATION = {
    'RES_REQUESTED': ('We received your reservation request', 'Reference {ref}: {party} on {when}. {business} will '
                                                              'confirm it - it is not confirmed yet.'),
    'RES_CONFIRMED': ('Your table is confirmed', 'Reference {ref}: {party} on {when} at {business}.'),
    'RES_CHANGED': ('Your reservation was changed', 'Reference {ref}: now {party} on {when}.'),
    'RES_CANCELLED': ('Your reservation was cancelled', 'Reference {ref} ({when}).'),
    'RES_DECLINED': ('Your reservation could not be accepted', 'Reference {ref}: {business} could not take a booking '
                                                               'for {party} on {when}.'),
}
ORDER = {
    'ORDER_ACCEPTED': ('Your order was accepted', 'Order {ref}. {business} accepted it.'),
    'ORDER_PREPARING': ('Your order is being prepared', 'Order {ref}.'),
    'ORDER_READY': ('Your order is ready', 'Order {ref} is ready{pickup}.'),
    'ORDER_COMPLETED': ('Your order is complete', 'Order {ref}. Thank you.'),
    'ORDER_CANCELLED': ('Your order was cancelled', 'Order {ref}.'),
}


def _when(reservation):
    from . import config
    local = reservation.start_at.astimezone(config.zone_for(reservation.business, reservation.location))
    return local.strftime('%a %d %b %Y at %H:%M')


def reservation_event(reservation, event, note=''):
    from ..models import ReservationEvent
    if reservation.customer_id is None:
        return None
    business = reservation.business
    last = ReservationEvent.objects.filter(reservation=reservation).order_by('-pk').values_list('pk', flat=True).first()
    title, body = RESERVATION[event]
    party = f'{reservation.party_size} guest' + ('s' if reservation.party_size != 1 else '')
    body = body.format(ref=reservation.reference, party=party, when=_when(reservation), business=business.name)
    if note:
        body += f' Message from {business.name}: {note}'
    return notifications._create(business, reservation.customer, None, event, f'res:{reservation.pk}:{event}:{last or 0}',
                                 title, body, 'EMAIL' if reservation.email else ('SMS' if reservation.phone else ''),
                                 reservation=reservation)


def waitlist_event(entry, text):
    if entry.customer_id is None or not entry.notify_by:
        return None
    return notifications._create(entry.business, entry.customer, None, 'WAITLIST_UPDATE',
                                 f'wait:{entry.pk}:{entry.status}', f'Waitlist update from {entry.business.name}',
                                 text, 'SMS' if entry.notify_by == 'SMS' else 'EMAIL')


def order_event(order, event):
    from ..models import OrderEvent
    if order.customer_id is None:
        return None
    last = OrderEvent.objects.filter(order=order).order_by('-pk').values_list('pk', flat=True).first()
    title, body = ORDER[event]
    pickup = ''
    if order.order_type != 'DINE_IN':
        pickup = ' for collection'
    body = body.format(ref=order.reference, business=order.business.name, pickup=pickup)
    return notifications._create(order.business, order.customer, None, event, f'ord:{order.pk}:{event}:{last or 0}',
                                 title, body, 'EMAIL' if order.email else ('SMS' if order.phone else ''), order=order)
