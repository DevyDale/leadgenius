"""Production readiness, stage six: business workflows end to end.

Each test chains the public and staff APIs the way a real business and its
customers use them (docs/PRODUCTION_READINESS_AUDIT.md, section "End-to-end
workflows"). AI providers are mocked (ai_client._session), background tasks
are run in-line or patched, and no message ever leaves the process.

A  onboarding: register, sign in, create a business, onboard, add knowledge,
   go live, and the receptionist answers from that knowledge.
B  customer acquisition: a visitor asks for a person, a lead is captured and
   shows on the team's lead list; a public request form lands in the inbox.
C  CRM and sales: lead -> deal -> follow-up -> won, with the customer kept.
D  restaurant: a booking that needs staff approval is reported as requested,
   never as confirmed, until staff confirm it.
E  customer communication: a staff reply reaches the visitor's thread.
F  human takeover: once a person takes over, the AI stays quiet until the
   conversation is handed back.
"""
from unittest.mock import patch

from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APIClient

from accounts.models import Tenant
from . import tasks
from .experience import branding
from .models import (Business, CapturedLead, ChatConversation, ChatMessage, CustomerNotification, CustomerRequest,
                     Deal, FollowUp, Reservation)
from .restaurant import config
from .test_ai_reliability import AI_SETTINGS, ok
from .test_crm import CrmTestCase
from .test_platform import PlatformTestCase
from .test_rag import FakeEmbedder
from .test_restaurant import RestaurantTestCase, data

PASSWORD = 'StrongPass123'


@patch('receptionist.ai_client._session')
@override_settings(**AI_SETTINGS)
class ScenarioAOnboardingTests(PlatformTestCase):

    def test_a_new_business_goes_from_sign_up_to_answering_customers(self, session):
        # Real indexing and retrieval, with test_rag's deterministic embedder
        # in place of the embedding provider; queued jobs run in-line.
        self.enqueue.side_effect = lambda task, *args: task(*args) or True
        embed = patch('receptionist.services.embed_texts', side_effect=FakeEmbedder())
        embed.start()
        self.addCleanup(embed.stop)
        client = APIClient()
        r = client.post('/api/auth/register/', {'username': 'e2e-owner', 'email': 'e2e-owner@example.com',
                                                'password': PASSWORD, 'tenant_name': 'E2E Dental',
                                                'terms_accepted': True})
        self.assertEqual(r.status_code, 201, r.content)
        r = client.post('/api/auth/login/', {'username': 'e2e-owner', 'password': PASSWORD})
        self.assertEqual(r.status_code, 200, r.content)
        client.credentials(HTTP_AUTHORIZATION=f"Token {r.data['token']}")
        tenant = Tenant.objects.get(name='E2E Dental')
        self.assertTrue(tenant.is_on_trial)

        r = client.post('/api/receptionist/businesses/', {'name': 'Smile Clinic', 'tenant_id': tenant.pk},
                        format='json')
        self.assertEqual(r.status_code, 201, r.content)
        business_url = f"/api/receptionist/businesses/{r.json()['id']}/"
        r = client.put(business_url + 'onboarding/', {
            'industry': 'general', 'team_size': 'just_me', 'no_premises': True,
            'operations': ['answer_questions'], 'completed': True}, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()['completed'])

        r = client.post(business_url + 'knowledge/entries/',
                        {'kind': 'FAQ', 'title': 'Opening hours', 'body': 'We are open 8am to 6pm, Monday to Saturday.'},
                        format='json')
        self.assertEqual(r.status_code, 202, r.content)                 # indexed by a background job
        self.assertEqual(r.json()['entry']['trust'], 'AWAITING_VERIFICATION')

        business = Business.objects.get(tenant=tenant)
        # Not live yet: the public widget refuses, the owner's preview works.
        self.assertEqual(APIClient().post(business_url + 'chat/', {'message': 'Hi'}, format='json').status_code, 403)
        r = client.post(business_url + 'go-live/')
        self.assertEqual(r.status_code, 200, r.content)
        business.refresh_from_db()
        self.assertEqual(business.status, 'LIVE')

        session.return_value.post.return_value = ok('We are open 8am to 6pm, Monday to Saturday.')
        with self.captureOnCommitCallbacks(execute=True):
            r = APIClient().post(business_url + 'chat/', {'message': 'What time do you open on Saturday?'},
                                 format='json')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIn('8am to 6pm', r.data['reply'])
        self.assertFalse(r.data['escalated'])
        system = session.return_value.post.call_args.kwargs['json']['messages'][0]['content']
        self.assertIn('8am to 6pm', system)                         # grounded in the entry
        self.assertNotIn('| verified by the business]', system)      # not verified yet, so not labelled so


