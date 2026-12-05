"""
Meta channels (docs/OMNICHANNEL.md §5-7): WhatsApp Business Platform (Cloud
API), Instagram messaging (Instagram API with Instagram Login) and Facebook
Messenger (Pages). Official Graph APIs only.

Shared by all three:
* webhook set-up handshake: GET with hub.mode=subscribe, hub.verify_token
  (generated per channel, shown to the owner) and hub.challenge, echoed back;
* every POST is signed: X-Hub-Signature-256 = "sha256=" + HMAC-SHA256 of the
  raw body with the Meta app secret. A bad or missing signature is refused.
* each provider's customer-service window is 24 hours from the customer's last
  message. Outside it WhatsApp needs an approved template (staff only, never
  the AI); Messenger and Instagram replies are refused by policy.py.

The owner's Meta app must be live with the messaging permissions approved
(whatsapp_business_messaging; instagram_business_basic +
instagram_business_manage_messages; pages_messaging). That review is outside
LeadGenius, so these channels stay "awaiting credentials" until an owner
connects a real account.
"""
import json
import re
from datetime import datetime, timezone as dt_timezone

from django.conf import settings
from django.http import HttpResponse

from .base import (AmbiguousSend, ChannelAdapter, ConfigError, Field, InboundAttachment, InboundMessage, ProviderError,
                   SendResult, SignatureError, StatusUpdate, hmac_hex, host_allowed, http, safe_equal)

MEDIA_HOSTS = ('.fbcdn.net', '.fbsbx.com', '.cdninstagram.com', '.facebook.com', '.instagram.com', '.whatsapp.net')
from .registry import register

WA_STATUSES = {'sent': 'SENT', 'delivered': 'DELIVERED', 'read': 'READ', 'failed': 'FAILED'}
ID_RE = re.compile(r'^\d{5,30}$')


