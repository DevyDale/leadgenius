"""Phase 4: omnichannel communication (docs/OMNICHANNEL.md).

Provider HTTP is never called: adapters' requests are patched at
messaging.base.requests.request, and webhooks are signed here exactly as the
providers document it."""
import base64
import hashlib
import hmac
import json
import time
from datetime import timedelta
from unittest.mock import MagicMock, patch
from uuid import uuid4

import requests
from cryptography.fernet import Fernet
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone

from accounts.models import TenantMembership

from . import chatbot, tasks
from .customers import identity as customer_identity, privacy
from .installations import security
from .messaging import (base, channels as channel_service, credentials, inbound, outbound, policy, registry,
                        sms_twilio, verification)
from .messaging.base import AmbiguousSend, ProviderError
from .messaging.urls import webhook_path
from .models import (AgentHandover, AISettingsChange, BusinessLocation, Channel, ChannelIdentity, ChatConversation,
                     ChatMessage, CommunicationSettings, ContactVerification, ConversationEvent, ConversationNote,
                     ConversationRead, Customer, CustomerContact, MemberAccess, MessageAttachment, WebhookEvent)
from .test_customers import CustomerTestCase
from .test_tools import CONFIDENT_KB, give_plan, payloads
from .test_ai_intelligence import ok

KEY = Fernet.generate_key().decode()
SIGNING = 'mg-signing-key-123'
APP_SECRET = 'meta-app-secret-456'
AUTH_TOKEN = 'twilio-auth-token-789'
SID = 'AC' + 'a' * 32
PDF = b'%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF'

CONFIGS = {
    'mailgun': ({'domain': 'mail.bakery.test', 'from_address': 'hello@mail.bakery.test', 'from_name': 'Bakery',
                 'inbound_address': 'inbox@mail.bakery.test', 'region': 'us'},
                {'api_key': 'key-mailgun-secret', 'webhook_signing_key': SIGNING}),
    'meta_whatsapp': ({'phone_number_id': '1098765432', 'templates': 'order_update,appointment_reminder'},
                      {'access_token': 'EAAG-wa-token', 'app_secret': APP_SECRET}),
    'meta_messenger': ({'page_id': '5550001112'}, {'access_token': 'EAAG-page-token', 'app_secret': APP_SECRET}),
    'meta_instagram': ({'instagram_account_id': '1784140000'}, {'access_token': 'IGQ-token', 'app_secret': APP_SECRET}),
    'twilio_sms': ({'account_sid': SID, 'phone_number': '+256700000001'}, {'auth_token': AUTH_TOKEN}),
}


def response(status=200, body=None, headers=None, content=b''):
    r = MagicMock(status_code=status, headers=headers or {}, content=content)
    r.json.return_value = body if body is not None else {}
    return r


@override_settings(CREDENTIAL_ENCRYPTION_KEY=KEY, PUBLIC_WEBHOOK_BASE_URL='https://hooks.example.com',
                   MAILGUN_API_BASE='https://mailgun.test', META_GRAPH_BASE='https://graph.test',
                   INSTAGRAM_GRAPH_BASE='https://iggraph.test', TWILIO_API_BASE='https://twilio.test')
class ChannelTestCase(CustomerTestCase):

    def setUp(self):
        super().setUp()
        give_plan(self.tenant)        # channels are a Growth feature
        give_plan(self.other_tenant)
        security._fernet.cache_clear()
        self.addCleanup(security._fernet.cache_clear)

    def make_channel(self, provider='mailgun', business=None, status='CONNECTED', **fields):
        adapter = registry.get(provider)
        config, secrets = CONFIGS[provider]
        config = dict(config)
        if provider.startswith('meta_'):
            config['verify_token'] = 'verify-me'
        channel = Channel(business=business or self.business, channel_type=adapter.channel_type, provider=provider,
                          name=adapter.label, config=config, external_channel_id=adapter.external_channel_id(config),
                          status=status, **fields)
        credentials.store(channel, secrets, keep_existing=False)
        channel.save()
        return channel

    # ── signed webhook requests, as each provider sends them ──
    def mailgun(self, channel, sender='Sarah Lee <sarah@example.com>', subject='Cake order', text='Can I order a cake?',
                message_id=None, in_reply_to='', references='', files=None, extra_headers=(), ts=None, token=None,
                signature=None):
        ts = str(int(time.time()) if ts is None else ts)
        token = token or uuid4().hex
        message_id = message_id or f'{uuid4().hex}@mail.example.com'
        headers = [['Message-Id', f'<{message_id}>'], ['Subject', subject], ['From', sender]]
        if in_reply_to:
            headers.append(['In-Reply-To', f'<{in_reply_to}>'])
        if references:
            headers.append(['References', references])
        headers += [list(h) for h in extra_headers]
        data = {'recipient': channel.config['inbound_address'], 'sender': sender, 'from': sender, 'subject': subject,
                'stripped-text': text, 'body-plain': text, 'message-headers': json.dumps(headers), 'timestamp': ts,
                'token': token, 'signature': signature or base.hmac_hex(SIGNING, ts + token)}
        data.update(files or {})
        return self.client.post(webhook_path(channel, 'inbound'), data)

    def mailgun_event(self, channel, event, message_id, severity=None, ts=None):
        ts = str(int(time.time()) if ts is None else ts)
        token = uuid4().hex
        body = {'signature': {'timestamp': ts, 'token': token, 'signature': base.hmac_hex(SIGNING, ts + token)},
                'event-data': {'event': event, 'id': uuid4().hex, 'message': {'headers': {'message-id': message_id}},
                               **({'severity': severity} if severity else {}),
                               'delivery-status': {'description': 'Mailbox does not exist'}}}
        return self.client.post(webhook_path(channel, 'events'), json.dumps(body), content_type='application/json')

    def meta(self, channel, body, secret=APP_SECRET):
        raw = json.dumps(body).encode()
        sig = 'sha256=' + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
        return self.client.post(webhook_path(channel), raw, content_type='application/json',
                                HTTP_X_HUB_SIGNATURE_256=sig)

    def whatsapp_body(self, channel, text='Hello there', wa_id='256771234567', mid=None, extra=None, statuses=None):
        message = {'from': wa_id, 'id': mid or f'wamid.{uuid4().hex}', 'timestamp': str(int(time.time())),
                   'type': 'text', 'text': {'body': text}}
        message.update(extra or {})
        value = {'messaging_product': 'whatsapp',
                 'metadata': {'display_phone_number': '256700000002', 'phone_number_id': channel.external_channel_id},
                 'contacts': [{'profile': {'name': 'Kato'}, 'wa_id': wa_id}]}
        if statuses is not None:
            value['statuses'] = statuses
        else:
            value['messages'] = [message]
        return {'object': 'whatsapp_business_account', 'entry': [{'id': 'WABA', 'changes': [{'field': 'messages', 'value': value}]}]}

    def twilio(self, channel, data, sub='inbound', token=AUTH_TOKEN):
        path = webhook_path(channel, sub)
        sig = sms_twilio.signature(token, 'https://hooks.example.com' + path, list(data.items()))
        return self.client.post(path, data, HTTP_X_TWILIO_SIGNATURE=sig)

    def sms(self, channel, body='Hi, are you open today?', sender='+256771112223', sid=None):
        return self.twilio(channel, {'MessageSid': sid or f'SM{uuid4().hex}', 'AccountSid': SID, 'From': sender,
                                     'To': channel.external_channel_id, 'Body': body, 'NumMedia': '0'})

    def received(self, call):
        """Run a webhook call and its on-commit work (queuing the channel turn)."""
        with self.captureOnCommitCallbacks(execute=True):
            result = call()
        return result

    def turn_queued(self, message):
        return any(c.args[:2] == (tasks.channel_turn, message.pk) for c in self.enqueue.call_args_list)


# ── adapters ─────────────────────────────────────────────────────────────

class ProviderHttpClassificationTests(ChannelTestCase):

    @patch('receptionist.messaging.base.requests.request')
    def test_errors_are_classified_so_nothing_is_sent_twice(self, request):
        request.side_effect = requests.exceptions.ConnectTimeout('slow')
        with self.assertRaises(ProviderError) as e:
            base.http('POST', 'https://x.test')
        self.assertTrue(e.exception.retryable)
        request.side_effect = requests.exceptions.ReadTimeout('no answer')
        with self.assertRaises(AmbiguousSend):
            base.http('POST', 'https://x.test')
        request.side_effect = None
        for status_code, retryable in ((429, True), (503, True), (400, False), (401, False)):
            request.return_value = response(status_code, {'error': {'message': 'nope'}})
            with self.assertRaises(ProviderError) as e:
                base.http('POST', 'https://x.test')
            self.assertEqual(e.exception.retryable, retryable, status_code)
        request.return_value = response(401, {'error': {'message': 'Invalid token EAAG-secret'}})
        with self.assertRaises(ProviderError) as e:
            base.http('POST', 'https://x.test')
        self.assertNotIn('EAAG', e.exception.message)


