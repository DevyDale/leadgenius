"""
Communication channel intelligence (docs/COMMUNICATION_CAPABILITIES.md).

The AI may only promise a follow-up the business can really make: a channel
LeadGenius supports, that the business has connected and that works, for
which the customer gave an address, that they have not opted out of, and
that the platform's rules allow now. Phone calls are never available (no
voice integration). Every provider call here is mocked; nothing is sent.
"""
import json
from datetime import timedelta
from unittest.mock import MagicMock, patch
from uuid import uuid4

from django.utils import timezone

from . import chatbot, tone
from .agents import registry as agent_registry
from .messaging import capabilities as caps
from .messaging import promises
from .models import (CapturedLead, Channel, ChannelIdentity, ChatConversation, Customer, CustomerConsent, FollowUp,
                     ToolExecution)
from .test_ai_intelligence import ok
from .test_tools import CONFIDENT_KB, ToolTestCase, payloads, tool_call
from .tools import agent, engine
from .tools.context import ExecutionContext

PROVIDERS = {caps.EMAIL: 'mailgun', caps.SMS: 'twilio_sms', caps.WHATSAPP: 'meta_whatsapp',
             caps.INSTAGRAM: 'meta_instagram', caps.MESSENGER: 'meta_messenger'}


class CommunicationTestCase(ToolTestCase):

    def channel(self, channel_type, status='CONNECTED', business=None, verified=True, **config):
        """A channel row. verified: real messages have been received and sent on it
        (the only state the AI may promise); False = connected, never used."""
        used = timezone.now() - timedelta(hours=1) if status == 'CONNECTED' and verified else None
        return Channel.objects.create(business=business or self.business, channel_type=channel_type,
                                      provider=PROVIDERS[channel_type], name=channel_type.title(), status=status,
                                      config=config, external_channel_id=uuid4().hex, last_inbound_at=used,
                                      last_outbound_at=used)

    def lead(self, conversation=None, **fields):
        return CapturedLead.objects.create(business=self.business, conversation=conversation or self.conversation,
                                           **fields)

    def resolve(self, **kwargs):
        kwargs.setdefault('conversation', self.conversation)
        return caps.resolve(self.business, **kwargs)

    def customer(self, **fields):
        customer = Customer.objects.create(business=self.business, display_name='Grace', **fields)
        self.conversation.customer = customer
        self.conversation.save(update_fields=['customer'])
        return customer


# ── The resolver: the 16 required scenarios ─────────────────────────────

