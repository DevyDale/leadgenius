"""Sales reporting from real records only.

Value vocabulary (never mixed):
* estimated_pipeline - sum of estimated_value of open deals (an estimate)
* weighted_pipeline  - each open deal's estimate x its probability (deal's own,
                       else its stage's); deals with no probability are left
                       out and counted, never guessed
* won_value          - what the team recorded when marking deals won; not
                       verified revenue
* verified_revenue   - needs a payment/POS integration; not available, and
                       reported as such rather than as a number

Money is summed per currency (Decimal); amounts in different currencies are
never added together. Every query is limited to the caller's scope.
"""
from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.db.models import Count, F, Q
from django.utils import timezone
from django.utils.dateparse import parse_date

from ..models import CapturedLead, Deal, FollowUp
from . import CrmError
from .deals import effective_probability
from .followups import business_zone

QUALIFIED_STATUSES = ('QUALIFIED', 'BOOKED', 'WON')
CENT = Decimal('0.01')


def _range(business, params):
    zone = business_zone(business)
    today = timezone.now().astimezone(zone).date()
    try:
        end_day = parse_date(params['end']) if params.get('end') else today
        start_day = parse_date(params['start']) if params.get('start') else end_day - timedelta(days=29)
    except ValueError:
        start_day = end_day = None
    if start_day is None or end_day is None:
        raise CrmError('Use dates like 2026-12-31.', fields={'start': 'Invalid date.'})
    if start_day > end_day:
        raise CrmError('The start date is after the end date.', fields={'start': 'After the end.'})
    if (end_day - start_day).days > 366 * 2:
        raise CrmError('Choose a period of up to two years.', fields={'start': 'Too long.'})
    return (start_day, end_day, datetime.combine(start_day, time.min, tzinfo=zone),
            datetime.combine(end_day + timedelta(days=1), time.min, tzinfo=zone))


def _money(rows):
    """[(currency, amount)] -> [{'currency', 'amount'}], summed per currency."""
    totals = defaultdict(Decimal)
    for currency, amount in rows:
        if amount is not None:
            totals[currency or ''] += amount
    return [{'currency': c, 'amount': str(v.quantize(CENT))} for c, v in sorted(totals.items())]


def _filters(params):
    q = Q()
    for param, field in (('location', 'business_location_id'), ('department', 'department_id')):
        if params.get(param) and str(params[param]).isdigit():
            q &= Q(**{field: int(params[param])})
    return q


