"""
Email through Mailgun (docs/OMNICHANNEL.md §4).

Why Mailgun first: one provider covers sending, inbound routing (a Route
that forwards a domain's mail to a URL) and delivery events, and both the
inbound posts and the event webhooks carry an HMAC-SHA256 signature
(timestamp + token, keyed with the account's webhook signing key). Postmark's
inbound webhook has no signature (basic auth only); SendGrid and Resend are
reasonable alternatives and can be added as further adapters - nothing
outside this module knows it is Mailgun.

Setup the business owner does in Mailgun (shown in the connect screen):
* a verified sending domain;
* a Route: match_recipient("<inbound address>") -> forward("<webhook URL>/inbound");
* webhooks for delivered / permanent_fail -> "<webhook URL>/events".

Statuses: Mailgun reports accepted, delivered and failed. Its "opened" event
depends on tracking pixels that mail apps block or pre-fetch, so it is not
treated as "read" - email has no reliable read status.
"""
import json
import logging
import time
from email.utils import getaddresses, parseaddr

from django.conf import settings
from django.core.cache import cache

from .base import (AmbiguousSend, ChannelAdapter, Field, InboundAttachment, InboundMessage, ProviderError, SendResult, SignatureError,
                   StatusUpdate, hmac_hex, http, safe_equal)
from .registry import register

logger = logging.getLogger(__name__)

REGIONS = {'us': 'https://api.mailgun.net', 'eu': 'https://api.eu.mailgun.net'}
AUTO_HEADERS = ('auto-submitted', 'x-autoreply', 'x-autorespond', 'precedence')


def message_id(value):
    """A Message-ID without its angle brackets ('' when empty)."""
    return (value or '').strip().strip('<>').strip()


def _refs(*values):
    out = []
    for value in values:
        for part in (value or '').replace(',', ' ').split():
            mid = message_id(part)
            if mid and mid not in out:
                out.append(mid)
    return out


