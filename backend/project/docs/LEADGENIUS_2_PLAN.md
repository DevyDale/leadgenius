# LeadGenius 2.0: audit and development plan

Audited against the working tree on 2026-12-03. Most of the backend (`receptionist/`, `daleai/`, new
`accounts/` modules, migrations) is **untracked in git**. A full source backup was taken before Milestone 2:
`~/Downloads/projects/LeadGenius-pre-m2-backup-2026-12-03.tgz`.

## 1. What exists today

| Area | Existing implementation | Notes |
|---|---|---|
| Tenancy | `accounts.Tenant`, `TenantMembership` (OWNER/ADMIN/MEMBER), `TenantInvite`, `accounts.tenancy.accessible_tenants()` | Single canonical tenant scope. Roles exist but most receptionist endpoints only check membership, not role. |
| Billing | `Subscription` (Stripe), `accounts.pricing` tiers by location count, trial limits (1 location, 1 bot, 300 conversations) | Seat and conversation caps per tier. |
| Auth | DRF token + session, Google sign-in, Apple (deferred), TOTP 2FA, sessions, email verification | |
| Businesses | `receptionist.Business` (one per location, `website_url`, status DRAFT→LIVE/PAUSED) | "Location" = Business today. |
| Knowledge (M1) | `KnowledgeSource` / `KnowledgeChunk` / `KnowledgeIngestionJob`, `receptionist/knowledge/*`, `KnowledgeGap` | Hybrid retrieval, confidence, conflict detection at answer time. Gaps can only be marked resolved. |
| AI providers | `ai_client.complete()` (HTTP, circuit breaker, status), `ai_providers.generate_chat_response(workload, …)` with `settings.AI_WORKLOADS` fallback chains | Groq primary. A provider abstraction already exists: M3 extends it, not replaces it. |
| Receptionist | `chatbot.route_and_respond` (smalltalk → human request → contact → RAG answer, tiers, handoff), personas/bots, tone, language | |
| Inbound leads | `receptionist.CapturedLead` (NEW→CONTACTED→QUALIFIED→BOOKED→WON/LOST, `assigned_to`, `follow_up_at`, `estimated_value`, deterministic intent/urgency/next action) | One per conversation. |
| Outbound leads | `lead.Lead` + enrichment, `campaign.*` sequences/steps, `interaction.*` threads/emails/AI replies, `MeetingBooking` | A separate (older) outbound system. Two lead models is a known architectural split (see §4). |
| Inbox / takeover | `ChatConversation` (handled_by), priority queue, owner reply, `takeover_screen.dart`, Channels `DashboardConsumer` | Website chat only. |
| Push | LeadPulse web push (VAPID) + `DeviceToken` | |
| Dale AI | `daleai` insights/actions/learning/metrics/config | An earlier "AI assistant" for outbound campaigns. |
| Webhooks | `OutboundWebhook` (tenant-scoped), inbound email webhook | |
| Web UI | `frontend/static/html/receptionist.html` (Vue 3, one-page dashboard), `auth1.html`, onboarding, splash | |
| Flutter | feed, inbox/takeover, leads, pipeline, meetings, knowledge, chatbot config, sandbox, install, performance, settings, campaigns | Same Django APIs. |
| Tests | ~440 backend tests; 31 Flutter tests | Pre-existing failures: readiness check (needs live deps), a chat-throttle 429 leak, flaky concurrency tests. |

## 2. Milestone mapping

Legend: ✅ exists, ◐ partial, ✗ missing.

