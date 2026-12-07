from datetime import timedelta
from unittest.mock import Mock, patch

import requests
from django.contrib.auth import get_user_model
from django.test import TestCase, SimpleTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import Tenant, TenantMembership
from . import services, tasks, safe_fetch, push
from .models import Business, CapturedLead, ChatConversation, ChatMessage, KnowledgeChunk, PushSubscription


class ReceptionistWorkflowTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(username='workflow-owner')
        self.other = get_user_model().objects.create_user(username='outsider')
        self.tenant = Tenant.objects.create(owner=self.owner, name='Workflow', is_active=True)
        self.business = Business.objects.create(tenant=self.tenant, name='Dental', status='LIVE', website_url='https://example.com')
        self.client = APIClient()
        self.base = f'/api/receptionist/businesses/{self.business.id}'
        self.enqueue_patch = patch('receptionist.tasks.enqueue')
        self.enqueue = self.enqueue_patch.start()
        self.addCleanup(self.enqueue_patch.stop)

    def owner_client(self):
        self.client.force_authenticate(self.owner)
        return self.client

    def chat(self, text, visitor_id=None):
        return self.client.post(self.base + '/chat/', {'message': text, 'visitor_id': visitor_id}, format='json')

    @patch('receptionist.services._fetch', return_value='<p>We open Monday to Friday, nine to five, and offer dental consultations.</p>')
    @patch('receptionist.services.embed_texts', side_effect=lambda texts: [[1., 0.] for _ in texts])
    @patch('receptionist.chatbot._call_groq', return_value='We open Monday to Friday, nine to five.')
    def test_complete_owner_to_visitor_to_followup_journey(self, ai, embed, fetch):
        self.business.status = 'DRAFT'
        self.business.save()
        owner = self.owner_client()
        self.assertEqual(owner.post(self.base + '/crawl/').status_code, 202)
        self.enqueue.assert_called_once_with(tasks.run_crawl, self.business.id)
        tasks.run_crawl(self.business.id)
        passages = owner.get(self.base + '/knowledge/').data
        self.assertTrue(passages)
        for passage in passages:
            self.assertTrue(passage['is_approved'])
        preview = self.chat('What are your hours?')
        self.assertIn('nine to five', preview.data['reply'])
        snippet = owner.get(self.base + '/install-snippet/').data['snippet']
        self.assertIn('leadgenius-widget.js', snippet)
        self.assertEqual(owner.post(self.base + '/go-live/').status_code, 200)
        self.client.force_authenticate(None)
        visitor = self.chat('Please speak to someone. My email is jane@example.com')
        self.assertTrue(visitor.data['escalated'])
        cid = visitor.data['conversation_id']
        owner = self.owner_client()
        self.assertEqual(owner.post(f'{self.base}/conversations/{cid}/reply/', {'message': 'We can arrange a consultation.'}).status_code, 201)
        lead = owner.get(self.base + '/leads/').data[0]
        saved = owner.patch(f"{self.base}/leads/{lead['id']}/", {'status': 'CONTACTED', 'notes': 'Arrange consultation', 'assigned_to': self.owner.pk, 'follow_up_at': (timezone.now()+timedelta(days=1)).isoformat()}, format='json')
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.data['email'], 'jane@example.com')
        self.client.force_authenticate(None)
        transcript = self.client.get(f'{self.base}/conversations/{cid}/', HTTP_X_VISITOR_ID=visitor.data['visitor_id'])
        self.assertEqual(transcript.data['messages'][-1]['role'], 'STAFF')
        self.assertEqual(transcript.data['status'], 'ESCALATED')

    @patch('receptionist.chatbot._call_groq')
    @patch('receptionist.services.query_business_knowledge', return_value=[])
    def test_handoff_keeps_thread_and_staff_reply_reaches_private_visitor(self, kb, ai):
        first = self.chat('I want to speak to someone')
        self.assertEqual(first.status_code, 200)
        cid, visitor = first.data['conversation_id'], first.data['visitor_id']
        second = self.chat('My email is jane@example.com', visitor)
        self.assertEqual(second.data['conversation_id'], cid)
        self.assertEqual(second.data['reply'], '')
        self.assertEqual(CapturedLead.objects.get(conversation_id=cid).email, 'jane@example.com')
        self.assertEqual(CapturedLead.objects.filter(conversation_id=cid).count(), 1)
        self.owner_client().post(f'{self.base}/conversations/{cid}/reply/', {'message': 'Jane, I can help.'})
        self.client.force_authenticate(None)
        third = self.chat('Thank you', visitor)
        self.assertEqual(third.data['reply'], '')
        transcript = self.client.get(f'{self.base}/conversations/{cid}/', HTTP_X_VISITOR_ID=visitor)
        self.assertEqual(transcript.status_code, 200)
        self.assertEqual(transcript.data['handled_by'], self.owner.pk)
        self.assertTrue(any(m['role'] == 'STAFF' for m in transcript.data['messages']))
        self.assertEqual(len([m for m in transcript.data['messages'] if m['role'] == 'ASSISTANT']), 1)
        ai.assert_not_called()

    def test_transcript_requires_membership_or_unpredictable_visitor_key(self):
        convo = ChatConversation.objects.create(business=self.business)
        url = f'{self.base}/conversations/{convo.id}/'
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.get(url, HTTP_X_VISITOR_ID='wrong').status_code, 403)
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.owner_client().get(url).status_code, 200)

    @patch('receptionist.services.query_business_knowledge', return_value=[])
    def test_unknown_visitor_key_is_replaced(self, kb):
        result = self.chat('Hello', 'guessable')
        self.assertNotEqual(result.data['visitor_id'], 'guessable')

    @patch('receptionist.services.query_business_knowledge', return_value=[{'text': 'Hours', 'score': .9, 'source_url': 'https://example.com'}])
    def test_model_failure_or_uncertainty_tells_the_customer_and_the_team(self, kb):
        # AI reliability overhaul: a failed or unsure model answer is not
        # escalated any more (an escalation silenced the AI for the rest of
        # the conversation). The customer is told plainly, the team gets the
        # lead, and the conversation stays with the AI for the next question.
        expected = {None: 'trouble getting an answer', 'HANDOFF': 'passed your question to our team'}
        for answer, wording in expected.items():
            with self.subTest(answer=answer), patch('receptionist.chatbot._call_groq', return_value=answer):
                result = self.chat('What time do you open?')
                self.assertFalse(result.data['escalated'])
                self.assertEqual(result.data['tier_used'], 'TIER3_HUMAN')
                self.assertIn(wording, result.data['reply'])
                self.assertTrue(CapturedLead.objects.filter(conversation_id=result.data['conversation_id']).exists())
                conversation = ChatConversation.objects.get(pk=result.data['conversation_id'])
                self.assertEqual(conversation.status, 'ACTIVE')

    def test_public_draft_chat_denied_but_member_can_preview(self):
        self.business.status = 'DRAFT'
        self.business.save()
        self.assertEqual(self.chat('hello').status_code, 403)
        self.owner_client()
        self.assertEqual(self.chat('hello').status_code, 200)

    def test_message_validation(self):
        for message in (' ', 'x' * 4001, ['hello']):
            self.assertEqual(self.chat(message).status_code, 400)

    @patch('receptionist.services.embed_texts', return_value=[[1., 0.]])
    def test_knowledge_is_automatic_and_corrections_stay_available(self, embed):
        chunk = KnowledgeChunk.objects.create(business=self.business, source_url='https://example.com', text='Open weekdays', embedding=[1., 0.])
        self.owner_client()
        self.assertEqual(len(services.query_business_knowledge(self.business, 'hours')), 1)
        self.assertEqual(self.client.post(self.base + '/go-live/').status_code, 200)
        url = f'{self.base}/knowledge/{chunk.id}/'
        self.assertEqual(self.client.patch(url, {'is_approved': True}, format='json').status_code, 200)
        self.assertEqual(self.client.post(self.base + '/go-live/').status_code, 200)
        self.assertEqual(len(services.query_business_knowledge(self.business, 'hours')), 1)
        changed = self.client.patch(url, {'text': 'Open weekends', 'is_approved': True}, format='json')
        self.assertTrue(changed.data['is_approved'])
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.patch(url, {'is_approved': True}, format='json').status_code, 404)

    @patch('receptionist.services._fetch', return_value='<p>Our opening hours are nine to five every weekday.</p>')
    @patch('receptionist.services.embed_texts', side_effect=lambda texts: [[1., 0.] for _ in texts])
    def test_successful_recrawl_preserves_live_or_paused_status(self, embed, fetch):
        for status in ('LIVE', 'PAUSED'):
            self.business.status = status
            self.business.save()
            services.crawl_and_embed_business(self.business)
            self.business.refresh_from_db()
            self.assertEqual(self.business.status, status)
            self.assertTrue(services.query_business_knowledge(self.business, 'hours'))

    @patch('receptionist.services._fetch', return_value='<p>Our business opens every weekday at nine in the morning.</p>')
    @patch('receptionist.services.embed_texts', side_effect=RuntimeError('unavailable'))
    def test_failed_recrawl_preserves_existing_knowledge_and_status(self, embed, fetch):
        # The crawl endpoint is now async (queues tasks.run_crawl and
        # returns immediately - see BusinessViewSet.crawl) - tasks.enqueue
        # is mocked class-wide in setUp(), so this simulates what a real
        # Celery worker would do: call the task function directly.
        chunk = KnowledgeChunk.objects.create(business=self.business, source_url='https://example.com', text='Approved hours', embedding=[1., 0.], is_approved=True)
        response = self.owner_client().post(self.base + '/crawl/')
        self.assertEqual(response.status_code, 202, response.data)
        self.enqueue.assert_called_once_with(tasks.run_crawl, self.business.id)

        tasks.run_crawl(self.business.id)

        self.business.refresh_from_db()
        self.assertEqual(self.business.status, 'LIVE')
        self.assertFalse(self.business.crawl_in_progress)
        self.assertTrue(self.business.crawl_error)
        self.assertTrue(KnowledgeChunk.objects.filter(pk=chunk.pk, is_approved=True).exists())

    def test_lead_notes_assignment_followup_and_summary(self):
        convo = ChatConversation.objects.create(business=self.business)
        lead = CapturedLead.objects.create(business=self.business, conversation=convo)
        url = f'{self.base}/leads/{lead.id}/'
        result = self.owner_client().patch(url, {'notes': 'Call after lunch', 'status': 'CONTACTED', 'assigned_to': self.owner.pk, 'follow_up_at': (timezone.now()-timedelta(days=1)).isoformat()}, format='json')
        self.assertEqual(result.status_code, 200, result.data)
        lead.refresh_from_db()
        self.assertEqual(lead.notes, 'Call after lunch')
        self.assertEqual(self.client.get(self.base+'/summary/').data['overdue_follow_ups'], 1)
        self.assertEqual(self.client.get(self.base+'/summary/').data['lead_stages'], {'CONTACTED': 1})
        self.assertEqual(self.client.patch(url, {'assigned_to': self.other.pk}, format='json').status_code, 400)
        TenantMembership.objects.create(tenant=self.tenant, user=self.other, role='MEMBER')
        self.assertEqual(self.client.patch(url, {'assigned_to': self.other.pk}, format='json').status_code, 200)
        self.client.patch(url, {'status': 'WON'}, format='json')
        self.assertEqual(self.client.get(self.base+'/summary/').data['overdue_follow_ups'], 0)
        self.assertEqual(self.client.get(self.base+'/summary/').data['lead_stages'], {'WON': 1})

    @patch('receptionist.chatbot.extract_lead_info', return_value={'name': '', 'email': '', 'phone': '', 'notes': 'AI rewrite'})
    def test_repeated_extraction_preserves_staff_changes_and_priority(self, extract):
        convo = ChatConversation.objects.create(business=self.business)
        ChatMessage.objects.create(conversation=convo, role='VISITOR', text='Still following up on this')
        lead = CapturedLead.objects.create(business=self.business, conversation=convo, email='jane@example.com', notes='Staff note', urgency='CRITICAL')
        tasks.capture_lead_from_conversation(convo.pk, 'LOW')
        extract.assert_called_once()
        lead.refresh_from_db()
        self.assertEqual((lead.notes, lead.email, lead.urgency), ('Staff note', 'jane@example.com', 'CRITICAL'))

    @patch('receptionist.chatbot.extract_lead_info', return_value={'name': '', 'email': '', 'phone': '', 'notes': 'summary'})
    def test_extraction_is_skipped_when_nothing_new_was_said(self, extract):
        # Phase 14 cost control: a long escalated thread re-enqueues this
        # task on every subsequent HIGH+ message - re-running the AI
        # extraction call with no new visitor messages since the last run
        # would just pay for the same answer again.
        convo = ChatConversation.objects.create(business=self.business)
        ChatMessage.objects.create(conversation=convo, role='VISITOR', text='Need a quote please')
        tasks.capture_lead_from_conversation(convo.pk, 'HIGH')
        extract.assert_called_once()

        tasks.capture_lead_from_conversation(convo.pk, 'HIGH')
        extract.assert_called_once()  # still once - no new visitor message arrived between calls

        ChatMessage.objects.create(conversation=convo, role='VISITOR', text='My number is 0412345678')
        tasks.capture_lead_from_conversation(convo.pk, 'HIGH')
        self.assertEqual(extract.call_count, 2)  # a genuinely new message re-runs it

    @patch('receptionist.chatbot.extract_lead_info', return_value={
        'name': 'Sarah', 'email': '', 'phone': '0412345678', 'notes': 'Burst pipe in the kitchen, wants help ASAP.',
        'interest': 'Emergency plumbing repair', 'location': 'Newtown',
        'preferred_contact_method': 'PHONE', 'preferred_time': 'ASAP',
    })
    def test_extraction_populates_the_new_structured_qualification_fields(self, extract):
        convo = ChatConversation.objects.create(business=self.business)
        ChatMessage.objects.create(conversation=convo, role='VISITOR', text='My pipe burst, please help ASAP')
        tasks.capture_lead_from_conversation(convo.pk, 'CRITICAL')
        lead = CapturedLead.objects.get(conversation=convo)
        self.assertEqual(lead.name, 'Sarah')
        self.assertEqual(lead.phone, '0412345678')
        self.assertEqual(lead.interest, 'Emergency plumbing repair')
        self.assertEqual(lead.location, 'Newtown')
        self.assertEqual(lead.preferred_contact_method, 'PHONE')
        self.assertEqual(lead.preferred_time, 'ASAP')
        self.assertEqual(lead.recommended_action, 'Call the customer as soon as possible')

    @patch('receptionist.tasks.push.dispatch_push', return_value=True)
    def test_notification_links_to_business_and_conversation(self, dispatch):
        convo = ChatConversation.objects.create(business=self.business)
        # Milestone 6.1: alerts go only to known people who may see the conversation.
        PushSubscription.objects.create(business=self.business, user=self.owner, endpoint='https://push.example.com/1', p256dh_key='key', auth_key='key')
        tasks.send_priority_push_notification(self.business.id, convo.id, 'HIGH', 'Book')
        self.assertEqual(dispatch.call_args.args[1]['url'], f'/receptionist.html?business={self.business.id}&conversation={convo.id}')

    @patch('receptionist.push.requests.post')
    def test_expired_subscription_removed_and_transient_failure_retried(self, post):
        sub = PushSubscription.objects.create(business=self.business, endpoint='https://push.example.com/2', p256dh_key='key', auth_key='key')
        post.return_value.status_code = 503
        with self.assertRaises(push.TransientPushError):
            push.dispatch_push(sub, {})
        self.assertTrue(PushSubscription.objects.filter(pk=sub.pk).exists())
        post.return_value.status_code = 410
        self.assertFalse(push.dispatch_push(sub, {}))
        self.assertFalse(PushSubscription.objects.filter(pk=sub.pk).exists())

    @patch('receptionist.tasks.push.dispatch_push')
    def test_push_retries_only_failed_subscriptions(self, dispatch):
        # Milestone 6.1: subscriptions belong to a known person and the conversation must exist in the business.
        first = PushSubscription.objects.create(business=self.business, user=self.owner, endpoint='https://push.example.com/a', p256dh_key='key', auth_key='key')
        second = PushSubscription.objects.create(business=self.business, user=self.owner, endpoint='https://push.example.com/b', p256dh_key='key', auth_key='key')
        convo = ChatConversation.objects.create(business=self.business)
        dispatch.side_effect = lambda sub, *args, **kwargs: True if sub.pk == first.pk else (_ for _ in ()).throw(push.TransientPushError())
        with patch.object(tasks.send_priority_push_notification, 'retry', side_effect=RuntimeError('retry scheduled')) as retry:
            with self.assertRaisesMessage(RuntimeError, 'retry scheduled'):
                tasks.send_priority_push_notification(self.business.id, convo.id, 'HIGH', 'Book')
            self.assertEqual(retry.call_args.kwargs['kwargs'], {'subscription_ids': [second.pk]})

    @patch('receptionist.tasks.capture_lead_from_conversation.delay', side_effect=RuntimeError('broker down'))
    @patch('receptionist.services.query_business_knowledge', return_value=[])
    def test_broker_failure_does_not_lose_conversation_or_contact(self, kb, delay):
        self.enqueue_patch.stop()
        with self.assertLogs('receptionist.tasks', level='ERROR'), self.captureOnCommitCallbacks(execute=True):
            result = self.chat('Contact me at jane@example.com')
        self.assertEqual(result.status_code, 200)
        self.assertEqual(CapturedLead.objects.get(conversation_id=result.data['conversation_id']).email, 'jane@example.com')


