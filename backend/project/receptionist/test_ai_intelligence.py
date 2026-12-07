"""
Milestone 3 (AI provider & intelligence layer) tests: provider adapters,
error classification, model registry and pricing, task-based selection,
provider approval (business and tenant level), controlled fallback,
circuit breaking, deadlines, usage and cost accounting, the settings and
usage API, permissions, tenant isolation and credential secrecy.

No real provider is called: every HTTP request goes to a mocked session.
"""
import json
import uuid
from decimal import Decimal
from unittest.mock import MagicMock, patch

import requests
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from accounts.models import Tenant, TenantMembership
from . import ai_client, ai_policy, ai_providers, ai_registry, ai_usage, chatbot
from .knowledge.confidence import Assessment
from .models import AIProviderApproval, AISettingsChange, AITaskPreference, AIUsageRecord, Business

User = get_user_model()

KEYS = dict(GROQ_API_KEY='gsk-test-groq-secret', CEREBRAS_API_KEY='csk-test-cerebras-secret',
            SAMBANOVA_API_KEY='ssk-test-samba-secret', GEMINI_API_KEY='gem-test-secret',
            OPENAI_API_KEY='', ANTHROPIC_API_KEY='')
CHAINS = {
    'receptionist_chat': [('groq', None), ('groq', 'openai/gpt-oss-120b'), ('cerebras', 'gpt-oss-120b'),
                          ('sambanova', 'gpt-oss-120b')],
    'background_extraction': [('gemini', 'gemini-2.5-flash'), ('sambanova', 'gpt-oss-120b')],
    'background_generation': [('gemini', 'gemini-2.5-flash'), ('sambanova', 'gpt-oss-120b')],
}
MESSAGES = [{'role': 'system', 'content': 'Be brief.'}, {'role': 'user', 'content': 'When do you open?'}]


def ok(content='We open at 9am.', usage=(1000, 500)):
    response = MagicMock(status_code=200, headers={})
    body = {'choices': [{'message': {'content': content}, 'finish_reason': 'stop'}]}
    if usage:
        body['usage'] = {'prompt_tokens': usage[0], 'completion_tokens': usage[1], 'total_tokens': sum(usage)}
    response.json.return_value = body
    return response


def fail(status, code=None, headers=None):
    response = MagicMock(status_code=status, headers=headers or {})
    response.json.return_value = {'error': {'code': code}}
    return response


def anthropic_ok(text='Hello from Claude', usage=(40, 12), stop='end_turn'):
    response = MagicMock(status_code=200, headers={})
    response.json.return_value = {'content': [{'type': 'text', 'text': text}], 'stop_reason': stop,
                                  'usage': {'input_tokens': usage[0], 'output_tokens': usage[1]}}
    return response


def urls(session):
    return [c.args[0] for c in session.return_value.post.call_args_list]


def models_called(session):
    return [c.kwargs['json']['model'] for c in session.return_value.post.call_args_list]


@override_settings(AI_WORKLOADS=CHAINS, AI_USAGE_RECORDING='sync', AI_OPENAI_MODEL='', AI_ANTHROPIC_MODEL='claude-test-model',
                   AI_DEFAULT_APPROVED_PROVIDERS=['groq', 'cerebras', 'sambanova', 'gemini'],
                   RECEPTIONIST_FAST_MODEL='openai/gpt-oss-20b', RECEPTIONIST_COMPLEX_MODEL='openai/gpt-oss-120b',
                   AI_MODEL_PRICING_JSON='', AI_EXTRA_MODELS_JSON='', **KEYS)
class AITestCase(TestCase):
    def setUp(self):
        cache.clear()
        ai_client.reset_status()
        self.owner = User.objects.create_user(username='owner', password='x')
        self.tenant = Tenant.objects.create(name='Bakery Group', owner=self.owner, is_active=True)
        self.business = Business.objects.create(tenant=self.tenant, name='Bakery')
        sleeper = patch('receptionist.ai_providers._sleep')
        self.sleep = sleeper.start()
        self.addCleanup(sleeper.stop)

    def approve(self, provider, approved=True, business=None):
        AIProviderApproval.objects.update_or_create(business=business or self.business, provider=provider,
                                                    defaults={'approved': approved})
        ai_policy.invalidate((business or self.business).pk)


# ── Provider architecture ─────────────────────────────────────────────────