class ResolverScenarioTests(CommunicationTestCase):

    def test_01_email_available_phone_not(self):
        self.channel(caps.EMAIL)
        self.lead(email='grace@example.com')
        result = self.resolve()
        self.assertEqual(result.follow_up_channels, [caps.EMAIL])
        self.assertEqual(result.follow_up_sentence(), 'Our team can follow up with you by email.')
        self.assertEqual(result.options[caps.SMS].reason, caps.NOT_CONFIGURED)
        self.assertFalse(result.can_use(caps.PHONE_CALL))

    def test_02_phone_number_but_no_voice_integration(self):
        self.lead(phone='+256772000111')
        result = self.resolve()
        call = result.options[caps.PHONE_CALL]
        self.assertTrue(call.address_known)          # the number is known...
        self.assertFalse(call.available)              # ...but nobody can be called through LeadGenius
        self.assertEqual(call.reason, caps.UNSUPPORTED)
        self.assertEqual(caps.business_channels(self.business)[caps.PHONE_CALL].state, caps.UNSUPPORTED)
        told = result.for_ai()
        self.assertEqual(told['team_can_follow_up_by'], [])
        self.assertIn('cannot place phone calls', told['not_available']['phone call'])
        self.assertIn('Do not promise', told['how_to_mention_follow_up'])

    def test_03_sms_available_but_no_voice(self):
        self.channel(caps.SMS)
        self.lead(phone='+256772000111')
        result = self.resolve()
        self.assertEqual(result.follow_up_channels, [caps.SMS])
        self.assertEqual(result.follow_up_sentence(), 'Our team can follow up with you by text message.')
        self.assertFalse(result.can_use(caps.PHONE_CALL))
        self.assertNotIn('call', result.follow_up_sentence().lower())

    def test_04_whatsapp_configured_and_inside_the_24_hour_window(self):
        self.channel(caps.WHATSAPP)
        customer = self.customer()
        ChannelIdentity.objects.create(business=self.business, channel_type=caps.WHATSAPP, address='256772000111',
                                       customer=customer, last_seen_at=timezone.now() - timedelta(hours=2))
        self.lead(email='grace@example.com', customer=customer)
        self.channel(caps.EMAIL)
        result = self.resolve()
        self.assertEqual(result.follow_up_channels, [caps.EMAIL, caps.WHATSAPP])
        self.assertEqual(result.follow_up_sentence(), 'Our team can follow up with you by email or WhatsApp.')
        self.assertFalse(result.options[caps.WHATSAPP].needs_template)

    def test_05_whatsapp_outside_the_window_without_templates_is_not_eligible(self):
        self.channel(caps.WHATSAPP)
        customer = self.customer()
        ChannelIdentity.objects.create(business=self.business, channel_type=caps.WHATSAPP, address='256772000111',
                                       customer=customer, last_seen_at=timezone.now() - timedelta(hours=30))
        result = self.resolve()
        self.assertEqual(result.options[caps.WHATSAPP].reason, 'outside_reply_window')
        self.assertEqual(result.follow_up_channels, [])

    def test_05b_whatsapp_outside_the_window_with_an_approved_template_needs_a_person(self):
        self.channel(caps.WHATSAPP, templates='order_update')
        customer = self.customer()
        ChannelIdentity.objects.create(business=self.business, channel_type=caps.WHATSAPP, address='256772000111',
                                       customer=customer, last_seen_at=timezone.now() - timedelta(hours=30))
        option = self.resolve().options[caps.WHATSAPP]
        self.assertTrue(option.available and option.needs_template)

    def test_05c_whatsapp_number_never_seen_on_whatsapp_is_not_eligible(self):
        # A phone number typed in the website chat is not a WhatsApp conversation.
        self.channel(caps.WHATSAPP)
        self.lead(phone='+256772000111')
        self.assertFalse(self.resolve().can_use(caps.WHATSAPP))

    def test_06_email_given_but_email_not_configured(self):
        self.lead(email='grace@example.com')
        result = self.resolve()
        self.assertEqual(result.options[caps.EMAIL].reason, caps.NOT_CONFIGURED)
        self.assertEqual(result.follow_up_channels, [])
        self.assertEqual(result.follow_up_sentence(),
                         'Our team has your details, and you can carry on the conversation right here.')

    def test_07_provider_error(self):
        self.channel(caps.EMAIL, status='ERROR')
        self.lead(email='grace@example.com')
        result = self.resolve()
        self.assertEqual(result.options[caps.EMAIL].reason, caps.PROVIDER_ERROR)
        self.assertFalse(result.can_use(caps.EMAIL))
        # A working channel of the same type wins over a broken one.
        self.channel(caps.EMAIL)
        self.assertTrue(self.resolve().can_use(caps.EMAIL))

    def test_07c_temporarily_unavailable_after_a_failed_send(self):
        channel = self.channel(caps.EMAIL)
        self.lead(email='grace@example.com')
        Channel.objects.filter(pk=channel.pk).update(last_error_at=timezone.now(), last_error='Mailgun 503')
        self.assertEqual(self.resolve().options[caps.EMAIL].reason, caps.TEMPORARILY_UNAVAILABLE)
        # A later successful connection test (existing health data) clears it.
        Channel.objects.filter(pk=channel.pk).update(
            health={'ok': True, 'checked_at': (timezone.now() + timedelta(minutes=1)).isoformat()})
        self.assertTrue(self.resolve().can_use(caps.EMAIL))
        # So does a later successful send.
        Channel.objects.filter(pk=channel.pk).update(health={}, last_outbound_at=timezone.now() + timedelta(minutes=2))
        self.assertTrue(self.resolve().can_use(caps.EMAIL))

    def test_07d_connected_but_never_used_is_not_promised(self):
        # Valid settings are not proof that messages go through.
        self.channel(caps.EMAIL, verified=False)
        self.lead(email='grace@example.com')
        result = self.resolve()
        self.assertEqual(result.options[caps.EMAIL].reason, caps.CONNECTED)
        self.assertEqual(result.follow_up_channels, [])
        # Only sending (no message received yet) is not enough either.
        Channel.objects.update(last_outbound_at=timezone.now())
        self.assertFalse(self.resolve().can_use(caps.EMAIL))
        # A recorded live test counts.
        Channel.objects.update(live_tested_at=timezone.now())
        self.assertTrue(self.resolve().can_use(caps.EMAIL))

    def test_07e_awaiting_credentials(self):
        self.channel(caps.SMS, status='AWAITING_CREDENTIALS')
        self.lead(phone='+256772000111')
        self.assertEqual(self.resolve().options[caps.SMS].reason, caps.AWAITING_CREDENTIALS)

    def test_07b_disabled_channel(self):
        self.channel(caps.EMAIL, status='DISABLED')
        self.lead(email='grace@example.com')
        self.assertEqual(self.resolve().options[caps.EMAIL].reason, caps.DISABLED)

    def test_08_opted_out_customer(self):
        self.channel(caps.EMAIL)
        self.channel(caps.SMS)
        customer = self.customer()
        self.lead(email='grace@example.com', phone='+256772000111', customer=customer)
        CustomerConsent.objects.create(business=self.business, customer=customer, channel='EMAIL', purpose='SERVICE',
                                       status='WITHDRAWN')
        result = self.resolve()
        self.assertEqual(result.options[caps.EMAIL].reason, 'opted_out')
        self.assertEqual(result.options[caps.EMAIL].consent, 'withdrawn')
        self.assertEqual(result.follow_up_channels, [caps.SMS])

    def test_09_no_contact_details(self):
        for channel_type in PROVIDERS:
            self.channel(channel_type)
        result = self.resolve()
        self.assertEqual(result.follow_up_channels, [])
        self.assertTrue(all(o.reason in ('no_contact_details', caps.UNSUPPORTED) for o in result.options.values()))
        # No details given: ask for them rather than claim the team has them.
        self.assertEqual(result.follow_up_sentence(), 'Please share your name and phone number here so our team can help you directly.')

    def test_10_multiple_channels(self):
        self.channel(caps.EMAIL)
        self.channel(caps.SMS)
        self.lead(email='grace@example.com', phone='+256772000111')
        result = self.resolve()
        self.assertEqual(result.follow_up_channels, [caps.EMAIL, caps.SMS])
        self.assertEqual(result.follow_up_sentence(), 'Our team can follow up with you by email or text message.')

    def test_scenario_3_email_and_phone_only_email_operational(self):
        self.channel(caps.EMAIL)
        self.channel(caps.SMS, status='AWAITING_CREDENTIALS')
        self.lead(email='grace@example.com', phone='+256772000111')
        self.assertEqual(self.resolve().follow_up_channels, [caps.EMAIL])

    def test_giving_contact_details_is_not_marketing_consent(self):
        self.channel(caps.EMAIL)
        self.lead(email='grace@example.com')
        marketing = self.resolve(purpose='MARKETING')
        self.assertEqual(marketing.follow_up_channels, [])
        self.assertEqual(marketing.options[caps.EMAIL].reason, 'marketing_not_permitted')
        self.assertEqual(self.resolve().options[caps.EMAIL].consent, 'not_recorded')

    def test_tenant_isolation(self):
        # Another business's working channels say nothing about this one.
        for channel_type in PROVIDERS:
            self.channel(channel_type, business=self.other_business)
        self.lead(email='grace@example.com', phone='+256772000111')
        self.assertEqual(self.resolve().follow_up_channels, [])

    def test_no_duplicate_fields_in_the_api_shape(self):
        payload = self.resolve().as_dict()
        self.assertEqual([o['channel'] for o in payload['options']], list(caps.CHANNELS))
        self.assertFalse(payload['voice_calls_supported'])


