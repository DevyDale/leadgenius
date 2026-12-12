# Omnichannel communication (Phase 4, Milestone 10)

This document records the architecture audit that came before Phase 4, the design that followed from it, and how each channel works.

**Status labels used here:**
- **Live-tested:** works end to end against the real provider.
- **Implemented, awaiting credentials:** the code is complete and tested against recorded provider payloads and a local stand-in for the provider. It has never been run against the real provider because no account exists yet.
- **Partially implemented**
- **Planned**

## 1. Architecture audit (before Phase 4)

### 1.1 Conversations
- `ChatConversation` is per business. It carries:
  - the visitor id the widget remembers;
  - the persona;
  - status: `ACTIVE`, `ESCALATED` (a person is needed or handling it) or `CLOSED`;
  - `handled_by`, the staff member who took over;
  - location, department and customer (Milestones 6–7);
  - `active_agent` (Milestone 5).
- It has no channel, priority, external thread id, assignee separate from takeover, or unread state.
- The only way to create a conversation is the public widget endpoint `POST businesses/{id}/chat/`, which looks it up by `visitor_id`.

### 1.2 Messages
- `ChatMessage` has a role (`VISITOR`, `ASSISTANT`, `STAFF`), text, urgency, model tier, sources and agent.
- There is no external id, delivery status, attachments, sender user or channel.
- Delivery is not modelled because the widget reads messages straight from the database. It polls `conversations/{id}/` every 5 seconds with its visitor key.

### 1.3 Customer identity
- `customers/identity.py` (Phase 1) creates one profile per person per business.
- Evidence rules:
  - the same browser (`visitor_id`) means the same profile;
  - anything a visitor types is unverified;
  - only a staff action verifies a contact;
  - merging is manual, audited and reversible.
- `CustomerContact.verified` has a partial unique index, so a verified value belongs to one customer per business.
- The documentation says a contact can be verified "later also by a verified channel". That hook does not exist yet.

### 1.4 Inbound and outbound communication
- **Inbound:** website chat only.
- **Outbound to customers:**
  - staff reply through `conversations/{id}/reply/`, which saves a `STAFF` message and sets `ESCALATED` with `handled_by`;
  - the widget shows it on its next poll.
- **Email:**
  - Django's SMTP backend (console by default) is used only for account emails: password reset and signup.
  - The older outbound product (`interaction`, `campaign`, `lead`) sends campaign email through Klaviyo. It is account-level, not per business, keyed to `lead.Lead`, and has its own `ConversationThread` and `Interaction` models.
  - The roadmap classes it as the older product. Building customer communication on it would create a second conversation system with no business, location, department or customer scoping, so Phase 4 does not reuse it.
- **No inbound email, no webhooks from any messaging provider, no SMS or Meta code.**

### 1.5 Notifications
- Web Push (`PushSubscription`, `tasks.send_priority_push_notification`) is sent for messages at or above the business's `push_min_urgency`, and for tool approvals and CRM alerts.
- The Django Channels `DashboardConsumer` exists but is not mounted (`asgi.py` serves HTTP only). The web and Flutter clients poll.

### 1.6 Channel-specific assumptions found
- `chat()` assumes the caller is a browser: origin enforcement, the visitor id, the trial conversation limit, and the bot (persona) the visitor picked.
- `route_and_respond()` returns the assistant message to the HTTP caller. A channel with no HTTP caller has no way to receive it.
- The `priority-queue`, web drawer and Flutter "takeover" list assume every conversation is a website chat: no channel badge and no subject.
- `ChatConversationSerializer` returns every message to anyone holding the visitor id, which is right for the widget. Internal notes therefore must never be stored as messages.
- `Customer.preferred_channel` and `CustomerConsent.channel` already know EMAIL, PHONE, SMS and WHATSAPP. `privacy.may_contact(customer, channel, purpose)` exists and is reused.
- The capability `communication_integrations` is marked *planned* with the note "The website chat is the only connected channel today."

### 1.7 Missing infrastructure
- A channel model (connection, status, credentials, health).
- Provider adapters.
- A webhook intake with signature checks and replay protection.
- Outbound delivery with statuses and retries.
- External identifiers per customer.
- Proof-based contact verification.
- Conversation assignment separate from takeover, with history.
- Internal conversation notes.
- Read state per staff member.
- Communication settings.
- Communication analytics.
- Channel-aware AI instructions.

