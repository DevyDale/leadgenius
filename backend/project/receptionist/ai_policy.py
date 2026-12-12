"""
Which AI providers a request may use, and in what order it tries models.

Privacy rule enforced here, server-side, before any data leaves Django:
a provider is used for a business only when that business has approved it
(explicitly, or through the platform default for providers that do not
require explicit approval). Fallback goes through the same filter, so it
can never reach an unapproved provider.

Work that belongs to a tenant rather than one business (outbound leads,
campaign copy, inbound reply parsing) may only use a provider that none of
the tenant's businesses has blocked.

Selection is deterministic: the business's preferred model for the task
(if eligible), then the task's configured chain (settings.AI_WORKLOADS)
with its primary model, then any opt-in provider the business explicitly
approved. Ineligible steps are dropped with a recorded reason.
"""
import re
from dataclasses import dataclass

from django.conf import settings
from django.core.cache import cache

from . import ai_client, ai_registry

APPROVALS_CACHE_SECONDS = 60
MAX_ATTEMPTS_PER_REQUEST = 4


def _approvals_cache_key(business_id):
    return f'ai-approvals:v1:{business_id}'


def _preferences_cache_key(business_id):
    return f'ai-task-prefs:v1:{business_id}'


def invalidate(business_id):
    cache.delete_many([_approvals_cache_key(business_id), _preferences_cache_key(business_id)])


def default_approved():
    """Providers approved by default for every business. Providers that
    require explicit approval are never included, whatever the setting says."""
    configured = getattr(settings, 'AI_DEFAULT_APPROVED_PROVIDERS', ['groq', 'cerebras', 'sambanova', 'gemini'])
    return {p for p in configured if p in ai_registry.PROVIDERS and not ai_registry.PROVIDERS[p].requires_explicit_approval}


def _business_decisions(business_id):
    key = _approvals_cache_key(business_id)
    decisions = cache.get(key)
    if decisions is None:
        from .models import AIProviderApproval
        decisions = dict(AIProviderApproval.objects.filter(business_id=business_id).values_list('provider', 'approved'))
        cache.set(key, decisions, APPROVALS_CACHE_SECONDS)
    return decisions


def approval_for(business_id, provider):
    """(approved, source) where source is 'business' or 'default'."""
    decisions = _business_decisions(business_id)
    if provider in decisions:
        return decisions[provider], 'business'
    return provider in default_approved(), 'default'


def approved_providers(business=None, tenant=None):
    """The set of providers this business (or tenant-level work) may use."""
    if business is not None:
        return {p for p in ai_registry.PROVIDERS if approval_for(business.pk, p)[0]}
    if tenant is not None:
        business_ids = list(tenant.businesses.values_list('pk', flat=True))
        if business_ids:
            allowed = set(ai_registry.PROVIDERS)
            for business_id in business_ids:
                allowed &= {p for p in ai_registry.PROVIDERS if approval_for(business_id, p)[0]}
            return allowed
    return default_approved()


def explicitly_approved(business):
    if business is None:
        return set()
    return {p for p, ok in _business_decisions(business.pk).items() if ok}


def provider_configured(provider):
    """Credentials present server-side (and, for providers that need one, a
    model id). Never returns or logs the credential itself."""
    cfg = ai_client.PROVIDERS.get(provider)
    if cfg is None or not getattr(settings, cfg['key_setting'], None):
        return False
    info = ai_registry.PROVIDERS.get(provider)
    if info and info.model_setting and not getattr(settings, info.model_setting, ''):
        return False
    return True


def circuit_open(provider, model):
    return bool(cache.get(f'ai-circuit:{provider}:*') or cache.get(f'ai-circuit:{provider}:{model}'))


@dataclass
class Candidate:
    provider: str
    model: str
    info: ai_registry.ModelInfo
    source: str  # 'preference' | 'chain' | 'approved_provider'


def _preference(business, task_id):
    if business is None:
        return None
    key = _preferences_cache_key(business.pk)
    preferences = cache.get(key)
    if preferences is None:
        from .models import AITaskPreference
        preferences = {task: (provider, model) for task, provider, model in
                       AITaskPreference.objects.filter(business=business).values_list('task', 'provider', 'model')}
        cache.set(key, preferences, APPROVALS_CACHE_SECONDS)
    return preferences.get(task_id)


def _primary_model(profile, primary_model):
    if primary_model:
        return primary_model
    return getattr(settings, profile.primary_setting, None) if profile.primary_setting else None


def plan(task, business=None, tenant=None, primary_model=None, include_runtime=True, requires=()):
    """(candidates, excluded) for one request. excluded is a list of
    (provider, model, reason) - shown in the settings screen and logged,
    never shown to customers."""
    profile = ai_registry.profile_for(task)
    allowed = approved_providers(business=business, tenant=tenant)
    steps = []
    preference = _preference(business, profile.id)
    if preference:
        steps.append((preference[0], preference[1], 'preference'))
    primary = _primary_model(profile, primary_model)
    for provider, model in getattr(settings, 'AI_WORKLOADS', {}).get(profile.workload, []):
        steps.append((provider, model or primary, 'chain'))
    for provider in sorted(explicitly_approved(business)):
        info = ai_registry.PROVIDERS.get(provider)
        if info and info.requires_explicit_approval:
            # Only the operator's configured model (AI_OPENAI_MODEL,
            # AI_ANTHROPIC_MODEL): approving a provider must not make every
            # model it offers - including far more expensive ones - a
            # fallback. A business picks another model per task instead.
            model = (getattr(settings, info.model_setting, '') or '').strip() if info.model_setting else ''
            if model:
                steps.append((provider, model, 'approved_provider'))

    candidates, excluded, seen = [], [], set()
    for provider, model, source in steps:
        if not model or (provider, model) in seen:
            continue
        seen.add((provider, model))
        info = ai_registry.model_info(provider, model)
        if provider not in ai_client.PROVIDERS:
            reason = 'unknown_provider'
        elif not provider_configured(provider):
            # Checked before approval: a provider with no credentials is
            # "not configured" whatever a business decided about it.
            reason = 'not_configured'
        elif provider not in allowed:
            reason = 'not_approved'
        elif not info.available:
            reason = 'model_unavailable'
        elif any(info.capabilities().get(cap) is not True for cap in tuple(profile.requires) + tuple(requires)):
            reason = 'unsupported_capability'
        elif include_runtime and circuit_open(provider, model):
            reason = 'temporarily_unavailable'
        else:
            candidates.append(Candidate(provider, model, info, source))
            continue
        excluded.append((provider, model, reason))
    # Not truncated here: the router caps attempts (MAX_ATTEMPTS_PER_REQUEST),
    # and skipping a failed provider can make later candidates reachable.
    return candidates, excluded


# ── Deterministic question complexity (no AI call) ───────────────────────

_COMPARISON = re.compile(r"\b(compare|comparison|difference|differences|versus|vs\.?|better|best|which (one|is)|"
                         r"recommend|pros and cons|advantages?)\b", re.I)


def chat_task(message, assessment=None):
    """Which task profile a grounded customer reply uses.
    complex_question: comparisons, several questions, or a long request.
    simple_question:  strong evidence and a short, single question.
    knowledge_answer: everything else (partial evidence, conflicts)."""
    text = (message or '').strip()
    if _COMPARISON.search(text) or text.count('?') >= 2 or len(text.split()) > 40:
        return 'complex_question'
    if assessment is not None and getattr(assessment, 'level', '') == 'HIGH' and not getattr(assessment, 'conflict', False):
        return 'simple_question'
    return 'knowledge_answer'
