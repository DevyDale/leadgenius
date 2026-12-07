# LeadGenius — Production Readiness Audit

**Date:** 2026-12-06, updated 2026-12-07 by the release-readiness pass (§9) · **Branch:** `leadgenius-3` · **Audited from:** `550518a` (Phase 6 docs), then the local commits listed in §8 and §9.
Nothing was pushed or deployed. No production system, paid service or real customer was touched.

Companion documents:

| Document | Purpose |
|---|---|
| `docs/PRODUCTION_DEPLOYMENT_GUIDE.md` | How to deploy, with the reasons |
| `docs/PRODUCTION_DEPLOYMENT_RUNBOOK.md` | The deployment as a step-by-step checklist (14 sections) |
| `docs/PRODUCTION_BLOCKERS.md` | What still blocks launch, grouped by who can clear it |
| `docs/PRODUCTION_LAUNCH_CHECKLIST.md` | What to do before the first paying customer |
| `docs/EXTERNAL_INTEGRATIONS_STATUS.md` | Every provider: mock-tested or live-tested |
| `docs/KNOWN_LIMITATIONS.md` | What is incomplete or carried as debt |

---

## 1. The answer

**LeadGenius is ready for internal testing and for a staging deployment. It is not ready for commercial production.** With the conditions in §1.2 met, a small paid pilot is reasonable: a handful of businesses who know what is and is not live.

### 1.1 Evidence behind that answer

- **The core works and is well tested:**
  - 1,166 backend tests pass on PostgreSQL. That is the 1,135-test baseline plus 31 added by this audit.
  - Every one of the 195 staff API routes was swept for cross-tenant access, using real object IDs from another account. No leak was found.
  - The website loads every workspace page and public page without errors or overflow.
  - Flutter passes its tests, and the Android release APK and the iOS release build both compile.
- **Several production defects would have caused real harm on the first deploy.** All of them are now fixed locally:
  - The container image carried every API key and private customer files.
  - The image fell back to `DEBUG=True`.
  - No scheduler ran.
  - Server errors went unlogged.
  - Login had no brute-force protection.
  - One script was missing from production, so the restaurant workspace would have broken.
- **Things that must exist before production cannot be completed from this repository.** They need credentials, accounts, money or decisions, listed in §1.2.
- **The brief lists modules that are not built.** These are workflow automation, the business-intelligence layer, industry templates beyond restaurants, and most "enterprise" features (§3).

### 1.2 What must happen before the first real commercial customer

Ordered by dependency. Details are in `PRODUCTION_LAUNCH_CHECKLIST.md`.

1. **Decide the hosting and file storage.** Uploaded files (menu and catalogue images, message attachments, knowledge documents) live on local disk, which is lost on every Fly.io deploy and is not shared between machines. Choose one of:
   - one host (a VM) where the web and worker containers share a mounted disk; or
   - an S3-compatible storage backend. This needs a small code change and is required on Fly.io and for more than one machine (§5, STO-01).
2. **Provision production PostgreSQL** with automated backups and point-in-time recovery, the `btree_gist` extension (or a role that may create it), and **one tested restore** (DB-01, DB-02).
3. **Provision Redis**, and run exactly **one Celery Beat** plus at least one worker. `/ready/` now reports whether background processing is alive (`"background": "ok"`).
4. **Set the production environment.** Use the list in the deployment guide, at minimum:
   - `SECRET_KEY`, `DEBUG=False`, `ALLOWED_HOSTS`, `DATABASE_URL`, `REDIS_URL`
   - `EXTRA_CORS_ALLOWED_ORIGINS`, `EXTRA_CSRF_TRUSTED_ORIGINS`, `NUM_TRUSTED_PROXIES`
   - `PUBLIC_SITE_URL`, `PUBLIC_WEBHOOK_BASE_URL`, `CREDENTIAL_ENCRYPTION_KEY`
   - real email settings
   - `SENTRY_DSN`
5. **AI capacity.** Put the Groq key on a paid tier, or verify tool calling on a second provider and register it. The dev key was rate-limited live during this audit, and every booking turn fell back to staff (AI-03).
6. **Connect at least one customer channel for real** (Mailgun email is the simplest) and send a live test. Customer sign-in codes, password resets and notifications depend on it (COM-01).
7. **Billing go-live decisions:**
   - Stripe live keys and a live webhook endpoint
   - the billing currency (the code default is AUD)
   - a real test payment and cancellation in live mode
8. **Decide on malware scanning** before accepting customer files. Either run ClamAV, or disable attachments and uploads for the pilot (SEC-06).
9. **Pin the web app's third-party scripts** (Vue, axios, Tailwind) instead of loading floating versions from public CDNs (SEC-12). This is a small, well-understood change.
10. **Mobile release:**
    - an Android signing key
    - Apple signing
    - builds with `--dart-define=API_BASE_URL=https://…`
    - tokens in secure storage
    - one real-device test on each platform
11. **Operations:**
    - uptime monitoring on `/ready/` (database, broker and background)
    - Sentry alerts
    - a named person to answer support email
    - a written incident procedure

For a **restaurant** pilot, also tell the restaurant that:
- online payment does not exist: staff record payments, and "verified revenue" stays at 0;
- delivery is not built;
- the kitchen display refreshes every 5 seconds.

---

## 2. Method and vocabulary

The code was audited directly; documentation was treated as a claim to check. Evidence came from:

- **Automated tests.** Three runs: the full PostgreSQL suite before and after the changes, and the full SQLite suite.
- **New probes added as tests.** A route-by-route cross-tenant sweep, auth brute-force tests, a background heartbeat, CORS, billing and AI reply checks.
- **A production-mode container.** The real `Dockerfile` image was built and run with `DEBUG=False` against the dev database (GET requests only).
- **Migrations.** Forward, backward and forward again on a scratch database, and under two restricted database roles.
- **Live calls against the dev stack:**
  - the login lockout and password-reset throttle;
  - a live AI conversation against Groq, using a synthetic restaurant that was deleted afterwards.
- **A query-count probe** at 20 and 200 records per business.
- **A browser sweep** (headless Chrome) of all 23 workspace pages and 8 public pages at 1366, 390 and 360 px.
- **Builds:** the Flutter tests, `analyze`, the Android release APK, and an unsigned iOS release build.

Each capability is rated on five levels:

| Level | Meaning |
|---|---|
| Implemented | The code exists and runs |
| Tested locally | Automated tests or local end-to-end runs |
| Tested with a real provider | A live call to the real external service succeeded |
| Production-configured | Settings, secrets and infrastructure exist for production |
| Production-ready | All of the above, with monitoring and a recovery path |

**No capability is production-configured today**, because no production environment exists.

---

## 3. Correction to the brief: what is actually built

The brief lists thirteen areas as "completed development". The code does not support that for several of them. The roadmap (`docs/LEADGENIUS_MASTER_ROADMAP.md` §7) has always shown Phases 7–12 as not started.

| Area in the brief | What the code contains |
|---|---|
| Customer intelligence, CRM and sales, agent intelligence, omnichannel, customer experience, restaurant operations | Built (Phases 1–6), with the limits in `KNOWN_LIMITATIONS.md`. Omnichannel and customer messaging are not live-tested with any provider |
| **Workflow automation** | **Not built.** There is no trigger, condition or action engine and no builder. Event-driven pieces exist: agents, tools with approvals, scheduled CRM alerts and the channel retry sweep. `test_workflow.py` tests the receptionist request flow, not an automation engine |
| **Business intelligence** | **Partial.** Per-module reports exist: overview, sales report, CRM overview, communication analytics, agent performance, AI usage, customer-page analytics and restaurant reports. A Business Assistant agent answers from tools. There is no shared metrics layer, no role dashboards and no forecasting |
| **Industry templates** | **Two implemented: General and Restaurant.** Nine are listed in code as planned (`agents/industries.py: PLANNED_INDUSTRIES`): real estate, hospitality, retail, e-commerce, automotive, education, healthcare, professional services and financial services |
| **Enterprise capabilities** | **Partial.** Built: accounts with owner, admin and member roles; businesses; locations; departments; member access scoping; the capability registry and entitlements; audit events per module. Not built: location managers as a role, granular permissions, a central audit view, API keys and webhooks for the business API, and SSO |
| Flutter improvements | Built for the dashboard, inbox, leads, knowledge, agents, platform, customer mode and restaurant operations. Menu editing, restaurant settings and reports are web-only |
| Security and performance work | Earlier hardening exists (M6.1, M8). This audit is the first platform-wide security and performance pass |
| Commercial readiness foundations | Stripe subscriptions, location pricing, trials and entitlements are built in test mode. There is no live billing configuration |