### 1.8 Recommended architecture (adopted)
Extend `ChatConversation` and `ChatMessage`. Do not add a parallel thread model.

- **`Channel`:** one row per connected account (email address, WhatsApp number, Instagram account, Facebook Page, SMS number).
  - Credentials are encrypted with the existing Fernet `CREDENTIAL_ENCRYPTION_KEY` (`installations/security.py`).
  - Each channel has an unguessable webhook key in its webhook URL, so each provider event is routed to exactly one channel and checked with that channel's own signing secret.
  - The website chat is presented as a built-in channel. It needs no row and keeps working unchanged.
- **Adapters** in `receptionist/messaging/` keep everything provider-specific in one module each. The engine (`inbound.py`, `outbound.py`, `policy.py`) only sees normalised inbound messages, status updates and send results.
- **Inbound** runs through one pipeline: verify, de-duplicate, normalise, identify the sender, find or create the conversation, save, notify, and pass to the existing `chatbot.route_and_respond`. There is no second AI runtime.
- **Outbound**, whether written by staff, AI or the system, is a `ChatMessage` with a delivery status, sent by one Celery task.
  - A row lock and a status check before the provider call mean a retried job never sends twice.
  - One policy function decides whether a message may be sent at all: consent, opt-out, the provider's messaging window, and human takeover.

### 1.9 Security implications
- Every provider webhook is a new public endpoint. Each one:
  - requires a valid signature, made with the channel's own secret;
  - is rate-limited;
  - rejects stale timestamps where the provider sends one;
  - is de-duplicated by provider event or message id.
- Secrets are write-only through the API, encrypted at rest, and never returned, logged or put in error messages.
- Attachments are checked against a type and size allowlist, stored privately, served only to signed-in members who can see the conversation, and always served as downloads.
- AI replies on other channels pass the same delivery policy as staff replies, so the AI cannot message someone who opted out or is outside a provider's window.
- Location and department scope apply to the inbox, notes, attachments, analytics and channel routing exactly as they already do for conversations.

### 1.10 Implementation sequence
1. Models and channel abstraction.
2. Inbound and outbound engine and the email adapter, validated with signed test payloads and a local stand-in for the Mailgun API.
3. Inbox API.
4. Channel management and settings.
5. WhatsApp, Instagram, Messenger and SMS adapters.
6. Identity and verification.
7. AI channel context.
8. Analytics.
9. Website.
10. Flutter.
11. Security and reliability tests.
12. Documentation.

## 2. Design

One conversation model, one AI runtime, one delivery pipeline.

```
provider webhook ──► webhook_views.channel_webhook ──► adapter.verify (signature, freshness, replay)
                                                     └─► adapter.parse ──► inbound.handle (one atomic block)
                                                                            ├─ WebhookEvent (duplicate? stop)
                                                                            ├─ identity.identify (never merges)
                                                                            ├─ find_conversation / _new_conversation (routing)
                                                                            ├─ ChatMessage(VISITOR) + attachments
                                                                            └─ on_commit: tasks.channel_turn
tasks.channel_turn ──► chatbot.route_and_respond (the same runtime as the website chat, with channel style)
                       └─► outbound.queue(ASSISTANT) ──► tasks.deliver_message ──► policy.check ──► adapter.send
staff reply (web / Flutter) ──► outbound.queue(STAFF) ──► tasks.deliver_message ──► …
provider status webhook ──► inbound.apply_status (forward-only)
beat: channel_sweep every 5 min (stale SENDING → UNKNOWN, stuck QUEUED re-queued)
```

The website chat is unchanged. It is shown as a built-in channel with no `Channel` row, and it does not go through the delivery pipeline, because the widget polls for new messages.

## 3. Channel abstraction (`receptionist/messaging/`)

| Module | Role |
|---|---|
| `base.py` | `ChannelAdapter` interface, shared HTTP client with error classification, normalised dataclasses, HMAC helpers |
| `registry.py` | Provider id → adapter. Only providers with a working adapter are listed |
| `credentials.py` | Encrypts channel secrets with Fernet (`CREDENTIAL_ENCRYPTION_KEY`) and stores, reads and clears them |
| `email_mailgun.py`, `meta.py`, `sms_twilio.py` | One adapter per provider |
| `inbound.py`, `outbound.py`, `policy.py` | The engine. It never sees provider formats |
| `identity.py`, `verification.py` | Cross-channel identity and contact verification |
| `inbox.py`, `analytics.py`, `channels.py`, `hours.py`, `attachments.py`, `style.py` | Inbox queries, analytics, channel management, business hours, attachment safety, per-channel AI style |

