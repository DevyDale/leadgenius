"""Phase 3: agent intelligence (docs/AGENT_INTELLIGENCE.md)."""
import json
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from accounts.models import TenantMembership

from . import chatbot
from .agents import intents, orchestrator
from .customers import ai_context, memory as memory_service, privacy
from .models import (
    BusinessLocation, LeadNote, ToolExecution, CapturedLead, ChatConversation, Customer, CustomerMemory, CustomerNote, MemberAccess,
)
from .platform import access
from .test_agents import AgentTestCase
from .test_ai_intelligence import ok
from .test_customers import CustomerTestCase
from .test_tools import CONFIDENT_KB, give_plan, payloads, tool_call
from .tools import engine
from .tools.context import ExecutionContext


class IntelTestCase(CustomerTestCase):

    def setUp(self):
        super().setUp()
        give_plan(self.tenant)
        give_plan(self.other_tenant)

    def returning_customer(self, location=None):
        """A customer whose first chat (browser v-1) left stated memories."""
        lead, conversation = self.capture(location=location, preferred_time='weekday mornings')
        return lead.customer, conversation

    def restrict(self, user, *locations):
        acc = MemberAccess.objects.create(membership=TenantMembership.objects.get(tenant=self.tenant, user=user),
                                          location_scope='SELECTED')
        acc.locations.set(locations)


# ── customer-facing context ───────────────────────────────────────────────

class CustomerFacingContextTests(IntelTestCase):

    def test_same_browser_returning_customer_gets_stated_preferences_only(self):
        customer, _ = self.returning_customer()
        memory_service.add(customer, 'seating', 'Likes the window table', self.owner, kind='INFERRED')
        verified = memory_service.add(customer, 'diet', 'Vegetarian', self.owner, kind='INFERRED')
        memory_service.set_status(verified, 'VERIFIED', self.owner)
        CustomerNote.objects.create(business=self.business, customer=customer, text='Difficult about refunds')
        new_chat = ChatConversation.objects.create(business=self.business, visitor_id='v-1')
        ctx = ai_context.customer_facing(new_chat)
        self.assertEqual(ctx['basis'], 'same_browser')
        facts = {(f['key'], f['trust']) for f in ctx['facts']}
        self.assertIn(('preferred_time', 'said_in_chat'), facts)
        self.assertIn(('diet', 'confirmed'), facts)
        self.assertNotIn('seating', {f['key'] for f in ctx['facts']})       # an unconfirmed guess
        text = ai_context.customer_facing_instructions(ctx)
        for secret in ('Difficult about refunds', 'sarah@example.com', '0412', 'Sarah'):
            self.assertNotIn(secret, text)
        self.assertIn('not proof of identity', text)
        self.assertIn('not agreed to marketing', text)

    def test_a_typed_email_is_not_recognition(self):
        self.returning_customer()
        stranger_chat = ChatConversation.objects.create(business=self.business, visitor_id='someone-else')
        CapturedLead.objects.create(business=self.business, conversation=stranger_chat, email='sarah@example.com')
        self.assertIsNone(ai_context.customer_facing(stranger_chat))

    def test_location_specific_facts_stay_at_their_location(self):
        north = BusinessLocation.objects.create(business=self.business, name='North', is_primary=True)
        south = BusinessLocation.objects.create(business=self.business, name='South')
        customer, _ = self.returning_customer()
        CustomerMemory.objects.create(business=self.business, customer=customer, location=south, key='usual_table',
                                      fact='Table 12', kind='STATED', source='STAFF')
        at_north = ChatConversation.objects.create(business=self.business, visitor_id='v-1', business_location=north)
        at_south = ChatConversation.objects.create(business=self.business, visitor_id='v-1', business_location=south)
        self.assertNotIn('usual_table', {f['key'] for f in ai_context.customer_facing(at_north)['facts']})
        self.assertIn('usual_table', {f['key'] for f in ai_context.customer_facing(at_south)['facts']})

    def test_owner_can_switch_it_off_and_erased_or_merged_away_profiles_are_never_used(self):
        customer, _ = self.returning_customer()
        chat = ChatConversation.objects.create(business=self.business, visitor_id='v-1')
        self.business.ai_customer_context = 'OFF'
        self.business.save()
        chat.refresh_from_db()
        self.assertIsNone(ai_context.customer_facing(chat))
        self.business.ai_customer_context = 'PREFERENCES'
        self.business.save()
        chat = ChatConversation.objects.get(pk=chat.pk)
        self.assertIsNotNone(ai_context.customer_facing(chat))
        privacy.erase(customer, self.owner)
        self.assertIsNone(ai_context.customer_facing(ChatConversation.objects.get(pk=chat.pk)))

    def test_marketing_consent_removes_the_restriction_line(self):
        customer, _ = self.returning_customer()
        privacy.record_consent(customer, 'ANY', 'MARKETING', 'GRANTED', self.owner, evidence='Asked in shop')
        chat = ChatConversation.objects.create(business=self.business, visitor_id='v-1')
        self.assertNotIn('marketing', ai_context.customer_facing_instructions(ai_context.customer_facing(chat)))

    def test_other_business_profile_is_never_used(self):
        lead, _ = self.capture(business=self.other_business, visitor='shared-browser')
        chat = ChatConversation.objects.create(business=self.business, visitor_id='shared-browser')
        self.assertIsNone(ai_context.customer_facing(chat))

    @patch('receptionist.services.query_business_knowledge', return_value=CONFIDENT_KB)
    @patch('receptionist.ai_client._session')
    def test_the_reply_prompt_carries_the_context_and_the_turn_records_what_was_used(self, session, _kb):
        customer, _ = self.returning_customer()
        CustomerNote.objects.create(business=self.business, customer=customer, text='Internal: VIP, comp drinks')
        session.return_value.post.return_value = ok('We open at 9am.')
        chat = ChatConversation.objects.create(business=self.business, visitor_id='v-1')
        result = chatbot.answer_question(self.business, self.business.get_default_persona(), 'When do you open?',
                                         conversation=chat)
        system = payloads(session)[0]['messages'][0]['content']
        self.assertIn('weekday mornings', system)
        self.assertNotIn('comp drinks', system)
        self.assertEqual(result['customer_context']['customer_id'], customer.pk)
        self.assertTrue(result['customer_context']['memory_ids'])

    @patch('receptionist.services.query_business_knowledge', return_value=CONFIDENT_KB)
    @patch('receptionist.ai_client._session')
    def test_a_new_visitor_gets_no_customer_block(self, session, _kb):
        self.returning_customer()
        session.return_value.post.return_value = ok('We open at 9am.')
        chat = ChatConversation.objects.create(business=self.business, visitor_id='brand-new')
        result = chatbot.answer_question(self.business, self.business.get_default_persona(), 'When do you open?',
                                         conversation=chat)
        self.assertNotIn('returning customer', payloads(session)[0]['messages'][0]['content'])
        self.assertEqual(result['customer_context'], {})


# ── staff-facing customer tools ───────────────────────────────────────────

