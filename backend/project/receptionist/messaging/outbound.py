"""
Outbound messages (docs/OMNICHANNEL.md §12).

Every message to a customer on a channel is a ChatMessage with a delivery
status, sent by tasks.deliver_message:

  QUEUED -> SENDING -> SENT -> DELIVERED -> READ      (as far as the provider reports)
                    \\-> FAILED   (refused, or retries used up)
                    \\-> UNKNOWN  (sent, but no answer came back - never re-sent automatically)
  QUEUED -> CANCELLED (the policy refused it at send time, e.g. a person took over)

No double sends: deliver() locks the row and only acts on QUEUED, moving it to
SENDING in a committed transaction before calling the provider. A retried or
duplicated job finds SENDING/SENT and does nothing. A worker that dies mid-call
leaves SENDING, which the sweep turns into UNKNOWN for a person to check.
"""
import logging
from datetime import timedelta

from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from . import credentials, policy, registry
from .base import AmbiguousSend, Outbound, ProviderError

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 5
BACKOFF = (10, 30, 120, 600, 1800)
STALE_SENDING = timedelta(minutes=10)
RATE_PER_MINUTE = {'twilio_sms': 60, 'meta_whatsapp': 600, 'meta_messenger': 300, 'meta_instagram': 120,
                   'mailgun': 300}


class SendRefused(Exception):
    def __init__(self, decision):
        super().__init__(decision.message)
        self.decision = decision


def queue(conversation, text, *, role, user=None, agent='', attachments=None, template=None, auto='',
          message=None, tier=''):
    """Create (or, for an existing AI message, prepare) a QUEUED message to the
    customer and schedule its delivery. Raises SendRefused when the policy
    says no - nothing is created then."""
    from .. import tasks
    from ..models import ChatMessage
    channel, address = policy.reply_target(conversation)
    decision = policy.check(conversation, channel, address, role=role, template=template, automatic=bool(auto))
    if not decision.ok:
        raise SendRefused(decision)
    metadata = {'address': address}
    if auto:
        metadata['auto'] = auto
    if template:
        metadata['template'] = {'name': template['name'], 'language': template.get('language') or 'en',
                                'parameters': [str(p)[:1000] for p in template.get('parameters') or []][:10]}
    if channel.channel_type == 'EMAIL':
        metadata.update(_email_headers(conversation))
    if message is None:
        message = ChatMessage.objects.create(
            conversation=conversation, role=role, text=text, agent=agent, sent_by=user, tier_used=tier,
            channel=channel, channel_type=channel.channel_type, delivery_status='QUEUED', metadata=metadata)
    else:
        message.channel, message.channel_type, message.delivery_status = channel, channel.channel_type, 'QUEUED'
        message.metadata = {**(message.metadata or {}), **metadata}
        message.save(update_fields=['channel', 'channel_type', 'delivery_status', 'metadata'])
    for a in attachments or []:
        a.message = message
        a.save(update_fields=['message'])
    type(conversation).objects.filter(pk=conversation.pk).update(last_message_at=timezone.now())
    transaction.on_commit(lambda: tasks.enqueue(tasks.deliver_message, message.pk))
    return message


def _email_headers(conversation):
    """Subject and threading for a reply: answer the customer's latest email."""
    from ..models import ChatMessage
    refs = []
    for mid in (ChatMessage.objects.filter(conversation=conversation, channel_type='EMAIL').exclude(external_id='')
                .order_by('created_at').values_list('external_id', flat=True)[:50]):
        refs.append(mid)
    last_in = (ChatMessage.objects.filter(conversation=conversation, role='VISITOR', channel_type='EMAIL')
               .exclude(external_id='').order_by('-created_at').first())
    subject = conversation.subject or 'Your message'
    if not subject.lower().startswith('re:'):
        subject = f'Re: {subject}'
    return {'subject': subject[:300], 'in_reply_to': last_in.external_id if last_in else '', 'references': refs[-20:]}


def _rate_ok(channel):
    limit = RATE_PER_MINUTE.get(channel.provider, 120)
    key = f'channel-rate:{channel.pk}:{int(timezone.now().timestamp() // 60)}'
    cache.add(key, 0, 120)
    try:
        return cache.incr(key) <= limit
    except ValueError:
        return True


