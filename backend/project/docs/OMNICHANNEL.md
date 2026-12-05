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
