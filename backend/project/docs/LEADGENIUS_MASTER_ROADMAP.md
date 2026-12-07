# LeadGenius 3.0 — Master Roadmap

**Status as of 2026-12-06 (branch `leadgenius-3`)**

| Phase | State |
|---|---|
| Phase 0, baseline | Done |
| Phase 1, customer intelligence | ✅ Done (Milestone 7); see `docs/CUSTOMER_INTELLIGENCE.md` |
| Phase 2, CRM and sales | ✅ Done (Milestone 8); see `docs/CRM.md` |
| Phase 3, agent intelligence | ✅ Done (Milestone 9); see `docs/AGENT_INTELLIGENCE.md` |
| Phase 4, omnichannel communication | ✅ Done in code (Milestone 10); see `docs/OMNICHANNEL.md`. Every channel except the website chat is *implemented, awaiting credentials*: email was validated end to end locally against a Mailgun stand-in, and nothing has run against a real provider yet |
| Phase 5, customer experience | ✅ Done in code (Milestone 11); see `docs/CUSTOMER_EXPERIENCE.md`. Public pages, branding, catalogue, enquiries and requests, passwordless customer portal, truthful notifications, recorded analytics, web and Flutter customer mode, workspace screens. Sign-in codes and customer updates need a connected email or SMS channel, which is still awaiting credentials; until then customers use their private request link and see updates in the portal |
| Phase 6, restaurant operations | ✅ Done in code (Milestone 12); see `docs/RESTAURANT_OPERATIONS.md`. Orders are partial: no online payment, no delivery |
| Phases 7–10, 12 | Not started (workflow automation, business intelligence layer, further industries, enterprise, commercial release) |
| Phase 11, security and performance | **Production readiness audit done (2026-12-06)**: see `docs/PRODUCTION_READINESS_AUDIT.md`. Verdict: ready for internal testing and staging, not for commercial production. Launch blockers are in `docs/PRODUCTION_LAUNCH_CHECKLIST.md` |
| AI reliability overhaul | **Done locally (2026-12-06), not committed**. Live evaluation of 39 turns: escalations went from 14 to 0 and empty replies from 3 to 0. Final run P50 840 ms, P95 2.7 s, and greetings about 40 ms. Fixes: small talk, unknown questions no longer escalate, date and restaurant facts in prompts, menu search, tool-result fallback, and Gemini in the customer chain. Dale is now an AI guide with a scripted fallback, and per-turn stage timings appear on the agents dashboard. Production throughput needs paid provider capacity. See `docs/AI_RELIABILITY_OVERHAUL.md` |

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

**After Phase 4 (M10):**

| Suite | Result |
|---|---|
| Backend (SQLite settings) | 980 tests, 2 skipped. 71 new omnichannel tests pass. The only failures are the known ones: the health check, the chat concurrency timing test and the SameConversationRace cascade |
| Backend (PostgreSQL) | The omnichannel tests pass. Full runs in the default order now always cascade ("connection already closed") after `test_concurrency`, **and the pre-Phase 4 commit does exactly the same**. Run with `test_concurrency` last, both the Phase 4 tree (980 tests) and the pre-Phase 4 commit (909 tests) fail the same 10 thread-based tests, through TransactionTestCase flushes ("pending trigger events") and closed connections, and nothing else. This is test isolation in the threaded tests, not a Phase 4 regression, but it needs fixing (§3) |
| Email end to end (dev stack) | A signed inbound email gave an AI reply, which was delivered to a local Mailgun stand-in with threading headers. A signed delivery event set DELIVERED, a threaded reply joined the same conversation, and a staff reply was delivered. Bad signatures and duplicates were refused, and no secret appeared in the logs |
| Flutter `test` | 102 pass (7 new inbox tests) |
| Flutter `analyze` | The same 3 known infos |
| Web smoke test (Puppeteer) | Inbox: list, filters, search, conversation, note, priority, take over and hand back, website reply, analytics. Channels: status, webhook URLs, connect form (stored keys never on the page), hours. Customer verification refusal. Member restrictions. No horizontal overflow at 390 or 320 px |
| Builds | The Android release APK builds (63.7 MB) |