def deliver(message_id):
    """Returns ('sent'|'retry'|'failed'|'unknown'|'cancelled'|'skip', countdown)."""
    from ..models import ChatMessage, MessageAttachment
    with transaction.atomic():
        # Lock only the message row: PostgreSQL refuses FOR UPDATE across the
        # nullable channel join.
        message = (ChatMessage.objects.select_for_update(of=('self',)).select_related('conversation', 'channel')
                   .filter(pk=message_id).first())
        if message is None or message.delivery_status != 'QUEUED':
            return 'skip', None
        conversation, channel = message.conversation, message.channel
        address = (message.metadata or {}).get('address') or conversation.contact_address
        decision = policy.check(conversation, channel, address, role=message.role,
                                template=(message.metadata or {}).get('template'),
                                automatic=bool((message.metadata or {}).get('auto')))
        if not decision.ok:
            message.delivery_status, message.delivery_error = 'CANCELLED', decision.message[:300]
            message.status_updated_at = timezone.now()
            message.save(update_fields=['delivery_status', 'delivery_error', 'status_updated_at'])
            return 'cancelled', None
        if not _rate_ok(channel):
            return 'retry', 20
        message.delivery_status, message.delivery_attempts = 'SENDING', message.delivery_attempts + 1
        message.status_updated_at = timezone.now()
        message.save(update_fields=['delivery_status', 'delivery_attempts', 'status_updated_at'])

    adapter = registry.get(channel.provider)
    meta = message.metadata or {}
    files = list(MessageAttachment.objects.filter(message=message, status='STORED'))
    outbound = Outbound(to=address, text=message.text, subject=meta.get('subject', ''), in_reply_to=meta.get('in_reply_to', ''),
                        references=meta.get('references') or [], attachments=files, template=meta.get('template'))
    now = timezone.now()
    try:
        result = adapter.send(channel, credentials.read(channel), outbound)
    except ProviderError as exc:
        retry = exc.retryable and message.delivery_attempts < MAX_ATTEMPTS
        _finish(message, 'QUEUED' if retry else 'FAILED', error=exc.message)
        _channel_error(channel, exc.message, now)
        if retry:
            return 'retry', BACKOFF[min(message.delivery_attempts - 1, len(BACKOFF) - 1)]
        return 'failed', None
    except AmbiguousSend as exc:
        _finish(message, 'UNKNOWN', error=str(exc))
        return 'unknown', None
    except Exception:
        logger.exception('Channel %s: unexpected error sending message %s', channel.pk, message.pk)
        _finish(message, 'UNKNOWN', error='Something went wrong while sending. Check with the customer before resending.')
        return 'unknown', None
    _finish(message, 'SENT', external_id=result.external_id, metadata=result.metadata)
    type(channel).objects.filter(pk=channel.pk).update(last_outbound_at=now, last_success_at=now)
    return 'sent', None


def _finish(message, status, error='', external_id='', metadata=None):
    from ..models import ChatMessage
    fields = {'delivery_status': status, 'delivery_error': error[:300], 'status_updated_at': timezone.now()}
    if external_id:
        fields['external_id'] = external_id[:255]
    if metadata:
        fields['metadata'] = {**(message.metadata or {}), **metadata}
    # Only from SENDING: a status webhook may already have moved it further.
    ChatMessage.objects.filter(pk=message.pk, delivery_status='SENDING').update(**fields)


def _channel_error(channel, error, now):
    type(channel).objects.filter(pk=channel.pk).update(last_error=error[:300], last_error_at=now)


def retry_unknown(message, user):
    """A person checked an UNKNOWN or FAILED message and asks to send it again."""
    from ..models import ChatMessage
    updated = ChatMessage.objects.filter(pk=message.pk, delivery_status__in=('UNKNOWN', 'FAILED')).update(
        delivery_status='QUEUED', delivery_error='', status_updated_at=timezone.now())
    if updated:
        from .. import tasks
        transaction.on_commit(lambda: tasks.enqueue(tasks.deliver_message, message.pk))
    return bool(updated)


def sweep():
    """Periodic: SENDING for too long -> UNKNOWN; QUEUED never picked up -> re-queue."""
    from .. import tasks
    from ..models import ChatMessage
    now = timezone.now()
    stale = ChatMessage.objects.filter(delivery_status='SENDING', status_updated_at__lt=now - STALE_SENDING).update(
        delivery_status='UNKNOWN', delivery_error='The send did not finish. Check with the customer before resending.',
        status_updated_at=now)
    requeued = 0
    for pk in ChatMessage.objects.filter(delivery_status='QUEUED', created_at__lt=now - timedelta(minutes=2),
                                         created_at__gte=now - timedelta(days=2)).values_list('pk', flat=True)[:200]:
        requeued += 1 if tasks.enqueue(tasks.deliver_message, pk) else 0
    from . import attachments
    return {'unknown': stale, 'requeued': requeued, 'rescanned': attachments.rescan_held()}