Each adapter declares the following:
- its config fields and secret fields, which also drive the website's connect form;
- requirements and a documentation link;
- capabilities: inbound, outbound, attachments in and out, delivery status, read status, templates, threads;
- the provider's reply window and maximum text length;
- the delivery statuses the provider actually reports.

The interface methods are `clean`, `test_connection`, `handle_get`, `verify`, `parse`, `event_key`, `ok_response`, `send`, `fetch_attachment` and `describe`.

**HTTP error classification (`base.http`):**

| Situation | How it is treated | Why |
|---|---|---|
| Connect timeout or refused connection | Retryable | Nothing reached the provider |
| Read timeout or dropped connection | `AmbiguousSend` | The provider may have sent the message, so it is never retried automatically |
| 429 or 5xx | Retryable | |
| Other 4xx | Final | |
| 401 or 403 | Generic "check the credentials" message | The provider's error text can echo account details |

## 4. Conversation changes (migration `0034_m10_omnichannel`, additive)

**`ChatConversation`** gains:
- `channel`, `channel_type` (database default WEBSITE);
- `external_thread_id`, `contact_address`, `contact_name`, `subject`;
- `priority`;
- `assigned_to` (separate from `handled_by`: assigned is who owns the conversation, handling is who has taken it over from the AI);
- `taken_over_at`, `last_message_at`, `last_customer_message_at`.

**`ChatMessage`** gains:
- `channel`, `channel_type`, `external_id`;
- `delivery_status`, `delivery_error`, `delivery_attempts`, `status_updated_at`;
- `sent_by`, `metadata`.

A partial unique constraint on (`channel`, `external_id`) makes a provider message unique per channel.

**New models:**

| Model | Purpose |
|---|---|
| `Channel` | A connected provider account |
| `CommunicationSettings` | Business hours, after-hours message and routing, one per business |
| `ChannelIdentity` | An address seen on a channel, linked to a customer |
| `WebhookEvent` | Idempotency for provider events |
| `ConversationNote` | Internal team notes |
| `ConversationEvent` | Assignment, takeover, status, priority, routing and identity history |
| `ConversationRead` | Per-user unread tracking |
| `MessageAttachment` | Private file storage for attachments |
| `ContactVerification` | Verification codes and links |

The migration was applied, reversed and re-applied on PostgreSQL. Existing website conversations need no data change.

## 5. Channels and their status

| Channel | Provider | Status | What it needs |
|---|---|---|---|
| Website chat | built in | **Live** (unchanged) | — |
| Email | Mailgun | **Implemented, awaiting credentials.** The full loop was validated end to end on the dev stack against a local stand-in for Mailgun's API (§5.1); it has not been run against Mailgun itself | Mailgun account, a verified sending domain (SPF/DKIM DNS), an inbound Route that forwards to the inbound webhook, an events webhook, the API key and the webhook signing key |
| WhatsApp | Meta WhatsApp Cloud API | **Implemented, awaiting credentials** | Meta Business account, WhatsApp Business phone number, a Meta app with the WhatsApp product, a system-user access token, the app secret, approved message templates for replies after 24 hours, and the webhook subscribed with the verify token |
| Instagram | Instagram API with Instagram login | **Implemented, awaiting credentials** | Instagram professional account, a Meta app with `instagram_business_basic` and `instagram_business_manage_messages`, **Meta app review** for live use, an access token and the app secret |
| Facebook Messenger | Messenger Platform | **Implemented, awaiting credentials** | Facebook Page, a Meta app with `pages_messaging`, **app review**, a Page access token and the app secret |
| SMS | Twilio | **Implemented, awaiting credentials** | Twilio account, an SMS-capable number (country rules and registration apply, such as A2P 10DLC in the US), the Account SID and auth token, and the number's messaging webhook pointed at the inbound URL |

"Awaiting credentials" means no claim is made that the channel works. The channel page shows **Working** only after a real message has been received *and* sent on that channel.

