"""
Communication analytics (docs/OMNICHANNEL.md §14). Every figure is a query
over stored conversations, messages and handovers, inside the person's scope.

Delivery figures separate what the provider confirmed (DELIVERED, READ,
FAILED, reported by its webhooks) from "SENT" (the provider accepted the
message, nothing more is known) and "UNKNOWN". Website chat messages have no
delivery step (the widget reads them directly), so they are not counted there.
Nothing is estimated here; there are no AI figures in this report.
"""
from datetime import datetime, time, timedelta
from statistics import median

from django.db.models import Count, Min, OuterRef, Q, Subquery
from django.utils import timezone
from django.utils.dateparse import parse_date

from ..models import AgentHandover, ChatConversation, ChatMessage
from .inbox import CHANNEL_TYPES, FilterError

MAX_RESPONSE_ROWS = 5000
UNANSWERED_AFTER = timedelta(minutes=15)


def parse(business, params):
    from ..crm.followups import business_zone
    zone = business_zone(business)
    raw_from, raw_to = params.get('date_from'), params.get('date_to')
    if raw_from or raw_to:
        end_date = parse_date(raw_to) if raw_to else timezone.now().astimezone(zone).date()
        start_date = parse_date(raw_from) if raw_from else (end_date - timedelta(days=29) if end_date else None)
        if start_date is None or end_date is None or start_date > end_date or (end_date - start_date).days > 366:
            raise FilterError('Choose a period of at most a year, like 2026-11-01 to 2026-11-30.')
        start = datetime.combine(start_date, time.min, tzinfo=zone)
        end = datetime.combine(end_date + timedelta(days=1), time.min, tzinfo=zone)
        label = f'{start_date.isoformat()} to {end_date.isoformat()}'
    else:
        try:
            days = max(1, min(int(params.get('days', 30)), 365))
        except (TypeError, ValueError):
            days = 30
        end = timezone.now()
        start = end - timedelta(days=days)
        label = f'last {days} days'
    channel = (params.get('channel') or '').upper()
    if channel and channel not in CHANNEL_TYPES:
        raise FilterError('Unknown channel.')
    out = {'start': start, 'end': end, 'label': label, 'channel': channel}
    for key in ('location', 'department'):
        raw = params.get(key)
        try:
            out[key] = int(raw) if raw not in (None, '') else None
        except (TypeError, ValueError):
            raise FilterError(f'{key} must be an id.')
    return out


def _conversation_filter(scope, f, prefix=''):
    q = scope.records_q(prefix)
    if f['channel']:
        q &= Q(**{f'{prefix}channel_type': f['channel']})
    if f['location']:
        q &= Q(**{f'{prefix}business_location_id': f['location']})
    if f['department']:
        q &= Q(**{f'{prefix}department_id': f['department']})
    return q


def _seconds(values):
    values = [v for v in values if v is not None and v >= 0]
    if not values:
        return {'count': 0, 'median_seconds': None, 'average_seconds': None}
    return {'count': len(values), 'median_seconds': round(median(values)),
            'average_seconds': round(sum(values) / len(values))}