# ── The reply check ─────────────────────────────────────────────────────

class PromiseCheckTests(CommunicationTestCase):

    def check(self, text):
        return promises.check_reply(text, lambda: self.resolve())

    def test_detects_channels(self):
        cases = {
            'Our team will call you tomorrow.': {caps.PHONE_CALL},
            'The team can follow up with you by phone.': {caps.PHONE_CALL},
            "We'll give you a quick call.": {caps.PHONE_CALL},
            'We will text you when it is ready.': {caps.SMS},
            "We'll send you an email with the quote.": {caps.EMAIL},
            'The team will reach out on WhatsApp.': {caps.WHATSAPP},
            'We open at 9am.': set(),
            'You can call us on 0772 000111.': set(),   # the customer calling the business is fine
        }
        for sentence, expected in cases.items():
            self.assertEqual(promises.promised_channels(sentence), expected, sentence)

    def test_scenario_1_email_only_call_promise_is_replaced(self):
        self.channel(caps.EMAIL)
        self.lead(email='grace@example.com')
        text, removed = self.check('Thanks Grace, your details are saved. The team can follow up with you by phone.')
        self.assertEqual(removed, ['The team can follow up with you by phone.'])
        self.assertEqual(text, 'Thanks Grace, your details are saved. Our team can follow up with you by email.')

    def test_scenario_2_phone_with_sms_only_call_becomes_text_message(self):
        self.channel(caps.SMS)
        self.lead(phone='+256772000111')
        text, removed = self.check("Got it. We'll call you back shortly.")
        self.assertTrue(removed)
        self.assertEqual(text, 'Got it. Our team can follow up with you by text message.')

    def test_scenario_4_either_available_channel_is_kept(self):
        self.channel(caps.EMAIL)
        self.channel(caps.WHATSAPP)
        customer = self.customer()
        ChannelIdentity.objects.create(business=self.business, channel_type=caps.WHATSAPP, address='256772000111',
                                       customer=customer, last_seen_at=timezone.now())
        self.lead(email='grace@example.com', customer=customer)
        for reply in ('We will reach out on WhatsApp.', "We'll send you an email shortly."):
            self.assertEqual(self.check(reply), (reply, []))

    def test_scenario_5_no_channel_removes_generic_promise(self):
        text, removed = self.check('Thanks! The team will get back to you soon.')
        self.assertTrue(removed)
        self.assertEqual(text, 'Thanks! Please share your name and phone number here so our team can help you directly.')

    def test_scenario_5b_no_second_ask_when_the_reply_already_asks(self):
        text, removed = self.check("What's your name and phone number? The team will get back to you soon.")
        self.assertTrue(removed)
        self.assertEqual(text, "What's your name and phone number?")

    def test_generic_promise_is_kept_when_some_channel_works(self):
        self.channel(caps.EMAIL)
        self.lead(email='grace@example.com')
        self.assertEqual(self.check('The team will get back to you soon.'), ('The team will get back to you soon.', []))

    def test_replies_in_this_chat_are_not_contact_promises(self):
        reply = 'A team member will get back to you here in this chat.'
        self.assertEqual(self.check(reply), (reply, []))

    def test_ordinary_replies_cost_no_queries(self):
        resolve = MagicMock()
        self.assertEqual(promises.check_reply('We open at 9am on Saturday.', resolve), ('We open at 9am on Saturday.', []))
        resolve.assert_not_called()


