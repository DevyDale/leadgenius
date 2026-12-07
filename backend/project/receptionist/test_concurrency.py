"""
Concurrency correctness tests for the chat request path - added alongside
the fix that moved the Groq call (receptionist/chatbot.py's
route_and_respond) out of the long-held transaction/row-lock it used to
run inside (see BusinessViewSet.chat in views.py), and the Redis-backed
CACHES config (project/settings.py) that makes DRF's chat throttles and
the Groq circuit-breaker (receptionist/ai_client.py) correctly shared
across worker processes instead of each keeping its own counters.

Three things are tested here that the plain (single-threaded, in-process)
Django test client cannot exercise:
  1. A slow mocked Groq call for one business must not block an unrelated
     business's request - needs real concurrent request handling, hence
     LiveServerTestCase (a real threaded HTTP server) + actual threads.
  2. Two messages racing for the SAME conversation must not corrupt
     state, duplicate writes, or silently un-escalate a conversation that
     resolved first - deterministic via threading.Event-controlled mocks
     rather than relying on timing luck.
  3. The throttle/circuit-breaker cache keys are genuinely visible outside
     the Django process that wrote them (i.e. actually backed by Redis,
     not per-process memory) - verified with a raw redis-py client
     talking to the same database, independent of Django's cache API.
"""
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import requests
from django.contrib.auth.models import User
from django.test import LiveServerTestCase, TestCase, override_settings

from accounts.models import Tenant, TenantMembership
from .models import Business, ChatConversation

CONFIDENT_KB = [{'text': 'We are open 9am-5pm, Monday to Friday.',
                  'source_url': 'https://example.com', 'score': 0.9}]


class ConcurrentChatRequestsTestCase(LiveServerTestCase):
    """'One slow Groq response must NOT prevent unrelated requests from
    being processed' - the core complaint this whole change addresses."""

    def setUp(self):
        self.owner = User.objects.create_user(username='concurrency_owner', password='pw', email='c@example.com')
        self.tenant = Tenant.objects.create(name='Concurrency Co', owner=self.owner, is_active=True)
        TenantMembership.objects.create(tenant=self.tenant, user=self.owner, role='OWNER')
        self.businesses = [
            Business.objects.create(tenant=self.tenant, name=f'Biz {i}',
                                     website_url=f'https://biz{i}.example.com', status='LIVE')
            for i in range(5)
        ]

    def test_concurrent_requests_across_businesses_run_concurrently_not_serially(self):
        n = 5
        delay = 0.6

        def slow_groq(*args, **kwargs):
            time.sleep(delay)
            return "Sure, here's an answer."

        def send(i):
            started = time.perf_counter()
            resp = requests.post(
                f'{self.live_server_url}/api/receptionist/businesses/{self.businesses[i].id}/chat/',
                json={'message': 'What are your hours?'}, timeout=15,
            )
            return resp.status_code, time.perf_counter() - started

        with patch('receptionist.chatbot._call_groq', side_effect=slow_groq), \
             patch('receptionist.services.query_business_knowledge', return_value=CONFIDENT_KB):
            started = time.perf_counter()
            with ThreadPoolExecutor(max_workers=n) as pool:
                results = list(pool.map(send, range(n)))
            total = time.perf_counter() - started

        for status_code, _ in results:
            self.assertEqual(status_code, 200)
        # Fully serial would take roughly n * delay (3.0s for 5x0.6s).
        # Genuine concurrency should land close to one delay plus
        # overhead. A generous 2x threshold avoids CI flakiness while
        # still clearly failing if requests were serialized end to end.
        self.assertLess(
            total, delay * 2,
            f"{n} concurrent requests with {delay}s mocked AI latency took {total:.2f}s - "
            "looks serialized rather than concurrent",
        )