def summary(business, scope, f):
    conversations = ChatConversation.objects.filter(_conversation_filter(scope, f), business=business,
                                                    created_at__gte=f['start'], created_at__lt=f['end'])
    messages = ChatMessage.objects.filter(_conversation_filter(scope, f, 'conversation__'),
                                          conversation__business=business, created_at__gte=f['start'],
                                          created_at__lt=f['end'])
    by_channel = {r['channel_type']: r['n'] for r in conversations.values('channel_type').annotate(n=Count('id'))}
    incoming = {r['channel_type']: r['n'] for r in messages.filter(role='VISITOR').values('channel_type').annotate(n=Count('id'))}
    outgoing_rows = (messages.exclude(role='VISITOR').exclude(delivery_status='CANCELLED')
                     .values('channel_type', 'role').annotate(n=Count('id')))
    outgoing = {}
    for r in outgoing_rows:
        entry = outgoing.setdefault(r['channel_type'], {'ai': 0, 'team': 0})
        entry['team' if r['role'] == 'STAFF' else 'ai'] += r['n']

    first_in = ChatMessage.objects.filter(conversation=OuterRef('pk'), role='VISITOR').order_by('created_at').values('created_at')[:1]
    timed = conversations.annotate(first_in=Subquery(first_in))
    first_any = (ChatMessage.objects.filter(conversation=OuterRef('pk'), role__in=('ASSISTANT', 'STAFF'),
                                            created_at__gte=OuterRef('first_in')).exclude(delivery_status='CANCELLED')
                 .exclude(metadata__has_key='auto').order_by('created_at').values('created_at')[:1])
    first_team = (ChatMessage.objects.filter(conversation=OuterRef('pk'), role='STAFF', created_at__gte=OuterRef('first_in'))
                  .exclude(delivery_status='CANCELLED').order_by('created_at').values('created_at')[:1])
    rows = list(timed.filter(first_in__isnull=False).annotate(first_any=Subquery(first_any), first_team=Subquery(first_team))
                .values('first_in', 'first_any', 'first_team')[:MAX_RESPONSE_ROWS])
    any_times = [(r['first_any'] - r['first_in']).total_seconds() for r in rows if r['first_any']]
    team_times = [(r['first_team'] - r['first_in']).total_seconds() for r in rows if r['first_team']]

    last = ChatMessage.objects.filter(conversation=OuterRef('pk')).order_by('-created_at', '-id')
    open_now = (ChatConversation.objects.filter(_conversation_filter(scope, f), business=business).exclude(status='CLOSED')
                .annotate(last_role=Subquery(last.values('role')[:1]), last_at=Subquery(last.values('created_at')[:1])))
    unanswered = open_now.filter(last_role='VISITOR', last_at__lt=timezone.now() - UNANSWERED_AFTER).count()

    handoffs = AgentHandover.objects.filter(_conversation_filter(scope, f, 'conversation__'), business=business,
                                            to_agent='human', created_at__gte=f['start'], created_at__lt=f['end']).count()
    ai_assisted = conversations.filter(Q(messages__role='ASSISTANT') & ~Q(messages__metadata__has_key='auto')).distinct().count()
    team_handled = conversations.filter(messages__role='STAFF').distinct().count()
    continued = conversations.annotate(n=Count('messages', filter=Q(messages__role='VISITOR'))).filter(n__gt=1).count()
    total = conversations.count()

    delivery = {}
    for r in (messages.exclude(role='VISITOR').exclude(delivery_status='').values('channel_type', 'delivery_status')
              .annotate(n=Count('id'))):
        delivery.setdefault(r['channel_type'], {})[r['delivery_status']] = r['n']
    delivery_rows = []
    for channel_type, counts in sorted(delivery.items()):
        confirmed = counts.get('DELIVERED', 0) + counts.get('READ', 0)
        attempted = sum(n for s, n in counts.items() if s not in ('QUEUED', 'SENDING', 'CANCELLED'))
        delivery_rows.append({'channel_type': channel_type, 'counts': counts, 'provider_confirmed': confirmed,
                              'failed': counts.get('FAILED', 0), 'accepted_not_confirmed': counts.get('SENT', 0),
                              'unknown': counts.get('UNKNOWN', 0), 'not_sent': counts.get('CANCELLED', 0),
                              'attempted': attempted})
    return {
        'period': {'from': f['start'].isoformat(), 'to': f['end'].isoformat(), 'label': f['label']},
        'filters': {k: f[k] for k in ('channel', 'location', 'department') if f[k]},
        'as_of': timezone.now().isoformat(),
        'conversations': {'total': total, 'by_channel': by_channel},
        'messages': {'incoming': incoming, 'outgoing': outgoing},
        'first_response': {'any': _seconds(any_times), 'team': _seconds(team_times),
                           'sampled': len(rows) >= MAX_RESPONSE_ROWS},
        'unanswered_now': unanswered,
        'human_handoffs': handoffs,
        'ai_assisted_conversations': ai_assisted,
        'team_handled_conversations': team_handled,
        'engagement': {'customer_continued': continued, 'total': total,
                       'definition': 'Conversations where the customer sent more than one message.'},
        'delivery': delivery_rows,
        'limitations': [
            'Delivered, read and failed come from the provider\'s own reports. "Accepted" means the provider took the '
            'message and has not reported more.',
            'Email has no reliable read status, so it is never counted as read.',
            'Website chat messages have no delivery step and are not in the delivery figures.',
            f'Unanswered: open conversations whose latest message is the customer\'s and is older than '
            f'{int(UNANSWERED_AFTER.total_seconds() // 60)} minutes (now, not for the period).',
        ],
    }