@patch('receptionist.ai_client._session')
class ProviderAdapterTests(AITestCase):

    def test_groq_still_answers_with_the_existing_request_shape(self, session):
        session.return_value.post.return_value = ok()
        text = ai_providers.generate_chat_response('simple_question', MESSAGES, 300, business=self.business)
        self.assertEqual(text, 'We open at 9am.')
        call = session.return_value.post.call_args
        self.assertEqual(call.args[0], 'https://api.groq.com/openai/v1/chat/completions')
        self.assertEqual(call.kwargs['headers'], {'Authorization': 'Bearer gsk-test-groq-secret'})
        self.assertEqual(call.kwargs['json']['model'], 'openai/gpt-oss-20b')
        self.assertEqual(call.kwargs['json']['reasoning_effort'], 'low')
        self.assertNotIn('response_format', call.kwargs['json'])
        self.assertEqual(ai_client.status()['usage'], {'input_tokens': 1000, 'output_tokens': 500, 'total_tokens': 1500})

    @override_settings(ANTHROPIC_API_KEY='sk-ant-test-secret')
    def test_anthropic_adapter_uses_the_messages_api_once_approved(self, session):
        self.approve('anthropic')
        self.approve('groq', False)
        self.approve('cerebras', False)
        self.approve('sambanova', False)
        session.return_value.post.return_value = anthropic_ok()
        text = ai_providers.generate_chat_response('simple_question', MESSAGES + [
            {'role': 'assistant', 'content': 'Hi'}, {'role': 'user', 'content': 'And Sunday?'}], 300,
            business=self.business)
        self.assertEqual(text, 'Hello from Claude')
        call = session.return_value.post.call_args
        self.assertEqual(call.args[0], 'https://api.anthropic.com/v1/messages')
        self.assertEqual(call.kwargs['headers']['x-api-key'], 'sk-ant-test-secret')
        self.assertEqual(call.kwargs['headers']['anthropic-version'], ai_client.ANTHROPIC_VERSION)
        body = call.kwargs['json']
        self.assertEqual(body['model'], 'claude-test-model')
        self.assertEqual(body['system'], 'Be brief.')
        self.assertEqual([m['role'] for m in body['messages']], ['user', 'assistant', 'user'])
        record = AIUsageRecord.objects.get()
        self.assertEqual((record.provider, record.input_tokens, record.output_tokens), ('anthropic', 40, 12))
        self.assertEqual(record.cost_status, 'pricing_unknown')

    @override_settings(ANTHROPIC_API_KEY='sk-ant-test-secret')
    def test_anthropic_truncated_and_error_responses_are_classified(self, session):
        session.return_value.post.return_value = anthropic_ok(stop='max_tokens')
        self.assertIsNone(ai_client.complete('claude-test-model', MESSAGES, provider='anthropic'))
        self.assertEqual(ai_client.status()['error_class'], 'invalid_response')
        session.return_value.post.return_value = fail(529)
        self.assertIsNone(ai_client.complete('claude-test-model', MESSAGES, provider='anthropic'))
        self.assertEqual(ai_client.status()['error_class'], 'outage')
        response = MagicMock(status_code=404, headers={})
        response.json.return_value = {'type': 'error', 'error': {'type': 'not_found_error'}}
        session.return_value.post.return_value = response
        self.assertIsNone(ai_client.complete('claude-gone', MESSAGES, provider='anthropic'))
        self.assertEqual(ai_client.status()['status'], 'model_unavailable')

    @override_settings(OPENAI_API_KEY='sk-openai-test-secret', AI_OPENAI_MODEL='openai-test-model')
    def test_openai_adapter_is_openai_compatible_and_needs_a_model_id(self, session):
        self.assertTrue(ai_policy.provider_configured('openai'))
        session.return_value.post.return_value = ok('From OpenAI')
        self.assertEqual(ai_client.complete('openai-test-model', MESSAGES, provider='openai'), 'From OpenAI')
        self.assertEqual(session.return_value.post.call_args.args[0], 'https://api.openai.com/v1/chat/completions')
        with override_settings(AI_OPENAI_MODEL=''):
            self.assertFalse(ai_policy.provider_configured('openai'))

    def test_every_failure_is_classified(self, session):
        cases = [(fail(401), 'authentication'), (fail(403), 'authentication'), (fail(402), 'account'), (fail(429), 'rate_limit'),
                 (fail(500), 'outage'), (fail(503), 'outage'), (fail(400, 'invalid_request'), 'configuration'),
                 (fail(422), 'configuration'), (fail(404, 'model_not_found'), 'model_unavailable'),
                 (ok(''), 'invalid_response')]
        for response, expected in cases:
            cache.clear()
            session.return_value.post.side_effect = None
            session.return_value.post.return_value = response
            ai_client.complete('m', MESSAGES, provider='cerebras')
            self.assertEqual(ai_client.status()['error_class'], expected, response.status_code)
        for exc, expected in [(requests.Timeout(), 'timeout'), (requests.ConnectionError(), 'outage')]:
            session.return_value.post.side_effect = exc
            ai_client.complete('m', MESSAGES, provider='cerebras')
            self.assertEqual(ai_client.status()['error_class'], expected)

    def test_groq_only_parameters_are_not_sent_to_other_providers(self, session):
        session.return_value.post.return_value = ok()
        ai_client.complete('gpt-oss-120b', MESSAGES, provider='cerebras')
        body = session.return_value.post.call_args.kwargs['json']
        self.assertNotIn('include_reasoning', body)
        self.assertEqual(body['reasoning_effort'], 'low')
        ai_client.complete('openai/gpt-oss-20b', MESSAGES, provider='groq')
        self.assertIs(session.return_value.post.call_args.kwargs['json']['include_reasoning'], False)

    def test_retry_after_is_read_from_rate_limits(self, session):
        session.return_value.post.return_value = fail(429, headers={'retry-after': '12'})
        ai_client.complete('m', MESSAGES, provider='cerebras')
        self.assertEqual(ai_client.status()['retry_after'], 12.0)

    def test_json_mode_is_only_requested_from_models_that_document_it(self, session):
        session.return_value.post.return_value = ok('{"name": "Ann"}')
        AITaskPreference.objects.create(business=self.business, task='extraction', provider='sambanova',
                                        model='gpt-oss-120b')
        ai_policy.invalidate(self.business.pk)
        ai_providers.generate_chat_response('extraction', MESSAGES, business=self.business, json_output=True)
        self.assertNotIn('response_format', session.return_value.post.call_args.kwargs['json'])  # unverified
        AITaskPreference.objects.filter(business=self.business).update(provider='groq', model='openai/gpt-oss-20b')
        ai_policy.invalidate(self.business.pk)
        ai_providers.generate_chat_response('extraction', MESSAGES, business=self.business, json_output=True)
        self.assertEqual(session.return_value.post.call_args.kwargs['json']['response_format'], {'type': 'json_object'})

    def test_structured_output_is_validated_against_the_schema(self, session):
        session.return_value.post.return_value = ok(
            '```json\n{"name": " Ann ", "phone": 256700000000, "preferred_contact_method": "CARRIER PIGEON", '
            '"extra": "dropped"}\n```')
        data = ai_providers.generate_structured('extraction', MESSAGES, chatbot.LEAD_EXTRACTION_SCHEMA,
                                                business=self.business)
        self.assertEqual(data['name'], 'Ann')
        self.assertEqual(data['phone'], '256700000000')
        self.assertEqual(data['preferred_contact_method'], '')
        self.assertNotIn('extra', data)
        session.return_value.post.return_value = ok('I could not find any details.')
        self.assertIsNone(ai_providers.generate_structured('extraction', MESSAGES, chatbot.LEAD_EXTRACTION_SCHEMA))

    def test_unsupported_capability_excludes_the_model(self, session):
        profile = ai_registry.TaskProfile('tool_task', 'Tools', '', 'receptionist_chat', 'RECEPTIONIST_FAST_MODEL',
                                          requires=('tool_calling',))
        with patch.dict(ai_registry.TASK_PROFILES, {'tool_task': profile}):
            candidates, excluded = ai_policy.plan('tool_task', business=self.business)
        self.assertEqual([c.model for c in candidates], ['openai/gpt-oss-20b', 'openai/gpt-oss-120b'])
        self.assertIn(('cerebras', 'gpt-oss-120b', 'unsupported_capability'), excluded)


