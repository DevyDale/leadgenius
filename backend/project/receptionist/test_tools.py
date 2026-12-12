"""
Milestone 4 - AI tool execution engine.

Registry, strict validation, trusted context, permissions, risk/approval,
idempotency, timeouts/rollback, redaction, the bounded agent loop (incl.
provider capability), chatbot integration, and the business-scoped API.
Provider HTTP is mocked at ai_client._session; nothing leaves the process.
"""
import json
from dataclasses import replace
from datetime import timedelta
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import Subscription, Tenant, TenantMembership
from . import ai_client, chatbot
from .models import (
    AISettingsChange, Business, CapturedLead, ChatbotPersona, ChatConversation, ChatMessage, LeadNote, PushSubscription,
    ToolExecution, ToolSetting,
)
from .test_ai_intelligence import KEYS, ok
from .tools import agent, engine, registry
from .tools.context import ExecutionContext
from .tools.registry import ToolSpec

User = get_user_model()

CHAINS = {
    'receptionist_chat': [('groq', None), ('groq', 'openai/gpt-oss-120b'), ('cerebras', 'gpt-oss-120b')],
    'background_extraction': [('gemini', 'gemini-2.5-flash')],
    'background_generation': [('gemini', 'gemini-2.5-flash')],
}
CONFIDENT_KB = [{'text': 'We are open 9am-5pm, Monday to Friday.', 'source_url': 'https://example.com', 'score': 0.9}]


def tool_call(*calls, content=None):
    """A provider response asking for tool calls: (name, args) pairs."""
    response = MagicMock(status_code=200, headers={})
    message = {} if content is None else {'content': content}  # real tool-only replies omit "content"
    response.json.return_value = {'choices': [{'message': {**message, 'tool_calls': [
        {'id': f'call_{i}', 'type': 'function',
         'function': {'name': name, 'arguments': args if isinstance(args, str) else json.dumps(args)}}
        for i, (name, args) in enumerate(calls)]}, 'finish_reason': 'tool_calls'}],
        'usage': {'prompt_tokens': 100, 'completion_tokens': 20, 'total_tokens': 120}}
    return response


def payloads(session):
    return [c.kwargs['json'] for c in session.return_value.post.call_args_list]


@override_settings(AI_WORKLOADS=CHAINS, AI_USAGE_RECORDING='off', AI_OPENAI_MODEL='', AI_ANTHROPIC_MODEL='claude-test-model',
                   AI_DEFAULT_APPROVED_PROVIDERS=['groq', 'cerebras', 'sambanova', 'gemini'],
                   RECEPTIONIST_FAST_MODEL='openai/gpt-oss-20b', RECEPTIONIST_COMPLEX_MODEL='openai/gpt-oss-120b',
                   AI_MODEL_PRICING_JSON='', AI_EXTRA_MODELS_JSON='', **KEYS)
def give_plan(tenant, plan='scale', **fields):
    """A paid plan for a test tenant. Features are tiered by plan, so a test
    of a Growth or Scale feature must say which plan the tenant is on."""
    Subscription.objects.update_or_create(
        tenant=tenant, defaults={'plan': plan, 'status': 'active', 'location_count': 1, **fields})
    tenant.refresh_from_db()


class ToolTestCase(TestCase):
    def setUp(self):
        cache.clear()
        ai_client.reset_status()
        self.owner = User.objects.create_user(username='owner', password='x', first_name='Olive', last_name='Owner')
        self.admin = User.objects.create_user(username='adele', password='x', email='adele@example.com')
        self.member = User.objects.create_user(username='mo', password='x')
        self.tenant = Tenant.objects.create(name='Bakery Group', owner=self.owner, is_active=True)
        TenantMembership.objects.create(tenant=self.tenant, user=self.admin, role='ADMIN')
        TenantMembership.objects.create(tenant=self.tenant, user=self.member, role='MEMBER')
        self.business = Business.objects.create(tenant=self.tenant, name='Bakery', ai_actions_enabled=True)
        self.persona = ChatbotPersona.objects.create(business=self.business, is_default=True)
        self.conversation = ChatConversation.objects.create(business=self.business)
        # A second tenant, for isolation checks.
        self.stranger = User.objects.create_user(username='stranger', password='x')
        self.other_tenant = Tenant.objects.create(name='Rival', owner=self.stranger, is_active=True)
        self.other_business = Business.objects.create(tenant=self.other_tenant, name='Rival', ai_actions_enabled=True)
        self.other_conversation = ChatConversation.objects.create(business=self.other_business)
        enqueue = patch('receptionist.tasks.enqueue')
        self.enqueue = enqueue.start()
        self.addCleanup(enqueue.stop)
        sleeper = patch('receptionist.ai_providers._sleep')
        sleeper.start()
        self.addCleanup(sleeper.stop)

    def ai(self, conversation=None):
        return ExecutionContext.for_receptionist(conversation or self.conversation)

    def staff(self, user=None):
        return ExecutionContext.for_user(user or self.member, self.business)

    def queued(self, name):
        return [c for c in self.enqueue.call_args_list if c.args[0].name.endswith(name)]