**After Phase 5 (M11):**

| Suite | Result |
|---|---|
| Backend (PostgreSQL) | **1045 tests OK** (1 skipped: the Redis throttle test when Redis is not reachable from the test run). The isolation fix (`65706db`) took the full run from 616 errors to 980/980 before Phase 5 work began |
| Backend (SQLite settings) | 1045 tests, 2 skipped. 65 new customer-experience tests pass. The only failures are the two known, SQLite-only ones: the health check (`memory://` broker in test settings) and the chat concurrency timing test |
| Web smoke test (Puppeteer) | Workspace Customer page (branding validation and save, catalogue add and publish, public information, analytics with "not enough data yet"), Customer requests (accept a booking, no accept on an enquiry, true notification statuses), member read-only, the public page hides unpublished items. No horizontal overflow at 320, 390, 768 or 1024 px |
| Flutter `test` | 112 pass (10 new customer-mode tests) |
| Flutter `analyze` | The same 3 known infos |
| Live API check | Flutter `CustomerApi` against the local backend: page, catalogue, enquiry, portal, request, conversation reply (answered by the AI pipeline) |
| Builds | The Android debug APK builds. Not installed on the Pixel 9 Pro AVD: its data partition is full (`INSTALL_FAILED_INSUFFICIENT_STORAGE`) |

**After Phase 6 (M12, restaurant operations):**

| Suite | Result |
|---|---|
| Backend (PostgreSQL) | **1135 tests OK** (1 skipped: the Redis throttle test). That is the 1045-test Phase 5 baseline plus 90 restaurant tests, including the two threaded concurrency tests (last-table race, walk-in vs booking) |
| Backend (SQLite settings) | 1135 tests, 7 skipped (the PostgreSQL-only concurrency tests among them). The only failures are the two known SQLite-only ones: the health check and the chat concurrency timing test |
| Web smoke test (Puppeteer) | Customer page: menu with allergen text, book a table (server times, confirmed), order with a required modifier refused by the server and then a server total, portal booking and order lists with cancel, and no overflow at 360 px. Workspace: Restaurant (Today, Floor & tables, Menu, Settings, Reports with verified revenue), Orders (accept), Kitchen display, and no overflow at 390 px |
| Flutter `test` | 119 pass (7 new restaurant tests) |
| Flutter `analyze` | The same 3 known infos |
| Builds | The Android debug APK builds |

**Production readiness audit (2026-12-06):**

| Suite | Result |
|---|---|
| Backend (PostgreSQL) | **1166 tests OK** (1 skipped): the 1135 Phase 6 baseline plus 31 audit tests (cross-tenant route sweep, auth brute force, billing, heartbeat, CORS, AI reply checks) |
| Backend (SQLite settings) | 1166 tests, 7 skipped. Only the two known SQLite-only failures |
| Web (headless Chrome) | All 23 workspace pages and 8 public pages: no page errors, no failed requests, no overflow at 1366, 390 or 360 px |
| Flutter | 119 tests pass; `analyze` shows the same 3 infos; the Android release APK builds; the iOS release builds (unsigned) after raising the target to iOS 14 |
| Production image | Built and run with `DEBUG=False`: no secrets in the image, static files served, dev pages hidden, HTTPS redirect and security headers on |

**Release-readiness pass (2026-12-07):**

| Suite | Result |
|---|---|
| Backend (PostgreSQL) | **1213 tests OK** (1 skipped): 1194 after the AI reliability overhaul plus 19 (page security, database options, knowledge trust and failures, end-to-end scenarios A–F) |
| Flutter | 122 tests pass; `analyze` finds no issues; the Android release APK builds |
| Release image | Non-root, CSP and HSTS on, vendored libraries served, `/ready/` ok; browser sweep clean |