---

## 4. Scorecard

| Area | Status | Why |
|---|---|---|
| Architecture | **Ready with conditions** | One Django backend is the authority for everything; the clients only display. Tenancy is checked on every route (swept). The conditions: ASGI serves HTTP only (no live push); the web app is a single page of about 8,700 lines; legacy modules (DaleAI, outbound campaigns, `lead.Lead`) sit alongside the current product |
| Backend reliability | **Ready with conditions** | The PostgreSQL suite passes. Health now covers background processing, and errors are logged. The conditions: Beat must run as exactly one process; there is no statement timeout; `priority-queue` has no row limit |
| Database integrity | **Ready with conditions** | Constraints are in place, including the double-booking exclusion constraint. Migrations are reversible and tested forward, back and forward. The conditions: `btree_gist` must be available; **backups and restore have never been set up or tested** |
| Security | **Needs work** | Fixed: the secrets in the image, DEBUG falling back to on, brute-force protection and the dev pages. Open: unpinned CDN scripts with no CSP (P1), no malware scanning, tokens in localStorage and SharedPreferences, the container runs as root |
| AI reliability | **Needs work** | The failure handling (fallback, circuit breakers, deadlines, takeover, approvals) is well tested. But tool-using turns have a single provider (Groq), which was rate-limited live, and the AI's wording needed a code-level correction for booking claims |
| Communication integrations | **Blocked** | The website chat works end to end. Email, SMS, WhatsApp, Instagram and Messenger are built and mock-tested only: no credentials, no live test, and Meta app review hasn't started |
| Restaurant operations | **Ready with conditions** | Menu, tables, availability, reservations, walk-ins, orders and kitchen are tested, including PostgreSQL concurrency. The conditions: no online payment, no delivery, the kitchen display polls, customer messages need a channel |
| Workflow automation | **Not built** | See §3 |
| Business intelligence | **Needs work** | The reports come from real records, and unpaid orders are not counted as revenue. There is no metrics layer or forecasting. AI cost figures are estimates |
| Industry support | **Needs work** | General and Restaurant only |
| Enterprise capabilities | **Needs work** | Locations, departments, roles and member access are built and isolation is tested. No SSO, API keys or central audit view |
| Website | **Ready with conditions** | All pages load without errors or overflow. The conditions: pin the CDN scripts (SEC-12) and register the production origin with Google Sign-In |
| Flutter | **Needs work** | Tests pass, and the APK and iOS build compile. A release signing key, the production API URL at build time, secure token storage and real-device testing are still needed |
| Performance | **Ready with conditions** | Lists keep a constant query count (the two N+1 patterns are fixed). There is no load test. The embedding search is in-process |
| Infrastructure | **Blocked** | The Docker and Fly configuration is corrected, but no production environment, storage, backups or monitoring exist. Paid infrastructure needs owner approval |
| Billing | **Needs work** | Stripe in test mode works; signatures, out-of-order events and duplicate checkout (fixed) are handled. Live keys, currency, tax and a live end-to-end test are still to do |
| Customer onboarding | **Not verified** | The flow is covered by unit tests, and the pages load. A full journey with a real email inbox was not run (no email provider) |
| Documentation | **Ready with conditions** | The new guide, checklist, integration status and limitations documents are in place. Older root documents (`DEPLOYMENT.md`, `PRODUCTION_SUMMARY.md`, `SYSTEM_READY.md`) are out of date; `DEPLOYMENT.md` is now marked superseded |
| **Production readiness** | **Blocked** | The items in §1.2 need credentials, accounts, paid infrastructure and decisions |

---

## 5. Findings

Severity levels:
- **P0:** critical
- **P1:** high
- **P2:** medium
- **P3:** low

The release-readiness brief's classification maps onto these: P0 = **CRITICAL**, P1 = **HIGH**, P2 = **MEDIUM**, P3 = **LOW**, and status Owner = **BLOCKED** (needs credentials, money, permissions or a decision).

Status values:
- **Fixed:** changed locally, with evidence
- **Open:** not fixed; the reason is given
- **Owner:** needs a decision, credentials or spending

### 5.1 Summary

| ID | Sev | Status | Finding |
|---|---|---|---|
| SEC-01 | P0 | Fixed | The production image contained `.env` (all provider keys), TLS private keys and 168 private customer attachment files |
| SEC-02 | P0 | Fixed | The image ran with `DEBUG=True` whenever the host did not set `DEBUG` (it read the baked-in `.env`) |
| SEC-03 | P1 | Fixed | No brute-force protection on login, 2FA, password reset, registration or email verification |
| SEC-05 | P1 | Fixed | The production email default printed whole messages, including reset links, into the logs |
| BILL-01 | P1 | Fixed | A subscribed account could start a second Stripe checkout (double billing, orphaned subscription) |
| DEP-01 | P1 | Fixed | `fly.toml` had no Celery Beat, so follow-up alerts, daily summaries and the channel retry and rescan sweep would never run |
| DEP-02 | P1 | Fixed | Static files never reached production machines; `restaurant-workspace.js` returned 404 in production mode |
| OPS-01 | P1 | Fixed | With `DEBUG` off, tracebacks of server errors were logged nowhere |
| REL-02 | P1 | Fixed | No visibility of whether the worker and Beat were running |
| AI-01 | P1 | Fixed | Seen live: the AI said it would "hold that table" without booking. A code-level correction now applies |
| MOB-01 | P1 | Fixed | The iOS build failed (deployment target 13.0 against a plugin that needs 14.0) |
| AI-03 | P1 | Owner | Tool-using AI turns depended on one provider (Groq). Gemini now carries tool calls as the second provider (AI reliability overhaul); production keys on paid tiers are still needed |
| STO-01 | P1 | Owner | Uploaded and private files are on local disk: lost on redeploy and not shared between machines |
| DB-01 | P1 | Owner | No backups, point-in-time recovery or restore procedure has been configured or tested |
| COM-01 | P1 | Owner | No customer channel (email, SMS or Meta) has been live-tested; sign-in codes, resets and notifications depend on one |
| SEC-12 | P1 | Fixed | The staff app loaded floating CDN versions of Vue, axios and Tailwind with no integrity hashes and no CSP. Now vendored, pinned and served under a CSP (§9) |
| SEC-13 | P1 | Fixed | Production database connections silently dropped `sslmode=require`: the `OPTIONS` assignment replaced the SSL option (§9) |
| SEC-06 | P1 | Owner | Uploads are not malware-scanned (ClamAV is built but off) |
| BILL-02 | P1 | Owner | Stripe is in test mode; the live keys, currency (default AUD) and live end-to-end test are pending |
| MOB-02 | P1 | Owner | Android release signing now reads `key.properties` and a release build without `API_BASE_URL` refuses to start (§9). The keystore and Apple signing are owner tasks. Tokens: see MOB-03 |
| SEC-04 | P2 | Fixed | The dev helper pages (`_dev-login.html`, with hard-coded test credentials) were publicly served |
| CFG-03 | P2 | Fixed | CORS origins were hard-coded, so Flutter web and production origins could not be allowed without a code change |
| DEP-03 | P2 | Fixed | The `fly.toml` web process had 2 sync workers, so at most 2 requests at a time while AI calls take up to 20 s |
| PERF-01 | P2 | Fixed | N+1 queries: `priority-queue` (205 queries at 200 conversations) and the reservation list (205 at 200 bookings) |
| REL-01 | P2 | Fixed | Migration 0037 failed with a raw permission error when `btree_gist` could not be created; it now gives a clear instruction |
| DEP-04 | P2 | Fixed | `render.yaml` and the old `DEPLOYMENT.md` describe an unsafe or outdated deployment; both are now marked as such |
| OPS-02 | P2 | Owner | No error monitoring (Sentry DSN), uptime checks or alerting are configured |
| SEC-09 | P2 | Fixed | The container ran as root; it now runs as uid 1000 (§9) |
| SEC-10 | P2 | Fixed | HSTS preload and includeSubDomains were on by default; they are now off unless set, and the max-age is configurable (§9). The final choice is a business decision |
| SEC-11 | P2 | Open | Staff and customer tokens are in browser localStorage (readable by any injected script). The CSP now limits where they could be sent |
| SEC-14 | P2 | Open | The new CSP still allows `'unsafe-inline'` and `'unsafe-eval'` (inline scripts, in-browser Vue templates and Tailwind) |
| MOB-03 | P2 | Open | Mobile tokens are in SharedPreferences, not secure storage |
| PERF-02 | P2 | Fixed | `priority-queue` returned every conversation with no limit (now 200 by default, at most 500); a statement timeout is available via `DB_STATEMENT_TIMEOUT_MS` (§9) |
| RT-01 | P2 | Open | No live push: ASGI is HTTP-only, the kitchen polls every 5 s and the inbox every 25 s |
| AI-04 | P3 | Open | Seen live: after a real confirmed booking the AI said "the restaurant will confirm it shortly" and gave no reference (it understated) |
| AI-05 | P2 | Fixed | Retrieval ranked verified knowledge first, but the model was not told which passages were verified or possibly out of date, so it could repeat a stale price as fact (§9) |
| AI-02 | P3 | Fixed | Seen live: the AI wrote "₦25,000 (UGX)", the Naira sign on a shilling price; the menu tool now supplies `price_text` ("UGX 25,000") |
| REL-03 | P3 | Fixed | A stored file missing from disk caused 500s on the download routes (now 404) |
| BILL-03 | P3 | Fixed | Raw Stripe exception text was returned to the browser |
| SEC-07 | P3 | Open | Local development TLS private keys are committed to Git (localhost certificates, not production) |
| SEC-08 | P3 | Fixed | Public `bots/` and `persona/` GETs auto-created a default bot for any business id; anonymous reads now write nothing (§9) |
| UX-01 | P3 | Fixed | No favicon (added, §9). Registering the production origin with Google Sign-In is an owner task |
| PERF-03 | P3 | Open | Tailwind compiles styles in the browser (now from a pinned local copy) |
| DEP-05 | P2 | Fixed | Found during this pass: the vendored files kept `sourceMappingURL` comments to files not vendored, which made `collectstatic`, and so the image build, fail (§9) |
| OPS-03 | P3 | Open | The local dev image predates `django-redis`, so `check --deploy` cannot run in the dev container (dev only; the release image is correct) |

