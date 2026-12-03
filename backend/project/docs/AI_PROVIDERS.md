# AI provider & intelligence layer (Milestone 3)

LeadGenius has **one** AI infrastructure, owned by Django. The website and the Flutter app only display and edit its settings. They never choose a provider, select a model or run fallback.

```
caller (chatbot, lead capture, scoring, campaign copy, reply parsing)
   │  generate_chat_response(task, messages, business=…/tenant=…)
   │  generate_structured(task, messages, schema, …)
   ▼
ai_providers.run ── ai_policy.plan ── ai_registry (models, prices, task profiles)
   │                   │
   │                   └─ approvals + task preferences (DB, cached 60 s)
   ▼
ai_client.complete ── HTTP adapters: OpenAI-compatible (Groq, Cerebras, SambaNova, Gemini, OpenAI) · Anthropic Messages API
   │
   └─ ai_usage.flush ─► Celery record_ai_usage ─► AIUsageRecord
```

## Modules

| Module | Role |
|---|---|
| `receptionist/ai_client.py` | Makes one provider call. Handles timeouts, the model-unavailable circuit (as before) and token usage. Classifies failures into `ERROR_CLASSES`. Keeps the original statuses and signature (`provider='groq'` default). |
| `receptionist/ai_registry.py` | Providers, models, verified capabilities, pricing with a version label, and task profiles. |
| `receptionist/ai_policy.py` | Provider approval for a business or tenant. Decides which models a request may use and in what order (deterministic). Classifies question complexity. |
| `receptionist/ai_providers.py` | The router. Handles fallback, deadlines, retries, the circuit breaker, usage recording and structured output. |
| `receptionist/ai_usage.py` | Usage records (sent through Celery) and reports. |
| `receptionist/ai_views.py` | Settings and usage API, mixed into `BusinessViewSet`. |

## Providers and capabilities

The capabilities column shows what the code supports. Only the "Live-checked" column says what actually ran against the real provider.

| Provider | Adapter | Approval | Live-checked 2026-12-03 | Notes |
|---|---|---|---|---|
| Groq | OpenAI-compatible | default | ✅ chat + JSON mode, 20B and 120B | Primary for customer chat |
| Google Gemini | OpenAI-compatible | default | ✅ chat + JSON mode | Google says `gemini-2.5-flash` is deprecated and now routes to `gemini-3.5-flash-lite`. Price unknown. |
| Cerebras | OpenAI-compatible | default | ❌ **HTTP 402 Payment required** (account billing) | The fallback was broken before M3: it sent the Groq-only `include_reasoning` parameter. Fixed. |
| SambaNova | OpenAI-compatible | default | ❌ **HTTP 401**: the configured key is rejected | Replace `SAMBANOVA_API_KEY` |
| OpenAI | OpenAI-compatible | **explicit** | not tested: no key | Needs `OPENAI_API_KEY` and `AI_OPENAI_MODEL` |
| Anthropic | Messages API | **explicit** | not tested: no key | Needs `ANTHROPIC_API_KEY` (model `AI_ANTHROPIC_MODEL`, default `claude-haiku-5-5`) |

Capability flags take three values:
- `True`: documented or verified.
- `False`: documented as unsupported.
- `None`: not verified, so it is not relied on.

JSON mode (`response_format: json_object`) is only sent to models flagged `True`. Every structured reply is parsed and validated (`validate_schema`) either way. Streaming is not used: no LeadGenius client streams today.

## Models and pricing (`ai_registry._BUILTIN_MODELS`)

| Model | Tier | Context | Max output | Price in/out per 1M tokens | Price version |
|---|---|---|---|---|---|
| groq `openai/gpt-oss-20b` | fast | 131,072 | 65,536 | $0.17 / $0.36 | `groq-docs-2026-12-03` |
| groq `openai/gpt-oss-120b` | strong | 131,072 | 65,536 | $0.33 / $0.71 | `groq-docs-2026-12-03` |
| sambanova `gpt-oss-120b` | strong | – | – | $0.22 / $0.59 | `sambanova-pricing-2026-12-03` |
| cerebras `gpt-oss-120b` | strong | – | – | unknown | – |
| gemini `gemini-2.5-flash` | standard | – | – | unknown | – |