# ── Registry and pricing ─────────────────────────────────────────────────

class RegistryTests(AITestCase):
    def test_registered_models_carry_verified_facts_and_pricing_versions(self):
        groq = ai_registry.model_info('groq', 'openai/gpt-oss-20b')
        self.assertEqual((groq.context_window, groq.max_output_tokens), (131072, 65536))
        self.assertEqual(groq.pricing.input_per_million, Decimal('0.17'))
        self.assertEqual(groq.pricing.version, 'groq-docs-2026-12-03')
        self.assertIn(groq.pricing.version, ai_registry.PRICING_SOURCES)
        self.assertIsNone(ai_registry.model_info('cerebras', 'gpt-oss-120b').pricing)
        self.assertIsNone(ai_registry.model_info('cerebras', 'gpt-oss-120b').json_mode)

    def test_cost_uses_registry_pricing_and_never_estimates_unknowns(self):
        groq = ai_registry.model_info('groq', 'openai/gpt-oss-20b')
        cost, currency, version, state = ai_registry.estimate_cost(groq, 1000, 500)
        self.assertEqual((cost, currency, state), (Decimal('0.00035000'), 'USD', 'calculated'))
        self.assertEqual(ai_registry.estimate_cost(groq, None, None)[3], 'usage_unavailable')
        cerebras = ai_registry.model_info('cerebras', 'gpt-oss-120b')
        self.assertEqual(ai_registry.estimate_cost(cerebras, 10, 10)[0::3], (None, 'pricing_unknown'))
        unknown = ai_registry.model_info('cerebras', 'llama-something')
        self.assertFalse(unknown.registered)
        self.assertIsNone(unknown.pricing)

    def test_pricing_and_models_can_be_changed_by_configuration(self):
        override = json.dumps({'cerebras:gpt-oss-120b': {'input': '0.25', 'output': '0.69', 'version': 'contract-2027'}})
        extra = json.dumps([{'provider': 'groq', 'model': 'new-model', 'name': 'New', 'json_mode': True}])
        with override_settings(AI_MODEL_PRICING_JSON=override, AI_EXTRA_MODELS_JSON=extra):
            self.assertEqual(ai_registry.model_info('cerebras', 'gpt-oss-120b').pricing.version, 'contract-2027')
            self.assertTrue(ai_registry.model_info('groq', 'new-model').registered)
        with override_settings(AI_MODEL_PRICING_JSON='{not json'):
            self.assertIsNone(ai_registry.model_info('cerebras', 'gpt-oss-120b').pricing)