class TwilioSignatureTests(ChannelTestCase):

    def test_signature_matches_twilios_documented_example(self):
        # Twilio's documented example; the value was cross-checked against twilio.request_validator.RequestValidator.
        url = 'https://mycompany.com/myapp.php?foo=1&bar=2'
        params = [('CallSid', 'CA1234567890ABCDE'), ('Caller', '+12349013030'), ('Digits', '1234'),
                  ('From', '+12349013030'), ('To', '+18005551212')]
        self.assertEqual(sms_twilio.signature('12345', url, params), '0/KCTR6DLpKmkAf8muzZqo1nDgQ=')

    def test_stop_and_start_keywords(self):
        self.assertEqual(sms_twilio.keyword(' STOP '), 'STOP')
        self.assertEqual(sms_twilio.keyword('unsubscribe.'), 'STOP')
        self.assertEqual(sms_twilio.keyword('Start'), 'START')
        self.assertEqual(sms_twilio.keyword('please stop calling'), '')


# ── webhooks: authenticity and replay ────────────────────────────────────

class WebhookSecurityTests(ChannelTestCase):

    def test_unknown_or_disconnected_channels_are_not_found(self):
        channel = self.make_channel()
        self.assertEqual(self.client.post('/api/channels/webhooks/mailgun/nope/inbound/', {}).status_code, 404)
        self.assertEqual(self.client.post(f'/api/channels/webhooks/twilio_sms/{channel.webhook_key}/inbound/', {}).status_code, 404)
        channel_service.disconnect(channel)
        self.assertEqual(self.mailgun(channel).status_code, 404)

    def test_bad_stale_or_replayed_signatures_are_refused_and_nothing_is_stored(self):
        channel = self.make_channel()
        self.assertEqual(self.mailgun(channel, signature='0' * 64).status_code, 403)
        self.assertEqual(self.mailgun(channel, ts=int(time.time()) - 3600).status_code, 403)
        self.assertEqual(ChatMessage.objects.filter(channel=channel).count(), 0)
        self.assertEqual(WebhookEvent.objects.count(), 0)
        self.assertEqual(self.mailgun(channel, token='same-token').status_code, 200)
        self.assertEqual(self.mailgun(channel, token='same-token').status_code, 403)     # captured and replayed

    def test_meta_handshake_and_signature(self):
        channel = self.make_channel('meta_whatsapp')
        path = webhook_path(channel)
        ok_ = self.client.get(path, {'hub.mode': 'subscribe', 'hub.verify_token': 'verify-me', 'hub.challenge': '4242'})
        self.assertEqual((ok_.status_code, ok_.content), (200, b'4242'))
        bad = self.client.get(path, {'hub.mode': 'subscribe', 'hub.verify_token': 'wrong', 'hub.challenge': '4242'})
        self.assertEqual(bad.status_code, 403)
        self.assertEqual(self.meta(channel, self.whatsapp_body(channel), secret='someone-else').status_code, 403)
        raw = json.dumps(self.whatsapp_body(channel))
        self.assertEqual(self.client.post(path, raw, content_type='application/json').status_code, 403)
        self.assertEqual(ChatMessage.objects.filter(channel=channel).count(), 0)

    def test_twilio_signature_and_account_are_checked(self):
        channel = self.make_channel('twilio_sms')
        self.assertEqual(self.twilio(channel, {'MessageSid': 'SM1', 'AccountSid': SID, 'From': '+256771112223',
                                               'To': channel.external_channel_id, 'Body': 'hi'}, token='wrong').status_code, 403)
        other = 'AC' + 'b' * 32
        self.assertEqual(self.twilio(channel, {'MessageSid': 'SM1', 'AccountSid': other, 'From': '+256771112223',
                                               'To': channel.external_channel_id, 'Body': 'hi'}).status_code, 403)

    def test_a_redelivered_event_is_processed_once(self):
        channel = self.make_channel()
        for _ in range(3):
            self.assertEqual(self.received(lambda: self.mailgun(channel, message_id='dup@mail.example.com')).status_code, 200)
        self.assertEqual(ChatMessage.objects.filter(channel=channel, role='VISITOR').count(), 1)
        self.assertEqual(WebhookEvent.objects.filter(channel=channel).count(), 1)

    def test_a_failed_event_is_rolled_back_so_the_providers_retry_processes_it(self):
        channel = self.make_channel()
        with patch('receptionist.messaging.inbound.receive', side_effect=RuntimeError('db down')):
            self.assertEqual(self.mailgun(channel, message_id='retry@mail.example.com').status_code, 500)
        self.assertEqual(WebhookEvent.objects.count(), 0)
        self.assertEqual(self.received(lambda: self.mailgun(channel, message_id='retry@mail.example.com')).status_code, 200)
        self.assertEqual(ChatMessage.objects.filter(channel=channel, role='VISITOR').count(), 1)

    def test_webhooks_are_rate_limited_per_channel(self):
        channel = self.make_channel()
        with patch('receptionist.webhook_views.RATE_PER_MINUTE', 2):
            codes = [self.mailgun(channel).status_code for _ in range(3)]
        self.assertEqual(codes[-1], 429)

    def test_credentials_are_stored_encrypted(self):
        channel = self.make_channel()
        raw = Channel.objects.get(pk=channel.pk).credentials_encrypted
        self.assertNotIn('key-mailgun-secret', raw)
        self.assertEqual(credentials.read(channel)['api_key'], 'key-mailgun-secret')


# ── inbound email ────────────────────────────────────────────────────────

class InboundEmailTests(ChannelTestCase):

    def test_new_email_creates_customer_conversation_and_message_and_queues_the_answer(self):
        loc = BusinessLocation.objects.create(business=self.business, name='Kampala', is_primary=True)
        channel = self.make_channel(business_location=loc, default_assignee=self.member)
        response_ = self.received(lambda: self.mailgun(channel, message_id='first@mail.example.com'))
        self.assertEqual(response_.status_code, 200)
        conversation = ChatConversation.objects.get(channel=channel)
        self.assertEqual((conversation.channel_type, conversation.contact_address, conversation.contact_name,
                          conversation.subject, conversation.business_location_id, conversation.assigned_to_id),
                         ('EMAIL', 'sarah@example.com', 'Sarah Lee', 'Cake order', loc.pk, self.member.pk))
        message = conversation.messages.get()
        self.assertEqual((message.role, message.text, message.external_id), ('VISITOR', 'Can I order a cake?',
                                                                             'first@mail.example.com'))
        customer = conversation.customer
        self.assertEqual((customer.source, customer.display_name), ('EMAIL', 'Sarah Lee'))
        contact = customer.contacts.get()
        self.assertEqual((contact.normalized, contact.verified), ('sarah@example.com', False))   # never verified by receipt
        self.assertFalse(ChannelIdentity.objects.get(address='sarah@example.com').verified)
        self.assertTrue(self.turn_queued(message))
        self.assertTrue(ConversationEvent.objects.filter(conversation=conversation, kind='ROUTED').exists())

    def test_replies_thread_into_the_same_conversation_and_new_subjects_start_a_new_one(self):
        channel = self.make_channel()
        self.received(lambda: self.mailgun(channel, message_id='a@x.test'))
        conversation = ChatConversation.objects.get(channel=channel)
        out = ChatMessage.objects.create(conversation=conversation, role='STAFF', text='Yes!', channel=channel,
                                         channel_type='EMAIL', external_id='reply-1@mail.bakery.test', delivery_status='SENT')
        conversation.status = 'CLOSED'
        conversation.save()
        # A reply to our message, from a different address: still the same thread.
        self.received(lambda: self.mailgun(channel, sender='sarah.work@example.com', subject='Re: Cake order',
                                           in_reply_to=out.external_id, references=f'<a@x.test> <{out.external_id}>'))
        conversation.refresh_from_db()
        self.assertEqual(conversation.messages.filter(role='VISITOR').count(), 2)
        self.assertEqual(conversation.status, 'ACTIVE')                       # reopened
        self.received(lambda: self.mailgun(channel, subject='Re: Cake order'))
        self.assertEqual(ChatConversation.objects.filter(channel=channel).count(), 1)   # same sender + subject, open
        self.received(lambda: self.mailgun(channel, subject='Invoice question'))
        self.assertEqual(ChatConversation.objects.filter(channel=channel).count(), 2)

    def test_auto_replies_are_stored_but_never_answered(self):
        channel = self.make_channel()
        self.received(lambda: self.mailgun(channel, extra_headers=[('Auto-Submitted', 'auto-replied')]))
        message = ChatMessage.objects.get(channel=channel)
        self.assertFalse(self.turn_queued(message))
        self.assertFalse(ChatMessage.objects.filter(channel=channel, role='VISITOR').exclude(pk=message.pk).exists())

    def test_mail_from_our_own_address_is_ignored(self):
        channel = self.make_channel()
        self.received(lambda: self.mailgun(channel, sender='inbox@mail.bakery.test'))
        self.assertFalse(ChatMessage.objects.filter(channel=channel).exists())

    def test_attachments_are_checked_and_stored_privately(self):
        channel = self.make_channel()
        files = {'attachment-1': SimpleUploadedFile('menu.pdf', PDF, content_type='application/pdf'),
                 'attachment-2': SimpleUploadedFile('invoice.pdf.exe', b'MZ\x90\x00binary', content_type='application/pdf'),
                 'attachment-3': SimpleUploadedFile('page.html', b'<html><script>x</script>', content_type='text/html')}
        self.received(lambda: self.mailgun(channel, files=files))
        rows = {a.filename: a for a in MessageAttachment.objects.all()}
        self.assertEqual(rows['menu.pdf'].status, 'STORED')
        self.assertEqual(rows['menu.pdf'].content_type, 'application/pdf')
        self.assertEqual(rows['invoice.pdf.exe'].status, 'REJECTED')
        self.assertEqual(rows['page.html'].status, 'REJECTED')
        self.assertNotIn('media', rows['menu.pdf'].file.path.split('/private_media/')[0].split('/')[-1:])
        self.assertIn('private_media', rows['menu.pdf'].file.path)


