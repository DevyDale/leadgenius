"""
Customer page analytics (docs/CUSTOMER_EXPERIENCE.md §18).

Recorded values are daily counters (CustomerExperienceStat) - no IP address,
browser id or person is stored. A page view is counted at most once per
visitor per page per day; the dedupe key is a keyed hash of the IP address
kept only in the cache until the end of the day, never in the database.
Everything else is derived from real records (requests, customers, access).
Each metric says what it is: recorded, derived, or not enough data yet.
"""
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import Count, F
from django.utils import timezone

from ..messaging.base import hmac_hex

MIN_VIEWS = 20
MIN_REQUESTS = 5


def record(business, metric, ref=0):
    from ..models import CustomerExperienceStat
    day = timezone.localdate()
    filters = {'business_id': business.pk if hasattr(business, 'pk') else business, 'day': day, 'metric': metric,
               'ref': ref or 0}
    if CustomerExperienceStat.objects.filter(**filters).update(count=F('count') + 1):
        return
    try:
        with transaction.atomic():
            CustomerExperienceStat.objects.create(count=1, **filters)
    except IntegrityError:
        CustomerExperienceStat.objects.filter(**filters).update(count=F('count') + 1)


def record_view(business, metric, ip, ref=0):
    """Count a view once per visitor per day (cache-only dedupe)."""
    key = 'cx:' + hmac_hex(settings.SECRET_KEY, f'{business.pk}:{metric}:{ref}:{ip}:{timezone.localdate()}')[:40]
    try:
        if not cache.add(key, 1, timeout=60 * 60 * 24):
            return False
    except Exception:
        pass          # no cache: count it rather than lose it
    record(business, metric, ref)
    return True


def summary(business, scope, days=30):
    from ..models import CustomerAccess, CustomerExperienceStat, CustomerRequest, Deal
    since_day = timezone.localdate() - timedelta(days=days - 1)
    since = timezone.now() - timedelta(days=days)
    stats = CustomerExperienceStat.objects.filter(business=business, day__gte=since_day)
    sums = {m: sum(stats.filter(metric=m).values_list('count', flat=True)) for m, _ in
            CustomerExperienceStat.METRIC_CHOICES}
    requests = CustomerRequest.objects.filter(business=business, created_at__gte=since)
    if scope is not None and not scope.is_manager_role:
        requests = requests.filter(scope.records_q())
    by_kind = dict(requests.values('kind').annotate(n=Count('id')).values_list('kind', 'n'))
    by_status = dict(requests.values('status').annotate(n=Count('id')).values_list('status', 'n'))
    page_requests = requests.filter(source__in=('CUSTOMER_PAGE', 'PORTAL'))
    submitted = page_requests.count()
    decided = requests.filter(kind__in=('BOOKING', 'APPOINTMENT', 'SERVICE'), status__in=('ACCEPTED', 'DECLINED'))
    accepted = decided.filter(status='ACCEPTED').count()
    converted = Deal.objects.filter(business=business, lead__customer_requests__in=page_requests).distinct().count()
    returning = (requests.exclude(customer__isnull=True).values('customer').annotate(n=Count('id'))
                 .filter(n__gte=2).count())
    portal_customers = (CustomerAccess.objects.filter(business=business, scope='PORTAL', created_at__gte=since)
                        .values('customer').distinct().count())
    item_counts = {}
    for ref, count in stats.filter(metric='ITEM_VIEW').values_list('ref', 'count'):
        item_counts[ref] = item_counts.get(ref, 0) + count
    titles = dict(business.knowledge_entries.filter(pk__in=list(item_counts)).values_list('pk', 'title'))
    top_items = [{'id': ref, 'title': titles.get(ref, 'Removed item'), 'views': n}
                 for ref, n in sorted(item_counts.items(), key=lambda kv: -kv[1])[:10]]
    views = sums['PAGE_VIEW']

    def metric(value, basis, enough=True, note=''):
        return {'value': value, 'basis': basis if enough else 'insufficient_data', 'note': note}

    return {
        'days': days, 'since': since_day.isoformat(),
        'metrics': {
            'page_views': metric(views, 'recorded', note='Counted once per visitor per page per day.'),
            'item_views': metric(sums['ITEM_VIEW'], 'recorded'),
            'enquiries': metric(sums['ENQUIRY'], 'recorded'),
            'requests': metric(sums['REQUEST'], 'recorded'),
            'portal_sign_ins': metric(sums['PORTAL_SIGN_IN'], 'recorded'),
            'portal_visits': metric(sums['PORTAL_VIEW'], 'recorded'),
            'submission_rate': metric(round(submitted / views * 100, 1) if views else None, 'derived',
                                      views >= MIN_VIEWS,
                                      'Enquiries and requests per 100 page views.'),
            'acceptance_rate': metric(round(accepted / decided.count() * 100, 1) if decided.count() else None, 'derived',
                                      decided.count() >= MIN_REQUESTS,
                                      'Accepted out of accepted + declined requests.'),
            'converted_to_deals': metric(converted, 'derived', note='Customer-page requests whose lead became a deal.'),
            'returning_customers': metric(returning, 'derived', note='Customers with two or more requests.'),
            'portal_customers': metric(portal_customers, 'derived', note='Customers who signed in to the portal.'),
        },
        'requests_by_kind': by_kind, 'requests_by_status': by_status, 'top_items': top_items,
        'daily': [{'day': d.isoformat(), 'metric': m, 'count': c}
                  for d, m, c in stats.exclude(metric='ITEM_VIEW').order_by('day').values_list('day', 'metric', 'count')],
        'scoped': scope is not None and not scope.is_manager_role,
    }