# ── Model selection ──────────────────────────────────────────────────────

class SelectionTests(AITestCase):
    def test_question_complexity_is_deterministic(self):
        high = Assessment(level='HIGH', score=0.9)
        self.assertEqual(ai_policy.chat_task('When do you open?', high), 'simple_question')
        self.assertEqual(ai_policy.chat_task('When do you open?', Assessment(level='MODERATE', score=0.5)),
                         'knowledge_answer')
        self.assertEqual(ai_policy.chat_task('Which is better, the sourdough or the rye?', high), 'complex_question')
        self.assertEqual(ai_policy.chat_task('Do you deliver? And what does it cost?', high), 'complex_question')

    def test_default_models_per_task(self):
        first = lambda task: ai_policy.plan(task, business=self.business)[0][0]
        self.assertEqual((first('simple_question').provider, first('simple_question').model), ('groq', 'openai/gpt-oss-20b'))
        self.assertEqual(first('complex_question').model, 'openai/gpt-oss-120b')
        self.assertEqual(first('extraction').provider, 'gemini')
        # complex: the 120B primary is not repeated as its own fallback
        models = [(c.provider, c.model) for c in ai_policy.plan('complex_question', business=self.business)[0]]
        self.assertEqual(len(models), len(set(models)))

    def test_unapproved_and_unconfigured_providers_are_excluded(self):
        self.approve('cerebras', False)
        with override_settings(SAMBANOVA_API_KEY=''):
            candidates, excluded = ai_policy.plan('simple_question', business=self.business)
        self.assertEqual({c.provider for c in candidates}, {'groq'})
        self.assertIn(('cerebras', 'gpt-oss-120b', 'not_approved'), excluded)
        self.assertIn(('sambanova', 'gpt-oss-120b', 'not_configured'), excluded)

    def test_unavailable_models_are_excluded(self):
        extra = json.dumps([{'provider': 'gemini', 'model': 'gemini-2.5-flash', 'name': 'Gemini', 'available': False}])
        with override_settings(AI_EXTRA_MODELS_JSON=extra):
            candidates, excluded = ai_policy.plan('extraction', business=self.business)
        self.assertEqual(candidates[0].provider, 'sambanova')
        self.assertIn(('gemini', 'gemini-2.5-flash', 'model_unavailable'), excluded)

    def test_business_preference_goes_first_only_when_eligible(self):
        AITaskPreference.objects.create(business=self.business, task='simple_question', provider='sambanova',
                                        model='gpt-oss-120b')
        ai_policy.invalidate(self.business.pk)
        self.assertEqual(ai_policy.plan('simple_question', business=self.business)[0][0].provider, 'sambanova')
        self.approve('sambanova', False)
        self.assertEqual(ai_policy.plan('simple_question', business=self.business)[0][0].provider, 'groq')

    def test_preferences_are_per_business(self):
        other = Business.objects.create(tenant=self.tenant, name='Other branch')
        AITaskPreference.objects.create(business=other, task='simple_question', provider='sambanova',
                                        model='gpt-oss-120b')
        self.assertEqual(ai_policy.plan('simple_question', business=self.business)[0][0].provider, 'groq')

    def test_opt_in_providers_are_never_default_approved(self):
        with override_settings(AI_DEFAULT_APPROVED_PROVIDERS=['groq', 'anthropic', 'openai']):
            self.assertEqual(ai_policy.default_approved(), {'groq'})

    def test_tenant_work_respects_every_business_block(self):
        Business.objects.create(tenant=self.tenant, name='Second')
        self.assertIn('gemini', ai_policy.approved_providers(tenant=self.tenant))
        self.approve('gemini', False)
        self.assertNotIn('gemini', ai_policy.approved_providers(tenant=self.tenant))
        self.assertEqual(ai_policy.plan('generation', tenant=self.tenant)[0][0].provider, 'sambanova')


# ── Fallback and reliability ─────────────────────────────────────────────

