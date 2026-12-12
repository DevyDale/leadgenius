"""
The one execution engine. AI proposes; this module validates, authorises,
asks for approval when required, executes, and records.

    request(context, tool_id, raw_arguments)  -> Outcome
    approve(execution, user)                  -> Outcome   (owner/admin only)
    reject(execution, user, note)             -> execution

Every call produces (or returns) a ToolExecution row:
* unknown tools and invalid arguments are recorded as FAILED with an error
  code, and the model gets a structured error back;
* the idempotency key (unique per business) makes a repeated request
  return the first execution instead of running again - including two
  identical requests racing each other (the constraint decides);
* approved actions are re-validated (tool still registered and enabled,
  arguments still valid, handler's own checks against current data)
  before they run, and run at most once (row lock + status check);
* a handler runs inside a transaction: if it fails or exceeds the tool's
  timeout, its database changes are rolled back and the execution is
  FAILED - a failure is never reported as success.
"""
import hashlib
import json
import logging
import re
import time
import uuid
from dataclasses import dataclass
from datetime import timedelta

from django.db import IntegrityError, OperationalError, connection, transaction
from django.utils import timezone

from .. import roles, timing
from ..models import ToolExecution, ToolSetting
from . import registry
from .context import ExecutionContext
from .handlers import ToolFailure

logger = logging.getLogger(__name__)

APPROVAL_EXPIRY = timedelta(days=7)
MAX_TRANSIENT_RETRIES = 1
_SECRET_KEY = re.compile(r'pass(word)?|secret|token|api[_-]?key|credential|card|cvv|pin\b', re.I)
_CARD_NUMBER = re.compile(r'\b\d(?:[ -]?\d){12,18}\b')


@dataclass
class Outcome:
    execution: ToolExecution
    duplicate: bool = False

    def for_model(self):
        """What the model is told - status and a plain summary, never internals."""
        e = self.execution
        spec = registry.get(e.tool)
        payload = {'tool': e.tool, 'status': e.status.lower()}
        if e.status == 'COMPLETED':
            payload.update(ok=True, summary=e.result.get('summary', ''), data=e.result.get('data', {}))
        elif e.status == 'AWAITING_APPROVAL':
            payload.update(ok=False, summary='Waiting for a team member to approve. Nothing has happened yet.')
        else:
            payload.update(ok=False, error=e.error_code or e.status.lower(), summary=e.error_message or 'This action did not run.')
        if self.duplicate:
            payload['repeated_request'] = True
        if spec and spec.customer_message_hint:
            payload['how_to_tell_the_customer'] = spec.customer_message_hint
        # Communication capabilities (docs/COMMUNICATION_CAPABILITIES.md): the
        # only ways the team can follow up with this customer, from real
        # channel, address and consent records - so the reply cannot promise
        # a call when only an email address is known.
        from ..messaging import capabilities
        options = capabilities.for_execution(e)
        if options is not None:
            payload['contact_options'] = options
        data = (e.result or {}).get('data') if e.status == 'COMPLETED' else None
        delivery = data.get('delivery') if isinstance(data, dict) else None
        if delivery and delivery != 'delivered':
            payload['delivery_note'] = f'Delivery status is "{delivery}": it has not reached anyone yet.'
        return payload


