# LeadGenius — Production Deployment Guide

**Status (2026-12-07):** This guide has not been executed. For the step-by-step version with checkboxes, use `PRODUCTION_DEPLOYMENT_RUNBOOK.md`; for what still blocks launch, `PRODUCTION_BLOCKERS.md`. No production environment exists yet. The configuration it describes was built and run locally in production mode (`docs/PRODUCTION_READINESS_AUDIT.md` §2).

Anything that costs money or touches a real provider needs the owner's approval first.

The repository ships a Fly.io configuration (`backend/project/fly.toml`). The steps below use Fly terms where it matters, but the same layout fits any container host:
- Render or Railway, *without* the old `render.yaml`
- DigitalOcean App Platform
- a VM running Docker

---

## 1. Recommended infrastructure

| Component | Recommendation | Notes |
|---|---|---|
| Web | Docker image from `backend/project/Dockerfile`, Gunicorn gthread (`WEB_CONCURRENCY`=2, `GUNICORN_THREADS`=4) | One machine to start, 512 MB–1 GB. More than one machine needs object storage first (§6) |
| Worker | Same image, `celery -A project worker --concurrency=2` | 1 GB: the knowledge crawl loads a local embedding model |
| Beat | Same image, `celery -A project beat` | **Exactly one**, always. Two would duplicate every scheduled job |
| PostgreSQL | Managed PostgreSQL 15 or 16 with point-in-time recovery | Supabase (the existing dev choice), Fly Postgres, Neon, RDS and so on. Must provide `btree_gist` (§4) |
| Redis | Managed Redis 7 (Upstash, Fly Redis, Redis Cloud) | Celery broker, Django cache (throttles and circuit breakers) and the heartbeat |
| File storage | A persistent volume on a single web machine, **or** S3-compatible object storage | §6. Object storage needs a code change |
| Malware scanning | Optional `clamd` container (2–4 GB RAM) | `ATTACHMENT_SCANNER=clamd` |
| Error tracking | Sentry (`SENTRY_DSN`) | Errors only; no request bodies or personal data are sent |
| Uptime | Any HTTP monitor on `/ready/` | Alert on non-200, and on `"background": "stale"` |
| LeadPulse (Web Push) | Optional second app (`leadpulse/fly.toml`) | Only if browser push alerts are wanted |

Region: put the web, worker, database and Redis in one region near your customers. For East Africa, use the nearest region the database host offers.

---

## 2. Environment variables

Set these as platform secrets. **Never bake them into the image**: the `.dockerignore` now excludes `.env*`, keys and private media. `.env.example` lists every name.

### Required (the app refuses to start or is unsafe without them)

