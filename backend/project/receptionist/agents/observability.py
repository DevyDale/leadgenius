"""
Agent observability (Phase 3, docs/AGENT_INTELLIGENCE.md §9) for owners
and admins: what the agents did, why, how it went and what the AI cost -
from AgentActivity, ToolExecution, AgentHandover and AIUsageRecord. No new
counters; every figure is a query over those records.

Cost: AIUsageRecord.estimated_cost is calculated from the price list in
ai_registry when a model's price is known (cost_status 'calculated'). It is
an estimate, not an invoice. LeadGenius does not read provider bills, so a
verified charge is never shown; calls whose price or usage is unknown are
counted, not guessed.
"""
from collections import Counter
from datetime import datetime, time, timedelta

from django.db.models import Avg, Count, Q, Sum
from django.utils import timezone
from django.utils.dateparse import parse_date

from ..models import AgentActivity, AgentHandover, AIUsageRecord, ToolExecution
from . import registry

MAX_TURNS = 100
COST_NOTE = ('Estimated from the providers\' published per-token prices in LeadGenius\' price list. It is not an '
             'invoice: check your provider accounts for what was actually charged.')


class FilterError(ValueError):
    pass


def parse_filters(business, params):
    """{'agent', 'kind', 'location', 'department', 'outcome', 'start', 'end', 'label'} from query parameters."""
    from ..crm.followups import business_zone
    agent = params.get('agent') or ''
    if agent and registry.get(agent) is None:
        raise FilterError('Unknown agent.')
    kind = (params.get('kind') or '').upper()
    if kind and kind not in ('CUSTOMER', 'STAFF'):
        raise FilterError('kind must be customer or staff.')
    ids = {}
    for key in ('location', 'department'):
        raw = params.get(key)
        if raw in (None, ''):
            ids[key] = None
            continue
        try:
            ids[key] = int(raw)
        except (TypeError, ValueError):
            raise FilterError(f'{key} must be an id.')
    zone = business_zone(business)
    raw_from, raw_to = params.get('date_from'), params.get('date_to')
    if raw_from or raw_to:
        start_date = parse_date(raw_from or '') if raw_from else None
        end_date = parse_date(raw_to or '') if raw_to else timezone.now().astimezone(zone).date()
        if (raw_from and start_date is None) or end_date is None:
            raise FilterError('Dates must look like 2026-12-03.')
        start_date = start_date or end_date - timedelta(days=29)
        if start_date > end_date:
            raise FilterError('date_from must be before date_to.')
        if (end_date - start_date).days > 366:
            raise FilterError('Choose at most a year.')
        start = datetime.combine(start_date, time.min, tzinfo=zone)
        end = datetime.combine(end_date + timedelta(days=1), time.min, tzinfo=zone)
        label = f'{start_date.isoformat()} to {end_date.isoformat()}'
    else:
        try:
            days = max(1, min(int(params.get('days', 7)), 365))
        except (TypeError, ValueError):
            days = 7
        end = timezone.now()
        start = end - timedelta(days=days)
        label = f'last {days} days'
    return {'agent': agent, 'kind': kind, 'location': ids['location'], 'department': ids['department'],
            'outcome': (params.get('outcome') or '')[:40], 'start': start, 'end': end, 'label': label}


def activities(business, scope, f):
    qs = AgentActivity.objects.filter(scope.records_q(), business=business, created_at__gte=f['start'],
                                      created_at__lt=f['end'])
    if f['agent']:
        qs = qs.filter(agent=f['agent'])
    if f['kind']:
        qs = qs.filter(kind=f['kind'])
    if f['location']:
        qs = qs.filter(business_location_id=f['location'])
    if f['department']:
        qs = qs.filter(department_id=f['department'])
    if f['outcome']:
        qs = qs.filter(outcome=f['outcome'])
    return qs


def _place_filtered(f):
    return bool(f['location'] or f['department'])


def _conversation_scope(scope, f):
    q = scope.records_q('conversation__')
    if f['location']:
        q &= Q(conversation__business_location_id=f['location'])
    if f['department']:
        q &= Q(conversation__department_id=f['department'])
    return q


