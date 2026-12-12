# LeadGenius — Production Blockers

**Date:** 2026-12-07 · **Branch:** `leadgenius-3`

**What this is:** every item that stands between the current code and a controlled production launch, sorted by who can clear it. Finding IDs refer to `PRODUCTION_READINESS_AUDIT.md`; the steps to carry them out are in `PRODUCTION_DEPLOYMENT_RUNBOOK.md`.

**Severity:**
- **CRITICAL:** do not launch.
- **HIGH:** do not take paying customers.
- **MEDIUM:** fix within the pilot.
- **LOW:** schedule it.

**Summary:**
- There is no CRITICAL code defect open.
- What blocks launch is mostly outside the code: storage, backups, live providers, money and signing keys.

---

## 1. Technical blockers (engineering work)

| ID | Severity | Item | Why it matters | Effort |
|---|---|---|---|---|
| STO-01 | HIGH | Object storage support (`django-storages`, a private bucket for attachments with proxied downloads) | Needed if the host is Fly.io or anything with more than one machine. Uploads are otherwise lost on every deploy. **Not needed** if the business chooses a single VM with a shared disk (§5) | 1–2 days with tests |
| MOB-03 | MEDIUM | Move mobile tokens from SharedPreferences to `flutter_secure_storage` (Keychain/Keystore) | A rooted phone or a device backup exposes the staff token | ½ day plus device tests |
| SEC-11 | MEDIUM | Staff and customer tokens are in browser `localStorage` | Any script injection could read them. The new CSP (`connect-src 'self'`) stops a stolen token being sent to another site, which lowers but does not remove the risk. Moving to HttpOnly cookies touches every API call | 2–3 days |
| SEC-14 | MEDIUM | The CSP still allows `'unsafe-inline'` and `'unsafe-eval'` | The pages use inline scripts, Vue's in-browser template compiler and the Tailwind in-browser build. Removing them needs a build step (pre-compiled Vue templates, a static Tailwind stylesheet) | 3–5 days |
| PERF-03 | LOW | Tailwind compiles styles in the browser (pinned, local copy) | Slower first paint; Tailwind's authors advise against it in production. Build a static stylesheet with the Tailwind CLI | 1 day with a visual check |
| RT-01 | LOW | No live push: the kitchen screen polls every 5 s and the inbox every 25 s | Fine for a pilot; costs requests at scale | Days |
| AI-04 | LOW | After a real confirmed booking the AI once said "the restaurant will confirm it shortly" (it understated) | Confusing, not harmful | Hours |
| SEC-07 | LOW | Local development TLS keys are committed to Git (localhost certificates) | Not production keys; remove from the tree | Minutes |

## 2. Missing credentials

The owner creates each one in the provider's console. The runbook §3 says where each goes.

| ID | Severity | Credential | Blocks |
|---|---|---|---|
| COM-01 | HIGH | Email: SMTP or a Mailgun sending domain and keys | Password reset, email verification, customer sign-in codes, notifications. Without it **no account email is sent** |
| AI-03 | HIGH | Production Groq and Gemini keys (paid tiers, §3) | The dev keys hit rate limits live; tool-using turns then hand off to staff |
| BILL-02 | HIGH | Stripe live keys and live webhook secret | Taking money |
| MOB-02 | HIGH | Android upload keystore; Apple distribution certificate and profile | Store releases. Today's Android release build is debug-signed when the keystore is absent |
| OPS-02 | MEDIUM | Sentry DSN | Error alerts |
| — | MEDIUM | Google OAuth: register the production origin | Google sign-in on the production domain |
| — | LOW | Apple sign-in Services ID (needs the domain first) | Apple sign-in |
| COM-02 | LOW | SMS (Twilio) and Meta (WhatsApp, Instagram, Messenger) credentials; Meta app review | Those channels. Built and mock-tested only |

## 3. Paid service decisions (owner approval needed)

The costs are rough planning estimates and were not checked against current price lists. Confirm them with each provider before approving.

| Item | Options | Rough monthly cost |
|---|---|---|
| Hosting | Fly.io (needs object storage, §1) or one VM with Docker Compose and a shared disk | $15–60 |
| Managed PostgreSQL with point-in-time recovery | Supabase Pro, Neon, Fly Postgres, RDS | $25–50 |
| Managed Redis | Upstash, Fly Redis, Redis Cloud | $0–10 |
| Object storage (if Fly or multi-machine) | Cloudflare R2, Tigris, S3, Supabase Storage | $0–5 at pilot volume |
| AI providers | Groq paid tier and Gemini paid tier, sized to traffic | Usage-based; see Workspace → AI usage for estimates |
| Malware scanning (SEC-06) | A `clamd` container, or switch uploads off for the pilot | $10–30, or $0 |
| Error tracking | Sentry Team, or the free tier for a pilot | $0–26 |
| Email | Mailgun, Postmark, SES | $0–35 |

## 4. Infrastructure permissions

| ID | Severity | Permission | Why |
|---|---|---|---|
| DB-02 | HIGH | The database role must own the database, or a DBA must run `CREATE EXTENSION btree_gist` | Migration 0037 adds the database rule that makes double-booking a table impossible. It stops cleanly without it |
| DB-01 | HIGH | Access to turn on backups and point-in-time recovery, and to restore into a scratch database | **Do not launch without one successful restore** |
| — | HIGH | DNS control of the production domain | TLS, HSTS, OAuth origins, Apple domain verification, email sending domain |
| — | MEDIUM | Play Console and App Store Connect accounts | Mobile releases |
| — | MEDIUM | Stripe account activation (business verification) | Live mode |
| — | MEDIUM | Stripe Customer Portal settings saved once in the Dashboard (test and live) | The "Payment details" button |

## 5. Business decisions

| Decision | Options and effect |
|---|---|
| Hosting and storage | A single VM with a shared disk (no code change, cannot scale out) **or** Fly.io / multi-machine with object storage (§1, STO-01) |
| HSTS scope | Is every subdomain HTTPS-only (`SECURE_HSTS_INCLUDE_SUBDOMAINS`)? Submit to the preload list (`SECURE_HSTS_PRELOAD`, hard to undo)? Both default to off |
| File uploads in the pilot | Run malware scanning, or switch customer uploads off (SEC-06) |
| Billing | Prices are set: Starter A$49, Growth A$149, Scale A$349 a month, A$20 per extra location, yearly = 10 months (`accounts/pricing.py`). Still open: GST. Register for GST (required at A$75k turnover) and decide whether prices are shown ex or inc GST (`pricing.TAX_INCLUSIVE`, or Stripe Tax). The next market's currency and prices come after that |
| Pilot scope | Which businesses, which channels (website chat is the only live-tested one), and what they are told is not built: online payment, delivery, workflow automation, industries other than General and Restaurant |
| Support | A named person for support email and an incident procedure |
| Data retention | How long conversations, attachments and logs are kept |

## 6. Optional future improvements

Not needed for a controlled launch:

- The CSP without `'unsafe-inline'`/`'unsafe-eval'` and a static Tailwind build (SEC-14, PERF-03), together as one front-end build step.
- Live push (WebSockets through Channels) for the kitchen screen and inbox (RT-01).
- A load test against the staging environment, to size Gunicorn workers and the database.
- Database `statement_timeout` turned on for web processes (`DB_STATEMENT_TIMEOUT_MS=30000` in the `web` command) once slow-query logs have been reviewed.
- Workflow automation, the business-intelligence layer and more industry templates (not built; audit §3).
- Per-business custom domains for customer pages.