# ── The tool engine ─────────────────────────────────────────────────────

class EngineTests(CommunicationTestCase):

    def test_contact_tool_results_carry_contact_options(self):
        self.channel(caps.EMAIL)
        context = self.ai()
        context.customer_text = 'Grace, grace@example.com'   # what the customer typed
        told = engine.request(context, 'create_lead', {'name': 'Grace', 'email': 'grace@example.com'}).for_model()
        self.assertTrue(told['ok'])
        self.assertEqual(told['contact_options']['team_can_follow_up_by'], ['email'])
        self.assertIn('phone call', told['contact_options']['not_available'])

    def test_staff_tools_and_lookups_do_not(self):
        self.lead(email='grace@example.com')
        self.assertNotIn('contact_options', engine.request(self.ai(), 'get_lead', {}).for_model())
        lead = CapturedLead.objects.get()
        told = engine.request(self.staff(self.owner), 'create_follow_up_task', {'task': 'Ring back', 'lead_id': lead.pk})
        self.assertNotIn('contact_options', told.for_model())

    def test_11_follow_up_through_an_unavailable_channel_is_refused(self):
        self.channel(caps.EMAIL)
        self.lead(email='grace@example.com')
        outcome = engine.request(self.ai(), 'create_follow_up_task', {'task': 'Call about the quote',
                                                                     'channel': 'PHONE_CALL'})
        told = outcome.for_model()
        self.assertEqual((outcome.execution.status, told['error']), ('FAILED', 'channel_unavailable'))
        self.assertIn('cannot place phone calls', told['summary'])
        self.assertIn('email', told['summary'])
        self.assertFalse(FollowUp.objects.exists())

    def test_16_invalid_channel_value_is_rejected_by_validation(self):
        outcome = engine.request(self.ai(), 'create_follow_up_task', {'task': 'x', 'channel': 'CARRIER_PIGEON'})
        self.assertEqual(outcome.execution.error_code, 'invalid_arguments')
        self.assertFalse(FollowUp.objects.exists())

    def test_follow_up_by_an_available_channel_is_a_task_not_a_sent_message(self):
        self.channel(caps.EMAIL)
        self.lead(email='grace@example.com')
        outcome = engine.request(self.ai(), 'create_follow_up_task', {'task': 'Send the quote', 'channel': 'EMAIL'})
        told = outcome.for_model()
        self.assertTrue(told['ok'])
        self.assertFalse(told['data']['customer_contacted'])
        self.assertIn('Nothing has been sent to the customer', told['summary'])
        self.assertEqual(FollowUp.objects.get().kind, 'EMAIL')

    def test_staff_can_record_a_call_reminder_with_a_clear_note(self):
        lead = self.lead(phone='+256772000111')
        told = engine.request(self.staff(self.owner), 'create_follow_up_task',
                              {'task': 'Call Grace', 'channel': 'PHONE_CALL', 'lead_id': lead.pk}).for_model()
        self.assertTrue(told['ok'])
        self.assertIn('cannot place calls', told['summary'])
        self.assertEqual(FollowUp.objects.get().kind, 'CALL')

    def test_12_queued_is_never_described_as_delivered(self):
        from .models import PushSubscription
        PushSubscription.objects.create(business=self.business, user=self.member, endpoint='https://push.example/1',
                                        p256dh_key='k', auth_key='a')
        outcome = engine.request(self.staff(self.owner), 'notify_team_member', {'team_member': 'mo', 'message': 'Hi'})
        told = outcome.for_model()
        self.assertEqual(told['data']['delivery'], 'queued')
        self.assertIn('has not reached anyone yet', told['delivery_note'])

    def test_13_delivery_failure_is_reported_as_failure(self):
        # No devices: the notification cannot be delivered, and the model is told so.
        outcome = engine.request(self.staff(self.owner), 'notify_team_member', {'team_member': 'mo', 'message': 'Hi'})
        told = outcome.for_model()
        self.assertEqual((told['ok'], told['error']), (False, 'no_devices'))

    def test_14_human_follow_up_carries_contact_options(self):
        told = engine.request(self.ai(), 'request_human_handoff', {'reason': 'Wants a person'}).for_model()
        self.assertTrue(told['ok'])
        self.assertEqual(told['contact_options']['team_can_follow_up_by'], [])
        self.assertIn('Ask for their name and phone number', told['contact_options']['how_to_mention_follow_up'])

    def test_a_broken_resolver_never_breaks_the_tool(self):
        with patch('receptionist.messaging.capabilities.resolve', side_effect=RuntimeError('boom')):
            told = engine.request(self.ai(), 'create_lead', {'email': 'grace@example.com'}).for_model()
        self.assertTrue(told['ok'])
        self.assertNotIn('contact_options', told)