Sources are in `ai_registry.PRICING_SOURCES`. Prices change, so they can be overridden without a deploy:
- `AI_MODEL_PRICING_JSON`, e.g. `{"cerebras:gpt-oss-120b": {"input": "0.25", "output": "0.69", "currency": "USD", "version": "contract-2027-01"}}`
- `AI_EXTRA_MODELS_JSON` registers a model or corrects a fact.

Unknown pricing is recorded as `pricing_unknown` and never estimated.

## Task profiles and selection

| Task | Used by | Chain (`AI_WORKLOADS`) | Primary model | Real-time |
|---|---|---|---|---|
| `simple_question` | chat replies with strong evidence and a short single question | `receptionist_chat` | `RECEPTIONIST_FAST_MODEL` (20B) | yes |
| `complex_question` | comparisons, 2+ questions, >40 words | `receptionist_chat` | `RECEPTIONIST_COMPLEX_MODEL` (120B) | yes |
| `knowledge_answer` | other grounded chat replies (partial evidence or conflicts) | `receptionist_chat` | 20B | yes |
| `extraction` | lead details from conversations (`generate_structured`) | `background_extraction` | Gemini | no |
| `summary` | inbound reply parsing | `background_extraction` | Gemini | no |
| `analysis` | lead scoring | `background_generation` | Gemini | no |
| `generation` | campaign copy | `background_generation` | Gemini | no |

The old workload names (`receptionist_chat`, `background_extraction`, `background_generation`) still work and map to a task. Complexity is decided by `ai_policy.chat_task` using fixed rules, with no AI call.

The order a request tries models in (`ai_policy.plan`):
1. The business's preferred model for the task.
2. The task's chain. The chain step with no model set uses the primary model.
3. Any opt-in provider the business explicitly approved.

A step is dropped, with its reason recorded, when its provider is:
- unknown;
- **not approved**;
- not configured;
- unavailable (the model is retired);
- missing a capability the task requires;
- behind an open circuit.

Duplicate steps are removed.

The default `receptionist_chat` chain is groq 20B → **groq 120B** (new: Groq rate-limits each model separately) → cerebras → sambanova.

## Fallback and reliability (`ai_providers.run`)

| Failure (`error_class`) | Same request | Circuit |
|---|---|---|
| `authentication` (401/403), `account` (402) | skip the provider | provider-wide, 300 s |
| `configuration` (400/422, not configured) | skip the provider | – |
| `outage` (5xx, connection) | skip the provider | model, 30 s after 3 failures within 60 s |
| `timeout` | next model; background tasks retry the same model once | as for outage |
| `rate_limit` (429) | next model; background tasks retry once | model, `Retry-After` (5–120 s) |
| `model_unavailable`, `invalid_response` | next model | `ai_client`'s existing 300 s model-unavailable cache |

Limits:
- **Attempts:** at most `MAX_ATTEMPTS_PER_REQUEST` (4) per request.
- **Deadline:** real-time tasks get 20 s. No attempt starts with less than 3 s left, and the last read timeout is shortened to fit, so customer replies stay under Gunicorn's 30 s timeout.
- **Backoff:** 0.5 s × 2ⁿ, only for background tasks.

When nothing succeeds:
- The call returns `None`.
- `ai_client.status()` says why: `no_approved_provider`, `not_configured` or `temporarily_unavailable` when nothing was called; otherwise the last provider's status.
- Callers keep their existing safe behaviour: a handoff message, an empty extraction, or a template fill.
- Customers never see provider errors.

## Privacy and approval

These rules are enforced in `ai_policy`:
- **Every business, by default:** may use the providers in `AI_DEFAULT_APPROVED_PROVIDERS` (default: the four providers in use before M3, so behaviour is unchanged). A business can block any of them.
- **OpenAI and Anthropic:** need explicit approval from that business. They can never be default-approved, even if listed in the setting.
- **Tenant-wide work** (outbound leads, campaigns, reply parsing): may only use a provider that **no** business in the tenant has blocked.
- **Fallback:** uses the same filter, so it cannot reach an unapproved provider.
- **Credentials:** live only in server settings. API responses say only `configured: true/false` plus the *names* of missing settings. Logs record the provider, HTTP status and model, never request bodies or headers. Tests check responses and logs for secrets.
- **Audit:** every change writes `AISettingsChange` (user, action, before value).

