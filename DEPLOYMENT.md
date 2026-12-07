> **Superseded (2026-12-06).** Use `backend/project/docs/PRODUCTION_DEPLOYMENT_GUIDE.md`. This staging runbook
> predates Celery Beat being required (three scheduled jobs and a heartbeat now run on it), the
> `btree_gist` prerequisite, the `.dockerignore`, build-time `collectstatic` and the private file store.
> Parts of it are wrong today, starting with "No `beat` process" in §1.

# LeadGenius Staging Deployment

This document is the staging deployment runbook and post-deployment
acceptance test for LeadGenius. It covers the main Django app
(`backend/project/`, `fly.toml` there) and LeadPulse, the separate push
microservice (`leadpulse/`, its own `fly.toml`), deployed as two
independent Fly apps.

Every value marked `REPLACE-ME` must be filled in before deploying -
nothing below is guessed; where a real value can't be determined from the
repository, that's stated explicitly instead.

## 1. Required processes

| Process | What | Where |
|---|---|---|
| web | `gunicorn project.wsgi:application` | `backend/project/fly.toml` `[processes].web` |
| worker | `celery -A project worker` | `backend/project/fly.toml` `[processes].worker` |
| broker/db | Redis, Postgres (Supabase) | external, not deployed by this repo |
| leadpulse | `python app.py` | `leadpulse/fly.toml` `[processes].app` - optional, see §11 |

No `beat` process: `django_celery_beat` is installed but unused -
`campaign/views.py`'s `process_due` action (triggered by the Campaigns
page loading, or a manual "Check for sends" button) is the actual,
documented substitute for a scheduler. Add a `beat` process only if that
changes.

## 2. Exact required secrets / environment variables

Set these as Fly secrets (`fly secrets set NAME=value -a <app>`), never
committed. Grouped by whether the app can start without them.

**REQUIRED - app will not start without these (DEBUG=False fails loudly):**
- `SECRET_KEY` - generate with `python -c "import secrets; print(secrets.token_urlsafe(50))"`, unique per environment, never reused from `.env`.
- `DATABASE_URL` - the staging Supabase connection string. See §3 for which one.
- `DEBUG` - set to `False`.

**REQUIRED for the app to be functionally useful:**
- `GROQ_API_KEY` - the AI receptionist cannot answer anything without it (fails gracefully per-message, not at startup).
- `REDIS_URL` - broker; without it the worker can't start and `/crawl/` returns 503 (see §4).
- `ALLOWED_HOSTS` - must include the actual staging hostname, e.g. `leadgenius-staging.fly.dev` (comma-separated if more than one).

**REQUIRED for Stripe (test mode for staging - see §8):**
- `STRIPE_SECRET_KEY`, `STRIPE_PUBLIC_KEY` - `sk_test_...` / `pk_test_...`, never live keys on staging.
- `STRIPE_WEBHOOK_SECRET` - from the staging webhook endpoint you register in §8, not reused from any other environment's.

**REQUIRED for Google Sign-In (see §9):**
- `GOOGLE_OAUTH_CLIENT_ID`

**OPTIONAL - safe defaults exist:**
- `NUM_TRUSTED_PROXIES` - defaults to `0`. **Must be set correctly once behind Fly's edge or the global chat throttle becomes spoofable again** - see §5.
- `EXTRA_CSRF_TRUSTED_ORIGINS` - only needed for a custom domain; `*.fly.dev` is already trusted by default.
- `DATABASE_SSL_REQUIRE` - defaults to `true` when `DEBUG=False`; Supabase requires SSL regardless, so leave unset.
- `EMAIL_*` - defaults to console backend (emails print to logs, never actually sent) if unset.
- `APPLE_OAUTH_CLIENT_ID` - leave unset until the Apple requirements in §9 are satisfied; Apple sign-in fails cleanly (400, not a crash) without it.
- `CREDENTIAL_ENCRYPTION_KEY` - only needed if you connect a Webflow integration; fails loudly and specifically (not silently) when actually needed without it.
- `VAPID_PUBLIC_KEY` - only needed if deploying LeadPulse (§11); push subscription UI degrades without it.
- `SENTRY_DSN`, `SENTRY_ENVIRONMENT` - see §10. Inert (no-op) if unset.
- `WEBFLOW_CLIENT_ID` / `WEBFLOW_CLIENT_SECRET` - only needed for the Webflow connector.

