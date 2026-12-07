# LeadGenius — External Integrations Status

**As of 2026-12-06.**

Levels used:
- **Implemented:** the code exists and is wired in.
- **Mock-tested:** automated tests against recorded payloads or a local stand-in.
- **Live-tested:** a real call to the real provider succeeded.
- **Production-configured:** production credentials and settings exist.

**No integration is production-configured**, because no production environment exists. Nothing on this page was connected, purchased or sent to a real customer during the audit.

| Integration | Purpose | Implemented | Mock-tested | Live-tested | What is needed |
|---|---|---|---|---|---|
| **Website chat** | Customer conversations on the business's site and customer page | Yes | Yes | **Yes** (dev stack, AI through Groq) | Nothing beyond the AI capacity below |
| **Mailgun (email channel)** | Inbound and outbound customer email, delivery events, sign-in codes and notifications | Yes | Yes. End to end on the dev stack against a local Mailgun stand-in: signed inbound, deduplication, AI reply, threading, delivery events | **No** | Mailgun account, verified sending domain (SPF and DKIM DNS), an inbound route to the webhook, an events webhook, the API key and the signing key; one live send and receive |
| **Twilio (SMS)** | Customer SMS, sign-in codes and notifications | Yes | Yes (the signature check matches Twilio's documented example) | **No** | Twilio account and number, `PUBLIC_WEBHOOK_BASE_URL`, and a live test. Africa's Talking is a likely second provider for East Africa (not built) |
| **WhatsApp (Meta Cloud API)** | Customer WhatsApp, approved templates outside the 24-hour window | Yes | Yes (`X-Hub-Signature-256`, verify-token handshake) | **No** | Meta Business account, a WhatsApp Business number, a Meta app, a system-user token, the app secret, approved templates, and a live test |
| **Instagram messaging** | Instagram DMs | Yes | Yes | **No** | Instagram professional account, a Meta app with messaging permissions, **Meta app review**, and a live test |
| **Facebook Messenger** | Page messages | Yes | Yes | **No** | A Facebook Page, a Meta app with `pages_messaging`, **app review**, and a live test |
| **Account email (SMTP)** | Password reset and email verification for staff accounts | Yes (Django mail) | Yes (locmem backend) | **No** | SMTP or provider settings. The production default now sends nothing (audit SEC-05) |
| **Stripe (subscriptions)** | LeadGenius plans | Yes | Yes (signatures, out-of-order events, duplicate checkout) | **Test mode only.** The dev keys are `sk_test`/`pk_test`; a live payment has never run | Live keys, a live webhook endpoint and secret, the currency (default `aud`), a tax decision, and one real subscribe, cancel and failed-payment run |
| **Restaurant payments** (Flutterwave, Pesapal, MTN/Airtel mobile money, Stripe) | Online payment for orders | **No.** Only staff-recorded offline payments, which are never verified; PENDING and FAILED are reserved | — | — | The owner chooses a provider; then build it with signed confirmations. Until then verified revenue stays 0 |
| **AI: Groq** | Primary chat model and the **only tool-calling provider** | Yes | Yes | **Yes.** It answered live during this audit and also returned HTTP 429 (rate limited) on both models (dev key) | A paid tier sized to traffic (audit AI-03) |
| **AI: Cerebras, SambaNova** | Chat fallback | Yes | Yes | Keys present in dev; live chat fallback not observed in this audit. **Tool calling not verified**, so they are excluded from action turns | A live tool-calling test, then register the model through `AI_EXTRA_MODELS_JSON` |
| **AI: Gemini** | Background extraction and generation | Yes | Yes | JSON mode verified live (2026-12-03, per the registry) | A paid key for production volume |
| **AI: OpenAI, Anthropic** | Opt-in providers, only per business approval | Yes | Yes | **No** | Keys and model ids; each business must approve them |
| **Google sign-in** | Staff sign-in | Yes | Yes | Client ID configured for `localhost:8000` in dev; the headless browser run saw "origin not allowed" for `localhost` | Add the production origin to the OAuth client |
| **Apple sign-in** | Staff sign-in | Yes | Yes | **No.** Waiting for a real HTTPS domain | Apple Services ID with a verified domain |
| **Webflow / WordPress** | Installing the chat widget | Yes | Yes (mocked Webflow responses) | WordPress plugin flow tested on dev; Webflow **not** live (no OAuth app) | A Webflow OAuth app, if wanted |
| **Web Push (LeadPulse + VAPID)** | Staff browser alerts | Yes (separate LeadPulse service) | Yes | Dev only | Deploy LeadPulse and set the VAPID keys |
| **Native mobile push** | Phone notifications | **No** (Firebase deliberately not used) | — | — | Owner decision: UnifiedPush/ntfy, APNs directly, or the in-app inbox only |
| **Object storage** | Durable uploaded and private files | **No.** Local disk only | — | — | The owner chooses; `django-storages` work (audit STO-01) |
| **Malware scanning (ClamAV)** | Scanning uploads before download | Yes (`ATTACHMENT_SCANNER=clamd`; files are held until clean) | Yes (with a stand-in scanner) | **No.** No `clamd` running | Owner approval for a `clamd` container (2–4 GB RAM) or turning uploads off. Without it, files are type-checked but not scanned |
| **Sentry** | Error tracking | Yes (inert without a DSN) | — | **No** | A Sentry project and DSN |
| **Older outbound tools** (Brevo, Klaviyo, Hunter, NeverBounce) | Legacy prospecting and email product | Yes (legacy) | Partly | Keys exist in dev; not exercised in this audit | Decide whether the legacy outbound product is part of the commercial offer |

## Rules that stay in force

- No channel is reported as "sent" or "delivered" without the provider confirming it. A message without a connected channel shows in the customer's portal only.
- No mock delivery is reported as real delivery.
- No payment is "verified" without a signed provider confirmation.
- Provider base-URL overrides (`MAILGUN_API_BASE`, `META_GRAPH_BASE`, `INSTAGRAM_GRAPH_BASE`, `TWILIO_API_BASE`) exist only for local stand-ins. Leave them unset in production.

## First live test per channel (when credentials arrive)

1. Connect the channel on the Channels page, and run "Test connection".
2. Send one inbound message from a staff-owned test account. Check that it appears once, and that the same webhook posted again is deduplicated.
3. Reply from the inbox. Check the provider's own dashboard shows delivery, and that the message status moves to SENT, then DELIVERED.
4. Post a webhook with a wrong signature. Expect 403 and nothing stored.
5. Check the web and worker logs contain no secret.
6. Record the date and result in this file.