# ── Registry ──────────────────────────────────────────────────────────────

class RegistryTests(ToolTestCase):

    def test_initial_tools_are_registered_with_full_metadata(self):
        ids = {t.id for t in registry.all_tools()}
        self.assertEqual(ids, {
            'create_lead', 'get_lead', 'update_lead', 'update_lead_status', 'assign_lead', 'add_lead_note',
            'get_interaction_history', 'request_human_handoff', 'escalate_conversation', 'create_follow_up_task',
            'notify_team_member', 'create_appointment_request',
            # Milestone 5 (agent tools)
            'record_qualification', 'record_support_issue', 'create_reservation_request', 'get_business_summary',
            'list_leads_needing_attention', 'list_pending_approvals', 'list_unanswered_questions',
            'list_recent_requests',
            # LeadGenius 3.0 Phase 2 (CRM tools)
            'get_sales_summary', 'list_deals', 'get_deal', 'list_follow_ups', 'get_qualification_gaps',
            'create_deal_from_lead', 'move_deal_stage',
            # LeadGenius 3.0 Phase 3 (staff insight tools)
            'find_customers', 'get_customer_profile', 'list_customers_needing_follow_up', 'get_day_summary',
            'list_conversations_needing_attention',
            # LeadGenius 3.0 Phase 6 (restaurant tools)
            'get_menu', 'check_table_availability', 'create_reservation', 'get_reservation_status',
            'cancel_reservation', 'reschedule_reservation', 'join_waitlist', 'create_order'})
        for spec in registry.all_tools():
            self.assertIn(spec.risk, ('LOW', 'MEDIUM', 'HIGH'))
            self.assertTrue(spec.name and spec.description and spec.category and spec.output and callable(spec.handler))
            self.assertGreater(spec.timeout_seconds, 0)
            for name in spec.required:
                self.assertIn(name, spec.parameters)

    def test_medium_risk_tools_need_approval_by_default(self):
        for spec in registry.all_tools():
            if spec.risk == 'MEDIUM':
                self.assertTrue(engine.approval_required(spec, None), spec.id)

    def test_definitions_are_strict_openai_functions(self):
        definition = registry.get('create_appointment_request').openai_definition()
        self.assertEqual(definition['type'], 'function')
        params = definition['function']['parameters']
        self.assertFalse(params['additionalProperties'])
        self.assertEqual(params['required'], ['requested_time'])

    def test_registration_refuses_duplicates_and_unapproved_high_risk(self):
        noop = lambda context, args: {}
        with self.assertRaises(ValueError):
            registry.register(ToolSpec('create_lead', 'Dup', 'Dup', 'Leads', {}, (), 'LOW', noop, 'x'))
        with self.assertRaises(ValueError):
            registry.register(ToolSpec('refund_payment', 'Refund', 'Refund', 'Money', {}, (), 'HIGH', noop, 'x'))
        self.assertIsNone(registry.get('refund_payment'))

    def test_validation_is_strict(self):
        spec = registry.get('create_lead')
        self.assertEqual(registry.validate_arguments(spec, {'name': ' Ann ', 'email': 'ann@example.com'}),
                         {'name': 'Ann', 'email': 'ann@example.com'})
        for bad in ({'tenant_id': 1}, {'email': 'not-an-email'}, {'phone': 'call me'},
                    {'preferred_contact_method': 'PIGEON'}, {'name': 'x' * 500}, {'name': 7}, 'string', None):
            with self.assertRaises(registry.ToolArgumentError, msg=str(bad)):
                registry.validate_arguments(spec, bad)
        with self.assertRaises(registry.ToolArgumentError):
            registry.validate_arguments(registry.get('add_lead_note'), {})  # required missing


# ── Engine: execution, permissions, validation ───────────────────────────

