"""
Which ways a business can actually reach a customer (docs/COMMUNICATION_CAPABILITIES.md).

One resolver, used by the AI tool engine, the reply checks in chatbot.py,
the staff API and (through that API) the web and Flutter apps. It answers
two questions from real records, never from what exists in the code:

1. Business: for each channel, is it supported by LeadGenius, configured,
   enabled and working? (Channel rows and the provider adapters.)
2. Customer: for each channel, do we hold an address for them, may we
   contact them there (consent, opt-outs), and do the platform's rules allow
   a business-initiated message (WhatsApp, Instagram and Messenger only
   allow replies within 24 hours of the customer's last message; after that
   only an approved WhatsApp template, sent by a person)?

A channel is offered to the AI as a way to follow up only when every check
passes. A phone number on file is not a way to call: LeadGenius has no
voice integration, so PHONE_CALL is always unsupported, and SMS is never
described as a call.

Only SERVICE messages are considered: LeadGenius sends no marketing
(messaging/policy.py), so providing an address is never treated as consent
to marketing.
"""
from dataclasses import dataclass, field
from datetime import timedelta

from django.utils import timezone

from . import policy, registry

EMAIL, SMS, WHATSAPP, INSTAGRAM, MESSENGER, PHONE_CALL = 'EMAIL', 'SMS', 'WHATSAPP', 'INSTAGRAM', 'MESSENGER', 'PHONE_CALL'
CHANNELS = (EMAIL, SMS, WHATSAPP, INSTAGRAM, MESSENGER, PHONE_CALL)
LABELS = {EMAIL: 'email', SMS: 'text message (SMS)', WHATSAPP: 'WhatsApp', INSTAGRAM: 'Instagram message',
          MESSENGER: 'Facebook Messenger', PHONE_CALL: 'phone call'}
# How a follow-up sentence names each channel ("follow up with you by ...").
BY = {EMAIL: 'email', SMS: 'text message', WHATSAPP: 'WhatsApp', INSTAGRAM: 'Instagram', MESSENGER: 'Messenger'}

# Business-level states, most usable first. Only VERIFIED is offered to the
# AI: a channel whose settings were accepted has not yet shown that messages
# actually go through (docs/COMMUNICATION_CAPABILITIES.md §2).
VERIFIED = 'verified'                       # connected, and real messages received and sent on it
CONNECTED = 'connected'                     # settings accepted by the provider's test, no real message yet
TEMPORARILY_UNAVAILABLE = 'temporarily_unavailable'   # connected, but the latest send failed
PROVIDER_ERROR = 'provider_error'           # the provider's connection test failed
AWAITING_CREDENTIALS = 'awaiting_credentials'
NOT_SET_UP = 'not_set_up'                   # no channel; not 'not_configured': members' views never say "config"
DISABLED = 'disabled'
UNSUPPORTED = 'unsupported'
OPERATIONAL = VERIFIED                      # the one state the AI may promise
NOT_CONFIGURED = NOT_SET_UP                 # older name

_STATUS_STATE = {'ERROR': PROVIDER_ERROR, 'AWAITING_CREDENTIALS': AWAITING_CREDENTIALS, 'DISABLED': DISABLED}
_STATE_RANK = {VERIFIED: 0, CONNECTED: 1, TEMPORARILY_UNAVAILABLE: 2, PROVIDER_ERROR: 3, AWAITING_CREDENTIALS: 4,
               NOT_SET_UP: 5, DISABLED: 6, UNSUPPORTED: 7}
# What staff see for each state, and how serious it is (for the badge colour).
STATE_LABELS = {
    VERIFIED: ('Working: messages received and sent', 'ok'),
    CONNECTED: ('Connected, not yet verified with a real message', 'info'),
    TEMPORARILY_UNAVAILABLE: ('Temporarily unavailable: the last message failed to send', 'warning'),
    PROVIDER_ERROR: ('Provider error: the connection test failed', 'error'),
    AWAITING_CREDENTIALS: ('Awaiting credentials', 'warning'),
    NOT_SET_UP: ('Not set up', 'neutral'),
    DISABLED: ('Switched off', 'neutral'),
    UNSUPPORTED: ('Not supported by LeadGenius', 'neutral'),
}