### 5.2 Details: fixed findings

**SEC-01 · P0 · Secrets and customer files baked into the container image**
- **Evidence:** There was no `.dockerignore`, and the `Dockerfile` runs `COPY . .`. In the built image:
  - `/app/.env` and `/app/.env.local` were present. They hold the names of 30+ secrets, including the Groq, Gemini, Cerebras and SambaNova keys, Stripe test keys, the Stripe webhook secret, the Brevo, Hunter, NeverBounce and Klaviyo keys, the VAPID private key, the Webflow secret and the credential encryption key.
  - Three private keys were present: `localhost+2-key.pem`, `project/localhost+2.key` and `127.0.0.1+1-key.pem`.
  - `private_media/channel_attachments/` was present, with 168 customer files.
- **Impact:** Anyone with access to the registry or the image would get every provider credential and real customer files. Stripe or Groq keys from the image could be used to spend money.
- **Fix:** Added `backend/project/.dockerignore` (environment files, keys, private media, local state, caches and Git). The image was rebuilt and checked: none of those files are present. The leaky local image was deleted.
- **Follow-up for the owner:** If any image built before this fix was ever pushed to a registry or a host, **rotate every key in `.env`**.

**SEC-02 · P0 · Production image silently in `DEBUG` mode**
- **Evidence:** The old image was started with no `DEBUG` variable. An unknown URL returned Django's debug 404 page ("URLconf"), because `load_dotenv()` read `DEBUG=True` from the baked-in `.env`. That also turned off HSTS, secure cookies and the HTTPS redirect.
- **Fix:** Covered by the SEC-01 fix. Started the same way, the fixed image redirects to HTTPS (301).

**SEC-03 · P1 · Unlimited sign-in guessing**
- **Evidence:** Before the fix, 30 wrong passwords in a row all got 400 (none got 429), and 15 reset requests in a row all got 200. With a stolen password, a 6-digit 2FA code could be guessed without limit.
- **Fix:** `accounts/throttles.py`:
  - per-IP limits on login (30/min), registration (30/h), password reset (10/h), verification and reset confirmation (30/h) and social sign-in (30/min);
  - a per-username lockout after 10 failed passwords or 2FA codes in 15 minutes. Failures only count, and a successful login clears them.
- **Configuration:** The limits come from `AUTH_THROTTLE_RATES` and can be loosened with `AUTH_THROTTLE_RATES_JSON`, for example if many customers share one carrier-NAT address.
- **Live check:** After the fix, the 11th failed login got 429, and the 11th reset request got 429.
- **Tests:** 7 new (`accounts.tests.AuthBruteForceProtectionTestCase`). The test settings raise the per-IP caps, because the whole suite signs in from one address; the new tests apply the production rates explicitly. No existing assertion was changed.

**SEC-05 · P1 · Password-reset links in the logs**
- **Evidence:** `EMAIL_BACKEND` defaulted to the console backend in every environment. In production without SMTP settings, reset and verification emails, links included, would be written to stdout.
- **Fix:** The production default is now Django's dummy backend (sends nothing, logs nothing). The console backend is kept only when `DEBUG` is on.

**BILL-01 · P1 · Second checkout for a subscribed account**
- **Evidence:** `CreateCheckoutSession` did not check for an existing subscription. On a second payment, the webhook's `update_or_create` would overwrite `stripe_subscription_id`, leaving the first Stripe subscription billing with nothing pointing to it.
- **Fix:** Returns 409 when the account has an `active` or `past_due` Stripe subscription. Location changes already re-price the existing subscription. 4 new tests.
- **BILL-03:** Stripe exception text is now logged, not returned to the browser.

**DEP-01 · P1 · No scheduler in the Fly configuration**
- **Evidence:** `fly.toml` defined only `web` and `worker`, with a comment that Beat was unused. `CELERY_BEAT_SCHEDULE` runs three jobs:
  - CRM follow-up alerts (every 5 min)
  - daily summaries (hourly)
  - the channel delivery sweep (every 5 min): delivery retries and rescans of held attachments
- **Fix:** Added a `beat` process. The comments say it must run on exactly one machine. Validated as TOML.

**DEP-02 · P1 · Static files missing in production**
- **Evidence:** `collectstatic` ran only in Fly's `release_command`, on a temporary machine whose files never reach the web machines. The image held only the stale committed `staticfiles/` (163 files, no `restaurant-workspace.js`). In production mode, `/static/js/restaurant-workspace.js` returned 404.
- **Fix:** The `Dockerfile` runs `collectstatic` at build time, with a throwaway key and no database. Verified: 200.

