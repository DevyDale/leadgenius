"""
The inbound pipeline (docs/OMNICHANNEL.md §2, §4.2): the same steps for every
channel once the adapter has checked the signature and normalised the event.

1. Replay protection: (provider, event key) is recorded in the same
   transaction as the work, so a redelivered event is skipped and a failed
   one is rolled back and processed again on the provider's retry.
2. Identify the sender (identity.py - never merges on unproven evidence).
3. Find the conversation: same provider thread (email replies), else the
   sender's open conversation on this channel, else - only for a sender whose
   identity is verified and when the business allows it - the customer's
   open conversation on another (non-website) channel. Otherwise a new one,
   placed and assigned by the channel's routing settings.
4. Save the message and its attachments (fetched later when the provider
   only gives a media id).
5. The rest runs after commit in a Celery task (tasks.channel_turn), so the
   provider gets its 200 quickly: the existing chatbot.route_and_respond
   (urgency push, lead capture, agents) - the same runtime as the widget.
"""
import logging
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from . import attachments as attachment_store
from . import hours, identity as channel_identity
from .base import InboundMessage, StatusUpdate

logger = logging.getLogger(__name__)

STATUS_RANK = {'': 0, 'QUEUED': 1, 'SENDING': 2, 'UNKNOWN': 2, 'SENT': 3, 'DELIVERED': 4, 'READ': 5}
CROSS_CHANNEL_WINDOW = timedelta(days=7)
AFTER_HOURS_REPEAT = timedelta(hours=12)


class Outcome:
    def __init__(self):
        self.processed, self.duplicates, self.ignored = 0, 0, 0


def handle(channel, adapter, events):
    """Process a verified webhook's events. Raises if any event failed after
    rolling it back (the view answers 500 so the provider retries)."""
    from ..models import WebhookEvent
    outcome, failed = Outcome(), None
    for event in events:
        key = adapter.event_key(event)[:255]
        try:
            with transaction.atomic():
                try:
                    with transaction.atomic():
                        row = WebhookEvent.objects.create(provider=channel.provider, channel=channel, event_key=key,
                                                          kind='status' if isinstance(event, StatusUpdate) else 'message')
                except IntegrityError:
                    outcome.duplicates += 1
                    continue
                if isinstance(event, StatusUpdate):
                    done = apply_status(channel, event)
                else:
                    done = receive(channel, adapter, event)
                row.status = 'PROCESSED' if done else 'IGNORED'
                row.processed_at = timezone.now()
                row.save(update_fields=['status', 'processed_at'])
                if done:
                    outcome.processed += 1
                else:
                    outcome.ignored += 1
        except Exception as exc:   # rolled back, including the WebhookEvent row
            logger.exception('Channel %s: could not process %s event', channel.pk, type(event).__name__)
            failed = exc
    if failed is not None:
        raise failed
    return outcome


# ── delivery statuses ────────────────────────────────────────────────────

def apply_status(channel, update):
    """Move a sent message's status forward (never backwards; FAILED overrides
    a provider's earlier SENT/DELIVERED, e.g. a later bounce)."""
    from ..models import ChatMessage
    if update.external_id.startswith('watermark:'):
        return _apply_watermark(channel, update)
    message = (ChatMessage.objects.select_for_update().filter(channel=channel, external_id=update.external_id)
               .exclude(role='VISITOR').first())
    if message is None:
        return False
    current = message.delivery_status
    if update.status == 'FAILED':
        if current == 'READ':
            return False
    elif STATUS_RANK.get(update.status, 0) <= STATUS_RANK.get(current, 0) or current in ('FAILED', 'CANCELLED'):
        return False
    message.delivery_status = update.status
    message.delivery_error = update.error[:300] if update.status == 'FAILED' else ''
    message.status_updated_at = update.at or timezone.now()
    message.save(update_fields=['delivery_status', 'delivery_error', 'status_updated_at'])
    return True