# ── other channels: inbound ──────────────────────────────────────────────

class InboundMessagingChannelTests(ChannelTestCase):

    def test_whatsapp_text_media_and_statuses(self):
        channel = self.make_channel('meta_whatsapp')
        self.received(lambda: self.meta(channel, self.whatsapp_body(channel, mid='wamid.1')))
        conversation = ChatConversation.objects.get(channel=channel)
        self.assertEqual((conversation.contact_address, conversation.contact_name), ('+256771234567', 'Kato'))
        self.assertEqual(conversation.customer.contacts.get().normalized, '+256771234567')
        self.received(lambda: self.meta(channel, self.whatsapp_body(channel, mid='wamid.2', extra={
            'type': 'image', 'image': {'id': 'media-77', 'mime_type': 'image/jpeg', 'caption': 'This one'}})))
        pending = MessageAttachment.objects.get()
        self.assertEqual((pending.status, pending.external_ref), ('PENDING', 'media-77'))
        self.assertTrue(any(c.args[:2] == (tasks.fetch_channel_attachment, pending.pk) for c in self.enqueue.call_args_list))
        # A message for another number on the same WhatsApp account is not ours.
        other = self.whatsapp_body(channel, mid='wamid.3')
        other['entry'][0]['changes'][0]['value']['metadata']['phone_number_id'] = '999'
        self.received(lambda: self.meta(channel, other))
        self.assertEqual(ChatMessage.objects.filter(channel=channel).count(), 2)

    @patch('receptionist.messaging.base.requests.request')
    def test_whatsapp_media_is_fetched_only_from_meta(self, request):
        channel = self.make_channel('meta_whatsapp')
        self.received(lambda: self.meta(channel, self.whatsapp_body(channel, extra={
            'type': 'document', 'document': {'id': 'media-9', 'mime_type': 'application/pdf', 'filename': 'menu.pdf'}})))
        row = MessageAttachment.objects.get()
        request.side_effect = [response(200, {'url': 'https://lookaside.fbsbx.com/x', 'mime_type': 'application/pdf'}),
                               response(200, content=PDF, headers={'Content-Type': 'application/pdf'})]
        tasks.fetch_channel_attachment(row.pk)
        row.refresh_from_db()
        self.assertEqual((row.status, row.filename, row.size), ('STORED', 'menu.pdf', len(PDF)))
        self.assertEqual(request.call_args_list[1].kwargs['headers']['Authorization'], 'Bearer EAAG-wa-token')
        # An address that is not Meta's is never requested.
        self.received(lambda: self.meta(channel, self.whatsapp_body(channel, extra={
            'type': 'document', 'document': {'id': 'media-10', 'mime_type': 'application/pdf'}})))
        row2 = MessageAttachment.objects.exclude(pk=row.pk).get()
        request.reset_mock()
        request.side_effect = [response(200, {'url': 'https://evil.example.com/steal'})]
        tasks.fetch_channel_attachment(row2.pk)
        row2.refresh_from_db()
        self.assertEqual(row2.status, 'FAILED')
        self.assertEqual(request.call_count, 1)

    def test_messenger_ignores_echoes_and_reads_watermarks(self):
        channel = self.make_channel('meta_messenger')
        entry = lambda items: {'object': 'page', 'entry': [{'id': channel.external_channel_id, 'messaging': items}]}
        self.received(lambda: self.meta(channel, entry([
            {'sender': {'id': '7001'}, 'recipient': {'id': channel.external_channel_id}, 'timestamp': int(time.time() * 1000),
             'message': {'mid': 'm.1', 'text': 'Do you deliver?'}},
            {'sender': {'id': channel.external_channel_id}, 'recipient': {'id': '7001'},
             'message': {'mid': 'm.2', 'text': 'our own reply', 'is_echo': True}}])))
        conversation = ChatConversation.objects.get(channel=channel)
        self.assertEqual(conversation.messages.count(), 1)
        sent = ChatMessage.objects.create(conversation=conversation, role='STAFF', text='Yes', channel=channel,
                                          channel_type='MESSENGER', external_id='m.out', delivery_status='SENT')
        later = int((timezone.now() + timedelta(seconds=5)).timestamp() * 1000)
        self.received(lambda: self.meta(channel, entry([{'sender': {'id': '7001'}, 'read': {'watermark': later}}])))
        sent.refresh_from_db()
        self.assertEqual(sent.delivery_status, 'READ')

    def test_instagram_message(self):
        channel = self.make_channel('meta_instagram')
        body = {'object': 'instagram', 'entry': [{'id': channel.external_channel_id, 'messaging': [
            {'sender': {'id': '8811'}, 'recipient': {'id': channel.external_channel_id}, 'timestamp': int(time.time() * 1000),
             'message': {'mid': 'ig.1', 'text': 'Price for a birthday cake?'}}]}]}
        self.received(lambda: self.meta(channel, body))
        conversation = ChatConversation.objects.get(channel=channel)
        self.assertEqual((conversation.channel_type, conversation.contact_address), ('INSTAGRAM', '8811'))
        self.assertFalse(conversation.customer.contacts.exists())       # an Instagram id is not an email or phone

    def test_sms_inbound_and_stop_is_recorded_as_the_customers_choice(self):
        channel = self.make_channel('twilio_sms')
        r = self.received(lambda: self.sms(channel))
        self.assertEqual(r['Content-Type'], 'text/xml')
        conversation = ChatConversation.objects.get(channel=channel)
        self.received(lambda: self.sms(channel, body='STOP'))
        stop = conversation.messages.get(text='STOP')
        self.assertFalse(self.turn_queued(stop))
        customer = conversation.customer
        self.assertFalse(privacy.may_contact(customer, 'SMS', 'SERVICE'))
        self.assertEqual(privacy.current_consent(customer)[('SMS', 'SERVICE')].source, 'CUSTOMER')
        self.client.force_login(self.owner)
        reply = self.api(self.owner).post(self.url(f'inbox/{conversation.pk}/reply/'), {'message': 'Are you sure?'},
                                          format='json')
        self.assertEqual((reply.status_code, reply.json()['code']), (409, 'opted_out'))
        self.received(lambda: self.sms(channel, body='START'))
        self.assertTrue(privacy.may_contact(customer, 'SMS', 'SERVICE'))
        self.assertFalse(privacy.may_contact(customer, 'SMS', 'MARKETING'))   # marketing is never re-granted by START


# ── identity across channels ─────────────────────────────────────────────

