# LeadGenius — Production Launch Checklist

Work top to bottom. Each line names who has to act:
- **Owner:** a decision, an account, or spending
- **Eng:** engineering work
- **Ops:** whoever runs the deployment

Items marked ⛔ block the first paying customer. Background is in `PRODUCTION_READINESS_AUDIT.md` (finding IDs in brackets), and how-to is in `PRODUCTION_DEPLOYMENT_GUIDE.md`.

Already done locally on 2026-12-06 (no action needed):
- secrets kept out of the image
- `DEBUG` off by default
- Celery Beat in `fly.toml`
- static files built into the image
- logging to stdout
- the background heartbeat in `/ready/`
- login and 2FA brute-force protection
- the duplicate-checkout guard
- the production email default that sends nothing
- the CORS origin setting
- the two N+1 fixes
- the booking-claim correction
- the iOS build target

## 0. Before anything else
- [ ] ⛔ **Owner:** If any Docker image built before 2026-12-06 was ever pushed to a registry or a server, rotate **every** key in `backend/project/.env` (Groq, Gemini, Cerebras, SambaNova, Stripe, Brevo, Hunter, NeverBounce, Klaviyo, VAPID, Webflow, the credential encryption key). [SEC-01]
- [ ] ⛔ **Eng:** Review and commit the audit changes (they are uncommitted on `leadgenius-3`).

## 1. Decisions
- [ ] ⛔ **Owner:** Choose the hosting platform and region.
- [ ] ⛔ **Owner:** Choose file storage: a shared disk on one VM, or object storage (needed on Fly.io and for more than one machine). [STO-01]
- [ ] ⛔ **Owner:** Choose managed PostgreSQL with point-in-time recovery, and confirm it supports `btree_gist`. [DB-01, DB-02]
- [ ] ⛔ **Owner:** Choose the billing currency, and decide on tax (Stripe Tax or not). Confirm the prices in `accounts/pricing.py`. [BILL-02]
- [ ] ⛔ **Owner:** Decide on malware scanning: run ClamAV, or turn uploads off for the pilot. [SEC-06]
- [ ] ⛔ **Owner:** Choose the first customer channel to connect (Mailgun is recommended) and the account email provider.
- [ ] **Owner:** Decide on HSTS preload and includeSubDomains for the chosen domain. Both are off by default; set `SECURE_HSTS_INCLUDE_SUBDOMAINS` / `SECURE_HSTS_PRELOAD` to turn them on. [SEC-10]
- [ ] **Owner:** Decide on the support address. `DEFAULT_FROM_EMAIL` is currently a Gmail address.

## 2. Engineering before launch
- [ ] ⛔ **Eng:** If object storage was chosen, add `django-storages`, a private attachments bucket with proxied downloads, and tests. [STO-01]
- [x] **Eng:** Pin the web app's scripts and add a Content-Security-Policy. Done 2026-12-07 (vendored in `frontend/static/vendor/`). Still open, not blocking: a static Tailwind build and a CSP without `'unsafe-inline'`/`'unsafe-eval'`. [SEC-12, SEC-14, PERF-03]
- [ ] ⛔ **Owner + Eng:** Mobile release. The `signingConfig` that reads `android/key.properties` and the release-URL guard are done (2026-12-07). Still to do:
  - create the Android upload key and `key.properties`, then check the signature with `apksigner` (runbook §10)
  - Apple signing
  - release builds with `--dart-define=API_BASE_URL=https://<domain>`

  [MOB-02]
- [ ] **Eng:** Move mobile tokens to secure storage. [MOB-03]
- [x] **Eng:** Run the container as a non-root user. Done 2026-12-07. [SEC-09]
- [x] **Eng:** Limit `priority-queue`, and make a database statement timeout available (`DB_STATEMENT_TIMEOUT_MS`). Done 2026-12-07. [PERF-02]
- [x] **Eng:** Add a favicon. Done 2026-12-07. [UX-01]
- [ ] **Eng:** Remove the committed localhost TLS keys from the repository. [SEC-07]