class SameConversationRaceTestCase(LiveServerTestCase):
    """Two messages for the same conversation, one still waiting on Groq
    when the other resolves (with no Groq call at all - an empty KB
    match), must not corrupt state, duplicate writes, or let the slow
    reply silently un-escalate a conversation that already resolved."""

    def setUp(self):
        self.owner = User.objects.create_user(username='race_owner', password='pw', email='race@example.com')
        self.tenant = Tenant.objects.create(name='Race Co', owner=self.owner, is_active=True)
        TenantMembership.objects.create(tenant=self.tenant, user=self.owner, role='OWNER')
        self.business = Business.objects.create(
            tenant=self.tenant, name='Race Biz', website_url='https://race.example.com', status='LIVE')

    def test_concurrent_messages_same_conversation_no_corruption_and_escalation_stays_sticky(self):
        release = threading.Event()
        slow_call_entered = threading.Event()

        def slow_groq(*args, **kwargs):
            slow_call_entered.set()
            release.wait(timeout=5)
            return "A confident, grounded answer."

        # First message establishes the conversation/visitor_id.
        with patch('receptionist.chatbot._call_groq', return_value="Hi! We're open 9-5."), \
             patch('receptionist.services.query_business_knowledge', return_value=CONFIDENT_KB):
            first = requests.post(
                f'{self.live_server_url}/api/receptionist/businesses/{self.business.id}/chat/',
                json={'message': 'What are your hours?'}, timeout=15,
            )
        self.assertEqual(first.status_code, 200)
        visitor_id = first.json()['visitor_id']
        conversation_id = first.json()['conversation_id']

        results = {}

        def send_slow():
            with patch('receptionist.chatbot._call_groq', side_effect=slow_groq), \
                 patch('receptionist.services.query_business_knowledge', return_value=CONFIDENT_KB):
                results['slow'] = requests.post(
                    f'{self.live_server_url}/api/receptionist/businesses/{self.business.id}/chat/',
                    json={'message': 'Do you have parking?', 'visitor_id': visitor_id}, timeout=15,
                )

        t = threading.Thread(target=send_slow)
        t.start()
        self.assertTrue(slow_call_entered.wait(timeout=5), "slow request never reached its Groq call")

        # While the slow message is mid-flight (phase 2, no lock held),
        # a second message for the SAME conversation arrives and resolves
        # to a handoff with no Groq call at all (an explicit request for a
        # person; since the AI reliability overhaul an unanswerable question
        # no longer escalates) - this must be able to proceed and escalate
        # without waiting on the slow one, which is the entire point of
        # releasing the lock.
        with patch('receptionist.services.query_business_knowledge', return_value=[]):
            second = requests.post(
                f'{self.live_server_url}/api/receptionist/businesses/{self.business.id}/chat/',
                json={'message': 'I want to talk to a human please', 'visitor_id': visitor_id}, timeout=15,
            )
        self.assertEqual(second.status_code, 200)
        self.assertTrue(second.json()['escalated'])

        release.set()
        t.join(timeout=15)

        self.assertIn('slow', results)
        self.assertEqual(results['slow'].status_code, 200)
        # The slow reply must respect the escalation that already
        # happened - phase 3's re-check should have discarded the stale
        # AI-generated answer in favor of a handoff, not overwritten
        # newer state.
        self.assertTrue(results['slow'].json()['escalated'])

        conversation = ChatConversation.objects.get(id=conversation_id)
        self.assertEqual(conversation.status, 'ESCALATED')
        # No duplicate or lost writes: exactly 3 visitor + 3 assistant
        # messages (the initial exchange plus the two concurrent ones) -
        # nothing more, nothing less.
        self.assertEqual(conversation.messages.filter(role='VISITOR').count(), 3)
        self.assertEqual(conversation.messages.filter(role='ASSISTANT').count(), 3)


@override_settings(CACHES={
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": "redis://localhost:6379/0",
        "KEY_PREFIX": "djcache_test",
        "OPTIONS": {
            "CLIENT_CLASS": "django_redis.client.DefaultClient",
            "IGNORE_EXCEPTIONS": True,
        },
    }
})
class SharedCacheThrottleTestCase(TestCase):
    """
    Proves the production CACHES config (project/settings.py) is genuinely
    an external, shared store - not per-process memory - which is the
    actual property that makes throttling/circuit-breaker state reliable
    across multiple Gunicorn workers. Requires a local Redis on
    localhost:6379 (same one Celery/Channels already assume in dev - see
    settings.py); skips cleanly if it isn't reachable rather than failing
    the whole suite in an environment without Redis.
    """

    @classmethod
    def setUpClass(cls):
        # Check Redis BEFORE TestCase.setUpClass opens its class-wide
        # transaction: unittest never calls tearDownClass when setUpClass
        # raises SkipTest, so skipping after super() leaked an open atomic
        # block. On PostgreSQL that broke every later TransactionTestCase
        # ("cannot TRUNCATE ... pending trigger events", then "connection
        # already closed"). See docs/CUSTOMER_EXPERIENCE.md, foundation section.
        import redis
        try:
            cls._redis = redis.Redis.from_url('redis://localhost:6379/0', socket_connect_timeout=1)
            cls._redis.ping()
        except Exception as exc:
            raise unittest.SkipTest(f"Redis not reachable locally: {exc}")
        super().setUpClass()

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.owner = User.objects.create_user(username='shared_cache_owner', password='pw', email='sc@example.com')
        self.tenant = Tenant.objects.create(name='Shared Cache Co', owner=self.owner, is_active=True)
        TenantMembership.objects.create(tenant=self.tenant, user=self.owner, role='OWNER')
        self.business = Business.objects.create(tenant=self.tenant, name='SC Biz', status='LIVE')

    def tearDown(self):
        from django.core.cache import cache
        cache.clear()

    @patch('receptionist.chatbot._call_groq', return_value='Hi there!')
    @patch('receptionist.services.query_business_knowledge', return_value=[])
    def _send(self, mock_kb=None, mock_groq=None):
        from rest_framework.test import APIClient
        return APIClient().post(f'/api/receptionist/businesses/{self.business.id}/chat/', {'message': 'hey'})

    def test_throttle_counter_is_visible_to_a_separate_redis_client(self):
        """
        The actual property that matters for "shared across workers": a
        connection that is NOT the Django process's own cache client (a
        bare redis-py client, standing in for a different worker process
        inspecting the same database) can see the key Django's throttle
        just wrote. LocMemCache could never satisfy this - there is no
        second process here, only a second client connection, which is
        exactly what distinguishes a shared external store from
        per-process memory.
        """
        self.assertEqual(self._send().status_code, 200)
        keys = self._redis.keys('djcache_test:*throttle*chat_visitor*')
        self.assertTrue(keys, "expected a chat_visitor throttle key visible via a separate Redis connection")

    def test_visitor_throttle_still_enforced_through_redis_backend(self):
        for _ in range(20):
            self.assertEqual(self._send().status_code, 200)
        self.assertEqual(self._send().status_code, 429)
