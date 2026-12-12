# LeadGenius — Known Limitations and Technical Debt

**As of 2026-12-06**, after the production readiness audit. IDs refer to `PRODUCTION_READINESS_AUDIT.md`. This list is not exhaustive for modules that were never built: see §1.

## 1. Not built

| Area | State |
|---|---|
| Workflow automation | No trigger, condition or action engine and no builder (roadmap Phase 7) |
| Business intelligence layer | Per-module reports only. No shared metrics layer, no role dashboards, no forecasting (Phase 8) |
| Industry templates | General and Restaurant only. Real estate, hospitality, retail, e-commerce, automotive, education, healthcare, professional services and financial services are planned (Phase 9). Healthcare and finance need a separate privacy and regulatory review |
| Enterprise | No location-manager role, granular permissions, central audit view, business API keys or webhooks, or SSO (Phase 10) |
| Restaurant online payment | No provider. Staff-recorded offline payments only; verified revenue is 0 |
| Restaurant delivery | Not built |
| Booking deposits | Not built |
| Native mobile push | Not built (Web Push only, through LeadPulse) |
| Voice calling | Not built. No voice provider: LeadGenius cannot place, receive or record calls. The AI never offers a call, and a call follow-up is a reminder for a person (COMMUNICATION_CAPABILITIES.md) |
| Live updates | No WebSockets: ASGI serves HTTP only, the kitchen display polls every 5 s and the inbox every 25 s (RT-01) |
| Object storage | Files on local disk (STO-01) |
| Per-business custom domains for customer pages | Not built |
| Usage-based billing | AI usage is recorded with an estimated cost. Messages, storage and automation runs are not metered for billing |

## 2. Partial or conditional

- **Customer channels:** email, SMS, WhatsApp, Instagram and Messenger are built and mock-tested, but none is live-tested (COM-01). Customer sign-in codes and notifications depend on one.
- **AI action turns** (bookings, orders, lead capture) run only on Groq models, the only ones marked tool-capable. A rate limit or outage hands those conversations to staff (AI-03).
- **AI contact promises:** checked in code against the communication resolver, in all ten bot languages (COMMUNICATION_CAPABILITIES.md §4.3). The check is pattern based. A reply in another language is only checked for channel names, and a channel is only promised once real messages have been received and sent on it.
- **AI wording:** prompts plus code checks. The booking-claim correction (AI-01) covers restaurant bookings; other action claims rely on tool results and prompts. The AI can understate a real result (AI-04: a confirmed booking described as "will confirm shortly", without the reference).
- **AI cost** is estimated from token counts and a price table. Some models have no verified price, and no provider billing data is read.
- **Malware scanning** is built but off (SEC-06).
- **Billing:** Stripe in test mode only. Prices are in AUD only and exclude GST; no tax is charged until the GST decision (`pricing.TAX_INCLUSIVE`, Stripe Tax off). Other markets need a price entry per plan in `accounts/pricing.py`. Card and invoice changes need the Stripe Customer Portal saved once in the Dashboard. Lowering billed locations is a support task (PLATFORM.md). See BILL-02.
- **Mobile:**
  - Android release builds are signed with the debug key.
  - Builds need `--dart-define=API_BASE_URL` (the default points at the emulator and localhost).
  - Tokens are in SharedPreferences.
  - Restaurant menu editing, settings and reports are web-only.
  - No real-device test has been run (MOB-02).
- **Flutter web** can only call the API once its exact origin is in `EXTRA_CORS_ALLOWED_ORIGINS`.
- **Onboarding:** the full journey with real email verification has not been run end to end.

## 3. Security debt

| ID | Item |
|---|---|
| SEC-11 | Staff and customer tokens are kept in browser localStorage. The page CSP (`connect-src 'self'`) limits where a stolen token could be sent |
| SEC-14 | The page CSP still allows `'unsafe-inline'` and `'unsafe-eval'`: inline scripts, Vue's in-browser template compiler and the Tailwind in-browser build need them |
| MOB-03 | Mobile tokens are in SharedPreferences, not Keychain/Keystore-backed secure storage |
| SEC-07 | Localhost development TLS private keys are committed to Git |
| — | Staff device tokens have no time-based expiry (revoked by logout or the session list) |

## 4. Performance and scale debt

- The database statement timeout is available (`DB_STATEMENT_TIMEOUT_MS`) but off by default (PERF-02).
- Tailwind compiles styles in the browser from a pinned local copy; a static stylesheet would paint faster (PERF-03).
- `agents/performance` runs about 90 queries per call (constant, not growing).
- Embedding search is in-process faiss per business. Move to pgvector or similar before thousands of businesses.
- `icontains` searches (customers, reservations) have no trigram indexes.
- No load test has been run. Capacity figures in the audit are planning estimates. Query counts of the main lists are constant from 20 to 200 records (audit §9.3).

## 5. Code and documentation debt

- Two lead models: `lead.Lead` (outbound, account-level) and `CapturedLead` (inbound, business-level).
- The legacy DaleAI module; `ask` is deprecated with a sunset date of 2027-06-30.
- The product guide (Dale) runs only three actions; guide analytics has no UI (staff API only). See `docs/AI_GUIDE.md` § Limitations.
- The legacy outbound campaign product (Brevo, Klaviyo, Hunter, NeverBounce).
- `interaction/consumers.py` (WebSocket) is not mounted.
- `django_celery_beat` is installed but the default scheduler is used.
- Single-file web clients: `receptionist.html` is about 8,700 lines and has no build step. Third-party libraries are vendored and pinned in `frontend/static/vendor/` (upgrade steps in its README).
- The local dev Docker image predates `django-redis` in `requirements.txt`; rebuild it (`docker compose build`) to run `check --deploy` inside the dev container.
- 163 stale collectstatic files are tracked in Git. The image now builds its own, but the tracked copies are misleading.
- Root-level documents from earlier milestones are out of date: `PRODUCTION_SUMMARY.md`, `SYSTEM_READY.md`, `SETUP_COMPLETE.md`, `FRONTEND_COMPLETE.md`, `PHASE_*`. `DEPLOYMENT.md` is marked superseded.
- Error format is mostly `{"error": …}`, but DRF validation errors return field dictionaries.

## 6. Test suite notes

Two tests fail only under the SQLite test settings, for environmental reasons, and pass on PostgreSQL:
- the readiness check (`memory://` broker)
- a chat-concurrency timing test (SQLite serialises the threads)

Not covered by automated tests:
- load
- real devices
- live providers
- backup restore

## 7. Website install

See `ZERO_TOUCH_INSTALL.md`.
- Sites with no connector still need someone to paste the code. LeadGenius emails that person the steps and notices the chat by itself, but cannot install it on Shopify, Wix, Squarespace and similar sites without the platform apps described there.
- `wp-inject/test` and `wp-inject/apply` in `views.py` are not used by any screen and fetch the user-supplied site URL without `safe_fetch`. Do not expose them as they are.
- The hourly watcher reads only the homepage. A site that shows the chat only on inner pages is caught by the widget's own report instead.