See `PRODUCTION_READINESS_AUDIT.md` §9, `PRODUCTION_BLOCKERS.md` and `PRODUCTION_DEPLOYMENT_RUNBOOK.md`.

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
| Restaurant (Phase 6) | `receptionist/restaurant/`: menus with modifiers and allergens, areas, tables and combinations, the availability engine (row locks plus a PostgreSQL exclusion constraint), reservations, waitlist, walk-ins, dining sessions, Decimal pricing, orders, kitchen display, offline payment records, reports, AI tools and a Booking Agent; web, customer page and Flutter screens (`docs/RESTAURANT_OPERATIONS.md`) | Working; orders partial (no online payment, no delivery) |
| Website | `frontend/static/html/receptionist.html`: a single Vue 3 page of about 8,700 lines | Working |
| Flutter | `mobile/`: dashboard, inbox, leads, knowledge, agents, platform screens | Working |

## 2. Incomplete and missing capabilities

| Capability | Today | Missing |
|---|---|---|
| Customer identity and memory | Phase 1 done: profiles, verified contacts, stated, inferred and verified memory, consent, reversible merge, export and erasure | Automated verification is built (Phase 4) and works once an email or SMS channel is connected. AI read access is done (Phase 3: permitted tools, owner setting, department and location scope) |
| CRM pipelines | Phase 2 done: pipelines, stages, deals, lost reasons, conversion, sales reports | Forecasting; verified revenue (needs payments/POS, Phase 6) |
| Follow-up | Phase 2 done: one `FollowUp` queue, completion history, reminders, overdue/escalation alerts, daily summaries (in-app and Web Push) | Native mobile push (owner decision, §5); reminders sent to customers by email or SMS (Phase 4 delivers replies only; outbound reminders need consent rules and approval) |
| Omnichannel | Phase 4 done in code: unified inbox, Mailgun email, WhatsApp Cloud, Instagram, Messenger, Twilio SMS, identity, verification, delivery tracking, analytics | Real provider accounts and live tests (owner approval); Meta app review; virus scanning (ClamAV sidecar); marketing/broadcast sending; native push |
| Customer experience | Widget only | Public business pages, booking, ordering, customer portal, customer access tokens |
| Restaurant operations | Phase 6 done: menu, tables, availability engine, reservations, waitlist, walk-ins, orders, kitchen, offline payment records | Online payment provider (owner decision, §5); delivery orders; live kitchen push (WebSockets); mobile menu editing and settings; deposits |
| Workflows | None (agents and tools are event-driven, but nothing is configurable) | Trigger/condition/action engine and builder |
| Analytics | Overview, agent performance, AI usage | A metrics layer, dashboards per role, and an analyst grounded in that layer |
| Industries | General and restaurant templates; others listed as planned | Hospitality, real estate, retail and others |
| Enterprise | Locations, departments, role scoping | Location managers, granular permissions, central audit, API keys, webhooks, SSO |
| Flutter push | Web Push only, in browsers | Native mobile push without Firebase (needs a decision, §5) |
| Media storage | Local `MEDIA_ROOT` | Object storage (Supabase Storage preferred) for menu images and attachments |

## 3. Architectural weaknesses and technical debt

