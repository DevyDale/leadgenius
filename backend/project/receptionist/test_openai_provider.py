"""OpenAI as an additional provider (docs/AI_PROVIDERS.md, "OpenAI").

OpenAI goes through the same adapter (ai_client), router (ai_providers),
policy (ai_policy: explicit per-business approval), registry, usage
records, circuit breakers and tool execution engine as every other
provider. These tests pin that it is a working provider there - including
tool calling for every agent - and that it fails over cleanly.

Every HTTP request goes to a mocked session; no OpenAI credit is used.
The fake keys below are not real credentials.
"""
import json
from unittest.mock import MagicMock, patch

import requests
from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APIClient

from . import ai_client, ai_policy, ai_providers, ai_registry, chatbot, dale_guide
from .models import AIProviderApproval, AITaskPreference, AIUsageRecord, CapturedLead, LeadNote, ToolExecution
from .test_agents import AgentTestCase
from .test_tools import CONFIDENT_KB
from .tools import agent

OPENAI_KEY = 'sk-test-openai-not-a-real-key'
LUNA = 'gpt-6-luna'
OPENAI_URL = 'https://api.openai.com/v1/chat/completions'
CHAINS = {
    'receptionist_chat': [('groq', None), ('gemini', 'gemini-2.5-flash'), ('openai', LUNA)],
    'background_extraction': [('gemini', 'gemini-2.5-flash'), ('openai', LUNA)],
    'background_generation': [('gemini', 'gemini-2.5-flash'), ('openai', LUNA)],
}
SETTINGS = dict(
    AI_WORKLOADS=CHAINS, AI_USAGE_RECORDING='sync', AI_OPENAI_MODEL=LUNA, AI_OPENAI_REASONING_EFFORT='none',
    AI_ANTHROPIC_MODEL='', AI_DEFAULT_APPROVED_PROVIDERS=['groq', 'gemini'],
    RECEPTIONIST_FAST_MODEL='openai/gpt-oss-20b', RECEPTIONIST_COMPLEX_MODEL='openai/gpt-oss-120b',
    AI_MODEL_PRICING_JSON='', AI_EXTRA_MODELS_JSON='',
    GROQ_API_KEY='gsk-test-not-real', GEMINI_API_KEY='gem-test-not-real', OPENAI_API_KEY=OPENAI_KEY,
    CEREBRAS_API_KEY='', SAMBANOVA_API_KEY='', ANTHROPIC_API_KEY='')
MESSAGES = [{'role': 'system', 'content': 'You are Ava.'}, {'role': 'user', 'content': 'When do you open?'}]


def response(status=200, body=None, headers=None):
    r = MagicMock(status_code=status, headers=headers or {})
    r.json.return_value = body if body is not None else {}
    return r


def text(content, usage=(120, 30)):
    return response(body={'choices': [{'message': {'content': content}, 'finish_reason': 'stop'}],
                          'usage': {'prompt_tokens': usage[0], 'completion_tokens': usage[1],
                                    'total_tokens': sum(usage)}})


def tools(*calls, content=None):
    """OpenAI's tool-call reply: content null, finish_reason tool_calls."""
    return response(body={'choices': [{'message': {'role': 'assistant', 'content': content, 'tool_calls': [
        {'id': f'call_{name}_{i}', 'type': 'function',
         'function': {'name': name, 'arguments': args if isinstance(args, str) else json.dumps(args)}}
        for i, (name, args) in enumerate(calls)]}, 'finish_reason': 'tool_calls'}],
        'usage': {'prompt_tokens': 300, 'completion_tokens': 40, 'total_tokens': 340}})


def error(status, code=None, headers=None):
    return response(status, {'error': {'code': code, 'message': 'x'}} if code else {}, headers)