**OPS-01 · P1 · Server errors invisible**
- **Evidence:** There was no `LOGGING` setting. In the production image, a `django.request` error record printed nothing (Django's default sends it to `mail_admins` only, and no admins are set). App INFO logs were dropped too.
- **Fix:** A `LOGGING` setting writes everything to stdout. `LOG_LEVEL` defaults to INFO in production; tracebacks are always logged. Verified in the production image.

**REL-02 · P1 · No worker or scheduler health**
- **Fix:**
  - Beat queues `receptionist.tasks.heartbeat` every 60 s, and a worker writes the time to Redis.
  - `/ready/` now reports `checks.background` as `ok` (within 3 minutes), `stale` or `unknown`.
  - Readiness still fails only on the database or broker, so a background outage does not take the web machines out of rotation. Alert on `stale` from monitoring.
- **Verified:** On the dev stack it went from `unknown` to `ok` after the worker and Beat restarted. 6 new tests.

**AI-01 · P1 · Booking claim without a booking (seen live)**
- **Evidence:** In a live Groq conversation, the Booking agent ran `check_table_availability` and got "It is not booked until create_reservation succeeds". It then replied "I'll go ahead and hold that table for you." No reservation existed. The only rule against this was in the prompt.
- **Fix:** `chatbot.correct_unbacked_booking_claim` checks three things:
  1. whether the agent holds `create_reservation`;
  2. whether `create_reservation` completed in this turn;
  3. whether the reply reads as a booking claim (booked, held, reserved, confirmed, secured or "all set", after a statement of something done).

  If the agent could book, nothing was booked and the reply makes a claim, a plain correction is appended. Nothing is removed, so a false positive costs one sentence.
- **Tests:** 6, including the live sentence and offers like "Shall I book it?" that must not be touched.
- **Still open:** The model's wording in general remains model-dependent. AI-04 records the opposite case, an understated confirmation.

**AI-02 · P3 · Wrong currency symbol (seen live)**
- **Fix:** `get_menu` now returns `price_text` (for example "UGX 25,000"), and the tool summary says to quote it.
- **Verified live:** The next answer read "The Beef Burger is UGX 25,000."

**MOB-01 · P1 · iOS never built**
- **Evidence:** `flutter build ios --release --no-codesign` failed: "file_picker_darwin requires a higher minimum iOS deployment version".
- **Fix:** Raised the deployment target from 13.0 to 14.0 in the `Podfile` and the Xcode project. iOS 13 is no longer supported by Apple's current SDKs.
- **Verified:** The release build succeeded (27.5 MB, unsigned). `pod install` added `Podfile.lock` and registered the Pods project in the workspace.

**SEC-04 · P2 · Dev pages served in production**
- **Fix:** Pages whose name starts with `_` return 404 when `DEBUG` is off. Verified in production mode: `/_dev-login.html` and `/_auth-test.html` both return 404.

**CFG-03 · P2 · CORS origins only in code**
- **Evidence:** A preflight from `http://localhost:5050` (the Flutter web app) received no `Access-Control-Allow-Origin` header, so Flutter web could not call the API.
- **Fix:** New setting `EXTRA_CORS_ALLOWED_ORIGINS` takes exact origins. A wildcard is refused at startup (verified). 2 tests.

**DEP-03 · P2 · Two concurrent requests per web machine**
- **Fix:** The `fly.toml` web command now matches the `Dockerfile` and `Procfile`: gthread with `WEB_CONCURRENCY` × `GUNICORN_THREADS` (2 × 4 by default).

**PERF-01 · P2 · N+1 queries**
- **Evidence:** The probe seeded one business at 20 and at 200 records and counted queries per list endpoint. 21 of 23 were flat.

  | Endpoint | Before (200 rows) | After |
  |---|---|---|
  | `priority-queue/` | 205 queries, 64 ms | 6 queries, 9 ms |
  | `restaurant/reservations/` | 205 queries, 69 ms | 6 queries, 12 ms |

- **Fix:** The newest message per conversation now comes from one query. Active table allocations are prefetched.

**REL-01 · P2 · `btree_gist` failure handling**
- **Evidence:** Tested on PostgreSQL 16 with a non-superuser role:
  - **A role that owns its database:** it creates `btree_gist` itself (a trusted extension since PostgreSQL 13). Migration succeeded.
  - **A role without `CREATE` on the database:** before, a raw permission error. Now a clear `RuntimeError` that says what to ask the DBA. 0037 stays unapplied and nothing partial is left.
  - **After a DBA ran `CREATE EXTENSION btree_gist`:** rerunning `migrate` applied 0037.
- All scratch databases and the role were removed afterwards.

**REL-03, BILL-03, DEP-04:** See the summary table.

### 5.3 Details: open findings

**AI-03 · P1 · One provider for every AI action**
- **Evidence:** In the model registry, only the two Groq models are marked as tool-capable. The Cerebras, SambaNova and Gemini entries make no tool-calling claim, so the tool-using agent path never falls back to them.
- **What happened live:** The dev Groq key returned 429 on both Groq models. The conversation was handed to staff and the AI stopped replying, as designed.
- **Impact:** At any real traffic, rate limits or a Groq outage turn every booking, order and lead-capture turn into a staff hand-off.
- **Fix (owner):** A Groq paid tier with limits sized to traffic, and/or a live verification of tool calling on Cerebras or SambaNova. The verified model can then be registered through `AI_EXTRA_MODELS_JSON` with `tool_calling`, with no code change.
- **Complexity:** Low once a key and a test window exist.

**STO-01 · P1 · Files on local disk**
- **Evidence:** All of these use the local filesystem: `STORAGES['default']` (FileSystemStorage, `MEDIA_ROOT` for public images), `CHANNEL_ATTACHMENT_ROOT` (private attachments) and knowledge document uploads. Fly machines' root filesystems are replaced on every deploy, and machines don't share disks.
- **Impact:** Uploaded menu and catalogue images and customer attachments disappear after a deploy. With more than one web machine, an upload is visible on only one of them. A missing file now returns 404 instead of 500 (REL-03), but it is still lost.
- **Options:**
  - **(a) A shared persistent disk:** one host where the web and worker containers mount the same directory at `MEDIA_ROOT` and `CHANNEL_ATTACHMENT_ROOT` (the worker writes inbound attachments). Not possible on Fly.io, where a volume belongs to one machine. Blocks horizontal scaling.
  - **(b) An S3-compatible backend:** Supabase Storage, Cloudflare R2, Tigris or S3. Needs `django-storages`, a private bucket for attachments with signed or proxied downloads, and a migration of existing files.
- **Complexity:** (a) is low; (b) is medium, about 1–2 days with tests.

**DB-01 · P1 · Backups not established**
- Nothing in the repository configures or verifies backups.
- Requirements are in the deployment guide §13: daily snapshots kept 14–30 days, point-in-time recovery of at least 7 days, a monthly restore drill, and a pre-migration snapshot.
- **Do not launch** without one successful restore into a scratch database.

**COM-01 · P1 · No customer channel is live-tested**
- See `EXTERNAL_INTEGRATIONS_STATUS.md`.
- The adapters, signature checks, idempotency, delivery tracking and retries are built and mock-tested. Email was tested end to end against a local Mailgun stand-in.
- Without a live channel, customers cannot receive sign-in codes; they use their private request link. Password-reset email needs SMTP or a provider too.

**SEC-12 · P1 · Unpinned third-party scripts (fixed on 2026-12-07; see §9.2)**
- **Evidence:**
  - `receptionist.html` loads `cdn.tailwindcss.com` (Tailwind's in-browser compiler, which is not meant for production use), `unpkg.com/vue@3`, `unpkg.com/axios` (no version at all) and dotlottie.
  - `customer.html` and `auth1.html` load Vue and axios from unpkg the same way.
  - No `integrity` attribute; no Content-Security-Policy.
  - The session token is kept in `localStorage`.
- **Impact:** A compromised CDN file can read every staff token. A new major release of axios or Vue can break production with no deploy.
- **Fix:** Vendor pinned copies into `frontend/static/vendor/` (or pin exact versions with SRI hashes), build Tailwind to a static CSS file, then add a CSP.
- **Complexity:** Low to medium (Tailwind needs a build step). Not done in this audit because it changes how every page is styled and needs a visual regression pass.

**SEC-06 · P1 · No malware scanning**
- **Built but off:** `ATTACHMENT_SCANNER=clamd`. When it is on, files are held until scanned clean, and an unreachable scanner means files stay held, never treated as safe.
- **Consequences if it stays off:** Customer and inbound-channel attachments, request uploads and knowledge documents can be malware. Staff download them as `attachment` with `nosniff` and a sandbox CSP, which reduces but does not remove the risk.
- **Options:**
  - run a `clamd` container (2–4 GB RAM, roughly $10–30 a month); or
  - turn off file uploads for the pilot.

**BILL-02 · P1 · Billing not live**
- Test keys only.
- `STRIPE_DEFAULT_CURRENCY` defaults to `aud`.
- No tax handling (Stripe Tax is not enabled).
- Prices are fixed in code (`accounts/pricing.py`).
- Needs: live keys, a live webhook endpoint and secret, the currency and tax decisions, and one real subscription, cancellation and failed-payment run in live mode.

**MOB-02 · P1 · Mobile release configuration (code part fixed on 2026-12-07; see §9.2)**
- `android/app/build.gradle` signs release builds with the debug key.
- `ApiClient.baseUrl` falls back to `http://10.0.2.2:8000` (Android emulator) or `http://localhost:8000`, unless the build passes `--dart-define=API_BASE_URL=https://…`.
- The staff token and customer tokens are in SharedPreferences, not in Keychain or Keystore-backed secure storage.
- No real-device test was run.

**OPS-02 · P2 · No monitoring**
- Sentry is wired but has no DSN. There is no uptime check, alerting or log retention.

**SEC-11, SEC-14, MOB-03, PERF-03, RT-01, AI-04, SEC-07, OPS-03:** See the summary table, §9 and `KNOWN_LIMITATIONS.md`.

---

## 6. Audit areas

### A — Repository and architecture
- **Starting state:** branch `leadgenius-3`, HEAD `550518a`, clean working tree, nothing pushed.
- **Running services:** the Docker dev stack (web, worker, Beat, PostgreSQL 16, Redis 7, LeadPulse) and the Flutter web dev server on :5050 (left running).
- **Structure:** one Django project.
  - Apps: `accounts`, `receptionist` (the current product, split into `customers/`, `crm/`, `messaging/`, `experience/`, `restaurant/`, `platform/`, `agents/`, `tools/` and `knowledge/`), plus the older `lead`, `campaign`, `interaction` and `daleai`.
  - Web: static Vue pages served by Django.
  - Flutter: `mobile/`.
- **Duplication and dead code:**
  - two lead models (`lead.Lead` for outbound, `CapturedLead` for inbound);
  - DaleAI's `ask` endpoint is deprecated, with a sunset date of 2027-06-30;
  - `interaction/consumers.py` is not mounted;
  - `django_celery_beat` is installed, but the default scheduler is used;
  - `Subscription.daily_email_limit` is dead code.
- **Stale documentation:** the root documents `PRODUCTION_SUMMARY.md`, `SYSTEM_READY.md`, `SETUP_COMPLETE.md` and `FRONTEND_COMPLETE.md`. The roadmap header said "Phases 6–12 Not started" while its §7 table had Phase 6 done; now corrected.
- **API conventions:**
  - Staff APIs are DRF actions on `BusinessViewSet` (`/api/receptionist/businesses/<id>/…`). Most errors are `{"error": …}`, but some DRF validation returns field dicts.
  - The public customer API is separate (`/api/public/b/<slug>/…`).
  - Webhooks are under `/api/channels/webhooks/<provider>/<key>/`.
- **Bottlenecks:** in-process faiss for retrieval (fine at current scale); single-file clients; polling instead of push.
- No circular import problems were found; the suite imports every module.

### B — Security
- **Tenant isolation:** `receptionist/test_isolation_sweep.py` walks the URL resolver and calls every one of the 195 business routes with all five HTTP methods. Three runs:
  1. as another account's owner against the victim's business and ids;
  2. with the attacker's own business and the victim's ids;
  3. anonymously.

  The older account-level routes (leads, campaigns, interactions, meetings, webhooks, DaleAI, integrations, team) are swept as well.
  - **Result:** no 2xx and no 5xx. The only public reads are `bots/` and `persona/` (the widget's name, tone, languages and greeting, by design; explicitly allowlisted).
  - **Positive control:** the real owner reaches 192 of the 195 routes. The remaining 3 are expected 404s.
- **Roles and scope:** owner, admin and member, location and department scope, and the restaurant duties (kitchen, front, service, payments) have direct API tests in each module's suite. The sweep confirms that hiding a button is never the only control.
- **Authentication:**
  - Device tokens are per device and revocable, with a session list.
  - Password reset tokens last 1 hour and are single use.
  - 2FA uses TOTP.
  - Customer tokens are hashed, scoped and expiring (Phase 5).
  - Staff tokens never expire by time; they are revoked by logout or the session list. Consider an idle expiry.
  - Brute-force protection was added (SEC-03).
- **Secrets:**
  - Settings read every secret from the environment.
  - No live keys are in tracked files or Git history: searches for `sk_live_`, `gsk_…` and similar were clean.
  - The committed dev TLS keys are SEC-07.
  - The local `.env` contains Stripe **test** keys only.
- **Input, CSRF, XSS and SQL:** DRF serializers and explicit validators are used throughout. No raw SQL except migration 0037. Session authentication is off for the API, so token auth is not open to CSRF. Templates escape output. File downloads use `nosniff`, a sandbox CSP and `attachment` disposition.
- **Rate limits:** chat (per visitor, per business, global per IP), the public customer API, webhooks, and now auth. IPs come from DRF `get_ident` with `NUM_TRUSTED_PROXIES`.
- **Request size:** the Django defaults (2.5 MB for non-file bodies), plus per-feature caps:
  - attachments: 10 MB
  - images: 5 MB
  - fetched pages: 2 MB
  - knowledge documents: `MAX_DOCUMENT_BYTES`

  There is no proxy-level body cap on Fly; add one at the edge if one is ever put in front.
- **AI security:** isolation, permission and approval tests exist for every tool, along with prompt-order tests (business instructions cannot override platform rules) and takeover tests. The live check confirmed the AI refused to invent a dish ("we don't have a lobster thermidor"), and that unsupported requests went to staff.

### C — Database and data integrity
- **Migrations:** 61 files. Every `RunPython` has a reverse function, and there is one `RunPython` that issues SQL (0037). `makemigrations --check` reports no drift.
- **Full cycle:** migrate from zero, back to 0030, forward again, on PostgreSQL 16. Succeeded, and the exclusion constraint was restored.
- **`btree_gist`** (migration 0037):
  - It makes overlapping active allocations of the same table impossible at the database level (`EXCLUDE USING gist (table_id WITH =, tstzrange(start_at, end_at) WITH &&) WHERE (active)`).
  - It is installed in dev (1.7).
  - It is a trusted extension, so a database-owner role can create it.
  - Failure is handled safely (REL-01).
  - Managed PostgreSQL services commonly offer it (Supabase, RDS, Cloud SQL, Azure via its allow-list). **Verify on the chosen host before deploying.**
- **Integrity checks with tests:**
  - duplicate customers: no automatic merge, and manual merges are reversible;
  - double booking: row locks, the constraint, and threaded PostgreSQL tests;
  - order maths: exact Decimal arithmetic with half-up rounding to the currency;
  - payment status: offline records stay unverified and verified revenue stays 0;
  - tool, delivery and webhook idempotency;
  - customer erasure and export;
  - transaction rollback on tool failure.
- **Deletion:** businesses cascade to their records. Deal references are `PROTECT` or `SET_NULL` where history matters (`0032_m8_restrict_deal_refs`).
- **Backups:** none configured (DB-01).
- **Statement timeout:** `statement_timeout=0` (none). Consider 30 s for web and longer for the worker (PERF-02).

### D — Backend reliability
- **Health:**
  - `/health/` is liveness only.
  - `/ready/` fails on the database or broker and reports background processing.
  - External providers are deliberately not checked; their health shows in the AI usage records and channel status.
- **Celery:**
  - JSON serialisation; `CELERY_TASK_PUBLISH_RETRY=False` with a 3 s broker timeout, so a Redis outage never blocks a request; `enqueue()` reports failure.
  - The DB connection is refreshed per task.
  - Delivery retries are bounded and swept every 5 minutes.
  - Webhook events are deduplicated by provider event id.
- **Redis down:** the cache falls back to open (`IGNORE_EXCEPTIONS`), chat keeps working without throttling, `/ready/` returns 503.
- **Things that could run twice:**
  - Two Beat processes would duplicate the scheduled jobs. The configuration and docs now say exactly one.
  - Alerts and follow-ups use idempotency keys (tested).
- **Silent failure:** before OPS-01, server errors were silent; now logged.
- **Timeouts:** AI calls have a deadline (20 s) and a per-call timeout, under Gunicorn's 30 s. Outbound HTTP uses `safe_fetch` with size and time caps.

### E — AI platform reliability
- **Tested scenarios (existing suites, all passing):**
  - provider timeout
  - rate limit, with Retry-After honoured
  - auth failure (that provider is not retried)
  - total failure leading to an honest hand-off
  - circuit breakers per provider and per model
  - deadline stop
  - unapproved providers never called
  - invalid tool arguments
  - unknown tool
  - duplicate tool call (idempotent)
  - tool failure rollback
  - tool timeout undoing its changes
  - approvals (including that approval re-checks current settings)
  - human takeover stopping every agent
  - handover limits (no ping-pong)
  - business instructions unable to override platform rules
  - members unable to see approvals through the assistant
- **Live (this audit):**
  - correct prices and allergens from tools
  - correct refusal of an off-menu dish
  - a real booking created through `create_reservation` (CONFIRMED in auto mode)
  - a misleading "hold" claim, now corrected in code (AI-01)
  - a wrong currency symbol (fixed, AI-02)
  - Groq 429 leading to staff hand-off (AI-03)
  - an understated confirmation (AI-04)
- **Cost:** AI cost is **estimated** from token counts and a price table (`ai_registry`); some models have no verified price. No provider billing data is read. Treat the AI usage page as an estimate, not an invoice.

### F — Communication integrations
See `EXTERNAL_INTEGRATIONS_STATUS.md`. Only website chat is live end to end. Every other channel is implemented and mock-tested, and awaiting credentials.

### G — Restaurant operations
- Verified by the Phase 6 suite (90 tests, including PostgreSQL concurrency), the Phase 6 browser runs, this audit's isolation sweep, the restaurant query-count probe and the live AI check.
- **Incomplete:** online payment, delivery, live kitchen push, deposits; mobile menu editing, settings and reports.
- **Needs an operational decision:** customer notifications need a channel.

### H — Workflow automation
Not built (§3). Nothing to audit beyond the scheduled jobs and tool idempotency covered above.

### I — Business intelligence
- The reports read real records.
- Restaurant reports separate verified revenue (provider-confirmed, 0 today) from recorded and unverified offline payments, and never count unpaid orders.
- The sales report separates estimated from actual deal values.
- AI cost is labelled as an estimate.
- No forecasting exists, so nothing is presented as a forecast.
- Date ranges use the business time zone in restaurant reports.
- Report access follows the module's scope (members see their own scope).
- Export: CSV for conversations and leads; customer data export per customer.

### J — Industry and enterprise
- **Industries:** General and Restaurant only (§3).
- **Multi-business and multi-location isolation:** swept (B) and module-tested.
- **Billing by locations:** `accounts/pricing.py` and entitlements. A location change re-prices the existing subscription.

### K — Website and Flutter
- **Website:** see the scorecard; all 31 pages are clean.
- **Flutter:**
  - 119 tests pass.
  - `analyze` shows the same 3 infos as the baseline.
  - The Android release APK builds (65.1 MB, debug-signed).
  - The iOS release build compiles (unsigned) after MOB-01.
  - **Flutter web:** the app on :5050 cannot call the API until its origin is in `EXTRA_CORS_ALLOWED_ORIGINS`. The production origin must be listed exactly.
  - Not run this audit: real-device tests and a Pixel AVD install (that AVD's storage was full earlier).

### L — Performance and scalability (planning, not measured capacity)
- **Measured:** constant query counts on all list endpoints (after PERF-01), and 2–70 ms per list call on SQLite at 200 records. No load test was run.
- **100 businesses:** one web machine (2 × 4 threads), one worker, one Beat, small managed PostgreSQL and Redis. AI provider limits are the first ceiling (AI-03).
- **1,000 businesses:**
  - 2–4 web machines, with object storage required (STO-01) and 2+ workers;
  - PgBouncer or the Supabase pooler (`DISABLE_SERVER_SIDE_CURSORS` is already set);
  - database indexes reviewed against real query plans;
  - `priority-queue` paginated;
  - inbox and customer search to be watched; trigram indexes may be needed for `icontains`.
- **10,000 businesses:**
  - move embeddings to pgvector or a vector service (faiss holds each business's vectors in process memory);
  - add WebSocket push instead of polling (polling across many open dashboards dominates load);
  - add read replicas for reporting;
  - partition or archive `ChatMessage`, `AIUsageRecord` and the events tables.

### M — Infrastructure and deployment
- `Dockerfile`, `.dockerignore`, `fly.toml` (web, worker, Beat), `Procfile` and settings were reviewed and corrected.
- Development settings cannot silently reach production: `DEBUG` defaults to off, and `SECRET_KEY` is required when `DEBUG` is off. The baked `.env` route is closed (SEC-01/02).
- With `DEBUG` off:
  - HSTS, secure cookies, the SSL redirect, `nosniff`, `X-Frame-Options: DENY`, the same-origin referrer policy and COOP were verified in production mode;
  - `check --deploy` raised no other issues, beyond `SECURE_HSTS_PRELOAD` being a deliberate choice (SEC-10).
- See `PRODUCTION_DEPLOYMENT_GUIDE.md`.

### N — Commercial readiness
- **Billing:** see BILL-01, BILL-02 and BILL-03.
- **Usage metering:**
  - AI usage is recorded per request (idempotent, async), and the cost is an estimate.
  - Bots and locations are enforced by entitlements, and the trial AI allowance is capped.
  - Messages, storage and automation runs are **not metered for billing**.
- **Onboarding:**
  - Registration is followed by industry, setup steps and knowledge (`platform/onboarding.py`, the onboarding page), all unit-tested.
  - The full journey through email verification and a first real customer conversation was **not run**, because there is no email provider.
- **Support readiness:**
  - The support address is a Gmail address in `DEFAULT_FROM_EMAIL`.
  - Terms exist (`terms.html`).
  - Customer privacy requests are built: export, erasure and consent history, with portal privacy settings.
  - There is no in-app support or contact flow and no status page.
  - There is no incident procedure yet; the guide §15 has a starting point.

---

## 7. Testing

| Suite | Result |
|---|---|
| Backend, PostgreSQL, before the changes (HEAD `550518a`) | **1135 tests OK** (1 skipped) |
| Backend, PostgreSQL, after the changes | **1166 tests OK** (1 skipped) |
| Backend, SQLite settings, after the changes | **1166 tests**, 7 skipped. The same 2 pre-existing SQLite-only failures; no new failures |
| New tests (31) | Isolation sweep (6), AI reply and price checks (6), heartbeat (6), CORS (2), auth brute force (7), single-subscription checkout (4) |
| Browser sweep (headless Chrome) | 23 workspace pages and 8 public pages: no page errors, no failed requests, no overflow at 1366, 390 or 360 px. Console: a missing favicon, and Google Sign-In refusing the `localhost` origin |
| Flutter `test` | 119 pass |
| Flutter `analyze` | 3 infos, identical to the baseline |
| Android release APK | Builds (65.1 MB, debug-signed) |
| iOS release (unsigned) | Builds after MOB-01 (27.5 MB) |
| Production image | Built, run with `DEBUG=False`; checks in §5.2 |
| Migrations | Forward, back to 0030, forward; restricted-role tests (REL-01) |

**Pre-existing, environment-dependent failures (SQLite settings only; both pass on PostgreSQL):**
- `HealthEndpointTestCase.test_ready_reports_ok_when_dependencies_are_up`: the test settings use a `memory://` broker, so the Redis ping fails.
- `ConcurrentChatRequestsTestCase.test_concurrent_requests_across_businesses_run_concurrently_not_serially`: SQLite serialises the threads, so the timing assertion fails.

**Not executed:**
- a load test
- real-device mobile tests
- live provider tests for email, SMS and Meta (no credentials)
- a live Stripe payment
- a backup restore (there are no backups)
- the full onboarding journey with a real email inbox

### 7.1 Final runs

- **PostgreSQL:** one intermediate full run surfaced a defect in the new sweep test's fixture: an invalid image role. SQLite does not enforce column length, so it passed there; PostgreSQL rejected it. The fixture was corrected, and the final full run is 1166 OK.
- **SQLite:** 1166 tests, 7 skipped; only the 2 known failures above.

---

## 8. Changes made in the first audit pass (committed as `ffc1999`)

**Backend**
- `.dockerignore` (new) and `Dockerfile` (build-time `collectstatic`)
- `fly.toml` (Beat process, gthread web, migrate-only release)
- `render.yaml` and `render_build.sh`: marked unsupported
- `.env.example`: production variables
- `project/settings.py`:
  - `EXTRA_CORS_ALLOWED_ORIGINS`
  - `AUTH_THROTTLE_RATES`
  - `LOGGING`
  - the production email default
  - the heartbeat schedule
- `project/health.py` (background status), `project/urls.py` (dev pages hidden), `project/test_settings.py` (auth caps lifted for the suite), `project/tests.py` (+8 tests)
- `accounts/throttles.py` (new) and `accounts/views.py`:
  - throttles and lockout
  - single-subscription checkout
  - Stripe errors logged instead of returned
- `accounts/tests.py` (+11 tests)
- `receptionist/tasks.py` (heartbeat)
- `receptionist/messaging/attachments.py`, `communication_views.py` and `experience_views.py` (missing file returns 404)
- `receptionist/views.py` (`priority-queue` N+1), `restaurant/reservations.py` and `restaurant_views.py` (reservation list N+1)
- `receptionist/chatbot.py` (booking-claim correction), `tools/restaurant_tools.py` (`price_text`)
- `receptionist/migrations/0037_…py` (a clear error when `btree_gist` cannot be created; no schema change)
- `receptionist/test_isolation_sweep.py` and `receptionist/test_production_audit.py` (new)

**Mobile**
- `ios/Podfile` and `ios/Runner.xcodeproj/project.pbxproj` (iOS 14.0)
- `ios/Podfile.lock` and `Runner.xcworkspace` (generated by `pod install`)

**Docs**
- this file, the deployment guide, the launch checklist, the integration status and the known limitations
- roadmap update
- a superseded banner on the root `DEPLOYMENT.md`

**Dev data**
- Two synthetic businesses for the AI and UI checks were created and then deleted.
- Scratch databases and a scratch role were created and dropped.
- The dev worker and Beat containers were restarted to load the heartbeat.
- The local audit images: the leaky one was deleted; `leadgenius-audit:fixed` remains, with no secrets in it.

---

## 9. Release-readiness pass (2026-12-07)

A second pass under the "final release readiness and production hardening" brief. Nothing was pushed or deployed. No paid service, live provider or real customer was used. All AI calls in tests are mocked.

### 9.1 Starting state

- The work in progress was reviewed and committed locally in five logical commits before anything else changed:
  - `ddc9d8e` AI reliability overhaul
  - `ffc1999` the first audit's production hardening
  - `9a68955` web workspace
  - `2fd4ed6` Flutter
  - `585d466` iOS build configuration
- The Flutter web dev server on port 5050 and the emulator session were left running throughout.

### 9.2 Findings fixed in this pass

Each entry: problem → evidence → fix → how it was verified.

**SEC-12 · HIGH · Third-party scripts from public CDNs, no CSP**
- **Problem:** the pages loaded Vue (`vue@3`, floating), axios (no version), Tailwind's in-browser build, dotlottie, Font Awesome and Lottie files from four CDNs, with no integrity hashes and no Content-Security-Policy. A changed or compromised CDN file would run with the staff token in reach.
- **Fix:**
  - Pinned copies are served from `frontend/static/vendor/`. The versions, sources, local changes and SHA-256 sums are in its README.
  - Every HTML page and the customer page shell now send a CSP, `X-Frame-Options: DENY` and `Referrer-Policy: same-origin` (`project/page_security.py`, used by `serve_page` and `page_shell`).
  - `connect-src 'self'` means a stolen token cannot be posted to another site.
  - The only external origins left are Google Fonts and Google and Apple sign-in.
- **Verified:**
  - `PageSecurityHeadersTestCase` checks the headers and that every page loads scripts only from allowed origins.
  - A headless-Chrome sweep of 24 workspace pages, the Dale guide and 5 public pages found no page errors and no CSP violations, both in dev and against the production-mode release image.
  - The Lottie animation renders from the local WebAssembly file.
- **Remaining:** the CSP needs `'unsafe-inline'` and `'unsafe-eval'` (SEC-14), and Tailwind still compiles in the browser (PERF-03). Both need a front-end build step.

**SEC-13 · HIGH · Production database SSL silently dropped**
- **Problem:** `settings.py` set `DATABASES['default']['OPTIONS'] = {...}` after `dj_database_url` had put `sslmode=require` there. The assignment replaced it, so production connections did not require TLS.
- **Evidence:** reproduced inside the image with `DEBUG=False`: `sslmode` was missing from the final options.
- **Fix:** the options are merged, not replaced. A `sslmode` given in `DATABASE_URL` (e.g. `verify-full`) is kept as given, and `require` is the production default.
- **Verified:** `DatabaseOptionsTestCase` runs the production settings in a subprocess and checks both cases.

**SEC-09 · MEDIUM · Container ran as root**
- **Fix:** the `Dockerfile` creates the user `app` (uid 1000), gives it `/app/media` and `/app/private_media`, and switches to it.
- **Verified:** the release image runs as `uid=1000(app)`; pages, static files and `/ready/` work; the image contains no `.env`.

**SEC-10 · MEDIUM · HSTS subdomains and preload on by default**
- **Fix:** `SECURE_HSTS_SECONDS` (default one year), `SECURE_HSTS_INCLUDE_SUBDOMAINS` and `SECURE_HSTS_PRELOAD` are read from the environment. The last two default to off, because preload is hard to undo and the domain is not chosen yet.
- **Verified:** the release image sends `Strict-Transport-Security: max-age=31536000`. `check --deploy` raises only W005 and W021, which are these two deliberate defaults.

**SEC-08 · LOW · Anonymous reads created database rows**
- **Fix:** `_public_default_persona` returns an unsaved default bot for anonymous `bots/` and `persona/` reads. Members still get the default bot created as before.
- **Verified:** `PublicBotReadsCreateNothingTests`.

**PERF-02 · MEDIUM · Unbounded priority queue; no statement timeout**
- **Fix:**
  - `priority-queue` takes `?limit` (default 200, at most 500, most urgent first).
  - `DB_STATEMENT_TIMEOUT_MS` sets a PostgreSQL `statement_timeout`. It is off by default so a long migration or report is never cut off unexpectedly.
- **Verified:** `PriorityQueueLimitTests` and `DatabaseOptionsTestCase`.

**AI-05 · MEDIUM · The model could not see knowledge trust**
- **Fix:** passages now carry their status in the source label ("verified by the business", "may be out of date", "conflicts with another source"). The receptionist's rules say verified wins, and that a possibly stale detail must be flagged with an offer to have the team confirm.
- **Verified:** `KnowledgeTrustAndFailureTests` (5 tests):
  - verified and outdated labels reach the model;
  - conflicting sources produce the conflict instruction and a conflict flag;
  - a retrieval failure gives an honest `knowledge_error` reply, notifies the team, does not hand the conversation off, and the next turn recovers;
  - with the task broker down, the visitor still gets a reply and the message is stored;
  - the production cache ignores Redis errors.

**DEP-05 · MEDIUM · Image build broken by vendored source-map comments (introduced and fixed in this pass)**
- **Problem:** axios and dotlottie kept `//# sourceMappingURL=` comments to `.map` files that were not vendored. WhiteNoise's manifest storage failed `collectstatic`, so the image would not build.
- **Evidence:** found only by building the release image. The dev server does not run `collectstatic`, so the browser sweep had passed.
- **Fix:** the comments were removed, and the README notes the change and the new SHA-256 sums.
- **Verified:** the image builds, and the files are served with the right content types.

**MOB-02 (code part) · HIGH**
- **Fix:**
  - `android/app/build.gradle.kts` signs release builds with the key described in `android/key.properties` (git-ignored, like `*.jks`). Without it, Gradle warns and falls back to debug signing, so the runbook requires an explicit `apksigner` check.
  - A release build without `--dart-define=API_BASE_URL` shows a "rebuild with API_BASE_URL" screen instead of calling a developer address.
  - A Flutter web release defaults to the origin it is served from.
- **Verified:** `flutter analyze` and `flutter test` pass, and the Android release APK builds.

**UX-01 · LOW:** added `static/favicon.svg`, linked from every page.

### 9.3 Performance (measured, not estimated)

A scratch probe (kept outside the repository) seeded one business through the real APIs: leads captured from chats, half converted to deals. It then timed each list endpoint 5 times through the API client and counted SQL queries.

| Endpoint | Queries at 20 records | Queries at 200 | Median ms at 20 | Median ms at 200 |
|---|---|---|---|---|
| `priority-queue/` | 6 | 6 | 3 | 7 |
| `leads/` | 7 | 7 | 4 | 13 |
| `deals/` | 6 | 6 | 3 | 5 |
| `inbox/` | 8 | 8 | 12 | 14 |
| `customers/` | 8 | 8 | 4 | 5 |
| `follow-ups/` | 11 | 11 | 4 | 4 |
| `dashboard/` | 22 | 22 | 9 | 10 |
| `customer-requests/` | 7 | 7 | 2 | 2 |

- **Query counts are constant**, so there is no N+1 on these lists.
- The times are in-process (test client, local PostgreSQL in Docker, no network, a single user). They show the server's own cost, **not capacity under load**.
- No load test was run (there is no staging environment). That remains in `PRODUCTION_BLOCKERS.md` §6.

### 9.4 End-to-end business workflows

`receptionist/test_e2e_workflows.py` chains the public and staff APIs the way a business and its customers use them. AI providers are mocked, and no message leaves the process.

| Scenario | What the test does | Result |
|---|---|---|
| A. Onboarding | Register → log in → create a business → onboarding → add an FAQ → indexed by the real job (deterministic test embedder) → go live → the public chat answers from the FAQ. The unverified entry is not labelled as verified | Pass |
| B. Customer acquisition | A visitor asks for a person → lead captured by the real task → on the team's lead list; another tenant gets 404. A public request form reaches the team's request list | Pass |
| C. CRM and sales | Lead → deal (same customer) → follow-up created and completed → won → timeline and sales report load | Pass |
| D. Restaurant | Manual confirmation: the public booking is `PENDING`, `confirmed: false`, and the message says the restaurant *will* confirm. No confirmation notice is sent; the portal shows pending. After staff confirm, it is `CONFIRMED` and a confirmation notification exists | Pass |
| E. Communication | A staff reply from the inbox appears in the visitor's thread | Pass |
| F. Human takeover | After takeover, a visitor message makes **no** AI call and gets no AI reply, but is stored; after release, the AI answers again | Pass |

Also covered elsewhere:
- the AI's unbacked booking claims are corrected in code (AI-01, `test_production_audit`);
- queued AI channel replies are cancelled on takeover (`test_omnichannel`).

**Not covered:** live email, SMS or Meta delivery, which needs credentials (COM-01).

### 9.5 Changes in this pass

- **Security:**
  - `project/page_security.py` (new), `project/urls.py` and `receptionist/experience_views.py`: CSP and headers.
  - `frontend/static/vendor/` (new) and `frontend/static/favicon.svg` (new).
  - The HTML pages now use the local copies and link the favicon.
  - `Dockerfile` (non-root).
  - `project/settings.py`: HSTS from the environment, database options merged, statement timeout.
  - `.env.example`.
- **Backend:**
  - `receptionist/views.py`: priority-queue limit; anonymous bot reads create nothing.
  - `receptionist/knowledge/context.py` and `receptionist/chatbot.py`: trust labels and the rule that uses them.
- **Tests:**
  - `project/tests.py`: page security, database options.
  - `receptionist/test_production_audit.py`: SEC-08, PERF-02.
  - `receptionist/test_ai_reliability.py`: knowledge trust and failures.
  - `receptionist/test_e2e_workflows.py` (new).
- **Mobile:**
  - `android/app/build.gradle.kts`: release signing.
  - `lib/services/api_client.dart` and `lib/main.dart`: release URL guard.
  - `lib/services/dashboard_api.dart` and `lib/screens/campaigns_screen.dart`: analyzer fixes.
- **Docs:**
  - this section and the updated findings table;
  - `PRODUCTION_DEPLOYMENT_RUNBOOK.md` and `PRODUCTION_BLOCKERS.md` (new);
  - `KNOWN_LIMITATIONS.md` and the deployment guide brought into line.
- **Dev data:**
  - The synthetic probe account and business used for the browser sweep were deleted.
  - The local image `leadgenius-audit:release` remains; it contains no secrets.

### 9.6 Final verification (2026-12-07)

| Check | Result |
|---|---|
| Backend, full PostgreSQL suite (serial) | **1213 tests OK** (1 skipped). That is 1194 before this pass plus 19 new tests |
| New tests | Page security and database options (`project/tests.py`); SEC-08 and PERF-02 (`test_production_audit`); knowledge trust and failures (5); end-to-end scenarios A–F (6) |
| Flutter `analyze` | No issues found |
| Flutter `test` | 122 pass |
| Android release APK | Builds (debug-signed without `key.properties`, as designed) |
| Release image | Builds. Runs as uid 1000, no `.env` in the image. Pages, vendored scripts, fonts and WebAssembly are served with the right types. CSP, HSTS, `X-Frame-Options` and `nosniff` are present, and `/ready/` reports database, broker and background ok |
| `check --deploy` in the release image | Only W005 and W021 (the deliberate HSTS defaults) |
| Browser sweep, production-mode image | 24 workspace pages, Dale and the public pages: no page errors and no CSP violations. The only failures were Google Fonts refusing a header that the test harness itself added |
| Not run | A load test, real-device mobile tests, live email/SMS/Meta, a live Stripe payment and a backup restore. These need infrastructure or credentials (`PRODUCTION_BLOCKERS.md`) |

### 9.7 Assessment after this pass

**Ready for staging, and conditionally ready for a controlled pilot.** No CRITICAL code defect is open, and the HIGH code findings found in either pass are fixed. Launch is blocked by items outside the code:
- file storage (STO-01);
- backups and a tested restore (DB-01);
- a live email channel (COM-01);
- production AI keys on paid tiers (AI-03);
- Stripe live mode (BILL-02);
- mobile signing keys (MOB-02).

They are listed by owner in `PRODUCTION_BLOCKERS.md`, and the steps to deploy once they are cleared are in `PRODUCTION_DEPLOYMENT_RUNBOOK.md`.