def redact(value):
    """Drop credential-like fields and mask card-like numbers before storing."""
    if isinstance(value, dict):
        return {k: ('[redacted]' if _SECRET_KEY.search(str(k)) else redact(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    if isinstance(value, str):
        return _CARD_NUMBER.sub('[redacted number]', value)
    return value


def tool_setting(business, tool_id):
    return ToolSetting.objects.filter(business=business, tool=tool_id).first()


def approval_required(spec, setting):
    if spec.risk == 'HIGH':
        return True
    if setting is None or setting.approval == 'DEFAULT':
        return spec.default_approval
    return setting.approval == 'ALWAYS'


# Tools whose effect belongs to a specific capability (Milestone 6).
TOOL_CAPABILITY = {
    'create_reservation_request': 'restaurant_reservations',
    # Phase 6 (docs/RESTAURANT_OPERATIONS.md)
    'get_menu': 'restaurant_menu',
    'check_table_availability': 'restaurant_reservations',
    'create_reservation': 'restaurant_reservations',
    'get_reservation_status': 'restaurant_reservations',
    'cancel_reservation': 'restaurant_reservations',
    'reschedule_reservation': 'restaurant_reservations',
    'join_waitlist': 'restaurant_operations',
    'create_order': 'restaurant_orders',
    'create_appointment_request': 'appointment_requests',
    'record_qualification': 'ai_sales_agent',
    'record_support_issue': 'ai_support_agent',
    # Phase 2 (docs/CRM.md)
    'get_sales_summary': 'sales_reports',
    'list_deals': 'deal_management',
    'get_deal': 'deal_management',
    'create_deal_from_lead': 'deal_management',
    'move_deal_stage': 'deal_management',
    'list_follow_ups': 'follow_ups',
    'get_qualification_gaps': 'ai_sales_agent',
    # Phase 3 (docs/AGENT_INTELLIGENCE.md)
    'find_customers': 'customer_management',
    'get_customer_profile': 'customer_management',
    'list_customers_needing_follow_up': 'customer_management',
}


# Phase 6: restaurant tools offered only while the restaurant has the feature on
# (the services refuse anyway; this keeps the AI from being offered them).
RESTAURANT_SWITCHES = {
    'check_table_availability': ('reservations_enabled',),
    'create_reservation': ('reservations_enabled',),
    'reschedule_reservation': ('reservations_enabled',),
    'join_waitlist': ('waitlist_enabled',),
    'create_order': ('orders_enabled', 'online_orders_enabled'),
}


def availability(spec, context, setting=None):
    """None if the context may use the tool, else a reason code."""
    if not spec.available:
        return 'unavailable'
    if context.role not in spec.roles:
        return 'not_permitted'
    if context.allowed_tools is not None and spec.id not in context.allowed_tools:
        return 'not_permitted_for_agent'  # the acting agent was not granted this tool
    if spec.industries and context.business.industry not in spec.industries:
        return 'not_for_this_business'
    # Milestone 6: the business must be entitled to what the tool does
    # (platform/entitlements.py), whoever asks.
    from ..platform import entitlements
    evaluator = entitlements.evaluator_for(context.business)
    capability = TOOL_CAPABILITY.get(spec.id)
    if capability and not evaluator.allowed(capability):
        return 'not_in_plan'
    switch = RESTAURANT_SWITCHES.get(spec.id)
    if switch:
        from ..restaurant import config as restaurant_config
        settings = restaurant_config.get(context.business)
        if not all(getattr(settings, name) for name in switch):
            return 'feature_off'
    if context.actor == 'RECEPTIONIST':
        if not evaluator.allowed('ai_actions'):
            return 'not_in_plan'
        if not context.business.ai_actions_enabled:
            return 'actions_disabled'
        if setting is not None and not setting.enabled:
            return 'tool_disabled'
        if context.conversation is None:
            return 'no_conversation'
        if context.conversation.business_id != context.business.pk:
            return 'not_permitted'
    if context.actor in ('USER', 'STAFF_AGENT') and roles.business_role(context.user, context.business) is None:
        return 'not_permitted'
    if context.actor == 'STAFF_AGENT' and setting is not None and not setting.enabled:
        return 'tool_disabled'
    if spec.needs_conversation and context.conversation is None:
        return 'no_conversation'
    return None


def _key(context, spec, args, explicit):
    if explicit:
        return hashlib.sha256(f'explicit|{explicit}'.encode()).hexdigest()
    if spec.idempotency == 'none' or context.conversation is None:
        return uuid.uuid4().hex
    scope = '' if spec.idempotency == 'conversation_once' else json.dumps(args, sort_keys=True, default=str)
    raw = f'{context.business.pk}|{context.conversation.pk}|{spec.id}|{scope}'
    return hashlib.sha256(raw.encode()).hexdigest()


def _record_rejected_request(context, tool_id, raw_args, code, message, risk='HIGH'):
    return ToolExecution.objects.create(
        tenant=context.tenant, business=context.business, conversation=context.conversation,
        tool=str(tool_id)[:60], arguments=redact(raw_args if isinstance(raw_args, dict) else {'raw': str(raw_args)[:500]}),
        risk=risk, actor=context.actor, requested_by=context.user, provider=context.provider, model=context.model,
        ai_request_id=context.ai_request_id, agent=context.agent, status='FAILED', error_code=code, error_message=message[:300],
        idempotency_key=uuid.uuid4().hex, finished_at=timezone.now())


@timing.timed('tools')
def request(context, tool_id, raw_arguments, idempotency_key=None):
    spec = registry.get(tool_id) if isinstance(tool_id, str) else None
    if spec is None:
        return Outcome(_record_rejected_request(context, tool_id, raw_arguments, 'unknown_tool',
                                                'That action does not exist.'))
    setting = tool_setting(context.business, spec.id)
    reason = availability(spec, context, setting)
    if reason:
        return Outcome(_record_rejected_request(context, spec.id, raw_arguments, reason,
                                                'This action is not available here.', spec.risk))
    try:
        args = registry.validate_arguments(spec, raw_arguments)
    except registry.ToolArgumentError as exc:
        return Outcome(_record_rejected_request(context, spec.id, raw_arguments, 'invalid_arguments',
                                                f'Invalid details: {exc}', spec.risk))
    needs_approval = approval_required(spec, setting) and context.actor != 'USER'
    key = _key(context, spec, args, idempotency_key)
    try:
        with transaction.atomic():
            execution = ToolExecution.objects.create(
                tenant=context.tenant, business=context.business, conversation=context.conversation, tool=spec.id,
                arguments=redact(args), risk=spec.risk, actor=context.actor, requested_by=context.user,
                provider=context.provider, model=context.model, ai_request_id=context.ai_request_id, agent=context.agent,
                approval_required=needs_approval, status='AWAITING_APPROVAL' if needs_approval else 'REQUESTED',
                idempotency_key=key)
    except IntegrityError:
        existing = ToolExecution.objects.get(business=context.business, idempotency_key=key)
        return Outcome(existing, duplicate=True)
    if needs_approval:
        if context.conversation is not None:
            from ..models import CapturedLead
            lead_id = CapturedLead.objects.filter(conversation=context.conversation).values_list('pk', flat=True).first()
            if lead_id:
                ToolExecution.objects.filter(pk=execution.pk).update(lead_id=lead_id)
        from .. import tasks
        transaction.on_commit(lambda: tasks.enqueue(tasks.notify_tool_approval, str(execution.pk)))
        execution.refresh_from_db()
        return Outcome(execution)
    return Outcome(_run(execution, context, args, spec))


def _run(execution, context, args, spec):
    """Execute once. Status changes and the handler's effects commit together."""
    for attempt in range(MAX_TRANSIENT_RETRIES + 1):
        try:
            with transaction.atomic():
                locked = ToolExecution.objects.select_for_update().get(pk=execution.pk)
                if locked.status not in ('REQUESTED', 'APPROVED'):
                    return locked  # already run (or cancelled) by someone else
                locked.status, locked.started_at = 'RUNNING', timezone.now()
                locked.attempts += 1
                started = time.monotonic()
                try:
                    with transaction.atomic():  # the handler's own savepoint
                        if connection.vendor == 'postgresql':
                            with connection.cursor() as cursor:
                                cursor.execute('SET LOCAL statement_timeout = %s', [int(spec.timeout_seconds * 1000)])
                        context._lead_cache['execution_id'] = locked.pk
                        result = spec.handler(context, args)
                        if time.monotonic() - started > spec.timeout_seconds:
                            raise ToolFailure('timeout', 'The action took too long and was undone.')
                    lead = result.get('lead')
                    locked.lead = lead or locked.lead
                    locked.result = redact({'summary': result.get('summary', ''), 'data': result.get('data', {})})
                    locked.status = 'COMPLETED'
                except ToolFailure as failure:
                    locked.status, locked.error_code, locked.error_message = 'FAILED', failure.code, failure.message[:300]
                locked.finished_at = timezone.now()
                if connection.vendor == 'postgresql':
                    with connection.cursor() as cursor:
                        cursor.execute('SET LOCAL statement_timeout = 0')
                locked.save()
                return locked
        except OperationalError as exc:
            if 'statement timeout' in str(exc).lower() or attempt >= MAX_TRANSIENT_RETRIES:
                logger.warning('Tool %s failed (%s)', spec.id, exc.__class__.__name__)
                code = 'timeout' if 'statement timeout' in str(exc).lower() else 'database_unavailable'
                return _mark_failed(execution, code, 'The action could not be completed.')
        except Exception:
            logger.exception('Tool %s crashed', spec.id)
            return _mark_failed(execution, 'internal_error', 'The action could not be completed.')
    return _mark_failed(execution, 'internal_error', 'The action could not be completed.')


def _mark_failed(execution, code, message):
    ToolExecution.objects.filter(pk=execution.pk, status__in=('REQUESTED', 'APPROVED', 'RUNNING')).update(
        status='FAILED', error_code=code, error_message=message, finished_at=timezone.now(), updated_at=timezone.now())
    return ToolExecution.objects.get(pk=execution.pk)


class DecisionError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


EXPIRED_MESSAGE = 'The request expired before anyone approved it.'


def _decide(execution, user):
    """Lock a pending execution for a decision. Call inside atomic(); returns
    None when it had expired (and marks it CANCELLED - the caller commits
    that, then reports the expiry)."""
    if not roles.can_manage_ai(user, execution.business):
        raise DecisionError('forbidden', 'Only the business owner or an admin can approve AI actions.')
    locked = ToolExecution.objects.select_for_update().get(pk=execution.pk)
    if locked.status != 'AWAITING_APPROVAL':
        raise DecisionError('already_decided', 'This action has already been decided.')
    if locked.created_at < timezone.now() - APPROVAL_EXPIRY:
        locked.status, locked.error_code = 'CANCELLED', 'expired'
        locked.error_message, locked.finished_at = EXPIRED_MESSAGE, timezone.now()
        locked.save()
        return None
    return locked


def approve(execution, user, note=''):
    """Approve and run. Re-validates against current data first."""
    with transaction.atomic():
        locked = _decide(execution, user)
        if locked is not None:
            locked.status, locked.decided_by, locked.decided_at = 'APPROVED', user, timezone.now()
            locked.decision_note = (note or '')[:500]
            locked.save()
    if locked is None:
        raise DecisionError('expired', EXPIRED_MESSAGE)
    spec = registry.get(locked.tool)
    context = None
    failure = None
    if spec is None or not spec.available:
        failure = ('unavailable', 'This action is no longer available.')
    else:
        setting = tool_setting(locked.business, spec.id)
        if setting is not None and not setting.enabled:
            failure = ('tool_disabled', 'This action has been turned off since it was requested.')
        else:
            try:
                args = registry.validate_arguments(spec, locked.arguments)
                context = ExecutionContext.for_execution(locked, user)
                if spec.needs_conversation and context.conversation is None:
                    failure = ('no_conversation', 'The conversation no longer exists.')
            except registry.ToolArgumentError as exc:
                failure = ('invalid_arguments', f'The request is no longer valid: {exc}')
    if failure:
        return Outcome(_mark_failed(locked, *failure))
    return Outcome(_run(locked, context, args, spec))


def reject(execution, user, note=''):
    with transaction.atomic():
        locked = _decide(execution, user)
        if locked is not None:
            locked.status, locked.decided_by, locked.decided_at = 'REJECTED', user, timezone.now()
            locked.decision_note, locked.finished_at = (note or '')[:500], timezone.now()
            locked.save()
    if locked is None:
        raise DecisionError('expired', EXPIRED_MESSAGE)
    return locked