def health_state(row):
    """The state of one Channel row, from records LeadGenius already keeps
    (status, the last connection test, last send and receive, last error).
    No provider is contacted."""
    state = _STATUS_STATE.get(row.status)
    if state is not None:
        return state
    if row.status != 'CONNECTED':
        return NOT_SET_UP
    last_send = row.last_outbound_at
    health = row.health or {}
    tested_ok_after_error = False
    if row.last_error_at and health.get('ok') and health.get('checked_at'):
        from django.utils.dateparse import parse_datetime
        checked = parse_datetime(str(health['checked_at']))
        tested_ok_after_error = bool(checked and checked > row.last_error_at)
    if row.last_error_at and (last_send is None or row.last_error_at > last_send) and not tested_ok_after_error:
        # Only once something was sent before: a new channel's error is a
        # provider error (status ERROR), handled above.
        if last_send is not None or row.last_inbound_at is not None:
            return TEMPORARILY_UNAVAILABLE
    if row.live_tested_at or (row.last_inbound_at and last_send):
        return VERIFIED
    return CONNECTED


# Why a channel cannot be used for this customer (shown to staff; the AI gets plain words).
REASONS = {
    UNSUPPORTED: 'LeadGenius cannot do this',
    NOT_SET_UP: 'not set up for this business',
    AWAITING_CREDENTIALS: 'not set up for this business yet (awaiting credentials)',
    CONNECTED: 'connected but not yet verified with a real message',
    PROVIDER_ERROR: 'the provider connection is failing',
    DISABLED: 'switched off by the business',
    TEMPORARILY_UNAVAILABLE: 'temporarily unavailable (the last message failed to send)',
    'no_contact_details': 'no address on file for this customer',
    'opted_out': 'the customer asked not to be contacted this way',
    'outside_reply_window': 'the platform only allows replies within 24 hours of the customer\'s last message',
    'marketing_not_permitted': 'LeadGenius does not send marketing',
}
PHONE_CALL_NOTE = 'LeadGenius cannot place phone calls (no voice integration), even when a phone number is known.'

# The one communication rule every customer-facing agent gets (tools/agent.py
# INSTRUCTIONS - receptionist, sales and support all share it). Kept short:
# the specifics for each customer arrive with the tool results.
COMMUNICATION_POLICY = (
    "Promising contact: only say the team will follow up by a channel listed in a tool result's "
    "contact_options.team_can_follow_up_by, and name that channel. Never say anyone will call the customer: "
    "a phone number is not a way to call. If no channel is listed, do not promise contact; say the team has "
    "their details and, in a chat, that they can continue the conversation here. Giving contact details is not "
    "agreement to marketing."
)
# For staff assistants: what the platform itself can and cannot do.
STAFF_COMMUNICATION_NOTE = (
    "LeadGenius cannot place phone calls; a call follow-up is a reminder for a person to call. A follow-up task, "
    "a queued notification or a queued message has not reached anyone yet - never describe it as sent or delivered."
)
# Tools whose results come with the customer's contact options in
# customer-facing conversations (tools/engine.py Outcome.for_model).
CONTACT_TOOLS = frozenset({
    'create_lead', 'update_lead', 'create_follow_up_task', 'create_appointment_request', 'request_human_handoff',
    'escalate_conversation', 'record_support_issue', 'record_qualification', 'create_reservation_request',
    'create_reservation', 'join_waitlist', 'create_order',
})
# Follow-up task channels -> FollowUp.kind (a reminder for a person).
FOLLOW_UP_KIND = {PHONE_CALL: 'CALL', EMAIL: 'EMAIL'}


@dataclass
class BusinessChannel:
    channel: str
    state: str
    channel_id: int | None = None
    name: str = ''
    live_tested: bool = False

    @property
    def supported(self):
        return self.state != UNSUPPORTED

    @property
    def configured(self):
        # Shown to staff as 'set_up': the channel views never contain the
        # word "config" for members (no settings are exposed).
        return self.state in (VERIFIED, CONNECTED, TEMPORARILY_UNAVAILABLE)

    @property
    def operational(self):
        return self.state == OPERATIONAL

    def as_dict(self):
        return {'channel': self.channel, 'label': LABELS[self.channel], 'state': self.state,
                'supported': self.supported, 'set_up': self.configured, 'operational': self.operational,
                'enabled': self.state not in (DISABLED, UNSUPPORTED), 'live_tested': self.live_tested,
                'verified': self.state == VERIFIED, 'state_label': STATE_LABELS[self.state][0],
                'level': STATE_LABELS[self.state][1], 'channel_id': self.channel_id, 'name': self.name,
                'reason': '' if self.operational else REASONS.get(self.state, '')}


@dataclass
class ChannelOption:
    channel: str
    business_state: str
    address_known: bool = False
    consent: str = 'not_recorded'          # 'granted' | 'not_recorded' | 'withdrawn' (service messages)
    eligible: bool = False                 # platform rules allow a business-initiated message now
    needs_template: bool = False           # WhatsApp outside 24 h: only an approved template, sent by a person
    reason: str = ''

    @property
    def available(self):
        return not self.reason

    def as_dict(self):
        return {'channel': self.channel, 'label': LABELS[self.channel], 'available': self.available,
                'business_state': self.business_state, 'address_known': self.address_known,
                'consent': self.consent, 'eligible': self.eligible, 'needs_template': self.needs_template,
                'reason': self.reason, 'reason_text': REASONS.get(self.reason, '')}


