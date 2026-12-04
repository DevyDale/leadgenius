# LeadGenius 3.0 — Master Roadmap

**Status as of 2026-12-04 (branch `leadgenius-3`)**

| Phase | State |
|---|---|
| Phase 0, baseline | Done |
| Phase 1, customer intelligence | ✅ Done (Milestone 7); see `docs/CUSTOMER_INTELLIGENCE.md` |
| Phase 2, CRM and sales | ✅ Done (Milestone 8); see `docs/CRM.md` |
| Phase 3, agent intelligence | ✅ Done (Milestone 9); see `docs/AGENT_INTELLIGENCE.md` |
| Phases 4–12 | Not started |

The code is the source of truth. Older documents (`docs/LEADGENIUS_2_PLAN.md`, `docs/M6_ARCHITECTURE_AUDIT.md`) describe the plan before this roadmap; where they disagree, this file wins.

## 0. Baseline (Phase 0)

### Repository and release control
- **History before this roadmap:** only 3 commits existed, and none contained Milestones 1–6.1. All of that work was in the working tree.
- **`.gitignore` bug:** the root file had an unanchored Python-template rule, `lib/`, which matched `mobile/lib/`. The whole Flutter source had never been committed.
- **Fixed in `0e23186`:**
  - anchored `lib/` and `lib64/` to the repository root;
  - ignored `backend/project/staticfiles/` (collectstatic output), Celery Beat runtime files and `google-services.json`.
- **Baseline commit `18b1a57`:** everything from Milestones 1–6.1.
  - Before committing, I reviewed the diff and scanned for secrets. Only documentation placeholders such as `sk_test_...` were found, and every setting reads secrets from the environment.
  - Nothing has been pushed.
- **Firebase:** the Android build applied the Google Services plugin, but no code used Firebase. The plugin is now removed, and a release APK builds without `google-services.json`.
- **Already tracked:** 163 files under `backend/project/staticfiles/` were committed before this work. They are left as they are (removing them is a history decision for the owner).

### Test baseline
| Suite | Result |
|---|---|
| Backend (`manage.py test --settings=project.test_settings`) | 753 tests. Two known pre-existing failures: `test_ready_reports_ok_when_dependencies_are_up`, and `test_concurrent_requests_across_businesses_run_concurrently_not_serially` (timing). The SameConversationRace test can cascade when run with the others but passes alone. 1 skipped. |
| Flutter `test` | 71 pass |
| Flutter `analyze` | 3 known infos (`campaigns_screen.dart:386`, `dashboard_api.dart:1779`, `dashboard_api.dart:1874`) |
| Builds | Android release APK and web release both build |
| Web smoke test (Puppeteer) | Passes at desktop width, 820px, 390px and 320px |

**After Phase 1 (M7):**

| Suite | Result |
|---|---|
| Backend | 788 tests, 1 skipped. The only failures are the same known ones: the health check and the two concurrency tests, including the SameConversationRace cascade |
| Flutter `test` | 78 pass (7 new customer tests) |
| Flutter `analyze` | The same 3 known infos (now `dashboard_api.dart:1781` and `:1876`) |
| Builds | The Android release APK builds (62.5 MB) |

**After Phase 2 (M8):**

| Suite | Result |
|---|---|
| Backend | 837 tests, 2 skipped (the Postgres-only concurrency test skips on SQLite). The only failures are the known ones: the health check and the chat concurrency timing test; the SameConversationRace cascade appears in some runs (timing). The CRM suite passes on Postgres too (48 tests) |
| Flutter `test` | 89 pass (11 new CRM tests) |
| Flutter `analyze` | The same 3 known infos (now `dashboard_api.dart:1783` and `:1878`) |
| Web smoke test (Puppeteer) | Sales and Follow-ups flows pass, with no horizontal overflow at 820, 390 or 320 px. Members get no setup, delete or reopen |
| Builds | The Android release APK builds (63.1 MB) |
| Alerts on the dev stack | Beat dispatches both CRM tasks. One overdue follow-up gave exactly one alert, a second run gave none, and a member who wasn't assigned saw nothing |

**After Phase 3 (M9):**

| Suite | Result |
|---|---|
| Backend | 909 tests, 2 skipped. The only failures are the known ones: the health check and the chat concurrency timing test; the SameConversationRace cascade appears in some runs (timing, confirmed on the pre-Phase 3 baseline) |
| Flutter `test` | 95 pass (6 new agent-intelligence tests built from captured API responses) |
| Flutter `analyze` | The same 3 known infos |
| Web smoke test (Puppeteer) | Agents page: customer-context setting, qualification editor, activity filters and summary, turn list. No horizontal overflow at 390 px. The M8 smoke test still passes |
| Builds | The Android release APK builds (63.3 MB) |

## 1. What exists