### 5.1 Email, local end-to-end validation (2026-12-05)
The dev stack ran with a stand-in HTTP server that speaks Mailgun's two API calls (`GET /v3/domains/{d}` and `POST /v3/{d}/messages`), with the worker's `MAILGUN_API_BASE` pointed at it. Over real HTTP:
1. The channel was created through the API. The connection test passed against the stand-in, and the API response contained no secret.
2. A request with a bad signature got 403 and nothing was stored. A correctly signed inbound email was stored once; posting it again was de-duplicated.
3. The real AI runtime answered from the knowledge base (UGX 80,000). The worker sent the reply with `Re:` in the subject, `In-Reply-To`, `References` and `Reply-To` set to the inbound address. The status became SENT.
4. A signed `delivered` event moved the status to DELIVERED. A repeat of the event was ignored.
5. A customer reply with `In-Reply-To` joined the same conversation. The AI handed over to a person when the customer showed buying intent.
6. A staff reply through `POST …/inbox/{id}/reply/` was delivered with the full References chain.
7. The API key and signing key did not appear in the web or worker logs. Access logs do contain the webhook URL's routing key; the signature, not the URL, is the protection.

**Still to do before calling email live:** the same run against a real Mailgun account and domain. That needs the owner's approval to create an account and send a real email.

### 5.2 Email details
- **Threading:** in order, `In-Reply-To`/`References` against stored message ids, then the same sender on the channel, then subject matching. Outbound mail carries the conversation's reference chain.
- **Auto-replies:** out-of-office and bulk mail (`Auto-Submitted`, `Precedence`, `X-Autoreply`) are stored but never answered, so two systems cannot loop.
- **Sender authentication:** Mailgun's SPF and DKIM results are kept. When neither passed, the inbox warns the team.
- **Attachments:** checked as described in §11, both in and out.
- **Delivery:** Mailgun `delivered` → DELIVERED; a permanent `failed` → FAILED with the reason. Temporary failures are left for Mailgun to retry. Opens are ignored, because they are unreliable.

### 5.3 WhatsApp, Instagram, Messenger
- Webhooks are checked with `X-Hub-Signature-256` (HMAC-SHA256 of the raw body with the app secret). The GET subscription handshake uses each channel's own verify token.
- WhatsApp handles text, media (image, audio, video, document, sticker), button and interactive replies, and location messages, plus statuses (sent, delivered, read, failed). Events for other phone numbers are ignored.
- On Messenger and Instagram, echoes of the business's own messages are skipped, and delivery and read watermarks update statuses.
- **The 24-hour window** comes from the last customer message on that channel. Outside it:
  - WhatsApp can send only an approved template, chosen in the inbox;
  - Messenger and Instagram refuse the reply and say why.
- Media is fetched through the Graph API only from Meta hosts.

### 5.4 SMS (Twilio)
- `X-Twilio-Signature` is checked against `PUBLIC_WEBHOOK_BASE_URL` plus the path and the sorted parameters. The implementation matches Twilio's official validator on its documented example. The `AccountSid` must also match the channel's.
- STOP, UNSUBSCRIBE, CANCEL, END and QUIT record an opt-out. START and UNSTOP record an opt-in.
- Replies use a status callback, and media is fetched only from Twilio hosts.
- Africa's Talking is the likely second SMS adapter for East Africa. It is not built.

## 6. Cross-channel identity (`messaging/identity.py`)
- Each channel address becomes a `ChannelIdentity`.
- A new address links to an existing customer **only** when the address matches a **verified** contact of that customer.
- Otherwise LeadGenius creates a new profile with the address as an *unverified* contact.
- It never merges automatically. Possible duplicates go through the existing Phase 1 duplicate review and reversible merge.
- An owner or admin can link a conversation to an existing customer (`inbox/{id}/link-customer/`). This is recorded on the customer's history.
- **Cross-channel continuation** (setting `continue_across_channels`) joins a new message to the customer's recent open conversation on another channel. It applies only to a verified identity, within 7 days, and never into a website chat.