1. **No customer entity.** A `CapturedLead` is fixed 1:1 to a conversation, so a returning customer becomes a new lead each time. Phase 1 addresses this.
2. **Two lead models.** `lead.Lead` (outbound, account-level) and `receptionist.CapturedLead` (inbound, business-level). They are still separate: Phase 2's CRM builds on `CapturedLead` and `Customer` only, and outbound `lead.Lead` records are not part of it. Reconciling them is open for a later phase.
3. **Single-file clients.** The website is one Vue page of about 8,700 lines, and `dashboard_api.dart` is 3,000 lines. New modules go in separate sections and files; splitting the page needs a build step and is deferred until a module requires it.
4. **Large view modules.** `receptionist/views.py` and `platform_views.py` are big. New domains get their own modules (`customers/`, later `crm/` and `restaurant/`), plugged into `BusinessViewSet` the way `PlatformActions` is.
5. **Embeddings.** Stored as JSON and searched with in-process faiss. This is fine at current scale; evaluate pgvector before any separate vector database (Phase 11).
6. **ASGI serves HTTP only.** There is no live WebSocket push yet, so the dashboards poll.
7. ~~**Sales Agent qualification and intent detection** are unreliable~~. Resolved in Phase 3: a rule-based intent classifier with confidence, per-industry qualification profiles with a transparent score, and a code safety net (`docs/AGENT_INTELLIGENCE.md` §3–4). Free-form details are still lost if the 20B model skips the tool.
8. **Release config.** The APK is signed with the debug key, and production needs `--dart-define=API_BASE_URL`.
9. **PostgreSQL test isolation (found in Phase 4, pre-existing) — fixed at the start of Phase 5 (commit `65706db`; root causes in `docs/CUSTOMER_EXPERIENCE.md` §19).** The threaded tests (`test_concurrency`, CRM concurrent stage moves, dashboard sockets, DaleAI configuration) leave the shared connection closed or the database with pending trigger events, which cascades through later tests in a full PostgreSQL run. The SQLite run and each module run alone were unaffected. The actual causes were a skipped Redis throttle test that left its class transaction open, and the dashboard socket test letting Channels close the shared connection mid-transaction. Both were fixed in the tests without disabling or weakening anything; the full PostgreSQL run went from 616 errors to 980/980.

## 4. Security risks (ongoing)

| Risk | Status |
|---|---|
| Member privilege escalation | Fixed in M6.1 |
| Notification data leaks | Fixed in M6.1 |
| Customer PII growth (Phase 1 adds contact and memory records) | Mitigated in M7: business-scoped, scope-filtered, internal notes never exposed to customers or customer-facing AI, consent and erasure workflows, audit events |
| Staff AI tools ignoring location/department scope | Fixed in M8: `get_lead`, `list_leads_needing_attention` and `get_business_summary` (and all new CRM tools) apply the acting person's scope; tested |
| Identity merges joining two people | Planned mitigations: no automatic merge on unverified data; merges are manual, curator-only, audited and reversible |
| Channel webhooks (Phase 4) | Signed with each channel's own secret, rate-limited and idempotent. Attachments are type-checked but not virus-scanned until a ClamAV sidecar is approved |
| Customer-facing tokens (Phase 5) | Random bearer tokens stored hashed, scoped to one business and to one request or the customer's own records, expiring (30 or 7 days) and revocable; enumeration-safe sign-in; public routes are separate from staff APIs |
| Regulated industries | Healthcare and finance need a separate privacy and regulatory review before any sensitive records (Phase 9) |

## 5. Decisions that need the owner (not blocking current work)