class EngineTests(ToolTestCase):

    def test_low_risk_tool_runs_and_is_recorded(self):
        ChatMessage.objects.create(conversation=self.conversation, role='VISITOR', text='I am Ann, ann@example.com')
        outcome = engine.request(self.ai(), 'create_lead', {'name': 'Ann', 'email': 'ann@example.com'})
        e = outcome.execution
        self.assertEqual(e.status, 'COMPLETED')
        lead = CapturedLead.objects.get(conversation=self.conversation)
        self.assertEqual((lead.name, lead.email, lead.business_id), ('Ann', 'ann@example.com', self.business.pk))
        self.assertEqual((e.lead_id, e.tenant_id, e.business_id, e.actor, e.risk), (lead.pk, self.tenant.pk, self.business.pk, 'RECEPTIONIST', 'LOW'))
        self.assertIsNotNone(e.finished_at)
        self.assertEqual(outcome.for_model()['ok'], True)

    def test_the_ai_cannot_save_contact_details_the_customer_never_gave(self):
        ChatMessage.objects.create(conversation=self.conversation, role='VISITOR', text='I am Ann, call me on 0772 555 111')
        outcome = engine.request(self.ai(), 'create_lead', {'name': 'Ann', 'email': 'hello@bakery.example',
                                                            'phone': '+256 772 555111'})
        lead = CapturedLead.objects.get(conversation=self.conversation)
        self.assertEqual((lead.name, lead.email, lead.phone), ('Ann', '', '+256 772 555111'))
        self.assertIn('Not saved: email', outcome.execution.result['summary'])

    def test_actions_are_off_by_default_and_then_nothing_runs(self):
        fresh = Business.objects.create(tenant=self.tenant, name='New shop')
        self.assertFalse(fresh.ai_actions_enabled)
        conversation = ChatConversation.objects.create(business=fresh)
        outcome = engine.request(self.ai(conversation), 'create_lead', {'name': 'Ann'})
        self.assertEqual((outcome.execution.status, outcome.execution.error_code), ('FAILED', 'actions_disabled'))
        self.assertFalse(CapturedLead.objects.filter(conversation=conversation).exists())
        self.assertEqual(agent.available_tools(self.ai(conversation)), [])

    def test_disabled_tool_is_not_offered_or_run(self):
        ToolSetting.objects.create(business=self.business, tool='create_lead', enabled=False)
        self.assertNotIn('create_lead', [s.id for s in agent.available_tools(self.ai())])
        e = engine.request(self.ai(), 'create_lead', {'name': 'Ann'}).execution
        self.assertEqual(e.error_code, 'tool_disabled')

    def test_unknown_tool_and_invalid_arguments_are_recorded_as_failures(self):
        e = engine.request(self.ai(), 'run_sql', {'query': 'DROP TABLE x'}).execution
        self.assertEqual((e.status, e.error_code), ('FAILED', 'unknown_tool'))
        e = engine.request(self.ai(), 'create_lead', {'email': 'nope', 'business_id': self.other_business.pk}).execution
        self.assertEqual((e.status, e.error_code), ('FAILED', 'invalid_arguments'))
        self.assertFalse(CapturedLead.objects.exists())

    def test_receptionist_cannot_reach_beyond_its_conversation(self):
        other = ChatConversation.objects.create(business=self.business)
        other_lead = CapturedLead.objects.create(business=self.business, conversation=other, name='Bob')
        engine.request(self.ai(), 'create_lead', {'name': 'Ann'})
        e = engine.request(self.ai(), 'update_lead', {'lead_id': other_lead.pk, 'name': 'Hacked'}).execution
        self.assertEqual((e.status, e.error_code), ('FAILED', 'out_of_scope'))
        other_lead.refresh_from_db()
        self.assertEqual(other_lead.name, 'Bob')
        # Staff-only tools are never available to the customer-facing AI.
        e = engine.request(self.ai(), 'get_interaction_history', {'conversation_id': other.pk}).execution
        self.assertEqual(e.error_code, 'not_permitted')

    def test_receptionist_sees_only_contact_fields(self):
        engine.request(self.ai(), 'create_lead', {'name': 'Ann'})
        data = engine.request(self.ai(), 'get_lead', {}).for_model()['data']
        self.assertNotIn('assigned_to', data)
        self.assertNotIn('urgency', data)

    def test_tenant_and_business_isolation(self):
        # A team member of another tenant cannot be assigned or notified.
        lead = CapturedLead.objects.create(business=self.business, name='Ann',
                                           conversation=ChatConversation.objects.create(business=self.business))
        e = engine.request(self.staff(self.owner), 'assign_lead', {'lead_id': lead.pk, 'team_member': 'stranger'}).execution
        self.assertEqual(e.error_code, 'unknown_team_member')
        # Staff can't name another business's lead or conversation.
        rival_lead = CapturedLead.objects.create(business=self.other_business, conversation=self.other_conversation)
        e = engine.request(self.staff(), 'update_lead', {'lead_id': rival_lead.pk, 'name': 'X'}).execution
        self.assertEqual(e.error_code, 'not_found')
        e = engine.request(self.staff(), 'get_interaction_history', {'conversation_id': self.other_conversation.pk}).execution
        self.assertEqual(e.error_code, 'not_found')
        # Contexts can't be built across businesses.
        with self.assertRaises(PermissionError):
            ExecutionContext.for_user(self.stranger, self.business)
        with self.assertRaises(PermissionError):
            ExecutionContext.for_user(self.owner, self.business, self.other_conversation)

    def test_failure_rolls_back_and_is_never_success(self):
        engine.request(self.ai(), 'create_lead', {'name': 'Ann'})
        e = engine.request(self.ai(), 'create_follow_up_task', {'task': 'Call', 'due_at': '2001-01-01T10:00:00Z'}).execution
        self.assertEqual((e.status, e.error_code), ('FAILED', 'in_the_past'))
        self.assertIsNone(CapturedLead.objects.get(conversation=self.conversation).follow_up_at)
        self.assertFalse(engine.Outcome(e).for_model()['ok'])

    def test_timeout_undoes_the_handlers_changes(self):
        with patch('receptionist.tools.engine.time.monotonic', side_effect=[0.0, 999.0]):
            e = engine.request(self.ai(), 'create_lead', {'name': 'Ann'}).execution
        self.assertEqual((e.status, e.error_code), ('FAILED', 'timeout'))
        self.assertFalse(CapturedLead.objects.filter(conversation=self.conversation, name='Ann').exists())

    def test_crashing_handler_is_contained(self):
        crashing = replace(registry.get('add_lead_note'), handler=MagicMock(side_effect=RuntimeError('boom')))
        with patch('receptionist.tools.engine.registry.get', return_value=crashing):
            e = engine.request(self.ai(), 'add_lead_note', {'text': 'hi'}).execution
        self.assertEqual((e.status, e.error_code, e.error_message), ('FAILED', 'internal_error', 'The action could not be completed.'))
        self.assertNotIn('boom', json.dumps(engine.Outcome(e).for_model()))

    def test_follow_up_task_sets_real_dashboard_fields(self):
        engine.request(self.ai(), 'create_lead', {'name': 'Ann'})
        e = engine.request(self.ai(), 'create_follow_up_task', {'task': 'Send the quote', 'due_in_hours': 2}).execution
        self.assertEqual(e.status, 'COMPLETED')
        lead = CapturedLead.objects.get(conversation=self.conversation)
        self.assertEqual(lead.recommended_action, 'Send the quote')
        self.assertAlmostEqual((lead.follow_up_at - timezone.now()).total_seconds(), 7200, delta=60)

    def test_note_from_an_action_is_linked_and_visible_on_the_lead(self):
        e = engine.request(self.ai(), 'add_lead_note', {'text': 'Prefers mornings'}).execution
        note = LeadNote.objects.get()
        self.assertEqual((note.execution_id, note.lead_id, note.text), (e.pk, e.lead_id, 'Prefers mornings'))