# ── Agents end to end (provider mocked) ─────────────────────────────────

@patch('receptionist.services.query_business_knowledge', return_value=CONFIDENT_KB)
@patch('receptionist.ai_client._session')
class AgentConversationTests(CommunicationTestCase):

    def ask(self, message):
        return chatbot.answer_question(self.business, self.persona, message, conversation=self.conversation)

    def test_root_incident_email_only_then_promise_to_call(self, session, _kb):
        self.channel(caps.EMAIL)
        session.return_value.post.side_effect = [
            tool_call(('create_lead', {'name': 'Grace', 'email': 'grace@example.com'})),
            ok('Thanks Grace, I have saved your details. The team can follow up with you by phone.')]
        result = self.ask('Can someone follow up with me about a cleaning? I am Grace, grace@example.com')
        self.assertEqual(result['reply'], 'Thanks Grace, I have saved your details. Our team can follow up with you by email.')
        # The model was told what is possible, from the tool result.
        tool_message = json.loads(payloads(session)[1]['messages'][-1]['content'])
        self.assertEqual(tool_message['contact_options']['team_can_follow_up_by'], ['email'])
        self.assertIn('Never say anyone will call', payloads(session)[0]['messages'][0]['content'])

    def test_15_unsupported_promise_with_no_channel_at_all(self, session, _kb):
        session.return_value.post.side_effect = [
            tool_call(('create_lead', {'name': 'Grace', 'email': 'grace@example.com'})),
            ok("Thanks Grace! We'll call you tomorrow to confirm.")]
        result = self.ask('Can the team help with a cleaning? I am Grace, grace@example.com')
        self.assertNotIn('call', result['reply'].lower())
        self.assertIn('carry on the conversation right here', result['reply'])

    def test_failed_tool_cannot_become_a_success_claim(self, session, _kb):
        self.channel(caps.EMAIL)
        self.lead(email='grace@example.com')
        session.return_value.post.side_effect = [
            tool_call(('create_follow_up_task', {'task': 'Call Grace', 'channel': 'PHONE_CALL'})),
            ok("Done! We'll give you a call this afternoon.")]
        result = self.ask('Can someone ring me this afternoon?')
        execution = ToolExecution.objects.get(tool='create_follow_up_task')
        self.assertEqual((execution.status, execution.error_code), ('FAILED', 'channel_unavailable'))
        self.assertNotIn('call', result['reply'].lower())
        self.assertIn('by email', result['reply'])
        self.assertFalse(FollowUp.objects.exists())

    def test_sales_agent_gets_the_same_policy_and_check(self, session, _kb):
        self.channel(caps.SMS)
        spec = agent_registry.get('sales')
        session.return_value.post.side_effect = [
            tool_call(('create_lead', {'name': 'Sam', 'phone': '+256772000111'})),
            ok('Great, I have your number. Our sales team will call you about the package.')]
        acting = ExecutionContext.for_agent(self.conversation, 'sales', spec.tools)
        acting.customer_text = 'Sam, +256772000111, interested in the package'
        outcome = agent.reply(acting,
                              [{'role': 'user', 'content': 'Sam, +256772000111, interested in the package'}],
                              'openai/gpt-oss-20b')
        self.assertIn(caps.COMMUNICATION_POLICY, payloads(session)[0]['messages'][0]['content'])
        told = json.loads(payloads(session)[1]['messages'][-1]['content'])
        self.assertEqual(told['contact_options']['team_can_follow_up_by'], ['text message (SMS)'])
        checked = chatbot.check_contact_promises(outcome.text, self.business, self.conversation)
        self.assertEqual(checked, 'Great, I have your number. Our team can follow up with you by text message.')

    def test_support_agent_gets_the_same_policy_and_check(self, session, _kb):
        spec = agent_registry.get('support')
        self.assertIn('record_support_issue', spec.tools)
        self.lead(email='grace@example.com')
        session.return_value.post.side_effect = [
            tool_call(('record_support_issue', {'summary': 'Order arrived damaged', 'category': 'ORDER'})),
            ok('Sorry about that. I have recorded the problem and the team will email you today.')]
        outcome = agent.reply(ExecutionContext.for_agent(self.conversation, 'support', spec.tools),
                              [{'role': 'user', 'content': 'My order arrived damaged'}], 'openai/gpt-oss-20b')
        self.assertIn(caps.COMMUNICATION_POLICY, payloads(session)[0]['messages'][0]['content'])
        checked = chatbot.check_contact_promises(outcome.text, self.business, self.conversation)
        # Email is not connected for this business, so no promise survives.
        self.assertNotIn('email you', checked)
        self.assertIn('Our team has your details', checked)

    def test_grounded_reply_without_tools_is_checked_too(self, session, _kb):
        self.business.ai_actions_enabled = False
        self.business.save(update_fields=['ai_actions_enabled'])
        session.return_value.post.return_value = ok('We open at 9am. Someone will phone you to confirm.')
        result = self.ask('When do you open?')
        self.assertEqual(result['reply'], 'We open at 9am. Please share your name and phone number here so our team can help you directly.')

    def test_provider_fallback_does_not_duplicate_the_action(self, session, _kb):
        self.channel(caps.EMAIL)
        # The first provider asks for the tool and then fails; the next provider
        # repeats the same tool call. The lead is saved once.
        session.return_value.post.side_effect = [
            tool_call(('create_lead', {'name': 'Grace', 'email': 'grace@example.com'})),
            MagicMock(status_code=500, headers={}),
            tool_call(('create_lead', {'name': 'Grace', 'email': 'grace@example.com'})),
            ok('Saved. We will call you.')]
        result = self.ask('Can someone follow up with me about a cleaning? I am Grace, grace@example.com')
        self.assertEqual(CapturedLead.objects.filter(conversation=self.conversation).count(), 1)
        self.assertEqual(ToolExecution.objects.filter(tool='create_lead', status='COMPLETED').count(), 1)
        self.assertNotIn('call', result['reply'].lower())

    def test_canned_details_received_reply_is_channel_aware(self, session, _kb):
        self.business.ai_actions_enabled = False
        self.business.save(update_fields=['ai_actions_enabled'])
        reply = self.ask('grace@example.com')['reply']
        self.assertEqual(reply, tone.text('contact_received_here', self.persona, self.business))
        self.assertNotIn('in touch', reply)
        self.channel(caps.EMAIL)
        self.assertEqual(self.ask('grace@example.com')['reply'],
                         tone.text('contact_received', self.persona, self.business))
        session.return_value.post.assert_not_called()


