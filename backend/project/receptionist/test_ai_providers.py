"""
Tests for the multi-provider AI routing layer (receptionist/ai_client.py's
generalized complete(), receptionist/ai_providers.py's workload router).

Scoped to the router/circuit-breaker behavior itself - the chat REQUEST
path's own correctness (transactions, escalation, no duplicate writes) is
already covered in receptionist/tests.py and test_concurrency.py and is
unaffected by which provider actually serves a given call.
"""
from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.test import TestCase, override_settings

from . import ai_client, ai_providers


def _resp(status=200, content='Hello!', code=None):
    r = MagicMock()
    r.status_code = status
    r.json.return_value = (
        {'choices': [{'message': {'content': content}, 'finish_reason': 'stop'}]}
        if status == 200 else {'error': {'code': code}}
    )
    return r


TEST_WORKLOADS = {
    'chat': [('groq', None), ('cerebras', 'llama-3.3-70b'), ('sambanova', 'openai/gpt-oss-120b')],
    'bg': [('gemini', 'gemini-2.5-flash'), ('sambanova', 'openai/gpt-oss-120b')],
}
TEST_KEYS = dict(GROQ_API_KEY='groq-key', CEREBRAS_API_KEY='cereb-key',
                  SAMBANOVA_API_KEY='samba-key', GEMINI_API_KEY='gem-key')