| Area | Implementation | State |
|---|---|---|
| Accounts | `accounts/`: users, tenants (accounts), memberships (OWNER/ADMIN/MEMBER), invites, 2FA, sessions, Google sign-in | Working |
| Billing | Stripe Checkout and webhooks, `Subscription(plan, status, location_count)`, location-tier pricing in `accounts/pricing.py` | Working; prices are fixed in code |
| Businesses | `Business`, bots (`ChatbotPersona`), install snippet, WordPress/Webflow connections | Working |
| Knowledge | Crawl, uploads, Knowledge Centre (entries, sources, conflicts, gaps), hybrid retrieval (fastembed + faiss, keyword), verification and trust | Working |
| AI runtime | Provider registry (Groq, Cerebras, SambaNova, Gemini, OpenAI, Anthropic), task profiles, fallback, usage and cost records | Working |
| Tools | Tool registry, execution engine, approvals, idempotency, audit (`ToolExecution`) | Working |
| Agents | Receptionist, Sales, Support, Follow-up, Business Assistant; orchestrator, handovers, metrics | Working, with known limits (§3) |
| Inbox | Web-widget conversations, staff replies, escalation, priority queue, push alerts (Web Push through LeadPulse) | Working; one channel only |
| Leads | `CapturedLead` (exactly one per conversation): status, owner, follow-up date, estimated value, notes, location, department | Working; no pipelines |
| Platform (M6) | Capability registry, entitlements, server navigation, locations, departments, member scoping, onboarding, widgets, requests | Working |
| Hardening (M6.1) | Admin-only changes, scoped notifications, outbound switch, unpaid AI cap, billing safeguard | Working |
| Outbound (older product) | `lead.Lead`, `campaign`, `interaction` (Klaviyo email), meetings | Working for email only; account-level, not per business |
| DaleAI (older) | Insights, actions, config; `ask` deprecated, sunset 2027-06-30 | Legacy |
| Restaurant | Industry template, menu knowledge category, reservation *requests* | Partial |
| Website | `frontend/static/html/receptionist.html`: a single 6,000-line Vue 3 page | Working |
| Flutter | `mobile/`: dashboard, inbox, leads, knowledge, agents, platform screens | Working |

## 2. Incomplete and missing capabilities

| Capability | Today | Missing |
|---|---|---|
| Customer identity and memory | Phase 1 done: profiles, verified contacts, stated, inferred and verified memory, consent, reversible merge, export and erasure | Automated contact verification (needs a Phase 4 messaging provider); non-chat channels (Phase 4). AI read access is done (Phase 3: permitted tools, owner setting, department and location scope) |
| CRM pipelines | Phase 2 done: pipelines, stages, deals, lost reasons, conversion, sales reports | Forecasting; verified revenue (needs payments/POS, Phase 6) |
| Follow-up | Phase 2 done: one `FollowUp` queue, completion history, reminders, overdue/escalation alerts, daily summaries (in-app and Web Push) | Native mobile push (owner decision, §5); email/SMS reminders (Phase 4) |
| Omnichannel | Web widget only | Email inbox channel, WhatsApp, Instagram, Messenger, SMS (none built) |
| Customer experience | Widget only | Public business pages, booking, ordering, customer portal, customer access tokens |
| Restaurant operations | Reservation requests | Menu models, tables, availability engine, orders, kitchen workflow, payments |
| Workflows | None (agents and tools are event-driven, but nothing is configurable) | Trigger/condition/action engine and builder |
| Analytics | Overview, agent performance, AI usage | A metrics layer, dashboards per role, and an analyst grounded in that layer |
| Industries | General and restaurant templates; others listed as planned | Hospitality, real estate, retail and others |
| Enterprise | Locations, departments, role scoping | Location managers, granular permissions, central audit, API keys, webhooks, SSO |
| Flutter push | Web Push only, in browsers | Native mobile push without Firebase (needs a decision, §5) |
| Media storage | Local `MEDIA_ROOT` | Object storage (Supabase Storage preferred) for menu images and attachments |

## 3. Architectural weaknesses and technical debt

1. **No customer entity.** A `CapturedLead` is fixed 1:1 to a conversation, so a returning customer becomes a new lead each time. Phase 1 addresses this.
2. **Two lead models.** `lead.Lead` (outbound, account-level) and `receptionist.CapturedLead` (inbound, business-level). They are still separate: Phase 2's CRM builds on `CapturedLead` and `Customer` only, and outbound `lead.Lead` records are not part of it. Reconciling them is open for a later phase.
3. **Single-file clients.** The website is one 6,000-line Vue page, and `dashboard_api.dart` is 3,000 lines. New modules go in separate sections and files; splitting the page needs a build step and is deferred until a module requires it.
4. **Large view modules.** `receptionist/views.py` and `platform_views.py` are big. New domains get their own modules (`customers/`, later `crm/` and `restaurant/`), plugged into `BusinessViewSet` the way `PlatformActions` is.
5. **Embeddings.** Stored as JSON and searched with in-process faiss. This is fine at current scale; evaluate pgvector before any separate vector database (Phase 11).
6. **ASGI serves HTTP only.** There is no live WebSocket push yet, so the dashboards poll.
7. ~~**Sales Agent qualification and intent detection** are unreliable~~. Resolved in Phase 3: a rule-based intent classifier with confidence, per-industry qualification profiles with a transparent score, and a code safety net (`docs/AGENT_INTELLIGENCE.md` §3–4). Free-form details are still lost if the 20B model skips the tool.
8. **Release config.** The APK is signed with the debug key, and production needs `--dart-define=API_BASE_URL`.

