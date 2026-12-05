"""
SMS through Twilio (docs/OMNICHANNEL.md §8).

Webhook authenticity: X-Twilio-Signature = base64(HMAC-SHA1(auth token,
the exact URL Twilio called + every POST parameter name and value, sorted by
name)). The URL must be the public one, so PUBLIC_WEBHOOK_BASE_URL is used
when set (a proxy in front of Django changes what the request looks like).

Opt-out: carriers and Twilio's Advanced Opt-Out handle STOP/START at the
network level; LeadGenius also records them as the customer's consent so
policy.py refuses to send before Twilio would (error 21610).

Africa's Talking (common in East Africa) is a natural second SMS adapter; it is
not built yet - this module is the only place that knows Twilio.
"""
import base64
import hashlib
import hmac
import re

from django.conf import settings
from django.http import HttpResponse

from .base import (AmbiguousSend, ChannelAdapter, ConfigError, Field, InboundAttachment, InboundMessage, ProviderError,
                   SendResult, SignatureError, StatusUpdate, host_allowed, http, safe_equal)
from .registry import register

TWILIO_STATUSES = {'sent': 'SENT', 'delivered': 'DELIVERED', 'undelivered': 'FAILED', 'failed': 'FAILED',
                   'read': 'READ'}
STOP_WORDS = {'stop', 'stopall', 'unsubscribe', 'cancel', 'end', 'quit', 'optout', 'revoke'}
START_WORDS = {'start', 'unstop', 'yes'}
E164 = re.compile(r'^\+[1-9]\d{6,14}$')
SID = re.compile(r'^AC[0-9a-fA-F]{32}$')


def signature(auth_token, url, params):
    """Twilio's documented scheme. `params` is a list of (name, value)."""
    payload = url + ''.join(f'{k}{v}' for k, v in sorted(params, key=lambda kv: kv[0]))
    digest = hmac.new(auth_token.encode('utf-8'), payload.encode('utf-8'), hashlib.sha1).digest()
    return base64.b64encode(digest).decode('ascii')


def keyword(text):
    word = (text or '').strip().lower().rstrip('.!')
    if word in STOP_WORDS:
        return 'STOP'
    if word in START_WORDS:
        return 'START'
    return ''


