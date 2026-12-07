# LeadGenius — Production Deployment Runbook

**Status (2026-12-07):** Not yet executed. No production environment exists. Every step was rehearsed locally where that was possible; each step says how it was checked.

**Who this is for:** the engineer doing the first deployment and later releases.

**How to use it:** Work through the sections in order and tick each box. This runbook says *what to do*. The reasons and alternatives are in `PRODUCTION_DEPLOYMENT_GUIDE.md` (the guide), open items in `PRODUCTION_BLOCKERS.md`, and the evidence in `PRODUCTION_READINESS_AUDIT.md`.

**Conventions:**
- Commands assume Fly.io (`backend/project/fly.toml`). On another container host, use the same image and the same three process commands.
- `app.example.com` stands for your domain.

> **Stop rule.** If any check in this runbook fails, stop and do not continue to the next section. Anything that costs money or touches a real customer needs the owner's approval first.

---

## 1. Infrastructure prerequisites

| Item | Minimum | Checked |
|---|---|---|
| Container host | 3 process groups from one image: `web` (512 MB), `worker` (1 GB), `beat` (256 MB) | `fly.toml` |
| PostgreSQL | 15 or 16, managed, with point-in-time recovery; the `btree_gist` extension available | Migrations tested on 16 |
| Redis | 7, managed, TLS (`rediss://`) | Dev stack |
| File storage | **Decision needed (blocker STO-01):** one VM with a shared disk for web and worker, or S3-compatible storage (code change) | — |
| Domain and TLS | A domain you control; the platform issues the certificate | — |
| Error tracking | A Sentry project (DSN) | — |
| Uptime monitor | Any HTTP monitor that can alert on `/ready/` | — |
| Malware scanning | Optional `clamd` (2–4 GB RAM), or uploads switched off for the pilot | — |

- [ ] Hosting and storage decision recorded (see `PRODUCTION_BLOCKERS.md` §3).
- [ ] All the above exist in **one region**.

## 2. Environment variables

Set them as platform secrets (`fly secrets set NAME=value`). **Never** put them in the image or in Git. The `.dockerignore` excludes `.env*`, keys and private media; the check in §13 confirms it. `.env.example` lists every name with a comment.

**Required:**

| Variable | Value |
|---|---|
| `DEBUG` | `False` |
| `SECRET_KEY` | 50+ random characters, new for this environment |
| `ALLOWED_HOSTS` | `app.example.com` |
| `DATABASE_URL` | `postgres://…`. With `DEBUG` off SSL is required. A `sslmode=` in the URL (e.g. `verify-full`) is kept as given |
| `REDIS_URL` | `rediss://…` |
| `EXTRA_CSRF_TRUSTED_ORIGINS` | `https://app.example.com` |
| `EXTRA_CORS_ALLOWED_ORIGINS` | Exact origins of separate front ends (e.g. a Flutter web build). No wildcards |
| `NUM_TRUSTED_PROXIES` | `1` on Fly |
| `CREDENTIAL_ENCRYPTION_KEY` | A Fernet key. **Store a copy in the password manager before first use** |
| `PUBLIC_SITE_URL`, `PUBLIC_WEBHOOK_BASE_URL` | `https://app.example.com` |
| `GROQ_API_KEY`, `GEMINI_API_KEY` | Production keys on paid tiers (blocker AI-03) |
| `SENTRY_DSN`, `SENTRY_ENVIRONMENT` | The DSN, `production` |

**Security and database settings (new in this release):**

| Variable | Default | Set it to |
|---|---|---|
| `SECURE_HSTS_SECONDS` | `31536000` (1 year) | Keep. Use `300` for the first day if you want an easy way back |
| `SECURE_HSTS_INCLUDE_SUBDOMAINS` | `False` | `True` only if **every** subdomain is HTTPS-only |
| `SECURE_HSTS_PRELOAD` | `False` | `True` only when you intend to submit the domain to the preload list (hard to undo) |
| `DB_STATEMENT_TIMEOUT_MS` | `0` (off) | Web processes only, e.g. `30000`, once slow-query logs show nothing legitimate runs longer. **Not as a platform secret:** secrets reach every process, including the migration release command and long worker jobs. Set it in the `web` command in `fly.toml` instead (`… exec env DB_STATEMENT_TIMEOUT_MS=30000 gunicorn …`) |
| `DATABASE_SSL_REQUIRE` | `true` in production | Leave unset |

