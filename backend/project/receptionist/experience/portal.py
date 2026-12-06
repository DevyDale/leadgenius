"""
The customer portal (docs/CUSTOMER_EXPERIENCE.md §8-9): what a customer sees
of their own interactions with ONE business.

Never included: staff notes (ConversationNote, CustomerNote, LeadNote,
internal request events), conversation events, AI activity, agents, sources,
tiers, urgency, lead scores and qualification, CRM deals, other customers,
staff surnames or emails, provider errors. Access comes from experience/access
(a CustomerAccess row): PORTAL access sees the customer's profile and
everything linked to it (including profiles merged into it); REQUEST access
sees one request and its conversation.
"""
from django.db import transaction
from django.utils import timezone

from . import notifications, requests as request_service

CHANNEL_LABEL = {'WEBSITE': 'Website', 'EMAIL': 'Email', 'WHATSAPP': 'WhatsApp', 'INSTAGRAM': 'Instagram',
                 'MESSENGER': 'Messenger', 'SMS': 'SMS'}
PREFERENCE_CHANNELS = ('EMAIL', 'SMS', 'WHATSAPP')
MAX_MESSAGES = 200


class PortalError(Exception):
    def __init__(self, message, code='invalid', status=400):
        super().__init__(message)
        self.message, self.code, self.status = message, code, status


def customer_ids(customer):
    """The customer and every profile merged into it (bounded)."""
    from ..models import Customer
    ids, frontier = {customer.pk}, [customer.pk]
    for _ in range(5):
        frontier = list(Customer.objects.filter(merged_into_id__in=frontier, status='MERGED')
                        .exclude(pk__in=ids).values_list('pk', flat=True))
        if not frontier:
            break
        ids.update(frontier)
    return ids


def requests_for(access):
    from ..models import CustomerRequest
    qs = CustomerRequest.objects.filter(business_id=access.business_id).select_related('item')
    if access.scope == 'PORTAL':
        return qs.filter(customer_id__in=customer_ids(access.customer))
    return qs.filter(pk=access.request_id)


def conversations_for(access):
    from ..models import ChatConversation
    qs = ChatConversation.objects.filter(business_id=access.business_id)
    if access.scope == 'PORTAL':
        return qs.filter(customer_id__in=customer_ids(access.customer))
    return qs.filter(pk=access.request.conversation_id) if access.request and access.request.conversation_id \
        else qs.none()


def get_request(access, reference):
    if not isinstance(reference, str) or not reference.isalnum() or len(reference) > 12:
        return None
    return requests_for(access).filter(reference=reference.upper()).first()


def get_conversation(access, conversation_id):
    if not str(conversation_id).isdigit():
        return None
    return conversations_for(access).filter(pk=int(conversation_id)).first()


def _staff_name(user):
    return (user.first_name or 'The team') if user else 'The team'


def conversation_summary(conversation):
    last = conversation.messages.exclude(delivery_status='CANCELLED').order_by('-created_at', '-id').first()
    return {'id': conversation.pk, 'channel': CHANNEL_LABEL.get(conversation.channel_type, 'Website'),
            'subject': conversation.subject or ('Chat' if conversation.origin != 'CUSTOMER_PAGE' else 'Your request'),
            'status': 'closed' if conversation.status == 'CLOSED' else 'open',
            'last_message': (last.text[:140] if last else ''), 'last_at': (last.created_at.isoformat() if last else
                                                                            conversation.created_at.isoformat()),
            'can_reply': conversation.channel_type == 'WEBSITE'}


def conversation_dict(conversation, business_name):
    messages = (conversation.messages.exclude(delivery_status='CANCELLED').select_related('sent_by')
                .prefetch_related('attachment_files').order_by('-created_at', '-id')[:MAX_MESSAGES])
    out = []
    for m in reversed(list(messages)):
        if m.role == 'VISITOR':
            who, label = 'customer', 'You'
        elif m.role == 'STAFF':
            who, label = 'staff', f'{_staff_name(m.sent_by)} at {business_name}'
        else:
            who, label = 'assistant', f'{business_name} (automated assistant)'
        out.append({'id': m.pk, 'from': who, 'label': label, 'text': m.text, 'at': m.created_at.isoformat(),
                    'attachments': [{'filename': a.filename,
                                     'status': {'STORED': 'received', 'REJECTED': 'not accepted', 'HELD': 'being checked'}
                                     .get(a.status, 'pending')} for a in m.attachment_files.all()]})
    taken_over = conversation.status == 'ESCALATED'
    return {**conversation_summary(conversation), 'messages': out,
            'note': ('A person from the team is handling this conversation.' if taken_over else ''),
            'reply_elsewhere': '' if conversation.channel_type == 'WEBSITE' else
            f'This conversation is on {CHANNEL_LABEL.get(conversation.channel_type)}. Reply there, or start a new '
            f'message here.'}