@dataclass
class ContactCapabilities:
    options: dict = field(default_factory=dict)
    in_conversation: bool = False          # the customer is in a chat the team can reply to

    @property
    def follow_up_channels(self):
        return [c for c in CHANNELS if self.options.get(c) and self.options[c].available]

    def can_use(self, channel):
        option = self.options.get(channel)
        return bool(option and option.available)

    @property
    def details_known(self):
        """The team has some way to identify and reach this person (a phone
        number or email on file), even if no channel can message them."""
        return any(o.address_known for o in self.options.values())

    def follow_up_sentence(self):
        channels = [BY[c] for c in self.follow_up_channels]
        if not channels:
            if not self.details_known:
                return 'Please share your name and phone number here so our team can help you directly.'
            if self.in_conversation:
                return 'Our team has your details, and you can carry on the conversation right here.'
            return 'Our team has your details.'
        listed = channels[0] if len(channels) == 1 else ', '.join(channels[:-1]) + ' or ' + channels[-1]
        return f'Our team can follow up with you by {listed}.'

    def for_ai(self):
        """What the model is told: the only follow-up promises it may make."""
        unavailable = {LABELS[c]: (PHONE_CALL_NOTE if c == PHONE_CALL else REASONS.get(o.reason, o.reason))
                       for c, o in self.options.items() if not o.available}
        if self.follow_up_channels:
            say = (f'If you mention a follow-up, say: "{self.follow_up_sentence()}" Do not promise any other way of '
                   'contacting the customer.')
        elif not self.details_known:
            say = ('Do not promise that anyone will call, text, email or message the customer, and do not say the '
                   'team has their details: they have not given any. Ask for their name and phone number so the '
                   'team can help them directly.')
        else:
            say = ('Do not promise that anyone will call, text, email or message the customer: no way to reach them '
                   'is available. Say the team has their details' + (' and they can continue the conversation here.'
                                                                      if self.in_conversation else '.'))
        return {'team_can_follow_up_by': [LABELS[c] for c in self.follow_up_channels],
                'not_available': unavailable, 'how_to_mention_follow_up': say}

    def as_dict(self):
        return {'follow_up_channels': self.follow_up_channels, 'in_conversation': self.in_conversation,
                'follow_up_sentence': self.follow_up_sentence(), 'voice_calls_supported': False,
                'options': [self.options[c].as_dict() for c in CHANNELS if c in self.options]}


# ── Business level ───────────────────────────────────────────────────────

def business_channels(business):
    """{channel: BusinessChannel} for every channel LeadGenius knows about."""
    from ..models import Channel
    best = {}
    for row in Channel.objects.filter(business=business).only(
            'id', 'channel_type', 'provider', 'status', 'name', 'live_tested_at', 'health', 'last_inbound_at',
            'last_outbound_at', 'last_error_at'):
        adapter = registry.get(row.provider)
        if row.channel_type not in BY or adapter is None or not adapter.capabilities.get('outbound'):
            continue
        state = health_state(row)
        current = best.get(row.channel_type)
        if current is None or _STATE_RANK[state] < _STATE_RANK[current.state]:
            best[row.channel_type] = BusinessChannel(row.channel_type, state, row.pk, row.name,
                                                     bool(row.live_tested_at))
    result = {}
    for channel in CHANNELS:
        if channel == PHONE_CALL:
            result[channel] = BusinessChannel(channel, UNSUPPORTED)
        elif channel in best:
            result[channel] = best[channel]
        elif not registry.for_type(channel):
            result[channel] = BusinessChannel(channel, UNSUPPORTED)
        else:
            result[channel] = BusinessChannel(channel, NOT_CONFIGURED)
    return result


def business_summary(business):
    """The business-level view for the staff API (web and Flutter show this as is)."""
    channels = business_channels(business)
    return {'voice_calls_supported': False, 'voice_calls_note': PHONE_CALL_NOTE,
            'channels': [channels[c].as_dict() for c in CHANNELS],
            'operational': [c for c in CHANNELS if channels[c].operational]}


# ── Customer level ───────────────────────────────────────────────────────

