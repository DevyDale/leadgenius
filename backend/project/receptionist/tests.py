from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase as DjangoTestCase


from rest_framework.test import APIClient

from accounts.models import Tenant, TenantMembership
from . import tasks
from .models import Business, CapturedLead, ChatConversation, KnowledgeChunk, PushSubscription

class TestCase(DjangoTestCase):
    def _callSetUp(self):
        super()._callSetUp()
        # HTTP requests commit in production; execute their commit hooks inside
        # the outer test transaction, too, while task mocks are still active.
        original_post = self.client.post
        def post_with_commit(*args, **kwargs):
            with self.captureOnCommitCallbacks(execute=True):
                return original_post(*args, **kwargs)
        self.client.post = post_with_commit


User = get_user_model()

FAKE_HOMEPAGE_HTML = """
<html><body>
<nav>Home | About</nav>
<h1>Downtown Dental</h1>
<p>Our hours are Monday to Friday, 9am to 5pm.</p>
<p>Our services include teeth whitening and dental implants.</p>
<footer>Copyright Downtown Dental</footer>
</body></html>
"""

# Deterministic stand-in for the real embedding model: a bag-of-keywords
# vector, so tests don't need network access or a downloaded ONNX model.
_VOCAB = ["hours", "whitening", "implants", "monday"]


def _fake_embed_texts(texts):
    return [[float(t.lower().count(word)) for word in _VOCAB] for t in texts]


class BusinessAPITestCase(TestCase):
    """
    Phase 1 acceptance check: an authenticated user creates a Client
    account (Tenant), adds a Business under it, and invites a teammate —
    all entirely via API calls.
    """

    def setUp(self):
        self.client = APIClient()

    def test_register_then_create_business_via_api(self):
        # 1. Register -> creates User + Tenant (Client account)
        response = self.client.post('/api/auth/register/', {
            'username': 'owner1',
            'email': 'owner1@example.com',
            'password': 'StrongPass123',
            'tenant_name': "Owner One's Business",
            'terms_accepted': True,
        })
        self.assertEqual(response.status_code, 201, response.data)

        user = User.objects.get(username='owner1')
        tenant = Tenant.objects.get(owner=user)
        self.assertTrue(TenantMembership.objects.filter(tenant=tenant, user=user, role='OWNER').exists())

        self.client.force_authenticate(user=user)

        # 2. Add a Business under the Client account via the API
        response = self.client.post('/api/receptionist/businesses/', {
            'name': 'Downtown Dental',
            'website_url': 'https://downtowndental.example.com',
        })
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data['status'], 'DRAFT')
        self.assertEqual(response.data['tenant'], tenant.id)

        # 3. It shows up when listing businesses for this user
        response = self.client.get('/api/receptionist/businesses/')
        self.assertEqual(response.status_code, 200)
        names = [b['name'] for b in response.data['results']] if 'results' in response.data else [b['name'] for b in response.data]
        self.assertIn('Downtown Dental', names)

    def test_a_long_real_world_url_with_tracking_parameters_is_accepted(self):
        """
        Regression for a live-reported bug: URLField defaults to
        max_length=200, which a real URL a business owner might paste
        (tracking params, a long slug, etc.) can easily exceed - rejected
        with an unhelpful "Ensure this field has no more than 200
        characters." error. 2048 is the common "safe for any browser"
        ceiling.
        """
        self.client.post('/api/auth/register/', {
            'username': 'longurlowner', 'email': 'longurlowner@example.com',
            'password': 'StrongPass123', 'tenant_name': "Long URL Co", 'terms_accepted': True,
        })
        self.client.force_authenticate(user=User.objects.get(username='longurlowner'))
        long_url = 'https://example.com/landing-page?' + '&'.join(f'param{i}=value{i}' for i in range(30))
        self.assertGreater(len(long_url), 200)
        response = self.client.post('/api/receptionist/businesses/', {
            'name': 'Sewer Surgeon', 'website_url': long_url,
        })
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data['website_url'], long_url)

    def test_a_google_ads_click_tracking_url_is_unwrapped_to_the_real_destination(self):
        """
        A URL copied from a Google Ads result (google.com/aclk?...&adurl=
        <real site>) isn't the business's actual website - fetching it
        outside a real ad-click session returns Google's own interstitial
        page instead of following through (confirmed live), so crawling
        it verbatim would learn Google's page, not the business's. The
        real destination is extracted from `adurl` at save time so crawl,
        widget-install verification, and WordPress/Webflow host-matching
        all consistently use the real site.
        """
        self.client.post('/api/auth/register/', {
            'username': 'adclickowner', 'email': 'adclickowner@example.com',
            'password': 'StrongPass123', 'tenant_name': "Ad Click Co", 'terms_accepted': True,
        })
        self.client.force_authenticate(user=User.objects.get(username='adclickowner'))
        ad_url = (
            'https://www.google.com/aclk?sa=L&ai=DChsSEwi&gclid=abc123&adurl='
            'https://www.sewersurgeon.com.au/cctv-pipe-relining-on-site-inspection-lp'
        )
        response = self.client.post('/api/receptionist/businesses/', {
            'name': 'Sewer Surgeon', 'website_url': ad_url,
        })
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data['website_url'], 'https://www.sewersurgeon.com.au/cctv-pipe-relining-on-site-inspection-lp')

    def test_a_google_search_results_url_is_rejected_with_a_clear_message(self):
        """
        Regression for a live-confirmed failure: pasting a search engine's
        own results-page URL (copied while googling for one's own
        business) doesn't crash the crawler - it "succeeds" and silently
        learns whatever Google itself served (confirmed live: a no-JS
        results page's "Enable JavaScript to use search" interstitial
        became the business's entire knowledge base). There's no real
        destination to extract here, unlike the Ads click-tracking case -
        reject clearly instead of guessing what the visitor was searching
        for.
        """
        self.client.post('/api/auth/register/', {
            'username': 'searchurlowner', 'email': 'searchurlowner@example.com',
            'password': 'StrongPass123', 'tenant_name': "Search URL Co", 'terms_accepted': True,
        })
        self.client.force_authenticate(user=User.objects.get(username='searchurlowner'))
        response = self.client.post('/api/receptionist/businesses/', {
            'name': 'Dale Plumbing',
            'website_url': 'https://www.google.com/search?q=plumbing&oq=plumbing',
        })
        self.assertEqual(response.status_code, 400)
        self.assertIn('search engine', response.data['website_url'][0].lower())

    def test_bing_and_duckduckgo_search_urls_are_also_rejected(self):
        self.client.post('/api/auth/register/', {
            'username': 'searchurlowner2', 'email': 'searchurlowner2@example.com',
            'password': 'StrongPass123', 'tenant_name': "Search URL Co 2", 'terms_accepted': True,
        })
        self.client.force_authenticate(user=User.objects.get(username='searchurlowner2'))
        for url in ('https://www.bing.com/search?q=plumbing', 'https://duckduckgo.com/?q=plumbing'):
            response = self.client.post('/api/receptionist/businesses/', {'name': 'X', 'website_url': url})
            self.assertEqual(response.status_code, 400, url)

    def test_an_ordinary_url_that_happens_to_contain_url_like_params_is_left_alone(self):
        self.client.post('/api/auth/register/', {
            'username': 'ordinaryowner', 'email': 'ordinaryowner@example.com',
            'password': 'StrongPass123', 'tenant_name': "Ordinary Co", 'terms_accepted': True,
        })
        self.client.force_authenticate(user=User.objects.get(username='ordinaryowner'))
        response = self.client.post('/api/receptionist/businesses/', {
            'name': 'Ordinary Biz', 'website_url': 'https://example.com/page?url=not-a-redirect',
        })
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data['website_url'], 'https://example.com/page?url=not-a-redirect')

    def test_business_list_is_scoped_to_own_tenant(self):
        owner_a = User.objects.create_user(username='ownerA', password='pw', email='a@example.com')
        tenant_a = Tenant.objects.create(name='Tenant A', owner=owner_a, is_active=True)
        TenantMembership.objects.create(tenant=tenant_a, user=owner_a, role='OWNER')

        owner_b = User.objects.create_user(username='ownerB', password='pw', email='b@example.com')
        tenant_b = Tenant.objects.create(name='Tenant B', owner=owner_b, is_active=True)
        TenantMembership.objects.create(tenant=tenant_b, user=owner_b, role='OWNER')

        self.client.force_authenticate(user=owner_a)
        self.client.post('/api/receptionist/businesses/', {'name': 'A Biz', 'tenant_id': tenant_a.id})

        self.client.force_authenticate(user=owner_b)
        response = self.client.get('/api/receptionist/businesses/')
        names = [b['name'] for b in response.data['results']] if 'results' in response.data else [b['name'] for b in response.data]
        self.assertNotIn('A Biz', names)

    def test_invite_teammate_and_accept(self):
        owner = User.objects.create_user(username='owner2', password='pw', email='owner2@example.com')
        tenant = Tenant.objects.create(name='Owner Two Co', owner=owner, is_active=True)
        TenantMembership.objects.create(tenant=tenant, user=owner, role='OWNER')

        self.client.force_authenticate(user=owner)

        # Owner invites a teammate by email
        response = self.client.post(f'/api/auth/tenants/{tenant.id}/team/invite/', {
            'email': 'teammate@example.com',
            'role': 'MEMBER',
        })
        self.assertEqual(response.status_code, 201, response.data)
        token = response.data['token']

        # Teammate registers separately (no tenant of their own) and accepts the invite
        teammate = User.objects.create_user(username='teammate', password='pw', email='teammate@example.com')
        self.client.force_authenticate(user=teammate)

        response = self.client.post(f'/api/auth/team/invite/{token}/accept/')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(TenantMembership.objects.filter(tenant=tenant, user=teammate, role='MEMBER').exists())

        # Teammate can now see the tenant's businesses too
        response = self.client.get('/api/auth/tenants/{}/team/'.format(tenant.id))
        self.assertEqual(response.status_code, 200)
        emails = [m['email'] for m in response.data]
        self.assertIn('teammate@example.com', emails)
        self.assertIn('owner2@example.com', emails)


