"""Production readiness audit (docs/PRODUCTION_READINESS_AUDIT.md): checks
added for defects found while auditing, outside the isolation sweep
(test_isolation_sweep.py)."""
from types import SimpleNamespace

from django.test import SimpleTestCase, TestCase

from .chatbot import UNBACKED_BOOKING_NOTE, correct_unbacked_booking_claim
from .tools.restaurant_tools import price_text


def _selection(tools=('check_table_availability', 'create_reservation')):
    return SimpleNamespace(agent=SimpleNamespace(tools=tools))


def _outcome(*executions):
    return SimpleNamespace(executions=[SimpleNamespace(tool=t, status=s) for t, s in executions])


class UnbackedBookingClaimTests(SimpleTestCase):
    """AI-01: a reply may not say a table is booked or held unless
    create_reservation succeeded in the same turn."""

    CLAIMS = [
        "Great, Grace. I'll go ahead and hold that table for you.",       # seen live
        "I've booked a table for 2 at 7pm.",
        "Your table is confirmed for Friday.",
        "Your reservation has been confirmed.",
        "It's reserved under Grace.",
        "We have reserved the window table for you.",
        "I will hold it until 7.",
        "Your booking is all set!",
    ]
    NOT_CLAIMS = [
        "Would you like me to confirm the reservation now?",
        "A table for 2 is free at 19:00. Shall I book it?",
        "I can book that for you if you share a phone number.",
        "Sorry, nothing is free at 7pm. Would 8pm work?",
        "The burger costs UGX 25,000.",
    ]

    def test_claims_without_a_booking_are_corrected(self):
        outcome = _outcome(('check_table_availability', 'COMPLETED'))
        for text in self.CLAIMS:
            with self.subTest(text=text):
                corrected = correct_unbacked_booking_claim(text, _selection(), outcome)
                self.assertTrue(corrected.startswith(text))              # nothing removed
                self.assertTrue(corrected.endswith(UNBACKED_BOOKING_NOTE))

    def test_offers_and_questions_are_left_alone(self):
        outcome = _outcome(('check_table_availability', 'COMPLETED'))
        for text in self.NOT_CLAIMS:
            with self.subTest(text=text):
                self.assertEqual(correct_unbacked_booking_claim(text, _selection(), outcome), text)

    def test_a_real_booking_is_not_contradicted(self):
        outcome = _outcome(('create_reservation', 'COMPLETED'))
        text = "I've booked a table for 2 at 7pm. Your reference is R-123."
        self.assertEqual(correct_unbacked_booking_claim(text, _selection(), outcome), text)

    def test_a_failed_booking_attempt_still_gets_the_correction(self):
        outcome = _outcome(('create_reservation', 'FAILED'))
        text = "Your table is confirmed."
        self.assertIn(UNBACKED_BOOKING_NOTE, correct_unbacked_booking_claim(text, _selection(), outcome))

    def test_agents_that_cannot_book_are_not_touched(self):
        text = "Your table is confirmed."
        self.assertEqual(correct_unbacked_booking_claim(text, _selection(('get_menu',)), _outcome()), text)
        self.assertEqual(correct_unbacked_booking_claim(text, None, _outcome()), text)


class PriceTextTests(SimpleTestCase):
    """AI-02: the model is given the exact price words, with the currency
    code, so it does not pick a symbol (it wrote '₦' for UGX live)."""

    def test_currency_code_and_grouping(self):
        self.assertEqual(price_text('25000', 'UGX'), 'UGX 25,000')
        self.assertEqual(price_text('1250000', 'UGX'), 'UGX 1,250,000')
        self.assertEqual(price_text('12.50', 'USD'), 'USD 12.50')
        self.assertIsNone(price_text(None, 'UGX'))


class PublicBotReadsCreateNothingTests(TestCase):
    """SEC-08: anonymous GETs of a business's bots never write to the database."""

    def setUp(self):
        from django.contrib.auth.models import User
        from accounts.models import Tenant
        from .models import Business
        self.owner = User.objects.create_user(username='sec08-owner', password='x')
        tenant = Tenant.objects.create(name='Sec08', owner=self.owner, is_active=True)
        self.business = Business.objects.create(tenant=tenant, name='Sec08 Cafe', status='LIVE')

    def test_anonymous_gets_return_a_default_without_creating_one(self):
        from rest_framework.test import APIClient
        from .models import ChatbotPersona
        client = APIClient()
        for url in (f'/api/receptionist/businesses/{self.business.pk}/bots/',
                    f'/api/receptionist/businesses/{self.business.pk}/persona/'):
            response = client.get(url)
            self.assertEqual(response.status_code, 200, url)
        self.assertFalse(ChatbotPersona.objects.filter(business=self.business).exists())
        bots = client.get(f'/api/receptionist/businesses/{self.business.pk}/bots/').data
        self.assertEqual(len(bots), 1)
        self.assertTrue(bots[0]['is_default'])

    def test_a_member_still_gets_the_default_bot_provisioned(self):
        from rest_framework.test import APIClient
        from .models import ChatbotPersona
        client = APIClient()
        client.force_authenticate(self.owner)
        response = client.get(f'/api/receptionist/businesses/{self.business.pk}/bots/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(ChatbotPersona.objects.filter(business=self.business).count(), 1)
        self.assertEqual(response.data[0]['id'], ChatbotPersona.objects.get(business=self.business).pk)


class PriorityQueueLimitTests(TestCase):
    """PERF-02: the priority queue is capped, most urgent first."""

    def test_limit_is_applied_and_bounded(self):
        from django.contrib.auth.models import User
        from rest_framework.test import APIClient
        from accounts.models import Tenant
        from .models import Business, ChatConversation, ChatMessage
        from .views import PRIORITY_QUEUE_MAX_LIMIT
        owner = User.objects.create_user(username='perf02-owner', password='x')
        tenant = Tenant.objects.create(name='Perf02', owner=owner, is_active=True)
        business = Business.objects.create(tenant=tenant, name='Perf02 Shop')
        for i in range(5):
            conversation = ChatConversation.objects.create(business=business, visitor_id=f'v{i}')
            ChatMessage.objects.create(conversation=conversation, role='VISITOR', text=f'hello {i}',
                                       urgency='HIGH' if i == 2 else 'LOW')
        client = APIClient()
        client.force_authenticate(owner)
        url = f'/api/receptionist/businesses/{business.pk}/priority-queue/'
        rows = client.get(url, {'limit': 2}).json()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['urgency'], 'HIGH')
        self.assertEqual(rows[0]['last_message'], 'hello 2')
        self.assertEqual(len(client.get(url).json()), 5)
        self.assertEqual(len(client.get(url, {'limit': 'abc'}).json()), 5)
        self.assertEqual(len(client.get(url, {'limit': PRIORITY_QUEUE_MAX_LIMIT * 10}).json()), 5)