## 7. Contact verification (`messaging/verification.py`)
- From the customer page, a team member sends a 6-digit code and a one-time link over a connected channel: email for an address, SMS for a number.
- The contact is verified only when the code is entered (the customer reads it to the team) or the link is confirmed. The link page needs a button press, so link scanners cannot verify anything.
- Only HMAC hashes of the code and the token are stored. Codes expire after 30 minutes. Five wrong tries close the code, and every wrong try is counted even if the request fails.
- Rate limits: 3 codes per contact and 30 per business per hour.
- Codes never appear in logs, conversations or API responses. If the send fails, the verification is NOT_SENT and the team is told the reason.
- A value already verified on another customer is refused, so a merge has to be reviewed first.

## 8. AI across channels
- **One runtime:** `chatbot.route_and_respond`, with the same agents, tools, knowledge, customer context, scope rules and escalation.
- `style.py` adds per-channel instructions:
  - email: a greeting, short paragraphs and a sign-off, plain text with no markdown;
  - WhatsApp: one to three short sentences; Instagram and Messenger: under 600 characters;
  - SMS: plain text under 300 characters;
  - every channel: never ask for card numbers, passwords, PINs or ID numbers, and never invent links.
- **The AI does not reply** when:
  - the channel's AI is switched off;
  - a person has taken over;
  - the message is an auto-reply;
  - it is outside business hours with AI off out of hours;
  - the delivery policy refuses.

  In each case the conversation goes to the team (ESCALATED, with an `AgentHandover` to human and the lead captured).
- AI replies pass the same delivery policy as staff replies. Queued AI replies are cancelled when someone takes over.

## 9. Reliability
- **Idempotency:** `WebhookEvent` is unique per (provider, event key), and `ChatMessage` is unique per (channel, external id). Webhook processing is atomic: a failure rolls back and returns 500, so the provider retries.
- **Delivery:** one task per message takes a row lock and acts only on QUEUED. It re-checks the policy just before sending, because consent or takeover may have changed. It applies a per-channel rate limit, then moves the message QUEUED → SENDING → SENT/FAILED.
  - Retryable errors back off and retry up to 5 times, then become FAILED.
  - Ambiguous sends become **UNKNOWN** and are never retried automatically. A person can choose "Send again".
- **Statuses:** Queued, Sending, Sent (the provider accepted it), Delivered, Read, Failed, Unknown, Cancelled (not sent because of policy or takeover). Statuses only move forward; FAILED overrides everything except READ.
- **Sweep:** every 5 minutes, a message stuck in SENDING for 10 minutes becomes UNKNOWN, and a stuck QUEUED message is re-queued.

## 10. Settings and analytics
- **Communication settings:**
  - business hours in the business's time zone, with up to 4 periods a day (empty means always open);
  - an after-hours message, sent at most once every 12 hours per conversation;
  - whether the AI may answer out of hours;
  - cross-channel continuation;
  - default department and assignee;
  - new-conversation notifications.
- **Channel routing:** location, department, default assignee and AI on or off, per channel.
- **Analytics** (`communication/analytics/`, scope-filtered):
  - conversations by channel;
  - messages in and out, split into AI and team;
  - first response time, any and team-only, as median and average;
  - conversations unanswered now;
  - handoffs to people, AI-assisted conversations, team-handled conversations;
  - conversations where the customer wrote more than once;
  - delivery split into provider-confirmed, accepted only, failed, unknown and not sent.

  The response states its limitations. Email has no read status. "Accepted" is not called delivered.

## 11. Security
- **Webhooks:**
  - a per-channel unguessable key in the URL (404 if unknown or disabled);
  - a signature check with the channel's own secret (403, nothing stored);
  - freshness and replay checks for Mailgun;
  - 600 requests a minute per channel (429);
  - a 30 MB body limit (413).
- **Secrets** are write-only. They are Fernet-encrypted, and the API returns only which keys are stored. They never reach Flutter, website JavaScript, logs or error messages. Disconnecting a channel deletes them.
- **Permissions:** owners and admins manage channels and settings, see provider health detail, link customers and resend AI replies. Members see connection status only. Location and department scope apply to the inbox, notes, attachments, analytics and assignment (an assignee must be able to see the conversation).
- **Attachments:**
  - allowlisted types confirmed by magic bytes;
  - executables, HTML and SVG refused;
  - a 10 MB limit;
  - stored outside the web root with random names;
  - served only to members in scope, as downloads with `nosniff` and a sandbox CSP.

  Virus scanning is **off by default** (`ATTACHMENT_SCANNER=none`, `scan_status = NOT_SCANNED`). Since Phase 5 an optional ClamAV (`clamd`) scan runs in `attachments.store` when `ATTACHMENT_SCANNER=clamd`: infected files are REJECTED, and files are HELD (never shown or delivered) while clamd is unreachable, then rescanned by the outbound sweep. Running clamd in production is an infrastructure cost that needs owner approval; see `docs/CUSTOMER_EXPERIENCE.md` §21.
