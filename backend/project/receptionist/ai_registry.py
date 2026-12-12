"""
The model registry and task profiles: what LeadGenius knows about each AI
provider and model, and what each kind of AI work needs.

Facts here are only what has been checked against the provider's own
documentation (see PRICING_SOURCES). Capabilities are tri-state:
True (documented), False (documented as unsupported) or None (not verified;
LeadGenius does not rely on it). Unknown pricing stays unknown - cost is
then reported as unavailable, never estimated.

Transport details (base URL, key setting) live in ai_client.PROVIDERS; the
router (ai_providers) and the policy layer (ai_policy) read this module.
Adding a model is one ModelInfo entry (or the AI_EXTRA_MODELS_JSON setting);
adding an OpenAI-compatible provider is one entry here and one in
ai_client.PROVIDERS.
"""
import json
import logging
from dataclasses import dataclass, field, replace
from decimal import Decimal, InvalidOperation

from django.conf import settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ProviderInfo:
    id: str
    name: str
    # Not approved by default: a business must opt in before any of its data
    # is sent to this provider (see ai_policy.approved_providers).
    requires_explicit_approval: bool
    # Extra setting (besides the API key) the provider needs before use.
    model_setting: str = ''
    description: str = ''


@dataclass(frozen=True)
class Pricing:
    input_per_million: Decimal
    output_per_million: Decimal
    currency: str
    version: str  # which published price list this is, e.g. "groq-docs-2026-12-03"


@dataclass(frozen=True)
class ModelInfo:
    provider: str
    model: str
    name: str
    tier: str = 'standard'          # 'fast' | 'standard' | 'strong'
    available: bool = True
    note: str = ''
    context_window: int | None = None
    max_output_tokens: int | None = None
    streaming: bool | None = None
    json_mode: bool | None = None
    json_schema: bool | None = None
    tool_calling: bool | None = None
    pricing: Pricing | None = None
    registered: bool = True         # False: configured in a chain but not described here

    @property
    def key(self):
        return f'{self.provider}:{self.model}'

    def capabilities(self):
        return {'chat': True, 'system_messages': True, 'streaming': self.streaming, 'json_mode': self.json_mode,
                'json_schema': self.json_schema, 'tool_calling': self.tool_calling}


PROVIDERS = {
    'groq': ProviderInfo('groq', 'Groq', False, description='Fast open-weight models. LeadGenius’s primary chat provider.'),
    'cerebras': ProviderInfo('cerebras', 'Cerebras', False, description='Independent fast inference, used as chat backup.'),
    'sambanova': ProviderInfo('sambanova', 'SambaNova', False, description='Independent inference, used as chat and background backup.'),
    'gemini': ProviderInfo('gemini', 'Google Gemini', False, description='Used for background work such as lead details.'),
    'openai': ProviderInfo('openai', 'OpenAI', True, model_setting='AI_OPENAI_MODEL',
                           description='Only used after a business approves it. Backup for customer replies '
                                       'and actions, after Groq and Gemini.'),
    'anthropic': ProviderInfo('anthropic', 'Anthropic', True, model_setting='AI_ANTHROPIC_MODEL',
                              description='Only used after a business approves it.'),
}

_GROQ_PRICES = 'groq-docs-2026-12-03'
_SAMBANOVA_PRICES = 'sambanova-pricing-2026-12-03'
_OPENAI_PRICES = 'openai-docs-2026-12-07'
PRICING_SOURCES = {
    _OPENAI_PRICES: 'https://developers.openai.com/api/docs/models/gpt-6-luna, /gpt-6.1-terra and /gpt-6.2-sol '
                    '(standard tier, prompts under 272K tokens; checked 2026-12-07)',
    _GROQ_PRICES: 'https://console.groq.com/docs/model/openai/gpt-oss-20b and /gpt-oss-120b (checked 2026-12-03)',
    _SAMBANOVA_PRICES: 'https://cloud.sambanova.ai/plans/pricing (checked 2026-12-03)',
}


def _price(inp, out, version, currency='USD'):
    return Pricing(Decimal(inp), Decimal(out), currency, version)


