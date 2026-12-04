"""Phase 3: agent intelligence (docs/AGENT_INTELLIGENCE.md)."""
from unittest.mock import patch

from accounts.models import TenantMembership

from . import chatbot
from .customers import ai_context, memory as memory_service, privacy
from .models import (
    BusinessLocation, CapturedLead, ChatConversation, Customer, CustomerMemory, CustomerNote, MemberAccess,
)
from .platform import access
from .test_ai_intelligence import ok
from .test_customers import CustomerTestCase
from .test_tools import CONFIDENT_KB, payloads
from .tools import engine
from .tools.context import ExecutionContext


class IntelTestCase(CustomerTestCase):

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