@register
class MailgunEmailAdapter(ChannelAdapter):
    provider = 'mailgun'
    channel_type = 'EMAIL'
    label = 'Email (Mailgun)'
    docs_url = 'https://documentation.mailgun.com/docs/mailgun/user-manual/receive-forward-store/'
    requirements = (
        'A Mailgun account with a verified sending domain.',
        'A Route that forwards mail for your inbound address to the inbound webhook URL shown below.',
        'Delivery webhooks (delivered, permanent failure) pointed at the events webhook URL shown below.',
        'Your Mailgun API key and HTTP webhook signing key.',
    )
    config_fields = (
        Field('domain', 'Sending domain', help='e.g. mail.yourbusiness.com'),
        Field('from_address', 'Send from', help='e.g. hello@mail.yourbusiness.com'),
        Field('from_name', 'Sender name', required=False),
        Field('inbound_address', 'Inbound address', help='The address your Route forwards to LeadGenius.'),
        Field('region', 'Region', required=False, help='us or eu'),
    )
    secret_fields = (
        Field('api_key', 'API key', secret=True),
        Field('webhook_signing_key', 'HTTP webhook signing key', secret=True),
    )
    capabilities = {'inbound': True, 'outbound': True, 'attachments_in': True, 'attachments_out': True,
                    'delivery_status': True, 'read_status': False, 'templates': False, 'threads': True}
    reply_window_hours = None
    max_text_length = 50000
    statuses = ('SENT', 'DELIVERED', 'FAILED')
    webhook_paths = ('inbound', 'events')

    def clean(self, config, secrets):
        from .base import ConfigError
        clean_config, clean_secrets, external = super().clean(config, secrets)
        errors = {}
        region = (clean_config.get('region') or 'us').lower()
        if region not in REGIONS:
            errors['region'] = 'Choose us or eu.'
        clean_config['region'] = region
        for key in ('from_address', 'inbound_address'):
            name, addr = parseaddr(clean_config.get(key, ''))
            if '@' not in addr or name:
                errors[key] = 'Enter a plain email address.'
            clean_config[key] = addr.lower()
        if errors:
            raise ConfigError(errors)
        return clean_config, clean_secrets, clean_config['inbound_address']

    def external_channel_id(self, config):
        return (config.get('inbound_address') or '').lower()

    def _base(self, channel):
        return settings.MAILGUN_API_BASE or REGIONS.get(channel.config.get('region') or 'us', REGIONS['us'])

    def test_connection(self, channel, secrets):
        if not secrets.get('api_key'):
            return {'ok': False, 'detail': 'Add your Mailgun API key.'}
        domain = channel.config.get('domain', '')
        response = http('GET', f'{self._base(channel)}/v3/domains/{domain}', auth=('api', secrets['api_key']))
        state = ((response.json() or {}).get('domain') or {}).get('state', '')
        if state != 'active':
            return {'ok': False, 'detail': f'Mailgun says the domain {domain} is not active yet ({state or "unknown"}).'}
        return {'ok': True, 'detail': f'Mailgun domain {domain} is active.'}

    # ── webhooks ──
    def verify(self, channel, secrets, request, path):
        key = secrets.get('webhook_signing_key')
        if not key:
            raise SignatureError('No webhook signing key is stored for this channel.')
        if path == 'events':
            try:
                sig = json.loads(request.body or b'{}').get('signature') or {}
            except ValueError:
                raise SignatureError('Malformed event.')
        else:
            sig = request.POST
        timestamp, token, signature = (str(sig.get('timestamp') or ''), str(sig.get('token') or ''),
                                       str(sig.get('signature') or ''))
        if not (timestamp and token and signature):
            raise SignatureError('Missing signature.')
        try:
            age = abs(time.time() - int(float(timestamp)))
        except ValueError:
            raise SignatureError('Bad timestamp.')
        if age > settings.CHANNEL_WEBHOOK_MAX_AGE_SECONDS:
            raise SignatureError('Stale request.')
        if not safe_equal(hmac_hex(key, timestamp + token), signature):
            raise SignatureError('Signature does not match.')
        # Mailgun's advice: refuse a token seen before (replay of a captured request).
        if not cache.add(f'mailgun-token:{channel.pk}:{token}', 1, settings.CHANNEL_WEBHOOK_MAX_AGE_SECONDS * 2):
            raise SignatureError('Replayed request.')

    def parse(self, channel, request, path):
        if path == 'events':
            return self._parse_event(json.loads(request.body or b'{}'))
        return [self._parse_inbound(channel, request)]

    def _parse_inbound(self, channel, request):
        data = request.POST
        try:
            header_list = json.loads(data.get('message-headers') or '[]')
        except ValueError:
            header_list = []
        headers = {}
        for item in header_list:
            if isinstance(item, (list, tuple)) and len(item) == 2:
                headers.setdefault(str(item[0]).lower(), str(item[1]))
        name, addr = parseaddr(data.get('from') or data.get('sender') or '')
        addr = addr.lower()
        mid = message_id(headers.get('message-id') or data.get('Message-Id'))
        auto = any(h in headers and headers[h].strip().lower() not in ('no', '') for h in AUTO_HEADERS
                   if h != 'precedence') or headers.get('precedence', '').lower() in ('bulk', 'junk', 'auto_reply', 'list')
        attachments = []
        for key in sorted(request.FILES):
            if key.startswith('attachment'):
                f = request.FILES[key]
                attachments.append(InboundAttachment(filename=f.name or 'attachment', content_type=f.content_type or '',
                                                     content=f.read(settings.CHANNEL_MAX_ATTACHMENT_BYTES + 1),
                                                     size=f.size or 0))
        recipients = [a.lower() for _, a in getaddresses([data.get('recipient') or ''])]
        return InboundMessage(
            external_id=mid or f'mailgun:{data.get("token", "")}',
            sender=addr, sender_name=name[:150],
            text=(data.get('stripped-text') or data.get('body-plain') or '').strip(),
            subject=(data.get('subject') or headers.get('subject') or '')[:300],
            thread_refs=_refs(headers.get('in-reply-to'), headers.get('references')),
            attachments=attachments,
            metadata={'message_id': mid, 'to': recipients[:5], 'auto_submitted': auto,
                      'spf': headers.get('x-mailgun-spf', ''), 'dkim': headers.get('x-mailgun-dkim-check-result', ''),
                      'sender_authenticated': headers.get('x-mailgun-spf', '').lower() == 'pass'
                      or headers.get('x-mailgun-dkim-check-result', '').lower() == 'pass'},
        )

    def _parse_event(self, body):
        event = body.get('event-data') or {}
        kind = event.get('event')
        mid = message_id(((event.get('message') or {}).get('headers') or {}).get('message-id'))
        if not mid:
            return []
        if kind == 'delivered':
            return [StatusUpdate(external_id=mid, status='DELIVERED')]
        if kind == 'failed' and event.get('severity') == 'permanent':
            status = event.get('delivery-status') or {}
            reason = status.get('description') or status.get('message') or event.get('reason') or 'Delivery failed.'
            return [StatusUpdate(external_id=mid, status='FAILED', error=str(reason)[:300])]
        return []      # accepted, temporary failures (Mailgun retries), opens and clicks are not statuses here

    def event_key(self, event):
        if isinstance(event, StatusUpdate):
            return f'status:{event.external_id}:{event.status}'
        return f'message:{event.external_id}'

    # ── sending ──
    def send(self, channel, secrets, outbound):
        if not secrets.get('api_key'):
            raise ProviderError('No Mailgun API key is stored for this channel.', code='no_credentials')
        cfg = channel.config
        sender = cfg.get('from_address')
        if cfg.get('from_name'):
            sender = f'{cfg["from_name"]} <{sender}>'
        data = [('from', sender), ('to', outbound.to), ('subject', outbound.subject or '(no subject)'),
                ('text', outbound.text), ('h:Reply-To', cfg.get('inbound_address') or cfg.get('from_address'))]
        if outbound.in_reply_to:
            data.append(('h:In-Reply-To', f'<{outbound.in_reply_to}>'))
        if outbound.references:
            data.append(('h:References', ' '.join(f'<{r}>' for r in outbound.references[-20:])))
        files = []
        for a in outbound.attachments:
            a.file.open('rb')
            files.append(('attachment', (a.filename, a.file.read(), a.content_type)))
            a.file.close()
        response = http('POST', f'{self._base(channel)}/v3/{cfg.get("domain")}/messages',
                        auth=('api', secrets['api_key']), data=data, files=files or None)
        mid = message_id((response.json() or {}).get('id'))
        if not mid:
            raise AmbiguousSend('Mailgun answered without a message id.')
        return SendResult(external_id=mid, metadata={'message_id': mid, 'subject': outbound.subject})