class Providers:
    """A mocked HTTP session that answers per provider, in call order, and
    records which provider each request went to."""

    HOSTS = {'api.openai.com': 'openai', 'api.groq.com': 'groq', 'generativelanguage.googleapis.com': 'gemini'}

    def __init__(self, session, **queues):
        self.queues = {k: list(v) for k, v in queues.items()}
        self.calls = []
        session.return_value.post.side_effect = self

    def __call__(self, url, headers=None, json=None, timeout=None):
        provider = next(p for host, p in self.HOSTS.items() if host in url)
        self.calls.append((provider, json))
        queue = self.queues.get(provider) or []
        if not queue:
            raise AssertionError(f'unexpected call to {provider}')
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def providers(self):
        return [p for p, _ in self.calls]

    def payloads(self, provider='openai'):
        return [payload for p, payload in self.calls if p == provider]


@override_settings(**SETTINGS)
class OpenAITestCase(AgentTestCase):

    def setUp(self):
        super().setUp()
        cache.clear()
        self.approve()

    def approve(self, approved=True):
        AIProviderApproval.objects.update_or_create(business=self.business, provider='openai',
                                                    defaults={'approved': approved})
        ai_policy.invalidate(self.business.pk)

    def prefer(self, *tasks, model=LUNA):
        for task in tasks:
            AITaskPreference.objects.update_or_create(business=self.business, task=task,
                                                      defaults={'provider': 'openai', 'model': model})
        ai_policy.invalidate(self.business.pk)


# ── Authentication and configuration ─────────────────────────────────────

@patch('receptionist.ai_client._session')
class OpenAIAuthenticationTests(OpenAITestCase):

    def test_valid_key_is_sent_only_as_a_bearer_header(self, session):
        calls = Providers(session, openai=[text('We open at 9am.')])
        self.assertEqual(ai_client.complete(LUNA, MESSAGES, provider='openai'), 'We open at 9am.')
        call = session.return_value.post.call_args
        self.assertEqual(call.args[0], OPENAI_URL)
        self.assertEqual(call.kwargs['headers'], {'Authorization': f'Bearer {OPENAI_KEY}'})
        self.assertNotIn(OPENAI_KEY, json.dumps(calls.payloads()))
        self.assertEqual(ai_client.status()['status'], 'ok')

    def test_reasoning_model_gets_effort_none_and_no_temperature(self, session):
        calls = Providers(session, openai=[text('Hi')])
        ai_client.complete(LUNA, MESSAGES, max_tokens=200, provider='openai', temperature=0.4)
        payload = calls.payloads()[0]
        self.assertEqual(payload['reasoning_effort'], 'none')
        self.assertNotIn('temperature', payload)
        self.assertEqual(payload['max_completion_tokens'], 200)
        self.assertNotIn('include_reasoning', payload)

    def test_sol_never_gets_effort_none(self, session):
        calls = Providers(session, openai=[text('Hi')])
        ai_client.complete('gpt-6.2-sol', MESSAGES, provider='openai')
        self.assertEqual(calls.payloads()[0]['reasoning_effort'], 'low')

    def test_non_reasoning_models_keep_temperature(self, session):
        calls = Providers(session, openai=[text('Hi')])
        ai_client.complete('gpt-4.1-mini', MESSAGES, provider='openai', temperature=0.3)
        self.assertEqual(calls.payloads()[0]['temperature'], 0.3)
        self.assertNotIn('reasoning_effort', calls.payloads()[0])

    @override_settings(OPENAI_API_KEY='')
    def test_missing_key_means_not_configured_and_no_request(self, session):
        self.assertFalse(ai_policy.provider_configured('openai'))
        self.assertIsNone(ai_client.complete(LUNA, MESSAGES, provider='openai'))
        self.assertEqual(ai_client.status()['status'], 'not_configured')
        session.return_value.post.assert_not_called()
        _, excluded = ai_policy.plan('knowledge_answer', business=self.business)
        self.assertIn(('openai', LUNA, 'not_configured'), excluded)

    @override_settings(AI_OPENAI_MODEL='')
    def test_empty_model_setting_switches_openai_off(self, session):
        self.assertFalse(ai_policy.provider_configured('openai'))

    def test_invalid_key_opens_the_provider_circuit_and_falls_back(self, session):
        self.prefer('knowledge_answer')
        calls = Providers(session, openai=[error(401, 'invalid_api_key')], groq=[text('From Groq')])
        result = ai_providers.run('knowledge_answer', MESSAGES, business=self.business)
        self.assertEqual((result.text, result.provider), ('From Groq', 'groq'))
        self.assertEqual(calls.providers(), ['openai', 'groq'])
        self.assertTrue(ai_policy.circuit_open('openai', LUNA))
        # While the circuit is open OpenAI is not called at all.
        Providers(session, groq=[text('Groq again')])
        self.assertEqual(ai_providers.run('knowledge_answer', MESSAGES, business=self.business).provider, 'groq')

    def test_exhausted_credit_is_an_account_failure_not_a_rate_limit(self, session):
        self.prefer('knowledge_answer')
        Providers(session, openai=[error(429, 'insufficient_quota')], groq=[text('From Groq')])
        result = ai_providers.run('knowledge_answer', MESSAGES, business=self.business)
        self.assertEqual(result.attempts[0], ('openai', LUNA, 'payment_required'))
        self.assertEqual(result.provider, 'groq')
        self.assertEqual(cache.get('ai-circuit:openai:*'), 'account')

    def test_unapproved_business_never_reaches_openai(self, session):
        self.approve(False)
        self.prefer('knowledge_answer')
        calls = Providers(session, groq=[error(503)], gemini=[error(503)])
        result = ai_providers.run('knowledge_answer', MESSAGES, business=self.business)
        self.assertIsNone(result.text)
        self.assertNotIn('openai', calls.providers())
        self.assertIn(('openai', LUNA, 'not_approved'), result.excluded)

    def test_the_key_never_reaches_a_client(self, session):
        body = json.dumps(self.api(self.owner).get(self.url('ai/settings/')).data, default=str)
        self.assertNotIn(OPENAI_KEY, body)
        self.assertIn('gpt-6-luna', body)