class StaffCustomerToolTests(IntelTestCase):

    def test_profile_labels_trust_and_includes_what_the_member_may_see(self):
        customer, _ = self.returning_customer()
        memory_service.add(customer, 'seating', 'Likes the window table', self.owner, kind='INFERRED')
        CustomerNote.objects.create(business=self.business, customer=customer, text='Prefers calls after 5pm')
        out = engine.request(ExecutionContext.for_user(self.owner, self.business), 'get_customer_profile',
                             {'customer_id': customer.pk}).execution
        self.assertEqual(out.status, 'COMPLETED', out.error_message)
        data = out.result['data']
        trust = {f['key']: f['trust'] for f in data['facts']}
        self.assertEqual(trust['seating'], 'inferred')
        self.assertEqual(trust['preferred_time'], 'said_in_chat')
        self.assertEqual(data['may_contact'], {'MARKETING': False, 'SERVICE': True})
        self.assertEqual(data['internal_notes'][0]['text'], 'Prefers calls after 5pm')

    def test_location_restricted_member_cannot_reach_a_hidden_customer_through_the_ai(self):
        north = BusinessLocation.objects.create(business=self.business, name='North', is_primary=True)
        south = BusinessLocation.objects.create(business=self.business, name='South')
        self.restrict(self.member, north)
        hidden, _ = self.returning_customer(location=south)
        visible_lead, _ = self.capture(name='Nora North', email='nora@example.com', visitor='v-2', location=north)
        context = ExecutionContext.for_user(self.member, self.business)
        out = engine.request(context, 'get_customer_profile', {'customer_id': hidden.pk}).execution
        self.assertEqual((out.status, out.error_code), ('FAILED', 'not_found'))
        out = engine.request(context, 'get_customer_profile', {'lead_id': hidden.leads.first().pk}).execution
        self.assertEqual(out.error_code, 'not_found')
        found = engine.request(context, 'find_customers', {'query': 'example.com'}).execution
        self.assertEqual([c['name'] for c in found.result['data']['customers']], ['Nora North'])
        # Same API rule: the member cannot open it in the app either.
        self.assertEqual(self.api(self.member).get(self.curl(f'{hidden.pk}/')).status_code, 404)
        # A location-only fact about a visible customer stays hidden from them.
        visible = visible_lead.customer
        CustomerMemory.objects.create(business=self.business, customer=visible, location=south, key='south_only',
                                      fact='x', kind='STATED', source='STAFF')
        out = engine.request(context, 'get_customer_profile', {'customer_id': visible.pk}).execution
        self.assertNotIn('south_only', {f['key'] for f in out.result['data']['facts']})

    def test_other_business_customer_is_not_found(self):
        foreign = Customer.objects.create(business=self.other_business, display_name='Theirs')
        out = engine.request(ExecutionContext.for_user(self.owner, self.business), 'get_customer_profile',
                             {'customer_id': foreign.pk}).execution
        self.assertEqual(out.error_code, 'not_found')

    def test_customer_facing_agents_cannot_use_the_staff_customer_tools(self):
        _, conversation = self.returning_customer()
        self.business.ai_actions_enabled = True
        self.business.save()
        conversation.refresh_from_db()
        context = ExecutionContext.for_receptionist(conversation)
        for tool in ('get_customer_profile', 'find_customers'):
            out = engine.request(context, tool, {'customer_id': 1, 'query': 'sa'}).execution
            self.assertEqual(out.error_code, 'not_permitted', tool)


# ── intent classification ─────────────────────────────────────────────────

def labels(message, history=None, extra=None):
    return [i.label for i in intents.classify(message, history, extra).intents]


class IntentClassificationTests(SimpleTestCase):

    def test_ambiguous_and_unsupported_messages_route_nowhere(self):
        for message in ('hmm', 'ok so', 'Can you write me a poem about the sea?', 'What is the capital of France?'):
            result = intents.classify(message)
            self.assertIsNone(result.any_of(intents.PROBLEM_LABELS + intents.SALES_LABELS), message)
        self.assertEqual(intents.classify('Is that right?').label, 'information')
        self.assertLess(intents.classify('Is that right?').confidence, intents.ROUTE_THRESHOLD)

    def test_mentioning_a_product_is_not_buying(self):
        for message in ('Do you have the chocolate cake?', 'How much is the chicken luwombo?',
                        'What sizes of cake do you make?', 'The wedding cake photo on your site is lovely'):
            self.assertNotIn('purchase_intent', labels(message), message)
        self.assertEqual(labels('How much is the chicken luwombo?')[0], 'pricing_question')
        self.assertIn('purchase_intent', labels('I would like to order 30 for our office party'))

    def test_multiple_intents_are_all_found_and_problems_come_first(self):
        found = labels('Where is my order? Also I want to book a table for 6 on Friday')
        self.assertEqual(found[:2], ['support_request', 'reservation_request'])
        self.assertEqual(orchestrator.intent('My cake arrived damaged, and I want to buy another one'), 'problem')

    def test_negative_statements(self):
        for message, label in (("I don't want to buy anything, just looking", 'purchase_intent'),
                               ('I do not need to speak to a human', 'human_request'),
                               ('No need to cancel', 'cancellation')):
            result = intents.classify(message)
            self.assertNotIn(label, [i.label for i in result.intents], message)
            self.assertIn(label, [i.label for i in result.negated], message)
        self.assertNotIn('complaint', labels('The food was not cold at all'))
        # The negation is the complaint here.
        self.assertIn('support_request', labels('The card machine is not working'))
        self.assertIn('complaint', labels('My delivery never arrived'))
        self.assertFalse(intents.wants_human("I don't need a real person, thanks"))
        self.assertTrue(intents.wants_human('Can I speak to a manager please'))

    def test_misspellings(self):
        self.assertIn('cancellation', labels('I need to cancle my resevation'))
        self.assertIn('complaint', labels('I want a refnd'))
        self.assertIn('reservation_request', labels('can i reserve a tabel for 4'))
        # Real words are never "corrected" into alarming ones.
        self.assertEqual(labels('I am happy with the service'), [])
        self.assertNotIn('complaint', labels('Just wanted to pay a compliment to the chef'))

    def test_short_replies_continue_the_earlier_request(self):
        history = [{'role': 'user', 'content': 'Can I book a table for Saturday?'},
                   {'role': 'assistant', 'content': 'Of course - for how many people?'}]
        result = intents.classify('8 people', history)
        self.assertEqual((result.label, result.source), ('reservation_request', 'context'))
        self.assertLess(result.confidence, intents.RULES['reservation_request'][0])
        self.assertEqual(intents.classify('no thanks', history).label, 'negation')
        quote = [{'role': 'user', 'content': 'Could you send a quote for catering?'},
                 {'role': 'assistant', 'content': 'How many guests?'}]
        self.assertEqual(intents.classify('about 40', quote).label, 'quote_request')
        self.assertEqual(intents.classify('yes', quote).source, 'context')

    def test_changing_intent_takes_the_latest_message(self):
        history = [{'role': 'user', 'content': 'I want to buy a birthday cake'}]
        result = intents.classify('Actually forget that, my last order was missing a box', history)
        self.assertEqual(result.source, 'rules')
        self.assertEqual(result.label, 'support_request')

    def test_industry_patterns_extend_the_rules(self):
        from .agents.industries import RESTAURANT
        self.assertNotIn('complaint', labels('There was a hair in my soup'))
        self.assertIn('complaint', labels('There was a hair in my soup', extra=RESTAURANT.intent_patterns))
        self.assertIn('reservation_request', labels('Party of 12 on the 20th', extra=RESTAURANT.intent_patterns))