class RedactionTests(ToolTestCase):

    def test_secrets_and_card_numbers_are_not_stored(self):
        self.assertEqual(engine.redact({'api_key': 'sk-1', 'nested': [{'password': 'p'}], 'text': 'card 4111 1111 1111 1111 ok'}),
                         {'api_key': '[redacted]', 'nested': [{'password': '[redacted]'}], 'text': 'card [redacted number] ok'})
        engine.request(self.ai(), 'add_lead_note', {'text': 'Paid with 4111-1111-1111-1111'})
        e = ToolExecution.objects.get(tool='add_lead_note')
        self.assertNotIn('4111', json.dumps(e.arguments))
        e = engine.request(self.ai(), 'create_lead', {'name': 'Ann', 'password': 'hunter2'}).execution
        self.assertEqual(e.error_code, 'invalid_arguments')
        self.assertNotIn('hunter2', json.dumps(e.arguments))


# ── Idempotency and duplicates ───────────────────────────────────────────

class IdempotencyTests(ToolTestCase):

    def test_identical_request_returns_the_first_execution(self):
        first = engine.request(self.ai(), 'add_lead_note', {'text': 'Wants a cake'})
        second = engine.request(self.ai(), 'add_lead_note', {'text': 'Wants a cake'})
        self.assertEqual(first.execution.pk, second.execution.pk)
        self.assertTrue(second.duplicate)
        self.assertTrue(second.for_model()['repeated_request'])
        self.assertEqual(LeadNote.objects.count(), 1)

    def test_handoff_happens_once_per_conversation_and_notifies_the_team(self):
        with self.captureOnCommitCallbacks(execute=True):
            first = engine.request(self.ai(), 'request_human_handoff', {'reason': 'Wants a person'}).execution
            again = engine.request(self.ai(), 'request_human_handoff', {'reason': 'Different words'})
        self.assertTrue(again.duplicate)
        self.assertEqual(first.status, 'COMPLETED')
        self.conversation.refresh_from_db()
        self.assertEqual(self.conversation.status, 'ESCALATED')
        self.assertEqual(len(self.queued('send_priority_push_notification')), 1)

    def test_same_action_in_another_conversation_is_not_a_duplicate(self):
        other = ChatConversation.objects.create(business=self.business)
        a = engine.request(self.ai(), 'add_lead_note', {'text': 'x'}).execution
        b = engine.request(self.ai(other), 'add_lead_note', {'text': 'x'}).execution
        self.assertNotEqual(a.pk, b.pk)

    def test_lookups_are_never_deduplicated(self):
        engine.request(self.ai(), 'create_lead', {'name': 'Ann'})
        a = engine.request(self.ai(), 'get_lead', {})
        b = engine.request(self.ai(), 'get_lead', {})
        self.assertFalse(b.duplicate)
        self.assertNotEqual(a.execution.pk, b.execution.pk)

    def test_a_finished_execution_never_runs_again(self):
        e = engine.request(self.ai(), 'add_lead_note', {'text': 'x'}).execution
        handler = MagicMock()
        again = engine._run(e, self.ai(), {'text': 'x'}, replace(registry.get('add_lead_note'), handler=handler))
        handler.assert_not_called()
        self.assertEqual(again.status, 'COMPLETED')


