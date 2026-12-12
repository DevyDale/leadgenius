"""
"Why isn't my assistant answering?" investigated from real state.

Each check reads the database (and, for the AI service, this business's own
recent usage records) and says ok / warn / fail with the place to fix it.
Nothing is guessed: a check that cannot be read reports 'unknown'.
"""
import logging
from datetime import timedelta

from django.utils import timezone

from . import actions
from .catalog import FEATURES

logger = logging.getLogger(__name__)


def _go(feature_id):
    f = FEATURES[feature_id]
    return {'type': 'navigate', 'feature': f.id, 'page': f.page, 'section': f.section, 'anchor': f.anchor,
            'label': f'Open {f.title.split(" (")[0]}'}


def _status(business, user):
    s = business.status
    if s == 'LIVE':
        return 'ok', 'Your receptionist is turned on.', None, None
    if s == 'PAUSED':
        return ('fail', 'Your receptionist is paused, so customers get no AI answers.', _go('go_live'),
                actions.offer('resume_assistant', user, business))
    if s == 'CRAWLING':
        return 'warn', 'It is still learning your website. It turns on by itself when it finishes.', None, None
    return ('fail', 'Your receptionist is not turned on yet, so customers are told it is not available.',
            _go('go_live'), actions.offer('go_live', user, business))


def _knowledge(business, user):
    chunks = business.knowledge_chunks.count()
    if business.crawl_in_progress:
        return 'warn', 'It is learning your website right now (usually under a minute).', None, None
    if business.crawl_error and not chunks:
        return ('fail', f'Learning your website failed: {business.crawl_error[:160]}', _go('learn_website'),
                actions.offer('learn_website', user, business))
    if not chunks:
        return 'fail', 'It has no business information yet, so it has nothing to answer from.', \
            _go('business_entries'), None
    return 'ok', f'It has {chunks} pieces of business information to answer from.', None, None


def _limit(business, user):
    from ..platform import entitlements
    message = entitlements.conversation_limit_error(business)
    if message:
        return 'fail', message, _go('billing'), None
    return 'ok', 'Your plan has room for new conversations.', None, None


def _website(business, user):
    connection = getattr(business, 'website_connection', None)
    website_chats = business.conversations.filter(channel_type='WEBSITE', origin='').exists()
    if connection is None:
        if website_chats:
            return 'ok', 'Customers have chatted through your website chat.', None, None
        return ('warn', 'The chat is not on your website yet. Its chat link works without a website.',
                _go('website_chat'), None)
    if connection.state == 'DISCONNECTED':
        return 'fail', f'The chat was disconnected from {connection.site_url}.', _go('website_chat'), None
    if connection.state == 'CONNECTED' or connection.last_seen_at:
        return 'ok', f'The chat is on {connection.site_url}.', None, None
    return ('warn', f'The chat has not been seen on {connection.site_url} yet; the code may still need adding.',
            _go('website_chat'), None)


def _channels(business, user):
    broken = [c for c in business.channels.all()[:20] if c.status == 'ERROR']
    if not broken:
        return 'ok', 'No connected channel reports a problem.', None, None
    names = ', '.join(c.get_channel_type_display() for c in broken[:3])
    return 'warn', f'{names} reports a problem, so messages there may not be answered.', _go('channels'), None


def _ai_service(business, user):
    from ..models import AIUsageRecord
    since = timezone.now() - timedelta(hours=1)
    recent = AIUsageRecord.objects.filter(business=business, created_at__gte=since).exclude(agent='dale') \
        .exclude(task__startswith='product_guide')
    total = recent.count()
    if not total:
        return 'ok', 'No AI requests in the last hour, so nothing has failed.', None, None
    failed = recent.filter(success=False).count()
    if failed == total and total >= 3:
        return ('fail', f'All {total} AI requests for this business in the last hour failed. This is usually on '
                        f'the AI service\'s side and temporary; if it lasts, contact LeadGenius support.', None, None)
    if failed:
        return 'ok', f'{total - failed} of {total} AI requests in the last hour worked.', None, None
    return 'ok', f'All {total} AI requests in the last hour worked.', None, None


CHECKS = (
    ('status', 'Turned on', _status),
    ('knowledge', 'Business information', _knowledge),
    ('limit', 'Plan allowance', _limit),
    ('website', 'Website chat', _website),
    ('channels', 'Other channels', _channels),
    ('ai_service', 'AI service', _ai_service),
)


def run(business, user):
    checks = []
    for check_id, label, fn in CHECKS:
        try:
            status, detail, fix, action = fn(business, user)
        except Exception:
            logger.exception('Guide diagnostic %s failed for business %s', check_id, business.pk)
            status, detail, fix, action = 'unknown', 'Could not be checked right now.', None, None
        checks.append({'id': check_id, 'label': label, 'status': status, 'detail': detail, 'fix': fix,
                       'action': action})
    failing = [c for c in checks if c['status'] == 'fail']
    warning = [c for c in checks if c['status'] == 'warn']
    if failing:
        verdict, summary = 'fail', failing[0]['detail']
    elif warning:
        verdict, summary = 'warn', 'Your receptionist can answer, but ' + warning[0]['detail'][0].lower() + \
            warning[0]['detail'][1:]
    else:
        verdict, summary = 'ok', 'Everything I can check is working.'
    return {'business_id': business.pk, 'verdict': verdict, 'summary': summary, 'checks': checks}