_BUILTIN_MODELS = [
    ModelInfo('groq', 'openai/gpt-oss-20b', 'GPT-OSS 20B', tier='fast', context_window=131072, max_output_tokens=65536,
              json_mode=True, json_schema=True, tool_calling=True, pricing=_price('0.17', '0.36', _GROQ_PRICES)),
    ModelInfo('groq', 'openai/gpt-oss-120b', 'GPT-OSS 120B', tier='strong', context_window=131072,
              max_output_tokens=65536, json_mode=True, json_schema=True, tool_calling=True,
              pricing=_price('0.33', '0.71', _GROQ_PRICES)),
    ModelInfo('cerebras', 'gpt-oss-120b', 'GPT-OSS 120B', tier='strong',
              note='Pricing not published in a form LeadGenius could verify.'),
    ModelInfo('sambanova', 'gpt-oss-120b', 'GPT-OSS 120B', tier='strong',
              pricing=_price('0.22', '0.59', _SAMBANOVA_PRICES)),
    # JSON mode verified live through Gemini's OpenAI-compatible endpoint (2026-12-03).
    # Tool calling verified live 2026-12-06 (AI reliability overhaul): a tool
    # call, then a correct reply written from the tool result. It is the
    # fallback for customer replies that take actions when Groq is limited.
    ModelInfo('gemini', 'gemini-2.5-flash', 'Gemini 2.5 Flash', tier='standard', json_mode=True, tool_calling=True,
              note='Google lists this model as deprecated; requests are routed to gemini-3.5-flash-lite. '
                   'Pricing for the replacement is not verified.'),
]


def _openai_models():
    """OpenAI models checked against developers.openai.com (2026-12-07).

    LeadGenius calls OpenAI through Chat Completions (the shared adapter in
    ai_client). There, GPT-6 Luna supports function calling only with
    reasoning_effort "none" - so its tool calling is claimed only while
    AI_OPENAI_REASONING_EFFORT is "none". GPT-6.1 Terra documents that "tool
    calling requires the Responses API" and GPT-6.2 Sol does not document
    Chat Completions tool calling, so neither is offered tools.
    Structured outputs are documented; plain JSON mode is not, so json_mode
    stays unclaimed (replies are parsed and validated either way)."""
    luna_tools = True if (getattr(settings, 'AI_OPENAI_REASONING_EFFORT', 'none') or 'none') == 'none' else None
    note = '1,050,000-token context; prompts over 272K tokens are billed at higher rates (not modelled).'
    return [
        ModelInfo('openai', 'gpt-6-luna', 'GPT-6 Luna', tier='fast', context_window=1050000, max_output_tokens=128000,
                  streaming=True, json_schema=True, tool_calling=luna_tools, note=note,
                  pricing=_price('0.10', '0.50', _OPENAI_PRICES)),
        ModelInfo('openai', 'gpt-6.1-terra', 'GPT-6.1 Terra', tier='standard', context_window=1050000,
                  max_output_tokens=128000, streaming=True, json_schema=True, tool_calling=False,
                  note='Tool calling needs the Responses API, which LeadGenius does not use. ' + note,
                  pricing=_price('1', '5', _OPENAI_PRICES)),
        ModelInfo('openai', 'gpt-6.2-sol', 'GPT-6.2 Sol', tier='strong', context_window=1050000,
                  max_output_tokens=128000, streaming=True, json_schema=True,
                  note='Rejects reasoning effort "none" (LeadGenius sends "low"). ' + note,
                  pricing=_price('2', '10', _OPENAI_PRICES)),
    ]


def _configured_models(known):
    """Models whose id comes from settings and is not described above (no
    capabilities or pricing assumed). A configured id that matches a
    described model keeps that description."""
    models = []
    for provider in ('openai', 'anthropic'):
        model_id = (getattr(settings, PROVIDERS[provider].model_setting, '') or '').strip()
        if model_id and f'{provider}:{model_id}' not in known:
            models.append(ModelInfo(provider, model_id, model_id, tier='standard'))
    return models


def _extra_models():
    """AI_EXTRA_MODELS_JSON: [{"provider":..., "model":..., "name":..., "tier":..., "pricing": {...}}]
    - lets operators register a model (or correct a fact) without a deploy."""
    raw = getattr(settings, 'AI_EXTRA_MODELS_JSON', '') or ''
    if not raw:
        return []
    try:
        items = json.loads(raw)
        models = []
        for item in items:
            price = item.get('pricing')
            models.append(ModelInfo(
                item['provider'], item['model'], item.get('name') or item['model'], tier=item.get('tier', 'standard'),
                available=item.get('available', True), note=item.get('note', ''),
                context_window=item.get('context_window'), max_output_tokens=item.get('max_output_tokens'),
                streaming=item.get('streaming'), json_mode=item.get('json_mode'), json_schema=item.get('json_schema'),
                tool_calling=item.get('tool_calling'),
                pricing=_price(price['input'], price['output'], price['version'], price.get('currency', 'USD'))
                if price else None))
        return models
    except (ValueError, KeyError, TypeError, InvalidOperation):
        logger.error('AI_EXTRA_MODELS_JSON is invalid and was ignored')
        return []