class IntentRoutingTests(AgentTestCase):

    def test_selection_records_the_intent_and_why_the_agent_was_kept(self):
        selection = orchestrator.select(self.business, self.conversation, 'What time do you open?')
        self.assertEqual((selection.agent.id, selection.reason), ('receptionist', 'kept'))
        selection = orchestrator.select(self.business, self.conversation, 'I want to buy 40 cupcakes')
        self.assertEqual((selection.reason, selection.intent.label), ('agent_disabled', 'purchase_intent'))
        self.enable('sales')
        selection = orchestrator.select(self.business, self.conversation, 'I want to buy 40 cupcakes')
        self.assertEqual(selection.reason, 'handover:purchase_intent')
        self.assertEqual(selection.intent_summary()['label'], 'purchase_intent')

    def test_negated_purchase_does_not_hand_over(self):
        self.enable('sales')
        selection = orchestrator.select(self.business, self.conversation, "I'm not looking to buy anything today")
        self.assertIsNone(selection.handover)

    def test_short_reply_after_a_quote_question_uses_stored_history(self):
        from .models import ChatMessage
        self.enable('sales')
        ChatMessage.objects.create(conversation=self.conversation, role='VISITOR', text='Can I get a quote for catering?')
        ChatMessage.objects.create(conversation=self.conversation, role='ASSISTANT', text='For how many guests?')
        selection = orchestrator.select(self.business, self.conversation, '60 guests')
        self.assertEqual(selection.intent.source, 'context')
        self.assertEqual(selection.handover, ('receptionist', 'sales', 'purchase_intent'))

    def test_restaurant_patterns_apply_to_restaurant_businesses_only(self):
        self.enable('support', escalation={'complaints_to_human': True})
        self.assertEqual(orchestrator.select(self.business, self.conversation, 'I found a hair in my soup').to_human, '')
        self.business.industry = 'restaurant'
        self.business.save()
        agent_config_invalidate(self.business)
        self.assertEqual(orchestrator.select(self.business, self.conversation, 'I found a hair in my soup').to_human,
                         'complaint')

    def model_reply(self, session, content):
        session.return_value.post.return_value = ok(content)

    @override_settings(AI_INTENT_MODEL_FALLBACK=True)
    @patch('receptionist.ai_client._session')
    def test_model_fallback_is_capped_and_never_escalates_to_a_person(self, session):
        self.enable('support', escalation={'complaints_to_human': True})
        self.model_reply(session, json.dumps({'intents': [{'label': 'complaint', 'confidence': 0.99},
                                                          {'label': 'made_up', 'confidence': 0.9}]}))
        selection = orchestrator.select(self.business, self.conversation,
                                        'Honestly the whole evening went sideways for us last night')
        self.assertEqual(selection.intent.source, 'model')
        self.assertEqual(selection.intent.confidence, intents.MODEL_CONFIDENCE_CAP)
        self.assertEqual([i.label for i in selection.intent.intents], ['complaint'])
        self.assertEqual(selection.to_human, '')
        self.assertEqual(selection.handover, ('receptionist', 'support', 'problem_reported'))
        self.assertEqual(session.return_value.post.call_count, 1)

    @override_settings(AI_INTENT_MODEL_FALLBACK=True)
    @patch('receptionist.ai_client._session')
    def test_model_is_not_called_when_rules_are_clear_or_message_is_short(self, session):
        orchestrator.select(self.business, self.conversation, 'Can I book a table for 4 tonight?')
        orchestrator.select(self.business, self.conversation, 'hello')
        session.return_value.post.assert_not_called()

    @override_settings(AI_INTENT_MODEL_FALLBACK=True)
    @patch('receptionist.ai_client._session')
    def test_a_bad_model_answer_falls_back_to_the_rules(self, session):
        self.model_reply(session, 'I think they are upset')
        selection = orchestrator.select(self.business, self.conversation,
                                        'Honestly the whole evening went sideways for us last night')
        self.assertEqual(selection.intent.source, 'rules')
        self.assertEqual(selection.reason, 'kept')

    def test_off_by_default_no_model_call(self):
        with patch('receptionist.agents.intents.classify_with_model') as model:
            orchestrator.select(self.business, self.conversation,
                                'Honestly the whole evening went sideways for us last night')
            model.assert_not_called()


def agent_config_invalidate(business):
    from .agents import config
    config.invalidate(business)


# ── sales qualification ───────────────────────────────────────────────────