**DEVELOPMENT-ONLY - do not set these on Fly:**
- Anything from `.env.local` (points at a local Postgres; this file should never exist outside local dev, and is already git-ignored).

**LeadPulse's own secrets (separate Fly app, §11):**
- `VAPID_PRIVATE_KEY` - generate with `vapid_private_key, vapid_public_key = py_vapid`'s key generation (or `python -m py_vapid --gen`); the PRIVATE half goes on LeadPulse only, the PUBLIC half goes on the main app as `VAPID_PUBLIC_KEY`.
- `VAPID_SUBJECT` - a `mailto:` address, e.g. `mailto:ops@yourdomain.example`.

## 3. Supabase connection (highest-priority item carried over from the infra audit)

**Status: could not be verified from this environment.** A direct
`psycopg2.connect()` to the exact `DATABASE_URL` currently in
`backend/project/.env` fails with:

```
FATAL: (ENOTFOUND) tenant/user postgres.<project-ref> not found
```

This is the same failure observed throughout the earlier infra audit,
confirmed independent of Django/Celery/the env-loading bug (which is
fixed - see below) - a bare `psycopg2.connect()` with no Django involved
fails identically. This points at the Supabase project itself (paused,
deleted, or credentials rotated/stale), not at anything in this
repository. **Action required: log into the Supabase dashboard and
confirm the project is active and the pooler connection string is
current**, before attempting a staging deploy against it.

**What was verified about the configuration itself**, independent of
reachability:

- The host (`<ref>.pooler.supabase.com`) on **port 5432** is Supabase's
  **Session pooler** (port 6543 would be Transaction pooler). Session
  mode behaves like a direct Postgres connection - it supports
  persistent connections, prepared statements, and session-level state
  correctly, which is exactly what both a long-lived Django process and
  a long-lived Celery worker need. **This is the right pooler mode for
  both process types as currently configured** - no change needed here
  if the staging DB uses the same pooler tier.
- `CONN_MAX_AGE=600` (`backend/project/project/settings.py`) - connections
  are reused for up to 10 minutes rather than reopened per request/task.
- `conn_health_checks=True` - added specifically because Celery workers
  never fire Django's `request_started`/`request_finished` signals (the
  mechanism that normally validates a persistent connection), so without
  this a worker could hold a connection the pooler had silently dropped.
  Combined with `project/celery.py`'s `worker_process_init` /
  `task_postrun` handlers (which force a fresh connection per forked
  worker process and validate/refresh it after every task), this is what
  made a real persistent worker survive a live Postgres restart with zero
  manual intervention during the earlier audit.
- `sslmode=require` is already in the connection string; `ssl_require`
  defaults to `true` whenever `DEBUG=False`, so no explicit
  `DATABASE_SSL_REQUIRE` is needed on staging.
- `DISABLE_SERVER_SIDE_CURSORS = True` - defensive, protects against this
  endpoint ever being switched to transaction-mode pooling in the future;
  inert and harmless under the current session-mode setup.
- Env-loading is now centralized in `project/settings.py` itself (not
  `manage.py`) - confirmed this pass and the previous one that
  `manage.py`, `celery -A project worker`, and `gunicorn`/`project.wsgi`
  all resolve to the identical `DATABASE_URL`. No process can silently
  end up on a different database than the others anymore.

**Exact verification procedure to run after staging is deployed** (from a
Fly console/SSH session on the deployed web machine, or any environment
set up with the real staging `DATABASE_URL`):