def _pricing_overrides():
    """AI_MODEL_PRICING_JSON: {"provider:model": {"input": "0.1", "output": "0.4", "currency": "USD",
    "version": "my-contract-2027-01"}} - prices change; update them without a deploy."""
    raw = getattr(settings, 'AI_MODEL_PRICING_JSON', '') or ''
    if not raw:
        return {}
    try:
        return {key: _price(v['input'], v['output'], v['version'], v.get('currency', 'USD'))
                for key, v in json.loads(raw).items()}
    except (ValueError, KeyError, TypeError, AttributeError, InvalidOperation):
        logger.error('AI_MODEL_PRICING_JSON is invalid and was ignored')
        return {}


def models():
    """All registered models, keyed 'provider:model'."""
    result = {info.key: info for info in _BUILTIN_MODELS + _openai_models()}
    for info in _configured_models(result) + _extra_models():
        result[info.key] = info
    for key, pricing in _pricing_overrides().items():
        if key in result:
            result[key] = replace(result[key], pricing=pricing)
    return result


def model_info(provider, model):
    """Registry entry, or a minimal entry for a model configured in a chain
    but not described here (no capabilities assumed, pricing unknown)."""
    return models().get(f'{provider}:{model}') or ModelInfo(provider, model, model, registered=False)


def provider_models(provider):
    return [m for m in models().values() if m.provider == provider]


def estimate_cost(info, input_tokens, output_tokens):
    """(cost, currency, pricing_version, status). Never estimates missing
    numbers: no usage or no pricing gives cost None with the reason."""
    if input_tokens is None or output_tokens is None:
        return None, '', '', 'usage_unavailable'
    if info.pricing is None:
        return None, '', '', 'pricing_unknown'
    p = info.pricing
    cost = (Decimal(input_tokens) * p.input_per_million + Decimal(output_tokens) * p.output_per_million) / Decimal(1_000_000)
    return cost.quantize(Decimal('0.00000001')), p.currency, p.version, 'calculated'


# ── Task profiles ─────────────────────────────────────────────────────────

@dataclass(frozen=True)
class TaskProfile:
    id: str
    label: str
    description: str
    workload: str                   # settings.AI_WORKLOADS chain this task falls back through
    primary_setting: str = ''       # settings name holding the primary model for the chain's open step
    realtime: bool = False          # a customer is waiting: no same-model retries, tight deadline
    requires: tuple = field(default_factory=tuple)  # hard capability requirements
    deadline_seconds: float = 60.0
    max_retries_same_model: int = 1