# ── Responses ─────────────────────────────────────────────────────────────

@patch('receptionist.ai_client._session')
class OpenAIResponseTests(OpenAITestCase):

    def test_empty_reply_is_a_failure(self, session):
        Providers(session, openai=[text('   ')])
        self.assertIsNone(ai_client.complete(LUNA, MESSAGES, provider='openai'))
        self.assertEqual(ai_client.status()['status'], 'empty_or_incomplete_response')

    def test_reply_cut_off_by_the_token_limit_is_a_failure(self, session):
        cut = response(body={'choices': [{'message': {'content': 'We open at'}, 'finish_reason': 'length'}]})
        Providers(session, openai=[cut])
        self.assertIsNone(ai_client.complete(LUNA, MESSAGES, provider='openai'))
        self.assertEqual(ai_client.status()['status'], 'empty_or_incomplete_response')

    def test_malformed_body_is_a_failure(self, session):
        Providers(session, openai=[response(body={'unexpected': True})])
        self.assertIsNone(ai_client.complete(LUNA, MESSAGES, provider='openai'))
        self.assertEqual(ai_client.status()['status'], 'invalid_response')

    def test_timeout_and_connection_errors(self, session):
        Providers(session, openai=[requests.Timeout(), requests.ConnectionError()])
        self.assertIsNone(ai_client.complete(LUNA, MESSAGES, provider='openai'))
        self.assertEqual(ai_client.status()['status'], 'timeout')
        self.assertIsNone(ai_client.complete(LUNA, MESSAGES, provider='openai'))
        self.assertEqual(ai_client.status()['status'], 'connection_error')

    def test_unknown_model_is_marked_unavailable(self, session):
        Providers(session, openai=[error(404, 'model_not_found')])
        self.assertIsNone(ai_client.complete('gpt-6-nonexistent', MESSAGES, provider='openai'))
        self.assertEqual(ai_client.status()['status'], 'model_unavailable')

    def test_usage_and_cost_are_recorded_for_openai(self, session):
        self.prefer('knowledge_answer')
        Providers(session, openai=[text('We open at 9am.', usage=(1000, 200))])
        result = ai_providers.run('knowledge_answer', MESSAGES, business=self.business)
        self.assertEqual(result.provider, 'openai')
        record = AIUsageRecord.objects.get()
        self.assertEqual((record.provider, record.model, record.input_tokens, record.output_tokens),
                         ('openai', LUNA, 1000, 200))
        # $0.10 / 1M input + $0.50 / 1M output (developers.openai.com, 2026-12-07)
        self.assertEqual(str(record.estimated_cost), '0.00020000')
        self.assertEqual(record.cost_status, 'calculated')
        self.assertFalse(record.is_fallback)

    def test_registry_describes_only_what_the_docs_say(self, session):
        luna = ai_registry.model_info('openai', LUNA)
        self.assertTrue(luna.registered)
        self.assertIs(luna.tool_calling, True)
        self.assertIs(ai_registry.model_info('openai', 'gpt-6.1-terra').tool_calling, False)
        self.assertIsNone(ai_registry.model_info('openai', 'gpt-6.2-sol').tool_calling)
        with override_settings(AI_OPENAI_REASONING_EFFORT='low'):
            # Chat Completions tool calling on Luna needs effort "none".
            self.assertIsNone(ai_registry.model_info('openai', LUNA).tool_calling)

    def test_approving_openai_adds_only_the_configured_model(self, session):
        candidates, _ = ai_policy.plan('knowledge_answer', business=self.business)
        self.assertEqual([c.model for c in candidates if c.provider == 'openai'], [LUNA])