@patch('receptionist.ai_client._session')
class FallbackTests(AITestCase):

    def test_rate_limited_primary_falls_back_to_the_larger_groq_model(self, session):
        session.return_value.post.side_effect = [fail(429), ok('From 120B')]
        result = ai_providers.run('simple_question', MESSAGES, business=self.business)
        self.assertEqual((result.text, result.model), ('From 120B', 'openai/gpt-oss-120b'))
        self.assertEqual(models_called(session), ['openai/gpt-oss-20b', 'openai/gpt-oss-120b'])
        records = AIUsageRecord.objects.order_by('attempt')
        self.assertEqual([(r.success, r.error_class, r.is_fallback) for r in records],
                         [(False, 'rate_limit', False), (True, '', True)])
        self.assertEqual(len({r.request_id for r in records}), 1)

    def test_provider_outage_skips_the_rest_of_that_provider(self, session):
        session.return_value.post.side_effect = [fail(503), ok('From Cerebras')]
        result = ai_providers.run('simple_question', MESSAGES, business=self.business)
        self.assertEqual(result.provider, 'cerebras')
        self.assertEqual(len(urls(session)), 2)
        self.assertIn(('groq', 'openai/gpt-oss-120b', 'provider_failed_this_request'), result.excluded)

    def test_authentication_failure_is_not_retried_and_opens_the_provider_circuit(self, session):
        session.return_value.post.side_effect = [fail(401), ok('From Cerebras')]
        self.assertEqual(ai_providers.generate_chat_response('simple_question', MESSAGES, business=self.business),
                         'From Cerebras')
        self.assertEqual(sum('groq' in u for u in urls(session)), 1)
        session.return_value.post.reset_mock()
        session.return_value.post.side_effect = [ok('Cerebras again')]
        ai_providers.generate_chat_response('simple_question', MESSAGES, business=self.business)
        self.assertNotIn('groq', ' '.join(urls(session)))
        self.sleep.assert_not_called()

    def test_background_work_retries_the_same_model_once_with_backoff(self, session):
        session.return_value.post.side_effect = [requests.Timeout(), ok('{"name": "Ann"}')]
        result = ai_providers.run('extraction', MESSAGES, business=self.business)
        self.assertEqual(result.provider, 'gemini')
        self.assertEqual(models_called(session), ['gemini-2.5-flash', 'gemini-2.5-flash'])
        self.sleep.assert_called_once_with(ai_providers.BACKOFF_BASE_SECONDS)

    def test_customer_replies_never_retry_the_same_model(self, session):
        session.return_value.post.side_effect = [requests.Timeout(), ok()]
        ai_providers.run('simple_question', MESSAGES, business=self.business)
        self.assertEqual(models_called(session), ['openai/gpt-oss-20b', 'openai/gpt-oss-120b'])
        self.sleep.assert_not_called()

    def test_unapproved_providers_are_never_called_even_when_everything_fails(self, session):
        for provider in ('cerebras', 'sambanova'):
            self.approve(provider, False)
        session.return_value.post.return_value = fail(500)
        result = ai_providers.run('simple_question', MESSAGES, business=self.business)
        self.assertIsNone(result.text)
        self.assertTrue(all('groq.com' in u for u in urls(session)))

    def test_nothing_is_sent_when_no_provider_is_approved(self, session):
        for provider in ('groq', 'cerebras', 'sambanova', 'gemini'):
            self.approve(provider, False)
        result = ai_providers.run('simple_question', MESSAGES, business=self.business)
        self.assertIsNone(result.text)
        self.assertEqual(result.status, 'no_approved_provider')
        self.assertEqual(ai_client.status()['status'], 'no_approved_provider')
        session.return_value.post.assert_not_called()

    @override_settings(ANTHROPIC_API_KEY='sk-ant-test-secret')
    def test_explicitly_approved_opt_in_provider_joins_the_fallback_chain(self, session):
        session.return_value.post.side_effect = [fail(500), fail(500), fail(500), anthropic_ok('Claude answered')]
        self.assertIsNone(ai_providers.run('simple_question', MESSAGES, business=self.business).text)
        self.assertNotIn('anthropic', ' '.join(urls(session)))  # configured but not approved: never used
        cache.clear()
        session.return_value.post.reset_mock()
        session.return_value.post.side_effect = [fail(500), fail(500), fail(500), anthropic_ok('Claude answered')]
        self.approve('anthropic')
        result = ai_providers.run('simple_question', MESSAGES, business=self.business)
        self.assertEqual((result.text, result.provider), ('Claude answered', 'anthropic'))

    def test_attempts_are_bounded(self, session):
        session.return_value.post.return_value = fail(429)
        result = ai_providers.run('extraction', MESSAGES, business=self.business)
        self.assertIsNone(result.text)
        self.assertLessEqual(len(urls(session)), ai_providers.MAX_ATTEMPTS_PER_REQUEST)

    def test_deadline_stops_further_attempts(self, session):
        session.return_value.post.return_value = fail(500)
        clock = iter([0, 0, 18.5, 18.5, 18.5])
        with patch('receptionist.ai_providers.time.monotonic', side_effect=lambda: next(clock, 18.5)):
            result = ai_providers.run('simple_question', MESSAGES, business=self.business)
        self.assertEqual(len(urls(session)), 1)
        self.assertTrue(any(reason == 'deadline' for _, _, reason in result.excluded))

    def test_repeated_outages_open_the_model_circuit(self, session):
        session.return_value.post.return_value = fail(500)
        for _ in range(ai_providers.FAILURES_BEFORE_CIRCUIT):
            ai_client.complete('gpt-oss-120b', MESSAGES, provider='sambanova')
            ai_providers._note_failure('sambanova', 'gpt-oss-120b', ai_client.status())
        self.assertTrue(ai_policy.circuit_open('sambanova', 'gpt-oss-120b'))
        _, excluded = ai_policy.plan('extraction', business=self.business)
        self.assertIn(('sambanova', 'gpt-oss-120b', 'temporarily_unavailable'), excluded)

    def test_total_failure_tells_the_customer_plainly_and_notifies_the_team(self, session):
        session.return_value.post.return_value = fail(503)
        from .models import ChatbotPersona
        persona = ChatbotPersona.objects.create(business=self.business, name='Ava')
        passages = [{'text': 'We open at 9am.', 'source_url': 'https://bakery.example', 'score': 0.9}]
        with patch('receptionist.services.query_business_knowledge', return_value=passages):
            result = chatbot.answer_question(self.business, persona, 'When do you open?')
        # Not escalated (the AI answers again once a provider recovers), but
        # the team is told and the reply says plainly there is a problem.
        self.assertFalse(result['handoff'])
        self.assertTrue(result['team_notified'])
        self.assertEqual(result['reason'], 'api_error')
        self.assertIn('trouble getting an answer', result['reply'])
        self.assertNotIn('503', result['reply'])