**Per feature:** email (`EMAIL_*`, `DEFAULT_FROM_EMAIL`), Stripe (`STRIPE_*`), Google sign-in (`GOOGLE_OAUTH_CLIENT_ID`), Apple sign-in, malware scanning, Web Push. See the guide §2.

- [ ] `fly secrets list` shows every required name (values are not shown).
- [ ] The two encryption secrets are in the password manager.

## 3. External service credentials

Each one is an owner task. Create the credential in the provider's console, then store it as a secret. Nothing in the repository creates these.

| Service | What to create | Where it goes |
|---|---|---|
| Groq (paid tier) and Gemini | API keys | `GROQ_API_KEY`, `GEMINI_API_KEY` |
| Email provider (SMTP or Mailgun) | SMTP user and password; for Mailgun, a verified sending domain and a webhook signing key | `EMAIL_*`; the Mailgun channel is entered on the Channels page |
| Stripe (live mode) | Secret and publishable keys; a webhook endpoint at `https://app.example.com/api/auth/stripe-webhook/` with the six events in the guide §11 | `STRIPE_SECRET_KEY`, `STRIPE_PUBLIC_KEY`, `STRIPE_WEBHOOK_SECRET`, `STRIPE_DEFAULT_CURRENCY` |
| Google OAuth | Add `https://app.example.com` to the client's authorised JavaScript origins | `GOOGLE_OAUTH_CLIENT_ID` |
| Apple sign-in | Services ID and domain verification (deferred until the domain exists) | `APPLE_OAUTH_CLIENT_ID` |
| Sentry | Project DSN | `SENTRY_DSN` |
| Android signing | An upload keystore (§10) | Developer machine or CI secret store, **never Git** |
| Apple signing | Distribution certificate and provisioning profile | Xcode / CI |

- [ ] Live Stripe keys are set **only** after the owner approves real payment processing.

## 4. Database preparation

1. [ ] Create the database and an application role that **owns** it.
2. [ ] Turn on automated backups and point-in-time recovery **before any data arrives** (guide §13).
3. [ ] Make sure `btree_gist` can be created. Either:
   - the role owns the database (managed PostgreSQL lets owners create this trusted extension); or
   - a DBA runs `CREATE EXTENSION IF NOT EXISTS btree_gist;` in the database.

   Check: `SELECT extname FROM pg_extension WHERE extname = 'btree_gist';`. If the role may create it, the migration does it, and the row is there after §5.
4. [ ] Connect with SSL. If the host provides a CA certificate, use `?sslmode=verify-full` in `DATABASE_URL`.
5. [ ] Take a test snapshot and **restore it into a scratch database once** (blocker DB-01). Record how long it took.

**Checked locally:** migration 0037 was run under a role that may not create the extension. It stops with a clear instruction and leaves nothing partial. After the extension was created, `migrate` completed.

## 5. Migration sequence

Same order for the first deploy and every later one:

1. [ ] Take a manual snapshot of the database (skip only for the very first, empty deploy).
2. [ ] Build the image (`fly deploy` builds it). `collectstatic` runs inside the build and needs no secrets. **If the build fails at `collectstatic`, a static file references something missing:** fix it, do not skip it.
3. [ ] `python manage.py migrate --noinput` runs once as the `release_command`, before new machines take traffic. A failure aborts the deploy and leaves the old release running.
4. [ ] Confirm: `fly ssh console -C "python manage.py showmigrations --plan" | grep -c '\[ \]'` prints `0`.

**Checked locally:** all 62 migration files apply from an empty database. They were tested forward, back to 0030, and forward again. In production, never migrate backwards: restore the snapshot instead (§14).

## 6. Web application startup

- Process: `web` in `fly.toml`. It runs Gunicorn with gthread workers (`WEB_CONCURRENCY=2`, `GUNICORN_THREADS=4`, `GUNICORN_TIMEOUT=30`).
- The container runs as the unprivileged user `app` (uid 1000), not root. Any volume mounted at `/app/media` or `/app/private_media` must be writable by uid 1000. On a VM, run `chown -R 1000:1000 <host dir>` once.
- With `DEBUG` off, plain HTTP is redirected to HTTPS. The app trusts `X-Forwarded-Proto` from the platform edge, so never expose port 8000 directly.