```bash
# 1. Confirm basic reachability + which pooler mode is actually live
python -c "
import os, psycopg2
conn = psycopg2.connect(os.environ['DATABASE_URL'])
cur = conn.cursor()
cur.execute('SELECT version()')
print(cur.fetchone())
"

# 2. Confirm the web and worker processes resolve the SAME database -
# run from the web process:
python manage.py shell -c "
from django.conf import settings
print(settings.DATABASES['default']['HOST'], settings.DATABASES['default']['NAME'])
"
# then from a worker machine/console, same command - must print identically.

# 3. Confirm a persistent worker survives real load (mirrors the local
# audit test) - queue several real tasks back to back and watch
# fly logs -a <app> --region <region> for OperationalError/"tenant not
# found" - there should be none.
```

## 4. Redis / broker

- `CELERY_BROKER_URL` reads from `REDIS_URL` with a `redis://localhost:6379/0`
  default - **that default must never be reached on Fly**; set `REDIS_URL`
  explicitly as a secret pointing at the real staging Redis (Fly Redis,
  Upstash, or equivalent). The same variable is read identically by both
  the web and worker processes (confirmed via the same centralized
  settings-loading fix as §3) - no separate "web Redis" vs "worker
  Redis" configuration exists or is needed.
- **Broker-outage handling was a real bug found and fixed this audit
  pass**: `BusinessViewSet.crawl` (`receptionist/views.py`) now checks
  whether `tasks.enqueue()` actually succeeded before returning 202 - if
  the broker is unreachable, it returns a clean `503` with the
  `crawl_in_progress` flag rolled back, instead of claiming a crawl was
  queued when nothing was. Verified live locally (Redis stopped → 503,
  clean state; Redis restored → 202, real completion) and covered by
  `receptionist/tests.py::test_crawl_is_reported_as_failed_not_queued_when_the_broker_is_unreachable`.
- Reconnection: covered by the same `CONN_HEALTH_CHECKS`-style validation
  as the database - a worker that loses its Redis connection and regains
  it does not need to be restarted manually (Celery's own kombu
  connection handling retries), verified live locally with a real Redis
  restart under a live worker.
- `/ready/` (§Phase 2 from the previous pass, `project/health.py`) pings
  Redis directly via `redis.from_url(settings.CELERY_BROKER_URL)` and
  reports `503` if it can't connect - use this as the staging smoke
  check for broker reachability rather than guessing from behavior.

## 5. Proxy / client-IP security (X-Forwarded-For)

- `REST_FRAMEWORK["NUM_PROXIES"]` reads from `NUM_TRUSTED_PROXIES`
  (default `0` = trust only the real TCP peer, ignore `X-Forwarded-For`
  entirely). This is the fix for a live-confirmed bypass from the
  earlier audit (70 forged-header requests, 70 successes against a
  60/min cap, before the fix).
- **Do not set `NUM_TRUSTED_PROXIES` blindly.** Fly's own edge
  (`fly-proxy`) is a single hop that terminates the client's TLS
  connection and forwards the request to your machine, setting/appending
  `X-Forwarded-For` with the real client IP - for a bare Fly deployment
  with **no additional CDN or reverse proxy in front of it**, that is
  exactly one hop, so `NUM_TRUSTED_PROXIES=1` is correct **for that
  specific topology**. If a CDN (e.g. Cloudflare) is ever placed in front
  of the Fly app, that adds a second hop and the value must become `2` -
  this cannot be known in advance from the repository, only from the
  actual deployed topology.
- **Exact verification procedure after deploying** (do this before
  trusting the value, not after):
  ```bash
  # From any machine OUTSIDE your infrastructure (not through any proxy
  # you control), send a request with a forged X-Forwarded-For:
  curl -s -o /dev/null -w "%{http_code}\n" \
    -H "X-Forwarded-For: 203.0.113.99" \
    https://<staging-domain>/api/receptionist/businesses/<id>/chat/ \
    -d '{"message":"test"}' -H "Content-Type: application/json"
  # Repeat ~65 times with a DIFFERENT forged IP each time (same pattern
  # as receptionist/tests.py's
  # test_a_forged_x_forwarded_for_header_cannot_bypass_the_ip_throttle).
  # If NUM_TRUSTED_PROXIES is wrong (too low), every request succeeds
  # regardless of volume - that's the bypass. If correct, the real global
  # cap (60/min) kicks in regardless of the forged header, because the
  # proxy-appended real IP is what's actually being read.
  ```
  This exact scenario is required in the Phase 13 acceeptance test (§13)
  below - do not consider staging validated without running it for real.