def sales_report(business, scope, params):
    start_day, end_day, start, end = _range(business, params)
    place = _filters(params)
    person = int(params['employee']) if str(params.get('employee') or '').isdigit() else None
    pipeline = int(params['pipeline']) if str(params.get('pipeline') or '').isdigit() else None

    leads = CapturedLead.objects.filter(scope.records_q(), place, business=business)
    if person:
        leads = leads.filter(assigned_to_id=person)
    period_leads = leads.filter(created_at__gte=start, created_at__lt=end).filter(
        ~Q(name='') | ~Q(email='') | ~Q(phone=''))
    new_leads = period_leads.count()
    qualified = period_leads.filter(Q(status__in=QUALIFIED_STATUSES) | Q(deals__isnull=False)).distinct().count()
    converted = period_leads.filter(deals__isnull=False).distinct().count()

    deals = Deal.objects.filter(scope.records_q(), place, business=business).select_related('stage')
    if person:
        deals = deals.filter(assigned_to_id=person)
    if pipeline:
        deals = deals.filter(pipeline_id=pipeline)
    open_deals = list(deals.filter(status='OPEN'))
    won = deals.filter(status='WON', closed_at__gte=start, closed_at__lt=end)
    lost = deals.filter(status='LOST', closed_at__gte=start, closed_at__lt=end)
    won_n, lost_n = won.count(), lost.count()

    weighted, unweighted = [], 0
    for d in open_deals:
        p = effective_probability(d)
        if d.estimated_value is None:
            continue
        if p is None:
            unweighted += 1
        else:
            weighted.append((d.currency, (d.estimated_value * p / 100).quantize(CENT)))
    won_rows = list(won.values_list('currency', 'won_value'))
    won_by_currency = defaultdict(list)
    for c, v in won_rows:
        if v is not None:
            won_by_currency[c or ''].append(v)
    cycles = [(closed - created).total_seconds() / 86400 for closed, created in won.values_list('closed_at', 'created_at')]

    reasons = [{'reason': r['lost_reason__label'], 'count': r['n']}
               for r in lost.values('lost_reason__label').annotate(n=Count('id')).order_by('-n')]

    fus = FollowUp.objects.filter(scope.records_q(), place, business=business)
    if person:
        fus = fus.filter(assigned_to_id=person)
    due_in_period = fus.filter(due_at__gte=start, due_at__lt=min(end, timezone.now())).exclude(status='CANCELLED')
    due_n = due_in_period.count()
    done_n = due_in_period.filter(status='DONE').count()
    on_time = due_in_period.filter(status='DONE', completed_at__lte=F('due_at')).count()
    overdue_now = fus.filter(status='OPEN', due_at__lt=timezone.now()).count()

    by_assignee = [{'user': r['assigned_to'], 'name': _who_id(r), 'open': r['n'], 'overdue': r['late']}
                   for r in fus.filter(status='OPEN').values('assigned_to', 'assigned_to__first_name',
                                                              'assigned_to__last_name', 'assigned_to__username')
                   .annotate(n=Count('id'), late=Count('id', filter=Q(due_at__lt=timezone.now()))).order_by('-n')]
    by_location = [{'location': r['business_location'], 'name': r['business_location__name'] or 'Not placed',
                    'new_leads': r['n'], 'qualified_leads': r['q']}
                   for r in period_leads.values('business_location', 'business_location__name')
                   .annotate(n=Count('id', distinct=True),
                             q=Count('id', filter=Q(status__in=QUALIFIED_STATUSES) | Q(deals__isnull=False),
                                     distinct=True)).order_by('-q', '-n')]
    by_stage = [{'stage': r['stage'], 'name': r['stage__name'], 'deals': r['n']}
                for r in deals.filter(status='OPEN').values('stage', 'stage__name', 'stage__position')
                .annotate(n=Count('id')).order_by('stage__position')]

    def rate(a, b):
        return round(100 * a / b, 1) if b else None

    return {
        'period': {'start': start_day.isoformat(), 'end': end_day.isoformat()},
        'leads': {'new': new_leads, 'qualified': qualified, 'converted_to_deals': converted,
                  'lead_to_deal_rate': rate(converted, new_leads)},
        'deals': {'active': len(open_deals), 'won': won_n, 'lost': lost_n, 'win_rate': rate(won_n, won_n + lost_n),
                  'average_sales_cycle_days': round(sum(cycles) / len(cycles), 1) if cycles else None,
                  'by_stage': by_stage},
        'values': {
            'estimated_pipeline': _money((d.currency, d.estimated_value) for d in open_deals),
            'open_deals_without_value': sum(1 for d in open_deals if d.estimated_value is None),
            'weighted_pipeline': _money(weighted),
            'open_deals_without_probability': unweighted,
            'won_value': _money(won_rows),
            'average_won_value': [{'currency': c, 'amount': str((sum(v) / len(v)).quantize(CENT))}
                                  for c, v in sorted(won_by_currency.items())],
            'verified_revenue': {'available': False,
                                 'reason': 'Verified revenue needs a payment or point-of-sale integration, which is '
                                           'not connected. Won value is what your team recorded, not payments.'},
        },
        'lost_reasons': reasons,
        'follow_ups': {'due_in_period': due_n, 'completed': done_n, 'completion_rate': rate(done_n, due_n),
                       'completed_on_time': on_time, 'overdue_now': overdue_now, 'by_assignee': by_assignee},
        'by_location': by_location,
        'definitions': {
            'new': 'Leads created in the period with a name, email or phone number.',
            'qualified': 'Of those, leads marked Qualified, Booked or Won, or converted to a deal.',
            'lead_to_deal_rate': 'Share of new leads in the period that became deals.',
            'win_rate': 'Deals won in the period out of deals closed (won or lost) in the period.',
            'average_sales_cycle_days': 'Days from creating a deal to marking it won, for deals won in the period.',
            'estimated_pipeline': 'Sum of estimated values of open deals, per currency. An estimate.',
            'weighted_pipeline': 'Each open deal\'s estimate times its probability. Deals without a probability are '
                                 'left out.',
            'won_value': 'Amounts your team recorded when marking deals won in the period. Not verified payments.',
            'completion_rate': 'Follow-ups due in the period (up to now) that were completed.',
        },
    }


def _who_id(row):
    if row['assigned_to'] is None:
        return 'Unassigned'
    full = f"{row['assigned_to__first_name'] or ''} {row['assigned_to__last_name'] or ''}".strip()
    return full or row['assigned_to__username']