@override_settings(AI_WORKLOADS=TEST_WORKLOADS, **TEST_KEYS)
class ProviderRoutingTestCase(TestCase):
    def setUp(self):
        cache.clear()

    @patch('receptionist.ai_client._session')
    def test_primary_succeeds_no_fallback_called(self, session):
        session.return_value.post.return_value = _resp(content='Primary reply')
        result = ai_providers.generate_chat_response('chat', [{'role': 'user', 'content': 'hi'}], primary_model='fast-model')
        self.assertEqual(result, 'Primary reply')
        self.assertEqual(session.return_value.post.call_count, 1)
        called_url = session.return_value.post.call_args[0][0]
        self.assertIn('groq', called_url)

    @patch('receptionist.ai_client._session')
    def test_primary_timeout_secondary_succeeds(self, session):
        import requests
        session.return_value.post.side_effect = [requests.Timeout(), _resp(content='Secondary reply')]
        result = ai_providers.generate_chat_response('chat', [{'role': 'user', 'content': 'hi'}], primary_model='fast-model')
        self.assertEqual(result, 'Secondary reply')
        self.assertEqual(session.return_value.post.call_count, 2)
        second_url = session.return_value.post.call_args_list[1][0][0]
        self.assertIn('cerebras', second_url)

    @patch('receptionist.ai_client._session')
    def test_primary_rate_limited_falls_back(self, session):
        session.return_value.post.side_effect = [_resp(status=429), _resp(content='From Cerebras')]
        result = ai_providers.generate_chat_response('chat', [{'role': 'user', 'content': 'hi'}], primary_model='fast-model')
        self.assertEqual(result, 'From Cerebras')

    @patch('receptionist.ai_client._session')
    def test_primary_500_falls_back(self, session):
        session.return_value.post.side_effect = [_resp(status=500), _resp(content='From Cerebras')]
        result = ai_providers.generate_chat_response('chat', [{'role': 'user', 'content': 'hi'}], primary_model='fast-model')
        self.assertEqual(result, 'From Cerebras')

    @patch('receptionist.ai_client._session')
    def test_primary_auth_failure_moves_on_without_retrying_itself(self, session):
        # 401 on groq, then cerebras succeeds - exactly one call to each,
        # never a second attempt against the already-failed provider in
        # the same request (no uncontrolled retry chain).
        session.return_value.post.side_effect = [_resp(status=401), _resp(content='From Cerebras')]
        result = ai_providers.generate_chat_response('chat', [{'role': 'user', 'content': 'hi'}], primary_model='fast-model')
        self.assertEqual(result, 'From Cerebras')
        self.assertEqual(session.return_value.post.call_count, 2)

    @patch('receptionist.ai_client._session')
    def test_primary_and_secondary_fail_tertiary_succeeds(self, session):
        session.return_value.post.side_effect = [_resp(status=500), _resp(status=503), _resp(content='From SambaNova')]
        result = ai_providers.generate_chat_response('chat', [{'role': 'user', 'content': 'hi'}], primary_model='fast-model')
        self.assertEqual(result, 'From SambaNova')
        self.assertEqual(session.return_value.post.call_count, 3)

    @patch('receptionist.ai_client._session')
    def test_all_providers_fail_returns_none_not_an_exception(self, session):
        session.return_value.post.side_effect = [_resp(status=500), _resp(status=500), _resp(status=500)]
        result = ai_providers.generate_chat_response('chat', [{'role': 'user', 'content': 'hi'}], primary_model='fast-model')
        self.assertIsNone(result)
        # Never more than the chain's own length, even on total failure.
        self.assertEqual(session.return_value.post.call_count, 3)

    @patch('receptionist.ai_client._session')
    def test_max_attempts_hard_ceiling_independent_of_chain_length(self, session):
        long_chain = {'chat': [('groq', 'm'), ('cerebras', 'm'), ('sambanova', 'm'),
                                ('gemini', 'm'), ('groq', 'm2')]}
        session.return_value.post.return_value = _resp(status=500)
        with override_settings(AI_WORKLOADS=long_chain):
            ai_providers.generate_chat_response('chat', [{'role': 'user', 'content': 'hi'}])
        self.assertEqual(session.return_value.post.call_count, ai_providers.MAX_ATTEMPTS_PER_REQUEST)

    @patch('receptionist.ai_client._session')
    def test_circuit_breaker_opens_then_skips_then_recovers(self, session):
        # First call: Groq reports the model itself is gone - opens that
        # provider/model's circuit for future calls.
        session.return_value.post.return_value = _resp(status=404, code='model_not_found')
        ai_client.complete('retired-model', [], provider='cerebras')
        self.assertEqual(ai_client.status()['status'], 'model_unavailable')

        # Next call for the SAME provider/model: skipped without any HTTP
        # call at all (cache hit), not retried.
        session.return_value.post.reset_mock()
        session.return_value.post.side_effect = AssertionError('should not be called - circuit should be open')
        result = ai_client.complete('retired-model', [], provider='cerebras')
        self.assertIsNone(result)
        session.return_value.post.assert_not_called()

        # After the cooldown, the circuit resets and the provider is
        # eligible again.
        cache.clear()
        session.return_value.post.side_effect = None
        session.return_value.post.return_value = _resp(content='Recovered')
        result = ai_client.complete('retired-model', [], provider='cerebras')
        self.assertEqual(result, 'Recovered')

    @patch('receptionist.ai_client._session')
    def test_optional_provider_missing_app_continues_with_available_ones(self, session):
        session.return_value.post.return_value = _resp(content='Still works')
        with override_settings(CEREBRAS_API_KEY=None):
            # groq step still has a key configured even though cerebras
            # (the chain's secondary) does not - the whole workload isn't
            # disabled just because one optional provider is unconfigured.
            result = ai_providers.generate_chat_response('chat', [{'role': 'user', 'content': 'hi'}], primary_model='fast-model')
        self.assertEqual(result, 'Still works')

    @patch('receptionist.ai_client._session')
    def test_missing_primary_key_skips_straight_to_next_configured_provider(self, session):
        session.return_value.post.return_value = _resp(content='From Cerebras')
        with override_settings(GROQ_API_KEY=None):
            result = ai_providers.generate_chat_response('chat', [{'role': 'user', 'content': 'hi'}], primary_model='fast-model')
        self.assertEqual(result, 'From Cerebras')
        self.assertEqual(session.return_value.post.call_count, 1)

    @patch('receptionist.ai_client._session')
    def test_no_configured_providers_at_all_returns_none_cleanly(self, session):
        with override_settings(GROQ_API_KEY=None, CEREBRAS_API_KEY=None, SAMBANOVA_API_KEY=None, GEMINI_API_KEY=None):
            result = ai_providers.generate_chat_response('chat', [{'role': 'user', 'content': 'hi'}], primary_model='fast-model')
        self.assertIsNone(result)
        session.return_value.post.assert_not_called()

    @patch('receptionist.ai_client._session')
    def test_background_workload_uses_its_own_configured_chain(self, session):
        """Different workloads route independently - background work never
        silently reuses the real-time chat chain or vice versa."""
        session.return_value.post.return_value = _resp(content='bg reply')
        ai_providers.generate_chat_response('bg', [{'role': 'user', 'content': 'extract this'}], max_tokens=50)
        called_url = session.return_value.post.call_args[0][0]
        self.assertIn('generativelanguage.googleapis.com', called_url)

    @patch('receptionist.ai_client._session')
    def test_unconfigured_workload_name_returns_none_without_error(self, session):
        result = ai_providers.generate_chat_response('nonexistent_workload', [{'role': 'user', 'content': 'hi'}])
        self.assertIsNone(result)
        session.return_value.post.assert_not_called()

    @patch('receptionist.ai_client._session')
    def test_circuit_breaker_keys_are_distinct_per_provider_not_shared(self, session):
        """A circuit opening for one provider must not affect a different
        provider's availability for the same model id - two independent
        services, not one shared flag."""
        session.return_value.post.return_value = _resp(status=404, code='model_not_found')
        ai_client.complete('shared-model-name', [], provider='cerebras')
        session.return_value.post.reset_mock()
        session.return_value.post.return_value = _resp(content='sambanova still fine')
        result = ai_client.complete('shared-model-name', [], provider='sambanova')
        self.assertEqual(result, 'sambanova still fine')
        session.return_value.post.assert_called_once()
