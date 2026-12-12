"""
Fast, bounded AI-provider calls with explicit failure reporting, per-
provider connection reuse, and a per-provider/model circuit breaker.

Originally Groq-only; generalized to any OpenAI-compatible provider (see
PROVIDERS below) so receptionist/ai_providers.py can route different
LeadGenius workloads to different providers without duplicating this
request/retry/circuit-breaker logic. Calling complete(...) with no
`provider` argument is unchanged from before - still Groq, still the
exact same model-unavailable-only retry behavior - so every existing
caller/test keeps working as-is.
"""
import hashlib
import logging
import threading
import time
from contextvars import ContextVar

import requests
from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)
_state = ContextVar('receptionist_ai_state', default=None)
_sessions = threading.local()

# Every provider here exposes an OpenAI-compatible POST {base_url}/chat/
# completions with `Authorization: Bearer <key>` - confirmed against each
# provider's current docs (not assumed) before relying on it:
#   Groq:      https://console.groq.com (already in production use)
#   Cerebras:  https://inference-docs.cerebras.ai/resources/openai
#   SambaNova: https://docs-legacy.sambanova.ai/sambastudio/latest/open-ai-api.html
#   Gemini:    https://ai.google.dev/gemini-api/docs/openai
# One request shape, parameterized by base_url/key, rather than bespoke
# per-provider client code - see receptionist/ai_providers.py for which
# LeadGenius workload uses which provider/model and why.
PROVIDERS = {
    'groq': {'base_url': 'https://api.groq.com/openai/v1', 'key_setting': 'GROQ_API_KEY'},
    'cerebras': {'base_url': 'https://api.cerebras.ai/v1', 'key_setting': 'CEREBRAS_API_KEY'},
    'sambanova': {'base_url': 'https://api.sambanova.ai/v1', 'key_setting': 'SAMBANOVA_API_KEY'},
    'gemini': {'base_url': 'https://generativelanguage.googleapis.com/v1beta/openai', 'key_setting': 'GEMINI_API_KEY'},
    # Milestone 3: opt-in providers. Each business must approve them before
    # any of its data is sent (ai_policy); neither is live-tested until its
    # credentials are supplied (see docs/AI_PROVIDERS.md).
    'openai': {'base_url': 'https://api.openai.com/v1', 'key_setting': 'OPENAI_API_KEY'},
    'anthropic': {'base_url': 'https://api.anthropic.com/v1', 'key_setting': 'ANTHROPIC_API_KEY', 'api': 'anthropic'},
}

ANTHROPIC_VERSION = '2023-06-01'

# OpenAI's reasoning families (GPT-5 and later, o-series). Checked against
# developers.openai.com/api/docs/models (2026-12-07): every GPT-6 model is a
# reasoning model whose default effort is "medium" - slow and costly for a
# short customer reply, and on Chat Completions GPT-6 Luna supports function
# calling only with reasoning_effort "none". The model pages do not document
# temperature, so LeadGenius does not send it to these models.
_OPENAI_REASONING_PREFIXES = ('gpt-5', 'gpt-6', 'o1', 'o3', 'o4')
# Models the API documents as rejecting reasoning_effort "none".
_OPENAI_EFFORT_FLOOR = {'gpt-6.2-sol': 'low'}


def openai_reasoning_model(model):
    return (model or '').startswith(_OPENAI_REASONING_PREFIXES)


def openai_reasoning_effort(model):
    """The reasoning_effort LeadGenius sends to an OpenAI reasoning model."""
    effort = (getattr(settings, 'AI_OPENAI_REASONING_EFFORT', 'none') or 'none').strip()
    if effort == 'none' and model in _OPENAI_EFFORT_FLOOR:
        return _OPENAI_EFFORT_FLOOR[model]
    return effort

# What kind of failure each status is, so the router can decide whether to
# retry the same model, move to another model, or skip the provider.
ERROR_CLASSES = {
    'ok': None,
    'not_used': None,
    'unknown_provider': 'configuration',
    'not_configured': 'configuration',
    'bad_request': 'configuration',
    'unsupported_capability': 'configuration',
    'invalid_credentials': 'authentication',
    'access_denied': 'authentication',
    'payment_required': 'account',
    'rate_limited': 'rate_limit',
    'timeout': 'timeout',
    'connection_error': 'outage',
    'provider_error': 'outage',
    'model_unavailable': 'model_unavailable',
    'empty_or_incomplete_response': 'invalid_response',
    'invalid_response': 'invalid_response',
}

_EMPTY_STATE = {'status': 'not_used', 'provider': None, 'model': None, 'elapsed_ms': 0,
                'error_class': None, 'usage': None, 'retry_after': None, 'http_status': None}


def reset_status():
    _state.set(dict(_EMPTY_STATE))


def status():
    return _state.get() or dict(_EMPTY_STATE)