# ── Usage and cost accounting ────────────────────────────────────────────

@patch('receptionist.ai_client._session')
class UsageTests(AITestCase):

    def test_tokens_cost_and_context_are_recorded(self, session):
        session.return_value.post.return_value = ok(usage=(1000, 500))
        ai_providers.generate_chat_response('simple_question', MESSAGES, business=self.business)
        record = AIUsageRecord.objects.get()
        self.assertEqual((record.tenant_id, record.business_id, record.task), (self.tenant.pk, self.business.pk,
                                                                               'simple_question'))
        self.assertEqual((record.input_tokens, record.output_tokens, record.total_tokens), (1000, 500, 1500))
        self.assertEqual(record.estimated_cost, Decimal('0.00035000'))
        self.assertEqual((record.currency, record.pricing_version, record.cost_status),
                         ('USD', 'groq-docs-2026-12-03', 'calculated'))
        self.assertTrue(record.success)

    def test_missing_usage_and_unknown_pricing_are_recorded_as_such(self, session):
        session.return_value.post.side_effect = [ok(usage=None)]
        ai_providers.generate_chat_response('simple_question', MESSAGES, business=self.business)
        record = AIUsageRecord.objects.get()
        self.assertIsNone(record.input_tokens)
        self.assertIsNone(record.estimated_cost)
        self.assertEqual(record.cost_status, 'usage_unavailable')
        self.approve('groq', False)
        session.return_value.post.side_effect = [ok(usage=(10, 10))]
        ai_providers.generate_chat_response('simple_question', MESSAGES, business=self.business)
        cerebras = AIUsageRecord.objects.get(provider='cerebras')
        self.assertEqual((cerebras.cost_status, cerebras.estimated_cost), ('pricing_unknown', None))

    def test_tenant_level_work_is_attributed_to_the_tenant(self, session):
        session.return_value.post.return_value = ok('Hi Ann')
        ai_providers.generate_chat_response('generation', MESSAGES, tenant=self.tenant)
        record = AIUsageRecord.objects.get()
        self.assertEqual((record.tenant_id, record.business_id), (self.tenant.pk, None))

    def test_failed_requests_are_recorded(self, session):
        session.return_value.post.return_value = fail(500)
        ai_providers.generate_chat_response('extraction', MESSAGES, business=self.business)
        self.assertTrue(AIUsageRecord.objects.exists())
        self.assertFalse(AIUsageRecord.objects.filter(success=True).exists())
        self.assertEqual(set(AIUsageRecord.objects.values_list('error_class', flat=True)), {'outage'})

    def test_async_mode_queues_one_message_per_request(self, session):
        session.return_value.post.side_effect = [fail(429), ok()]
        with override_settings(AI_USAGE_RECORDING='async'), patch('receptionist.tasks.enqueue', return_value=True) as enqueue:
            ai_providers.generate_chat_response('simple_question', MESSAGES, business=self.business)
        enqueue.assert_called_once()
        task, records = enqueue.call_args.args
        self.assertEqual(task.name, 'receptionist.tasks.record_ai_usage')
        self.assertEqual(len(records), 2)
        json.dumps(records)  # must survive Celery's JSON serializer
        self.assertFalse(AIUsageRecord.objects.exists())
        from . import tasks
        self.assertEqual(tasks.record_ai_usage(records), 2)
        self.assertEqual(AIUsageRecord.objects.count(), 2)

    def test_recording_failure_never_breaks_the_reply(self, session):
        session.return_value.post.return_value = ok()
        with patch('receptionist.ai_usage.save_records', side_effect=RuntimeError('db down')):
            self.assertEqual(ai_providers.generate_chat_response('simple_question', MESSAGES, business=self.business),
                             'We open at 9am.')

    def test_report_aggregates_by_provider_model_task_and_failures(self, session):
        session.return_value.post.side_effect = [fail(429), ok(usage=(1000, 500)), ok(usage=(2000, 0))]
        ai_providers.generate_chat_response('simple_question', MESSAGES, business=self.business)
        ai_providers.generate_chat_response('extraction', MESSAGES, business=self.business)
        report = ai_usage.report(AIUsageRecord.objects.filter(business=self.business))
        self.assertEqual((report['requests'], report['answered_requests'], report['failed_requests']), (2, 2, 0))
        self.assertEqual((report['attempts'], report['failed_attempts'], report['fallback_answers']), (3, 1, 1))
        self.assertEqual(report['total_tokens'], 3500)
        # 120B: (1000 x 0.33 + 500 x 0.71) / 1M; the 429 attempt and Gemini add nothing
        self.assertEqual(report['estimated_cost'], {'USD': '0.000685'})
        self.assertEqual(report['unpriced_attempts'], 1)  # Gemini
        self.assertEqual({row['key'] for row in report['by_provider']}, {'groq', 'gemini'})
        self.assertEqual({row['key'] for row in report['by_task']}, {'simple_question', 'extraction'})