@patch('receptionist.ai_client._session')
@override_settings(**AI_SETTINGS)
class ScenarioBAcquisitionTests(PlatformTestCase):

    def setUp(self):
        super().setUp()
        self.business.status = 'LIVE'
        self.business.save(update_fields=['status'])

    def test_a_visitor_who_asks_for_a_person_becomes_a_lead_on_the_team_list(self, session):
        session.return_value.post.return_value = ok('{"name": "Grace N", "email": "grace@example.com", '
                                                    '"phone": "+256700000009", "interest": "Wedding cake"}')
        run_now = lambda conversation_id, urgency: tasks.capture_lead_from_conversation(conversation_id, urgency)
        with patch('receptionist.services.query_business_knowledge', return_value=[]), \
                patch.object(tasks.capture_lead_from_conversation, 'delay', side_effect=run_now), \
                self.captureOnCommitCallbacks(execute=True):
            r = APIClient().post(self.url('chat/'), {
                'message': 'I need to speak to someone urgently about a wedding cake. I am Grace, grace@example.com'},
                format='json')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.data['reply'])
        conversation = ChatConversation.objects.get(pk=r.data['conversation_id'])
        lead = CapturedLead.objects.filter(conversation=conversation).first()
        self.assertIsNotNone(lead, 'an escalated conversation must become a lead')
        listed = self.api(self.member).get(self.url('leads/'))
        self.assertEqual(listed.status_code, 200, listed.content)
        rows = listed.json()['results'] if isinstance(listed.json(), dict) else listed.json()
        self.assertIn(lead.pk, [row['id'] for row in rows])
        # Another tenant never sees it.
        self.assertEqual(self.api(self.stranger).get(self.url('leads/')).status_code, 404)

    def test_a_public_request_form_reaches_the_team(self, session):
        row = branding.for_business(self.business)
        branding.apply(row, {'published': True}, self.owner)
        row.refresh_from_db()
        with self.captureOnCommitCallbacks(execute=True):
            r = APIClient().post(f'/api/public/b/{row.slug}/requests/', {
                'template': 'general', 'name': 'Amina K', 'email': 'amina@example.com',
                'message': 'Do you make gluten-free bread?', 'agree': True}, format='json')
        self.assertEqual(r.status_code, 201, r.content)
        reference = r.json()['request']['reference']
        listed = self.api(self.owner).get(self.url('customer-requests/')).json()['results']
        self.assertIn(reference, [x['reference'] for x in listed])
        self.assertEqual(CustomerRequest.objects.get(reference=reference).business_id, self.business.pk)
        session.return_value.post.assert_not_called()          # a form is not an AI call