def _ts(value):
    try:
        return datetime.fromtimestamp(int(float(value)) / (1000 if float(value) > 1e11 else 1), tz=dt_timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


class MetaAdapter(ChannelAdapter):
    graph_base_setting = 'META_GRAPH_BASE'
    webhook_object = ''
    reply_window_hours = 24
    secret_fields = (
        Field('access_token', 'Access token', secret=True, help='A long-lived token with messaging permission.'),
        Field('app_secret', 'App secret', secret=True, help='Used to check that webhooks really come from Meta.'),
    )

    def _graph(self, path):
        return f'{getattr(settings, self.graph_base_setting)}/{settings.META_GRAPH_VERSION}/{path}'

    def _auth(self, secrets):
        if not secrets.get('access_token'):
            raise ProviderError('No access token is stored for this channel.', code='no_credentials')
        return {'Authorization': f'Bearer {secrets["access_token"]}'}

    def handle_get(self, channel, secrets, request):
        mode, token = request.GET.get('hub.mode'), request.GET.get('hub.verify_token')
        expected = channel.config.get('verify_token', '')
        if mode == 'subscribe' and expected and safe_equal(token, expected):
            return HttpResponse(request.GET.get('hub.challenge', '')[:200], content_type='text/plain')
        return HttpResponse('Verification failed.', status=403, content_type='text/plain')

    def verify(self, channel, secrets, request, path):
        secret = secrets.get('app_secret')
        if not secret:
            raise SignatureError('No app secret is stored for this channel.')
        header = request.headers.get('X-Hub-Signature-256', '')
        if not header.startswith('sha256='):
            raise SignatureError('Missing signature.')
        if not safe_equal(hmac_hex(secret, request.body), header[7:]):
            raise SignatureError('Signature does not match.')

    def _body(self, request):
        try:
            body = json.loads(request.body or b'{}')
        except ValueError:
            return {}
        return body if isinstance(body, dict) and body.get('object') == self.webhook_object else {}

    def event_key(self, event):
        if isinstance(event, StatusUpdate):
            return f'status:{event.external_id}:{event.status}'
        return f'message:{event.external_id}'

    def fetch_attachment(self, channel, secrets, ref):
        """Messenger/Instagram give a CDN URL in the webhook; fetch it once."""
        if not host_allowed(ref, MEDIA_HOSTS):
            raise ProviderError('This file is not hosted by Meta, so it was not downloaded.')
        response = http('GET', ref, stream=False)
        return response.content, response.headers.get('Content-Type', 'application/octet-stream'), ''


@register
class WhatsAppCloudAdapter(MetaAdapter):
    provider = 'meta_whatsapp'
    channel_type = 'WHATSAPP'
    label = 'WhatsApp Business (Cloud API)'
    docs_url = 'https://developers.facebook.com/documentation/business-messaging/whatsapp/'
    webhook_object = 'whatsapp_business_account'
    requirements = (
        'A Meta business portfolio with a WhatsApp Business Account and a registered phone number.',
        'A Meta app, live, with the whatsapp_business_messaging permission.',
        'The webhook URL and verify token below set in the app, subscribed to "messages".',
        'A permanent (system user) access token and the app secret.',
        'Customers must message you first, or have opted in to receive your templates.',
    )
    config_fields = (
        Field('phone_number_id', 'Phone number id', help='From WhatsApp Manager > API setup.'),
        Field('business_account_id', 'WhatsApp Business Account id', required=False),
        Field('display_phone_number', 'Phone number shown to customers', required=False),
        Field('templates', 'Approved template names', required=False,
              help='Comma-separated. Only these can be sent outside the 24-hour window.'),
    )
    capabilities = {'inbound': True, 'outbound': True, 'attachments_in': True, 'attachments_out': True,
                    'delivery_status': True, 'read_status': True, 'templates': True, 'threads': False}
    max_text_length = 4096
    statuses = ('SENT', 'DELIVERED', 'READ', 'FAILED')

    def clean(self, config, secrets):
        clean_config, clean_secrets, external = super().clean(config, secrets)
        if not ID_RE.match(clean_config['phone_number_id']):
            raise ConfigError({'phone_number_id': 'The phone number id is a long number from WhatsApp Manager.'})
        clean_config['templates'] = ','.join(t.strip() for t in clean_config.get('templates', '').split(',')
                                             if re.match(r'^[a-z0-9_]{1,512}$', t.strip()))
        return clean_config, clean_secrets, clean_config['phone_number_id']

    def external_channel_id(self, config):
        return config.get('phone_number_id', '')

    def templates(self, channel):
        return [t for t in (channel.config.get('templates') or '').split(',') if t]

    def test_connection(self, channel, secrets):
        response = http('GET', self._graph(channel.config['phone_number_id']), headers=self._auth(secrets),
                        params={'fields': 'display_phone_number,verified_name,quality_rating'})
        data = response.json() or {}
        return {'ok': True, 'detail': f'Connected to {data.get("verified_name") or "WhatsApp"} '
                                      f'({data.get("display_phone_number", "number")}).',
                'display_phone_number': data.get('display_phone_number', '')}

    def parse(self, channel, request, path):
        body, events = self._body(request), []
        for entry in body.get('entry') or []:
            for change in entry.get('changes') or []:
                value = change.get('value') or {}
                if (value.get('metadata') or {}).get('phone_number_id') != channel.external_channel_id:
                    continue
                names = {c.get('wa_id'): ((c.get('profile') or {}).get('name') or '') for c in value.get('contacts') or []}
                for m in value.get('messages') or []:
                    event = self._message(m, names)
                    if event is not None:
                        events.append(event)
                for s in value.get('statuses') or []:
                    status = WA_STATUSES.get(s.get('status'))
                    if status and s.get('id'):
                        error = '; '.join(str(e.get('title') or e.get('message') or e.get('code'))
                                          for e in s.get('errors') or [])[:300]
                        events.append(StatusUpdate(external_id=s['id'], status=status, error=error, at=_ts(s.get('timestamp'))))
        return events

    def _message(self, m, names):
        kind, sender = m.get('type'), m.get('from') or ''
        if not m.get('id') or not sender or kind == 'reaction':
            return None
        text, attachments = '', []
        if kind == 'text':
            text = (m.get('text') or {}).get('body', '')
        elif kind in ('image', 'document', 'audio', 'video', 'sticker'):
            media = m.get(kind) or {}
            text = media.get('caption', '')
            attachments.append(InboundAttachment(filename=media.get('filename') or f'{kind}', content_type=media.get('mime_type', ''),
                                                 external_ref=media.get('id', '')))
        elif kind == 'button':
            text = (m.get('button') or {}).get('text', '')
        elif kind == 'interactive':
            reply = (m.get('interactive') or {})
            text = ((reply.get('button_reply') or reply.get('list_reply') or {}).get('title', ''))
        elif kind == 'location':
            loc = m.get('location') or {}
            text = f"[Location] {loc.get('name') or ''} {loc.get('address') or ''} ({loc.get('latitude')}, {loc.get('longitude')})".strip()
        else:
            text = '[A message type LeadGenius cannot show yet]'
        context = m.get('context') or {}
        return InboundMessage(external_id=m['id'], sender='+' + sender.lstrip('+'), sender_name=names.get(sender, '')[:150],
                              text=text, attachments=attachments, sent_at=_ts(m.get('timestamp')),
                              thread_refs=[context['id']] if context.get('id') else [],
                              metadata={'type': kind})

    def fetch_attachment(self, channel, secrets, ref):
        headers = self._auth(secrets)
        info = http('GET', self._graph(ref), headers=headers).json() or {}
        if not host_allowed(str(info.get('url', '')), MEDIA_HOSTS):
            raise ProviderError('WhatsApp did not return a download address for this file.')
        response = http('GET', info['url'], headers=headers)
        return response.content, info.get('mime_type') or response.headers.get('Content-Type', ''), ''

    def send(self, channel, secrets, outbound):
        headers = self._auth(secrets)
        url = self._graph(f'{channel.external_channel_id}/messages')
        to = outbound.to.lstrip('+')
        base = {'messaging_product': 'whatsapp', 'recipient_type': 'individual', 'to': to}
        if outbound.template:
            t = outbound.template
            payload = dict(base, type='template', template={
                'name': t['name'], 'language': {'code': t.get('language') or 'en'},
                **({'components': [{'type': 'body', 'parameters': [{'type': 'text', 'text': str(p)[:1000]}
                                                                    for p in t.get('parameters') or []]}]}
                   if t.get('parameters') else {})})
        else:
            payload = dict(base, type='text', text={'preview_url': False, 'body': outbound.text[:self.max_text_length]})
        first = self._post(url, headers, payload)
        extra = []
        for a in outbound.attachments:
            media_id = self._upload(channel, headers, a)
            kind = 'image' if a.content_type in ('image/jpeg', 'image/png') else 'document'
            body = {'id': media_id}
            if kind == 'document':
                body['filename'] = a.filename[:240]
            try:
                extra.append(self._post(url, headers, dict(base, type=kind, **{kind: body})))
            except (ProviderError, AmbiguousSend):
                break       # the text went out; the file failure is reported in metadata
        return SendResult(external_id=first, metadata={'extra_ids': extra} if extra else {})

    def _post(self, url, headers, payload):
        data = http('POST', url, headers=headers, json=payload).json() or {}
        ids = [m.get('id') for m in data.get('messages') or [] if m.get('id')]
        if not ids:
            raise AmbiguousSend('WhatsApp answered without a message id.')
        return ids[0]

    def _upload(self, channel, headers, attachment):
        attachment.file.open('rb')
        content = attachment.file.read()
        attachment.file.close()
        data = http('POST', self._graph(f'{channel.external_channel_id}/media'), headers=headers,
                    data={'messaging_product': 'whatsapp', 'type': attachment.content_type},
                    files={'file': (attachment.filename, content, attachment.content_type)}).json() or {}
        if not data.get('id'):
            raise ProviderError('WhatsApp did not accept the file.')
        return data['id']


class _PageStyleAdapter(MetaAdapter):
    """Messenger and Instagram share the 'entry[].messaging[]' webhook shape."""
    id_field = ''
    capabilities = {'inbound': True, 'outbound': True, 'attachments_in': True, 'attachments_out': False,
                    'delivery_status': True, 'read_status': True, 'templates': False, 'threads': False}
    max_text_length = 1000
    statuses = ('SENT', 'DELIVERED', 'READ')

    def clean(self, config, secrets):
        clean_config, clean_secrets, external = super().clean(config, secrets)
        if not ID_RE.match(clean_config[self.id_field]):
            raise ConfigError({self.id_field: 'This id is a long number from the Meta dashboard.'})
        return clean_config, clean_secrets, clean_config[self.id_field]

    def external_channel_id(self, config):
        return config.get(self.id_field, '')

    def parse(self, channel, request, path):
        body, events = self._body(request), []
        for entry in body.get('entry') or []:
            if str(entry.get('id')) != channel.external_channel_id:
                continue
            for item in entry.get('messaging') or []:
                sender = str((item.get('sender') or {}).get('id') or '')
                message = item.get('message')
                if message and not message.get('is_echo') and message.get('mid') and sender:
                    attachments = [InboundAttachment(filename=a.get('type') or 'file', content_type='',
                                                     external_ref=str((a.get('payload') or {}).get('url') or ''))
                                   for a in message.get('attachments') or [] if (a.get('payload') or {}).get('url')]
                    reply_to = (message.get('reply_to') or {}).get('mid')
                    events.append(InboundMessage(external_id=message['mid'], sender=sender, text=message.get('text', ''),
                                                 attachments=attachments, sent_at=_ts(item.get('timestamp')),
                                                 thread_refs=[reply_to] if reply_to else [],
                                                 metadata={'quick_reply': bool(message.get('quick_reply'))}))
                for mid in (item.get('delivery') or {}).get('mids') or []:
                    events.append(StatusUpdate(external_id=mid, status='DELIVERED'))
                read = item.get('read') or {}
                if read.get('mid'):
                    events.append(StatusUpdate(external_id=read['mid'], status='READ'))
                elif read.get('watermark'):
                    events.append(StatusUpdate(external_id=f'watermark:{sender}:{read["watermark"]}', status='READ',
                                               at=_ts(read['watermark'])))
        return events

    def send(self, channel, secrets, outbound):
        payload = {'recipient': {'id': outbound.to}, 'messaging_type': 'RESPONSE',
                   'message': {'text': outbound.text[:self.max_text_length]}}
        data = http('POST', self._send_url(channel), headers=self._auth(secrets), json=payload).json() or {}
        if not data.get('message_id'):
            raise AmbiguousSend('Meta answered without a message id.')
        return SendResult(external_id=data['message_id'])


@register
class MessengerAdapter(_PageStyleAdapter):
    provider = 'meta_messenger'
    channel_type = 'MESSENGER'
    label = 'Facebook Messenger'
    docs_url = 'https://developers.facebook.com/docs/messenger-platform/'
    webhook_object = 'page'
    id_field = 'page_id'
    requirements = (
        'A Facebook Page you manage.',
        'A Meta app, live, with pages_messaging approved, subscribed to the Page.',
        'The webhook URL and verify token below set in the app, subscribed to messages, message_deliveries and message_reads.',
        'A Page access token and the app secret.',
        'You can reply within 24 hours of the customer\'s last message.',
    )
    config_fields = (Field('page_id', 'Page id'), Field('page_name', 'Page name', required=False))

    def _send_url(self, channel):
        return self._graph(f'{channel.external_channel_id}/messages')

    def test_connection(self, channel, secrets):
        data = http('GET', self._graph(channel.external_channel_id), headers=self._auth(secrets),
                    params={'fields': 'name'}).json() or {}
        return {'ok': True, 'detail': f'Connected to the Page {data.get("name") or channel.external_channel_id}.'}


@register
class InstagramAdapter(_PageStyleAdapter):
    provider = 'meta_instagram'
    channel_type = 'INSTAGRAM'
    label = 'Instagram messages'
    docs_url = 'https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-instagram-login/messaging-api'
    graph_base_setting = 'INSTAGRAM_GRAPH_BASE'
    webhook_object = 'instagram'
    id_field = 'instagram_account_id'
    requirements = (
        'An Instagram professional (business or creator) account.',
        'A Meta app, live, using Instagram Login with instagram_business_basic and instagram_business_manage_messages.',
        'The webhook URL and verify token below set in the app, subscribed to messages.',
        'An Instagram user access token and the app secret.',
        'Instagram allows replies within 24 hours of the customer\'s last message. Not every account has messaging '
        'access; Meta decides eligibility.',
    )
    config_fields = (Field('instagram_account_id', 'Instagram account id'),
                     Field('username', 'Instagram username', required=False))

    def _send_url(self, channel):
        return self._graph(f'{channel.external_channel_id}/messages')

    def test_connection(self, channel, secrets):
        data = http('GET', self._graph('me'), headers=self._auth(secrets),
                    params={'fields': 'user_id,username'}).json() or {}
        if str(data.get('user_id', '')) not in ('', channel.external_channel_id):
            return {'ok': False, 'detail': 'This token belongs to a different Instagram account.'}
        return {'ok': True, 'detail': f'Connected to @{data.get("username") or "instagram"}.'}