## 6. Static files (WhiteNoise)

**A real, silent bug was found and fixed this pass**: Django 5.2 stops
honoring the legacy single-string `STATICFILES_STORAGE` setting once the
new `STORAGES` dict setting exists anywhere in scope, silently falling
back to its own default (`django.contrib.staticfiles.storage.StaticFilesStorage`
- no hashing, no manifest, no compression) with **no error, no warning,
`collectstatic` still exits 0**. `backend/project/project/settings.py`
now sets `STORAGES["staticfiles"]["BACKEND"]` directly to
`whitenoise.storage.CompressedManifestStaticFilesStorage`, which is the
only form Django 5.2 actually honors.

Verified end-to-end, not just "`collectstatic` exits successfully":
after the fix, `collectstatic` reports `"530 post-processed"` (it didn't
before), writes `staticfiles/staticfiles.json`, produces hashed +
gzipped files (`design-system.f90d430e25be.css` alongside
`design-system.css`), and - with a real `DEBUG=False` server and a
`X-Forwarded-Proto: https` header (matching `SECURE_PROXY_SSL_HEADER`) -
an actual HTTP request for the hashed path returns `200` with
`Cache-Control: max-age=315360000, public, immutable`, confirming
WhiteNoise's middleware is genuinely serving the hashed, cache-busted,
precompressed file end to end. Regression test:
`project/tests.py::StaticFilesStorageTestCase`.

Staging checklist:
- `release_command` in `backend/project/fly.toml` already runs
  `collectstatic --noinput` as part of every deploy's release phase
  (where real secrets, including `SECRET_KEY`, are available - unlike
  the Docker build step).
- No CDN is configured or required for this to work - WhiteNoise serves
  everything directly from the web process with the cache headers above.

## 7. Production Django security settings - current state

All of the following were fixed in the earlier infra-audit pass and are
re-confirmed unchanged and correct this pass:

| Setting | Behavior | Source |
|---|---|---|
| `DEBUG` | `False` by default (was `True`) - env var `DEBUG` | `settings.py` |
| `SECRET_KEY` | required from env when `DEBUG=False`; raises `RuntimeError` at startup if missing (no insecure fallback in production) | `settings.py` |
| `ALLOWED_HOSTS` | from `ALLOWED_HOSTS` env var, comma-separated; dev-friendly default (`127.0.0.1,localhost,10.0.2.2`) when unset | `settings.py` |
| `CSRF_TRUSTED_ORIGINS` | hardcoded localhost entries + `https://*.fly.dev` (wildcard, no per-deploy edit needed for the default Fly domain) + `EXTRA_CSRF_TRUSTED_ORIGINS` env var for a custom domain | `settings.py` |
| `SECURE_PROXY_SSL_HEADER` | `("HTTP_X_FORWARDED_PROTO", "https")` - required for Fly's edge (TLS-terminating), prevents an SSL-redirect loop | `settings.py` |
| `SESSION_COOKIE_SECURE` / `CSRF_COOKIE_SECURE` / `SECURE_SSL_REDIRECT` | all `not DEBUG` | `settings.py` |
| `SECURE_HSTS_*` | 1 year, subdomains included, preload - all `not DEBUG` | `settings.py` |

**Local development is unaffected** by any of this - `.env` sets
`DEBUG=True` explicitly, so every one of the above falls back to its
permissive/dev-friendly branch exactly as before.

**Adding the staging domain requires zero source edits**: set
`ALLOWED_HOSTS` to include it; `CSRF_TRUSTED_ORIGINS` already covers any
`*.fly.dev` subdomain automatically, or set `EXTRA_CSRF_TRUSTED_ORIGINS`
for a custom domain.

## 8. Stripe staging configuration (TEST MODE ONLY)

- Confirmed against the actual URL configuration
  (`accounts/urls.py` → mounted at `/api/auth/` in `project/urls.py`):
  the webhook endpoint is exactly
  **`https://<staging-domain>/api/auth/stripe-webhook/`** - matches
  what the earlier audit expected.