class ScenarioCSalesTests(CrmTestCase):

    def test_a_lead_becomes_a_won_deal_with_follow_ups_and_one_customer(self):
        lead, conversation = self.capture(name='Sarah Lee', email='sarah@example.com')
        api = self.api(self.member)
        r = api.post(self.url(f'leads/{lead.pk}/convert/'), {'estimated_value': '1200.00'}, format='json')
        self.assertEqual(r.status_code, 201, r.content)
        deal = Deal.objects.get(pk=r.json()['id'])
        self.assertEqual((deal.customer_id, deal.lead_id), (lead.customer_id, lead.pk))

        r = api.post(self.url('follow-ups/'), {'title': 'Send quote', 'kind': 'CALL', 'due_at': self.due(4),
                                               'deal': deal.pk}, format='json')
        self.assertEqual(r.status_code, 201, r.content)
        r = api.post(self.url(f"follow-ups/{r.json()['id']}/complete/"), {'notes': 'Quote sent'}, format='json')
        self.assertEqual(r.status_code, 200, r.content)

        r = self.api(self.owner).post(self.url(f'deals/{deal.pk}/win/'), {}, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        deal.refresh_from_db()
        self.assertEqual(deal.stage.category, 'WON')
        self.assertEqual(FollowUp.objects.filter(deal=deal, status='DONE').count(), 1)
        timeline = self.api(self.owner).get(self.url(f'customers/{lead.customer_id}/timeline/'))
        self.assertEqual(timeline.status_code, 200, timeline.content)
        report = self.api(self.owner).get(self.url('reports/sales/'))
        self.assertEqual(report.status_code, 200, report.content)


class ScenarioDRestaurantTests(RestaurantTestCase):

    def setUp(self):
        super().setUp()
        s = config.get(self.business)
        config.apply(s, {'confirmation_mode': 'MANUAL'}, self.owner)
        self.row = branding.for_business(self.business)
        branding.apply(self.row, {'published': True}, self.owner)
        self.row.refresh_from_db()

    def p(self, path):
        return f'/api/public/b/{self.row.slug}/{path}'

    def test_a_booking_is_only_called_confirmed_after_staff_confirm_it(self):
        with self.captureOnCommitCallbacks(execute=True):
            r = APIClient().post(self.p('reservations/'), {**data(self.day, '19:00'), 'email': 'grace@example.com'},
                                 format='json')
        self.assertEqual(r.status_code, 201, r.content)
        body = r.json()
        ref = body['reservation']['reference']
        self.assertEqual(body['reservation']['status'], 'PENDING')
        self.assertFalse(body['reservation']['confirmed'])
        self.assertNotIn('confirmed', body['message'].lower().replace('will confirm', ''))
        portal = APIClient(HTTP_X_CUSTOMER_TOKEN=body['access']['token'])
        self.assertEqual(portal.get(self.p('portal/')).json()['reservations'][0]['status'], 'PENDING')
        self.assertFalse(CustomerNotification.objects.filter(event='RES_CONFIRMED').exists())

        res = Reservation.objects.get(reference=ref)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.api(self.owner).post(self.url(f'restaurant/reservations/{res.pk}/action/'),
                                          {'action': 'confirm'}, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        res.refresh_from_db()
        self.assertEqual(res.status, 'CONFIRMED')
        self.assertEqual(portal.get(self.p('portal/')).json()['reservations'][0]['status'], 'CONFIRMED')
        self.assertTrue(CustomerNotification.objects.filter(event='RES_CONFIRMED').exists())


@patch('receptionist.ai_client._session')
@override_settings(**AI_SETTINGS)
class ScenarioEFCommunicationAndTakeoverTests(PlatformTestCase):

    def setUp(self):
        super().setUp()
        cache.clear()
        self.business.status = 'LIVE'
        self.business.save(update_fields=['status'])
        self.knowledge = patch('receptionist.services.query_business_knowledge', return_value=[
            {'text': 'Delivery is free over UGX 50,000.', 'source_url': 'entry://9', 'score': 0.9}])
        self.knowledge.start()
        self.addCleanup(self.knowledge.stop)

    def say(self, text, visitor_id=None):
        body = {'message': text}
        if visitor_id:
            body['visitor_id'] = visitor_id
        with self.captureOnCommitCallbacks(execute=True):
            r = APIClient().post(self.url('chat/'), body, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        return r.data

    def thread(self, conversation_id, visitor_id):
        r = APIClient().get(self.url(f'conversations/{conversation_id}/'), HTTP_X_VISITOR_ID=visitor_id)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()['messages']

    def test_staff_reply_reaches_the_visitor_and_takeover_silences_the_ai_until_release(self, session):
        session.return_value.post.return_value = ok('Delivery is free over UGX 50,000.')
        first = self.say('Is delivery free?')
        visitor, cid = first['visitor_id'], first['conversation_id']
        self.assertIn('free', first['reply'])
        calls = session.return_value.post.call_count

        # E: a team member answers from the inbox; the visitor sees it.
        r = self.api(self.member).post(self.url(f'inbox/{cid}/reply/'), {'message': 'Hi, Mo from the team here.'},
                                       format='json')
        self.assertEqual(r.status_code, 201, r.content)
        self.assertIn(('STAFF', 'Hi, Mo from the team here.'),
                      [(m['role'], m['text']) for m in self.thread(cid, visitor)])

        # F: takeover. The AI is not asked and does not answer.
        r = self.api(self.member).post(self.url(f'inbox/{cid}/takeover/'))
        self.assertEqual(r.status_code, 200, r.content)
        during = self.say('Can you also do Sunday?', visitor)
        self.assertEqual(session.return_value.post.call_count, calls)
        self.assertEqual(during['reply'], '')
        conversation = ChatConversation.objects.get(pk=cid)
        self.assertEqual((conversation.status, conversation.handled_by_id), ('ESCALATED', self.member.pk))
        self.assertTrue(ChatMessage.objects.filter(conversation=conversation, role='VISITOR',
                                                   text='Can you also do Sunday?').exists())

        # Hand back: the AI answers again.
        r = self.api(self.member).post(self.url(f'inbox/{cid}/release/'))
        self.assertEqual(r.status_code, 200, r.content)
        after = self.say('Thanks. Is delivery free for UGX 60,000?', visitor)
        self.assertGreater(session.return_value.post.call_count, calls)
        self.assertTrue(after['reply'])