## 3. Accounts and credentials (Owner, with spending approval)
- [ ] ⛔ Groq paid tier, **or** live-verify tool calling on Cerebras or SambaNova and register it in `AI_EXTRA_MODELS_JSON`. [AI-03]
- [ ] ⛔ Stripe live mode: keys and a webhook endpoint pointing at `/api/auth/stripe-webhook/`. [BILL-02]
- [ ] ⛔ An email provider for account email (SMTP settings). [SEC-05]
- [ ] ⛔ The first customer channel account, e.g. Mailgun with a verified sending domain. [COM-01]
- [ ] Sentry project (`SENTRY_DSN`). [OPS-02]
- [ ] Uptime monitor.
- [ ] Google OAuth: add the production origin. Apple: domain verification (when Apple sign-in is wanted).
- [ ] Later: Twilio, Meta (WhatsApp, Instagram, Messenger; needs app review), a restaurant payment provider. See `EXTERNAL_INTEGRATIONS_STATUS.md`.

## 4. Infrastructure (Ops)
- [ ] ⛔ PostgreSQL created, the application role owns the database, PITR and daily snapshots on.
- [ ] ⛔ Redis created.
- [ ] ⛔ Every required secret set (deployment guide §2). Generate fresh `SECRET_KEY` and `CREDENTIAL_ENCRYPTION_KEY`, and save both in a password manager.
- [ ] ⛔ `NUM_TRUSTED_PROXIES` set correctly for the platform's edge (Fly: `1`).
- [ ] ⛔ Storage mounted or configured.
- [ ] ⛔ Domain and certificate; `ALLOWED_HOSTS`, `EXTRA_CSRF_TRUSTED_ORIGINS`, `EXTRA_CORS_ALLOWED_ORIGINS`, `PUBLIC_SITE_URL`, `PUBLIC_WEBHOOK_BASE_URL`.
- [ ] ⛔ Processes: web (1 or more), worker (1 or more), **Beat (exactly 1)**.

## 5. First deploy and verification (Ops + Eng)
- [ ] ⛔ `migrate` succeeds, including `receptionist.0037`.
- [ ] ⛔ `GET /ready/` returns `database: ok`, `broker: ok`, and `background: ok` within about 2 minutes.
- [ ] ⛔ `GET /static/js/restaurant-workspace.js` returns 200. `GET /_dev-login.html` returns 404.
- [ ] ⛔ An unknown URL shows the plain "Not Found" page (not Django's debug page).
- [ ] ⛔ Response headers include `Strict-Transport-Security`, `X-Content-Type-Options` and `X-Frame-Options`.
- [ ] ⛔ Register, then receive and use the verification email; reset the password by email.
- [ ] ⛔ The 11th wrong password for one username returns 429.
- [ ] ⛔ Stripe live: subscribe with a real card, see `active`, cancel, see the scheduled cancellation, and refund it yourself in Stripe.
- [ ] ⛔ Upload an image, redeploy, and check the image still loads. [STO-01]
- [ ] ⛔ Website chat answers a question, and a booking request either creates a real reservation or says nothing is booked.
- [ ] ⛔ A test error appears in Sentry and in the logs.
- [ ] ⛔ **Backup restore drill:** restore into a scratch database and record the time taken. [DB-01]
- [ ] The first customer channel: send and receive one real message; check the delivery status and that a signature failure is refused.
- [ ] Mobile: install the signed builds on one real Android and one real iPhone; sign in and see the inbox.

## 6. Operations from day one
- [ ] Alert on `/ready/` not 200, and on `background: stale` for more than 5 minutes.
- [ ] Watch the AI usage page for provider 429s in the first week.
- [ ] A written incident procedure and on-call contact (start from deployment guide §15).
- [ ] Monthly restore drill.
- [ ] Customer-facing: terms and privacy policy reviewed, support address answered, data-export and erasure requests handled through the workspace.

## 7. Pilot-specific (restaurants)
Tell pilot restaurants plainly:
- payments are recorded by staff, there is no online payment, and "verified revenue" stays 0;
- there is no delivery;
- the kitchen display refreshes every 5 seconds;
- customers get updates in their portal (and by email or SMS only once a channel is connected).
