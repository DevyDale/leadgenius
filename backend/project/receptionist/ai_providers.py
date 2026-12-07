"""
The one stable interface the rest of LeadGenius calls for AI text:
generate_chat_response(task, messages, ...) and generate_structured(...).

Callers never choose a provider or handle fallback themselves. For each
request this module:

1. asks ai_policy.plan for the eligible models, in order (business
   preference, the task's configured chain, explicitly approved opt-in
   providers) - providers the business has not approved are never in it;
2. calls them through ai_client.complete, one at a time, within a
   per-task deadline and a hard attempt ceiling;
3. classifies each failure (ai_client.ERROR_CLASSES) to decide what next:
     authentication / account       -> skip the provider and open its
                                       circuit for a while (bad key, billing)
     configuration (HTTP 400/422)   -> skip the provider for this request
     outage (5xx, connection)       -> skip the provider for this request
     rate_limit / timeout           -> next model; background tasks may
                                       retry the same model once, with
                                       exponential backoff
     model_unavailable / invalid    -> next model
4. records usage for every attempt (ai_usage, off the request path).

It returns None when nothing succeeded - callers already have safe
behaviour for that (handoff message, empty extraction, template fill) -
and never invents content or exposes provider errors to customers.

`task` may be a task profile id (ai_registry.TASK_PROFILES), one of the
original workload names (receptionist_chat, background_extraction,
background_generation) or any chain configured in settings.AI_WORKLOADS.
"""
import json
import logging
import re
import time
import uuid
from contextvars import ContextVar
from dataclasses import dataclass, field

from django.conf import settings
from django.core.cache import cache

from . import ai_client, ai_policy, ai_registry, ai_usage, timing

logger = logging.getLogger(__name__)

# A hard ceiling independent of how long settings.AI_WORKLOADS happens to
# make a chain - prevents a misconfiguration from turning into a retry
# storm against every provider LeadGenius knows about.
MAX_ATTEMPTS_PER_REQUEST = ai_policy.MAX_ATTEMPTS_PER_REQUEST

AUTH_CIRCUIT_SECONDS = 300
FAILURE_CIRCUIT_SECONDS = 30
FAILURES_BEFORE_CIRCUIT = 3
FAILURE_WINDOW_SECONDS = 60
RATE_LIMIT_CIRCUIT_MAX_SECONDS = 120
BACKOFF_BASE_SECONDS = 0.5
MIN_ATTEMPT_SECONDS = 3.0
_SKIP_PROVIDER = {'authentication', 'account', 'configuration', 'outage'}
_RETRY_SAME = {'rate_limit', 'timeout'}

_last = ContextVar('ai_last_result', default=None)
_sleep = time.sleep


@dataclass
class AIResult:
    text: str | None
    task: str
    request_id: str
    provider: str | None = None
    model: str | None = None
    status: str = 'not_used'
    error_class: str | None = None
    attempts: list = field(default_factory=list)
    excluded: list = field(default_factory=list)
    tool_calls: list = field(default_factory=list)

    @property
    def ok(self):
        return self.text is not None


def last_result():
    """The most recent AIResult in this context (diagnostics only)."""
    return _last.get()


def _note_failure(provider, model, state):
    error = state.get('error_class')
    if error in ('authentication', 'account'):
        cache.set(f'ai-circuit:{provider}:*', error, AUTH_CIRCUIT_SECONDS)
    elif error == 'rate_limit':
        seconds = min(RATE_LIMIT_CIRCUIT_MAX_SECONDS, max(5, int(state.get('retry_after') or FAILURE_CIRCUIT_SECONDS)))
        cache.set(f'ai-circuit:{provider}:{model}', 'rate_limit', seconds)
    elif error in ('outage', 'timeout'):
        key = f'ai-failures:{provider}:{model}'
        cache.add(key, 0, FAILURE_WINDOW_SECONDS)
        try:
            failures = cache.incr(key)
        except ValueError:
            failures = 1
        if failures >= FAILURES_BEFORE_CIRCUIT:
            cache.set(f'ai-circuit:{provider}:{model}', error, FAILURE_CIRCUIT_SECONDS)
            cache.delete(key)


def _note_success(provider, model):
    cache.delete(f'ai-failures:{provider}:{model}')