def turn_rows(qs, limit=MAX_TURNS):
    names = {s.id: s.name for s in registry.all_agents()}
    rows = []
    for a in qs.select_related('business_location', 'department', 'user')[:limit]:
        rows.append({
            'id': a.pk, 'kind': a.kind, 'agent': a.agent, 'agent_name': names.get(a.agent, a.agent),
            'conversation_id': a.conversation_id, 'customer_id': a.customer_id,
            'asked_by': (a.user.get_full_name() or a.user.username) if a.user_id else '',
            'location': a.business_location.name if a.business_location_id else '',
            'department': a.department.name if a.department_id else '',
            'intent': a.intent, 'intent_confidence': a.intent_confidence, 'intents': a.intents,
            'selection': a.selection, 'outcome': a.outcome, 'tier': a.tier, 'tools': a.tools,
            'customer_context_used': bool(a.customer_context.get('customer_id')),
            'customer_context': a.customer_context, 'flags': a.flags, 'duration_ms': a.duration_ms,
            'stages': a.stages or {}, 'created_at': a.created_at.isoformat(),
        })
    return rows


def _usage(business, f):
    qs = AIUsageRecord.objects.filter(business=business, created_at__gte=f['start'], created_at__lt=f['end'])
    if f['agent']:
        qs = qs.filter(agent=f['agent'])
    elif f['kind']:
        qs = qs.filter(agent__in=[s.id for s in registry.all_agents() if s.audience == f['kind']])
    totals = qs.aggregate(attempts=Count('id'), failed=Count('id', filter=Q(success=False)),
                          tokens=Sum('total_tokens'), latency=Avg('latency_ms', filter=Q(success=True)))
    estimated = [{'currency': row['currency'], 'amount': str(round(row['cost'], 4))}
                 for row in qs.filter(cost_status='calculated').exclude(currency='').values('currency')
                 .annotate(cost=Sum('estimated_cost')).order_by('currency') if row['cost'] is not None]
    statuses = dict(qs.filter(success=True).values_list('cost_status').annotate(n=Count('id')))
    by_agent = [{'agent': row['agent'] or 'unattributed', 'requests': row['requests'], 'tokens': row['tokens'] or 0}
                for row in qs.values('agent').annotate(requests=Count('request_id', distinct=True),
                                                       tokens=Sum('total_tokens')).order_by('-requests')]
    requests = qs.values('request_id').distinct().count()
    answered = qs.filter(success=True).values('request_id').distinct().count()
    failures = [{'cause': row['error_class'] or 'unknown', 'count': row['n']} for row in
                qs.filter(success=False).values('error_class').annotate(n=Count('id')).order_by('-n')]
    return {
        'requests': requests,
        # AI reliability overhaul: how often a provider answered at all, how
        # often that needed a fallback, and why attempts failed.
        'answered_requests': answered,
        'availability_pct': round(100 * answered / requests, 1) if requests else None,
        'fallback_answers': qs.filter(success=True, is_fallback=True).count(),
        'failures_by_cause': failures,
        'attempts': totals['attempts'], 'failed_attempts': totals['failed'],
        'total_tokens': totals['tokens'] or 0,
        'avg_latency_ms': round(totals['latency']) if totals['latency'] is not None else None,
        'estimated_cost': estimated,
        'cost_is': 'estimated',
        'verified_charges': None,
        'priced_calls': statuses.get('calculated', 0),
        'unpriced_calls': statuses.get('pricing_unknown', 0),
        'calls_without_usage_data': statuses.get('usage_unavailable', 0),
        'by_agent': by_agent,
        'note': COST_NOTE,
    }


def _percentile(values, p):
    """Nearest-rank percentile of a sorted list (None when empty)."""
    if not values:
        return None
    k = max(0, min(len(values) - 1, round(p / 100 * (len(values) - 1))))
    return values[k]


LATENCY_SAMPLE = 5000


def _latency(qs):
    """Reply-time percentiles and the average time per stage, from the most
    recent turns. Instant replies (greetings) are counted separately so they
    do not hide slow AI answers."""
    rows = list(qs.order_by('-created_at').values_list('duration_ms', 'stages', 'outcome')[:LATENCY_SAMPLE])
    ai_turns = sorted(ms for ms, stages, _ in rows if (stages or {}).get('ai_calls'))
    instant = sorted(ms for ms, stages, outcome in rows if outcome == 'smalltalk')
    totals = Counter()
    for _, stages, _ in rows:
        for key, value in (stages or {}).items():
            if key.endswith('_ms'):
                totals[key] += value
    with_stages = sum(1 for _, stages, _ in rows if stages)
    return {
        'sample': len(rows),
        'all_turns': {f'p{p}_ms': _percentile(sorted(ms for ms, _, _ in rows), p) for p in (50, 95, 99)},
        'ai_turns': {'count': len(ai_turns), **{f'p{p}_ms': _percentile(ai_turns, p) for p in (50, 95, 99)}},
        'instant_replies': {'count': len(instant), 'p95_ms': _percentile(instant, 95)},
        'avg_stage_ms': {k[:-3]: round(v / with_stages) for k, v in sorted(totals.items())} if with_stages else {},
        'turns_with_stage_data': with_stages,
    }