# ── Approval workflow ─────────────────────────────────────────────────────

class ApprovalTests(ToolTestCase):

    def request_appointment(self):
        return engine.request(self.ai(), 'create_appointment_request',
                              {'requested_time': 'Friday 3pm', 'service': 'Cake tasting'}).execution

    def test_medium_risk_action_waits_and_notifies_curators(self):
        with self.captureOnCommitCallbacks(execute=True):
            e = self.request_appointment()
        self.assertEqual((e.status, e.approval_required), ('AWAITING_APPROVAL', True))
        self.assertFalse(CapturedLead.objects.filter(action_intent='REQUEST_APPOINTMENT').exists())
        self.assertEqual(len(self.queued('notify_tool_approval')), 1)
        told = engine.Outcome(e).for_model()
        self.assertFalse(told['ok'])
        self.assertIn('Nothing has happened yet', told['summary'])

    def test_approval_runs_it_once_and_appointment_is_never_confirmed(self):
        e = self.request_appointment()
        done = engine.approve(e, self.admin, 'ok').execution
        self.assertEqual((done.status, done.decided_by, done.decision_note), ('COMPLETED', self.admin, 'ok'))
        self.assertFalse(done.result['data']['confirmed'])
        lead = CapturedLead.objects.get(conversation=self.conversation)
        self.assertEqual((lead.action_intent, lead.preferred_time), ('REQUEST_APPOINTMENT', 'Friday 3pm'))
        self.assertIn('not confirmed', lead.internal_notes.get().text)
        with self.assertRaises(engine.DecisionError) as ctx:
            engine.approve(e, self.owner)
        self.assertEqual(ctx.exception.code, 'already_decided')
        self.assertEqual(LeadNote.objects.count(), 1)

    def test_only_owner_or_admin_can_decide_and_the_ai_cannot(self):
        e = self.request_appointment()
        for user in (self.member, self.stranger, None):
            with self.assertRaises(engine.DecisionError) as ctx:
                engine.approve(e, user)
            self.assertEqual(ctx.exception.code, 'forbidden')
        e.refresh_from_db()
        self.assertEqual(e.status, 'AWAITING_APPROVAL')

    def test_rejection_runs_nothing(self):
        e = engine.reject(self.request_appointment(), self.owner, 'Closed that day')
        self.assertEqual((e.status, e.decision_note), ('REJECTED', 'Closed that day'))
        self.assertFalse(CapturedLead.objects.filter(action_intent='REQUEST_APPOINTMENT').exists())
        with self.assertRaises(engine.DecisionError):
            engine.approve(e, self.owner)

    def test_approval_revalidates_current_settings(self):
        e = self.request_appointment()
        ToolSetting.objects.create(business=self.business, tool='create_appointment_request', enabled=False)
        done = engine.approve(e, self.owner).execution
        self.assertEqual((done.status, done.error_code), ('FAILED', 'tool_disabled'))
        self.assertFalse(CapturedLead.objects.filter(action_intent='REQUEST_APPOINTMENT').exists())

    def test_old_requests_expire(self):
        e = self.request_appointment()
        ToolExecution.objects.filter(pk=e.pk).update(created_at=timezone.now() - timedelta(days=8))
        with self.assertRaises(engine.DecisionError) as ctx:
            engine.approve(e, self.owner)
        self.assertEqual(ctx.exception.code, 'expired')
        e.refresh_from_db()
        self.assertEqual(e.status, 'CANCELLED')

    def test_settings_can_require_or_skip_approval_but_never_for_high_risk(self):
        ToolSetting.objects.create(business=self.business, tool='add_lead_note', approval='ALWAYS')
        self.assertEqual(engine.request(self.ai(), 'add_lead_note', {'text': 'x'}).execution.status, 'AWAITING_APPROVAL')
        ToolSetting.objects.create(business=self.business, tool='create_appointment_request', approval='AUTO')
        self.assertEqual(self.request_appointment().status, 'COMPLETED')
        high = ToolSpec('x_high', 'X', 'X', 'X', {}, (), 'HIGH', lambda c, a: {}, 'x', default_approval=True)
        self.assertTrue(engine.approval_required(high, ToolSetting(approval='AUTO')))

    def test_notifying_a_member_without_devices_fails_honestly(self):
        e = engine.request(self.ai(), 'notify_team_member', {'team_member': 'adele', 'message': 'Hot lead'}).execution
        done = engine.approve(e, self.owner).execution
        self.assertEqual((done.status, done.error_code), ('FAILED', 'no_devices'))
        PushSubscription.objects.create(business=self.business, user=self.admin, endpoint='https://push.example/1',
                                        p256dh_key='k', auth_key='a')
        e = engine.request(self.ai(), 'notify_team_member', {'team_member': 'adele@example.com', 'message': 'Again'}).execution
        with self.captureOnCommitCallbacks(execute=True):
            done = engine.approve(e, self.owner).execution
        self.assertEqual(done.status, 'COMPLETED')
        self.assertEqual(len(self.queued('send_team_notification')), 1)

    def test_staff_requests_skip_approval(self):
        lead = CapturedLead.objects.create(business=self.business, name='Ann',
                                           conversation=ChatConversation.objects.create(business=self.business))
        e = engine.request(self.staff(), 'update_lead_status', {'lead_id': lead.pk, 'status': 'CONTACTED'}).execution
        self.assertEqual((e.status, e.actor, e.requested_by), ('COMPLETED', 'USER', self.member))