class ChannelIdentityTests(ChannelTestCase):

    def test_an_unverified_match_never_links_two_people(self):
        lead, _ = self.capture()                       # website: sarah@example.com, unverified
        channel = self.make_channel()
        self.received(lambda: self.mailgun(channel))
        email_customer = ChatConversation.objects.get(channel=channel).customer
        self.assertNotEqual(email_customer.pk, lead.customer_id)
        self.assertTrue(customer_identity.duplicate_candidates(self.business))   # shown to staff as a possible duplicate

    def test_a_verified_contact_links_and_the_identity_is_verified(self):
        lead, _ = self.capture()
        contact = lead.customer.contacts.get(kind='EMAIL')
        customer_identity.verify_contact(contact, self.owner, 'Confirmed by phone')
        channel = self.make_channel()
        self.received(lambda: self.mailgun(channel))
        conversation = ChatConversation.objects.get(channel=channel)
        self.assertEqual(conversation.customer_id, lead.customer_id)
        ident = ChannelIdentity.objects.get(address='sarah@example.com')
        self.assertEqual((ident.verified, ident.link_method), (True, 'VERIFIED_CONTACT'))

    def test_same_sender_on_the_same_channel_keeps_one_profile(self):
        channel = self.make_channel('twilio_sms')
        self.received(lambda: self.sms(channel))
        ChatConversation.objects.filter(channel=channel).update(status='CLOSED')
        self.received(lambda: self.sms(channel, body='Me again'))
        self.assertEqual(ChatConversation.objects.filter(channel=channel).count(), 2)
        self.assertEqual(len({c.customer_id for c in ChatConversation.objects.filter(channel=channel)}), 1)

    def test_cross_channel_continuation_needs_verified_identity_and_never_joins_website_chats(self):
        lead, website_chat = self.capture(phone='+256771112223')
        customer = lead.customer
        phone = customer.contacts.get(kind='PHONE')
        customer_identity.verify_contact(phone, self.owner, 'Checked in person')
        sms = self.make_channel('twilio_sms')
        wa = self.make_channel('meta_whatsapp')
        self.received(lambda: self.sms(sms))
        sms_conversation = ChatConversation.objects.get(channel=sms)
        self.assertNotEqual(sms_conversation.pk, website_chat.pk)            # never into the website chat
        self.assertEqual(sms_conversation.customer_id, customer.pk)
        self.received(lambda: self.meta(wa, self.whatsapp_body(wa, wa_id='256771112223')))
        joined = ChatMessage.objects.get(channel=wa).conversation
        self.assertEqual(joined.pk, sms_conversation.pk)                     # same verified person, open conversation
        self.assertTrue(ConversationEvent.objects.filter(conversation=joined, kind='CHANNEL_JOINED').exists())
        # The reply goes back on the channel the customer last used.
        self.assertEqual(policy.reply_target(joined), (wa, '+256771112223'))
        # Their next WhatsApp message stays there, without joining again.
        self.received(lambda: self.meta(wa, self.whatsapp_body(wa, wa_id='256771112223')))
        self.assertEqual(ChatMessage.objects.filter(channel=wa).values('conversation').distinct().count(), 1)
        self.assertEqual(ConversationEvent.objects.filter(conversation=joined, kind='CHANNEL_JOINED').count(), 1)
        # A business that turns it off gets separate conversations.
        ChatConversation.objects.filter(pk=joined.pk).update(status='CLOSED')
        CommunicationSettings.objects.create(business=self.business, continue_across_channels=False)
        self.received(lambda: self.sms(sms))
        self.received(lambda: self.meta(wa, self.whatsapp_body(wa, wa_id='256771112223')))
        self.assertEqual(ChatConversation.objects.filter(channel=wa).count(), 1)
        self.assertNotEqual(ChatConversation.objects.get(channel=wa).pk,
                            ChatConversation.objects.filter(channel=sms).exclude(pk=joined.pk).get().pk)

    def test_unverified_sender_is_not_joined_to_another_channels_conversation(self):
        lead, _ = self.capture(phone='+256771112223')             # phone typed in chat: unverified
        sms = self.make_channel('twilio_sms')
        wa = self.make_channel('meta_whatsapp')
        self.received(lambda: self.sms(sms))
        self.received(lambda: self.meta(wa, self.whatsapp_body(wa, wa_id='256771112223')))
        self.assertNotEqual(ChatMessage.objects.get(channel=wa).conversation_id,
                            ChatMessage.objects.get(channel=sms).conversation_id)

    def test_staff_can_link_a_sender_to_a_customer_and_it_is_recorded(self):
        lead, _ = self.capture()
        channel = self.make_channel('meta_instagram')
        body = {'object': 'instagram', 'entry': [{'id': channel.external_channel_id, 'messaging': [
            {'sender': {'id': '8811'}, 'message': {'mid': 'ig.9', 'text': 'Hi it is Sarah'}}]}]}
        self.received(lambda: self.meta(channel, body))
        conversation = ChatConversation.objects.get(channel=channel)
        member = self.api(self.member)
        url = self.url(f'inbox/{conversation.pk}/link-customer/')
        self.assertEqual(member.post(url, {'customer_id': lead.customer_id}, format='json').status_code, 403)
        r = self.api(self.owner).post(url, {'customer_id': lead.customer_id}, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        ident = ChannelIdentity.objects.get(address='8811')
        self.assertEqual((ident.customer_id, ident.verified, ident.link_method, ident.linked_by_id),
                         (lead.customer_id, True, 'STAFF', self.owner.pk))
        self.assertTrue(lead.customer.events.filter(action='LINKED').exists())
        self.assertTrue(ConversationEvent.objects.filter(conversation=conversation, kind='IDENTITY').exists())

    def test_merge_moves_channel_identities_and_undo_moves_them_back(self):
        lead, _ = self.capture()
        channel = self.make_channel()
        self.received(lambda: self.mailgun(channel))
        email_customer = ChatConversation.objects.get(channel=channel).customer
        record = customer_identity.merge(lead.customer, email_customer, self.owner)
        self.assertEqual(ChannelIdentity.objects.get().customer_id, lead.customer_id)
        customer_identity.revert_merge(record, self.owner)
        self.assertEqual(ChannelIdentity.objects.get().customer_id, email_customer.pk)

    def test_erasure_removes_channel_details(self):
        channel = self.make_channel()
        self.received(lambda: self.mailgun(channel, files={
            'attachment-1': SimpleUploadedFile('menu.pdf', PDF, content_type='application/pdf')}))
        conversation = ChatConversation.objects.get(channel=channel)
        ConversationNote.objects.create(business=self.business, conversation=conversation, text='Sarah is allergic')
        path = MessageAttachment.objects.get().file.path
        privacy.erase(conversation.customer, self.owner)
        conversation.refresh_from_db()
        self.assertEqual((conversation.contact_address, conversation.contact_name, conversation.subject), ('', '', ''))
        self.assertEqual(conversation.messages.get().metadata, {})
        self.assertFalse(ChannelIdentity.objects.exists())
        self.assertFalse(ConversationNote.objects.exists())
        self.assertFalse(MessageAttachment.objects.exists())
        import os
        self.assertFalse(os.path.exists(path))

    def test_export_includes_channel_identities(self):
        channel = self.make_channel()
        self.received(lambda: self.mailgun(channel))
        data = privacy.export(ChatConversation.objects.get(channel=channel).customer, self.owner)
        self.assertEqual(data['channel_identities'][0]['address'], 'sarah@example.com')
        self.assertEqual(data['conversations'][0]['channel'], 'EMAIL')


# ── outbound delivery ────────────────────────────────────────────────────

class DeliveryTests(ChannelTestCase):

    def email_conversation(self):
        channel = self.make_channel()
        self.received(lambda: self.mailgun(channel, message_id='in-1@x.test'))
        return channel, ChatConversation.objects.get(channel=channel)

    def reply(self, conversation, user=None, **data):
        payload = {'message': 'We can do that on Friday.', **data}
        with self.captureOnCommitCallbacks(execute=True):
            return self.api(user or self.member).post(self.url(f'inbox/{conversation.pk}/reply/'), payload, format='json')

    @patch('receptionist.messaging.base.requests.request')
    def test_staff_email_reply_is_threaded_sent_once_and_takes_over(self, request):
        channel, conversation = self.email_conversation()
        r = self.reply(conversation)
        self.assertEqual(r.status_code, 201, r.content)
        message = ChatMessage.objects.get(pk=r.json()['id'])
        self.assertEqual((message.delivery_status, message.channel_id, message.sent_by_id), ('QUEUED', channel.pk, self.member.pk))
        self.assertTrue(any(c.args[:2] == (tasks.deliver_message, message.pk) for c in self.enqueue.call_args_list))
        conversation.refresh_from_db()
        self.assertEqual((conversation.status, conversation.handled_by_id), ('ESCALATED', self.member.pk))
        self.assertTrue(ConversationEvent.objects.filter(conversation=conversation, kind='TAKEN_OVER').exists())

        request.return_value = response(200, {'id': '<out-1@mail.bakery.test>', 'message': 'Queued. Thank you.'})
        self.assertEqual(outbound.deliver(message.pk), ('sent', None))
        self.assertEqual(outbound.deliver(message.pk), ('skip', None))       # a duplicate job sends nothing
        self.assertEqual(request.call_count, 1)
        data = dict(request.call_args.kwargs['data'])
        self.assertEqual(data['to'], 'sarah@example.com')
        self.assertEqual(data['subject'], 'Re: Cake order')
        self.assertEqual(data['h:In-Reply-To'], '<in-1@x.test>')
        self.assertEqual(data['h:Reply-To'], 'inbox@mail.bakery.test')
        self.assertEqual(request.call_args.kwargs['auth'], ('api', 'key-mailgun-secret'))
        message.refresh_from_db()
        self.assertEqual((message.delivery_status, message.external_id), ('SENT', 'out-1@mail.bakery.test'))
        channel.refresh_from_db()
        self.assertIsNotNone(channel.last_outbound_at)
        self.assertEqual(channel_service.integration_state(channel), 'messages_verified')

    @patch('receptionist.messaging.base.requests.request')
    def test_transient_errors_retry_then_fail_and_ambiguous_sends_are_never_repeated(self, request):
        channel, conversation = self.email_conversation()
        message = ChatMessage.objects.get(pk=self.reply(conversation).json()['id'])
        request.return_value = response(503)
        for attempt in range(outbound.MAX_ATTEMPTS - 1):
            self.assertEqual(outbound.deliver(message.pk)[0], 'retry')
        self.assertEqual(outbound.deliver(message.pk)[0], 'failed')
        message.refresh_from_db()
        self.assertEqual(message.delivery_status, 'FAILED')

        second = ChatMessage.objects.get(pk=self.reply(conversation).json()['id'])
        request.side_effect = requests.exceptions.ReadTimeout('no answer')
        self.assertEqual(outbound.deliver(second.pk)[0], 'unknown')
        self.assertEqual(outbound.deliver(second.pk)[0], 'skip')
        second.refresh_from_db()
        self.assertEqual(second.delivery_status, 'UNKNOWN')
        # A person can choose to resend it.
        with self.captureOnCommitCallbacks(execute=True):
            r = self.api(self.member).post(self.url(f'inbox/messages/{second.pk}/retry/'))
        self.assertEqual(r.status_code, 200)
        second.refresh_from_db()
        self.assertEqual(second.delivery_status, 'QUEUED')

    def test_stale_sending_becomes_unknown(self):
        channel, conversation = self.email_conversation()
        message = ChatMessage.objects.get(pk=self.reply(conversation).json()['id'])
        ChatMessage.objects.filter(pk=message.pk).update(delivery_status='SENDING',
                                                         status_updated_at=timezone.now() - timedelta(minutes=30))
        self.assertEqual(outbound.sweep()['unknown'], 1)
        message.refresh_from_db()
        self.assertEqual(message.delivery_status, 'UNKNOWN')

    def test_status_updates_only_move_forward_and_failures_after_sending_are_kept(self):
        channel, conversation = self.email_conversation()
        message = ChatMessage.objects.create(conversation=conversation, role='STAFF', text='x', channel=channel,
                                             channel_type='EMAIL', external_id='out-9@mail.bakery.test', delivery_status='SENT')
        self.mailgun_event(channel, 'delivered', '<out-9@mail.bakery.test>')
        message.refresh_from_db()
        self.assertEqual(message.delivery_status, 'DELIVERED')
        self.mailgun_event(channel, 'opened', '<out-9@mail.bakery.test>')     # not a read receipt
        self.mailgun_event(channel, 'failed', '<out-9@mail.bakery.test>', severity='temporary')
        message.refresh_from_db()
        self.assertEqual(message.delivery_status, 'DELIVERED')
        self.mailgun_event(channel, 'failed', '<out-9@mail.bakery.test>', severity='permanent')
        message.refresh_from_db()
        self.assertEqual((message.delivery_status, message.delivery_error), ('FAILED', 'Mailbox does not exist'))

    def test_whatsapp_statuses_and_read(self):
        channel = self.make_channel('meta_whatsapp')
        self.received(lambda: self.meta(channel, self.whatsapp_body(channel)))
        conversation = ChatConversation.objects.get(channel=channel)
        out = ChatMessage.objects.create(conversation=conversation, role='STAFF', text='x', channel=channel,
                                         channel_type='WHATSAPP', external_id='wamid.out', delivery_status='SENT')
        for status_ in ('read', 'delivered'):
            self.received(lambda s=status_: self.meta(channel, self.whatsapp_body(channel, statuses=[
                {'id': 'wamid.out', 'status': s, 'timestamp': str(int(time.time())), 'recipient_id': '256771234567'}])))
        out.refresh_from_db()
        self.assertEqual(out.delivery_status, 'READ')                          # a late "delivered" does not go back

    @patch('receptionist.messaging.base.requests.request')
    def test_sms_and_messenger_and_whatsapp_send_payloads(self, request):
        sms = self.make_channel('twilio_sms')
        self.received(lambda: self.sms(sms))
        conversation = ChatConversation.objects.get(channel=sms)
        request.return_value = response(201, {'sid': 'SM999', 'status': 'queued'})
        self.assertEqual(outbound.deliver(ChatMessage.objects.get(pk=self.reply(conversation).json()['id']).pk)[0], 'sent')
        data = request.call_args.kwargs['data']
        self.assertEqual((data['To'], data['From'], data['StatusCallback'].startswith('https://hooks.example.com/')),
                         ('+256771112223', '+256700000001', True))
        self.assertEqual(request.call_args.args[1], f'https://twilio.test/2010-04-01/Accounts/{SID}/Messages.json')

        wa = self.make_channel('meta_whatsapp')
        self.received(lambda: self.meta(wa, self.whatsapp_body(wa)))
        conversation = ChatConversation.objects.get(channel=wa)
        request.return_value = response(200, {'messages': [{'id': 'wamid.sent'}]})
        self.assertEqual(outbound.deliver(ChatMessage.objects.get(pk=self.reply(conversation).json()['id']).pk)[0], 'sent')
        self.assertEqual(request.call_args.kwargs['json']['to'], '256771234567')
        self.assertEqual(request.call_args.args[1], f'https://graph.test/v25.0/{wa.external_channel_id}/messages')


# ── policy ───────────────────────────────────────────────────────────────

class PolicyTests(ChannelTestCase):

    def whatsapp_conversation(self, hours_ago=0):
        channel = self.make_channel('meta_whatsapp')
        self.received(lambda: self.meta(channel, self.whatsapp_body(channel)))
        conversation = ChatConversation.objects.get(channel=channel)
        if hours_ago:
            conversation.messages.update(created_at=timezone.now() - timedelta(hours=hours_ago))
        return channel, conversation

    def test_outside_the_24_hour_window_only_an_approved_template_from_staff(self):
        channel, conversation = self.whatsapp_conversation(hours_ago=30)
        api = self.api(self.member)
        r = api.post(self.url(f'inbox/{conversation.pk}/reply/'), {'message': 'Hello again'}, format='json')
        self.assertEqual((r.status_code, r.json()['code']), (409, 'outside_window'))
        detail = api.get(self.url(f'inbox/{conversation.pk}/')).json()
        self.assertEqual(detail['reply']['templates'], ['order_update', 'appointment_reminder'])
        self.assertFalse(detail['reply']['can_reply'])
        r = api.post(self.url(f'inbox/{conversation.pk}/reply/'),
                     {'template': {'name': 'not_approved'}}, format='json')
        self.assertEqual(r.json()['code'], 'unknown_template')
        r = api.post(self.url(f'inbox/{conversation.pk}/reply/'),
                     {'template': {'name': 'order_update', 'language': 'en', 'parameters': ['Friday']}}, format='json')
        self.assertEqual(r.status_code, 201, r.content)
        # The AI may never send outside the window, with or without a template.
        conversation.refresh_from_db()
        conversation.handled_by = None
        conversation.save()
        d = policy.check(conversation, channel, '+256771234567', role='ASSISTANT', template={'name': 'order_update'})
        self.assertEqual(d.code, 'outside_window')

    @patch('receptionist.messaging.base.requests.request')
    def test_template_payload(self, request):
        channel, conversation = self.whatsapp_conversation(hours_ago=30)
        r = self.api(self.member).post(self.url(f'inbox/{conversation.pk}/reply/'),
                                       {'template': {'name': 'order_update', 'parameters': ['Friday']}}, format='json')
        request.return_value = response(200, {'messages': [{'id': 'wamid.t'}]})
        self.assertEqual(outbound.deliver(r.json()['id'])[0], 'sent')
        sent = request.call_args.kwargs['json']
        self.assertEqual(sent['type'], 'template')
        self.assertEqual(sent['template']['name'], 'order_update')
        self.assertEqual(sent['template']['components'][0]['parameters'][0]['text'], 'Friday')

    def test_messenger_outside_window_is_refused(self):
        channel = self.make_channel('meta_messenger')
        self.received(lambda: self.meta(channel, {'object': 'page', 'entry': [{'id': channel.external_channel_id, 'messaging': [
            {'sender': {'id': '7001'}, 'message': {'mid': 'm.1', 'text': 'hi'}}]}]}))
        conversation = ChatConversation.objects.get(channel=channel)
        conversation.messages.update(created_at=timezone.now() - timedelta(hours=25))
        r = self.api(self.member).post(self.url(f'inbox/{conversation.pk}/reply/'), {'message': 'Sorry for the wait'}, format='json')
        self.assertEqual((r.status_code, r.json()['code']), (409, 'outside_window'))

    def test_marketing_and_disconnected_channels_are_refused(self):
        channel, conversation = self.whatsapp_conversation()
        self.assertEqual(policy.check(conversation, channel, '+256771234567', role='STAFF', purpose='MARKETING').code,
                         'marketing_not_enabled')
        channel_service.disconnect(channel)
        channel.refresh_from_db()
        self.assertEqual(policy.check(conversation, channel, '+256771234567', role='STAFF').code, 'channel_not_connected')

    def test_withdrawn_consent_blocks_staff_and_ai(self):
        channel, conversation = self.whatsapp_conversation()
        privacy.record_consent(conversation.customer, 'WHATSAPP', 'SERVICE', 'WITHDRAWN', self.owner)
        for role in ('STAFF', 'ASSISTANT'):
            self.assertEqual(policy.check(conversation, channel, '+256771234567', role=role).code, 'opted_out')
        privacy.record_consent(conversation.customer, 'ANY', 'SERVICE', 'WITHDRAWN', self.owner)
        conversation2 = conversation
        self.assertEqual(policy.check(conversation2, channel, '+256771234567', role='STAFF').code, 'opted_out')


# ── AI on channels ───────────────────────────────────────────────────────

@patch('receptionist.services.query_business_knowledge', return_value=CONFIDENT_KB)
@patch('receptionist.ai_client._session')
class ChannelAITests(ChannelTestCase):

    def inbound_email(self):
        channel = self.make_channel()
        self.received(lambda: self.mailgun(channel, text='When are you open?'))
        return channel, ChatMessage.objects.get(channel=channel, role='VISITOR')

    def test_the_same_agents_answer_on_email_in_email_style_and_the_reply_is_queued(self, session, _kb):
        session.return_value.post.return_value = ok('Hello Sarah,\n\nWe are open 9am-5pm on weekdays.\n\nBakery')
        channel, message = self.inbound_email()
        with self.captureOnCommitCallbacks(execute=True):
            tasks.channel_turn(message.pk, True)
        reply = ChatMessage.objects.get(conversation=message.conversation, role='ASSISTANT')
        self.assertEqual((reply.channel_id, reply.delivery_status, reply.agent), (channel.pk, 'QUEUED', 'receptionist'))
        self.assertIn('You are replying by email', payloads(session)[0]['messages'][0]['content'])
        self.assertIn('Never ask for or accept card numbers', payloads(session)[0]['messages'][0]['content'])
        self.assertTrue(any(c.args[:2] == (tasks.deliver_message, reply.pk) for c in self.enqueue.call_args_list))
        self.assertEqual(ChatMessage.objects.filter(conversation=message.conversation, role='VISITOR').count(), 1)

    def test_sms_style_and_website_has_no_channel_style(self, session, _kb):
        session.return_value.post.return_value = ok('Open 9-5 weekdays.')
        channel = self.make_channel('twilio_sms')
        self.received(lambda: self.sms(channel))
        tasks.channel_turn(ChatMessage.objects.get(channel=channel).pk, True)
        self.assertIn('You are replying by SMS', payloads(session)[0]['messages'][0]['content'])
        chatbot.route_and_respond(self.conversation, 'When are you open?')
        self.assertNotIn('You are replying', payloads(session)[1]['messages'][0]['content'])

    def test_ai_off_on_a_channel_sends_the_conversation_to_the_team(self, session, _kb):
        channel = self.make_channel(ai_enabled=False)
        self.received(lambda: self.mailgun(channel))
        message = ChatMessage.objects.get(channel=channel)
        self.assertTrue(any(c.args == (tasks.channel_turn, message.pk, False) for c in self.enqueue.call_args_list))
        tasks.channel_turn(message.pk, False)
        session.return_value.post.assert_not_called()
        conversation = message.conversation
        conversation.refresh_from_db()
        self.assertEqual(conversation.status, 'ESCALATED')
        self.assertTrue(AgentHandover.objects.filter(conversation=conversation, to_agent='human', reason='channel_ai_off').exists())

    def test_ai_reply_is_not_sent_when_a_person_took_over_meanwhile(self, session, _kb):
        session.return_value.post.return_value = ok('We are open 9-5.')
        channel, message = self.inbound_email()
        conversation = message.conversation

        def take_over(*args, **kwargs):
            ChatConversation.objects.filter(pk=conversation.pk).update(status='ESCALATED', handled_by=self.member)
            return ok('We are open 9-5.')
        session.return_value.post.side_effect = take_over
        tasks.channel_turn(message.pk, True)
        ai = ChatMessage.objects.filter(conversation=conversation, role='ASSISTANT').get()
        self.assertEqual(ai.delivery_status, 'CANCELLED')
        self.assertIn('taken this conversation over', ai.delivery_error)

    def test_queued_ai_replies_are_cancelled_on_takeover(self, session, _kb):
        session.return_value.post.return_value = ok('We are open 9-5.')
        channel, message = self.inbound_email()
        tasks.channel_turn(message.pk, True)
        ai = ChatMessage.objects.get(conversation=message.conversation, role='ASSISTANT')
        self.assertEqual(ai.delivery_status, 'QUEUED')
        r = self.api(self.member).post(self.url(f'inbox/{message.conversation_id}/takeover/'))
        self.assertEqual(r.status_code, 200)
        ai.refresh_from_db()
        self.assertEqual(ai.delivery_status, 'CANCELLED')
        self.assertEqual(outbound.deliver(ai.pk), ('skip', None))

    def test_after_hours_message_is_sent_once_and_ai_can_be_paused_after_hours(self, session, _kb):
        session.return_value.post.return_value = ok('Hi')
        CommunicationSettings.objects.create(business=self.business, business_hours={'mon': [['09:00', '09:01']]},
                                             after_hours_message='We are closed now and will reply in the morning.',
                                             ai_outside_hours=False)
        channel = self.make_channel()
        with patch('receptionist.messaging.hours.is_open', return_value=False):
            self.received(lambda: self.mailgun(channel))
            self.received(lambda: self.mailgun(channel, subject='Cake order'))
        conversation = ChatConversation.objects.get(channel=channel)
        auto = conversation.messages.filter(metadata__auto='after_hours')
        self.assertEqual(auto.count(), 1)
        self.assertEqual(auto.get().delivery_status, 'QUEUED')
        first = conversation.messages.filter(role='VISITOR').first()
        self.assertTrue(any(c.args == (tasks.channel_turn, first.pk, False) for c in self.enqueue.call_args_list))


# ── inbox API ────────────────────────────────────────────────────────────

class InboxApiTests(ChannelTestCase):

    def setUp(self):
        super().setUp()
        self.north = BusinessLocation.objects.create(business=self.business, name='North', is_primary=True)
        self.south = BusinessLocation.objects.create(business=self.business, name='South')
        self.email = self.make_channel(business_location=self.north)
        self.sms_channel = self.make_channel('twilio_sms', business_location=self.south)
        self.received(lambda: self.mailgun(self.email))
        self.received(lambda: self.sms(self.sms_channel))
        self.email_chat = ChatConversation.objects.get(channel=self.email)
        self.sms_chat = ChatConversation.objects.get(channel=self.sms_channel)

    def restrict(self, user, *locations):
        acc = MemberAccess.objects.create(membership=TenantMembership.objects.get(tenant=self.tenant, user=user),
                                          location_scope='SELECTED')
        acc.locations.set(locations)

    def test_list_shows_every_channel_with_filters(self):
        api = self.api(self.member)
        data = api.get(self.url('inbox/')).json()
        ids = [r['id'] for r in data['results']]
        self.assertIn(self.email_chat.pk, ids)
        self.assertIn(self.sms_chat.pk, ids)
        row = next(r for r in data['results'] if r['id'] == self.email_chat.pk)
        self.assertEqual((row['channel_type'], row['display_name'], row['location']['name'], row['unread'],
                          row['last_message']['role']), ('EMAIL', 'Sarah Lee', 'North', True, 'VISITOR'))
        self.assertEqual([r['id'] for r in api.get(self.url('inbox/?channel=sms')).json()['results']], [self.sms_chat.pk])
        self.assertEqual(api.get(self.url('inbox/?priority=bogus')).status_code, 400)
        api.post(self.url(f'inbox/{self.email_chat.pk}/read/'))
        unread = [r['id'] for r in api.get(self.url('inbox/?unread=1')).json()['results']]
        self.assertNotIn(self.email_chat.pk, unread)
        self.assertIn(self.sms_chat.pk, unread)
        api.patch(self.url(f'inbox/{self.sms_chat.pk}/'), {'assigned_to': self.member.pk}, format='json')
        self.assertEqual([r['id'] for r in api.get(self.url('inbox/?assignee=me')).json()['results']], [self.sms_chat.pk])

    def test_restricted_members_only_see_their_locations(self):
        self.restrict(self.member, self.north)
        api = self.api(self.member)
        ids = [r['id'] for r in api.get(self.url('inbox/')).json()['results']]
        self.assertIn(self.email_chat.pk, ids)
        self.assertNotIn(self.sms_chat.pk, ids)
        for path in (f'inbox/{self.sms_chat.pk}/', f'inbox/{self.sms_chat.pk}/notes/', f'inbox/{self.sms_chat.pk}/reply/',
                     f'inbox/{self.sms_chat.pk}/takeover/'):
            method = api.get if path.endswith(f'{self.sms_chat.pk}/') else api.post
            self.assertEqual(method(self.url(path), {'text': 'x', 'message': 'x'}, format='json').status_code, 404, path)
        # Analytics count only their conversations.
        data = api.get(self.url('communication/analytics/')).json()
        self.assertEqual(data['conversations']['by_channel'].get('EMAIL'), 1)
        self.assertNotIn('SMS', data['conversations']['by_channel'])       # unplaced website chats stay visible (Phase 1)

    def test_assignment_only_to_someone_who_can_see_it_and_history_is_kept(self):
        self.restrict(self.member, self.north)
        owner = self.api(self.owner)
        r = owner.patch(self.url(f'inbox/{self.sms_chat.pk}/'), {'assigned_to': self.member.pk}, format='json')
        self.assertEqual(r.status_code, 400)
        r = owner.patch(self.url(f'inbox/{self.email_chat.pk}/'), {'assigned_to': self.member.pk, 'priority': 'high'},
                        format='json')
        self.assertEqual(r.status_code, 200, r.content)
        kinds = [h['kind'] for h in r.json()['history']]
        self.assertIn('ASSIGNED', kinds)
        self.assertIn('PRIORITY', kinds)
        self.assertEqual(owner.patch(self.url(f'inbox/{self.email_chat.pk}/'), {'assigned_to': self.stranger.pk},
                                     format='json').status_code, 400)

    def test_detail_has_customer_context_and_ai_only_for_managers(self):
        member = self.api(self.member).get(self.url(f'inbox/{self.email_chat.pk}/?mark_read=1')).json()
        self.assertEqual(member['customer']['contacts'][0]['value'], 'sarah@example.com')
        self.assertEqual(member['reply']['channel_type'], 'EMAIL')
        self.assertTrue(member['reply']['can_reply'])
        self.assertIsNone(member['ai'])
        self.assertTrue(ConversationRead.objects.filter(user=self.member, conversation=self.email_chat).exists())
        owner = self.api(self.owner).get(self.url(f'inbox/{self.email_chat.pk}/')).json()
        self.assertEqual(owner['ai'], {'turns': [], 'handovers': []})

    def test_notes_never_reach_the_customer(self):
        api = self.api(self.member)
        r = api.post(self.url(f'inbox/{self.email_chat.pk}/notes/'), {'text': 'VIP - offer free delivery'}, format='json')
        self.assertEqual(r.status_code, 201)
        self.assertEqual(api.get(self.url(f'inbox/{self.email_chat.pk}/')).json()['notes'][0]['text'],
                         'VIP - offer free delivery')
        widget = self.client.get(f'/api/receptionist/businesses/{self.business.pk}/conversations/{self.email_chat.pk}/',
                                 HTTP_X_VISITOR_ID=self.email_chat.visitor_id)
        self.assertNotIn('VIP', widget.content.decode())
        self.assertFalse(ChatMessage.objects.filter(text__icontains='VIP').exists())

    def test_takeover_and_release(self):
        api = self.api(self.member)
        api.post(self.url(f'inbox/{self.email_chat.pk}/takeover/'))
        self.email_chat.refresh_from_db()
        self.assertEqual((self.email_chat.status, self.email_chat.handled_by_id), ('ESCALATED', self.member.pk))
        # Someone else cannot release it; the owner can.
        self.assertEqual(self.api(self.admin).post(self.url(f'inbox/{self.email_chat.pk}/release/')).status_code, 200)
        self.email_chat.refresh_from_db()
        self.assertEqual((self.email_chat.status, self.email_chat.handled_by_id), ('ACTIVE', None))
        kinds = list(ConversationEvent.objects.filter(conversation=self.email_chat).values_list('kind', flat=True))
        self.assertIn('TAKEN_OVER', kinds)
        self.assertIn('RELEASED', kinds)

    def test_attachments_download_only_inside_scope_and_as_files(self):
        self.received(lambda: self.mailgun(self.email, subject='Menu', files={
            'attachment-1': SimpleUploadedFile('menu.pdf', PDF, content_type='application/pdf')}))
        row = MessageAttachment.objects.get()
        r = self.api(self.member).get(self.url(f'inbox/attachments/{row.pk}/'))
        self.assertEqual(r.status_code, 200)
        self.assertIn('attachment', r['Content-Disposition'])
        self.assertEqual(r['X-Content-Type-Options'], 'nosniff')
        self.assertEqual(b''.join(r.streaming_content), PDF)
        self.restrict(self.member, self.south)
        self.assertEqual(self.api(self.member).get(self.url(f'inbox/attachments/{row.pk}/')).status_code, 404)
        self.assertEqual(self.api(self.stranger).get(self.url(f'inbox/attachments/{row.pk}/')).status_code, 404)

    def test_other_businesses_cannot_see_anything(self):
        stranger = self.api(self.stranger)
        self.assertEqual(stranger.get(self.url('inbox/')).status_code, 404)
        self.assertEqual(stranger.get(self.url(f'inbox/{self.email_chat.pk}/')).status_code, 404)
        self.assertEqual(stranger.get(self.url('channels/')).status_code, 404)
        own = f'/api/receptionist/businesses/{self.other_business.pk}/inbox/{self.email_chat.pk}/'
        self.assertEqual(stranger.get(own).status_code, 404)

    def test_website_replies_still_work_through_both_endpoints(self):
        api = self.api(self.member)
        r = api.post(self.url(f'conversations/{self.conversation.pk}/reply/'), {'message': 'Hi from the team'}, format='json')
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json()['role'], 'STAFF')
        msg = ChatMessage.objects.get(pk=r.json()['id'])
        self.assertEqual((msg.delivery_status, msg.channel_type), ('', 'WEBSITE'))
        r = api.post(self.url(f'inbox/{self.conversation.pk}/reply/'), {'message': 'And again'}, format='json')
        self.assertEqual(r.status_code, 201)