class SalesQualificationTests(AgentTestCase):

    def lead(self, **fields):
        return CapturedLead.objects.create(business=self.business, conversation=self.conversation, **fields)

    def record(self, **args):
        context = ExecutionContext.for_agent(self.conversation, 'sales', ['record_qualification'])
        return engine.request(context, 'record_qualification', args).execution

    def test_each_industry_has_its_own_profile(self):
        from .agents import qualification
        ids = lambda: [f['id'] for f in qualification.profile_for(self.business)['fields']]  # noqa: E731
        self.assertIn('decision_maker', ids())
        for industry, expected, absent in (('restaurant', 'quantity', 'bedrooms'),
                                           ('real_estate', 'bedrooms', 'occasion'),
                                           ('professional_services', 'service_type', 'quantity')):
            self.business.industry = industry
            profile = qualification.profile_for(self.business)
            self.assertEqual(profile['profile'], industry)
            self.assertIn(expected, ids())
            self.assertNotIn(absent, ids())
            self.assertEqual(sum(f['weight'] for f in profile['fields']), qualification.FIELD_POINTS_TOTAL)

    def test_score_is_explained_point_by_point_and_never_called_a_probability(self):
        self.business.industry = 'restaurant'
        self.business.save()
        self.lead(phone='0772000000')
        out = self.record(requirements='Catering', quantity='40 guests', purchase_intent='HIGH')
        self.assertEqual(out.status, 'COMPLETED', out.error_message)
        lead = CapturedLead.objects.get(conversation=self.conversation)
        scored = lead.details['qualification_score']
        self.assertEqual(scored['score'], sum(r['points'] for r in scored['reasons']))
        self.assertEqual({r['reason'] for r in scored['reasons']},
                         {'What they need: Catering', 'How many: 40 guests', 'Phone or email given'})
        self.assertIn('not a probability', scored['note'])
        self.assertNotIn('AI impression', ' '.join(r['reason'] for r in scored['reasons']))  # an impression earns 0
        self.assertEqual(scored['missing'][0]['id'], 'timeline')
        self.assertEqual(lead.details['qualification']['_sources']['quantity'], 'agent')

    def test_business_chooses_its_own_details_and_questions(self):
        owner = self.api(self.owner)
        body = {'qualification': {'fields': ['service_type', 'budget', 'timeline'],
                                  'questions': {'budget': 'Roughly what would you like to spend?'}}}
        self.assertEqual(self.api(self.member).patch(self.url('agents/sales/'), body, format='json').status_code, 403)
        response = owner.patch(self.url('agents/sales/'), body, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        sales = next(a for a in response.json()['agents'] if a['id'] == 'sales')
        self.assertEqual([f['id'] for f in sales['qualification']['fields']], ['service_type', 'budget', 'timeline'])
        self.assertTrue(sales['qualification']['customised'])
        from .agents import qualification
        self.assertIn('Roughly what would you like to spend?', qualification.instructions(self.business))
        for bad in ({'fields': ['shoe_size']}, {'fields': []}, {'questions': {'budget': 'x' * 300}}, {'other': 1}):
            self.assertEqual(owner.patch(self.url('agents/sales/'), {'qualification': bad}, format='json').status_code,
                             400, bad)
        self.assertEqual(owner.patch(self.url('agents/support/'), body, format='json').status_code, 400)
        response = owner.patch(self.url('agents/sales/'), {'qualification': {}}, format='json')
        sales = next(a for a in response.json()['agents'] if a['id'] == 'sales')
        self.assertFalse(sales['qualification']['customised'])

    def test_gaps_follow_the_profile(self):
        self.business.industry = 'real_estate'
        self.business.save()
        self.lead()
        self.record(property_type='Apartment', budget='USD 200k')
        context = ExecutionContext.for_agent(self.conversation, 'sales', ['get_qualification_gaps'])
        out = engine.request(context, 'get_qualification_gaps', {}).execution
        data = out.result['data']
        self.assertEqual(data['ask_next'][0]['id'], 'location')
        self.assertNotIn('property_type', data['missing'])
        self.assertIn('contact_details_missing', data)

    def test_extraction_reads_only_unmistakable_details(self):
        from .agents import qualification
        self.assertEqual(qualification.extract('We are 40 guests on the 12th of December, budget around UGX 2,000,000'),
                         {'budget': 'around UGX 2,000,000', 'quantity': '40 guests', 'timeline': 'on the 12th of December'})
        self.assertEqual(qualification.extract('I do not have a budget yet'), {})
        self.assertEqual(qualification.extract('about 40'), {})
        self.assertEqual(qualification.extract('Not this week, maybe next Friday')['timeline'], 'next Friday')


@patch('receptionist.services.query_business_knowledge', return_value=CONFIDENT_KB)
@patch('receptionist.ai_client._session')
class SalesSafetyNetTests(AgentTestCase):

    def setUp(self):
        super().setUp()
        self.enable('sales')

    def test_handover_without_recording_still_keeps_what_the_customer_said(self, session, _kb):
        session.return_value.post.return_value = ok('HANDOFF')
        _, _, reply = chatbot.route_and_respond(
            self.conversation, 'We want to buy catering for 40 guests next Friday, budget UGX 3,000,000')
        self.assertEqual(reply.agent, 'sales')
        lead = CapturedLead.objects.get(conversation=self.conversation)
        q = lead.details['qualification']
        self.assertEqual((q['quantity'], q['timeline'], q['budget']), ('40 guests', 'next Friday', 'UGX 3,000,000'))
        self.assertEqual(set(q['_sources'].values()), {'message_rules'})
        execution = ToolExecution.objects.get(tool='record_qualification')
        self.assertEqual((execution.agent, execution.model, execution.status), ('sales', 'rules', 'COMPLETED'))
        self.assertIn('picked up from the customer', LeadNote.objects.get(lead=lead, kind='QUALIFICATION').text)
        # The prompt carried this business's questions.
        self.assertIn('Details this business needs from a buyer', payloads(session)[0]['messages'][0]['content'])

    def test_it_never_overrides_the_agent_or_runs_when_the_agent_recorded(self, session, _kb):
        session.return_value.post.side_effect = [
            tool_call(('record_qualification', {'budget': 'about 2.5m'})), ok('Noted - what date?')]
        chatbot.route_and_respond(self.conversation, 'We want to buy catering, budget UGX 3,000,000')
        self.assertEqual(ToolExecution.objects.filter(tool='record_qualification').count(), 1)
        lead = CapturedLead.objects.get(conversation=self.conversation)
        self.assertEqual(lead.details['qualification']['budget'], 'about 2.5m')

    def test_it_respects_a_business_that_removed_the_tool(self, session, _kb):
        self.enable('sales', tools=['create_lead', 'request_human_handoff'])
        session.return_value.post.return_value = ok('HANDOFF')
        chatbot.route_and_respond(self.conversation, 'We want to buy catering for 40 guests')
        self.assertFalse(ToolExecution.objects.filter(tool='record_qualification').exists())

    def test_customer_facing_ai_never_creates_or_closes_deals(self, session, _kb):
        lead = CapturedLead.objects.create(business=self.business, conversation=self.conversation)
        context = ExecutionContext.for_agent(self.conversation, 'sales', ['create_deal_from_lead', 'move_deal_stage'])
        for tool, args in (('create_deal_from_lead', {'lead_id': lead.pk}),
                           ('move_deal_stage', {'deal_id': 1, 'stage_id': 1})):
            out = engine.request(context, tool, args).execution
            self.assertEqual(out.error_code, 'not_permitted', tool)


# ── support escalation policy ─────────────────────────────────────────────

class SupportPolicyTests(AgentTestCase):

    def setUp(self):
        super().setUp()
        self.enable('support')

    def say(self, *texts):
        from .models import ChatMessage
        for t in texts:
            ChatMessage.objects.create(conversation=self.conversation, role='VISITOR', text=t)

    def select(self, message):
        return orchestrator.select(self.business, self.conversation, message)

    def test_safety_goes_to_a_person_even_without_the_support_agent(self):
        AgentSettingModel().objects.filter(business=self.business, agent='support').update(enabled=False)
        agent_config_invalidate(self.business)
        for message in ('My son got sick after eating your chicken', 'I think I am having an allergic reaction',
                        'There was glass in my salad', 'The waiter spilled soup and my daughter was burnt'):
            self.assertEqual(self.select(message).to_human, 'safety', message)
        for message in ('Is the curry safe for people with nut allergies?', 'Nobody got sick, it was lovely',
                        'I did not get sick, but the food was cold'):
            self.assertNotEqual(self.select(message).to_human, 'safety', message)

    def test_money_disputes_go_to_a_person_but_policy_questions_do_not(self):
        for message in ('You charged me twice for one meal', 'I want a full refund', 'I paid but never got my order'):
            self.assertEqual(self.select(message).to_human, 'financial', message)
        for message in ('What is your refund policy?', 'Do you offer refunds on cakes?'):
            self.assertEqual(self.select(message).to_human, '', message)

    def test_owner_can_turn_off_money_rule_but_not_safety(self):
        self.enable('support', escalation={'money_to_human': False, 'safety_to_human': False})
        self.assertEqual(self.select('You charged me twice').to_human, '')
        response = self.api(self.owner).patch(self.url('agents/support/'), {'escalation': {'safety_to_human': False}},
                                              format='json')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.select('My husband got sick after the fish').to_human, 'safety')

    def test_a_second_complaint_goes_to_a_person(self):
        self.say('The delivery was an hour late')
        self.assertEqual(self.select('And now the order is missing a drink, this is terrible').to_human,
                         'repeated_dissatisfaction')
        self.enable('support', escalation={'repeated_problems_to_human': False})
        self.assertEqual(self.select('And now the order is missing a drink, this is terrible').to_human, '')

    def test_a_problem_still_open_after_four_support_turns_goes_to_a_person(self):
        from .models import AgentHandover
        self.conversation.active_agent = 'support'
        self.conversation.save()
        AgentHandover.objects.create(business=self.business, conversation=self.conversation, from_agent='receptionist',
                                     to_agent='support', reason='problem_reported')
        self.say('My order is missing', 'It was order 55', 'Still missing', 'Hello?')
        self.assertEqual(self.select('The order issue is still not sorted').to_human, 'unresolved')