# ── Agent loop and provider capability ───────────────────────────────────

@patch('receptionist.ai_client._session')
class AgentTests(ToolTestCase):
    MESSAGES = [{'role': 'system', 'content': 'You are Ava.'}, {'role': 'user', 'content': 'Can I come Friday 3pm?'}]

    def test_tool_call_then_final_reply(self, session):
        session.return_value.post.side_effect = [
            tool_call(('create_appointment_request', {'requested_time': 'Friday 3pm'})),
            ok('I have passed your request to the team; they will confirm.')]
        outcome = agent.reply(self.ai(), self.MESSAGES, 'openai/gpt-oss-20b')
        self.assertEqual(outcome.text, 'I have passed your request to the team; they will confirm.')
        e = outcome.executions[0]
        self.assertEqual((e.status, e.provider, e.model), ('AWAITING_APPROVAL', 'groq', 'openai/gpt-oss-20b'))
        first, second = payloads(session)
        self.assertEqual(first['tools'][0]['type'], 'function')
        self.assertIn('never a confirmed booking', first['messages'][0]['content'])
        tool_message = second['messages'][-1]
        self.assertEqual((tool_message['role'], tool_message['tool_call_id']), ('tool', 'call_0'))
        self.assertFalse(json.loads(tool_message['content'])['ok'])

    def test_invalid_arguments_from_the_model_are_returned_as_errors(self, session):
        session.return_value.post.side_effect = [tool_call(('create_lead', '{not json')), ok('Sorry, could you repeat?')]
        outcome = agent.reply(self.ai(), self.MESSAGES, 'openai/gpt-oss-20b')
        self.assertEqual(outcome.executions[0].error_code, 'invalid_arguments')
        told = json.loads(payloads(session)[1]['messages'][-1]['content'])
        self.assertEqual(told['error'], 'invalid_arguments')

    def test_calls_per_round_and_rounds_are_bounded(self, session):
        many = tool_call(*[('add_lead_note', {'text': f'n{i}'}) for i in range(5)])
        session.return_value.post.side_effect = [many, many, ok('Done.')]
        outcome = agent.reply(self.ai(), self.MESSAGES, 'openai/gpt-oss-20b')
        self.assertEqual(outcome.text, 'Done.')
        self.assertEqual(len(payloads(session)), agent.MAX_TOOL_ROUNDS + 1)
        self.assertEqual(payloads(session)[-1]['tool_choice'], 'none')
        self.assertEqual(LeadNote.objects.count(), agent.MAX_TOOL_CALLS_PER_ROUND)  # second round repeats = duplicates
        told = [json.loads(m['content']) for m in payloads(session)[-1]['messages'] if m['role'] == 'tool']
        self.assertEqual(len(told), 10)  # every call is answered, even refused ones
        self.assertEqual(sum(1 for r in told if r.get('error') == 'too_many_actions'), 4)  # 2 per round
        self.assertEqual(sum(1 for r in told if r.get('repeated_request')), 3)  # round 2 repeats round 1

    @override_settings(AI_WORKLOADS={**CHAINS, 'receptionist_chat': [('cerebras', 'gpt-oss-120b'), ('sambanova', 'gpt-oss-120b')]},
                       RECEPTIONIST_FAST_MODEL='gpt-oss-120b')
    def test_models_without_documented_tool_calling_never_get_tools(self, session):
        session.return_value.post.return_value = ok()
        self.assertIsNone(agent.reply(self.ai(), self.MESSAGES, 'gpt-oss-120b'))
        self.assertTrue(all('tools' not in p for p in payloads(session)))
        self.assertFalse(ToolExecution.objects.exists())

    def test_provider_failure_returns_none_so_the_caller_falls_back(self, session):
        session.return_value.post.return_value = MagicMock(status_code=500, headers={})
        self.assertIsNone(agent.reply(self.ai(), self.MESSAGES, 'openai/gpt-oss-20b'))

    def test_hallucinated_tool_name_is_refused(self, session):
        session.return_value.post.side_effect = [tool_call(('issue_refund', {'amount': 500})), ok('The team will help.')]
        outcome = agent.reply(self.ai(), self.MESSAGES, 'openai/gpt-oss-20b')
        self.assertEqual((outcome.executions[0].status, outcome.executions[0].error_code), ('FAILED', 'unknown_tool'))