| Variable | Value |
|---|---|
| `DEBUG` | `False` |
| `SECRET_KEY` | 50+ random characters, unique to this environment |
| `ALLOWED_HOSTS` | Your hostnames, comma-separated (e.g. `app.example.com`) |
| `DATABASE_URL` | `postgres://…`. SSL is required automatically when `DEBUG` is off |
| `REDIS_URL` | `redis://…` or `rediss://…` |
| `EXTRA_CSRF_TRUSTED_ORIGINS` | `https://app.example.com` (only `*.fly.dev` is trusted by default) |
| `EXTRA_CORS_ALLOWED_ORIGINS` | Exact origins of any separate front end, e.g. the Flutter web build. No wildcards (refused at startup) |
| `NUM_TRUSTED_PROXIES` | Number of HTTP proxies in front that append `X-Forwarded-For` (Fly's edge: `1`). Wrong values make IP rate limits spoofable or wrong |
| `CREDENTIAL_ENCRYPTION_KEY` | A Fernet key. Encrypts channel credentials and OAuth tokens at rest. **Back it up**: losing it means reconnecting every channel |
| `PUBLIC_SITE_URL` | `https://app.example.com`, used for links in customer messages |
| `PUBLIC_WEBHOOK_BASE_URL` | The public https origin providers call (used for Twilio signature checks) |
| `GROQ_API_KEY` | On a paid tier. See audit AI-03 |

### Required for the feature

| Feature | Variables |
|---|---|
| Real email (password reset, verification) | `EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend`, `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `DEFAULT_FROM_EMAIL`. Without these, **no account email is sent** (the production default sends nothing) |
| Billing | `STRIPE_SECRET_KEY`, `STRIPE_PUBLIC_KEY`, `STRIPE_WEBHOOK_SECRET`, `STRIPE_DEFAULT_CURRENCY` (the code default is `aud`) |
| Google sign-in | `GOOGLE_OAUTH_CLIENT_ID`. Add the production origin to the client's authorised JavaScript origins |
| Apple sign-in | `APPLE_OAUTH_CLIENT_ID` (needs the domain verified with Apple) |
| AI fallbacks | `CEREBRAS_API_KEY`, `SAMBANOVA_API_KEY`, `GEMINI_API_KEY`. Optional opt-in providers: `OPENAI_API_KEY` + `AI_OPENAI_MODEL`, `ANTHROPIC_API_KEY` |
| Malware scanning | `ATTACHMENT_SCANNER=clamd`, `CLAMD_HOST`, `CLAMD_PORT` |
| Error tracking | `SENTRY_DSN`, `SENTRY_ENVIRONMENT=production` |
| Web Push | `VAPID_PUBLIC_KEY`, `LEADPULSE_URL` (and the private key on LeadPulse only) |

### Optional tuning

| Variable | Default and purpose |
|---|---|
| `WEB_CONCURRENCY`, `GUNICORN_THREADS`, `GUNICORN_TIMEOUT` | 2, 4, 30 |
| `LOG_LEVEL` | `INFO`. Server-error tracebacks are always logged |
| `AUTH_THROTTLE_RATES_JSON` | Loosens the per-IP auth limits, e.g. `{"auth_login": "60/min"}`, if many users share one carrier-NAT address |
| `CHANNEL_ATTACHMENT_ROOT` | The private attachment directory. Must be on persistent storage (§6) |
| `AI_MODEL_PRICING_JSON`, `AI_EXTRA_MODELS_JSON` | Correct prices, or register a verified model, without a deploy |
| `RECEPTIONIST_AI_TIMEOUT_SECONDS` | 5 |
| `DB_STATEMENT_TIMEOUT_MS` | `0` (off). PostgreSQL `statement_timeout` for the process it is set on. Set it for web processes only (e.g. `30000`, in the `web` command rather than as a shared secret), never for migrations or long worker jobs |
| `SECURE_HSTS_SECONDS` | `31536000` (one year) when `DEBUG` is off |
| `SECURE_HSTS_INCLUDE_SUBDOMAINS`, `SECURE_HSTS_PRELOAD` | `False`. See §10 |

---

## 3. Database setup

1. Create a database and an application role that **owns** the database, so it can create the trusted `btree_gist` extension itself.
2. Turn on automated backups with point-in-time recovery before any data arrives (§13).
3. Use the pooler or direct connection string your host recommends:
   - Session pooling works as-is.
   - Transaction pooling also works: server-side cursors are already disabled.
4. Keep SSL on. The app requires it whenever `DEBUG` is off unless `DATABASE_SSL_REQUIRE=false` is set. A `sslmode=` in `DATABASE_URL` (e.g. `verify-full` with the host's CA) is kept as given.

---

## 4. Required PostgreSQL extensions

| Extension | Why | How |
|---|---|---|
| `btree_gist` | Migration `receptionist.0037` adds a database constraint that makes double-booking a restaurant table impossible: `EXCLUDE USING gist (table_id WITH =, tstzrange(start_at, end_at) WITH &&) WHERE (active)` | Created by the migration if the role may. Otherwise a DBA runs `CREATE EXTENSION IF NOT EXISTS btree_gist;` in the database first |

What happens if the role cannot create it (tested on PostgreSQL 16):
- the migration stops with a clear message;
- 0037 stays unapplied, and everything before it is applied;
- nothing partial is left;
- after a DBA creates the extension, `migrate` completes.

Check that your host supports the extension (most managed services list it) before the first deploy.

---

## 5. Migration sequence

The first deploy and every later one follow the same order:

1. **Take a snapshot** of the database. This is required before any deploy that includes migrations.
2. Build the image. `collectstatic` runs inside the build and needs no secrets.
3. Run `python manage.py migrate --noinput` once. On Fly this is the `release_command`; it runs before new machines take traffic, and a failure aborts the deploy.
4. Start or roll the web, worker and Beat processes.
5. Check `/ready/` (§12) and run the smoke checks in `PRODUCTION_LAUNCH_CHECKLIST.md`.

All 61 migrations apply cleanly from an empty database. They are tested forward, back to 0030, and forward again.

Data migrations have reverse functions, but **a rollback in production means restoring the snapshot**, not running migrations backwards (§14).

---

## 6. Storage configuration

Three kinds of files are written today, all to local disk:

| Files | Setting | Private? |
|---|---|---|
| Public images (customer page, catalogue, menu) | `MEDIA_ROOT` (`/app/media`) | Public once published |
| Message and request attachments | `CHANNEL_ATTACHMENT_ROOT` (`/app/private_media/channel_attachments`) | **Private**: downloaded only through permission-checked endpoints |
| Knowledge document uploads | Processed into the database; the original file is not kept | — |

Choose one option:

- **Option A: a persistent volume (no code change).** Only practical when the web process **and the worker** share one disk: for example, one VM running the containers with Docker Compose and a mounted directory for `/app/media` and `/app/private_media`. The worker writes inbound channel attachments, so on Fly.io, where a volume attaches to a single machine, Option A cannot serve both processes.
- **Option B: object storage (code change).** Add `django-storages`, set `STORAGES['default']` to an S3-compatible bucket, and use a second private bucket for attachments with permission-checked proxy or signed downloads. Needed before running more than one web machine.

The container runs as the unprivileged user `app` (uid 1000). A mounted volume for `/app/media` or `/app/private_media` must be writable by uid 1000 (`chown -R 1000:1000` on the host directory).

Until one of these is in place, **uploads are lost on every deploy** (audit STO-01). A file that is missing now returns 404 instead of an error page.

---

## 7. Redis configuration

- One Redis instance for the Celery broker (`REDIS_URL`), the Django cache and the heartbeat key.
- Persistence is optional. Losing Redis loses queued tasks: the delivery sweep re-queues undelivered messages, and the cache rebuilds.
- Use TLS (`rediss://`) where the host offers it.
- If Redis is down:
  - `/ready/` returns 503;
  - chat keeps answering but without throttling;
  - background work waits.

---

## 8. Worker configuration

- Command: `celery -A project worker --loglevel=info --concurrency=2`
- The worker runs AI usage recording, lead capture, crawls and embeddings, channel delivery and retries, notifications, customer sign-in codes, and the heartbeat.
- Scale with queue depth. The knowledge crawl is the heaviest job (it loads the embedding model into memory).
- Worker database connections are reset after every task (`project/celery.py`), so a pooler that drops idle connections is safe.

---

## 9. Scheduler configuration

- Command: `celery -A project beat --loglevel=info --schedule /tmp/celerybeat-schedule`
- **Exactly one Beat process** (`fly scale count beat=1`).
- Schedule (`settings.CELERY_BEAT_SCHEDULE`):

  | Job | Every |
  |---|---|
  | CRM follow-up alerts | 5 min |
  | Daily summaries | Hourly |
  | Channel delivery sweep (retries, rescans of held attachments) | 5 min |
  | Background heartbeat | 60 s |

- The schedule file is only last-run bookkeeping, so `/tmp` is fine: a restart re-runs at most one tick of each job, and every job is idempotent.

---

## 10. HTTPS and domain setup

1. Point your domain at the platform and let it issue the certificate (Fly: `fly certs add app.example.com`).
2. Set `ALLOWED_HOSTS`, `EXTRA_CSRF_TRUSTED_ORIGINS`, `PUBLIC_SITE_URL` and `PUBLIC_WEBHOOK_BASE_URL` to the domain.
3. With `DEBUG` off the app redirects to HTTPS. Behind the platform's TLS edge it trusts `X-Forwarded-Proto` (`SECURE_PROXY_SSL_HEADER`); do not expose it without such a proxy.
4. HSTS is sent for one year (`SECURE_HSTS_SECONDS`). `includeSubDomains` and `preload` are **off** unless `SECURE_HSTS_INCLUDE_SUBDOMAINS` / `SECURE_HSTS_PRELOAD` are set to `True`. Turn them on only if every subdomain is HTTPS-only and you intend to submit the domain to the browser preload list (hard to undo). `check --deploy` warns (W005, W021) while they are off; that is expected.
5. Add the origin to the Google OAuth client and, later, to Apple's Services ID.
6. Customer pages are served at `https://app.example.com/b/<slug>/`. Per-business custom domains are not built.

---

## 11. Webhook setup

| Provider | URL | Secret |
|---|---|---|
| Stripe | `https://app.example.com/api/auth/stripe-webhook/`. Events: `checkout.session.completed`, `customer.subscription.updated`, `customer.subscription.deleted`, `invoice.payment_failed`, `charge.refunded`, `charge.dispute.created` | `STRIPE_WEBHOOK_SECRET` from that endpoint |
| Mailgun, Twilio, WhatsApp, Instagram, Messenger | Shown per channel on the Channels page: `/api/channels/webhooks/<provider>/<key>/…`, built from `PUBLIC_WEBHOOK_BASE_URL` | Each channel's own secret, entered on the Channels page and stored encrypted |

- Every webhook checks its signature, refuses events older than 15 minutes where the provider signs a timestamp, and deduplicates by event id.
- Stripe events are applied only if they are newer than the last one applied.

---

## 12. Monitoring

| What | How |
|---|---|
| Liveness | `GET /health/` returns `{"status": "ok"}`. Cheap; for the platform's restart checks |
| Readiness | `GET /ready/` returns `{"status", "checks": {"database", "broker", "background"}}`. Returns 503 if the database or broker is down. **Alert if `background` is `stale` for more than 5 minutes** (worker or Beat down, or the queue backed up). `unknown` right after a deploy is normal for about 60 s |
| Errors | Sentry (`SENTRY_DSN`). Tracebacks also go to stdout |
| Logs | stdout, collected by the platform. Keep 14–30 days |
| AI | Workspace → AI usage: failures by provider and model, and estimated cost. Watch for 429s (provider limits) |
| Channels | Workspace → Channels: status and the last error per channel. Inbox: undelivered messages |

---

## 13. Backups

None of this exists yet (audit DB-01). Requirements:

| Item | Requirement |
|---|---|
| Database snapshots | Daily, kept at least 14 days (30 recommended) |
| Point-in-time recovery | At least 7 days |
| Before every migration deploy | A manual snapshot |
| Files | Volume snapshots daily (Option A), or bucket versioning (Option B) |
| Secrets | `CREDENTIAL_ENCRYPTION_KEY` and `SECRET_KEY` in a password manager. Without the encryption key, stored channel credentials cannot be read |
| Restore drill | Before launch, then monthly: restore the latest backup into a scratch database, run `manage.py migrate --check` and a smoke query, and record the time it took |

### Restore procedure
1. Pick the restore point.
2. Restore into a **new** database; never over the live one.
3. Run `manage.py showmigrations` against it and confirm the same migration state as the code.
4. Put the app in maintenance by scaling web to 0, or by keeping traffic on the old database.
5. Switch `DATABASE_URL` to the restored database and redeploy.
6. Check `/ready/` and the smoke checks.
7. Keep the old database until the incident is closed.

---

## 14. Rollback

| Situation | Action |
|---|---|
| A bad code deploy with no migrations | Redeploy the previous image (`fly releases`, then `fly deploy --image <previous>`) |
| A bad deploy that included migrations | Prefer a forward fix. If not possible: scale web, worker and Beat to 0, restore the pre-deploy snapshot (§13), redeploy the previous image |
| A failed migration | The release command fails and the deploy stops. PostgreSQL migrations run in transactions, so the failing migration leaves nothing behind. Fix and redeploy |
| Migration 0037 refused (`btree_gist`) | Have the DBA create the extension, then redeploy. Nothing needs rolling back |

`manage.py migrate <app> <earlier>` works for every migration (tested). In production, use it only on a copy first.

---

## 15. Disaster recovery

| Event | Response | Target |
|---|---|---|
| Web machine lost | The platform restarts or replaces it; the stateless image needs no data | Minutes |
| Worker or Beat lost | Restart. Queued work resumes, and missed scheduled jobs run on the next tick | Minutes |
| Redis lost | Provision a new one and update `REDIS_URL`. Undelivered messages are re-queued by the sweep | Under 1 hour |
| Database lost or corrupted | Point-in-time restore (§13) | RPO ≤ 5 min with PITR; RTO under 2 hours (to be measured in the first drill) |
| Region outage | Restore the latest backup in another region, redeploy there and update DNS | Hours (no hot standby) |
| Leaked secret | Rotate it at the provider, update the secret, redeploy. For `SECRET_KEY`, all sessions and reset links are invalidated. For `CREDENTIAL_ENCRYPTION_KEY`, reconnect every channel | Same day |
| Leaked image (any image built before 2026-12-06) | Treat every key in the old `.env` as leaked and rotate all of them | Immediately |

Keep an incident log: time, impact, action, and follow-up.