1. [ ] `fly scale count web=1` (more than one machine needs object storage first).
2. [ ] `fly logs` shows Gunicorn booting with no traceback.

**Checked locally:** the release image ran as uid 1000 with `DEBUG=False`. It contained no `.env`, served pages, vendored scripts and fonts, and `/ready/` was all ok.

## 7. Celery worker startup

- Process: `worker`, i.e. `celery -A project worker --loglevel=info --concurrency=2`.
- It sends channel messages, captures leads, crawls and embeds knowledge, records AI usage, sends notifications and writes the heartbeat.

1. [ ] `fly scale count worker=1`
2. [ ] `fly logs -i <worker machine>` shows `celery@… ready`.

## 8. Celery Beat startup

- Process: `beat`, i.e. `celery -A project beat --loglevel=info --schedule /tmp/celerybeat-schedule`.
- **Exactly one, always.** Two Beat processes send every scheduled job twice.

1. [ ] `fly scale count beat=1`
2. [ ] Within 2 minutes, `/ready/` shows `"background": "ok"` (the heartbeat runs every 60 s).

## 9. Redis configuration

- One instance is used for three things: the Celery broker, the Django cache (rate limits, circuit breakers) and the heartbeat key.
- In production the cache ignores Redis errors (`IGNORE_EXCEPTIONS`), so a Redis outage slows things down instead of failing requests. Chat keeps answering. Background work waits, and `/ready/` returns 503 so the monitor alerts.
- Persistence is optional; the delivery sweep re-queues undelivered messages.

1. [ ] `REDIS_URL` uses `rediss://` (TLS) if the host offers it.
2. [ ] `/ready/` shows `"broker": "ok"`.

## 10. Flutter production build

The app needs the API address at build time. **A release build without it shows a "rebuild with API_BASE_URL" screen instead of trying to reach a developer machine.**

**Android**

1. [ ] Create an upload keystore once and keep it in the password manager (losing it means a new Play listing):
   `keytool -genkey -v -keystore ~/leadgenius-upload.jks -keyalg RSA -keysize 2048 -validity 10000 -alias upload`
2. [ ] Create `mobile/android/key.properties`. It is git-ignored, as are `*.jks`:
   ```
   storeFile=/Users/<you>/leadgenius-upload.jks
   storePassword=…
   keyAlias=upload
   keyPassword=…
   ```
3. [ ] Build:
   `cd mobile && flutter build appbundle --release --dart-define=API_BASE_URL=https://app.example.com`
4. [ ] **Verify the signature.** Gradle's warning about a missing `key.properties` is hidden at Flutter's default verbosity. Check the signing certificate explicitly:
   - APK: `apksigner verify --print-certs build/app/outputs/flutter-apk/app-release.apk`
   - App bundle: `jarsigner -verify -verbose -certs build/app/outputs/bundle/release/app-release.aab`

   The owner must be your upload key, **not** `CN=Android Debug`.

**iOS**

1. [ ] `cd mobile/ios && pod install` (the deployment target is 14.0).
2. [ ] `cd mobile && flutter build ipa --release --dart-define=API_BASE_URL=https://app.example.com`, with the distribution certificate and profile set in Xcode.

**Both**

- [ ] Install on one real Android phone and one real iPhone. Sign in, open the inbox, reply, and sign out.

**Checked locally:**
- `flutter analyze`: no issues.
- `flutter test`: all tests pass.
- The Android release APK builds; without `key.properties` it is debug-signed, which is why step 4 matters.
- The iOS release build compiles unsigned.

## 11. Website deployment

The website (staff workspace, sign-in, onboarding, customer pages) is served by Django from the same image. There is no separate front-end deploy.

- All scripts, styles, fonts and animations are served from `/static/vendor/` (pinned versions; see `frontend/static/vendor/README.md`).
- The only external origins are Google Fonts and Google and Apple sign-in.
- Every page carries a Content-Security-Policy, `X-Frame-Options: DENY` and `Referrer-Policy: same-origin` (`project/page_security.py`).