class KnowledgeBaseTestCase(TestCase):
    """
    Phase 2 acceptance check: "pasting a real business URL produces a
    populated knowledge base that returns relevant, grounded passages for
    a test query." Network calls and the real embedding model are mocked
    out for determinism/speed; a live smoke test against a real site
    covers the un-mocked path separately.
    """

    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create_user(username='dentist', password='pw', email='dentist@example.com')
        self.tenant = Tenant.objects.create(name='Dental Co', owner=self.owner, is_active=True)
        TenantMembership.objects.create(tenant=self.tenant, user=self.owner, role='OWNER')
        self.business = Business.objects.create(
            tenant=self.tenant, name='Downtown Dental', website_url='https://downtowndental.example.com'
        )
        self.client.force_authenticate(user=self.owner)

    @patch('receptionist.tasks.enqueue')
    @patch('receptionist.services.embed_texts', side_effect=_fake_embed_texts)
    @patch('receptionist.services._fetch', return_value=FAKE_HOMEPAGE_HTML)
    def test_crawl_then_query_returns_grounded_passage(self, mock_fetch, mock_embed, mock_enqueue):
        # The crawl endpoint queues the work and returns immediately (202) -
        # see BusinessViewSet.crawl/tasks.run_crawl. tasks.enqueue is
        # mocked out here so this test can call the task directly instead
        # of needing a real Celery worker consuming the queue.
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/crawl/')
        self.assertEqual(response.status_code, 202, response.data)
        self.assertTrue(response.data['crawl_in_progress'])
        mock_enqueue.assert_called_once()

        from . import tasks
        tasks.run_crawl(self.business.id)

        self.business.refresh_from_db()
        self.assertEqual(self.business.status, 'LIVE')  # learning takes the assistant live on its own
        self.assertFalse(self.business.crawl_in_progress)
        self.assertEqual(self.business.crawl_error, '')
        self.assertTrue(KnowledgeChunk.objects.filter(business=self.business).exists())

        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/query/', {
            'query': 'what are your hours on monday',
        })
        self.assertEqual(response.status_code, 200, response.data)
        results = response.data['results']
        self.assertGreater(len(results), 0)
        # The passage about hours should be the top (most grounded) match.
        self.assertIn('hours', results[0]['text'].lower())
        self.assertEqual(results[0]['source_url'], 'https://downtowndental.example.com')

    def test_query_with_no_knowledge_base_returns_empty(self):
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/query/', {
            'query': 'anything',
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['results'], [])

    @patch('receptionist.tasks.enqueue')
    @patch('receptionist.services._fetch', side_effect=Exception("network down"))
    def test_crawl_failure_is_recorded_and_visible_for_polling(self, mock_fetch, mock_enqueue):
        import requests
        mock_fetch.side_effect = requests.RequestException("network down")
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/crawl/')
        self.assertEqual(response.status_code, 202, response.data)

        from . import tasks
        tasks.run_crawl(self.business.id)

        self.business.refresh_from_db()
        self.assertFalse(self.business.crawl_in_progress)
        self.assertIn('network down', self.business.crawl_error)

    @patch('receptionist.tasks.enqueue')
    def test_crawl_is_rejected_without_a_website_url(self, mock_enqueue):
        self.business.website_url = ''
        self.business.save(update_fields=['website_url'])
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/crawl/')
        self.assertEqual(response.status_code, 400)
        mock_enqueue.assert_not_called()

    @patch('receptionist.tasks.enqueue', return_value=False)
    def test_crawl_is_reported_as_failed_not_queued_when_the_broker_is_unreachable(self, mock_enqueue):
        """
        Regression for a real failure found while testing a Redis outage
        live: enqueue() swallows broker connection errors (correct for its
        other fire-and-forget callers), so this view used to return 202
        and set crawl_in_progress=True even though nothing was actually
        queued - the business would then falsely show "Learning..." for
        up to the 5-minute staleness ceiling with no real work happening.
        """
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/crawl/')
        self.assertEqual(response.status_code, 503, response.data)
        self.business.refresh_from_db()
        self.assertFalse(self.business.crawl_in_progress)
        self.assertIsNone(self.business.crawl_started_at)

    @patch('receptionist.tasks.enqueue')
    def test_a_second_crawl_is_rejected_while_one_is_in_progress(self, mock_enqueue):
        first = self.client.post(f'/api/receptionist/businesses/{self.business.id}/crawl/')
        self.assertEqual(first.status_code, 202, first.data)

        second = self.client.post(f'/api/receptionist/businesses/{self.business.id}/crawl/')
        self.assertEqual(second.status_code, 409, second.data)
        mock_enqueue.assert_called_once()

    @patch('receptionist.tasks.enqueue')
    def test_a_second_crawl_is_rejected_during_the_post_crawl_cooldown(self, mock_enqueue):
        from django.utils import timezone
        first = self.client.post(f'/api/receptionist/businesses/{self.business.id}/crawl/')
        self.assertEqual(first.status_code, 202, first.data)
        # Simulate the crawl having just finished (not "still in progress").
        self.business.refresh_from_db()
        self.business.crawl_finished_at = timezone.now()
        self.business.save(update_fields=['crawl_finished_at'])

        second = self.client.post(f'/api/receptionist/businesses/{self.business.id}/crawl/')
        self.assertEqual(second.status_code, 429, second.data)
        mock_enqueue.assert_called_once()

    @patch('receptionist.tasks.enqueue')
    def test_a_crawl_whose_worker_never_ran_does_not_lock_the_business_out_forever(self, mock_enqueue):
        # Reproduces a real stuck state found while stress-testing worker
        # interruption: queue a crawl, then the worker that was supposed to
        # process it crashes/was never running/loses the message - nothing
        # ever sets crawl_finished_at. Without a staleness ceiling,
        # crawl_in_progress stays true and every retry 409s forever, with
        # no recovery path for the business owner.
        from datetime import timedelta
        from django.utils import timezone
        from .models import CRAWL_STALE_AFTER_SECONDS

        first = self.client.post(f'/api/receptionist/businesses/{self.business.id}/crawl/')
        self.assertEqual(first.status_code, 202, first.data)

        self.business.refresh_from_db()
        self.assertTrue(self.business.crawl_in_progress)
        still_stuck = self.client.post(f'/api/receptionist/businesses/{self.business.id}/crawl/')
        self.assertEqual(still_stuck.status_code, 409, still_stuck.data)

        # Simulate the orphaned task having been started long enough ago
        # that no legitimate crawl (max 8 pages, 8s timeout each) could
        # still genuinely be running.
        self.business.crawl_started_at = timezone.now() - timedelta(seconds=CRAWL_STALE_AFTER_SECONDS + 1)
        self.business.save(update_fields=['crawl_started_at'])
        self.business.refresh_from_db()
        self.assertFalse(self.business.crawl_in_progress)

        retry = self.client.post(f'/api/receptionist/businesses/{self.business.id}/crawl/')
        self.assertEqual(retry.status_code, 202, retry.data)
        self.assertTrue(retry.data['crawl_in_progress'])