def summary(business, scope, f):
    qs = activities(business, scope, f)
    names = {s.id: s.name for s in registry.all_agents()}
    per_agent = {}
    for row in qs.values('agent', 'outcome').annotate(n=Count('id'), ms=Avg('duration_ms')):
        entry = per_agent.setdefault(row['agent'], {'agent': row['agent'], 'name': names.get(row['agent'], row['agent']),
                                                    'turns': 0, 'outcomes': {}, '_ms': 0})
        entry['turns'] += row['n']
        entry['outcomes'][row['outcome'] or 'unknown'] = row['n']
        entry['_ms'] += (row['ms'] or 0) * row['n']
    for entry in per_agent.values():
        entry['avg_duration_ms'] = round(entry.pop('_ms') / entry['turns']) if entry['turns'] else None
    intents = Counter(dict(qs.exclude(intent='').values_list('intent').annotate(n=Count('id'))))
    reasons = Counter(dict(qs.exclude(selection='').values_list('selection').annotate(n=Count('id'))))
    flags = Counter()
    context_used = 0
    for row_flags, ctx in qs.values_list('flags', 'customer_context')[:5000]:
        flags.update(row_flags or [])
        context_used += 1 if (ctx or {}).get('customer_id') else 0
    executions = ToolExecution.objects.filter(business=business, created_at__gte=f['start'], created_at__lt=f['end']) \
        .exclude(agent__in=('', 'dale'))  # Dale, the product guide, is not part of the AI team
    in_scope = _conversation_scope(scope, f)
    if _place_filtered(f) or not scope.unrestricted:
        executions = executions.filter(in_scope & Q(conversation__isnull=False))
    if f['agent']:
        executions = executions.filter(agent=f['agent'])
    tools = [{'tool': row['tool'], 'status': row['status'], 'count': row['n']}
             for row in executions.values('tool', 'status').annotate(n=Count('id')).order_by('-n')[:30]]
    handovers = AgentHandover.objects.filter(in_scope, business=business, created_at__gte=f['start'],
                                             created_at__lt=f['end'])
    if f['agent']:
        handovers = handovers.filter(Q(from_agent=f['agent']) | Q(to_agent=f['agent']))
    handover_rows = [{'from_agent': r['from_agent'], 'to_agent': r['to_agent'], 'reason': r['reason'], 'count': r['n']}
                     for r in handovers.values('from_agent', 'to_agent', 'reason').annotate(n=Count('id'))
                     .order_by('-n')[:20]]
    limitations = ['Turns are recorded from Phase 3 onwards; earlier conversations have no turn record.',
                   'Time per stage (retrieval, AI, actions) is recorded from December 2026 onwards.']
    usage = None
    if _place_filtered(f) or not scope.unrestricted:
        limitations.append('AI usage and cost are recorded per business and agent, not per location or department, '
                           'so they are not shown for this filter.')
    else:
        usage = _usage(business, f)
    return {
        'period': {'from': f['start'].isoformat(), 'to': f['end'].isoformat(), 'label': f['label']},
        'filters': {k: f[k] for k in ('agent', 'kind', 'location', 'department', 'outcome') if f[k]},
        'as_of': timezone.now().isoformat(),
        'turns': qs.count(),
        'latency': _latency(qs),
        'agents': sorted(per_agent.values(), key=lambda e: -e['turns']),
        'intents': [{'intent': k, 'count': v} for k, v in intents.most_common(12)],
        'selection_reasons': [{'reason': k, 'count': v} for k, v in reasons.most_common(12)],
        'flags': [{'flag': k, 'count': v} for k, v in flags.most_common()],
        'customer_context_turns': context_used,
        'tools': tools,
        'handovers': handover_rows,
        'usage': usage,
        'limitations': limitations,
    }