def record_status(state, error_class):
    """Set the per-request status when the router decided without calling
    any provider (none configured, none approved, all circuits open)."""
    _state.set({**dict(_EMPTY_STATE), 'status': state, 'error_class': error_class})


def public_status():
    """The status fields safe to return to a dashboard client."""
    state = status()
    return {key: state.get(key) for key in ('status', 'provider', 'model', 'elapsed_ms')}


def _usage(data, api):
    """Token usage exactly as the provider reported it, or None."""
    usage = data.get('usage') if isinstance(data, dict) else None
    if not isinstance(usage, dict):
        return None
    if api == 'anthropic':
        inp, out = usage.get('input_tokens'), usage.get('output_tokens')
        total = inp + out if isinstance(inp, int) and isinstance(out, int) else None
    else:
        inp, out, total = usage.get('prompt_tokens'), usage.get('completion_tokens'), usage.get('total_tokens')
    if not isinstance(inp, int) or not isinstance(out, int):
        return None
    return {'input_tokens': inp, 'output_tokens': out, 'total_tokens': total if isinstance(total, int) else inp + out}


def _retry_after(response):
    try:
        value = float(response.headers.get('retry-after'))
        return value if 0 <= value <= 3600 else None
    except (TypeError, ValueError, AttributeError):
        return None


def _error_code(response):
    try:
        error = (response.json() or {}).get('error', {})
    except (ValueError, AttributeError, TypeError):
        return None
    return (error.get('code') or error.get('type')) if isinstance(error, dict) else None


def _anthropic_payload(model, messages, max_tokens, temperature):
    system = '\n\n'.join(m['content'] for m in messages if m.get('role') == 'system')
    turns = []
    for message in messages:
        role = message.get('role')
        if role not in ('user', 'assistant'):
            continue
        if turns and turns[-1]['role'] == role:
            turns[-1]['content'] += '\n\n' + message['content']
        else:
            turns.append({'role': role, 'content': message['content']})
    payload = {'model': model, 'max_tokens': max_tokens, 'messages': turns, 'temperature': temperature}
    if system:
        payload['system'] = system
    return payload


def _anthropic_text(data):
    blocks = data['content']
    text = ''.join(block.get('text', '') for block in blocks if block.get('type') == 'text')
    incomplete = data.get('stop_reason') == 'max_tokens'
    return text, incomplete


def _session():
    if not hasattr(_sessions, 'http'):
        _sessions.http = requests.Session()
    return _sessions.http