def post_message(access, conversation, text):
    """The customer writes in one of their website/customer-page conversations.
    The AI answers under the same rules as the chat (sticky human takeover,
    the business's AI switch, plan limits); otherwise the team answers."""
    from .. import chatbot, tasks
    from ..models import ChatConversation, ChatMessage
    from ..platform import entitlements
    from .branding import for_business
    if not isinstance(text, str) or not text.strip() or len(text) > 4000:
        raise PortalError('Write a message of up to 4000 characters.')
    if conversation.channel_type != 'WEBSITE':
        raise PortalError('Reply to this conversation where it started, or start a new message here.',
                          'other_channel', 409)
    business = conversation.business
    row = for_business(business)
    now = timezone.now()
    with transaction.atomic():
        conversation = ChatConversation.objects.select_for_update().get(pk=conversation.pk)
        if conversation.status == 'CLOSED':
            conversation.status = 'ACTIVE'
        message = ChatMessage.objects.create(conversation=conversation, role='VISITOR', text=text.strip(),
                                             urgency=chatbot.classify_urgency(text),
                                             metadata={'source': 'customer_portal'})
        conversation.last_message_at = conversation.last_customer_message_at = now
        conversation.save(update_fields=['status', 'last_message_at', 'last_customer_message_at', 'updated_at'])
        ai = row.chat_enabled and business.status == 'LIVE' and not entitlements.conversation_limit_error(business)
        message_id = message.pk
        transaction.on_commit(lambda: tasks.enqueue(tasks.channel_turn, message_id, ai))
    return message


def preferences(customer):
    from ..customers import privacy
    current = privacy.current_consent(customer)

    def state(channel, purpose):
        row = current.get((channel, purpose)) or current.get(('ANY', purpose))
        if row is None:
            return 'default'
        return 'on' if row.status == 'GRANTED' else 'off'

    return {
        'service': {c: state(c, 'SERVICE') != 'off' for c in PREFERENCE_CHANNELS},
        'marketing': {c: state(c, 'MARKETING') == 'on' for c in PREFERENCE_CHANNELS},
        'note': ('Service messages are replies and updates about what you asked for. Marketing messages are offers '
                 'and news; this business can only send them if you turn them on.'),
    }


def set_preferences(customer, data):
    from ..customers import privacy
    if not isinstance(data, dict):
        raise PortalError('Send your choices as an object.')
    changes = 0
    current = preferences(customer)
    for purpose_key, purpose in (('service', 'SERVICE'), ('marketing', 'MARKETING')):
        wanted = data.get(purpose_key)
        if wanted is None:
            continue
        if not isinstance(wanted, dict) or any(k not in PREFERENCE_CHANNELS or not isinstance(v, bool)
                                               for k, v in wanted.items()):
            raise PortalError('Each choice must be on or off for email, SMS or WhatsApp.')
        for channel, on in wanted.items():
            if current[purpose_key][channel] == on:
                continue
            privacy.record_consent(customer, channel, purpose, 'GRANTED' if on else 'WITHDRAWN', None,
                                   source='CUSTOMER', evidence='Changed in the customer portal')
            changes += 1
    return changes


def overview(access, business):
    from ..models import CustomerNotification
    reqs = list(requests_for(access).order_by('-created_at')[:50])
    convs = list(conversations_for(access).order_by('-last_message_at', '-created_at')[:50])
    if access.scope == 'PORTAL':
        updates = CustomerNotification.objects.filter(business=business,
                                                      customer_id__in=customer_ids(access.customer))
    elif access.request_id:
        updates = CustomerNotification.objects.filter(business=business, request_id=access.request_id)
    elif access.reservation_id:
        updates = CustomerNotification.objects.filter(business=business, reservation_id=access.reservation_id)
    elif access.order_id:
        updates = CustomerNotification.objects.filter(business=business, order_id=access.order_id)
    else:
        updates = CustomerNotification.objects.none()
    out = {
        'scope': access.scope, 'expires_at': access.expires_at.isoformat(),
        'requests': [request_service.customer_dict(r, events=False) for r in reqs],
        'conversations': [conversation_summary(c) for c in convs],
        'updates': [notifications.customer_dict(n) for n in updates.select_related('request')[:30]],
        'customer': None,
        'reservations': [], 'orders': [], 'waitlist': [],
    }
    from ..restaurant import portal as restaurant_portal
    restaurant_portal.add_to_overview(out, access, business)
    if access.scope == 'PORTAL':
        customer = access.customer
        out['customer'] = {
            'name': customer.display_name,
            'contacts': [{'kind': c.kind, 'value': c.value, 'verified': c.verified} for c in customer.contacts.all()],
            'preferences': preferences(customer),
        }
    return out
