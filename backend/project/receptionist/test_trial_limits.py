"""
The free trial (accounts.pricing.TRIAL_MAX_LOCATIONS/TRIAL_MAX_BOTS/
TRIAL_MAX_CONVERSATIONS) is capped so it can't be used as an unlimited free
multi-business setup or free AI traffic - see BusinessViewSet's
_enforce_location_allowance, the bots() POST action, and chat()'s
new-conversation check.
"""
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts import pricing
from accounts.models import Subscription, Tenant, TenantMembership
from .models import Business, ChatConversation, ChatbotPersona

User = get_user_model()


class TrialLimitsTestCase(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create_user(username='trialowner', password='pw', email='trialowner@example.com')
        self.tenant = Tenant.objects.create(
            name='Trial Co', owner=self.owner, is_active=True,
            trial_ends_at=timezone.now() + timedelta(days=20),
        )
        TenantMembership.objects.create(tenant=self.tenant, user=self.owner, role='OWNER')
        self.client.force_authenticate(user=self.owner)

    def test_trial_allows_exactly_one_business(self):
        first = self.client.post('/api/receptionist/businesses/', {'name': 'Only Location'})
        self.assertEqual(first.status_code, 201, first.data)

        second = self.client.post('/api/receptionist/businesses/', {'name': 'Second Location'})
        self.assertEqual(second.status_code, 400, second.data)
        self.assertTrue(second.data['upgrade_required'])

    def test_expired_trial_with_no_subscription_blocks_first_business(self):
        self.tenant.trial_ends_at = timezone.now() - timedelta(days=1)
        self.tenant.save(update_fields=['trial_ends_at'])
        response = self.client.post('/api/receptionist/businesses/', {'name': 'Too Late'})
        self.assertEqual(response.status_code, 400, response.data)
        self.assertTrue(response.data['upgrade_required'])

    def test_trial_allows_exactly_one_bot_per_business(self):
        business = Business.objects.create(tenant=self.tenant, name='Trial Biz')
        # Auto-provisions the default bot.
        first = self.client.get(f'/api/receptionist/businesses/{business.id}/bots/')
        self.assertEqual(len(first.data), 1)

        second = self.client.post(f'/api/receptionist/businesses/{business.id}/bots/', {'name': 'Second Bot'})
        self.assertEqual(second.status_code, 400, second.data)
        self.assertTrue(second.data['upgrade_required'])
        self.assertEqual(business.personas.count(), 1)

    def test_paying_tenant_is_not_subject_to_trial_bot_cap(self):
        Subscription.objects.create(tenant=self.tenant, plan='starter', status='active', location_count=1)
        business = Business.objects.create(tenant=self.tenant, name='Paid Biz')
        self.client.get(f'/api/receptionist/businesses/{business.id}/bots/')
        response = self.client.post(f'/api/receptionist/businesses/{business.id}/bots/', {'name': 'Second Bot'})
        self.assertEqual(response.status_code, 201, response.data)

    def test_paying_tenant_under_their_location_count_creates_freely(self):
        Subscription.objects.create(tenant=self.tenant, plan='growth', status='active', location_count=3)
        for i in range(3):
            response = self.client.post('/api/receptionist/businesses/', {'name': f'Location {i}'})
            self.assertEqual(response.status_code, 201, response.data)

    def test_exceeding_the_paid_location_count_requires_confirmation(self):
        Subscription.objects.create(tenant=self.tenant, plan='starter', status='active', location_count=1)
        Business.objects.create(tenant=self.tenant, name='Existing Location')

        response = self.client.post('/api/receptionist/businesses/', {'name': 'Second Location'})
        self.assertEqual(response.status_code, 409, response.data)
        self.assertTrue(response.data['price_change_required'])
        self.assertEqual(response.data['tier_id'], 'starter')
        self.assertEqual(int(response.data['location_count']), 2)

        # Confirming applies the change (Stripe call itself is exercised in
        # accounts.tests' billing tests - here we only need location_count
        # to actually move, so stub the Stripe call out).
        from unittest.mock import patch
        with patch('receptionist.views.account_billing.update_subscription_price') as mock_update:
            confirmed = self.client.post('/api/receptionist/businesses/', {
                'name': 'Second Location', 'confirm_price_change': 'true',
            })
        self.assertEqual(confirmed.status_code, 201, confirmed.data)
        mock_update.assert_called_once()
        tier_id, location_count = mock_update.call_args[0][1], mock_update.call_args[0][2]
        self.assertEqual(tier_id, 'starter')
        self.assertEqual(location_count, 2)

    def test_stripe_failure_during_confirmed_price_change_is_a_clean_error_not_a_500(self):
        # Regression: update_subscription_price calling a Stripe subscription
        # id that Stripe rejects (bad state, network blip, anything) used to
        # propagate as an unhandled 500 straight out of business creation.
        Subscription.objects.create(tenant=self.tenant, plan='starter', status='active', location_count=1, stripe_subscription_id='sub_does_not_exist')
        Business.objects.create(tenant=self.tenant, name='Existing Location')

        with patch('receptionist.views.account_billing.update_subscription_price', side_effect=RuntimeError('Stripe is unhappy')):
            response = self.client.post('/api/receptionist/businesses/', {
                'name': 'Second Location', 'confirm_price_change': 'true',
            })
        self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(Business.objects.filter(name='Second Location').exists())

    def test_21st_location_requires_contact_sales_even_when_confirmed(self):
        sub = Subscription.objects.create(tenant=self.tenant, plan='scale', status='active', location_count=20)
        for i in range(20):
            Business.objects.create(tenant=self.tenant, name=f'Location {i}')

        response = self.client.post('/api/receptionist/businesses/', {
            'name': '21st Location', 'confirm_price_change': 'true',
        })
        self.assertEqual(response.status_code, 400, response.data)
        self.assertTrue(response.data['contact_sales_required'])

    @patch('receptionist.chatbot._call_groq', return_value="Sure, happy to help!")
    @patch('receptionist.services.query_business_knowledge', return_value=[])
    def test_trial_conversation_cap_blocks_new_conversations_but_not_replies(self, mock_kb, mock_groq):
        business = Business.objects.create(tenant=self.tenant, name='Chatty Biz', status='LIVE')
        persona = ChatbotPersona.objects.create(business=business, is_default=True)
        for i in range(pricing.TRIAL_MAX_CONVERSATIONS):
            ChatConversation.objects.create(business=business, persona=persona, visitor_id=f'visitor-{i}')
        self.assertEqual(ChatConversation.objects.filter(business=business).count(), pricing.TRIAL_MAX_CONVERSATIONS)

        anon = APIClient()
        blocked = anon.post(f'/api/receptionist/businesses/{business.id}/chat/', {
            'message': 'hello', 'visitor_id': 'brand-new-visitor',
        })
        self.assertEqual(blocked.status_code, 403, blocked.data)

        # A visitor with an existing (already-counted) conversation can
        # still get a reply - the cap only stops *new* conversations.
        existing_visitor_id = 'visitor-0'
        reply = anon.post(f'/api/receptionist/businesses/{business.id}/chat/', {
            'message': 'still here?', 'visitor_id': existing_visitor_id,
        })
        self.assertNotEqual(reply.status_code, 403)

    @patch('receptionist.chatbot._call_groq', return_value="Sure, happy to help!")
    @patch('receptionist.services.query_business_knowledge', return_value=[])
    def test_paid_tier_conversation_cap_blocks_new_conversations_but_not_replies(self, mock_kb, mock_groq):
        # Starter's ai_conversations_max is 750 - unlike the trial cap, this
        # is a rolling 30-day window (no Stripe period-start is tracked
        # locally), so an old conversation outside the window shouldn't count.
        Subscription.objects.create(tenant=self.tenant, plan='starter', status='active', location_count=1)
        business = Business.objects.create(tenant=self.tenant, name='Paid Chatty Biz', status='LIVE')
        persona = ChatbotPersona.objects.create(business=business, is_default=True)
        cap = pricing.ai_conversations_max_for('starter')
        for i in range(cap):
            ChatConversation.objects.create(business=business, persona=persona, visitor_id=f'paid-visitor-{i}')
        old = ChatConversation.objects.create(business=business, persona=persona, visitor_id='outside-window')
        ChatConversation.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=40))

        anon = APIClient()
        blocked = anon.post(f'/api/receptionist/businesses/{business.id}/chat/', {
            'message': 'hello', 'visitor_id': 'brand-new-paid-visitor',
        })
        self.assertEqual(blocked.status_code, 403, blocked.data)
        self.assertIn('Starter', blocked.data['error'])

        reply = anon.post(f'/api/receptionist/businesses/{business.id}/chat/', {
            'message': 'still here?', 'visitor_id': 'paid-visitor-0',
        })
        self.assertNotEqual(reply.status_code, 403)

    def test_scale_tenant_is_not_capped_at_starters_lower_conversation_allowance(self):
        Subscription.objects.create(tenant=self.tenant, plan='scale', status='active', location_count=1)
        business = Business.objects.create(tenant=self.tenant, name='Scale Biz', status='LIVE')
        persona = ChatbotPersona.objects.create(business=business, is_default=True)
        starter_cap = pricing.ai_conversations_max_for('starter')
        for i in range(starter_cap + 1):
            ChatConversation.objects.create(business=business, persona=persona, visitor_id=f'scale-visitor-{i}')

        with patch('receptionist.chatbot._call_groq', return_value="Still going!"), \
             patch('receptionist.services.query_business_knowledge', return_value=[]):
            response = self.client.post(f'/api/receptionist/businesses/{business.id}/chat/', {
                'message': 'hello', 'visitor_id': 'brand-new-scale-visitor',
            })
        self.assertNotEqual(response.status_code, 403, response.data)