def complete(model, messages, max_tokens=300, provider='groq', fallback_model=None, *,
             json_mode=False, temperature=0.4, timeout=None, tools=None, tool_choice=None):
    """
    provider defaults to 'groq' for full backward compatibility - every
    pre-existing call site (receptionist/chatbot.py) behaves exactly as
    before. fallback_model, when given, is retried ONLY when the
    provider itself reports the first model is unavailable/decommissioned
    (never for rate-limits/5xx/timeouts - those are the caller's cue to
    move to a different PROVIDER instead, see ai_providers.py's
    generate_chat_response, not retry the same one).

    json_mode asks an OpenAI-compatible provider for a JSON object - only
    pass it for models the registry documents as supporting it. timeout
    overrides the read timeout (the router shortens it near a deadline).
    status() afterwards also carries error_class, the provider-reported
    token usage (None when not reported) and Retry-After.

    tools (OpenAI-format function definitions) switches the return value to
    {'content': str, 'tool_calls': [{'id', 'name', 'arguments'}]} (or None
    on failure). Only the OpenAI-compatible adapter sends tools; the router
    offers them only to models whose registry entry documents tool calling.
    """
    started = time.perf_counter()
    cfg = PROVIDERS.get(provider)

    def finish(state, selected=model, usage=None, retry_after=None, http_status=None):
        _state.set({'status': state, 'provider': provider, 'model': selected,
                     'elapsed_ms': round((time.perf_counter()-started)*1000),
                     'error_class': ERROR_CLASSES.get(state, 'outage'), 'usage': usage,
                     'retry_after': retry_after, 'http_status': http_status})

    if cfg is None:
        finish('unknown_provider')
        return None
    key = getattr(settings, cfg['key_setting'], None)
    if not key:
        finish('not_configured')
        return None
    identity = hashlib.sha256(key.encode()).hexdigest()[:16]
    # Groq's own model-unavailable fallback defaults exactly as before
    # (RECEPTIONIST_FALLBACK_MODEL) when the caller doesn't specify one;
    # other providers have no equivalent configured default, so they get
    # none unless a caller explicitly asks for one.
    if fallback_model is None and provider == 'groq':
        fallback_model = getattr(settings, 'RECEPTIONIST_FALLBACK_MODEL', 'openai/gpt-oss-120b')
    candidates = list(dict.fromkeys([model, fallback_model])) if fallback_model else [model]
    api = cfg.get('api', 'openai')
    if tools is not None and api != 'openai':
        finish('unsupported_capability')
        return None
    for selected in candidates:
        if cache.get(f'ai-unavailable:{provider}:{identity}:{selected}'):
            continue
        if api == 'anthropic':
            payload = _anthropic_payload(selected, messages, max_tokens, temperature)
            url = f"{cfg['base_url']}/messages"
            headers = {'x-api-key': key, 'anthropic-version': ANTHROPIC_VERSION}
        else:
            payload = {'model': selected, 'messages': messages, 'temperature': temperature, 'max_completion_tokens': max_tokens}
            if 'gpt-oss-' in selected:
                # Matches bare "gpt-oss-120b" too (Cerebras/SambaNova's own
                # naming - confirmed via each provider's live /v1/models list,
                # not Groq's "openai/gpt-oss-120b" convention), not just the
                # openai/-prefixed form.
                # Output budget includes reasoning; a tiny budget can yield an empty answer.
                payload.update(reasoning_effort='low', max_completion_tokens=max(512, max_tokens))
                if provider == 'groq':
                    # Groq-only parameter: Cerebras rejects it outright (HTTP 400
                    # "include_reasoning is unsupported", checked live 2026-12-03),
                    # which silently disabled the Cerebras fallback before Milestone 3.
                    payload['include_reasoning'] = False
            if provider == 'gemini' and selected.startswith('gemini-2.5'):
                # Thinking off: measured live 2026-12-06 at ~1.5-1.9 s per call
                # with tool calling still correct; with thinking on, replies take
                # several seconds longer for no gain on short customer answers.
                payload['reasoning_effort'] = 'none'
            if provider == 'openai' and openai_reasoning_model(selected):
                payload.pop('temperature', None)
                payload['reasoning_effort'] = openai_reasoning_effort(selected)
            if json_mode:
                payload['response_format'] = {'type': 'json_object'}
            if tools is not None:
                payload['tools'] = tools
                payload['tool_choice'] = tool_choice or 'auto'
            url = f"{cfg['base_url']}/chat/completions"
            headers = {'Authorization': f'Bearer {key}'}
        read_timeout = timeout if timeout is not None else getattr(settings, 'RECEPTIONIST_AI_TIMEOUT_SECONDS', 5.0)
        try:
            response = _session().post(url, headers=headers, json=payload, timeout=(2, read_timeout))
            if response.status_code in (400, 404):
                error = (response.json() or {}).get('error', {})
                error = error if isinstance(error, dict) else {}
                code = error.get('code') or error.get('type')
                if code in ('model_not_found', 'model_decommissioned') or (api == 'anthropic' and code == 'not_found_error'):
                    cache.set(f'ai-unavailable:{provider}:{identity}:{selected}', True, 300)
                    finish('model_unavailable', selected, http_status=response.status_code)
                    continue
            if response.status_code == 429 and _error_code(response) == 'insufficient_quota':
                # OpenAI reports an exhausted balance as 429 insufficient_quota:
                # an account problem (skip the provider for a while), not a
                # rate limit worth retrying.
                finish('payment_required', selected, http_status=429)
                logger.warning('AI request failed: %s has no remaining quota (%s)', provider, selected)
                return None
            if response.status_code != 200:
                failure = {401: 'invalid_credentials', 402: 'payment_required', 403: 'access_denied', 429: 'rate_limited',
                           400: 'bad_request', 422: 'bad_request', 413: 'bad_request'}.get(response.status_code, 'provider_error')
                finish(failure, selected, retry_after=_retry_after(response) if failure == 'rate_limited' else None,
                       http_status=response.status_code)
                # Never log the request, headers or key - status and model only.
                logger.warning('AI request failed: %s HTTP %s (%s)', provider, response.status_code, selected)
                return None
            data = response.json()
            usage = _usage(data, api)
            if api == 'anthropic':
                content, incomplete = _anthropic_text(data)
            else:
                choice = data['choices'][0]
                # A reply that only calls tools omits "content" entirely (Groq).
                content = choice['message'].get('content')
                incomplete = choice.get('finish_reason') == 'length'
                if tools is not None:
                    calls = [{'id': str(call.get('id') or ''), 'name': str(call['function']['name']),
                              'arguments': call['function'].get('arguments') or '{}'}
                             for call in (choice['message'].get('tool_calls') or [])]
                    text = content.strip() if isinstance(content, str) else ''
                    if incomplete or (not calls and not text):
                        finish('empty_or_incomplete_response', selected, usage=usage, http_status=200)
                        return None
                    finish('ok', selected, usage=usage, http_status=200)
                    return {'content': text, 'tool_calls': calls}
            if not isinstance(content, str) or not content.strip() or incomplete:
                finish('empty_or_incomplete_response', selected, usage=usage, http_status=200)
                return None
            finish('ok', selected, usage=usage, http_status=200)
            return content.strip()
        except requests.Timeout:
            finish('timeout', selected)
            return None
        except requests.RequestException:
            finish('connection_error', selected)
            return None
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            finish('invalid_response', selected)
            return None
    finish('model_unavailable')
    return None
