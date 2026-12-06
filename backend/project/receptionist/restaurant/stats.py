"""
Restaurant analytics (docs/RESTAURANT_OPERATIONS.md §22). Every figure is
counted from stored records for the chosen dates; nothing is estimated.

Money is reported in three separate figures, never added together:
* ordered value - totals of orders that were not cancelled (not revenue:
  most may be unpaid);
* staff-recorded payments - money staff recorded as received offline,
  minus recorded refunds (not verified by any provider);
* verified revenue - payments confirmed by a payment provider. No provider
  is connected, so this is 0 and says so.
"""
from collections import Counter
from datetime import time, timedelta
from decimal import Decimal

from django.db.models import Count, Q, Sum

from . import config, pricing


def _range(business, location, start_day, end_day):
    start = config.local_dt(business, location, start_day, time(0, 0))
    end = config.local_dt(business, location, end_day, time(0, 0)) + timedelta(days=1)
    return start, end


def summary(business, start_day, end_day, location=None, scope_q=None):
    from ..models import DiningSession, Order, OrderLine, PaymentRecord, Reservation, WaitlistEntry
    start, end = _range(business, location, start_day, end_day)
    loc = {'location': location} if location is not None else {}
    res = Reservation.objects.filter(business=business, date__gte=start_day, date__lte=end_day, **loc)
    if scope_q is not None:
        res = res.filter(scope_q)
    by_status = dict(res.values_list('status').annotate(n=Count('pk')))
    by_source = dict(res.values_list('source').annotate(n=Count('pk')))
    honoured = res.filter(status__in=('CONFIRMED', 'CHECKED_IN', 'SEATED', 'COMPLETED'))
    covers = honoured.aggregate(n=Sum('party_size'))['n'] or 0
    due = by_status.get('COMPLETED', 0) + by_status.get('SEATED', 0) + by_status.get('NO_SHOW', 0)
    periods = Counter()
    for name, n in honoured.values_list('service_period__name').annotate(n=Sum('party_size')):
        periods[name or 'Outside a period'] += n

    sessions = DiningSession.objects.filter(business=business, seated_at__gte=start, seated_at__lt=end, **loc)
    walk_ins = sessions.filter(reservation__isnull=True)
    seated_minutes = 0
    for s in sessions.filter(status='ENDED'):
        seated_minutes += int((s.ended_at - s.seated_at).total_seconds() // 60)
    ended = sessions.filter(status='ENDED').count()

    orders = Order.objects.filter(business=business, created_at__gte=start, created_at__lt=end, **loc)\
        .exclude(status='DRAFT')
    live = orders.exclude(status='CANCELLED')
    order_status = dict(orders.values_list('status').annotate(n=Count('pk')))
    order_type = dict(live.values_list('order_type').annotate(n=Count('pk')))
    ordered_value = live.aggregate(s=Sum('total'))['s'] or Decimal('0')
    prep = [(o.ready_at - o.accepted_at).total_seconds() / 60
            for o in orders.filter(accepted_at__isnull=False, ready_at__isnull=False).only('accepted_at', 'ready_at')]
    top = list(OrderLine.objects.filter(order__in=live).exclude(kitchen_status='CANCELLED')
               .values('name').annotate(quantity=Sum('quantity')).order_by('-quantity', 'name')[:10])

    pay = PaymentRecord.objects.filter(business=business, created_at__gte=start, created_at__lt=end)
    if location is not None:
        pay = pay.filter(order__location=location)
    recorded_in = pay.filter(kind='PAYMENT', verified=False).aggregate(s=Sum('amount'))['s'] or Decimal('0')
    recorded_out = pay.filter(kind='REFUND', verified=False).aggregate(s=Sum('amount'))['s'] or Decimal('0')
    verified_in = pay.filter(kind='PAYMENT', verified=True).aggregate(s=Sum('amount'))['s'] or Decimal('0')
    verified_out = pay.filter(kind='REFUND', verified=True).aggregate(s=Sum('amount'))['s'] or Decimal('0')
    unpaid = live.filter(payment_status__in=('UNPAID', 'PARTIALLY_PAID', 'PENDING', 'FAILED')).count()

    wait = WaitlistEntry.objects.filter(business=business, date__gte=start_day, date__lte=end_day, **loc)
    wait_status = dict(wait.values_list('status').annotate(n=Count('pk')))
    currency = config.get(business).currency
    return {
        'from': start_day.isoformat(), 'to': end_day.isoformat(), 'currency': currency,
        'reservations': {
            'total': sum(by_status.values()), 'by_status': by_status, 'by_source': by_source,
            'covers': covers, 'average_party': round(covers / honoured.count(), 1) if honoured.count() else None,
            'no_show_rate': round(by_status.get('NO_SHOW', 0) * 100 / due, 1) if due else None,
            'cancelled': by_status.get('CANCELLED', 0), 'covers_by_period': dict(periods)},
        'dining': {'parties_seated': sessions.count(), 'walk_ins': walk_ins.count(),
                   'walk_in_covers': walk_ins.aggregate(n=Sum('party_size'))['n'] or 0,
                   'average_minutes': round(seated_minutes / ended) if ended else None},
        'orders': {'total': orders.count(), 'by_status': order_status, 'by_type': order_type,
                   'average_preparation_minutes': round(sum(prep) / len(prep), 1) if prep else None,
                   'top_items': top, 'unpaid_or_part_paid': unpaid},
        'money': {
            'ordered_value': pricing.fmt(ordered_value, currency),
            'ordered_value_note': 'Totals of orders not cancelled. Not revenue: orders may be unpaid.',
            'staff_recorded_payments': pricing.fmt(recorded_in - recorded_out, currency),
            'staff_recorded_note': 'Recorded by staff as received outside LeadGenius; not verified by a provider.',
            'verified_revenue': pricing.fmt(verified_in - verified_out, currency),
            'verified_note': 'Payments confirmed by a payment provider. No provider is connected, so none exist.'},
        'waitlist': {'joined': sum(wait_status.values()), 'by_status': wait_status},
    }