@register
class TwilioSmsAdapter(ChannelAdapter):
    provider = 'twilio_sms'
    channel_type = 'SMS'
    label = 'SMS (Twilio)'
    docs_url = 'https://www.twilio.com/docs/messaging'
    requirements = (
        'A Twilio account with an SMS-capable phone number (some countries need sender registration first).',
        'The incoming-message webhook of that number set to the inbound URL below (HTTP POST).',
        'Your Account SID and Auth Token.',
        'Customers who text STOP are not messaged again until they text START.',
    )
    config_fields = (
        Field('account_sid', 'Account SID'),
        Field('phone_number', 'Phone number', help='In international format, e.g. +256700000000.'),
    )
    secret_fields = (Field('auth_token', 'Auth token', secret=True),)
    capabilities = {'inbound': True, 'outbound': True, 'attachments_in': True, 'attachments_out': False,
                    'delivery_status': True, 'read_status': False, 'templates': False, 'threads': False}
    max_text_length = 1600
    statuses = ('SENT', 'DELIVERED', 'FAILED')
    webhook_paths = ('inbound', 'status')

    def clean(self, config, secrets):
        clean_config, clean_secrets, _ = super().clean(config, secrets)
        errors = {}
        number = re.sub(r'[\s()-]', '', clean_config['phone_number'])
        if not E164.match(number):
            errors['phone_number'] = 'Use international format, e.g. +256700000000.'
        if not SID.match(clean_config['account_sid']):
            errors['account_sid'] = 'An Account SID starts with AC followed by 32 characters.'
        if errors:
            raise ConfigError(errors)
        clean_config['phone_number'] = number
        return clean_config, clean_secrets, number

    def external_channel_id(self, config):
        return config.get('phone_number', '')

    def _base(self, channel):
        return f'{settings.TWILIO_API_BASE}/2010-04-01/Accounts/{channel.config["account_sid"]}'

    def _auth(self, channel, secrets):
        if not secrets.get('auth_token'):
            raise ProviderError('No Twilio auth token is stored for this channel.', code='no_credentials')
        return (channel.config['account_sid'], secrets['auth_token'])

    def test_connection(self, channel, secrets):
        data = http('GET', f'{self._base(channel)}/IncomingPhoneNumbers.json', auth=self._auth(channel, secrets),
                    params={'PhoneNumber': channel.external_channel_id}).json() or {}
        if not data.get('incoming_phone_numbers'):
            return {'ok': False, 'detail': f'{channel.external_channel_id} is not a number in this Twilio account.'}
        return {'ok': True, 'detail': f'Twilio number {channel.external_channel_id} found.'}

    # ── webhooks ──
    def _public_url(self, request):
        if settings.PUBLIC_WEBHOOK_BASE_URL:
            return settings.PUBLIC_WEBHOOK_BASE_URL + request.get_full_path()
        return request.build_absolute_uri()

    def verify(self, channel, secrets, request, path):
        token = secrets.get('auth_token')
        if not token:
            raise SignatureError('No auth token is stored for this channel.')
        params = [(k, v) for k in request.POST for v in request.POST.getlist(k)]
        expected = signature(token, self._public_url(request), params)
        if not safe_equal(expected, request.headers.get('X-Twilio-Signature', '')):
            raise SignatureError('Signature does not match.')
        if request.POST.get('AccountSid') != channel.config.get('account_sid'):
            raise SignatureError('Wrong account.')

    def parse(self, channel, request, path):
        data = request.POST
        if path == 'status':
            status = TWILIO_STATUSES.get((data.get('MessageStatus') or '').lower())
            if not status or not data.get('MessageSid'):
                return []
            error = f'Twilio error {data["ErrorCode"]}' if data.get('ErrorCode') else ''
            return [StatusUpdate(external_id=data['MessageSid'], status=status, error=error)]
        if data.get('To') != channel.external_channel_id or not data.get('MessageSid'):
            return []
        attachments = []
        try:
            media = min(int(data.get('NumMedia') or 0), 10)
        except ValueError:
            media = 0
        for i in range(media):
            url = data.get(f'MediaUrl{i}', '')
            if url.startswith('https://'):
                attachments.append(InboundAttachment(filename=f'media-{i + 1}', content_type=data.get(f'MediaContentType{i}', ''),
                                                     external_ref=url))
        body = data.get('Body', '')
        return [InboundMessage(external_id=data['MessageSid'], sender=data.get('From', ''), text=body,
                               attachments=attachments, metadata={'keyword': keyword(body)})]

    def event_key(self, event):
        if isinstance(event, StatusUpdate):
            return f'status:{event.external_id}:{event.status}'
        return f'message:{event.external_id}'

    def ok_response(self, path):
        # An empty TwiML response: Twilio sends nothing back on its own.
        return HttpResponse('<?xml version="1.0" encoding="UTF-8"?><Response></Response>', content_type='text/xml')

    def fetch_attachment(self, channel, secrets, ref):
        if not host_allowed(ref, ('api.twilio.com',)) and not ref.startswith(settings.TWILIO_API_BASE + '/'):
            raise ProviderError('This file is not hosted by Twilio, so it was not downloaded.')
        response = http('GET', ref, auth=self._auth(channel, secrets))
        return response.content, response.headers.get('Content-Type', ''), ''

    # ── sending ──
    def send(self, channel, secrets, outbound):
        from .urls import webhook_url
        data = {'From': channel.external_channel_id, 'To': outbound.to, 'Body': outbound.text[:self.max_text_length]}
        callback = webhook_url(channel, 'status')
        if callback.startswith('https://'):
            data['StatusCallback'] = callback
        result = http('POST', f'{self._base(channel)}/Messages.json', auth=self._auth(channel, secrets), data=data).json() or {}
        if not result.get('sid'):
            raise AmbiguousSend('Twilio answered without a message id.')
        return SendResult(external_id=result['sid'])