# ── Staff API (the one source for web and Flutter) ──────────────────────

class CapabilityApiTests(CommunicationTestCase):

    def setUp(self):
        super().setUp()
        from accounts.models import Subscription
        Subscription.objects.create(tenant=self.tenant, plan='growth', status='active')   # channels are Growth

    def api(self, user):
        from rest_framework.test import APIClient
        client = APIClient()
        client.force_authenticate(user)
        return client

    def url(self, path, business=None):
        return f'/api/receptionist/businesses/{(business or self.business).pk}/{path}'

    def test_business_capabilities(self):
        self.channel(caps.EMAIL)
        self.channel(caps.SMS, status='ERROR')
        self.channel(caps.WHATSAPP, verified=False)
        self.channel(caps.INSTAGRAM, status='AWAITING_CREDENTIALS')
        response = self.api(self.member).get(self.url('communication-capabilities/'))
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertFalse(body['voice_calls_supported'])
        states = {c['channel']: c['state'] for c in body['channels']}
        self.assertEqual(states, {'EMAIL': 'verified', 'SMS': 'provider_error', 'WHATSAPP': 'connected',
                                  'INSTAGRAM': 'awaiting_credentials', 'MESSENGER': 'not_set_up',
                                  'PHONE_CALL': 'unsupported'})
        self.assertEqual(body['operational'], ['EMAIL'])
        labels = {c['channel']: (c['state_label'], c['level']) for c in body['channels']}
        self.assertEqual(labels['WHATSAPP'], ('Connected, not yet verified with a real message', 'info'))
        self.assertEqual(labels['SMS'], ('Provider error: the connection test failed', 'error'))
        # Members never see settings, credentials or provider wording.
        text = json.dumps(body)
        for hidden in ('config', 'secret', 'token', 'webhook', 'last_error'):
            self.assertNotIn(hidden, text)
        channels = self.api(self.member).get(self.url('channels/')).json()
        self.assertEqual(channels['communication'], body)

    def test_conversation_contact_options(self):
        self.channel(caps.EMAIL)
        self.lead(email='grace@example.com')
        body = self.api(self.owner).get(self.url(f'inbox/{self.conversation.pk}/contact-options/')).json()
        self.assertEqual(body['follow_up_channels'], ['EMAIL'])
        self.assertEqual(body['follow_up_sentence'], 'Our team can follow up with you by email.')

    def test_other_tenants_cannot_read_them(self):
        self.assertEqual(self.api(self.stranger).get(self.url('communication-capabilities/')).status_code, 404)
        self.assertEqual(self.api(self.owner).get(
            self.url(f'inbox/{self.other_conversation.pk}/contact-options/')).status_code, 404)
        self.assertEqual(self.api(self.owner).get(
            self.url(f'inbox/{self.other_conversation.pk}/contact-options/', self.other_business)).status_code, 404)