- **Privacy:** erasure clears channel addresses, subjects, message metadata, notes, attachment files and channel identities. Export includes them.

## 12. API (all under `/api/receptionist/businesses/{id}/` unless noted)

| Method and path | Who | Purpose |
|---|---|---|
| `GET/POST channels/` | all / managers | List (members get status only) / connect |
| `GET/PATCH/DELETE channels/{cid}/` | all / managers | Detail / update routing and keys / disconnect (deletes keys) |
| `POST channels/{cid}/test/` | managers | Real read-only provider check |
| `GET/PUT communication-settings/` | all / managers | Hours and routing |
| `GET inbox/` | all (scoped) | Filters: `channel`, `status` (OPEN, WAITING, ACTIVE, ESCALATED, CLOSED), `assignee` (me, none, or an id), `priority`, `location`, `department`, `unread`, `q`, `date_from`, `date_to`, `sort`, `offset` |
| `GET/PATCH inbox/{conv}/` | all (scoped) | Detail (`?mark_read=1`) / priority, status, assignee |
| `POST inbox/{conv}/read/`, `takeover/`, `release/`, `notes/`, `reply/` | all (scoped) | Inbox actions. `reply` takes `message`, `resolve`, `template`, and up to 5 `attachments` (multipart) |
| `POST inbox/{conv}/link-customer/` | managers | Staff identity decision |
| `GET inbox/assignees/` | all | Team list |
| `GET inbox/attachments/{aid}/` | all (scoped) | Download |
| `POST inbox/messages/{mid}/retry/` | staff (AI replies: managers) | Resend a FAILED or UNKNOWN message |
| `GET communication/analytics/` | all (scoped) | `days` or `date_from`/`date_to`, `channel`, `location`, `department` |
| `GET/POST customers/{c}/contacts/{ct}/verification/` | all (scoped) | History / send a code |
| `POST …/verification/{vid}/confirm/` | all (scoped) | Check a code |
| `GET/POST /api/channels/webhooks/{provider}/{key}/[sub/]` | provider | Signed webhooks |
| `GET/POST /api/channels/verify-contact/{token}/` | customer | Confirm page |

## 13. Deployment
**Environment variables:**
- `CREDENTIAL_ENCRYPTION_KEY` (required to store channel keys);
- `PUBLIC_WEBHOOK_BASE_URL` (the public HTTPS origin; required for Twilio signatures and webhook URLs);
- `CHANNEL_ATTACHMENT_ROOT` (a private, persistent volume);
- `CHANNEL_MAX_ATTACHMENT_BYTES`;
- `META_GRAPH_VERSION` (default `v25.0`).

`MAILGUN_API_BASE`, `META_GRAPH_BASE`, `INSTAGRAM_GRAPH_BASE` and `TWILIO_API_BASE` exist only for test stand-ins and must be left unset in production.

**Steps:**
1. Run the migration.
2. Celery beat must run `channel-delivery-sweep`.
3. Webhooks need public HTTPS.
4. Connect each channel from the website: Channels → Connect.
5. Send one real message each way before telling customers the channel works.

## 14. Known limitations

- Which channels the AI may offer for follow-up, per business and per customer, is decided by one resolver (`messaging/capabilities.py`, see COMMUNICATION_CAPABILITIES.md). Voice calling is not supported.
- No channel has run against its real provider yet. Each needs the owner's account and approval.
- Instagram and Messenger need Meta app review before they work with the public.
- No virus scanning unless the optional ClamAV scanner is configured (§11).
- No marketing or broadcast sending: only replies within a conversation and verification messages. `marketing_not_enabled` is enforced.
- The website chat cannot carry files or templates.
- The mobile app shows attachments by name; downloading them is on the website. The app does not attach files to replies yet.
- Live updates are polled every 5 seconds on the web and every 8 to 20 seconds in the app; there are no sockets.
- Email read status is not tracked, by design.
- Only one SMS provider (Twilio) and one email provider (Mailgun) exist.