| Milestone | Existing foundation | Status | Plan |
|---|---|---|---|
| **2 Knowledge Centre** | Sources, gaps, conflict detection at answer time | ◐ | Structured `KnowledgeEntry` (FAQ, product, service, policy, hours, pricing, delivery, location), trust levels, outdated detection, persisted `KnowledgeConflict` with owner resolution, verified-first precedence in retrieval, answer-a-gap flow. Role checks (OWNER/ADMIN verify/resolve). Web + Flutter Knowledge Centre. |
| **3 Intelligence engine** | `ai_client` + `ai_registry` + `ai_policy` + `ai_providers` + `ai_usage` (docs/AI_PROVIDERS.md) | ✅ (M3) | Built by extending the existing modules (no new framework or dependency): model registry with verified pricing, task profiles, per-business and per-tenant provider approval, controlled fallback, circuit breaking, usage/cost records, web + Flutter settings. Deviations from the original plan: no `intelligence/` package (the existing modules were extended instead); structured output is a small schema validator, not Pydantic (not installed; no need shown); prompt registry deferred. OpenAI/Anthropic untested pending credentials. |
| **4 Tool execution** | `receptionist/tools/` (registry, engine, handlers, agent) + `tool_views.py` (docs/AI_TOOLS.md) | ✅ (M4) | 12 registered tools over real models (`CapturedLead`, `LeadNote`, `ChatConversation`, push). One engine: strict validation, trusted context, role + business scoping, LOW/MEDIUM/HIGH risk, approval queue with revalidation and expiry, idempotency by DB constraint, rollback on failure/timeout, redacted audit (`ToolExecution`). Off by default per business. Only models documenting tool calling get tools (Groq GPT-OSS, verified live). Web + Flutter management and approvals. Deferred: real booking (no calendar/availability), email/SMS sending, outbound `lead.Lead` tools, a staff-facing agent UI. |
| **5 Agents** | `receptionist/agents/` (registry, definitions, industries, config, orchestrator, staff, metrics) + `agent_views.py` (docs/AGENTS.md) | ✅ (M5) | Five agents as configuration over the M3 provider layer and M4 tool engine: receptionist (adapted), sales, support (customer-facing), follow-up and Business Assistant (team-facing, real records only). Deterministic orchestrator (no AI call), ≤3 handovers, no reversal, handover history, invisible to customers. Per-agent tool grants narrowed by industry template and business, re-checked by the engine. Industry template architecture with honest module statuses; Restaurant template (profile, knowledge categories, table *requests* checked against hours/party size, never confirmed). Code guard: a refused request is never described as passed on. Per-agent performance from real records (answered ≠ resolved) using M3 usage records. Web + Flutter Agents and Business setup screens. Verified live with Groq. Deferred: AI intent classifier, more templates, template-specific dashboard widgets, table inventory/confirmation. |
| **Business platform (delivered as Milestone 6)** | `receptionist/platform/` (capabilities, entitlements, enforcement, access, navigation, dashboard, onboarding) + `platform_views.py` (docs/PLATFORM.md) | ✅ (M6) | Capability registry and entitlement service over the existing Stripe `Subscription` (no second billing record, no new prices); server-generated navigation for web and Flutter; `BusinessLocation` (billing counts branches, minimum one per business), `Department`, `DepartmentMembership`, `MemberAccess` scoping; progressive onboarding; dashboard widgets from real records; staff confirmation of reservation/appointment requests; `daleai` ask deprecated. Customer memory below moves to the next milestone. |
| **6 Customer memory** | `CapturedLead` per conversation | ✗ | Business-scoped `CustomerProfile`, facts with source and consent, explicit identity resolution (email/phone only), retention. |
| **7 Lead intelligence** | Pipeline stages, assignment field, deterministic intent | ◐ | Explainable scoring, assignment strategies, conversion events. |
| **8 Channels** | Website chat; inbound email webhook | ◐ | Channel adapter boundary, `ChannelAccount`, webhook signature verification, dedup; providers activate only with credentials. |
| **9 Workflows** | Celery and beat | ✗ | Trigger/condition/action rules, run history, idempotency. |
| **10 Analytics** | Overview, performance endpoints, Dale metrics | ◐ | Analytics service functions (date/business filtering, period comparison) + AI analyst using only those functions. |
| **11 Templates** | Personas/tone | ✗ | Industry template definitions (data, not code paths). |
| **12 SMB/Enterprise** | Roles, multi-business, Stripe, webhooks, 2FA; locations, departments and member scoping (M6) | ◐ | Audit log beyond AI settings, retention policy, SSO boundary. |
| **13 Observability** | Structured logs (M1) | ◐ | AI call log (redacted), eval dataset + runner, admin views. |
| **14 Performance** | M1 benchmarks | ◐ | Query analysis, indexes, pagination review. |

## 3. Order and rules of work

Milestones are done in order. Each one ends with migrations, tests (unit, API, permission, isolation), web and Flutter
integration, docs and a completion report. A milestone can be marked done only when its acceptance criteria are
checked. External providers (WhatsApp, SMS, Meta, OpenAI, Anthropic, Gemini) are built up to a tested adapter
boundary and reported as **awaiting credentials**, never as working integrations.

## 4. Decisions that need the owner (not taken unilaterally)

1. **Two lead models.** `lead.Lead` (outbound, campaigns) and `receptionist.CapturedLead` (inbound chat) overlap.
   Merging them is a destructive data migration. The plan keeps both and introduces a business-scoped customer
   profile (M6) that both can link to.
2. **Data sent to additional AI providers.** New providers are opt-in per business (M3). Nothing is routed to a
   provider the business has not approved.
3. **Production channel accounts** (Meta/WhatsApp, Twilio/Africa's Talking, email domain) require the business's
   own credentials and provider approval.