class SharedPolicyTests(CommunicationTestCase):

    def test_every_customer_agent_and_staff_assistant_shares_the_policy(self):
        from .agents import staff
        from . import dale_guide
        self.assertIn(caps.COMMUNICATION_POLICY, agent.INSTRUCTIONS)
        self.assertIn(caps.STAFF_COMMUNICATION_NOTE, staff.STAFF_RULES)
        self.assertIn('cannot place phone calls', dale_guide.PRODUCT_GUIDE)

    def test_every_tone_and_language_has_the_no_promise_reply(self):
        for table in [*tone.TEXT.values(), *tone.CANNED_TRANSLATIONS.values()]:
            self.assertIn('contact_received_here', table)
        for kind_table in tone.TEXT.values():
            self.assertEqual(promises.check_reply(kind_table['contact_received_here'],
                                                  lambda: caps.ContactCapabilities())[1], [])


# ── Every bot language ──────────────────────────────────────────────────

def _caps(*channels, here=True):
    result = caps.ContactCapabilities(in_conversation=here)
    for channel in caps.CHANNELS:
        result.options[channel] = caps.ChannelOption(channel, caps.VERIFIED if channel in channels else caps.NOT_SET_UP,
                                                     reason='' if channel in channels else caps.NOT_SET_UP)
    return result