- Use **test-mode** keys only (`sk_test_...` / `pk_test_...`) - never
  live keys on staging. The local `.env` already uses test keys; copy
  that pattern, with a **separate** test-mode webhook endpoint
  registered specifically for the staging URL (not reusing a
  local/ngrok one), so `STRIPE_WEBHOOK_SECRET` is specific to staging.
- Signature verification, idempotent replay, and out-of-order-delivery
  protection (`last_stripe_event_at` on `Subscription`, added this audit
  pass) are already implemented and unit-tested
  (`accounts/tests.py`) - what remains is exercising them against the
  real Stripe test-mode webhook once staging is live (§13 covers this
  exactly).
- Do not log Stripe secrets: confirmed no code path logs
  `STRIPE_SECRET_KEY`/`STRIPE_WEBHOOK_SECRET`/raw signatures; webhook
  failures are logged by event type and id only
  (`accounts/views.py::StripeWebhook`).

## 9. Google / Apple auth staging requirements

Both are **client-side token flows** (Google Identity Services popup,
Sign in with Apple JS), not server-side OAuth redirects - confirmed from
`accounts/views.py::GoogleAuthView`/`AppleAuthView`, which verify an
ID/identity token POSTed from the frontend rather than handling a
redirect callback. This means:

- **Google**: no redirect URI to register at all. Add the staging
  origin (`https://<staging-domain>`, exact scheme+host, no path) to the
  existing Google Cloud OAuth Client ID's **Authorized JavaScript
  origins** list (the same place `localhost:8000` is already registered,
  per existing project notes). Set `GOOGLE_OAUTH_CLIENT_ID` as a Fly
  secret, same value as local (it's the same project/Client ID, just an
  additional authorized origin).
- **Apple**: same client-side pattern, but Apple's Developer portal
  (Services ID configuration) requires a registered **Domain** and
  **Return URL** even for the JS SDK flow. This needs a real HTTPS
  domain to exist first - `*.fly.dev` domains are generally usable for
  this, but a custom domain is more typical for Apple's verification
  requirements. **Not configuring this is fine for now** - `AppleAuthView`
  fails cleanly (400 "missing credential"/token verification error, not
  a crash) when `APPLE_OAUTH_CLIENT_ID` is unset or a token can't
  verify; Apple sign-in simply stays unavailable until this is done,
  exactly as it already is locally.
- Neither of these requires a code change in this repository to add a
  new domain - only the external provider dashboards.

## 10. Error monitoring