# ── Chatbot integration ──────────────────────────────────────────────────

@patch('receptionist.services.query_business_knowledge', return_value=CONFIDENT_KB)
@patch('receptionist.ai_client._session')
class ChatbotIntegrationTests(ToolTestCase):

    def test_actions_off_keeps_the_existing_tool_free_path(self, session, _kb):
        self.business.ai_actions_enabled = False
        self.business.save()
        session.return_value.post.return_value = ok('We open at 9am.')
        result = chatbot.answer_question(self.business, self.persona, 'When do you open?', conversation=self.conversation)
        self.assertEqual(result['reply'], 'We open at 9am.')
        self.assertTrue(all('tools' not in p for p in payloads(session)))

    def test_sandbox_never_takes_actions(self, session, _kb):
        session.return_value.post.return_value = ok('We open at 9am.')
        chatbot.answer_question(self.business, self.persona, 'Can I book Friday?')
        self.assertTrue(all('tools' not in p for p in payloads(session)))
        self.assertFalse(ToolExecution.objects.exists())

    def test_ai_handoff_hands_the_conversation_to_a_person(self, session, _kb):
        session.return_value.post.side_effect = [tool_call(('request_human_handoff', {'reason': 'Complex order'})),
                                                 ok('Someone will be with you.')]
        result = chatbot.answer_question(self.business, self.persona, 'I need a custom wedding order', conversation=self.conversation)
        self.assertEqual((result['handoff'], result['reason']), (True, 'ai_handoff'))
        self.conversation.refresh_from_db()
        self.assertEqual(self.conversation.status, 'ESCALATED')

    def test_action_reply_with_weak_knowledge_still_lets_the_customer_request(self, session, kb):
        kb.return_value = []
        session.return_value.post.side_effect = [tool_call(('create_appointment_request', {'requested_time': 'tomorrow 10am'})),
                                                 ok('Thanks - the team will confirm your appointment request.')]
        result = chatbot.answer_question(self.business, self.persona, 'Can I book an appointment tomorrow 10am?',
                                         conversation=self.conversation)
        self.assertFalse(result['handoff'])
        self.assertEqual(ToolExecution.objects.get().status, 'AWAITING_APPROVAL')

    def test_details_saved_then_handoff_does_not_ask_for_them_again(self, session, _kb):
        session.return_value.post.side_effect = [tool_call(('create_lead', {'name': 'Ann', 'email': 'ann@example.com'})),
                                                 ok('HANDOFF')]
        result = chatbot.answer_question(self.business, self.persona, 'I am Ann, ann@example.com, can I book a visit?',
                                         conversation=self.conversation)
        self.assertEqual((result['handoff'], result['reason']), (False, 'contact_info_received'))
        self.assertTrue(result['team_notified'])
        self.assertNotIn('leave your name', result['reply'])

    def test_falls_back_to_the_existing_reply_when_actions_fail(self, session, _kb):
        session.return_value.post.side_effect = [MagicMock(status_code=500, headers={}), MagicMock(status_code=500, headers={}),
                                                 ok('We open at 9am.'), ok('We open at 9am.')]
        result = chatbot.answer_question(self.business, self.persona, 'When do you open?', conversation=self.conversation)
        self.assertEqual(result['reply'], 'We open at 9am.')


# ── API ───────────────────────────────────────────────────────────────────