class MultilingualTests(CommunicationTestCase):
    """For each bot language: a call promise is caught and replaced in the same
    language; the customer calling the business is left alone; a promise by a
    working channel is kept; the replacement never adds a promise."""

    CASES = {
        # language: (thanks, a call promise, the customer may call us, a working-channel promise)
        'en': ('Thanks, Grace.', "We'll call you tomorrow to confirm.", 'You can call us on 0772 000111.',
               "We'll send you an email with the details."),
        'es': ('Gracias, María.', 'Te llamaremos mañana para confirmar.', 'Puedes llamarnos al 0772 000111.',
               'Te enviaremos un correo electrónico con los detalles.'),
        'fr': ('Merci, Claire.', 'Nous vous appellerons demain pour confirmer.',
               'Vous pouvez nous appeler au 0772 000111.', 'Nous vous enverrons un e-mail avec les détails.'),
        'de': ('Danke, Anna.', 'Wir rufen Sie morgen an, um das zu bestätigen.', 'Rufen Sie uns gerne an.',
               'Wir schicken Ihnen eine E-Mail mit den Details.'),
        'pt': ('Obrigado, Ana.', 'Ligaremos para você amanhã para confirmar.', 'Você pode nos ligar no 0772 000111.',
               'Vamos te enviar um e-mail com os detalhes.'),
        'it': ('Grazie, Giulia.', 'Ti chiameremo domani per confermare.', 'Puoi chiamarci allo 0772 000111.',
               'Ti invieremo una email con i dettagli.'),
        'nl': ('Bedankt, Sanne.', 'We bellen u morgen om dit te bevestigen.', 'U kunt ons bellen op 0772 000111.',
               'We sturen u een e-mail met de details.'),
        'ar': ('شكرًا لك يا سارة.', 'سنتصل بك غدًا لتأكيد الموعد.', 'يمكنك الاتصال بنا على 0772000111.',
               'سنرسل لك بريدًا إلكترونيًا بالتفاصيل.'),
        'zh': ('谢谢您，李女士。', '我们明天会给您打电话确认。', '您可以拨打0772000111联系我们。', '我们会给您发邮件告知详情。'),
        'hi': ('धन्यवाद, प्रिया।', 'हम आपको कल कॉल करेंगे।', 'आप हमें 0772000111 पर कॉल कर सकते हैं।',
               'हम आपको ईमेल भेजेंगे।'),
    }

    def test_every_bot_language_has_rules_and_replacements(self):
        from . import tone
        from .messaging import promise_lexicon
        self.assertEqual(set(promise_lexicon.LANGUAGES), set(tone.LANGUAGE_NAMES))
        self.assertEqual(set(self.CASES), set(tone.LANGUAGE_NAMES))

    def test_call_promise_is_replaced_in_the_same_language(self):
        from .messaging import promise_lexicon
        for code, (thanks, call, _, _) in self.CASES.items():
            joiner = promise_lexicon.LEXICON[code]['say'].get('join', ' ')
            for available, expected in (((caps.EMAIL,), promise_lexicon.sentence(code, _caps(caps.EMAIL))),
                                        ((), promise_lexicon.sentence(code, _caps()))):
                with self.subTest(language=code, available=available):
                    text, removed = promises.check_reply(thanks + joiner + call, lambda: _caps(*available),
                                                         language='en')
                    self.assertEqual(removed, [call])
                    self.assertEqual(text, thanks + joiner + expected)
                    self.assertEqual(promise_lexicon.identify(expected), code)

    def test_customer_calling_the_business_is_not_a_promise(self):
        for code, (_, _, invitation, _) in self.CASES.items():
            with self.subTest(language=code):
                self.assertEqual(promises.check_reply(invitation, lambda: _caps()), (invitation, []))

    def test_promise_by_a_working_channel_is_kept_and_unavailable_one_removed(self):
        for code, (_, _, _, email) in self.CASES.items():
            with self.subTest(language=code):
                self.assertEqual(promises.check_reply(email, lambda: _caps(caps.EMAIL)), (email, []))
                text, removed = promises.check_reply(email, lambda: _caps(caps.SMS))
                self.assertEqual(removed, [email])

    def test_replacements_never_add_a_promise(self):
        from .messaging import promise_lexicon
        for code in promise_lexicon.LANGUAGES:
            for available in ((), (caps.EMAIL,), (caps.EMAIL, caps.WHATSAPP)):
                sentence = promise_lexicon.sentence(code, _caps(*available))
                channels, generic, *_ = promises.analyse(sentence)
                with self.subTest(language=code, available=available):
                    self.assertLessEqual(channels, set(available))
                    self.assertFalse(generic and not available)
                    # Checking the corrected reply again changes nothing.
                    self.assertEqual(promises.check_reply(sentence, lambda: _caps(*available)), (sentence, []))

    def test_unavailable_channels_stay_unavailable_in_every_language(self):
        whatsapp = {'en': 'We will message you on WhatsApp.', 'es': 'Te contactaremos por WhatsApp.',
                    'fr': 'Nous vous contacterons sur WhatsApp.', 'de': 'Wir melden uns per WhatsApp bei Ihnen.',
                    'pt': 'Entraremos em contato por WhatsApp.', 'it': 'Ti contatteremo su WhatsApp.',
                    'nl': 'We nemen via WhatsApp contact met u op.', 'ar': 'سنتواصل معك عبر واتساب.',
                    'zh': '我们会通过WhatsApp联系您。', 'hi': 'हम आपसे व्हाट्सएप पर संपर्क करेंगे।'}
        for code, sentence in whatsapp.items():
            with self.subTest(language=code):
                self.assertEqual(promises.check_reply(sentence, lambda: _caps(caps.EMAIL))[1], [sentence])
                self.assertEqual(promises.check_reply(sentence, lambda: _caps(caps.WHATSAPP)), (sentence, []))

    def test_language_without_rules_is_removed_not_answered_in_english(self):
        reply = 'Asante sana kwa kuwasiliana nasi leo. Timu yetu itawasiliana nawe kupitia WhatsApp kesho.'
        text, removed = promises.check_reply(reply, lambda: _caps(caps.EMAIL))
        self.assertEqual(text, 'Asante sana kwa kuwasiliana nasi leo.')
        self.assertEqual(len(removed), 1)
        # A short label is not treated as a promise.
        self.assertEqual(promises.check_reply('WhatsApp: 0772 000111.', lambda: _caps()), ('WhatsApp: 0772 000111.', []))

    @patch('receptionist.services.query_business_knowledge', return_value=CONFIDENT_KB)
    @patch('receptionist.ai_client._session')
    def test_spanish_bot_reply_is_corrected_in_spanish(self, session, _kb):
        self.persona.languages = ['es']
        self.persona.save(update_fields=['languages'])
        self.business.ai_actions_enabled = False
        self.business.save(update_fields=['ai_actions_enabled'])
        session.return_value.post.return_value = ok('Abrimos a las 9. Te llamaremos para confirmar.')
        result = chatbot.answer_question(self.business, self.persona, '¿A qué hora abren?',
                                         conversation=self.conversation)
        self.assertEqual(result['reply'],
                         'Abrimos a las 9. Comparte aquí tu nombre y tu número de teléfono para que nuestro equipo '
                         'pueda ayudarte directamente.')