def _apply_watermark(channel, update):
    """Messenger 'read' without message ids: everything sent before the watermark."""
    from ..models import ChatMessage
    _, sender, _ = update.external_id.split(':', 2)
    if update.at is None:
        return False
    changed = (ChatMessage.objects.filter(channel=channel, conversation__contact_address=sender,
                                          delivery_status__in=('SENT', 'DELIVERED'), created_at__lte=update.at)
               .exclude(role='VISITOR').update(delivery_status='READ', status_updated_at=timezone.now()))
    return changed > 0


# ── messages ─────────────────────────────────────────────────────────────

def _thread_match(channel, refs):
    from ..models import ChatMessage
    if not refs:
        return None
    hit = (ChatMessage.objects.filter(channel=channel, external_id__in=refs[-50:]).select_related('conversation')
           .order_by('-created_at').first())
    return hit.conversation if hit else None


def _subject_key(subject):
    s = (subject or '').strip().lower()
    while s[:3] in ('re:', 'fw:') or s[:4] == 'fwd:':
        s = s.split(':', 1)[1].strip()
    return s


def find_conversation(channel, msg, address, identity):
    """(conversation or None, how) - see module doc step 3."""
    from ..models import ChatConversation, ChatMessage, CommunicationSettings
    business = channel.business
    conversation = _thread_match(channel, msg.thread_refs)
    if conversation is not None:
        return conversation, 'thread'
    open_qs = ChatConversation.objects.filter(business=business).exclude(status='CLOSED')
    # The sender's conversations on this channel - including one their earlier
    # message joined on another channel (step 3), found by that message.
    joined = (ChatMessage.objects.filter(channel=channel, role='VISITOR', metadata__address=address)
              .exclude(conversation__status='CLOSED').values('conversation_id'))
    same = open_qs.filter(Q(channel=channel, contact_address=address) | Q(pk__in=joined)).order_by('-updated_at')
    if channel.channel_type == 'EMAIL':
        # A new email (no reply headers) with a different subject is a new conversation.
        key = _subject_key(msg.subject)
        same = [c for c in same[:5] if _subject_key(c.subject) == key]
        conversation = same[0] if same else None
    else:
        conversation = same.first()
    if conversation is not None:
        return conversation, 'same_sender'
    settings_row = CommunicationSettings.objects.filter(business=business).first()
    allow = settings_row.continue_across_channels if settings_row else True
    if allow and identity.verified and identity.customer_id:
        other = (open_qs.filter(customer_id=identity.customer_id, updated_at__gte=timezone.now() - CROSS_CHANNEL_WINDOW)
                 .exclude(channel_type='WEBSITE').order_by('-updated_at').first())
        if other is not None:
            return other, 'verified_customer'
    return None, ''


def _member_ok(business, user):
    from .. import roles
    return user is not None and roles.business_role(user, business) is not None


def _new_conversation(channel, msg, address, identity):
    from ..models import ChatConversation, CommunicationSettings, ConversationEvent
    business = channel.business
    settings_row = CommunicationSettings.objects.filter(business=business).first()
    department = channel.department or (settings_row.default_department if settings_row else None)
    assignee = channel.default_assignee or (settings_row.default_assignee if settings_row else None)
    if assignee is not None and not _member_ok(business, assignee):
        assignee = None
    conversation = ChatConversation.objects.create(
        business=business, persona=business.get_default_persona(), channel=channel, channel_type=channel.channel_type,
        contact_address=address, contact_name=(msg.sender_name or identity.display_name or '')[:150],
        subject=(msg.subject or '')[:300], external_thread_id=(msg.external_id if channel.channel_type == 'EMAIL' else '')[:255],
        customer=identity.customer, business_location=channel.business_location, department=department,
        assigned_to=assignee)
    if department or assignee or channel.business_location_id:
        ConversationEvent.objects.create(business=business, conversation=conversation, kind='ROUTED', assigned_to=assignee,
                                         detail={'channel_id': channel.pk, 'department_id': getattr(department, 'pk', None),
                                                 'location_id': channel.business_location_id})
    return conversation