# ── channel management ───────────────────────────────────────────────────

class ChannelApiTests(ChannelTestCase):

    def create(self, user, provider='mailgun', **extra):
        config, secrets = CONFIGS[provider]
        return self.api(user).post(self.url('channels/'), {'provider': provider, 'config': config, 'secrets': secrets,
                                                           **extra}, format='json')

    @patch('receptionist.messaging.base.requests.request')
    def test_owner_connects_and_secrets_never_come_back(self, request):
        request.return_value = response(200, {'domain': {'state': 'active'}})
        self.assertEqual(self.create(self.member).status_code, 403)
        r = self.create(self.owner, ai_enabled=False)
        self.assertEqual(r.status_code, 201, r.content)
        body = json.dumps(r.json())
        for secret in ('key-mailgun-secret', SIGNING):
            self.assertNotIn(secret, body)
        data = r.json()
        self.assertEqual((data['status'], data['integration'], data['ai_enabled']), ('CONNECTED', 'connected_untested', False))
        self.assertEqual(sorted(data['secrets_stored']), ['api_key', 'webhook_signing_key'])
        self.assertTrue(data['webhooks']['inbound'].startswith('https://hooks.example.com/api/channels/webhooks/mailgun/'))
        audit = AISettingsChange.objects.get(action='CHANNEL_CONNECTED')
        self.assertNotIn('key-mailgun-secret', json.dumps(audit.detail))
        member_view = json.dumps(self.api(self.member).get(self.url('channels/')).json())
        self.assertNotIn('webhooks', member_view)
        self.assertNotIn('config', member_view)
        self.assertNotIn('mail.bakery.test', member_view)

    @patch('receptionist.messaging.base.requests.request')
    def test_status_follows_the_real_connection_test(self, request):
        config, _ = CONFIGS['mailgun']
        r = self.api(self.owner).post(self.url('channels/'), {'provider': 'mailgun', 'config': config,
                                                              'secrets': {'api_key': 'k'}}, format='json')
        self.assertEqual(r.json()['status'], 'AWAITING_CREDENTIALS')
        request.assert_not_called()
        request.return_value = response(401, {'message': 'Invalid private key'})
        cid = r.json()['id']
        r = self.api(self.owner).patch(self.url(f'channels/{cid}/'), {'secrets': {'webhook_signing_key': 's'}}, format='json')
        self.assertEqual(r.json()['status'], 'ERROR')
        self.assertIn('refused the credentials', r.json()['health']['detail'])
        request.return_value = response(200, {'domain': {'state': 'active'}})
        r = self.api(self.owner).post(self.url(f'channels/{cid}/test/'))
        self.assertEqual(r.json()['status'], 'CONNECTED')

    @patch('receptionist.messaging.base.requests.request', return_value=response(200, {'domain': {'state': 'active'}}))
    def test_validation_duplicates_and_disconnect(self, _request):
        r = self.api(self.owner).post(self.url('channels/'), {'provider': 'mailgun', 'config': {'domain': 'x'}}, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertIn('from_address', r.json()['fields'])
        self.assertEqual(self.api(self.owner).post(self.url('channels/'), {'provider': 'carrier_pigeon'}, format='json').status_code, 400)
        cid = self.create(self.owner).json()['id']
        # The same inbound address cannot be connected to a second business.
        from receptionist.models import Business, ChatbotPersona
        self.other_business.refresh_from_db()
        r = self.api(self.stranger).post(f'/api/receptionist/businesses/{self.other_business.pk}/channels/',
                                         {'provider': 'mailgun', 'config': CONFIGS['mailgun'][0],
                                          'secrets': CONFIGS['mailgun'][1]}, format='json')
        self.assertEqual(r.status_code, 409)
        r = self.api(self.owner).delete(self.url(f'channels/{cid}/'))
        self.assertEqual(r.json()['status'], 'DISABLED')
        channel = Channel.objects.get(pk=cid)
        self.assertEqual((channel.credentials_encrypted, channel.credential_keys), ('', []))
        self.assertTrue(AISettingsChange.objects.filter(action='CHANNEL_DISCONNECTED').exists())

    def test_meta_channels_get_a_verify_token_and_providers_are_described(self):
        with patch('receptionist.messaging.base.requests.request',
                   return_value=response(200, {'verified_name': 'Bakery', 'display_phone_number': '+256 700'})):
            r = self.create(self.owner, 'meta_whatsapp')
        self.assertEqual(r.json()['status'], 'CONNECTED')
        self.assertTrue(r.json()['config']['verify_token'])
        listing = self.api(self.owner).get(self.url('channels/')).json()
        self.assertEqual(listing['website']['channel_type'], 'WEBSITE')
        self.assertEqual({p['provider'] for p in listing['providers']},
                         {'mailgun', 'meta_whatsapp', 'meta_messenger', 'meta_instagram', 'twilio_sms'})
        wa = next(p for p in listing['providers'] if p['provider'] == 'meta_whatsapp')
        self.assertEqual(wa['reply_window_hours'], 24)
        self.assertNotIn('secret', json.dumps(wa['config_fields']).lower())

    def test_communication_settings(self):
        api = self.api(self.owner)
        r = api.put(self.url('communication-settings/'), {'business_hours': {'mon': [['17:00', '09:00']]}}, format='json')
        self.assertEqual(r.status_code, 400)
        r = api.put(self.url('communication-settings/'), {'business_hours': {'mon': [['09:00', '17:00']]},
                                                          'after_hours_message': 'Back at 9.'}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.api(self.member).put(self.url('communication-settings/'), {}, format='json').status_code, 403)
        self.assertEqual(self.api(self.member).get(self.url('communication-settings/')).json()['after_hours_message'], 'Back at 9.')
        self.assertTrue(AISettingsChange.objects.filter(action='COMMUNICATION_UPDATED').exists())


# ── contact verification ─────────────────────────────────────────────────

class VerificationTests(ChannelTestCase):

    def setUp(self):
        super().setUp()
        self.lead, _ = self.capture()
        self.customer = self.lead.customer
        self.contact = self.customer.contacts.get(kind='EMAIL')
        self.vurl = self.url(f'customers/{self.customer.pk}/contacts/{self.contact.pk}/verification/')

    def send(self, request, user=None):
        request.return_value = response(200, {'id': '<v-1@mail.bakery.test>'})
        return self.api(user or self.member).post(self.vurl)

    def sent_code(self, request):
        text = dict(request.call_args.kwargs['data'])['text']
        import re
        return re.search(r'code is (\d{6})', text).group(1), re.search(r'verify-contact/([^/\s]+)/', text).group(1)

    def test_needs_a_connected_channel(self):
        r = self.api(self.member).post(self.vurl)
        self.assertEqual((r.status_code, r.json()['code']), (409, 'no_channel'))

    @patch('receptionist.messaging.base.requests.request')
    def test_code_verifies_and_nothing_secret_is_stored_or_logged(self, request):
        self.make_channel()
        with self.assertLogs('receptionist', level='DEBUG') as logs:
            import logging
            logging.getLogger('receptionist').debug('marker')
            r = self.send(request)
        self.assertEqual(r.status_code, 201, r.content)
        code, token = self.sent_code(request)
        self.assertEqual(dict(request.call_args.kwargs['data'])['to'], 'sarah@example.com')
        row = ContactVerification.objects.get()
        self.assertNotIn(code, row.code_hash + row.token_hash)
        self.assertNotIn(code, ' '.join(logs.output))
        self.assertNotIn(code, json.dumps(r.json()))
        self.assertFalse(ChatMessage.objects.filter(text__contains=code).exists())
        self.contact.refresh_from_db()
        self.assertFalse(self.contact.verified)
        confirm = self.vurl + f'{row.pk}/confirm/'
        wrong = '000000' if code != '000000' else '111111'
        self.assertEqual(self.api(self.member).post(confirm, {'code': wrong}, format='json').json()['code'], 'wrong_code')
        r = self.api(self.member).post(confirm, {'code': code}, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        self.contact.refresh_from_db()
        self.assertTrue(self.contact.verified)
        self.assertIn('entered the code', self.contact.verification_method)
        # Single use.
        self.assertEqual(self.api(self.member).post(confirm, {'code': code}, format='json').status_code, 409)

    @patch('receptionist.messaging.base.requests.request')
    def test_attempt_limit_and_expiry(self, request):
        self.make_channel()
        self.send(request)
        row = ContactVerification.objects.get()
        confirm = self.vurl + f'{row.pk}/confirm/'
        for _ in range(verification.MAX_ATTEMPTS):
            self.api(self.member).post(confirm, {'code': 'nope'}, format='json')
        row.refresh_from_db()
        self.assertEqual(row.status, 'FAILED')
        self.send(request)
        row = ContactVerification.objects.filter(status='PENDING').get()
        code, _ = self.sent_code(request)
        ContactVerification.objects.filter(pk=row.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
        r = self.api(self.member).post(self.vurl + f'{row.pk}/confirm/', {'code': code}, format='json')
        self.assertEqual(r.json()['code'], 'expired')

    @patch('receptionist.messaging.base.requests.request')
    def test_link_needs_the_customer_to_press_confirm(self, request):
        self.make_channel()
        self.send(request)
        _, token = self.sent_code(request)
        page = self.client.get(f'/api/channels/verify-contact/{token}/')
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'Yes, this is mine', page.content)
        self.contact.refresh_from_db()
        self.assertFalse(self.contact.verified)                   # a link scanner's GET verifies nothing
        done = self.client.post(f'/api/channels/verify-contact/{token}/')
        self.assertEqual(done.status_code, 200)
        self.contact.refresh_from_db()
        self.assertTrue(self.contact.verified)
        self.assertEqual(self.client.post(f'/api/channels/verify-contact/{token}/').status_code, 409)
        self.assertEqual(self.client.get('/api/channels/verify-contact/forged-token/').status_code, 404)

    @patch('receptionist.messaging.base.requests.request')
    def test_rate_limited_and_refused_when_verified_elsewhere(self, request):
        self.make_channel()
        for _ in range(verification.PER_CONTACT_PER_HOUR):
            self.assertEqual(self.send(request).status_code, 201)
        self.assertEqual(self.send(request).status_code, 429)
        ContactVerification.objects.all().delete()
        other, _ = self.capture(visitor='v-2', name='Imposter')
        other_contact = other.customer.contacts.get(kind='EMAIL')
        customer_identity.verify_contact(other_contact, self.owner, 'Shown ID')
        self.send(request)
        code, _ = self.sent_code(request)
        row = ContactVerification.objects.get()
        r = self.api(self.member).post(self.vurl + f'{row.pk}/confirm/', {'code': code}, format='json')
        self.assertEqual(r.status_code, 409)

    @patch('receptionist.messaging.base.requests.request')
    def test_provider_failure_is_reported_honestly(self, request):
        self.make_channel()
        request.return_value = response(401, {'message': 'Forbidden'})
        r = self.api(self.member).post(self.vurl)
        self.assertEqual((r.status_code, r.json()['code']), (502, 'not_sent'))
        self.assertEqual(ContactVerification.objects.get().status, 'NOT_SENT')

    def test_another_business_cannot_verify_this_contact(self):
        self.assertEqual(self.api(self.stranger).post(self.vurl).status_code, 404)


# ── analytics ────────────────────────────────────────────────────────────

class AnalyticsTests(ChannelTestCase):

    def test_figures_come_from_records_and_separate_provider_confirmation(self):
        channel = self.make_channel()
        self.received(lambda: self.mailgun(channel))
        conversation = ChatConversation.objects.get(channel=channel)
        first = conversation.messages.get()
        ChatMessage.objects.create(conversation=conversation, role='ASSISTANT', text='Hi', channel=channel,
                                   channel_type='EMAIL', delivery_status='DELIVERED', agent='receptionist')
        ChatMessage.objects.create(conversation=conversation, role='STAFF', text='Hi again', channel=channel,
                                   channel_type='EMAIL', delivery_status='SENT')
        ChatMessage.objects.create(conversation=conversation, role='STAFF', text='Bounce', channel=channel,
                                   channel_type='EMAIL', delivery_status='FAILED')
        ChatMessage.objects.create(conversation=conversation, role='ASSISTANT', text='Not sent', channel=channel,
                                   channel_type='EMAIL', delivery_status='CANCELLED')
        data = self.api(self.owner).get(self.url('communication/analytics/?days=7')).json()
        self.assertEqual(data['conversations']['by_channel']['EMAIL'], 1)
        self.assertEqual(data['messages']['incoming']['EMAIL'], 1)
        self.assertEqual(data['messages']['outgoing']['EMAIL'], {'ai': 1, 'team': 2})
        email = next(r for r in data['delivery'] if r['channel_type'] == 'EMAIL')
        self.assertEqual((email['provider_confirmed'], email['accepted_not_confirmed'], email['failed'], email['not_sent']),
                         (1, 1, 1, 1))
        self.assertEqual(data['first_response']['any']['count'], 1)
        self.assertEqual(data['ai_assisted_conversations'], 1)
        self.assertEqual(data['team_handled_conversations'], 1)
        self.assertTrue(data['limitations'])
        self.assertEqual(self.api(self.owner).get(self.url('communication/analytics/?channel=fax')).status_code, 400)


class CapabilityTests(ChannelTestCase):

    def test_channels_are_offered_as_partial_and_named_honestly(self):
        from .platform import capabilities, entitlements
        cap = capabilities.get('communication_integrations')
        self.assertEqual(cap.status, 'partial')
        self.assertIn('own provider account', cap.note)
        self.assertTrue(entitlements.evaluate(self.business, 'communication_integrations').allowed)

    def test_channel_settings_appear_in_navigation_for_owners_only(self):
        owner = self.api(self.owner).get(self.url('workspace/')).json()
        member = self.api(self.member).get(self.url('workspace/')).json()
        self.assertIn('channels', owner['navigation']['items'])
        self.assertIn('inbox', member['navigation']['items'])
        self.assertNotIn('channels', member['navigation']['items'])
        self.assertEqual(member['user'], {'id': self.member.pk})