# ── Function calling through the shared engine ────────────────────────────

@patch('receptionist.ai_client._session')
class OpenAIToolCallingTests(OpenAITestCase):
    QUESTION = [{'role': 'system', 'content': 'You are Ava.'},
                {'role': 'user', 'content': 'I am Grace, grace@example.com. Can I come Friday 3pm?'}]

    def setUp(self):
        super().setUp()
        self.prefer('action_answer')

    def test_one_tool_call_then_a_reply(self, session):
        calls = Providers(session, openai=[
            tools(('create_appointment_request', {'requested_time': 'Friday 3pm'})),
            text('I have passed your request to the team; they will confirm.')])
        outcome = agent.reply(self.ai(), self.QUESTION, 'openai/gpt-oss-20b')
        self.assertEqual(outcome.text, 'I have passed your request to the team; they will confirm.')
        self.assertEqual((outcome.provider, outcome.model), ('openai', LUNA))
        e = outcome.executions[0]
        self.assertEqual((e.tool, e.status, e.provider, e.model),
                         ('create_appointment_request', 'AWAITING_APPROVAL', 'openai', LUNA))
        first, second = calls.payloads()
        self.assertEqual(first['tools'][0]['type'], 'function')
        self.assertEqual(first['tool_choice'], 'auto')
        self.assertEqual(first['reasoning_effort'], 'none')
        assistant, tool_message = second['messages'][-2], second['messages'][-1]
        self.assertEqual(assistant['tool_calls'][0]['id'], 'call_create_appointment_request_0')
        self.assertEqual((tool_message['role'], tool_message['tool_call_id']),
                         ('tool', 'call_create_appointment_request_0'))

    def test_several_tool_calls_in_one_reply_all_run_through_the_engine(self, session):
        Providers(session, openai=[
            tools(('create_lead', {'name': 'Grace', 'email': 'grace@example.com'}),
                  ('add_lead_note', {'text': 'Wants Friday 3pm'})),
            text('Thanks Grace, I have noted that.')])
        outcome = agent.reply(self.ai(), self.QUESTION, 'openai/gpt-oss-20b')
        self.assertEqual([e.tool for e in outcome.executions], ['create_lead', 'add_lead_note'])
        self.assertEqual(ToolExecution.objects.filter(provider='openai').count(), 2)
        self.assertTrue(CapturedLead.objects.filter(business=self.business, email='grace@example.com').exists())
        self.assertEqual(LeadNote.objects.count(), 1)

    def test_invalid_arguments_are_refused_and_reported_to_the_model(self, session):
        calls = Providers(session, openai=[tools(('create_lead', '{not json')), text('Could you repeat your email?')])
        outcome = agent.reply(self.ai(), self.QUESTION, 'openai/gpt-oss-20b')
        self.assertEqual((outcome.executions[0].status, outcome.executions[0].error_code), ('FAILED', 'invalid_arguments'))
        self.assertEqual(json.loads(calls.payloads()[1]['messages'][-1]['content'])['error'], 'invalid_arguments')
        self.assertFalse(CapturedLead.objects.filter(email='grace@example.com').exists())

    def test_wrong_argument_types_are_refused(self, session):
        Providers(session, openai=[tools(('create_lead', {'name': ['not', 'a', 'string']})), text('Sorry?')])
        outcome = agent.reply(self.ai(), self.QUESTION, 'openai/gpt-oss-20b')
        self.assertEqual(outcome.executions[0].status, 'FAILED')

    def test_a_tool_that_fails_is_reported_as_not_done(self, session):
        calls = Providers(session, openai=[tools(('issue_refund', {'amount': 500})), text('The team will help.')])
        outcome = agent.reply(self.ai(), self.QUESTION, 'openai/gpt-oss-20b')
        self.assertEqual((outcome.executions[0].status, outcome.executions[0].error_code), ('FAILED', 'unknown_tool'))
        told = json.loads(calls.payloads()[1]['messages'][-1]['content'])
        self.assertFalse(told['ok'])

    def test_openai_failing_after_a_tool_ran_keeps_the_result_and_another_provider_replies(self, session):
        calls = Providers(session,
                          openai=[tools(('create_lead', {'name': 'Grace', 'email': 'grace@example.com'})), error(503)],
                          groq=[text('Thanks Grace, the team has your details.')])
        outcome = agent.reply(self.ai(), self.QUESTION, 'openai/gpt-oss-20b')
        self.assertEqual(calls.providers(), ['openai', 'openai', 'groq'])
        self.assertEqual(outcome.text, 'Thanks Grace, the team has your details.')
        self.assertEqual(outcome.provider, 'groq')
        self.assertEqual([e.status for e in outcome.executions], ['COMPLETED'])
        self.assertEqual(CapturedLead.objects.filter(email='grace@example.com').count(), 1)   # not repeated
        # The router moved the same tool-enabled request to Groq, with OpenAI's
        # tool call and the real result still in the conversation.
        groq_messages = calls.payloads('groq')[0]['messages']
        tool_result = json.loads(next(m for m in groq_messages if m['role'] == 'tool')['content'])
        self.assertEqual((tool_result['tool'], tool_result['ok']), ('create_lead', True))
        self.assertEqual(groq_messages[-2]['tool_calls'][0]['id'], 'call_create_lead_0')

    def test_a_provider_without_documented_tool_calling_is_never_given_tools(self, session):
        self.prefer('action_answer', model='gpt-6.1-terra')
        candidates, excluded = ai_policy.plan('action_answer', business=self.business,
                                              primary_model='openai/gpt-oss-20b', requires=('tool_calling',))
        self.assertNotIn('gpt-6.1-terra', [c.model for c in candidates])
        self.assertIn(('openai', 'gpt-6.1-terra', 'unsupported_capability'), excluded)