class SafeCrawlerTests(SimpleTestCase):
    @patch('receptionist.safe_fetch.socket.getaddrinfo')
    def test_internal_addresses_and_credentials_rejected(self, resolve):
        for address in ('127.0.0.1', '10.0.0.1', '169.254.169.254', '::1', 'fc00::1'):
            resolve.return_value = [(None, None, None, None, (address, 80))]
            with self.subTest(address=address), self.assertRaises(requests.RequestException):
                safe_fetch.public_target('http://internal.example/')
        for url in ('file:///etc/passwd', 'http://user:pass@example.com', 'http://example.com:8080'):
            with self.assertRaises(requests.RequestException):
                safe_fetch.public_target(url)

    @patch('receptionist.safe_fetch.socket.getaddrinfo')
    def test_redirect_revalidates_destination(self, resolve):
        resolve.side_effect = [[(None, None, None, None, ('93.184.216.34', 443))], [(None, None, None, None, ('127.0.0.1', 80))]]
        response = Mock(status=302, headers={'Location': 'http://internal.example/'})
        with patch('receptionist.safe_fetch.urllib3.HTTPSConnectionPool') as pool:
            pool.return_value.request.return_value = response
            with self.assertRaises(requests.RequestException):
                safe_fetch.fetch_html('https://example.com', 'test')
            self.assertEqual(pool.call_args.args[0], '93.184.216.34')
            self.assertEqual(pool.call_args.kwargs['server_hostname'], 'example.com')
            response.close.assert_called_once()

    @patch('receptionist.safe_fetch.socket.getaddrinfo', return_value=[(None, None, None, None, ('93.184.216.34', 443))])
    def test_oversized_response_rejected(self, resolve):
        response = Mock(status=200, headers={'Content-Type': 'text/html'})
        response.read.return_value = b'x' * (safe_fetch.MAX_BYTES + 1)
        with patch('receptionist.safe_fetch.urllib3.HTTPSConnectionPool') as pool:
            pool.return_value.request.return_value = response
            with self.assertRaises(requests.RequestException):
                safe_fetch.fetch_html('https://example.com', 'test')
