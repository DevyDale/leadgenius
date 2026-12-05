"""
Whether a message may be sent (docs/OMNICHANNEL.md §12-13). One function,
used for staff replies, AI replies, automatic messages and verification codes
- the AI cannot reach a customer by any path that skips it.

Refused, most important first:
* the channel is not connected, or cannot send;
* marketing (LeadGenius sends no marketing in Phase 4);
* the customer withdrew consent for this channel (or every channel) - an SMS
  STOP is recorded as exactly that;
* outside the provider's customer-service window (WhatsApp, Messenger,
  Instagram: 24 hours after the customer's last message). Only staff may then
  send, and only an approved WhatsApp template;
* AI messages when a team member has taken the conversation over, or when the
  owner switched the AI off on this channel.
"""
from dataclasses import dataclass
from datetime import timedelta

from django.utils import timezone

from . import registry

CONSENT_CHANNEL = {'EMAIL': 'EMAIL', 'SMS': 'SMS', 'WHATSAPP': 'WHATSAPP', 'INSTAGRAM': 'INSTAGRAM',
                   'MESSENGER': 'MESSENGER'}


@dataclass
class Decision:
    ok: bool
    code: str = ''
    message: str = ''


ALLOW = Decision(True)


def _no(code, message):
    return Decision(False, code, message)


def reply_target(conversation):
    """(channel, address) to answer on: where the customer last wrote from."""
    from ..models import ChatMessage
    last = (ChatMessage.objects.filter(conversation=conversation, role='VISITOR', channel__isnull=False)
            .select_related('channel').order_by('-created_at', '-id').first())
    if last is not None:
        return last.channel, (last.metadata or {}).get('address') or conversation.contact_address
    return conversation.channel, conversation.contact_address


def last_customer_message_at(conversation, channel):
    from ..models import ChatMessage
    return (ChatMessage.objects.filter(conversation=conversation, role='VISITOR', channel=channel)
            .order_by('-created_at').values_list('created_at', flat=True).first())


def window_open(conversation, channel, now=None):
    adapter = registry.get(channel.provider)
    if adapter is None or not adapter.reply_window_hours:
        return True
    last = last_customer_message_at(conversation, channel)
    return last is not None and (now or timezone.now()) - last <= timedelta(hours=adapter.reply_window_hours)


def consent_ok(customer, channel_type, purpose='SERVICE'):
    if customer is None:
        return True
    from ..customers import privacy
    return privacy.may_contact(customer, CONSENT_CHANNEL.get(channel_type, 'ANY'), purpose)


def check(conversation, channel, address, *, role, template=None, purpose='SERVICE', now=None, automatic=False):
    """`automatic`: a fixed message the owner wrote (after-hours notice) - not
    stopped by 'AI off', but still by a person taking over."""
    if channel is None or not address:
        return _no('no_channel', 'This conversation has no channel to reply on.')
    if channel.status != 'CONNECTED':
        return _no('channel_not_connected', f'{channel.name} is not connected, so nothing can be sent on it.')
    adapter = registry.get(channel.provider)
    if adapter is None or not adapter.capabilities.get('outbound'):
        return _no('not_supported', 'This channel cannot send messages.')
    if purpose != 'SERVICE':
        return _no('marketing_not_enabled', 'Marketing messages are not sent from LeadGenius.')
    customer = conversation.customer if conversation is not None else None
    if not consent_ok(customer, channel.channel_type):
        return _no('opted_out', 'The customer asked not to be contacted on this channel.')
    if role == 'ASSISTANT':
        if conversation is not None and conversation.handled_by_id:
            return _no('human_took_over', 'A team member has taken this conversation over.')
        if not channel.ai_enabled and not automatic:
            return _no('ai_off', 'AI replies are switched off for this channel.')
    if conversation is not None and not window_open(conversation, channel, now):
        hours = adapter.reply_window_hours
        if template:
            if role != 'STAFF' or not adapter.capabilities.get('templates'):
                return _no('outside_window', f'Only a team member can send a template after {hours} hours.')
            if template.get('name') not in getattr(adapter, 'templates', lambda c: [])(channel):
                return _no('unknown_template', 'Choose one of the approved templates set on this channel.')
            return ALLOW
        return _no('outside_window', f'{adapter.label} only allows replies within {hours} hours of the customer\'s '
                                     'last message.' + (' Send an approved template instead.'
                                                        if adapter.capabilities.get('templates') else ''))
    if template and not adapter.capabilities.get('templates'):
        return _no('not_supported', 'This channel has no templates.')
    return ALLOW