# ── Reliability and fallback ──────────────────────────────────────────────

@patch('receptionist.ai_client._session')
class OpenAIFallbackTests(OpenAITestCase):

    def test_rate_limited_openai_falls_back_to_groq(self, session):
        self.prefer('knowledge_answer')
        calls = Providers(session, openai=[error(429, 'rate_limit_exceeded', {'retry-after': '20'})],
                          groq=[text('From Groq')])
        result = ai_providers.run('knowledge_answer', MESSAGES, business=self.business)
        self.assertEqual((result.text, calls.providers()), ('From Groq', ['openai', 'groq']))
        self.assertTrue(ai_policy.circuit_open('openai', LUNA))
        self.assertTrue(AIUsageRecord.objects.get(provider='groq').is_fallback)

    def test_openai_down_falls_back_to_gemini_when_groq_is_down_too(self, session):
        self.prefer('knowledge_answer')
        calls = Providers(session, openai=[error(503)], groq=[error(503)], gemini=[text('From Gemini')])
        result = ai_providers.run('knowledge_answer', MESSAGES, business=self.business)
        self.assertEqual((result.text, result.provider), ('From Gemini', 'gemini'))
        self.assertEqual(calls.providers(), ['openai', 'groq', 'gemini'])

    def test_openai_answers_when_groq_and_gemini_fail(self, session):
        # No preference: OpenAI is reached through the chain, after Groq and Gemini.
        calls = Providers(session, groq=[error(429, 'rate_limit_exceeded')], gemini=[error(503)],
                          openai=[text('From OpenAI')])
        result = ai_providers.run('knowledge_answer', MESSAGES, business=self.business)
        self.assertEqual((result.text, result.provider), ('From OpenAI', 'openai'))
        self.assertEqual(calls.providers(), ['groq', 'gemini', 'openai'])

    def test_repeated_outages_open_the_circuit(self, session):
        self.prefer('knowledge_answer')
        for _ in range(ai_providers.FAILURES_BEFORE_CIRCUIT):
            Providers(session, openai=[error(500)], groq=[text('Groq')])
            ai_providers.run('knowledge_answer', MESSAGES, business=self.business)
        self.assertTrue(ai_policy.circuit_open('openai', LUNA))
        calls = Providers(session, groq=[text('Groq')])
        ai_providers.run('knowledge_answer', MESSAGES, business=self.business)
        self.assertEqual(calls.providers(), ['groq'])