@timing.timed('ai')
def run(task, messages, max_tokens=300, primary_model=None, *, business=None, tenant=None,
        json_output=False, temperature=0.4, tools=None, tool_choice=None):
    """Route one request. Returns an AIResult (text None on failure).
    With tools, only models documenting tool calling are eligible, and the
    result may carry tool_calls (text may then be empty)."""
    profile = ai_registry.profile_for(task)
    request_id = uuid.uuid4()
    result = AIResult(None, profile.id, str(request_id))
    started = time.monotonic()
    candidates, excluded = ai_policy.plan(task, business=business, tenant=tenant, primary_model=primary_model,
                                          requires=('tool_calling',) if tools is not None else ())
    result.excluded = excluded
    records = []
    skipped_providers = set()
    attempt = 0
    for index, candidate in enumerate(candidates):
        if candidate.provider in skipped_providers:
            result.excluded.append((candidate.provider, candidate.model, 'provider_failed_this_request'))
            continue
        tries = 0
        while attempt < MAX_ATTEMPTS_PER_REQUEST:
            remaining = profile.deadline_seconds - (time.monotonic() - started)
            if remaining < MIN_ATTEMPT_SECONDS:
                result.excluded.append((candidate.provider, candidate.model, 'deadline'))
                break
            attempt += 1
            tries += 1
            default_timeout = getattr(settings, 'RECEPTIONIST_AI_TIMEOUT_SECONDS', 5.0)
            timeout = None if remaining - 2 >= default_timeout else max(1.0, remaining - 2)
            use_json = json_output and candidate.info.json_mode is True
            reply = ai_client.complete(candidate.model, messages, max_tokens, provider=candidate.provider,
                                       json_mode=use_json, temperature=temperature, timeout=timeout,
                                       tools=tools, tool_choice=tool_choice)
            if tools is not None and reply is not None:
                text, result.tool_calls = reply['content'], reply['tool_calls']
            else:
                text = reply
            state = dict(ai_client.status())
            served_model = state.get('model') or candidate.model
            records.append(ai_usage.build_record(
                request_id=request_id, attempt=attempt, task=profile.id, provider=candidate.provider,
                model=served_model, state=state, is_fallback=index > 0 or tries > 1,
                business=business, tenant=tenant))
            result.attempts.append((candidate.provider, served_model, state.get('status')))
            result.status, result.error_class = state.get('status'), state.get('error_class')
            if reply:
                _note_success(candidate.provider, served_model)
                result.text, result.provider, result.model = text, candidate.provider, served_model
                break
            _note_failure(candidate.provider, served_model, state)
            error = state.get('error_class')
            if error in _SKIP_PROVIDER:
                skipped_providers.add(candidate.provider)
            if (error in _RETRY_SAME and tries <= profile.max_retries_same_model
                    and attempt < MAX_ATTEMPTS_PER_REQUEST):
                _sleep(BACKOFF_BASE_SECONDS * (2 ** (tries - 1)))
                continue
            break
        if result.text is not None or attempt >= MAX_ATTEMPTS_PER_REQUEST:
            break

    ai_usage.flush(records)
    if result.text is None:
        if not result.attempts:
            if any(r == 'not_approved' for _, _, r in excluded) and not any(
                    r in ('temporarily_unavailable', 'deadline') for _, _, r in excluded):
                result.status = 'no_approved_provider'
            elif any(r == 'temporarily_unavailable' for _, _, r in excluded):
                result.status = 'temporarily_unavailable'
            else:
                result.status = 'not_configured'
            result.error_class = 'configuration' if result.status != 'temporarily_unavailable' else 'outage'
            # Nothing was called, so make the per-request status say why.
            ai_client.record_status(result.status, result.error_class)
        if result.attempts:
            logger.warning('AI %s: every provider failed - %s', task, result.attempts)
        else:
            logger.warning('AI %s: no eligible provider (%s)', task,
                           ', '.join(f'{p}/{m}: {r}' for p, m, r in excluded) or 'none configured')
    elif len(result.attempts) > 1:
        logger.info('AI %s: recovered via %s/%s after %s', task, result.provider, result.model, result.attempts[:-1])
    _last.set(result)
    return result


def generate_chat_response(workload, messages, max_tokens=300, primary_model=None, *, business=None, tenant=None,
                           json_output=False, temperature=0.4):
    """
    Text of the first successful reply, or None. primary_model overrides
    the model used for a chain step configured with model=None (the
    receptionist_chat Groq step: chatbot.py decides which Groq model a
    reply needs; every later step uses its own configured model).
    Pass business (or tenant, for tenant-wide work) so provider approval and
    usage accounting apply to the right customer.
    """
    return run(workload, messages, max_tokens, primary_model, business=business, tenant=tenant,
               json_output=json_output, temperature=temperature).text


# ── Structured output ─────────────────────────────────────────────────────

class StructuredOutputError(ValueError):
    pass


def parse_json_object(text):
    """The first JSON object in a model reply (tolerates code fences)."""
    if not isinstance(text, str):
        raise StructuredOutputError('no text')
    match = re.search(r'\{.*\}', text, re.DOTALL)
    if not match:
        raise StructuredOutputError('no JSON object')
    try:
        data = json.loads(match.group())
    except json.JSONDecodeError as exc:
        raise StructuredOutputError('invalid JSON') from exc
    if not isinstance(data, dict):
        raise StructuredOutputError('not an object')
    return data


def validate_schema(data, schema):
    """schema: {field: {'type': str|bool|int, 'choices': [...], 'max_length': n, 'default': v}}.
    Unknown keys are dropped; wrong types and values outside choices fall
    back to the default - the model's output is untrusted."""
    clean = {}
    for name, rule in schema.items():
        expected = rule.get('type', str)
        default = rule.get('default', '' if expected is str else None)
        value = data.get(name, default)
        if expected is int and isinstance(value, str) and value.strip().lstrip('-').isdigit():
            value = int(value.strip())
        if expected is bool and isinstance(value, str) and value.lower() in ('true', 'false'):
            value = value.lower() == 'true'
        if expected is str and isinstance(value, (int, float)) and not isinstance(value, bool):
            value = str(value)  # e.g. a phone number returned as a number
        if value is None or not isinstance(value, expected) or (expected is int and isinstance(value, bool)):
            value = default
        if expected is str and isinstance(value, str):
            value = value.strip()[: rule.get('max_length', 2000)]
        if 'choices' in rule and value not in rule['choices']:
            value = default
        if expected is int and isinstance(value, int):
            value = max(rule.get('min', value), min(rule.get('max', value), value))
        clean[name] = value
    return clean


def generate_structured(task, messages, schema, max_tokens=300, *, business=None, tenant=None):
    """A validated dict following `schema`, or None when no model produced
    usable JSON. JSON mode is requested only from models that document it;
    every reply is parsed and validated either way."""
    text = generate_chat_response(task, messages, max_tokens, business=business, tenant=tenant, json_output=True)
    if not text:
        return None
    try:
        return validate_schema(parse_json_object(text), schema)
    except StructuredOutputError:
        logger.warning('AI %s returned output that is not the expected JSON', task)
        return None