# ── Settings API, permissions, isolation, secrecy ────────────────────────

class AISettingsApiTests(AITestCase):
    def setUp(self):
        super().setUp()
        self.member = User.objects.create_user(username='member', password='x')
        TenantMembership.objects.create(tenant=self.tenant, user=self.member, role='MEMBER')
        self.admin_user = User.objects.create_user(username='admin', password='x')
        TenantMembership.objects.create(tenant=self.tenant, user=self.admin_user, role='ADMIN')
        self.client = APIClient()
        self.client.force_authenticate(self.owner)
        self.base = f'/api/receptionist/businesses/{self.business.id}/ai'

    def test_settings_show_providers_models_and_tasks_without_secrets(self):
        response = self.client.get(f'{self.base}/settings/')
        self.assertEqual(response.status_code, 200)
        body = json.dumps(response.data, default=str)
        for secret in KEYS.values():
            if secret:
                self.assertNotIn(secret, body)
        providers = {p['id']: p for p in response.data['providers']}
        self.assertEqual(providers['groq']['status'], 'available')
        self.assertEqual(providers['groq']['setup_settings'], [])
        self.assertEqual(providers['anthropic']['status'], 'not_configured')
        self.assertEqual(providers['anthropic']['setup_settings'], ['ANTHROPIC_API_KEY'])
        self.assertTrue(providers['openai']['requires_explicit_approval'])
        self.assertFalse(providers['openai']['approved'])
        groq_20b = next(m for m in providers['groq']['models'] if m['model'] == 'openai/gpt-oss-20b')
        self.assertEqual(groq_20b['pricing']['input_per_million'], '0.17')
        tasks = {t['id']: t for t in response.data['tasks']}
        self.assertEqual(tasks['simple_question']['active']['model'], 'openai/gpt-oss-20b')
        self.assertEqual(tasks['complex_question']['active']['model'], 'openai/gpt-oss-120b')
        self.assertTrue(response.data['can_manage'])

    def test_owner_and_admin_can_block_and_approve_providers_and_it_is_audited(self):
        response = self.client.post(f'{self.base}/providers/gemini/', {'approved': False}, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('gemini', response.data['approved_providers'])
        self.assertEqual(ai_policy.plan('extraction', business=self.business)[0][0].provider, 'sambanova')
        change = AISettingsChange.objects.get()
        self.assertEqual((change.action, change.user, change.detail['provider']), ('PROVIDER_BLOCKED', self.owner, 'gemini'))
        self.client.force_authenticate(self.admin_user)
        response = self.client.post(f'{self.base}/providers/gemini/', {'approved': None}, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertIn('gemini', response.data['approved_providers'])
        self.assertEqual(AISettingsChange.objects.first().action, 'PROVIDER_RESET')

    def test_members_can_view_but_not_change(self):
        self.client.force_authenticate(self.member)
        response = self.client.get(f'{self.base}/settings/')
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data['can_manage'])
        self.assertEqual(self.client.post(f'{self.base}/providers/groq/', {'approved': False}, format='json').status_code, 403)
        self.assertEqual(self.client.put(f'{self.base}/tasks/simple_question/',
                                         {'provider': 'sambanova', 'model': 'gpt-oss-120b'}, format='json').status_code, 403)
        self.assertEqual(self.client.get(f'{self.base}/usage/?scope=workspace').status_code, 403)
        self.assertEqual(self.client.get(f'{self.base}/usage/').status_code, 200)
        self.assertFalse(AIProviderApproval.objects.exists())

    def test_other_tenants_cannot_see_or_change_ai_settings(self):
        outsider = User.objects.create_user(username='outsider', password='x')
        Tenant.objects.create(name='Other', owner=outsider, is_active=True)
        self.client.force_authenticate(outsider)
        self.assertEqual(self.client.get(f'{self.base}/settings/').status_code, 404)
        self.assertEqual(self.client.post(f'{self.base}/providers/groq/', {'approved': False}, format='json').status_code, 404)
        self.assertEqual(self.client.get(f'{self.base}/usage/').status_code, 404)
        self.assertFalse(AIProviderApproval.objects.exists())

    def test_task_preference_validation(self):
        url = f'{self.base}/tasks/simple_question/'
        self.assertEqual(self.client.put(url, {'provider': 'groq', 'model': 'made-up'}, format='json').status_code, 400)
        response = self.client.put(url, {'provider': 'openai', 'model': 'x'}, format='json')
        self.assertEqual(response.status_code, 400)
        with override_settings(ANTHROPIC_API_KEY=''):
            response = self.client.put(url, {'provider': 'anthropic', 'model': 'claude-test-model'}, format='json')
        self.assertIn('Approve Anthropic', response.data['error'])
        self.approve('anthropic')
        response = self.client.put(url, {'provider': 'anthropic', 'model': 'claude-test-model'}, format='json')
        self.assertIn('not connected', response.data['error'])
        self.assertEqual(self.client.put(f'{self.base}/tasks/not_a_task/', {}, format='json').status_code, 404)
        response = self.client.put(url, {'provider': 'sambanova', 'model': 'gpt-oss-120b'}, format='json')
        self.assertEqual(response.status_code, 200)
        task = next(t for t in response.data['tasks'] if t['id'] == 'simple_question')
        self.assertEqual(task['active']['provider'], 'sambanova')
        self.assertTrue(task['preference']['in_use'])
        response = self.client.delete(url)
        task = next(t for t in response.data['tasks'] if t['id'] == 'simple_question')
        self.assertIsNone(task['preference'])
        self.assertEqual([c.action for c in AISettingsChange.objects.order_by('created_at')],
                         ['TASK_MODEL_SET', 'TASK_MODEL_CLEARED'])

    def test_usage_endpoint_is_scoped_to_business_or_workspace(self):
        other = Business.objects.create(tenant=self.tenant, name='Second')
        foreign_owner = User.objects.create_user(username='foreign', password='x')
        foreign = Business.objects.create(tenant=Tenant.objects.create(name='F', owner=foreign_owner, is_active=True), name='F')
        base = dict(request_id=uuid.uuid4(), task='simple_question', provider='groq', model='openai/gpt-oss-20b',
                    success=True, status='ok', cost_status='calculated', total_tokens=100, latency_ms=300,
                    estimated_cost=Decimal('0.01'), currency='USD', created_at=self.business.created_at)
        from django.utils import timezone
        base['created_at'] = timezone.now()
        AIUsageRecord.objects.create(**{**base, 'tenant': self.tenant, 'business': self.business})
        AIUsageRecord.objects.create(**{**base, 'request_id': uuid.uuid4(), 'tenant': self.tenant, 'business': other})
        AIUsageRecord.objects.create(**{**base, 'request_id': uuid.uuid4(), 'tenant': self.tenant, 'business': None})
        AIUsageRecord.objects.create(**{**base, 'request_id': uuid.uuid4(), 'tenant': foreign.tenant, 'business': foreign})
        response = self.client.get(f'{self.base}/usage/')
        self.assertEqual((response.data['requests'], response.data['estimated_cost']), (1, {'USD': '0.010000'}))
        response = self.client.get(f'{self.base}/usage/?scope=workspace&days=7')
        self.assertEqual(response.data['requests'], 3)
        self.assertEqual({row['label'] for row in response.data['by_business']},
                         {'Bakery', 'Second', 'Workspace (not tied to one business)'})
        self.assertEqual(self.client.get(f'{self.base}/usage/?days=abc').status_code, 400)

    @patch('receptionist.ai_client._session')
    def test_check_ai_reports_status_without_internals(self, session):
        session.return_value.post.return_value = ok('OK')
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/check-ai/')
        self.assertTrue(response.data['connected'])
        self.assertEqual(set(response.data) - {'connected'}, {'status', 'provider', 'model', 'elapsed_ms'})
        for provider in ('groq', 'cerebras', 'sambanova', 'gemini'):
            self.approve(provider, False)
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/check-ai/')
        self.assertEqual((response.data['connected'], response.data['status']), (False, 'no_approved_provider'))

    def test_credentials_never_reach_logs(self):
        with patch('receptionist.ai_client._session') as session, self.assertLogs('receptionist', level='INFO') as logs:
            session.return_value.post.return_value = fail(401)
            ai_providers.generate_chat_response('simple_question', MESSAGES, business=self.business)
        output = '\n'.join(logs.output)
        for secret in KEYS.values():
            if secret:
                self.assertNotIn(secret, output)


class ChatTaskRoutingTests(AITestCase):
    """The chat reply engine picks the task and passes the business through."""

    def test_complex_question_starts_on_the_stronger_model(self):
        from .models import ChatbotPersona
        persona = ChatbotPersona.objects.create(business=self.business, name='Ava')
        passages = [{'text': 'Sourdough is $6. Rye is $5.', 'source_url': 'https://bakery.example/menu', 'score': 0.9}]
        with patch('receptionist.services.query_business_knowledge', return_value=passages), \
                patch('receptionist.chatbot._call_groq', return_value='Sourdough is $6 and rye is $5.') as call:
            chatbot.answer_question(self.business, persona, 'Which is better value, the sourdough or the rye?')
        self.assertEqual(call.call_args.args[0], 'openai/gpt-oss-120b')
        self.assertEqual(call.call_args.kwargs['task'], 'complex_question')
        self.assertEqual(call.call_args.kwargs['business'], self.business)