class ChatbotRouterTestCase(TestCase):
    """
    Phase 3 acceptance check: "a scripted conversation against a test
    business's knowledge base produces grounded answers, urgency-tagged
    responses, tier escalation demonstrably triggering on an ambiguous
    test input." GROQ calls and KB retrieval are mocked for determinism;
    a live smoke test against the real GROQ API covers the un-mocked path.
    """

    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create_user(username='dentist2', password='pw', email='dentist2@example.com')
        self.tenant = Tenant.objects.create(name='Dental Co 2', owner=self.owner, is_active=True)
        TenantMembership.objects.create(tenant=self.tenant, user=self.owner, role='OWNER')
        self.business = Business.objects.create(
            tenant=self.tenant, name='Downtown Dental', website_url='https://downtowndental.example.com'
        )

        self.business.status = 'LIVE'
        self.business.save(update_fields=['status'])

    def _confident_kb_result(self):
        return [{"text": "We are open Monday to Friday, 9am to 5pm.",
                  "source_url": "https://downtowndental.example.com", "score": 0.82}]

    def _weak_kb_result(self):
        # Between AMBIGUITY_SCORE_THRESHOLD (0.55) and FAST_ANSWER_SCORE_THRESHOLD (0.65):
        # confident enough to attempt an answer, not confident enough for the fast tier.
        return [{"text": "We accept most major insurance plans.",
                  "source_url": "https://downtowndental.example.com/insurance", "score": 0.60}]


    @patch('receptionist.chatbot._call_groq', return_value="We're open Mon-Fri, 9am to 5pm!")
    @patch('receptionist.services.query_business_knowledge')
    def test_confident_match_routes_to_fast_tier_with_grounded_answer(self, mock_kb, mock_groq):
        mock_kb.return_value = self._confident_kb_result()
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/chat/', {
            'message': 'What are your hours?',
        })
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['tier_used'], 'TIER1_FAST')
        self.assertEqual(response.data['urgency'], 'MEDIUM')
        self.assertFalse(response.data['escalated'])
        self.assertIn('9am', response.data['reply'])
        self.assertEqual(response.data['sources'], ['https://downtowndental.example.com'])
        mock_groq.assert_called_once()

    @patch('receptionist.chatbot._call_groq', return_value="We do accept most major insurance plans.")
    @patch('receptionist.services.query_business_knowledge')
    def test_weak_match_routes_to_escalated_tier(self, mock_kb, mock_groq):
        mock_kb.return_value = self._weak_kb_result()
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/chat/', {
            'message': 'Do you take my dental insurance plan specifically?',
        })
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['tier_used'], 'TIER2_ESCALATED')
        self.assertFalse(response.data['escalated'])
        mock_groq.assert_called_once()
        # Tier 2 should reach for the stronger model.
        called_model = mock_groq.call_args[0][0]
        from django.conf import settings
        self.assertEqual(called_model, settings.RECEPTIONIST_FAST_MODEL)

    @patch('receptionist.chatbot._call_groq')
    @patch('receptionist.services.query_business_knowledge', return_value=[])
    def test_ambiguous_input_with_no_kb_match_is_passed_to_the_team_without_an_ai_answer(self, mock_kb, mock_groq):
        """The Phase 3 tier-escalation acceptance test: an input the KB has
        nothing grounded to say about must NOT get an AI-generated answer.
        AI reliability overhaul: the customer is told plainly and the team gets
        the lead, but the conversation is not escalated, so the AI still
        answers the customer's next question (an escalation silenced it)."""
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/chat/', {
            'message': 'What is the meaning of life, the universe, and everything?',
        })
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['tier_used'], 'TIER3_HUMAN')
        self.assertFalse(response.data['escalated'])
        self.assertIn('passed your question to our team', response.data['reply'])
        mock_groq.assert_not_called()

        self.business.refresh_from_db()
        conversation = self.business.conversations.get(id=response.data['conversation_id'])
        self.assertEqual(conversation.status, 'ACTIVE')
        self.assertTrue(CapturedLead.objects.filter(conversation=conversation).exists())

    def _say(self, message, visitor_id=None):
        payload = {'message': message}
        if visitor_id:
            payload['visitor_id'] = visitor_id
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/chat/', payload)
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    @patch('receptionist.chatbot._call_groq')
    @patch('receptionist.services.query_business_knowledge')
    def test_mid_conversation_reaction_gets_a_natural_reply_not_a_canned_one(self, mock_kb, mock_groq):
        """Seen live: "What services do you offer?" then "am not sure" got "I don't
        have that information here...". Mid-conversation the model replies with
        the conversation and an overview of the business."""
        mock_kb.return_value = self._confident_kb_result()
        mock_groq.return_value = 'We offer check-ups and cleaning. What would you like help with?'
        first = self._say('What services do you offer?')
        mock_kb.return_value = []
        mock_groq.return_value = 'No problem! Is it a routine check-up, or is something bothering you?'
        second = self._say('am not sure', first['visitor_id'])
        self.assertEqual(second['reply'], 'No problem! Is it a routine check-up, or is something bothering you?')
        self.assertEqual(mock_groq.call_count, 2)
        prompt = mock_groq.call_args[0][1][0]['content']
        self.assertIn('continues the conversation', prompt)

    @patch('receptionist.services.record_knowledge_gap')
    @patch('receptionist.chatbot._call_groq')
    @patch('receptionist.services.query_business_knowledge')
    def test_mid_conversation_unanswerable_question_is_still_passed_on(self, mock_kb, mock_groq, mock_gap):
        mock_kb.return_value = self._confident_kb_result()
        mock_groq.return_value = 'We are open Monday to Friday, 9am to 5pm.'
        first = self._say('When are you open?')
        mock_kb.return_value = []
        mock_groq.return_value = 'HANDOFF'   # the model can't answer it from the passages
        second = self._say('Do you do helicopter tours?', first['visitor_id'])
        self.assertIn('passed your question to our team', second['reply'])
        mock_gap.assert_called_once_with(self.business, 'Do you do helicopter tours?')

    def test_pain_and_severity_are_high_urgency(self):
        from .chatbot import classify_urgency
        for text in ('am not sure but i have alot of pain', 'its serve from a scale of 1 to 10 its a 11',
                     'I have a toothache', 'pain is 9/10'):
            self.assertEqual(classify_urgency(text), 'HIGH', text)
        self.assertEqual(classify_urgency('hello'), 'LOW')

    @patch('receptionist.chatbot._call_groq')
    @patch('receptionist.services.query_business_knowledge')
    def test_ok_mid_conversation_continues_it(self, mock_kb, mock_groq):
        mock_kb.return_value = self._confident_kb_result()
        mock_groq.return_value = 'We are open Monday to Friday, 9am to 5pm. Does that work for you?'
        first = self._say('I have a lot of pain, when are you open?')
        mock_groq.return_value = 'Great - shall I ask the team to fit you in today? What is your name and phone number?'
        second = self._say('ok', first['visitor_id'])
        self.assertEqual(mock_groq.call_count, 2)   # not the instant "what can I help with?" reply
        self.assertIn('fit you in', second['reply'])

    @patch('receptionist.chatbot._call_groq')
    @patch('receptionist.services.query_business_knowledge')
    def test_details_mid_conversation_are_saved_and_the_chat_stays_open(self, mock_kb, mock_groq):
        mock_kb.return_value = self._confident_kb_result()
        mock_groq.return_value = 'I am sorry you are in pain. What is your name and phone number?'
        first = self._say('I have a lot of pain')
        mock_kb.return_value = []
        mock_groq.return_value = 'Thank you, Amina. We can see you today until 5pm.'
        second = self._say('Amina, 0700 000 222', first['visitor_id'])
        self.assertFalse(second['escalated'])
        self.assertIn('Amina', second['reply'])
        prompt = mock_groq.call_args[0][1][0]['content']
        self.assertIn('just given their contact details', prompt)
        lead = CapturedLead.objects.get(conversation_id=second['conversation_id'])
        self.assertEqual(lead.phone, '0700 000 222')   # saved straight away, not only by the background step
        self.assertEqual(lead.name, 'Amina')
        mock_groq.return_value = 'Yes, Amina - come in any time before 5pm.'
        third = self._say('can I come today?', first['visitor_id'])
        self.assertEqual(third['reply'], 'Yes, Amina - come in any time before 5pm.')   # still answering
        prompt = mock_groq.call_args[0][1][0]['content']
        self.assertIn('do not ask for them again', prompt)

    def test_promise_check_does_not_ask_twice_in_a_row(self):
        from .chatbot import _drop_repeat_ask
        from .models import ChatMessage
        conversation = ChatConversation.objects.create(business=self.business, visitor_id='v-ask')
        reply = 'We have same-day slots. Please share your name and phone number here so our team can help you directly.'
        self.assertEqual(_drop_repeat_ask(reply, conversation, 'en'), reply)   # nothing asked yet
        ChatMessage.objects.create(conversation=conversation, role='ASSISTANT', text='What is your name and phone number?')
        self.assertEqual(_drop_repeat_ask(reply, conversation, 'en'), 'We have same-day slots.')

    @patch('receptionist.chatbot._call_groq')
    @patch('receptionist.services.query_business_knowledge')
    def test_when_the_ai_is_down_a_customer_with_details_is_not_asked_for_them_again(self, mock_kb, mock_groq):
        """Seen live: after giving her name and number, Amina got "...or leave
        your contact details for our team" when the provider was rate-limited."""
        self.business.profile = {'phone': '+256 700 000 111'}
        self.business.save(update_fields=['profile'])
        mock_kb.return_value = self._confident_kb_result()
        mock_groq.return_value = 'Thank you, Amina.'
        first = self._say('Amina, 0700 000 222')
        mock_groq.return_value = None   # every provider failed
        second = self._say('can I come today?', first['visitor_id'])
        self.assertEqual(second['reply'], "Sorry, Amina - I can't answer that right now. The team has your details "
                                          "and your question, and will get back to you. If it is urgent, call us on "
                                          "+256 700 000 111.")

    @patch('receptionist.chatbot._call_groq')
    @patch('receptionist.services.query_business_knowledge', return_value=[])
    def test_no_answer_does_not_ask_for_details_given_in_the_same_message(self, _kb, _groq):
        """Seen live: "I want braces for my son, prices? I am Peter, 0701 222 333"
        got "...just leave your name and email or phone number"."""
        reply = self._say('What are your prices for braces? I am Peter, 0701 222 333')['reply']
        self.assertEqual(reply, "I don't have that information here, Peter, so I've passed your question to our "
                                "team. They have your details and will get back to you.")
        other = self._say('What are your prices for braces?')['reply']
        self.assertIn('leave your name', other)   # no details yet: still asks

    @patch('receptionist.chatbot._call_groq', return_value='We offer check-ups, fillings and braces. Which interests you?')
    @patch('receptionist.services.query_business_knowledge')
    def test_what_services_do_you_offer_is_answered_on_the_first_message(self, mock_kb, mock_groq):
        """Seen live (Pulse fit Gym): the first message "What services do you
        offer?" matched nothing (the site says "Gym · Classes · Personal
        training", never "services") and got "I don't have that information"."""
        overview = [{'text': 'Check-ups, fillings and braces. Open Monday to Friday.',
                     'source_url': 'https://downtowndental.example.com', 'score': 0.82}]
        mock_kb.side_effect = lambda business, text, **kw: overview if text.startswith('About ') else []
        for question in ('What services do you offer?', 'i asked you wat services you offer'):
            data = self._say(question)
            self.assertEqual(data['reply'], 'We offer check-ups, fillings and braces. Which interests you?', question)
            prompt = mock_groq.call_args[0][1][0]['content']
            self.assertIn('asking what the business offers', prompt)
            self.assertIn('Check-ups, fillings and braces', prompt)

    @patch('receptionist.tasks.send_priority_push_notification.delay')
    @patch('receptionist.chatbot._call_groq')
    @patch('receptionist.services.query_business_knowledge')
    def test_yes_to_a_booking_offer_becomes_a_booking_request(self, mock_kb, mock_groq, mock_push):
        """Seen live: "Would you like to schedule a session?" - "yes please"
        got "I don't have that information here". With AI actions off the
        assistant cannot book, so the team gets a booking lead and the
        visitor is told so."""
        from .models import CapturedLead
        mock_kb.return_value = self._confident_kb_result()
        mock_groq.return_value = 'Sessions are 60,000 each. Would you like to schedule a session?'
        first = self._say('Matthew and my number is 0700 123 456')
        self._say('How much is personal training?', first['visitor_id'])
        calls = mock_groq.call_count
        data = self._say('yes please', first['visitor_id'])
        self.assertEqual(mock_groq.call_count, calls)   # no AI call: nothing for it to decide
        self.assertTrue(data['reply'].startswith("Great, Matthew! I've passed your booking request to the team."),
                        data['reply'])
        self.assertNotIn("don't have that information", data['reply'])
        lead = CapturedLead.objects.get(conversation__visitor_id=first['visitor_id'])
        self.assertEqual(lead.action_intent, 'REQUEST_APPOINTMENT')
        self.assertEqual(lead.urgency, 'HIGH')

    @patch('receptionist.chatbot._call_groq', return_value='HANDOFF')
    @patch('receptionist.services.query_business_knowledge')
    def test_a_booking_the_ai_cannot_answer_asks_for_details_instead_of_not_found(self, mock_kb, _groq):
        mock_kb.return_value = self._confident_kb_result()
        reply = self._say('Can I book a cleaning for Friday?')['reply']
        self.assertEqual(reply, "Great! I'll pass your booking request to the team so they can set it up with you. "
                                "What's your name and the best phone number to reach you?")

    def test_only_a_yes_to_a_booking_offer_counts(self):
        from .chatbot import _accepts_booking_offer, _OVERVIEW_QUESTION
        offer = [{'role': 'assistant', 'content': 'It is 60,000. Would you like to schedule a session?'}]
        self.assertTrue(_accepts_booking_offer('yes please', offer))
        self.assertTrue(_accepts_booking_offer('sure', offer))
        self.assertFalse(_accepts_booking_offer('no thanks', offer))
        self.assertFalse(_accepts_booking_offer('yes please', [{'role': 'assistant', 'content': 'We open at 6am. Anything else?'}]))
        self.assertFalse(_accepts_booking_offer('yes how much is it for three months and is there parking nearby', offer))
        for question in ('What services do you offer?', 'what do you offer', 'Which classes do you have?'):
            self.assertTrue(_OVERVIEW_QUESTION.search(question), question)
        for question in ('do you offer parking?', 'what time do you open', 'how much is personal training'):
            self.assertFalse(_OVERVIEW_QUESTION.search(question), question)

    def test_names_are_only_taken_when_clearly_given(self):
        from .chatbot import _find_name
        for text, name in [('Amina, 0700 000 222', 'Amina'), ('my name is amina okello', 'Amina Okello'),
                           ('I am Grace', 'Grace'), ('John Doe john@x.com', 'John Doe'),
                           ("I'm in so much pain", ''), ('i am not sure', ''), ('this is bad', ''),
                           ('its serve from a scale of 1 to 10', ''), ('call me on 0700000222', ''),
                           ('I am having a lot of pain, 0700 000 222', '')]:
            self.assertEqual(_find_name(text), name, text)

    @patch('receptionist.chatbot._call_groq', return_value='We are open Monday to Friday.')
    @patch('receptionist.services.query_business_knowledge', return_value=[])
    def test_hours_instruction_reads_each_day(self, _kb, mock_groq):
        from .chatbot import _grounded_messages
        prompt = _grounded_messages('Ava', 'FRIENDLY', 'Open Saturday?', 'Saturday: 9am - 2pm')[0]['content']
        self.assertIn('never merge days whose hours differ', prompt)

    @patch('receptionist.tasks.send_priority_push_notification.delay')
    @patch('receptionist.chatbot._call_groq')
    @patch('receptionist.services.query_business_knowledge')
    def test_critical_urgency_escalates_even_with_strong_kb_match(self, mock_kb, mock_groq, mock_push_delay):
        mock_kb.return_value = self._confident_kb_result()
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/chat/', {
            'message': 'This is an emergency, I need help right now!',
        })
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['urgency'], 'CRITICAL')
        self.assertEqual(response.data['tier_used'], 'TIER3_HUMAN')
        self.assertTrue(response.data['escalated'])
        mock_groq.assert_not_called()

    @patch('receptionist.chatbot._call_groq', return_value="Sure!")
    @patch('receptionist.services.query_business_knowledge')
    def test_conversation_persists_across_turns_via_visitor_id(self, mock_kb, mock_groq):
        mock_kb.return_value = self._confident_kb_result()
        first = self.client.post(f'/api/receptionist/businesses/{self.business.id}/chat/', {
            'message': 'What are your hours?',
        })
        visitor_id = first.data['visitor_id']
        second = self.client.post(f'/api/receptionist/businesses/{self.business.id}/chat/', {
            'message': 'And on weekends?', 'visitor_id': visitor_id,
        })
        self.assertEqual(first.data['conversation_id'], second.data['conversation_id'])

        transcript = self.client.get(
            f'/api/receptionist/businesses/{self.business.id}/conversations/{first.data["conversation_id"]}/', HTTP_X_VISITOR_ID=visitor_id
        )
        self.assertEqual(transcript.status_code, 200)
        self.assertEqual(len(transcript.data['messages']), 4)  # 2 visitor + 2 assistant turns

    def test_classify_urgency_heuristics(self):
        from . import chatbot
        self.assertEqual(chatbot.classify_urgency("This is an emergency!"), 'CRITICAL')
        self.assertEqual(chatbot.classify_urgency("I'd like to book an appointment"), 'HIGH')
        self.assertEqual(chatbot.classify_urgency("What time do you close?"), 'MEDIUM')
        self.assertEqual(chatbot.classify_urgency("Hi there"), 'LOW')

    def test_classify_action_intent_heuristics(self):
        from . import chatbot
        self.assertEqual(chatbot.classify_action_intent("Can you call me back please?"), 'REQUEST_CALLBACK')
        self.assertEqual(chatbot.classify_action_intent("How much would a checkup cost?"), 'REQUEST_QUOTE')
        self.assertEqual(chatbot.classify_action_intent("I need this fixed urgently"), 'GENERAL_ENQUIRY')
        self.assertEqual(chatbot.classify_action_intent("talk to a human please"), 'GENERAL_ENQUIRY')
        # An ordinary informational question is not a commercial action.
        self.assertEqual(chatbot.classify_action_intent("What time do you close?"), '')
        self.assertEqual(chatbot.classify_action_intent("Hi there"), '')

    def test_recommend_next_action_heuristics(self):
        from . import chatbot
        self.assertEqual(chatbot.recommend_next_action('CRITICAL', has_phone=True, has_email=False), 'Call the customer as soon as possible')
        self.assertEqual(chatbot.recommend_next_action('HIGH', has_phone=False, has_email=True), 'Email the customer as soon as possible')
        self.assertEqual(chatbot.recommend_next_action('HIGH', has_phone=False, has_email=False), 'Follow up as soon as possible once contact details are provided')
        self.assertEqual(chatbot.recommend_next_action('LOW', has_phone=True, has_email=False), 'Call the customer')
        self.assertEqual(chatbot.recommend_next_action('LOW', has_phone=False, has_email=True), 'Reply by email')
        self.assertEqual(chatbot.recommend_next_action('LOW', has_phone=False, has_email=False), 'Awaiting contact details - view the conversation')

    @patch('receptionist.chatbot._call_groq', return_value="A standard checkup is $120.")
    @patch('receptionist.services.query_business_knowledge')
    def test_high_intent_answered_question_offers_contact_capture_once(self, mock_kb, mock_groq):
        """Phase 1: a commercial-intent question that the KB CAN answer
        should still naturally offer the next step, not just answer and
        move on - without becoming a full handoff."""
        mock_kb.return_value = self._confident_kb_result()
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/chat/', {
            'message': "What's the price for a checkup?",
        })
        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(response.data['escalated'])  # still answered, not a handoff
        self.assertIn('$120', response.data['reply'])
        self.assertIn('phone number or email', response.data['reply'])
        lead = CapturedLead.objects.get(conversation_id=response.data['conversation_id'])
        self.assertEqual(lead.action_intent, 'REQUEST_QUOTE')
        self.assertEqual(lead.recommended_action, 'Follow up as soon as possible once contact details are provided')

    @patch('receptionist.chatbot._call_groq', return_value="A standard checkup is $120.")
    @patch('receptionist.services.query_business_knowledge')
    def test_no_contact_capture_offer_once_contact_info_is_already_known(self, mock_kb, mock_groq):
        mock_kb.return_value = self._confident_kb_result()
        convo = ChatConversation.objects.create(business=self.business)
        CapturedLead.objects.create(business=self.business, conversation=convo, email='already@example.com')
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/chat/', {
            'message': "What's the price for a checkup?", 'visitor_id': convo.visitor_id,
        })
        self.assertEqual(response.status_code, 200, response.data)
        self.assertNotIn('phone number or email', response.data['reply'])

    @patch('receptionist.services.record_knowledge_gap')
    @patch('receptionist.chatbot._call_groq')
    @patch('receptionist.services.query_business_knowledge', return_value=[])
    def test_unanswerable_question_records_a_knowledge_gap(self, mock_kb, mock_groq, mock_record_gap):
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/chat/', {
            'message': 'Do you offer weekend appointments?',
        })
        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(response.data['escalated'])
        mock_record_gap.assert_called_once_with(self.business, 'Do you offer weekend appointments?')

    @patch('receptionist.services.record_knowledge_gap')
    @patch('receptionist.chatbot._call_groq', return_value='HANDOFF')
    @patch('receptionist.services.query_business_knowledge')
    def test_a_question_the_model_cant_actually_answer_from_weak_matches_also_records_a_gap(self, mock_kb, mock_groq, mock_record_gap):
        """
        The more common real-world knowledge-gap case: retrieval finds
        something with enough lexical overlap to attempt an answer, but the
        model itself determines the passages don't actually answer the
        question and returns HANDOFF - reason='insufficient_knowledge', not
        'no_matching_knowledge'. Found live: a question like this produced
        no knowledge gap at all under the original no_matching_knowledge-only
        trigger.
        """
        mock_kb.return_value = self._weak_kb_result()
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/chat/', {
            'message': 'Do you service Parramatta on weekends?',
        })
        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(response.data['escalated'])
        self.assertIn('passed your question to our team', response.data['reply'])
        mock_record_gap.assert_called_once_with(self.business, 'Do you service Parramatta on weekends?')

    def test_persona_get_and_update(self):
        self.client.force_authenticate(user=self.owner)
        response = self.client.get(f'/api/receptionist/businesses/{self.business.id}/persona/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['name'], 'Ava')

        response = self.client.put(f'/api/receptionist/businesses/{self.business.id}/persona/', {
            'name': 'Riley', 'tone': 'CASUAL', 'greeting': 'Hey! What can I help with?',
        })
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['name'], 'Riley')

    def test_persona_get_is_public_but_edit_requires_auth(self):
        # The widget needs the greeting for any anonymous visitor.
        response = self.client.get(f'/api/receptionist/businesses/{self.business.id}/persona/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['name'], 'Ava')

        # But editing it without being a member of the business's tenant is denied.
        response = self.client.put(f'/api/receptionist/businesses/{self.business.id}/persona/', {'name': 'Hacked'})
        self.assertEqual(response.status_code, 403)

    def test_install_snippet_contains_widget_script_and_business_id(self):
        self.client.force_authenticate(user=self.owner)
        response = self.client.get(f'/api/receptionist/businesses/{self.business.id}/install-snippet/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('leadgenius-widget.js', response.data['snippet'])
        self.assertIn(f'data-business-id="{self.business.id}"', response.data['snippet'])


class ChatThrottleTestCase(TestCase):
    """
    The public /chat/ endpoint is unauthenticated by design (visitors
    aren't tenant users) and each message is a paid Groq call - see
    ChatVisitorThrottle/ChatBusinessThrottle/ChatGlobalIPThrottle in
    views.py.
    """

    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.owner = User.objects.create_user(username='throttle-owner', password='pw', email='throttle@example.com')
        self.tenant = Tenant.objects.create(name='Throttle Co', owner=self.owner, is_active=True)
        TenantMembership.objects.create(tenant=self.tenant, user=self.owner, role='OWNER')
        self.business = Business.objects.create(tenant=self.tenant, name='Throttle Biz', status='LIVE')
        self.other_business = Business.objects.create(tenant=self.tenant, name='Other Biz', status='LIVE')

    def tearDown(self):
        cache.clear()

    @patch('receptionist.chatbot._call_groq', return_value='Hi there!')
    @patch('receptionist.services.query_business_knowledge', return_value=[])
    def _send(self, business_id, mock_kb=None, mock_groq=None):
        return self.client.post(f'/api/receptionist/businesses/{business_id}/chat/', {'message': 'hey there'})

    def test_one_visitor_is_cut_off_after_the_per_visitor_limit(self):
        for _ in range(20):
            self.assertEqual(self._send(self.business.id).status_code, 200)
        blocked = self._send(self.business.id)
        self.assertEqual(blocked.status_code, 429)

    def test_the_visitor_limit_is_scoped_per_business_not_shared(self):
        for _ in range(20):
            self.assertEqual(self._send(self.business.id).status_code, 200)
        self.assertEqual(self._send(self.business.id).status_code, 429)
        # Same visitor (same test client/IP), a different business - not
        # throttled by the first business's usage.
        self.assertEqual(self._send(self.other_business.id).status_code, 200)

    def test_normal_conversation_volume_is_never_throttled(self):
        for _ in range(5):
            self.assertEqual(self._send(self.business.id).status_code, 200)

    def test_rotating_across_many_business_ids_cannot_bypass_the_global_ip_limit(self):
        """
        Regression for the audit's H5 finding: ChatVisitorThrottle and
        ChatBusinessThrottle are both keyed by business id, so an attacker
        who spreads requests across many businesses (staying under each
        one's own per-business limit) used to never trip anything at all.
        ChatGlobalIPThrottle catches this - same IP, many different
        (never-before-touched) businesses, over the global per-IP cap.
        """
        businesses = [Business.objects.create(tenant=self.tenant, name=f'Rotation Biz {i}', status='LIVE') for i in range(5)]
        # 4 businesses x 15 requests = 60, each individually far under that
        # business's own 20/min visitor cap - none of them throttle on
        # their own.
        for business in businesses[:4]:
            for _ in range(15):
                self.assertEqual(self._send(business.id).status_code, 200)
        # A 5th, never-before-touched business - blocked purely by the
        # global per-IP throttle, not by anything business-specific.
        blocked = self._send(businesses[4].id)
        self.assertEqual(blocked.status_code, 429)

    def test_legitimate_multi_business_browsing_is_not_disrupted(self):
        """A visitor reasonably chatting with a few different businesses'
        widgets in one session stays comfortably under the global cap."""
        businesses = [Business.objects.create(tenant=self.tenant, name=f'Legit Biz {i}', status='LIVE') for i in range(3)]
        for business in businesses:
            for _ in range(5):
                self.assertEqual(self._send(business.id).status_code, 200)

    @patch('receptionist.chatbot._call_groq', return_value='Hi there!')
    @patch('receptionist.services.query_business_knowledge', return_value=[])
    def test_a_forged_x_forwarded_for_header_cannot_bypass_the_ip_throttle(self, mock_kb, mock_groq):
        """
        Regression for a production-infra finding: DRF's throttle classes
        identify a client from X-Forwarded-For whenever REST_FRAMEWORK's
        NUM_PROXIES isn't set, trusting it completely with no validation.
        Confirmed live against the dev server pre-fix: 70 requests, a
        different forged X-Forwarded-For on every single one, 70/70 got
        through a 60/min cap - a single client defeats every IP-based
        throttle with no botnet needed. NUM_PROXIES=0 (settings.py) makes
        REMOTE_ADDR - the real TCP peer, which a client cannot forge -
        the identity instead.
        """
        for i in range(20):
            resp = self.client.post(
                f'/api/receptionist/businesses/{self.business.id}/chat/',
                {'message': 'hey there'},
                HTTP_X_FORWARDED_FOR=f'10.0.0.{i}',
            )
            self.assertEqual(resp.status_code, 200)
        blocked = self.client.post(
            f'/api/receptionist/businesses/{self.business.id}/chat/',
            {'message': 'hey there'},
            HTTP_X_FORWARDED_FOR='10.0.0.254',
        )
        self.assertEqual(blocked.status_code, 429)


class PushNotificationTestCase(TestCase):
    """
    Phase 5 acceptance check: "a new high-urgency conversation triggers
    push notification to a subscribed browser and a subscribed phone
    within seconds." The actual Web Push send (LeadPulse, real browsers)
    is mocked here; the live/manual test covers real delivery.
    """

    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create_user(username='dentist3', password='pw', email='dentist3@example.com')
        self.tenant = Tenant.objects.create(name='Dental Co 3', owner=self.owner, is_active=True)
        TenantMembership.objects.create(tenant=self.tenant, user=self.owner, role='OWNER')
        self.business = Business.objects.create(
            tenant=self.tenant, name='Urgent Dental', website_url='https://urgentdental.example.com'
        )

        self.business.status = 'LIVE'
        self.business.save(update_fields=['status'])

    @patch('receptionist.tasks.send_priority_push_notification.delay')
    @patch('receptionist.services.query_business_knowledge', return_value=[])
    def test_critical_urgency_dispatches_push_task(self, mock_kb, mock_delay):
        self.client.post(f'/api/receptionist/businesses/{self.business.id}/chat/', {
            'message': 'Emergency! I need help right now!',
        })
        mock_delay.assert_called_once()
        business_id, conversation_id, urgency, preview = mock_delay.call_args[0]
        self.assertEqual(business_id, self.business.id)
        self.assertEqual(urgency, 'CRITICAL')

    @patch('receptionist.tasks.send_priority_push_notification.delay')
    @patch('receptionist.services.query_business_knowledge')
    def test_low_urgency_does_not_dispatch_push(self, mock_kb, mock_delay):
        mock_kb.return_value = [{"text": "hi", "source_url": "https://x.example.com", "score": 0.9}]
        self.client.post(f'/api/receptionist/businesses/{self.business.id}/chat/', {'message': 'hi there'})
        mock_delay.assert_not_called()

    def test_push_min_urgency_defaults_to_high(self):
        self.assertEqual(self.business.push_min_urgency, 'HIGH')

    @patch('receptionist.push.dispatch_push', return_value=True)
    def test_push_payload_uses_real_lead_context_not_a_generic_title(self, mock_dispatch):
        from . import tasks
        convo = ChatConversation.objects.create(business=self.business)
        PushSubscription.objects.create(business=self.business, user=self.owner, endpoint='https://push.example.com/9', p256dh_key='k', auth_key='k')
        CapturedLead.objects.create(
            business=self.business, conversation=convo, name='Sarah', phone='0412345678',
            interest='Emergency plumbing repair', recommended_action='Call the customer as soon as possible',
            urgency='CRITICAL',
        )
        tasks.send_priority_push_notification(self.business.id, convo.id, 'CRITICAL', 'My pipe burst, please help ASAP')
        payload = mock_dispatch.call_args.args[1]
        self.assertIn('Emergency plumbing repair', payload['title'])
        self.assertIn('Sarah', payload['body'])
        self.assertIn('0412345678', payload['body'])
        self.assertIn('Call the customer as soon as possible', payload['body'])

    @patch('receptionist.push.dispatch_push', return_value=True)
    def test_push_payload_falls_back_to_generic_title_without_fabricating(self, mock_dispatch):
        """No CapturedLead exists yet for this conversation - the payload
        must still be sensible without inventing an interest/name/contact
        that was never actually captured."""
        from . import tasks
        convo = ChatConversation.objects.create(business=self.business)
        PushSubscription.objects.create(business=self.business, user=self.owner, endpoint='https://push.example.com/10', p256dh_key='k', auth_key='k')
        tasks.send_priority_push_notification(self.business.id, convo.id, 'HIGH', 'This is urgent')
        payload = mock_dispatch.call_args.args[1]
        self.assertIn('High priority lead', payload['title'])
        self.assertIn('This is urgent', payload['body'])

    @patch('receptionist.tasks.send_priority_push_notification.delay')
    @patch('receptionist.services.query_business_knowledge', return_value=[])
    def test_medium_urgency_does_not_dispatch_push_at_default_threshold(self, mock_kb, mock_delay):
        self.client.post(f'/api/receptionist/businesses/{self.business.id}/chat/', {'message': 'what are your hours'})
        mock_delay.assert_not_called()

    @patch('receptionist.tasks.send_priority_push_notification.delay')
    @patch('receptionist.services.query_business_knowledge', return_value=[])
    def test_medium_urgency_dispatches_push_when_threshold_lowered(self, mock_kb, mock_delay):
        self.business.push_min_urgency = 'MEDIUM'
        self.business.save(update_fields=['push_min_urgency'])
        self.client.post(f'/api/receptionist/businesses/{self.business.id}/chat/', {'message': 'what are your hours'})
        mock_delay.assert_called_once()
        self.assertEqual(mock_delay.call_args[0][2], 'MEDIUM')

    @patch('receptionist.tasks.send_priority_push_notification.delay')
    @patch('receptionist.services.query_business_knowledge', return_value=[])
    def test_high_urgency_does_not_dispatch_push_when_threshold_raised_to_critical(self, mock_kb, mock_delay):
        self.business.push_min_urgency = 'CRITICAL'
        self.business.save(update_fields=['push_min_urgency'])
        self.client.post(f'/api/receptionist/businesses/{self.business.id}/chat/', {'message': 'I want to book an appointment'})
        mock_delay.assert_not_called()

    def test_owner_can_update_push_min_urgency(self):
        self.client.force_authenticate(user=self.owner)
        response = self.client.patch(f'/api/receptionist/businesses/{self.business.id}/', {'push_min_urgency': 'CRITICAL'}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.business.refresh_from_db()
        self.assertEqual(self.business.push_min_urgency, 'CRITICAL')

    def test_update_push_min_urgency_requires_auth(self):
        response = self.client.patch(f'/api/receptionist/businesses/{self.business.id}/', {'push_min_urgency': 'CRITICAL'}, format='json')
        self.assertEqual(response.status_code, 401)

    def test_push_subscribe_requires_auth(self):
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/push-subscribe/', {
            'endpoint': 'https://fcm.googleapis.com/x', 'keys': {'p256dh': 'abc', 'auth': 'def'},
        }, format='json')
        self.assertEqual(response.status_code, 401)

    def test_push_subscribe_creates_subscription(self):
        self.client.force_authenticate(user=self.owner)
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/push-subscribe/', {
            'endpoint': 'https://fcm.googleapis.com/x1', 'keys': {'p256dh': 'abc', 'auth': 'def'},
        }, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        self.assertTrue(
            PushSubscription.objects.filter(business=self.business, endpoint='https://fcm.googleapis.com/x1').exists()
        )

    def test_vapid_public_key_endpoint(self):
        response = self.client.get('/api/receptionist/vapid-public-key/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('public_key', response.data)

    @patch('receptionist.tasks.push.dispatch_push', return_value=True)
    def test_send_priority_push_notification_task_calls_dispatch_for_each_subscription(self, mock_dispatch):
        conversation = ChatConversation.objects.create(business=self.business)
        PushSubscription.objects.create(business=self.business, user=self.owner, endpoint='https://x.example/1', p256dh_key='a', auth_key='b')
        PushSubscription.objects.create(business=self.business, user=self.owner, endpoint='https://x.example/2', p256dh_key='c', auth_key='d')

        result = tasks.send_priority_push_notification(self.business.id, conversation.id, 'CRITICAL', 'Help now!')
        self.assertEqual(result['subscriptions_notified'], 2)
        self.assertEqual(result['delivered'], 2)
        self.assertEqual(mock_dispatch.call_count, 2)

    @patch('receptionist.tasks.push.dispatch_push', return_value=True)
    def test_push_payload_carries_an_urgency_emoji_and_raw_urgency_for_the_service_worker(self, mock_dispatch):
        # The service worker (leadgenius-push-sw.js) scales vibration/
        # persistence off the raw `urgency` field, and the emoji prefix in
        # the title is what makes CRITICAL vs LOW glanceable in the
        # notification list itself - both need to survive into the payload
        # dispatch_push actually sends.
        conversation = ChatConversation.objects.create(business=self.business)
        PushSubscription.objects.create(business=self.business, user=self.owner, endpoint='https://x.example/1', p256dh_key='a', auth_key='b')

        tasks.send_priority_push_notification(self.business.id, conversation.id, 'CRITICAL', 'Pipe burst!')
        payload = mock_dispatch.call_args.args[1]
        self.assertIn('🚨', payload['title'])
        self.assertEqual(payload['urgency'], 'CRITICAL')
        self.assertIn('Pipe burst!', payload['body'])

    @patch('receptionist.chatbot._call_groq', return_value="Sure, here's info.")
    @patch('receptionist.services.query_business_knowledge')
    def test_priority_queue_orders_by_urgency(self, mock_kb, mock_groq):
        mock_kb.return_value = [{"text": "info", "source_url": "https://x.example.com", "score": 0.9}]
        self.client.post(f'/api/receptionist/businesses/{self.business.id}/chat/', {'message': 'what are your hours'})
        with patch('receptionist.tasks.send_priority_push_notification.delay'):
            self.client.post(f'/api/receptionist/businesses/{self.business.id}/chat/', {
                'message': 'emergency need help now',
            })

        self.client.force_authenticate(user=self.owner)
        response = self.client.get(f'/api/receptionist/businesses/{self.business.id}/priority-queue/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 2)
        self.assertEqual(response.data[0]['urgency'], 'CRITICAL')
        self.assertEqual(response.data[1]['urgency'], 'MEDIUM')


class DashboardAPITestCase(TestCase):
    """
    Phase 6 acceptance check: "an owner can log in and fully operate one
    business ... without ever touching the database directly." These two
    endpoints cover the "reply" and "check ROI" pieces; the rest (install,
    watch leads, chatbot config, push) were already built in Phases 2-5.
    """

    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create_user(username='dentist4', password='pw', email='dentist4@example.com')
        self.other_user = User.objects.create_user(username='rando', password='pw', email='rando@example.com')
        self.tenant = Tenant.objects.create(name='Dental Co 4', owner=self.owner, is_active=True)
        TenantMembership.objects.create(tenant=self.tenant, user=self.owner, role='OWNER')
        self.business = Business.objects.create(
            tenant=self.tenant, name='Reply Test Dental', website_url='https://replytest.example.com'
        )
        self.conversation = ChatConversation.objects.create(business=self.business, status='ESCALATED')
        self.conversation.messages.create(role='VISITOR', text='I need a same-day appointment', urgency='HIGH')

    def test_owner_can_reply_to_conversation(self):
        self.client.force_authenticate(user=self.owner)
        response = self.client.post(
            f'/api/receptionist/businesses/{self.business.id}/conversations/{self.conversation.id}/reply/',
            {'message': "Hi, this is Sam from the front desk - I can see you at 3pm today."},
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data['role'], 'STAFF')

        self.conversation.refresh_from_db()
        self.assertEqual(self.conversation.status, 'ESCALATED')
        self.assertEqual(self.conversation.handled_by, self.owner)
        self.assertTrue(self.conversation.messages.filter(role='STAFF').exists())

    def test_owner_can_resolve_conversation_while_replying(self):
        self.client.force_authenticate(user=self.owner)
        response = self.client.post(
            f'/api/receptionist/businesses/{self.business.id}/conversations/{self.conversation.id}/reply/',
            {'message': "All set, see you then!", 'resolve': True},
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.conversation.refresh_from_db()
        self.assertEqual(self.conversation.status, 'CLOSED')

    def test_reply_requires_business_ownership(self):
        self.client.force_authenticate(user=self.other_user)
        response = self.client.post(
            f'/api/receptionist/businesses/{self.business.id}/conversations/{self.conversation.id}/reply/',
            {'message': "I shouldn't be able to send this"},
        )
        self.assertEqual(response.status_code, 404)

    def test_summary_reports_real_counts(self):
        CapturedLead.objects.create(business=self.business, conversation=self.conversation, name='Jane', urgency='HIGH')
        KnowledgeChunk.objects.create(
            business=self.business, source_url='https://replytest.example.com', text='hours info', embedding=[0.1, 0.2]
        )

        self.client.force_authenticate(user=self.owner)
        response = self.client.get(f'/api/receptionist/businesses/{self.business.id}/summary/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['total_conversations'], 1)
        self.assertEqual(response.data['escalated_conversations'], 1)
        self.assertEqual(response.data['captured_leads'], 1)
        self.assertEqual(response.data['knowledge_chunks'], 1)
        self.assertEqual(response.data['high_intent_leads'], 1)
        self.assertEqual(response.data['conversion_rate'], 100.0)

    def test_briefing_covers_only_the_requested_period(self):
        from django.utils import timezone
        from datetime import timedelta

        old_convo = ChatConversation.objects.create(business=self.business)
        old_lead = CapturedLead.objects.create(business=self.business, conversation=old_convo, urgency='HIGH', interest='Teeth whitening')
        CapturedLead.objects.filter(pk=old_lead.pk).update(created_at=timezone.now() - timedelta(days=5))
        ChatConversation.objects.filter(pk=old_convo.pk).update(created_at=timezone.now() - timedelta(days=5))

        recent_lead = CapturedLead.objects.create(business=self.business, conversation=self.conversation, urgency='HIGH', interest='Teeth whitening')

        self.client.force_authenticate(user=self.owner)
        response = self.client.get(f'/api/receptionist/businesses/{self.business.id}/briefing/?days=1')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['leads_generated'], 1)  # only the recent one
        self.assertEqual(response.data['high_intent_leads'], 1)
        self.assertEqual(response.data['most_common_topic'], 'Teeth whitening')

        wider = self.client.get(f'/api/receptionist/businesses/{self.business.id}/briefing/?days=7')
        self.assertEqual(wider.data['leads_generated'], 2)  # both now in range

    def test_knowledge_gaps_list_default_excludes_resolved(self):
        from django.utils import timezone
        from .models import KnowledgeGap
        open_gap = KnowledgeGap.objects.create(business=self.business, representative_question='Do you open weekends?', embedding=[0.1, 0.2])
        resolved_gap = KnowledgeGap.objects.create(
            business=self.business, representative_question='Do you take walk-ins?', embedding=[0.3, 0.4], resolved_at=timezone.now(),
        )

        self.client.force_authenticate(user=self.owner)
        response = self.client.get(f'/api/receptionist/businesses/{self.business.id}/knowledge-gaps/')
        self.assertEqual(response.status_code, 200)
        ids = [g['id'] for g in response.data]
        self.assertIn(open_gap.id, ids)
        self.assertNotIn(resolved_gap.id, ids)

        full = self.client.get(f'/api/receptionist/businesses/{self.business.id}/knowledge-gaps/?include_resolved=true')
        self.assertEqual(len(full.data), 2)

    def test_knowledge_gap_can_be_marked_resolved_and_reopened(self):
        from .models import KnowledgeGap
        gap = KnowledgeGap.objects.create(business=self.business, representative_question='Do you open weekends?', embedding=[0.1, 0.2])

        self.client.force_authenticate(user=self.owner)
        resolved = self.client.patch(f'/api/receptionist/businesses/{self.business.id}/knowledge-gaps/{gap.id}/', {'resolved': True}, format='json')
        self.assertEqual(resolved.status_code, 200, resolved.data)
        gap.refresh_from_db()
        self.assertIsNotNone(gap.resolved_at)

        reopened = self.client.patch(f'/api/receptionist/businesses/{self.business.id}/knowledge-gaps/{gap.id}/', {'resolved': False}, format='json')
        self.assertEqual(reopened.status_code, 200)
        gap.refresh_from_db()
        self.assertIsNone(gap.resolved_at)

    def test_knowledge_gaps_are_tenant_isolated(self):
        from .models import KnowledgeGap
        KnowledgeGap.objects.create(business=self.business, representative_question='Do you open weekends?', embedding=[0.1, 0.2])

        self.client.force_authenticate(user=self.other_user)
        response = self.client.get(f'/api/receptionist/businesses/{self.business.id}/knowledge-gaps/')
        self.assertEqual(response.status_code, 404)

    def test_briefing_and_summary_are_tenant_isolated(self):
        self.client.force_authenticate(user=self.other_user)
        self.assertEqual(self.client.get(f'/api/receptionist/businesses/{self.business.id}/briefing/').status_code, 404)
        self.assertEqual(self.client.get(f'/api/receptionist/businesses/{self.business.id}/summary/').status_code, 404)


class LeadCaptureTestCase(TestCase):
    """
    Spec section 6: "Conversation transcript + extracted structured data...
    saved... as a Lead" — every escalated conversation should produce a
    CapturedLead, with contact info pulled from what the visitor actually
    said (never invented).
    """

    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create_user(username='dentist5', password='pw', email='dentist5@example.com')
        self.tenant = Tenant.objects.create(name='Dental Co 5', owner=self.owner, is_active=True)
        TenantMembership.objects.create(tenant=self.tenant, user=self.owner, role='OWNER')
        self.business = Business.objects.create(
            tenant=self.tenant, name='Capture Test Dental', website_url='https://capturetest.example.com'
        )

        self.business.status = 'LIVE'
        self.business.save(update_fields=['status'])

    @patch('receptionist.tasks.send_priority_push_notification.delay')
    @patch('receptionist.chatbot._call_groq')
    @patch('receptionist.services.query_business_knowledge', return_value=[])
    def test_escalation_dispatches_lead_capture_task(self, mock_kb, mock_groq, mock_push_delay):
        with patch('receptionist.tasks.capture_lead_from_conversation.delay') as mock_capture_delay:
            response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/chat/', {
                'message': 'I need a plumber urgently, my name is Jane Doe, email jane@example.com',
            })
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(response.data['escalated'])
        mock_capture_delay.assert_called_once()

    @patch('receptionist.ai_providers.generate_chat_response')
    def test_capture_lead_task_extracts_and_saves_contact_info(self, mock_ai):
        # extract_lead_info routes through the background_extraction
        # workload (ai_providers.generate_chat_response), not Groq
        # directly - see chatbot.py.
        conversation = ChatConversation.objects.create(business=self.business, status='ESCALATED')
        conversation.messages.create(
            role='VISITOR', text="Hi, I'm Jane Doe, my email is jane@example.com, my pipe burst!", urgency='CRITICAL',
        )
        mock_ai.return_value = '{"name": "Jane Doe", "email": "jane@example.com", "phone": "", "notes": "Burst pipe, needs urgent repair."}'

        result = tasks.capture_lead_from_conversation(conversation.id, 'CRITICAL')
        self.assertTrue(result['captured'])

        lead = CapturedLead.objects.get(conversation=conversation)
        self.assertEqual(lead.name, 'Jane Doe')
        self.assertEqual(lead.email, 'jane@example.com')
        self.assertEqual(lead.urgency, 'CRITICAL')
        self.assertIn('urgent', lead.notes.lower())

    @patch('receptionist.ai_providers.generate_chat_response', return_value=None)
    def test_capture_lead_task_handles_groq_failure_gracefully(self, mock_ai):
        conversation = ChatConversation.objects.create(business=self.business, status='ESCALATED')
        conversation.messages.create(role='VISITOR', text='help', urgency='CRITICAL')

        result = tasks.capture_lead_from_conversation(conversation.id, 'CRITICAL')
        self.assertTrue(result['captured'])
        lead = CapturedLead.objects.get(conversation=conversation)
        self.assertEqual(lead.name, '')


class BotLifecycleTestCase(TestCase):
    """Spec section 5: "archive/destroy/retrain" bot lifecycle controls."""

    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create_user(username='dentist6', password='pw', email='dentist6@example.com')
        self.tenant = Tenant.objects.create(name='Dental Co 6', owner=self.owner, is_active=True)
        TenantMembership.objects.create(tenant=self.tenant, user=self.owner, role='OWNER')
        self.business = Business.objects.create(
            tenant=self.tenant, name='Lifecycle Test Dental', website_url='https://lifecycletest.example.com',
            status='READY',
        )
        self.client.force_authenticate(user=self.owner)

    def test_archive_pauses_bot(self):
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/archive/')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['status'], 'PAUSED')

    def test_paused_bot_refuses_chat(self):
        self.business.status = 'PAUSED'
        self.business.save()
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/chat/', {'message': 'hi'})
        self.assertEqual(response.status_code, 403)

    def test_reactivate_restores_bot(self):
        self.business.status = 'PAUSED'
        self.business.save()
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/reactivate/')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['status'], 'READY')

    def test_destroy_deletes_business(self):
        biz_id = self.business.id
        response = self.client.delete(f'/api/receptionist/businesses/{biz_id}/')
        self.assertEqual(response.status_code, 204)
        self.assertFalse(Business.objects.filter(id=biz_id).exists())

    def test_destroy_requires_ownership(self):
        other = User.objects.create_user(username='rando2', password='pw', email='rando2@example.com')
        self.client.force_authenticate(user=other)
        response = self.client.delete(f'/api/receptionist/businesses/{self.business.id}/')
        self.assertEqual(response.status_code, 404)
        self.assertTrue(Business.objects.filter(id=self.business.id).exists())


class LeadPipelineTestCase(TestCase):
    """Spec section 7.1: Lead Pipeline (CRM) Kanban - New -> Qualified -> Booked -> Won."""

    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create_user(username='dentist7', password='pw', email='dentist7@example.com')
        self.tenant = Tenant.objects.create(name='Dental Co 7', owner=self.owner, is_active=True)
        TenantMembership.objects.create(tenant=self.tenant, user=self.owner, role='OWNER')
        self.business = Business.objects.create(tenant=self.tenant, name='Pipeline Test Dental')
        self.conversation = ChatConversation.objects.create(business=self.business, status='ESCALATED')
        self.lead = CapturedLead.objects.create(
            business=self.business, conversation=self.conversation, name='Sam Smith', urgency='HIGH',
        )
        self.client.force_authenticate(user=self.owner)

    def test_list_leads(self):
        response = self.client.get(f'/api/receptionist/businesses/{self.business.id}/leads/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]['status'], 'NEW')

    def test_move_lead_to_booked_and_set_value(self):
        response = self.client.patch(f'/api/receptionist/businesses/{self.business.id}/leads/{self.lead.id}/', {
            'status': 'BOOKED', 'estimated_value': '450.00',
        }, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.status, 'BOOKED')
        self.assertEqual(str(self.lead.estimated_value), '450.00')

    def test_extracted_fields_are_not_editable(self):
        response = self.client.patch(f'/api/receptionist/businesses/{self.business.id}/leads/{self.lead.id}/', {
            'name': 'Someone Else',
        }, format='json')
        self.assertEqual(response.status_code, 200)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.name, 'Sam Smith')

    def test_export_leads_csv(self):
        self.lead.email = 'sam@example.com'
        self.lead.save(update_fields=['email'])
        response = self.client.get(f'/api/receptionist/businesses/{self.business.id}/leads/export/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'text/csv')
        self.assertIn('attachment', response['Content-Disposition'])
        body = response.content.decode()
        self.assertIn('Sam Smith', body)
        self.assertIn('sam@example.com', body)
        self.assertIn('High', body)

    def test_export_leads_csv_requires_business_access(self):
        outsider = User.objects.create_user(username='pipeline-outsider', password='pw')
        self.client.force_authenticate(outsider)
        response = self.client.get(f'/api/receptionist/businesses/{self.business.id}/leads/export/')
        self.assertEqual(response.status_code, 404)

    def test_export_conversations_csv(self):
        self.conversation.messages.create(role='VISITOR', text='Do you have any openings tomorrow?', urgency='MEDIUM')
        self.conversation.messages.create(role='ASSISTANT', text='Yes, we have a 2pm slot available.')
        response = self.client.get(f'/api/receptionist/businesses/{self.business.id}/conversations/export/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'text/csv')
        body = response.content.decode()
        self.assertIn('Do you have any openings tomorrow?', body)
        self.assertIn('Yes, we have a 2pm slot available.', body)
        self.assertIn(str(self.conversation.id), body)


class MultiBotTestCase(TestCase):
    """
    A business can have several named bots (e.g. Sales, Support) sharing
    one knowledge base - the widget lets a visitor pick a department, and
    each conversation remembers which bot it started with.
    """

    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create_user(username='dentist8', password='pw', email='dentist8@example.com')
        self.tenant = Tenant.objects.create(name='Dental Co 8', owner=self.owner, is_active=True)
        TenantMembership.objects.create(tenant=self.tenant, user=self.owner, role='OWNER')
        self.business = Business.objects.create(tenant=self.tenant, name='Multi Bot Dental')

        self.business.status = 'LIVE'
        self.business.save(update_fields=['status'])

    def test_bots_list_auto_provisions_default_when_empty(self):
        response = self.client.get(f'/api/receptionist/businesses/{self.business.id}/bots/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)
        self.assertTrue(response.data[0]['is_default'])
        self.assertEqual(response.data[0]['name'], 'Ava')

    def test_anonymous_can_list_but_not_create(self):
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/bots/', {'name': 'Sales'})
        self.assertEqual(response.status_code, 403)

    def test_owner_can_create_second_bot_not_default(self):
        self.client.force_authenticate(user=self.owner)
        first = self.client.get(f'/api/receptionist/businesses/{self.business.id}/bots/')
        self.assertEqual(len(first.data), 1)

        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/bots/', {
            'name': 'Sales', 'tone': 'PROFESSIONAL', 'greeting': 'Hi, sales team here!',
        })
        self.assertEqual(response.status_code, 201, response.data)
        self.assertFalse(response.data['is_default'])

        listing = self.client.get(f'/api/receptionist/businesses/{self.business.id}/bots/')
        self.assertEqual(len(listing.data), 2)

    def test_setting_new_default_unsets_old_one(self):
        self.client.force_authenticate(user=self.owner)
        default_bot = self.client.get(f'/api/receptionist/businesses/{self.business.id}/bots/').data[0]
        second = self.client.post(f'/api/receptionist/businesses/{self.business.id}/bots/', {'name': 'Support'}).data

        response = self.client.put(
            f'/api/receptionist/businesses/{self.business.id}/bots/{second["id"]}/', {'is_default': True}, format='json',
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(response.data['is_default'])

        listing = {b['id']: b for b in self.client.get(f'/api/receptionist/businesses/{self.business.id}/bots/').data}
        self.assertFalse(listing[default_bot['id']]['is_default'])
        self.assertTrue(listing[second['id']]['is_default'])

    def test_cannot_delete_last_remaining_bot(self):
        self.client.force_authenticate(user=self.owner)
        only_bot = self.client.get(f'/api/receptionist/businesses/{self.business.id}/bots/').data[0]
        response = self.client.delete(f'/api/receptionist/businesses/{self.business.id}/bots/{only_bot["id"]}/')
        self.assertEqual(response.status_code, 400)

    def test_deleting_default_bot_promotes_another(self):
        self.client.force_authenticate(user=self.owner)
        default_bot = self.client.get(f'/api/receptionist/businesses/{self.business.id}/bots/').data[0]
        second = self.client.post(f'/api/receptionist/businesses/{self.business.id}/bots/', {'name': 'Support'}).data

        response = self.client.delete(f'/api/receptionist/businesses/{self.business.id}/bots/{default_bot["id"]}/')
        self.assertEqual(response.status_code, 204)

        remaining = self.client.get(f'/api/receptionist/businesses/{self.business.id}/bots/').data
        self.assertEqual(len(remaining), 1)
        self.assertEqual(remaining[0]['id'], second['id'])
        self.assertTrue(remaining[0]['is_default'])

    @patch('receptionist.tasks.capture_lead_from_conversation.delay')
    @patch('receptionist.chatbot._call_groq')
    @patch('receptionist.services.query_business_knowledge', return_value=[])
    def test_chat_with_bot_id_ties_conversation_to_that_persona(self, mock_kb, mock_groq, mock_capture_delay):
        self.client.force_authenticate(user=self.owner)
        sales_bot = self.client.post(f'/api/receptionist/businesses/{self.business.id}/bots/', {
            'name': 'Sales', 'greeting': 'Hi from Sales!',
        }).data
        self.client.force_authenticate(user=None)

        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/chat/', {
            'message': 'How much does this cost?', 'bot_id': sales_bot['id'],
        })
        self.assertEqual(response.status_code, 200, response.data)
        conversation = ChatConversation.objects.get(id=response.data['conversation_id'])
        self.assertEqual(conversation.persona_id, sales_bot['id'])
        self.assertIn('Sales', conversation.persona.name)

    @patch('receptionist.tasks.capture_lead_from_conversation.delay')
    @patch('receptionist.chatbot._call_groq')
    @patch('receptionist.services.query_business_knowledge', return_value=[])
    def test_chat_without_bot_id_uses_default_persona(self, mock_kb, mock_groq, mock_capture_delay):
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/chat/', {'message': 'hi'})
        self.assertEqual(response.status_code, 200, response.data)
        conversation = ChatConversation.objects.get(id=response.data['conversation_id'])
        self.assertIsNotNone(conversation.persona)
        self.assertTrue(conversation.persona.is_default)


class MockWpResponse:
    """Stand-in for requests.Response, for mocking calls to a WordPress site."""

    def __init__(self, status_code=200, json_data=None, text=''):
        self.status_code = status_code
        self.ok = 200 <= status_code < 400
        self._json = json_data if json_data is not None else {}
        self.text = text or str(self._json)

    def json(self):
        return self._json

    def raise_for_status(self):
        if not self.ok:
            import requests
            raise requests.HTTPError(f'{self.status_code} error')


class SmartInstallTestCase(TestCase):
    """
    Every card on the Install tab has to actually work, not just look right:
    a real downloadable WordPress plugin, and a real Assisted Auto-Inject
    flow against WordPress's own REST API (mocked here for determinism -
    verified live against a real WordPress + MySQL Docker instance during
    development, including catching two real WP REST API quirks: pretty
    permalinks aren't guaranteed, and creating a widget with a "sidebar"
    doesn't reliably register it into that sidebar without a follow-up
    PATCH to the sidebar's own widget list).
    """

    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create_user(username='installowner', password='pw', email='installowner@example.com')
        self.tenant = Tenant.objects.create(name='Install Test Co', owner=self.owner, is_active=True)
        TenantMembership.objects.create(tenant=self.tenant, user=self.owner, role='OWNER')
        self.business = Business.objects.create(tenant=self.tenant, name='Install Test Biz', website_url='https://example-wp-site.test')
        self.wp_payload = {
            'site_url': 'http://example-wp-site.test',
            'username': 'admin',
            'app_password': 'abcd 1234 efgh 5678',
        }

    # ---- WordPress plugin download ----
    # One static, generic file now (no more per-business zip generation /
    # __LEADGENIUS_CONFIG__ templating) - pairing happens afterward via
    # wordpress-connect-start + exchange_connection, so this download needs
    # no auth or business context at all. See test_installations.py's
    # WordPressPluginDownloadTests for the dedicated coverage of that
    # endpoint; these two just confirm the Install page's snippet/copy still
    # points at a real, correctly-shaped plugin.

    def test_wordpress_plugin_download_is_public_and_needs_no_business(self):
        response = self.client.get('/api/receptionist/installations/wordpress-plugin/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/zip')
        self.assertIn('leadgenius-receptionist.zip', response['Content-Disposition'])

    def test_wordpress_plugin_download_returns_valid_zip_with_correct_snippet(self):
        import io
        import zipfile

        response = self.client.get('/api/receptionist/installations/wordpress-plugin/')
        self.assertEqual(response.status_code, 200)

        zf = zipfile.ZipFile(io.BytesIO(response.content))
        names = zf.namelist()
        self.assertEqual(names, ['leadgenius-receptionist/leadgenius-receptionist.php'])
        php = zf.read(names[0]).decode()
        self.assertIn('Plugin Name: LeadGenius AI Receptionist', php)
        self.assertIn('data-business-id=', php)
        self.assertIn("add_action('wp_footer'", php)
        self.assertIn('Connect to LeadGenius', php)

    # ---- Assisted Auto-Inject: test connection ----

    def test_wp_inject_test_requires_auth(self):
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/wp-inject/test/', self.wp_payload, format='json')
        self.assertEqual(response.status_code, 401)

    def test_wp_inject_test_rejects_non_owner(self):
        other_user = User.objects.create_user(username='notthisowner2', password='pw', email='notthisowner2@example.com')
        self.client.force_authenticate(user=other_user)
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/wp-inject/test/', self.wp_payload, format='json')
        self.assertEqual(response.status_code, 404)

    def test_wp_inject_test_validates_required_fields(self):
        self.client.force_authenticate(user=self.owner)
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/wp-inject/test/', {}, format='json')
        self.assertEqual(response.status_code, 400)

    @patch('receptionist.views.requests.get')
    def test_wp_inject_test_success_excludes_inactive_pseudo_sidebar(self, mock_get):
        mock_get.return_value = MockWpResponse(200, json_data=[
            {'id': 'wp_inactive_widgets', 'name': 'Inactive widgets'},
            {'id': 'sidebar-1', 'name': 'Footer'},
        ])
        self.client.force_authenticate(user=self.owner)
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/wp-inject/test/', self.wp_payload, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['sidebars'], [{'id': 'sidebar-1', 'name': 'Footer'}])
        # Uses the query-string rest_route form, not /wp-json/, since pretty
        # permalinks aren't guaranteed on every WordPress install.
        called_url = mock_get.call_args[0][0]
        self.assertIn('rest_route=/wp/v2/sidebars', called_url)

    @patch('receptionist.views.requests.get')
    def test_wp_inject_test_bad_credentials(self, mock_get):
        mock_get.return_value = MockWpResponse(401)
        self.client.force_authenticate(user=self.owner)
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/wp-inject/test/', self.wp_payload, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('credentials', response.data['error'].lower())

    @patch('receptionist.views.requests.get')
    def test_wp_inject_test_connection_error_is_handled_gracefully(self, mock_get):
        import requests
        mock_get.side_effect = requests.ConnectionError('refused')
        self.client.force_authenticate(user=self.owner)
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/wp-inject/test/', self.wp_payload, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('error', response.data)

    # ---- Assisted Auto-Inject: apply ----

    def test_wp_inject_apply_requires_sidebar_id(self):
        self.client.force_authenticate(user=self.owner)
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/wp-inject/apply/', self.wp_payload, format='json')
        self.assertEqual(response.status_code, 400)

    @patch('receptionist.views.requests.patch')
    @patch('receptionist.views.requests.get')
    @patch('receptionist.views.requests.post')
    def test_wp_inject_apply_success_assigns_widget_into_sidebar(self, mock_post, mock_get, mock_patch):
        # Reproduces the real WordPress behavior discovered during live
        # testing: creating the widget with "sidebar" set does NOT reliably
        # put it in sidebars_widgets, so the view must follow up with an
        # explicit PATCH to the sidebar's own widget list.
        mock_post.return_value = MockWpResponse(201, json_data={'id': 'custom_html-9', 'sidebar': 'sidebar-1'})
        mock_get.return_value = MockWpResponse(200, json_data={'id': 'sidebar-1', 'widgets': ['custom_html-1']})
        mock_patch.return_value = MockWpResponse(200, json_data={'id': 'sidebar-1', 'widgets': ['custom_html-1', 'custom_html-9']})

        self.client.force_authenticate(user=self.owner)
        payload = {**self.wp_payload, 'sidebar_id': 'sidebar-1'}
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/wp-inject/apply/', payload, format='json')

        self.assertEqual(response.status_code, 200, response.data)
        self.assertIn('live on your site', response.data['detail'])

        create_kwargs = mock_post.call_args[1]
        self.assertEqual(create_kwargs['json']['id_base'], 'custom_html')
        self.assertIn(f'data-business-id="{self.business.id}"', create_kwargs['json']['instance']['raw']['content'])

        patch_kwargs = mock_patch.call_args[1]
        self.assertEqual(patch_kwargs['json']['widgets'], ['custom_html-1', 'custom_html-9'])

    @patch('receptionist.views.requests.post')
    def test_wp_inject_apply_surfaces_widget_creation_failure(self, mock_post):
        mock_post.return_value = MockWpResponse(403, text='Sorry, you are not allowed to manage widgets on this site.')
        self.client.force_authenticate(user=self.owner)
        payload = {**self.wp_payload, 'sidebar_id': 'sidebar-1'}
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/wp-inject/apply/', payload, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('403', response.data['error'])