## Usage and cost accounting

- **What is recorded:** one `AIUsageRecord` per attempt. Fields:
  - request id, tenant, business, task, provider, the model actually served, success, status, `error_class`, fallback flag;
  - input, output and total tokens **as the provider reported them** (null if not reported);
  - estimated cost, currency, `pricing_version`, `cost_status` (`calculated` | `pricing_unknown` | `usage_unavailable`);
  - latency.
- **Write path:** the router hands over one request's records together. `AI_USAGE_RECORDING=async` (default) sends one Celery message, `record_ai_usage`, so the reply never waits on a write. `sync` writes inline; `off` disables recording. A recording failure never breaks the reply.
- **Indexes:** (business, created_at), (tenant, created_at), created_at, request_id.
- **Reports** (`ai_usage.report`):
  - requests, answered, failed, attempts, fallback answers;
  - tokens, average latency;
  - cost per currency (only calculated costs; currencies are never mixed);
  - unpriced attempts;
  - breakdowns by provider, model and task, plus a daily series.

## API

All endpoints are under `/api/receptionist/businesses/{id}/`. Tenancy is enforced by `get_object()`, so another tenant's business returns 404. Owners and admins can manage. Members can view the settings and this business's usage.

| Method | Path | Who | Body / params | Returns |
|---|---|---|---|---|
| GET | `ai/settings/` | members | – | `can_manage`, `providers[]`, `tasks[]`, `approved_providers`, `recent_changes[]`, `pricing_sources` |
| POST | `ai/providers/{provider}/` | owner/admin | `{"approved": true\|false\|null}` (null = back to default) | settings |
| PUT | `ai/tasks/{task}/` | owner/admin | `{"provider": "...", "model": "..."}` | settings. 400 if the model is unknown or unavailable, or the provider is not approved or not connected |
| DELETE | `ai/tasks/{task}/` | owner/admin | – | settings |
| GET | `ai/usage/` | members (business scope); owner/admin (workspace) | `days` (1–365, default 30), `scope=business\|workspace` | report (+ `by_business` for workspace) |
| POST | `check-ai/` | members | – | `connected`, `status`, `provider`, `model`, `elapsed_ms` (no usage or error internals) |

Each `providers[]` entry has:
- `id`, `name`, `description`, `requires_explicit_approval`;
- `approved`, `approval_source` (`default` | `business`), `configured`;
- `setup_settings` (names of missing server settings);
- `status` (`available` | `not_configured` | `not_approved` | `temporarily_unavailable`), `status_label`;
- `models[]`, each with `id`, `name`, `tier`, `available`, `note`, `context_window`, `max_output_tokens`, `capabilities` and `pricing` (or null).

Each `tasks[]` entry has `id`, `label`, `description`, `realtime`, `active`, `fallbacks[]` and `preference` (`provider`, `model`, `name`, `in_use`, `reason`, or null).

## Clients

- **Website:** Settings → **AI providers** (`receptionist.html`). Covers activity and spend, services (allow, block, use default), the model for each job, and recent changes.
- **Flutter:** Settings → **AI providers** → `AiSettingsScreen` (`mobile/lib/screens/ai_settings_screen.dart`), using the same endpoints via `DashboardApi`.

## Limitations

- **Not live-tested:** OpenAI and Anthropic, because no credentials are supplied.
- **Not working with the current accounts:** Cerebras and SambaNova (see above).
- **Customer-supplied API keys (BYOK):** not implemented. Credentials are platform-level server settings only.
- **Streaming:** not implemented, because no client streams yet.
- **Cost:** shown in USD only where the provider publishes a price that was checked. Gemini and Cerebras show as unpriced.
- **Retention:** usage records have no retention policy or daily roll-up yet (a Milestone 14 candidate). Reports aggregate raw rows over at most 365 days.
- **Question complexity:** detected by keyword and length rules. It can misclassify, and the only cost of that is the choice of model.
