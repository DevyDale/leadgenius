"""
What a customer may see of the restaurant (docs/RESTAURANT_OPERATIONS.md
§20). Uses the Phase 5 CustomerAccess tokens: PORTAL access sees the
customer's own reservations, orders and waitlist places (with merged
profiles); REQUEST access sees only the one reservation or order it came
with.
"""
from django.utils import timezone

from ..experience.portal import customer_ids


def reservations_for(access):
    from ..models import Reservation
    qs = Reservation.objects.filter(business_id=access.business_id).select_related('business', 'location')
    if access.scope == 'PORTAL':
        return qs.filter(customer_id__in=customer_ids(access.customer))
    return qs.filter(pk=access.reservation_id) if access.reservation_id else qs.none()


def orders_for(access):
    from ..models import Order
    qs = Order.objects.filter(business_id=access.business_id).select_related('business')
    if access.scope == 'PORTAL':
        return qs.filter(customer_id__in=customer_ids(access.customer)).exclude(status='DRAFT')
    return qs.filter(pk=access.order_id).exclude(status='DRAFT') if access.order_id else qs.none()


def waitlist_for(access):
    from ..models import WaitlistEntry
    if access.scope != 'PORTAL':
        return WaitlistEntry.objects.none()
    return WaitlistEntry.objects.filter(business_id=access.business_id,
                                        customer_id__in=customer_ids(access.customer),
                                        date__gte=timezone.now().date())


def get_reservation(access, reference):
    if not isinstance(reference, str) or not reference.isalnum() or len(reference) > 12:
        return None
    return reservations_for(access).filter(reference=reference.upper()).first()


def get_order(access, reference):
    if not isinstance(reference, str) or not reference.isalnum() or len(reference) > 12:
        return None
    return orders_for(access).filter(reference=reference.upper()).first()


def add_to_overview(out, access, business):
    from . import orders, reservations, waitlist
    out['reservations'] = [reservations.customer_dict(r) for r in reservations_for(access).order_by('-start_at')[:30]]
    out['orders'] = [orders.customer_dict(o) for o in orders_for(access).order_by('-created_at')[:30]]
    out['waitlist'] = [waitlist.customer_dict(w) for w in waitlist_for(access).order_by('-created_at')[:10]]