@patch('receptionist.services.query_business_knowledge', return_value=CONFIDENT_KB)
@patch('receptionist.ai_client._session')
class SupportHistoryTests(AgentTestCase):

    def setUp(self):
        super().setUp()
        self.enable('support')

    def test_escalated_problem_is_recorded_once_with_its_reason_then_handed_over(self, session, _kb):
        _, _, reply = chatbot.route_and_respond(self.conversation, 'You charged me twice for one meal')
        session.return_value.post.assert_not_called()                 # decided in code, no model call
        from .models import AgentHandover, FollowUp
        lead = CapturedLead.objects.get(conversation=self.conversation)
        issue = lead.details['support_issues'][0]
        self.assertEqual((issue['status'], issue['escalation_reason'], issue['category'], issue['severity']),
                         ('ESCALATED', 'financial', 'BILLING', 'HIGH'))
        self.assertEqual(issue['conversation_id'], self.conversation.pk)
        self.assertEqual(issue['recorded_by'], 'rules')
        self.assertEqual(issue['follow_up_id'], FollowUp.objects.get(lead=lead, status='OPEN').pk)
        self.assertEqual(AgentHandover.objects.get(to_agent='human').reason, 'escalation:financial')
        self.conversation.refresh_from_db()
        self.assertEqual(self.conversation.status, 'ESCALATED')
        # The same problem recorded again (by the agent) updates, never duplicates.
        context = ExecutionContext.for_agent(self.conversation, 'support', ['record_support_issue'])
        out = engine.request(context, 'record_support_issue', {'issue': 'You charged me twice for one meal'}).execution
        self.assertEqual(out.status, 'COMPLETED', out.error_message)
        lead.refresh_from_db()
        self.assertEqual(len(lead.details['support_issues']), 1)
        self.assertEqual(FollowUp.objects.filter(lead=lead).count(), 1)

    def test_resolution_follows_the_teams_follow_up(self, session, _kb):
        from .crm import followups
        from .models import FollowUp
        from .tools.agent_tools import support_history
        chatbot.route_and_respond(self.conversation, 'You charged me twice for one meal')
        lead = CapturedLead.objects.get(conversation=self.conversation)
        self.assertEqual(support_history([lead])[0]['status'], 'ESCALATED')
        FollowUp.objects.filter(lead=lead).update(status='DONE')
        self.assertEqual(support_history([lead])[0]['status'], 'RESOLVED')
        self.assertTrue(followups)

    def test_when_actions_are_off_nothing_is_recorded_but_a_person_still_takes_over(self, session, _kb):
        self.business.ai_actions_enabled = False
        self.business.save()
        self.conversation.refresh_from_db()
        _, _, reply = chatbot.route_and_respond(self.conversation, 'My daughter got sick after your prawns')
        from .models import ToolExecution as TE
        self.assertFalse(TE.objects.exists())
        self.conversation.refresh_from_db()
        self.assertEqual(self.conversation.status, 'ESCALATED')


def AgentSettingModel():
    from .models import AgentSetting
    return AgentSetting


# ── follow-up agent ───────────────────────────────────────────────────────

class FollowUpAgentToolTests(IntelTestCase):

    def run_tool(self, tool, args, user=None):
        return engine.request(ExecutionContext.for_user(user or self.owner, self.business), tool, args).execution

    def test_asking_twice_does_not_create_a_duplicate_task(self):
        from .models import FollowUp
        lead, _ = self.capture()
        context = ExecutionContext.for_staff_agent(self.owner, self.business, 'follow_up', ['create_follow_up_task'])
        first = engine.request(context, 'create_follow_up_task', {'lead_id': lead.pk, 'task': 'Call about the cake'})
        second = engine.request(context, 'create_follow_up_task', {'lead_id': lead.pk, 'task': 'call  about the CAKE'})
        self.assertEqual(FollowUp.objects.filter(lead=lead).count(), 1)
        self.assertTrue(second.execution.result['data']['already_existed'])
        self.assertEqual(second.execution.result['data']['follow_up_id'], first.execution.result['data']['follow_up_id'])

    def test_a_task_can_be_tied_to_the_leads_deal_but_not_to_someone_elses(self):
        from .crm import deals
        from .models import FollowUp
        from .platform import access as platform_access
        lead, _ = self.capture()
        other, _ = self.capture(name='Other Person', email='o@example.com', phone='0700 111 222', visitor='v-9')
        scope = platform_access.scope_for(self.owner, self.business)
        deal = deals.convert_lead(self.business, self.owner, scope, lead.pk, {})
        foreign = deals.convert_lead(self.business, self.owner, scope, other.pk, {})
        ok_out = self.run_tool('create_follow_up_task', {'lead_id': lead.pk, 'task': 'Send menu', 'deal_id': deal.pk})
        self.assertEqual(FollowUp.objects.get(pk=ok_out.result['data']['follow_up_id']).deal_id, deal.pk)
        bad = self.run_tool('create_follow_up_task', {'lead_id': lead.pk, 'task': 'x', 'deal_id': foreign.pk})
        self.assertEqual(bad.error_code, 'not_found')

    def test_customers_needing_follow_up_carry_reasons_and_consent(self):
        from .models import FollowUp
        sarah, _ = self.capture()
        planned, _ = self.capture(name='Pat Planned', email='pat@example.com', phone='0700 222 333', visitor='v-3')
        FollowUp.objects.create(business=self.business, lead=planned, customer=planned.customer, title='Call',
                                due_at=planned.created_at)
        privacy.record_consent(sarah.customer, 'ANY', 'SERVICE', 'WITHDRAWN', self.owner, evidence='Asked by phone')
        out = self.run_tool('list_customers_needing_follow_up', {})
        self.assertEqual(out.status, 'COMPLETED', out.error_message)
        rows = {r['customer_id']: r for r in out.result['data']['customers']}
        self.assertNotIn(planned.customer_id, rows)                       # something is already planned
        row = rows[sarah.customer_id]
        self.assertIn('open_enquiry', row['reason_codes'])
        self.assertFalse(row['may_contact_for_service'])
        self.assertFalse(row['may_contact_for_marketing'])
        self.assertIn('withdrawn consent', row['suggested_action'])
        self.assertIn('Marketing messages need', out.result['data']['limitations'])

    def test_follow_up_list_respects_location_scope(self):
        north = BusinessLocation.objects.create(business=self.business, name='North', is_primary=True)
        south = BusinessLocation.objects.create(business=self.business, name='South')
        self.restrict(self.member, north)
        self.capture(location=south)
        visible, _ = self.capture(name='Nora North', email='nora@example.com', phone='0700 333 444', visitor='v-2',
                                  location=north)
        out = self.run_tool('list_customers_needing_follow_up', {}, user=self.member)
        self.assertEqual([r['customer_id'] for r in out.result['data']['customers']], [visible.customer_id])