## 4. Security risks (ongoing)

| Risk | Status |
|---|---|
| Member privilege escalation | Fixed in M6.1 |
| Notification data leaks | Fixed in M6.1 |
| Customer PII growth (Phase 1 adds contact and memory records) | Mitigated in M7: business-scoped, scope-filtered, internal notes never exposed to customers or customer-facing AI, consent and erasure workflows, audit events |
| Staff AI tools ignoring location/department scope | Fixed in M8: `get_lead`, `list_leads_needing_attention` and `get_business_summary` (and all new CRM tools) apply the acting person's scope; tested |
| Identity merges joining two people | Planned mitigations: no automatic merge on unverified data; merges are manual, curator-only, audited and reversible |
| Future channel webhooks | Each integration must verify signatures and be idempotent (Phase 4) |
| Customer-facing tokens | Phase 5 must use signed, scoped, expiring tokens and never expose staff APIs |
| Regulated industries | Healthcare and finance need a separate privacy and regulatory review before any sensitive records (Phase 9) |

## 5. Decisions that need the owner (not blocking current work)

- **Native mobile push without Firebase.** Options are UnifiedPush/ntfy, APNs directly on iOS, or an in-app inbox only.
- **Paid channel providers.** WhatsApp, SMS and email sending services need accounts and credentials. Adapters will be built against mocks and marked "awaiting credentials".
- **Payments and POS providers** for restaurant orders.
- **Staticfiles history.** Whether to remove the 163 tracked collectstatic files from Git.

## 6. Dependencies between phases

```
P1 Customer intelligence ─┬─> P2 CRM (deals attach to customers)
                          ├─> P4 Omnichannel (channel identities resolve to customers)
                          ├─> P5 Customer experience (portal identity = verified customer)
                          └─> P8 Analytics (returning customers, retention)
P2 CRM ───────────────────┬─> P3 Agents (qualification writes pipeline stages)
                          └─> P7 Workflows (stage-change triggers)
P6 Restaurant ────────────┬─> needs P5 for public booking and ordering
                          └─> needs P4 for customer notifications
P7 Workflows ─────────────> uses P4 channels and P2/P6 events
P11 Security/perf         continuous; full audit before P12
```

## 7. Phases, scope and acceptance criteria

| # | Phase | Acceptance criteria | State |
|---|---|---|---|
| 0 | Baseline | Clean committed baseline; roadmap; test baseline recorded | ✅ |
| 1 | Customer intelligence (M7) | Customer profiles per business. Contacts with verification. Memory that separates stated, inferred and verified facts. Consent history. Duplicate detection plus manual, reversible, audited merge. Export and erasure. Scope-filtered directory, profile and timeline on web and Flutter. Existing leads backfilled without data loss. Isolation, scope and role tests. | ✅ done (M7) |
| 2 | CRM (M8) | Configurable pipelines and stages, deals linked to customers, loss reasons, follow-up queue with overdue alerts, actual vs estimated values, sales analytics from records | ✅ done (M8). Verified revenue awaits a payment/POS integration; forecasting is planned |
| 3 | Agents | Better Sales qualification and intent detection; justified new agents (Booking, Analytics); agents read customer context only through permitted tools; observability | ✅ done (M9). Intents, qualification, support escalation, follow-up and assistant tools, per-turn records and observability. Booking waits for Phase 6's availability engine; Analytics and Customer Success are covered by existing agents. Cost is estimated only (no provider billing data) |
| 4 | Omnichannel | Unified inbox with a channel field. Email first, then WhatsApp, Instagram, Messenger and SMS adapters with signature verification, idempotency, delivery status and retries. Honest "awaiting credentials" states. | ⏳ |
| 5 | Customer experience | Public business pages, customer tokens, self-service portal (bookings, preferences, consent), widget recognition with consent | ⏳ |
| 6 | Restaurant | Menu, tables, availability engine with database-level double-booking protection, orders, kitchen statuses, notifications | ⏳ |
| 7 | Workflows | Trigger/condition/action engine on Celery: idempotent, loop-safe, audited, with a simple builder | ⏳ |
| 8 | Business intelligence | Metrics layer, role dashboards, analyst answers from that layer that state their periods | ⏳ |
| 9 | Industries | Hospitality, real estate, retail, education, professional services (templates, widgets, workflows) | ⏳ |
| 10 | Enterprise and mobile | Location managers, granular permissions, central audit, API keys, webhooks, SSO review, Flutter operational parity | ⏳ |
| 11 | Security and performance | Full audit, indexes and N+1 review, monitoring, backup and restore drills | ⏳ |
| 12 | Commercial release | Entitlement and billing verification, production config, deployment docs, release validation | ⏳ |

Each phase is delivered as its own milestone and commit, with tests, documentation and an update to this table. Anything that needs the owner's authorisation is listed in §5 and is never done silently: production deploys, remote pushes, live billing changes, paid services, real customer messages, and destructive or irreversible data operations.
