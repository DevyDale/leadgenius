"""
Provider webhooks (docs/OMNICHANNEL.md §12, §15).

URL: /api/channels/webhooks/<provider>/<webhook key>/[<sub path>/]

* The key (random, per channel) routes the request to one channel; it is not
  the security. Every POST must carry a valid provider signature made with
  that channel's own secret, checked against the raw body before anything is
  parsed or stored. A failed check answers 403 and stores nothing.
* Rate-limited per channel; oversized bodies refused.
* Replays are skipped (WebhookEvent unique key, inbound.handle).
* Answers 500 when processing failed, so the provider retries - the failed
  event was rolled back and will be processed again.
* Responses never contain secrets, stack traces or customer data.
"""
import logging

from django.core.cache import cache
from django.http import HttpResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from .messaging import credentials, inbound, registry
from .messaging.base import SignatureError
from .models import Channel

logger = logging.getLogger(__name__)

MAX_BODY = 30 * 1024 * 1024
RATE_PER_MINUTE = 600


def _text(message, status):
    return HttpResponse(message, status=status, content_type='text/plain')


def _rate_limited(channel_id):
    key = f'channel-webhook-rate:{channel_id}:{int(timezone.now().timestamp() // 60)}'
    cache.add(key, 0, 120)
    try:
        return cache.incr(key) > RATE_PER_MINUTE
    except ValueError:
        return False


@csrf_exempt
def channel_webhook(request, provider, key, sub=''):
    adapter = registry.get(provider)
    channel = (Channel.objects.select_related('business').filter(provider=provider, webhook_key=key)
               .exclude(status='DISABLED').first()) if adapter else None
    if channel is None:
        return _text('Not found.', 404)
    if sub not in adapter.webhook_paths:
        return _text('Not found.', 404)
    if _rate_limited(channel.pk):
        return _text('Too many requests.', 429)
    try:
        secrets = credentials.read(channel)
    except ValueError:
        logger.error('Channel %s: stored credentials cannot be decrypted', channel.pk)
        return _text('Channel not available.', 503)
    if request.method == 'GET':
        response = adapter.handle_get(channel, secrets, request)
        return response if response is not None else _text('Method not allowed.', 405)
    if request.method != 'POST':
        return _text('Method not allowed.', 405)
    if int(request.META.get('CONTENT_LENGTH') or 0) > MAX_BODY:
        return _text('Too large.', 413)
    try:
        adapter.verify(channel, secrets, request, sub)
    except SignatureError as exc:
        logger.warning('Channel %s: rejected %s webhook (%s)', channel.pk, provider, exc)
        return _text('Signature check failed.', 403)
    try:
        events = adapter.parse(channel, request, sub)
    except Exception:
        logger.exception('Channel %s: could not read a %s webhook', channel.pk, provider)
        return _text('Unreadable request.', 400)
    try:
        inbound.handle(channel, adapter, events)
    except Exception:
        return _text('Could not process the event. Please retry.', 500)
    return adapter.ok_response(sub)
