"""
AI usage and cost accounting.

The router collects one record per attempt and hands the whole request's
records over once (flush). By default that is a single Celery message, so
the customer's reply never waits on a database write; settings.
AI_USAGE_RECORDING = 'sync' writes inline (tests, or deployments without a
worker) and 'off' disables recording. Recording failures are logged and
never break the AI request.

Reports aggregate in the database (indexed on business/tenant + time).
"""
import logging
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db.models import Avg, Count, Q, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from . import ai_registry

logger = logging.getLogger(__name__)

# Milestone 5: the agent on whose behalf AI calls are made, so per-agent
# usage and cost come from these same records (no second accounting system).
_agent = ContextVar('ai_usage_agent', default='')


@contextmanager
def agent_scope(agent_id):
    token = _agent.set(agent_id or '')
    try:
        yield
    finally:
        _agent.reset(token)


def build_record(*, request_id, attempt, task, provider, model, state, is_fallback, business=None, tenant=None):
    info = ai_registry.model_info(provider, model)
    usage = state.get('usage') or {}
    inp, out = usage.get('input_tokens'), usage.get('output_tokens')
    cost, currency, version, cost_status = ai_registry.estimate_cost(info, inp, out)
    tenant_id = tenant.pk if tenant is not None else (business.tenant_id if business is not None else None)
    return {
        'request_id': str(request_id), 'attempt': attempt, 'task': task[:40], 'provider': provider, 'model': model[:120],
        'tenant_id': tenant_id, 'business_id': business.pk if business is not None else None,
        'success': state.get('status') == 'ok', 'status': (state.get('status') or '')[:40],
        'error_class': state.get('error_class') or '', 'is_fallback': is_fallback,
        'input_tokens': inp, 'output_tokens': out, 'total_tokens': usage.get('total_tokens'),
        'estimated_cost': str(cost) if cost is not None else None, 'currency': currency,
        'pricing_version': version, 'cost_status': cost_status,
        'latency_ms': max(0, int(state.get('elapsed_ms') or 0)),
        'agent': _agent.get()[:40],
        'created_at': timezone.now().isoformat(),
    }


def save_records(records):
    from .models import AIUsageRecord
    rows = []
    for item in records:
        item = dict(item)
        item['created_at'] = parse_datetime(item['created_at']) if isinstance(item['created_at'], str) else item['created_at']
        if item.get('estimated_cost') is not None:
            item['estimated_cost'] = Decimal(item['estimated_cost'])
        rows.append(AIUsageRecord(**item))
    AIUsageRecord.objects.bulk_create(rows)
    return len(rows)


def flush(records):
    if not records:
        return
    mode = getattr(settings, 'AI_USAGE_RECORDING', 'async')
    if mode == 'off':
        return
    try:
        if mode == 'sync':
            save_records(records)
            return
        from . import tasks
        if not tasks.enqueue(tasks.record_ai_usage, records):
            logger.warning('AI usage for request %s was not recorded (queue unavailable)', records[0]['request_id'])
    except Exception:
        logger.exception('Could not record AI usage')


# ── Reporting ─────────────────────────────────────────────────────────────

def _money(rows):
    """{currency: total} - only calculated costs, never mixing currencies."""
    totals = {}
    for row in rows:
        if row['currency'] and row['cost'] is not None:
            totals[row['currency']] = totals.get(row['currency'], Decimal(0)) + row['cost']
    return {currency: str(value.quantize(Decimal('0.000001'))) for currency, value in sorted(totals.items())}


def _breakdown(qs, field):
    rows = list(qs.values(field).annotate(
        requests=Count('id'), failed=Count('id', filter=Q(success=False)),
        tokens=Sum('total_tokens'), latency=Avg('latency_ms', filter=Q(success=True))).order_by('-requests'))
    costs = qs.values(field, 'currency').annotate(cost=Sum('estimated_cost'))
    by_key = {}
    for row in costs:
        by_key.setdefault(row[field], []).append(row)
    return [{
        'key': row[field], 'requests': row['requests'], 'failed': row['failed'], 'tokens': row['tokens'] or 0,
        'avg_latency_ms': round(row['latency']) if row['latency'] is not None else None,
        'estimated_cost': _money(by_key.get(row[field], [])),
    } for row in rows]


def report(records, days=30):
    since = timezone.now() - timedelta(days=days)
    qs = records.filter(created_at__gte=since)
    totals = qs.aggregate(
        requests=Count('request_id', distinct=True), attempts=Count('id'),
        failed_attempts=Count('id', filter=Q(success=False)),
        input_tokens=Sum('input_tokens'), output_tokens=Sum('output_tokens'), total_tokens=Sum('total_tokens'),
        avg_latency=Avg('latency_ms', filter=Q(success=True)),
        unpriced=Count('id', filter=Q(success=True) & ~Q(cost_status='calculated')),
        fallbacks=Count('id', filter=Q(success=True, is_fallback=True)))
    answered = qs.filter(success=True).values('request_id').distinct().count()
    daily = list(qs.annotate(day=TruncDate('created_at')).values('day').annotate(
        requests=Count('request_id', distinct=True), failed=Count('id', filter=Q(success=False)),
        tokens=Sum('total_tokens')).order_by('day'))
    task_labels = {key: profile.label for key, profile in {**ai_registry.TASK_PROFILES, **ai_registry.PLATFORM_TASK_PROFILES}.items()}
    provider_names = {key: info.name for key, info in ai_registry.PROVIDERS.items()}
    by_task = _breakdown(qs, 'task')
    for row in by_task:
        row['label'] = task_labels.get(row['key'], row['key'])
    by_provider = _breakdown(qs, 'provider')
    for row in by_provider:
        row['label'] = provider_names.get(row['key'], row['key'])
    return {
        'days': days,
        'since': since.isoformat(),
        'requests': totals['requests'],
        'answered_requests': answered,
        'failed_requests': totals['requests'] - answered,
        'attempts': totals['attempts'],
        'failed_attempts': totals['failed_attempts'],
        'fallback_answers': totals['fallbacks'],
        'input_tokens': totals['input_tokens'] or 0,
        'output_tokens': totals['output_tokens'] or 0,
        'total_tokens': totals['total_tokens'] or 0,
        'avg_latency_ms': round(totals['avg_latency']) if totals['avg_latency'] is not None else None,
        'estimated_cost': _money(qs.values('currency').annotate(cost=Sum('estimated_cost'))),
        'unpriced_attempts': totals['unpriced'],
        'by_provider': by_provider,
        'by_model': _breakdown(qs, 'model'),
        'by_task': by_task,
        'daily': [{'day': row['day'].isoformat(), 'requests': row['requests'], 'failed': row['failed'],
                   'tokens': row['tokens'] or 0} for row in daily],
    }