# ── Agents and clients ────────────────────────────────────────────────────

@patch('receptionist.services.query_business_knowledge', return_value=CONFIDENT_KB)
@patch('receptionist.ai_client._session')
class OpenAIAgentTests(OpenAITestCase):

    def setUp(self):
        super().setUp()
        self.business.status = 'LIVE'
        self.business.save(update_fields=['status'])
        self.prefer('simple_question', 'complex_question', 'knowledge_answer', 'action_answer', 'sales_answer',
                    'support_answer', 'assistant_answer')

    def test_every_customer_and_staff_task_can_use_openai(self, session, _kb):
        for task in ('knowledge_answer', 'action_answer', 'sales_answer', 'support_answer', 'assistant_answer'):
            with self.subTest(task=task):
                candidates, _ = ai_policy.plan(task, business=self.business, requires=(
                    ('tool_calling',) if task != 'knowledge_answer' else ()))
                self.assertEqual((candidates[0].provider, candidates[0].model), ('openai', LUNA))

    def test_website_receptionist_answers_through_openai(self, session, _kb):
        self.business.ai_actions_enabled = False
        self.business.save(update_fields=['ai_actions_enabled'])
        calls = Providers(session, openai=[text('We open at 9am, Monday to Friday.')])
        with self.captureOnCommitCallbacks(execute=True):
            r = APIClient().post(self.url('chat/'), {'message': 'When do you open?'}, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.data['reply'], 'We open at 9am, Monday to Friday.')
        self.assertEqual(calls.providers(), ['openai'])
        system = calls.payloads()[0]['messages'][0]['content']
        self.assertIn('We are open 9am-5pm', system)          # grounded in the business's knowledge
        self.assertIn('return exactly HANDOFF', system)        # the no-invention rule is unchanged

    def test_no_knowledge_means_no_invented_answer(self, session, kb):
        kb.return_value = []
        calls = Providers(session)
        result = chatbot.answer_question(self.business, self.persona, 'Do you sell bicycles?',
                                         conversation=self.conversation)
        self.assertEqual(calls.providers(), [])                 # not sent to any model
        self.assertTrue(result['team_notified'])

    def test_flutter_sandbox_answers_through_openai(self, session, _kb):
        self.business.ai_actions_enabled = False
        self.business.save(update_fields=['ai_actions_enabled'])
        Providers(session, openai=[text('We open at 9am.')])
        r = self.api(self.owner).post(self.url('sandbox/'), {'message': 'When do you open?', 'bot_id': self.persona.pk},
                                      format='json')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.data['reply'], 'We open at 9am.')
        self.assertEqual(r.data['ai']['provider'], 'openai')
        self.assertNotIn(OPENAI_KEY, json.dumps(r.data, default=str))

    def test_sales_agent_qualifies_through_openai(self, session, _kb):
        self.enable('sales')
        calls = Providers(session, groq=[text('We open at 9am.')], openai=[
            tools(('record_qualification', {'requirements': '40 cupcakes', 'budget': '200k'})),
            text('40 cupcakes is something we do. When do you need them?')])
        self.business.ai_actions_enabled = True
        self.business.save(update_fields=['ai_actions_enabled'])
        _, _, reply = chatbot.route_and_respond(self.conversation, 'I want to buy 40 cupcakes, budget about 200k')
        self.assertEqual(reply.agent, 'sales')
        self.assertIn('openai', calls.providers())
        lead = CapturedLead.objects.get(conversation=self.conversation)
        self.assertEqual(lead.details['qualification']['budget'], '200k')
        self.assertEqual(ToolExecution.objects.get().provider, 'openai')

    def test_support_agent_records_the_issue_through_openai(self, session, _kb):
        self.enable('support')
        Providers(session, openai=[tools(('record_support_issue', {'issue': 'Order was late'})),
                                   text('Sorry about that - the team will follow up today.')])
        _, _, reply = chatbot.route_and_respond(self.conversation, 'My order arrived late')
        self.assertEqual(reply.agent, 'support')
        e = ToolExecution.objects.get()
        self.assertEqual((e.tool, e.provider, e.agent), ('record_support_issue', 'openai', 'support'))
        self.assertEqual(set(AIUsageRecord.objects.values_list('provider', 'agent')), {('openai', 'support')})

    def test_business_assistant_answers_from_records_through_openai(self, session, _kb):
        from .models import ChatConversation
        CapturedLead.objects.create(business=self.business, name='Overdue Olga',
                                    conversation=ChatConversation.objects.create(business=self.business))
        calls = Providers(session, openai=[tools(('list_leads_needing_attention', {})),
                                           text('- Overdue Olga needs a call.')])
        r = self.api(self.member).post(self.url('agents/assistant/ask/'), {'message': 'Which leads need attention?'},
                                       format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data['reply'], '- Overdue Olga needs a call.')
        self.assertEqual(calls.providers(), ['openai', 'openai'])

    def test_human_takeover_stops_openai_too(self, session, _kb):
        self.conversation.status, self.conversation.handled_by = 'ESCALATED', self.member
        self.conversation.save(update_fields=['status', 'handled_by'])
        calls = Providers(session)
        _, _, reply = chatbot.route_and_respond(self.conversation, 'Hello?')
        self.assertIsNone(reply)
        self.assertEqual(calls.providers(), [])

    def test_dale_guide_falls_back_to_openai(self, session, _kb):
        calls = Providers(session, groq=[error(429, 'rate_limit_exceeded')], gemini=[error(503)],
                          openai=[text('Open Inbox and choose Take over.')])
        r = self.api(self.owner).post('/api/receptionist/guide/', {'message': 'How do I take over a chat?'},
                                      format='json')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.data['reply'], 'Open Inbox and choose Take over.')
        self.assertEqual(calls.providers(), ['groq', 'gemini', 'openai'])