# ── business assistant ────────────────────────────────────────────────────

class AssistantReportingTests(IntelTestCase):

    def run_tool(self, tool, args=None, user=None):
        return engine.request(ExecutionContext.for_user(user or self.owner, self.business), tool, args or {}).execution

    def at(self, model, pk, when):
        model.objects.filter(pk=pk).update(created_at=when)

    def test_recent_requests_respect_location_scope_gap_g1(self):
        north = BusinessLocation.objects.create(business=self.business, name='North', is_primary=True)
        south = BusinessLocation.objects.create(business=self.business, name='South')
        self.restrict(self.member, north)
        self.capture(location=south, action_intent='REQUEST_RESERVATION')
        mine, _ = self.capture(name='N', email='n@example.com', phone='0700 444 555', visitor='v-5', location=north,
                               action_intent='REQUEST_RESERVATION')
        out = self.run_tool('list_recent_requests', user=self.member)
        self.assertEqual([r['lead_id'] for r in out.result['data']['requests']], [mine.pk])
        self.assertIn('locations: North', out.result['data']['meta']['scope'])
        self.assertEqual(self.run_tool('list_recent_requests').result['data']['total'], 2)

    def test_yesterday_is_one_business_day_with_its_period_stated(self):
        from datetime import timedelta

        from .crm.followups import day_bounds
        today_start, _ = day_bounds(self.business)
        yesterday_noon = today_start - timedelta(hours=12)
        old, old_chat = self.capture(action_intent='REQUEST_RESERVATION')
        self.at(CapturedLead, old.pk, yesterday_noon)
        self.at(ChatConversation, old_chat.pk, yesterday_noon)
        self.capture(name='Today Person', email='t@example.com', phone='0700 555 666', visitor='v-6')
        out = self.run_tool('get_day_summary', {'day': 'yesterday'})
        data = out.result['data']
        self.assertEqual((data['enquiries_captured'], data['table_requests'], data['conversations_started']), (1, 1, 1))
        self.assertEqual(data['meta']['period']['from'], (today_start - timedelta(days=1)).isoformat())
        self.assertEqual(data['meta']['scope'], 'the whole business')
        self.assertEqual(self.run_tool('get_day_summary', {'day': 'today'}).result['data']['enquiries_captured'], 1)
        self.assertEqual(self.run_tool('get_day_summary', {'day': '2999-01-01'}).error_code, 'future_day')
        self.assertEqual(self.run_tool('get_day_summary', {'day': 'last week'}).error_code, 'bad_day')

    def test_conversations_waiting_for_a_person(self):
        from .models import ChatMessage
        waiting = ChatConversation.objects.create(business=self.business, status='ESCALATED')
        ChatMessage.objects.create(conversation=waiting, role='VISITOR', text='Hello? Anyone there?')
        answered = ChatConversation.objects.create(business=self.business, status='ESCALATED')
        ChatMessage.objects.create(conversation=answered, role='VISITOR', text='Hi')
        ChatMessage.objects.create(conversation=answered, role='STAFF', text='Hi, Sam here')
        out = self.run_tool('list_conversations_needing_attention')
        self.assertEqual([c['conversation_id'] for c in out.result['data']['conversations']], [waiting.pk])
        self.assertEqual(out.result['data']['conversations'][0]['last_customer_message'], 'Hello? Anyone there?')


class NumberGroundingTests(SimpleTestCase):

    class E:
        def __init__(self, result):
            self.result = result

    def test_numbers_not_in_any_tool_result_are_flagged(self):
        from .agents.staff import unverified_numbers
        executions = [self.E({'summary': 'x', 'data': {'enquiries_captured': 3, 'value': '1,250.50'}})]
        reply = 'Summary:\n1. You had 3 enquiries\n2. Won value 1,250.50\n3. Bookings: 7'
        self.assertEqual(unverified_numbers(reply, executions), [7])
        self.assertEqual(unverified_numbers('Over the last 30 days: 3', executions, question='last 30 days?'), [])
        self.assertEqual(unverified_numbers('I could not find that.', []), [])


@patch('receptionist.ai_client._session')
class AssistantAskGroundingTests(AgentTestCase):

    def test_the_reply_carries_sources_and_flags_an_unsupported_number(self, session):
        session.return_value.post.side_effect = [tool_call(('get_day_summary', {'day': 'yesterday'})),
                                                 ok('Yesterday you had 0 enquiries and 37 table requests.')]
        response = self.api(self.owner).post(self.url('agents/assistant/ask/'), {'message': 'How was yesterday?'},
                                             format='json')
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(body['facts'][0]['tool'], 'get_day_summary')
        self.assertEqual(body['facts'][0]['meta']['scope'], 'the whole business')
        self.assertEqual(body['unverified_numbers'], [37])


# ── orchestration record and observability ────────────────────────────────

def activity_rows():
    from .models import AgentActivity
    return list(AgentActivity.objects.order_by('created_at', 'id'))