TASK_PROFILES = {
    'simple_question': TaskProfile(
        'simple_question', 'Simple customer questions',
        'Clear questions your information answers well, such as opening hours.',
        'receptionist_chat', 'RECEPTIONIST_FAST_MODEL', realtime=True, deadline_seconds=20, max_retries_same_model=0),
    'complex_question': TaskProfile(
        'complex_question', 'Complex customer questions',
        'Comparisons, several questions at once, or long detailed requests.',
        'receptionist_chat', 'RECEPTIONIST_COMPLEX_MODEL', realtime=True, deadline_seconds=20, max_retries_same_model=0),
    'knowledge_answer': TaskProfile(
        'knowledge_answer', 'Answers from your business information',
        'Questions your information only partly covers, or where sources disagree.',
        'receptionist_chat', 'RECEPTIONIST_FAST_MODEL', realtime=True, deadline_seconds=20, max_retries_same_model=0),
    'extraction': TaskProfile(
        'extraction', 'Capturing customer details',
        'Pulling names, contact details and needs out of conversations.',
        'background_extraction'),
    'summary': TaskProfile(
        'summary', 'Conversation summaries', 'Short summaries of conversations and replies.',
        'background_extraction'),
    'analysis': TaskProfile(
        'analysis', 'Business analysis', 'Internal analysis such as lead quality.',
        'background_generation'),
    'generation': TaskProfile(
        'generation', 'Outreach messages', 'Personalising campaign messages.',
        'background_generation'),
    # Milestone 4: customer replies that may take actions. Only models whose
    # registry entry documents tool calling are eligible (ai_policy).
    'action_answer': TaskProfile(
        'action_answer', 'Customer replies that take actions',
        'Saving details, requesting appointments and handing over to your team.',
        'receptionist_chat', 'RECEPTIONIST_FAST_MODEL', realtime=True, deadline_seconds=20, max_retries_same_model=0,
        requires=('tool_calling',)),
    # Milestone 5: one task per specialised agent, so a business can choose
    # each agent's model in the existing AI settings (docs/AGENTS.md).
    'sales_answer': TaskProfile(
        'sales_answer', 'Sales conversations',
        'Qualifying customers who want to buy: needs, budget and next steps.',
        'receptionist_chat', 'RECEPTIONIST_FAST_MODEL', realtime=True, deadline_seconds=20, max_retries_same_model=0,
        requires=('tool_calling',)),
    'support_answer': TaskProfile(
        'support_answer', 'Customer support conversations',
        'Handling customer problems: recording the issue and getting it to your team.',
        'receptionist_chat', 'RECEPTIONIST_FAST_MODEL', realtime=True, deadline_seconds=20, max_retries_same_model=0,
        requires=('tool_calling',)),
    'assistant_answer': TaskProfile(
        'assistant_answer', 'Business assistant for your team',
        'Answering your team\'s questions about leads, follow-ups and activity from your own records.',
        'receptionist_chat', 'RECEPTIONIST_FAST_MODEL', realtime=True, deadline_seconds=25, max_retries_same_model=0,
        requires=('tool_calling',)),
    # Phase 3 (docs/AGENT_INTELLIGENCE.md): optional second opinion on what a
    # customer wants, only when the deterministic rules found nothing
    # (settings.AI_INTENT_MODEL_FALLBACK, off by default). Short and fast.
    'intent_classification': TaskProfile(
        'intent_classification', 'Understanding what customers want',
        'A quick check of unclear customer messages, so the right agent answers.',
        'receptionist_chat', 'RECEPTIONIST_FAST_MODEL', realtime=True, deadline_seconds=6, max_retries_same_model=0),
}

# Tasks that serve LeadGenius users rather than a business's customers. They
# are kept out of TASK_PROFILES so they never appear in a business's
# per-task AI settings (ai_views lists TASK_PROFILES), but they route through
# the same providers, policy, circuit breakers and usage records.
PLATFORM_TASK_PROFILES = {
    # Dale, the in-app product guide (receptionist/dale_guide.py). A staff
    # member is waiting, but the app has a scripted answer to fall back on,
    # so the deadline is shorter than for customer replies.
    'product_guide': TaskProfile(
        'product_guide', 'LeadGenius guide (Dale)',
        'Answering your team\'s questions about how to use LeadGenius.',
        'receptionist_chat', 'RECEPTIONIST_FAST_MODEL', realtime=True, deadline_seconds=12, max_retries_same_model=0),
    # Dale looking things up in the user's own records with read-only tools
    # (dale_guide.DALE_TOOLS). Needs tool calling; when no such model
    # answers, Dale falls back to 'product_guide' above.
    'product_guide_agent': TaskProfile(
        'product_guide_agent', 'LeadGenius guide (Dale) with lookups',
        'Answering your team\'s questions about your account from your own records.',
        'receptionist_chat', 'RECEPTIONIST_FAST_MODEL', realtime=True, deadline_seconds=20, max_retries_same_model=0,
        requires=('tool_calling',)),
}

# The original workload names map to a task, so existing callers keep working.
WORKLOAD_TASKS = {
    'receptionist_chat': 'knowledge_answer',
    'background_extraction': 'extraction',
    'background_generation': 'generation',
}


def profile_for(name):
    """A TaskProfile for a task id, a legacy workload name, or any other
    chain configured in settings.AI_WORKLOADS (treated as real-time and
    without retries - the conservative choice for an unknown caller)."""
    if name in TASK_PROFILES:
        return TASK_PROFILES[name]
    if name in PLATFORM_TASK_PROFILES:
        return PLATFORM_TASK_PROFILES[name]
    if name in WORKLOAD_TASKS:
        return TASK_PROFILES[WORKLOAD_TASKS[name]]
    return TaskProfile(name, name, '', name, realtime=True, deadline_seconds=25, max_retries_same_model=0)