No existing monitoring integration was found (no `LOGGING` config beyond
Django's defaults, nothing in `requirements.txt` before this pass). Added
the smallest appropriate integration rather than a new observability
stack:

- `sentry-sdk==2.71.0` added to `requirements.txt`.
- `backend/project/project/settings.py`: `sentry_sdk.init(...)` runs
  **only if `SENTRY_DSN` is set** - completely inert otherwise, so local
  dev and any environment that never sets it behaves exactly as before.
- Covers both the web process (`DjangoIntegration`) and Celery
  (`CeleryIntegration`) from the **same DSN** - no separate Celery-side
  setup needed.
- `traces_sample_rate=0.0` - error capture only, no performance/APM
  tracing (out of scope for what Phase 10 asked for).
- `send_default_pii=False` (set explicitly, matching sentry-sdk's own
  default, so a library upgrade can't silently change it) and
  `max_request_body_size="never"` - a visitor's chat message or a Stripe
  webhook payload sits in the request body; this stops it from being
  attached to a captured error event at all.

**External action required - cannot be done from this repository**:
create a (free-tier is fine for staging) Sentry account/project, and set
`SENTRY_DSN` (and optionally `SENTRY_ENVIRONMENT=staging`) as a Fly
secret. Until that's done, errors remain console/log-only, exactly as
before this pass.

## 11. LeadPulse

Confirmed as a genuinely separate, stateless microservice
(`leadpulse/app.py`, its own `Dockerfile`) - the main app talks to it
over plain HTTPS (`LEADPULSE_URL`, read in `receptionist/push.py`),
POSTing `{"subscription", "payload", "headers"}` to `<LEADPULSE_URL>/notify`.

- **Own Fly app**: yes - `leadpulse/fly.toml` created this pass, entirely
  independent of the main app's. Deploy separately (`fly deploy` from
  `leadpulse/`).
- **Env vars**: `VAPID_PRIVATE_KEY` (the private half of a VAPID
  keypair - LeadPulse only, never the main app), `VAPID_SUBJECT` (a
  `mailto:` contact address). The main app needs the **public** half as
  `VAPID_PUBLIC_KEY` and `LEADPULSE_URL` pointing at wherever this
  deploys.
- **Health endpoint**: already exists, `GET /health` → `{"status": "ok",
  "service": "leadpulse"}`, no VAPID key or outbound call needed -
  wired into `leadpulse/fly.toml`'s health check.
- **Graceful degradation - confirmed, unchanged**: `receptionist/push.py::dispatch_push`
  catches connection failures and converts them to `TransientPushError`,
  which `send_priority_push_notification` retries with backoff; nothing
  else in the app (chat, crawling, lead capture, pipeline, Stripe) has
  any dependency on LeadPulse being reachable. **Deploying LeadPulse is
  optional for staging** - push notifications simply won't deliver until
  it exists, nothing else breaks.

## 12. Staging deployment runbook

Executable step by step. Steps marked **(external)** happen outside this
repository and cannot be run from here.

1. **(external)** Confirm the staging Supabase project is active and
   get its current pooler connection string (§3) - do this *first*;
   nothing else matters if the database is unreachable.
2. **(external)** Provision Redis reachable from Fly (Fly Redis,
   Upstash, or equivalent) - get its connection URL.
3. **Configure the Fly app**: `fly launch` from `backend/project/`
   (or `fly apps create <name>` if you already have `fly.toml`) - fill
   in the `app`/`primary_region` placeholders in `fly.toml` first.
4. **Set secrets** (§2):
   ```bash
   fly secrets set -a <app> \
     SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(50))')" \
     DEBUG=False \
     DATABASE_URL="<staging supabase url from step 1>" \
     REDIS_URL="<staging redis url from step 2>" \
     ALLOWED_HOSTS="<app>.fly.dev" \
     GROQ_API_KEY="<...>" \
     STRIPE_SECRET_KEY="sk_test_..." \
     STRIPE_PUBLIC_KEY="pk_test_..." \
     STRIPE_WEBHOOK_SECRET="<set after step 12>" \
     GOOGLE_OAUTH_CLIENT_ID="<...>" \
     NUM_TRUSTED_PROXIES=1
   ```
5. **Build image**: `fly deploy` builds from `backend/project/Dockerfile`
   automatically as part of the next step - no separate manual build
   needed.
6. **Run migrations**: handled automatically by `fly.toml`'s
   `release_command` on every `fly deploy` - no manual step.
7. **Prepare static assets**: also handled by the same
   `release_command` (`collectstatic --noinput` runs right after
   `migrate`) - no manual step.
8. **Start web process**: `fly deploy` starts it automatically per
   `[processes].web`.
9. **Start Celery worker**: same deploy, `[processes].worker` - Fly
   starts both process groups from one `fly deploy`; confirm both are
   actually running with `fly status -a <app>` (should show machines for
   both `web` and `worker`).
10. **Verify health/readiness**:
    ```bash
    curl https://<app>.fly.dev/health/   # expect {"status":"ok"}, 200
    curl https://<app>.fly.dev/ready/    # expect {"status":"ok","checks":{"database":"ok","broker":"ok"}}, 200
    ```
11. **(external)** Configure the staging HTTPS domain - either use the
    default `<app>.fly.dev` (already HTTPS, no extra config) or attach a
    custom domain via `fly certs add <domain>`.
12. **(external)** Register the Stripe test-mode webhook
    (`https://<staging-domain>/api/auth/stripe-webhook/`, events:
    `checkout.session.completed`, `customer.subscription.updated`,
    `customer.subscription.deleted`, `invoice.payment_failed`,
    `charge.refunded`, `charge.dispute.created`) - copy the resulting
    signing secret into `STRIPE_WEBHOOK_SECRET` (`fly secrets set`,
    triggers a redeploy).
13. **(external)** Add the staging origin to Google's Authorized
    JavaScript origins (§9) - no code change.
14. **(external)** Apple auth - leave unconfigured unless the domain
    requirements in §9 are specifically being tackled now.
15. **(optional, external)** Deploy LeadPulse (§11) if push
    notifications are needed for this staging pass; otherwise skip -
    nothing else depends on it.
16. **Run the acceptance test procedure in §13 below against the real
    deployed URL.**

## 13. Post-deployment acceptance test

Run this against the real deployed staging URL - **none of this is
satisfied by the local test suite passing**. Distinguish results using
exactly these labels when reporting back:

- **IMPLEMENTED IN REPOSITORY** - the code/config exists and was reviewed.
- **CONFIGURED EXTERNALLY** - needs a dashboard/account action outside this repo.
- **VERIFIED LOCALLY** - proven against local dev infrastructure this audit pass.
- **VERIFIED ON STAGING** - only this label means it was actually run against the deployed URL.
- **NOT YET VERIFIED** - neither attempted nor possible from this environment.

### 13.1 Core journey
```
1.  Sign up a new account                → expect 201/redirect to dashboard
2.  Log in                               → expect a valid token
3.  Create a business                    → expect 201
4.  Queue a website crawl                → expect 202, crawl_in_progress=true
5.  Poll GET /api/receptionist/businesses/<id>/ until crawl_in_progress=false
                                          → real worker must process it - this
                                            is the test that proves the worker
                                            process is actually running on
                                            staging, not just configured
6.  Confirm knowledge_chunk_count > 0
7.  POST a grounded question to /chat/   → expect a real, cited answer
8.  POST a high-intent message (e.g. "I need an emergency repair, call me")
                                          → expect escalation
9.  Provide contact info in the same conversation
                                          → expect a CapturedLead with
                                            name/phone, interest, location,
                                            recommended_action, action_intent
                                            populated by the real AI call
10. GET .../leads/                       → lead appears with full qualification data
11. POST an unanswerable question        → expect a KnowledgeGap created
12. GET .../summary/                     → conversation/lead counts reflect the above
```

### 13.2 Team/tenant behaviour
```
13. Invite an active team member, log in as them → access to the same tenant's data
14. Deactivate a member, attempt login           → denied (403)
15. An unrelated authenticated user               → 404/empty on every resource above
```

### 13.3 Security regression (mandatory, not optional)
```
16. Outbound webhook: attempt to create one against another tenant's ID
                                          → forced onto the attacker's own tenant
17. GET/PATCH/DELETE another tenant's real webhook by ID → 404 on each verb
18. Inbound email webhook: inject using a known lead's email, wrong/no tenant
                                          → 404, no cross-tenant message created
19. X-Forwarded-For spoofing             → run the exact procedure in §5;
                                            confirm the global throttle still
                                            triggers regardless of forged headers
20. Forged Stripe webhook signature      → 400, no state change
21. Duplicate delivery of a real signed Stripe event → idempotent, same end state
22. Out-of-order Stripe events (deleted, then a stale "updated") → cancelled status holds
```

### 13.4 Infrastructure resilience (if safe to perform on staging)
```
23. Stop/restart the staging Redis (if you control it and it's safe to do so)
                                          → /crawl/ returns 503 while down,
                                            202 + real completion once restored
24. Restart the worker machine (fly machine restart)
                                          → in-flight crawl's business recovers
                                            within the 5-minute staleness
                                            ceiling (Business.crawl_in_progress),
                                            never stuck permanently
```

### 13.5 Observability
```
25. Check browser console during the above          → no unexpected JS errors
26. fly logs -a <app>                                → no unhandled tracebacks
27. fly logs -a <app> (worker process specifically)  → no OperationalError/connection errors
28. If SENTRY_DSN is configured: trigger a deliberate error, confirm it appears
    in Sentry without any chat/lead content in the payload
```

Do not mark staging "passed" until every item in 13.1-13.3 has actually
been executed against the deployed URL and its real result recorded.