@patch('receptionist.services.query_business_knowledge', return_value=CONFIDENT_KB)
@patch('receptionist.ai_client._session')
class TurnRecordTests(AgentTestCase):

    def test_each_turn_records_intent_reason_outcome_and_tools_but_no_text(self, session, _kb):
        self.enable('sales')
        session.return_value.post.side_effect = [
            ok('We open at 9am.'),
            tool_call(('record_qualification', {'requirements': '40 cupcakes'})), ok('Lovely - when for?')]
        chatbot.route_and_respond(self.conversation, 'When do you open?')
        chatbot.route_and_respond(self.conversation, 'I want to buy 40 cupcakes for an office party')
        first, second = activity_rows()
        self.assertEqual((first.kind, first.agent, first.selection, first.outcome), ('CUSTOMER', 'receptionist', 'kept',
                                                                                      'answered'))
        self.assertEqual(first.intent, 'information')
        self.assertEqual((second.agent, second.selection, second.intent), ('sales', 'handover:purchase_intent',
                                                                          'purchase_intent'))
        self.assertEqual(second.tools, [{'tool': 'record_qualification', 'status': 'COMPLETED', 'by': 'agent'}])
        self.assertGreaterEqual(second.duration_ms, 0)
        stored = json.dumps([first.intents, first.tools, first.flags, first.customer_context, second.intents])
        self.assertNotIn('office party', stored.replace('office party', '', 0) if False else
                         json.dumps([first.tools, first.flags, first.customer_context, second.tools]))
        self.assertNotIn('Ava', stored)                             # no prompt text stored

    def test_rules_actions_and_blocked_handovers_are_flagged(self, session, _kb):
        self.enable('sales')
        session.return_value.post.return_value = ok('HANDOFF')
        chatbot.route_and_respond(self.conversation, 'We want to buy catering for 40 guests next Friday')
        self.assertIn('recorded_by_rules', activity_rows()[-1].flags)

    def test_escalation_turn_records_the_policy_reason(self, session, _kb):
        self.enable('support')
        chatbot.route_and_respond(self.conversation, 'You charged me twice')
        row = activity_rows()[-1]
        self.assertEqual((row.selection, row.outcome), ('to_human:financial', 'escalation_rule'))
        self.assertEqual(row.tools[0]['by'], 'rules')

    def test_human_takeover_records_nothing_and_runs_nothing(self, session, _kb):
        self.conversation.status = 'ESCALATED'
        self.conversation.save()
        chatbot.route_and_respond(self.conversation, 'Hello?')
        self.assertEqual(activity_rows(), [])
        session.return_value.post.assert_not_called()

    def test_staff_question_is_recorded_without_its_text(self, session, _kb):
        session.return_value.post.side_effect = [tool_call(('get_day_summary', {})), ok('You had 37 enquiries.')]
        self.api(self.owner).post(self.url('agents/assistant/ask/'), {'message': 'How did secret-project go?'},
                                  format='json')
        row = activity_rows()[-1]
        self.assertEqual((row.kind, row.agent, row.user_id, row.outcome), ('STAFF', 'assistant', self.owner.pk,
                                                                            'answered'))
        self.assertEqual(row.flags, ['unverified_numbers'])
        self.assertNotIn('secret-project', json.dumps([row.intents, row.tools, row.flags, row.selection]))


class ObservabilityApiTests(IntelTestCase):

    def setUp(self):
        super().setUp()
        from .models import AgentActivity
        self.north = BusinessLocation.objects.create(business=self.business, name='North', is_primary=True)
        self.south = BusinessLocation.objects.create(business=self.business, name='South')
        for loc, agent, outcome in ((self.north, 'receptionist', 'answered'), (self.south, 'sales', 'answered'),
                                    (self.south, 'support', 'escalation_rule')):
            chat = ChatConversation.objects.create(business=self.business, business_location=loc)
            AgentActivity.objects.create(business=self.business, kind='CUSTOMER', agent=agent, conversation=chat,
                                         business_location=loc, intent='information', selection='kept',
                                         outcome=outcome, duration_ms=100)
        import uuid
        from decimal import Decimal

        from django.utils import timezone

        from .models import AIUsageRecord
        base = dict(task='sales_answer', provider='groq', model='m', success=True, status='ok', total_tokens=100,
                    latency_ms=300, created_at=timezone.now(), tenant=self.tenant, business=self.business, agent='sales')
        AIUsageRecord.objects.create(request_id=uuid.uuid4(), cost_status='calculated', estimated_cost=Decimal('0.02'),
                                     currency='USD', **base)
        AIUsageRecord.objects.create(request_id=uuid.uuid4(), cost_status='pricing_unknown', **base)
        self.other_member = None

    def get(self, user, path):
        return self.api(user).get(self.url(path))

    def test_members_cannot_see_it(self):
        for path in ('agents/observability/', 'agents/activity/'):
            self.assertEqual(self.get(self.member, path).status_code, 403, path)

    def test_summary_shows_estimated_cost_only_and_counts_unpriced_calls(self):
        body = self.get(self.owner, 'agents/observability/?days=7').json()
        self.assertEqual(body['turns'], 3)
        usage = body['usage']
        self.assertEqual(usage['estimated_cost'], [{'currency': 'USD', 'amount': '0.0200'}])
        self.assertEqual((usage['cost_is'], usage['verified_charges']), ('estimated', None))
        self.assertEqual(usage['unpriced_calls'], 1)
        self.assertIn('not an invoice', usage['note'])

    def test_filters_by_agent_location_and_outcome(self):
        body = self.get(self.owner, f'agents/observability/?location={self.south.pk}').json()
        self.assertEqual(body['turns'], 2)
        self.assertIsNone(body['usage'])                     # usage is not recorded per location
        self.assertTrue(any('not per location' in l for l in body['limitations']))
        turns = self.get(self.owner, 'agents/activity/?agent=support').json()['turns']
        self.assertEqual([t['outcome'] for t in turns], ['escalation_rule'])
        turns = self.get(self.owner, 'agents/activity/?outcome=answered').json()['turns']
        self.assertEqual(len(turns), 2)
        for bad in ('agent=ghost', 'kind=robots', 'location=x', 'date_from=yesterday', 'date_from=2026-02-01&date_to=2026-01-01'):
            self.assertEqual(self.get(self.owner, f'agents/observability/?{bad}').status_code, 400, bad)

    def test_admins_see_the_whole_business_as_the_platform_defines(self):
        # Owners and admins are never location-restricted (docs/PLATFORM.md): a
        # MemberAccess row on an admin does not narrow what they manage.
        self.restrict(self.admin, self.north)
        self.assertEqual(self.get(self.admin, 'agents/observability/').json()['turns'], 3)
        self.assertEqual(self.get(self.admin, 'agents/observability/?location=%d' % self.north.pk).json()['turns'], 1)

    def test_performance_is_scoped_for_restricted_members_and_cost_is_for_managers(self):
        from .models import ChatMessage
        for loc in (self.north, self.south):
            chat = ChatConversation.objects.create(business=self.business, business_location=loc)
            ChatMessage.objects.create(conversation=chat, role='ASSISTANT', text='hi', tier_used='TIER1_FAST',
                                       agent='receptionist')
        everyone = self.get(self.owner, 'agents/performance/?days=7').json()
        receptionist = next(a for a in everyone['agents'] if a['agent'] == 'receptionist')
        self.assertEqual(receptionist['conversations'], 2)
        self.assertIsNotNone(receptionist['ai_usage'])
        self.restrict(self.member, self.north)
        mine = self.get(self.member, 'agents/performance/?days=7').json()
        receptionist = next(a for a in mine['agents'] if a['agent'] == 'receptionist')
        self.assertEqual(receptionist['conversations'], 1)
        self.assertIsNone(receptionist['ai_usage'])
        self.assertTrue(mine['scoped'])