def receive(channel, adapter, msg: InboundMessage):
    from .. import chatbot, tasks
    from ..models import ChatConversation, ChatMessage, ConversationEvent
    from ..platform import entitlements

    address = channel_identity.normalise(channel.channel_type, msg.sender)
    if not address or address == channel.external_channel_id.lower():
        return False                      # unusable sender, or our own address (mail loop)
    identity = channel_identity.identify(channel, address, msg.sender_name)
    conversation, how = find_conversation(channel, msg, address, identity)
    created = conversation is None
    limit_error = None
    if created:
        limit_error = entitlements.conversation_limit_error(channel.business)
        conversation = _new_conversation(channel, msg, address, identity)
    conversation = ChatConversation.objects.select_for_update().get(pk=conversation.pk)
    if how == 'thread' and conversation.status == 'CLOSED':
        conversation.status = 'ACTIVE'      # the customer replied to a resolved thread: reopen it
    if how == 'verified_customer':
        ConversationEvent.objects.create(business=channel.business, conversation=conversation, kind='CHANNEL_JOINED',
                                         detail={'channel_type': channel.channel_type, 'channel_id': channel.pk})
    if conversation.customer_id is None and identity.customer_id:
        conversation.customer_id = identity.customer_id

    now = timezone.now()
    text = (msg.text or '').strip()[:8000]
    keyword = (msg.metadata or {}).get('keyword', '')
    metadata = {k: v for k, v in (msg.metadata or {}).items() if v not in ('', None, [], {})}
    metadata.update({'address': address, 'name': msg.sender_name[:150]} if msg.sender_name else {'address': address})
    if msg.subject:
        metadata['subject'] = msg.subject[:300]
    message = ChatMessage.objects.create(
        conversation=conversation, role='VISITOR', text=text or ('[Attachment]' if msg.attachments else '[Empty message]'),
        urgency=chatbot.classify_urgency(text) if text else 'LOW', channel=channel, channel_type=channel.channel_type,
        external_id=msg.external_id[:255], metadata=metadata)
    for a in msg.attachments[:10]:
        if a.content is not None:
            attachment_store.store(message, a.filename, a.content_type, a.content)
        elif a.external_ref:
            row = attachment_store.pending(message, a.filename, a.content_type, a.external_ref)
            transaction.on_commit(lambda pk=row.pk: tasks.enqueue(tasks.fetch_channel_attachment, pk))
    conversation.last_message_at = conversation.last_customer_message_at = now
    if msg.sender_name and not conversation.contact_name:
        conversation.contact_name = msg.sender_name[:150]
    conversation.save()
    type(channel).objects.filter(pk=channel.pk).update(last_inbound_at=now, last_success_at=now)

    if keyword:
        _record_keyword(conversation, keyword)
    auto = bool((msg.metadata or {}).get('auto_submitted'))
    if auto or keyword:
        return True                     # an auto-reply or an opt-out keyword: no answer, no lead
    settings_row = hours.settings_for(channel.business)
    is_open = hours.is_open(channel.business, settings_row)
    ai = channel.ai_enabled and not limit_error and (is_open or not settings_row or settings_row.ai_outside_hours)
    if not is_open and settings_row and settings_row.after_hours_message:
        _after_hours(conversation, channel, settings_row.after_hours_message)
    transaction.on_commit(lambda: tasks.enqueue(tasks.channel_turn, message.pk, ai))
    return True


def _record_keyword(conversation, keyword):
    """SMS STOP/START: the customer's own choice, recorded as consent."""
    from ..customers import privacy
    customer = conversation.customer
    if customer is None:
        return
    channel = 'SMS'
    if keyword == 'STOP':
        for purpose in ('SERVICE', 'MARKETING'):
            privacy.record_consent(customer, channel, purpose, 'WITHDRAWN', None, source='CUSTOMER',
                                   evidence='Texted STOP')
    elif keyword == 'START':
        privacy.record_consent(customer, channel, 'SERVICE', 'GRANTED', None, source='CUSTOMER', evidence='Texted START')


def _after_hours(conversation, channel, text):
    from ..models import ChatMessage
    from .outbound import SendRefused, queue
    since = timezone.now() - AFTER_HOURS_REPEAT
    if ChatMessage.objects.filter(conversation=conversation, metadata__auto='after_hours', created_at__gte=since).exists():
        return
    try:
        queue(conversation, text, role='ASSISTANT', auto='after_hours', tier='TIER3_HUMAN')
    except SendRefused:
        pass