class ToolAPITests(ToolTestCase):

    def client_for(self, user):
        client = APIClient()
        client.force_authenticate(user)
        return client

    def url(self, path='', business=None):
        return f'/api/receptionist/businesses/{(business or self.business).pk}/{path}'

    def test_members_see_the_catalogue_but_cannot_change_it(self):
        response = self.client_for(self.member).get(self.url('tools/'))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data['can_manage'])
        self.assertEqual(len(response.data['tools']), len(registry.all_tools()))
        member = self.client_for(self.member)
        self.assertEqual(member.put(self.url('tools/'), {'actions_enabled': False}, format='json').status_code, 403)
        self.assertEqual(member.patch(self.url('tools/add_lead_note/'), {'enabled': False}, format='json').status_code, 403)
        self.assertEqual(member.get(self.url('tool-approvals/')).status_code, 403)
        self.assertEqual(member.get(self.url('tool-executions/')).status_code, 403)

    def test_owner_switches_actions_and_tools_with_an_audit_trail(self):
        owner = self.client_for(self.owner)
        response = owner.put(self.url('tools/'), {'actions_enabled': False}, format='json')
        self.assertFalse(response.data['actions_enabled'])
        self.assertEqual(owner.put(self.url('tools/'), {'actions_enabled': 'yes'}, format='json').status_code, 400)
        response = owner.patch(self.url('tools/create_appointment_request/'), {'approval': 'AUTO', 'enabled': True}, format='json')
        tool = next(t for t in response.data['tools'] if t['id'] == 'create_appointment_request')
        self.assertFalse(tool['requires_approval'])
        self.assertEqual(owner.patch(self.url('tools/create_lead/'), {'approval': 'NEVER'}, format='json').status_code, 400)
        self.assertEqual(owner.patch(self.url('tools/run_sql/'), {'enabled': True}, format='json').status_code, 404)
        self.assertEqual(list(AISettingsChange.objects.values_list('action', flat=True).order_by('id')),
                         ['ACTIONS_DISABLED', 'TOOL_UPDATED'])

    def test_business_patch_cannot_switch_actions_on(self):
        self.business.ai_actions_enabled = False
        self.business.save()
        self.client_for(self.owner).patch(self.url(), {'ai_actions_enabled': True}, format='json')
        self.business.refresh_from_db()
        self.assertFalse(self.business.ai_actions_enabled)

    def test_approve_and_reject_through_the_api(self):
        a = engine.request(self.ai(), 'create_appointment_request', {'requested_time': 'Fri 3pm'}).execution
        b = engine.request(self.ai(), 'notify_team_member', {'team_member': 'adele', 'message': 'hi'}).execution
        admin = self.client_for(self.admin)
        pending = admin.get(self.url('tool-approvals/')).data
        self.assertEqual({p['id'] for p in pending}, {str(a.pk), str(b.pk)})
        self.assertEqual(admin.get(self.url('tools/')).data['pending_approvals'], 2)
        response = admin.post(self.url(f'tool-executions/{a.pk}/approve/'), {'note': 'fine'}, format='json')
        self.assertEqual((response.status_code, response.data['status']), (200, 'COMPLETED'))
        self.assertEqual(response.data['decided_by_name'], 'adele')
        self.assertEqual(admin.post(self.url(f'tool-executions/{a.pk}/approve/')).status_code, 409)
        self.assertEqual(admin.post(self.url(f'tool-executions/{b.pk}/reject/')).data['status'], 'REJECTED')
        self.assertEqual(self.client_for(self.member).post(self.url(f'tool-executions/{b.pk}/approve/')).status_code, 403)
        history = admin.get(self.url('tool-executions/?status=completed')).data
        self.assertEqual([h['id'] for h in history], [str(a.pk)])
        self.assertEqual(admin.get(self.url(f'tool-executions/{a.pk}/')).data['lead']['id'], a.lead_id or history[0]['lead']['id'])

    def test_other_businesses_executions_are_invisible(self):
        rival = engine.request(self.ai(self.other_conversation), 'create_appointment_request', {'requested_time': 'Fri'}).execution
        owner = self.client_for(self.owner)
        self.assertEqual(owner.get(self.url(f'tool-executions/{rival.pk}/')).status_code, 404)
        self.assertEqual(owner.post(self.url(f'tool-executions/{rival.pk}/approve/')).status_code, 404)
        self.assertEqual(owner.get(self.url('tool-approvals/', self.other_business)).status_code, 404)
        rival.refresh_from_db()
        self.assertEqual(rival.status, 'AWAITING_APPROVAL')

    def test_there_is_no_endpoint_that_runs_a_tool(self):
        owner = self.client_for(self.owner)
        for path in ('tools/create_lead/', 'tools/create_lead/run/', 'tool-executions/'):
            self.assertIn(owner.post(self.url(path), {'name': 'x'}, format='json').status_code, (404, 405))
        self.assertFalse(ToolExecution.objects.exists())

    def test_anonymous_requests_are_refused(self):
        self.assertIn(APIClient().get(self.url('tools/')).status_code, (401, 403))

    def test_leads_show_internal_notes(self):
        engine.request(self.ai(), 'add_lead_note', {'text': 'Prefers mornings'})
        leads = self.client_for(self.member).get(self.url('leads/')).data
        self.assertEqual(leads[0]['internal_notes'][0]['text'], 'Prefers mornings')
        self.assertTrue(leads[0]['internal_notes'][0]['by_ai'])