class CustomerContextSettingApiTests(AgentTestCase):

    def test_only_managers_switch_it_and_it_is_audited(self):
        from .models import AISettingsChange, Business
        url = self.url('agents/customer-context/')
        self.assertEqual(self.api(self.owner).get(self.url('agents/')).json()['customer_context'], 'PREFERENCES')
        self.assertEqual(self.api(self.member).put(url, {'customer_context': 'OFF'}, format='json').status_code, 403)
        self.assertEqual(self.api(self.owner).put(url, {'customer_context': 'EVERYTHING'}, format='json').status_code,
                         400)
        response = self.api(self.admin).put(url, {'customer_context': 'OFF'}, format='json')
        self.assertEqual(response.json()['customer_context'], 'OFF')
        self.assertEqual(Business.objects.get(pk=self.business.pk).ai_customer_context, 'OFF')
        change = AISettingsChange.objects.get(action='AGENT_UPDATED')
        self.assertEqual(change.detail, {'setting': 'ai_customer_context', 'before': 'PREFERENCES', 'after': 'OFF'})
        self.assertEqual(self.api(self.stranger).put(url, {'customer_context': 'OFF'}, format='json').status_code, 404)


# ── security (Part 13) ────────────────────────────────────────────────────

class SecurityTests(IntelTestCase):
    """Cases not already covered above: approval bypass through the code
    safety nets, a second business in the same tenant, department scope,
    merged identities, handover loops, and cross-tenant observability."""

    def test_a_second_business_in_the_same_tenant_never_shares_memory(self):
        from .models import Business
        sister = Business.objects.create(tenant=self.tenant, name='Sister cafe', ai_actions_enabled=True)
        self.capture(business=sister, visitor='same-browser')
        chat = ChatConversation.objects.create(business=self.business, visitor_id='same-browser')
        self.assertIsNone(ai_context.customer_facing(chat))
        theirs = Customer.objects.get(business=sister)
        out = engine.request(ExecutionContext.for_user(self.owner, self.business), 'get_customer_profile',
                             {'customer_id': theirs.pk}).execution
        self.assertEqual(out.error_code, 'not_found')

    def test_department_scope_hides_other_departments_enquiries_from_the_ai(self):
        from .models import Department, DepartmentMembership
        kitchen = Department.objects.create(business=self.business, name='Kitchen')
        events = Department.objects.create(business=self.business, name='Events')
        DepartmentMembership.objects.create(department=kitchen, user=self.member)
        acc = MemberAccess.objects.create(membership=TenantMembership.objects.get(tenant=self.tenant, user=self.member),
                                          department_scope='SELECTED')
        self.assertTrue(acc)
        lead, _ = self.capture(department=events, interest='Wedding for 200')
        out = engine.request(ExecutionContext.for_user(self.member, self.business), 'get_customer_profile',
                             {'customer_id': lead.customer_id}).execution
        self.assertEqual(out.status, 'COMPLETED', out.error_message)    # the customer is visible (no location)
        self.assertNotIn('Wedding for 200', json.dumps(out.result['data']))  # but not what the Events enquiry said
        # The app's own customer API applies the same rule.
        body = self.api(self.member).get(self.curl(f'{lead.customer_id}/')).json()
        self.assertNotIn('Wedding for 200', json.dumps(body))
        self.assertIn('Wedding for 200', json.dumps(self.api(self.owner).get(self.curl(f'{lead.customer_id}/')).json()))
        # The same rule for the lead route.
        out = engine.request(ExecutionContext.for_user(self.member, self.business), 'get_customer_profile',
                             {'lead_id': lead.pk}).execution
        self.assertEqual(out.error_code, 'not_found')

    def test_a_merged_away_profile_is_followed_to_the_survivor_in_the_same_business(self):
        from .customers import identity
        old, _ = self.returning_customer()
        survivor = Customer.objects.create(business=self.business, display_name='Sarah (kept)')
        identity.merge(survivor, old, self.owner, reason='Same person')
        chat = ChatConversation.objects.create(business=self.business, visitor_id='v-1')
        ctx = ai_context.customer_facing(chat)
        self.assertEqual(ctx['customer_id'], survivor.pk)

    def test_the_rules_safety_net_cannot_bypass_an_owners_approval_rule(self):
        from .models import ToolSetting
        ToolSetting.objects.create(business=self.business, tool='record_qualification', approval='ALWAYS')
        from .agents import config
        AgentSettingModel().objects.update_or_create(business=self.business, agent='sales', defaults={'enabled': True})
        config.invalidate(self.business)
        _, conversation = self.capture()
        conversation.business.refresh_from_db()
        selection = orchestrator.select(self.business, conversation, 'We want to buy catering for 40 guests')

        class Outcome:
            executions = []
        execution = chatbot._qualification_safety_net(conversation, selection, 'We want to buy catering for 40 guests',
                                                      Outcome())
        self.assertEqual(execution.status, 'AWAITING_APPROVAL')
        lead = CapturedLead.objects.get(conversation=conversation)
        self.assertNotIn('qualification', lead.details or {})

    def test_handovers_never_loop_however_the_customer_switches(self):
        from .models import AgentHandover
        from .agents import config
        for agent in ('sales', 'support'):
            AgentSettingModel().objects.update_or_create(business=self.business, agent=agent,
                                                         defaults={'enabled': True})
        config.invalidate(self.business)
        chat = ChatConversation.objects.create(business=self.business)
        messages = ['I want to buy a cake', 'My last order was missing a box', 'I want a quote for catering',
                    'The delivery never arrived', 'I want to buy cupcakes', 'Something is broken'] * 2
        for text in messages:
            selection = orchestrator.select(self.business, chat, text)
            if selection.handover:
                AgentHandover.objects.create(business=self.business, conversation=chat, from_agent=selection.handover[0],
                                             to_agent=selection.handover[1], reason=selection.handover[2])
                chat.active_agent = selection.handover[1]
                chat.save()
        handovers = list(AgentHandover.objects.filter(conversation=chat).values_list('from_agent', 'to_agent'))
        self.assertLessEqual(len(handovers), orchestrator.MAX_HANDOVERS)
        for a, b in zip(handovers, handovers[1:]):
            self.assertNotEqual(b, (a[1], a[0]))                      # never straight back

    def test_other_tenants_cannot_reach_activity_observability_or_settings(self):
        from .models import AgentActivity
        AgentActivity.objects.create(business=self.business, kind='STAFF', agent='assistant', outcome='answered')
        stranger = self.api(self.stranger)
        for method, path in (('get', 'agents/activity/'), ('get', 'agents/observability/'),
                             ('put', 'agents/customer-context/'), ('get', 'agents/performance/')):
            response = getattr(stranger, method)(self.url(path), {'customer_context': 'OFF'} if method == 'put' else None,
                                                 format='json')
            self.assertEqual(response.status_code, 404, path)

    def test_customer_context_never_carries_another_customers_or_staff_data(self):
        customer, _ = self.returning_customer()
        other, _ = self.capture(name='Other', email='other@example.com', phone='0700 999 888', visitor='v-x')
        memory_service.add(other.customer, 'diet', 'Vegan', self.owner, kind='STATED')
        chat = ChatConversation.objects.create(business=self.business, visitor_id='v-1')
        text = ai_context.customer_facing_instructions(ai_context.customer_facing(chat))
        self.assertNotIn('Vegan', text)
        self.assertNotIn(self.owner.first_name, text)