- **Native mobile push without Firebase.** Options are UnifiedPush/ntfy, APNs directly on iOS, or an in-app inbox only.
- **Paid channel providers (Phase 4 built; accounts needed).** Mailgun (email), the Meta WhatsApp Cloud API, Instagram and Messenger (Meta app review), and Twilio (SMS). Each needs an account, the owner's approval to connect it, and a first real test message. Africa's Talking is the likely second SMS provider for East Africa.
- **Channel plan placement.** Channels (`communication_integrations`, partial) are offered on every plan today, like the other non-planned capabilities. Decide whether they stay on all plans.
- **Attachment virus scanning.** Optional ClamAV scanning is built (Phase 5, `ATTACHMENT_SCANNER=clamd`) and off by default. Running a `clamd` container (2–4 GB RAM, roughly $10–30 a month) is recommended before real customer files arrive; it needs the owner's approval (`docs/CUSTOMER_EXPERIENCE.md` §21).
- **Customer page domain.** Set `PUBLIC_SITE_URL` to the production HTTPS origin; per-business custom domains are not built.
- **Payments and POS providers** for restaurant orders. Phase 6 is payment-ready but provider-free: staff record offline payments (unverified), PENDING/FAILED are reserved, and `verified_revenue` stays 0 until a provider sends signed confirmations. Candidates are Flutterwave, Pesapal, MTN/Airtel mobile money, or Stripe. None has been chosen (`docs/RESTAURANT_OPERATIONS.md` §29).
- **PostgreSQL `btree_gist`.** Migration `0037` runs `CREATE EXTENSION IF NOT EXISTS btree_gist`. The production database role must be allowed to do this, or a DBA must create the extension first.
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
| 2 | CRM (M8) | Configurable pipelines and stages, deals linked to customers, loss reasons, follow-up queue with overdue alerts, actual vs estimated values, sales analytics from records | ✅ done (M8). Verified revenue awaits a payment/POS integration (Phase 6 reports show it as 0 with that note); forecasting is planned |
| 3 | Agents | Better Sales qualification and intent detection; justified new agents (Booking, Analytics); agents read customer context only through permitted tools; observability | ✅ done (M9). Intents, qualification, support escalation, follow-up and assistant tools, per-turn records and observability. Booking was added in Phase 6, on the availability engine. Analytics and Customer Success are covered by existing agents. Cost is estimated only (no provider billing data) |
| 4 | Omnichannel | Unified inbox with a channel field. Email first, then WhatsApp, Instagram, Messenger and SMS adapters with signature verification, idempotency, delivery status and retries. Honest "awaiting credentials" states. | ✅ (in code; live tests pending) |
| 5 | Customer experience | Public business pages, customer tokens, self-service portal (bookings, preferences, consent), widget recognition with consent | ✅ done in code (M11). Requests are not bookings until a person accepts them (availability is Phase 6). Live delivery of codes and updates waits for a connected channel. Flutter has customer mode; Phase 5 workspace screens are web only |
| 6 | Restaurant | Menu, tables, availability engine with database-level double-booking protection, orders, kitchen statuses, notifications | ✅ done in code (M12). The menu, tables, reservations, waitlist, walk-ins, orders and kitchen work on the backend, web, customer page and Flutter. **Orders are partial**: there is no online payment (offline records only, `verified_revenue` 0) and no delivery. Customer messages need a connected channel. The kitchen display polls. Mobile has no menu editing or settings. See `docs/RESTAURANT_OPERATIONS.md` |
| 7 | Workflows | Trigger/condition/action engine on Celery: idempotent, loop-safe, audited, with a simple builder | ⏳ |
| 8 | Business intelligence | Metrics layer, role dashboards, analyst answers from that layer that state their periods | ⏳ |
| 9 | Industries | Hospitality, real estate, retail, education, professional services (templates, widgets, workflows) | ⏳ |
| 10 | Enterprise and mobile | Location managers, granular permissions, central audit, API keys, webhooks, SSO review, Flutter operational parity | ⏳ |
| 11 | Security and performance | Full audit, indexes and N+1 review, monitoring, backup and restore drills | 🟡 Audit done (2026-12-06, `docs/PRODUCTION_READINESS_AUDIT.md`): 20 findings fixed locally, including secrets in the image, a missing scheduler, brute-force protection and invisible errors. Monitoring, backups and restore drills need production infrastructure (owner) |
| 12 | Commercial release | Entitlement and billing verification, production config, deployment docs, release validation | ⏳ |

Each phase is delivered as its own milestone and commit, with tests, documentation and an update to this table. Anything that needs the owner's authorisation is listed in §5 and is never done silently: production deploys, remote pushes, live billing changes, paid services, real customer messages, and destructive or irreversible data operations.