1. [ ] Nothing extra to deploy: the image build runs `collectstatic`.
2. [ ] If a Flutter **web** build is hosted separately:
   - build it with `--dart-define=API_BASE_URL=https://app.example.com`;
   - add its origin to `EXTRA_CORS_ALLOWED_ORIGINS`.

   Without `API_BASE_URL`, a web build served from the same origin uses that origin.

## 12. Health checks

| Endpoint | Expect | Used by |
|---|---|---|
| `GET /health/` | `200 {"status": "ok"}` | Platform liveness |
| `GET /ready/` | `200 {"status": "ok", "checks": {"database": "ok", "broker": "ok", "background": "ok"}}` | `fly.toml` check and the uptime monitor |

- [ ] The uptime monitor polls `/ready/` every minute and alerts on non-200.
- [ ] It also alerts on `"background": "stale"` for more than 5 minutes (worker or Beat down). `unknown` for about 60 s after a deploy is normal.
- [ ] A Sentry test event arrives (`fly ssh console -C "python manage.py shell -c \"import sentry_sdk; sentry_sdk.capture_message('deploy check')\""`).

## 13. Post-deployment verification

Do these against production with **test data only**, then delete the test business.

| # | Check | Expected |
|---|---|---|
| 1 | `curl -sI https://app.example.com/receptionist.html` | `200`, with `Content-Security-Policy`, `Strict-Transport-Security`, `X-Frame-Options: DENY` |
| 2 | `curl -s -o /dev/null -w '%{http_code}' http://app.example.com/` | `301` to https |
| 3 | `fly ssh console -C "python manage.py check --deploy"` | Only W005/W021 (HSTS subdomains and preload), and only if those were deliberately left off |
| 4 | `fly ssh console -C "sh -c 'id; ls -a /app | grep -c .env'"` | `uid=1000(app)`, `0` |
| 5 | Register a test owner, verify the email, sign in | The email arrives; sign-in works |
| 6 | Create a business, onboard it, add one FAQ, go live | Go-live succeeds after the FAQ is indexed (the worker is running) |
| 7 | Open the customer page and ask the FAQ question in the chat | Answer from the FAQ, no hand-off |
| 8 | Ask for a person in the chat | A lead appears under Leads; the conversation is in the inbox |
| 9 | Take over the conversation, send a message as the visitor, then release | No AI reply while taken over; the AI answers again after release |
| 10 | Restaurant only: make a booking with manual confirmation | The customer sees "pending"; it shows "confirmed" only after staff confirm |
| 11 | Stripe (live, only with approval): subscribe, cancel | The subscription appears and is cancelled; webhooks show 200 in Stripe |
| 12 | Open every workspace page in a browser with the console open | No errors, no CSP violations |
| 13 | Delete the test business and account | Gone |

Steps 6–10 mirror the automated end-to-end tests in `receptionist/test_e2e_workflows.py`.

## 14. Rollback procedure

| Situation | Do this |
|---|---|
| Bad deploy, no migrations | `fly releases`, then `fly deploy --image <previous image>` |
| Bad deploy with migrations | Prefer a forward fix. Otherwise: scale web, worker and beat to 0 → restore the pre-deploy snapshot into a **new** database → point `DATABASE_URL` at it → deploy the previous image → scale back up |
| Migration failed in the release command | Nothing to undo: the deploy stopped and the old release still serves. Fix, then deploy again |
| Migration 0037 refused (`btree_gist`) | A DBA creates the extension, then deploy again |
| HSTS set wrongly | Lower `SECURE_HSTS_SECONDS` and redeploy. Browsers keep the old value until it expires; **preload cannot be undone quickly** |
| A secret leaked | Rotate it at the provider, `fly secrets set`, redeploy. A new `SECRET_KEY` signs everyone out. A new `CREDENTIAL_ENCRYPTION_KEY` means reconnecting every channel |
| The mobile release is bad | Halt the staged rollout in Play Console or App Store Connect; ship a fixed build. Store releases cannot be rolled back |

After any rollback, run checks 1–4 and 12 from §13, and write an incident note: time, impact, action and follow-up.