def _addresses(business, lead, customer, conversation):
    """{channel_type: [(address, last_seen_at or None)]} we hold for this person."""
    from ..models import ChannelIdentity, CustomerContact
    found = {c: [] for c in BY}
    if lead is not None:
        if lead.email:
            found[EMAIL].append((lead.email, None))
        if lead.phone:
            found[SMS].append((lead.phone, None))
    if customer is not None:
        for kind, value in CustomerContact.objects.filter(business=business, customer=customer).values_list('kind', 'value'):
            found[EMAIL if kind == 'EMAIL' else SMS].append((value, None))
        for channel_type, address, seen in ChannelIdentity.objects.filter(
                business=business, customer=customer).values_list('channel_type', 'address', 'last_seen_at'):
            if channel_type in found:
                found[channel_type].append((address, seen))
    if conversation is not None and conversation.channel_id and conversation.contact_address:
        channel_type = conversation.channel.channel_type
        if channel_type in found:
            found[channel_type].append((conversation.contact_address, None))
    return found


def _last_customer_message(conversation, channel_type, identities):
    """Most recent time the customer wrote to the business on this channel."""
    times = [seen for _, seen in identities if seen]
    if conversation is not None and conversation.channel_id and conversation.channel.channel_type == channel_type:
        from ..models import ChatMessage
        last = (ChatMessage.objects.filter(conversation=conversation, role='VISITOR', channel__channel_type=channel_type)
                .order_by('-created_at').values_list('created_at', flat=True).first())
        if last:
            times.append(last)
    return max(times) if times else None


def for_execution(execution):
    """Contact options for a tool result in a customer-facing conversation, or None."""
    if execution.tool not in CONTACT_TOOLS or execution.actor != 'RECEPTIONIST' or not execution.conversation_id:
        return None
    try:
        return resolve(execution.business, conversation=execution.conversation).for_ai()
    except Exception:  # never let the description break the tool loop
        import logging
        logging.getLogger(__name__).exception('Could not resolve contact options')
        return None


def resolve(business, *, lead=None, customer=None, conversation=None, purpose='SERVICE', now=None,
            extra_addresses=None):
    """ContactCapabilities for one person at one business.

    extra_addresses: {EMAIL|SMS: [address]} the customer has just typed and
    that are not stored yet (the canned "details received" reply runs before
    the lead is saved)."""
    from ..models import CapturedLead
    now = now or timezone.now()
    if lead is None and conversation is not None:
        lead = CapturedLead.objects.filter(conversation=conversation).first()
    if customer is None:
        customer = getattr(lead, 'customer', None) if lead is not None else None
        if customer is None and conversation is not None:
            customer = conversation.customer
    channels = business_channels(business)
    addresses = _addresses(business, lead, customer, conversation)
    for channel, values in (extra_addresses or {}).items():
        if channel in addresses:
            addresses[channel].extend((value, None) for value in values if value)
    result = ContactCapabilities(in_conversation=conversation is not None and conversation.status != 'CLOSED')
    for channel in CHANNELS:
        state = channels[channel].state
        option = ChannelOption(channel, state)
        option.address_known = bool(addresses.get(SMS if channel == PHONE_CALL else channel))
        if channel == PHONE_CALL:
            option.reason = UNSUPPORTED
            result.options[channel] = option
            continue
        if purpose != 'SERVICE':
            option.reason = 'marketing_not_permitted'
        elif state != OPERATIONAL:
            option.reason = state
        elif not option.address_known:
            option.reason = 'no_contact_details'
        else:
            consent_ok = policy.consent_ok(customer, channel, purpose)
            option.consent = 'withdrawn' if not consent_ok else (
                'granted' if customer is not None and _granted(customer, channel) else 'not_recorded')
            if not consent_ok:
                option.reason = 'opted_out'
            else:
                adapter_hours = _reply_window_hours(channel)
                if adapter_hours:
                    last = _last_customer_message(conversation, channel, addresses.get(channel, []))
                    inside = last is not None and now - last <= timedelta(hours=adapter_hours)
                    if inside:
                        option.eligible = True
                    elif channel == WHATSAPP and _has_templates(business):
                        option.eligible, option.needs_template = True, True
                    else:
                        option.reason = 'outside_reply_window'
                else:
                    option.eligible = True
        result.options[channel] = option
    return result


def _granted(customer, channel):
    from ..customers import privacy
    current = privacy.current_consent(customer)
    row = current.get((policy.CONSENT_CHANNEL.get(channel, 'ANY'), 'SERVICE')) or current.get(('ANY', 'SERVICE'))
    return row is not None and row.status == 'GRANTED'


def _reply_window_hours(channel_type):
    adapters = registry.for_type(channel_type)
    return max((a.reply_window_hours or 0 for a in adapters), default=0)


def _has_templates(business):
    from ..models import Channel
    for row in Channel.objects.filter(business=business, channel_type=WHATSAPP, status='CONNECTED'):
        adapter = registry.get(row.provider)
        if adapter is not None and adapter.capabilities.get('templates') and adapter.templates(row):
            return True
    return False
