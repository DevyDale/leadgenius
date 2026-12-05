# Customer Experience (Phase 5, Milestone 11)

**Status as of 2026-12-05 (branch `leadgenius-3`).** Built and tested locally. Nothing has been deployed. No customer message has gone through a real provider: email, WhatsApp, Instagram, Messenger and SMS are still *implemented, awaiting credentials* (see `docs/OMNICHANNEL.md`).

This document covers what customers of a LeadGenius business see and use. The section numbers are referenced from the code (for example "§8" in `receptionist/experience/portal.py`).

Before Phase 5 started, the foundation work found and fixed the PostgreSQL test isolation problem recorded in Phase 4. See §19.

---

## 1. Architecture overview

Phase 5 adds no new CRM, identity system or AI pipeline. Every customer-facing feature is a thin layer on records that already exist:

| Customer-facing thing | Built on |
|---|---|
| Public business page | `CustomerExperienceSettings` (new, one per business), plus existing `Business.profile` and `BusinessLocation` |
| Catalogue (products and services) | Existing Knowledge Centre `KnowledgeEntry` rows of kind PRODUCT or SERVICE, with new `is_public`, `category` and `sort_order` fields |
| Public information (FAQs, policies, hours, delivery and so on) | Existing `KnowledgeEntry` rows of the info kinds, with `is_public` |
| Enquiry or request | New `CustomerRequest`, linked to the existing `Customer`, `ChatConversation` (origin `CUSTOMER_PAGE`, channel WEBSITE), `CapturedLead` and `FollowUp` (source `PAGE`) |
| Customer sign-in | New `CustomerAccess` (hashed bearer token), with codes sent through the existing `ContactVerification` (purpose `LOGIN`) |
| Conversations | The existing `ChatConversation` and `ChatMessage`, shown read-only and filtered |
| AI answers | The existing `tasks.channel_turn` pipeline, so the same agents, tools, human takeover and plan limits apply |
| Notifications to customers | New `CustomerNotification` rows, delivered through the existing Phase 4 channel adapters |
| Analytics | New `CustomerExperienceStat` daily counters (no personal data), plus queries on the records above |

The code lives in:

| Path | Role |
|---|---|
| `receptionist/experience/` | Services: `branding`, `forms`, `images`, `public`, `requests`, `access`, `portal`, `notifications`, `stats` |
| `receptionist/experience_views.py` | Public and portal API views, the workspace `ExperienceActions` mixin, and the page shell |
| `receptionist/experience_urls.py` | `/api/public/` routes |
| `frontend/static/html/customer.html` | The public page and portal (Vue 3), served at `/b/<slug>/` |
| `frontend/static/html/receptionist.html` | Workspace screens: Customer page, Customer requests |
| `mobile/lib/services/customer_api.dart`, `mobile/lib/screens/customer/` | Flutter customer mode |
| `receptionist/messaging/scanner.py` | Optional ClamAV attachment scanning |
| `receptionist/test_customer_experience.py`, `mobile/test/customer_mode_test.dart` | Tests |

## 2. Customer Experience versus Business Owner Workspace

| | Business Owner Workspace | Customer Experience |
|---|---|---|
| Who | Owners, admins and members of a tenant | Anyone; signed-in customers of one business |
| Authentication | LeadGenius account (`Authorization: Token …`), roles OWNER, ADMIN and MEMBER, member scopes | No account. An optional per-business customer token (`X-Customer-Token`) |
| API | `/api/receptionist/businesses/<id>/…` | `/api/public/b/<slug>/…` only |
| Web | `receptionist.html` | `/b/<slug>/` (`customer.html`) |
| Flutter | Home shell after sign-in | "Customer of a business? Open its page" on the sign-in screen, with its own navigator branch |

The two never share credentials:
- The customer client never sends an account token.
- Public views use `AllowAny` and never read `request.user` for data, except to let workspace members preview an unpublished page.
- A customer token is only accepted by the public portal views of the business that issued it.
- Nothing in Flutter customer mode imports or links to workspace screens.

## 3. Public business pages

- The page address is `/b/<slug>/`. The slug is unique, lower case, 3 to 60 characters, and checked against a reserved list (`admin`, `api`, `static` and so on).
- **Unpublished by default.** `for_business` creates the settings row unpublished. Members of the business can preview it while it is unpublished; everyone else gets 404.
- A page is also hidden (404) when the tenant is inactive or the business is not entitled to `customer_experience`.
- `public.profile()` builds the page from a strict allowlist:
  - name, tagline, about, welcome message, branding and public contact details;
  - opening hours, only when `show_hours` is on;
  - locations, only when `show_locations` is on (off by default);
  - public information entries;
  - catalogue counts and categories;
  - which forms are offered;
  - whether chat and portal sign-in are actually available.
- Never exposed: internal IDs other than the widget key, staff, plans, leads or AI settings.
- `page_shell` serves `customer.html` with the business name and description HTML-escaped into the title and meta tags, and sets `X-Frame-Options: DENY`.
- Chat on the page uses the existing website widget. It runs only when `chat_enabled` is on and the business is LIVE. The widget's origin check accepts the LeadGenius page itself (`_own_customer_page`).

## 4. Branding

- **Editable by owners and admins only:**
  - display name, tagline, about, welcome message;
  - primary and secondary colours (`#rrggbb`);
  - button style (rounded, pill or square);
  - public phone, email and website (http or https only);
  - social links (host allowlist per network);
  - logo and cover image.
- **Defaults** come from the business profile and the website-connection brand colour.
- Every change writes an `AISettingsChange` audit row (`EXPERIENCE_UPDATED`, `EXPERIENCE_PUBLISHED`).
- **Images** (`experience/images.py`):
  - JPEG, PNG or WebP only; SVG is refused;
  - at most 5 MB and 40 megapixels;
  - Pillow verifies and fully decodes each file, then re-encodes it without EXIF (location data) and shrinks it to at most 2000 px;
  - stored privately under `public/<business>/<uuid>`;
  - the public URL `/api/public/images/<id>/` serves an image only while it is used by a published page, or by a public item.

## 5. Product and service catalogues

- **The catalogue is the Knowledge Centre:**
  - PRODUCT and SERVICE entries carry the title, description, price, optional `price_max` (a range), currency, price note, availability, duration (services), `specs` (name and value pairs) and `variants` (name and optional price);
  - the AI reads the same entries, so prices and details on the page and in AI answers come from one place.
- `is_public` is **false by default**. Members may add or edit items, but only owners and admins can publish or hide them.
- Up to 8 images per item.
- **Public listing:**
  - filters by kind, category and search text;
  - paged 50 at a time;
  - prices are hidden everywhere when `show_prices` is off, including variant prices.
- **Workspace:** Customer page › Catalogue (web), using the API endpoints listed in §14.

## 6. Customer enquiries

- **Forms come from industry templates** (`experience/forms.py`):

  | Form | Kind |
  |---|---|
  | General enquiry | ENQUIRY |
  | Quote | ENQUIRY |
  | Service request | SERVICE |
  | Appointment | APPOINTMENT |
  | Table request (restaurant) | BOOKING |
  | Event or private dining (restaurant) | ENQUIRY |
  | Property enquiry | ENQUIRY |
  | Vehicle enquiry | ENQUIRY |
  | Consultation | APPOINTMENT |

  The business chooses which forms are offered. Unknown fields are refused.
- **A submission** (`requests.submit`) does all of the following in one transaction:
  - creates or uses a `Customer`;
  - opens a `ChatConversation` (origin `CUSTOMER_PAGE`) with the message as a VISITOR message;
  - stores attachments through the Phase 4 attachment checks;
  - creates a `CapturedLead`, the `CustomerRequest` and its first event, and a `FollowUp` for the team;
  - records marketing consent only if the customer ticked it;
  - counts the analytics stat.
- **The submission therefore appears in the existing places:** the unified inbox, Leads, Customers and Follow-ups. Nothing is kept in a separate CRM.
- **The acknowledgement is truthful:** "received … and passed to the team". For bookings, appointments and services it adds "It is not confirmed yet".
- **Duplicates and spam:**
  - an idempotency key (unique per business) makes a retried submission return the same request;
  - a honeypot field rejects simple bots;
  - rate limits are 5 per minute and 20 per hour per IP;
  - an unpublished page refuses submissions (409).
- **The AI answers ENQUIRY conversations only**, through `tasks.channel_turn`. Bookings, appointments and service requests send a push to staff instead, because only a person can agree to them.

## 7. Customer identity and authentication

- No Firebase, no passwords and no second account system. Customers have no LeadGenius account.
- **Customer access** (`experience/access.py`) is a random bearer token. Only its SHA-256 hash is stored, in `CustomerAccess.token_hash`. Two scopes:

  | Scope | Lifetime | What it opens | Where it comes from |
  |---|---|---|---|
  | REQUEST | 30 days | One request and its conversation | Issued after a submission |
  | PORTAL | 7 days | Everything the customer has with this business | Sign-in by code or link |

- **Sign-in** (`start_sign_in`, `confirm_code`, `confirm_link`):
  - the customer gives an email address or phone number;
  - the response is always the same generic message with a signed ticket, whether or not the contact is known, so the endpoint cannot be used to discover customers;
  - a code is sent in the background (`send_customer_sign_in_code`), and only if the contact belongs to an active customer of this business, an email or SMS channel is connected, and per-contact and per-business limits allow it;
  - codes expire after 30 minutes and use the Phase 4 attempt limits;
  - entering the code proves control of the contact, so that contact becomes **verified**.
- **No automatic merging.** Customers are never merged because they share a name, an unverified email or phone, an IP address or a device. A typed email on a form never links the submission to an existing profile. A new profile is created with unverified contacts, unless the person is already signed in with a PORTAL token for that profile. Staff can merge profiles by hand (Phase 1).
- **Revocation:**
  - signing out revokes the token;
  - erasing or merging a customer revokes their access the next time it is used;
  - owners and admins can sign a customer out everywhere (`customers/<id>/revoke-access/`).

## 8. Customer portal

`experience/portal.py`. With PORTAL access, a customer sees their requests, conversations, updates, contact details and preferences. This includes records of profiles that staff merged into theirs. With REQUEST access, they see one request and its conversation.

**Never shown:**
- staff notes and internal request events;
- AI activity, agent names, lead scores, urgency, tiers or qualification;
- deals;
- other customers;
- staff surnames or emails (staff appear as "<first name> at <business>");
- provider errors.

**What customers can do:**
- cancel a request while it is Requested, Under review or Accepted;
- reply in website conversations;
- add a contact;
- change service and marketing preferences;
- ask for a copy or erasure of their data. This creates a high-priority FollowUp for the business, limited to one a day. LeadGenius does not erase data on its own.

## 9. Conversation continuity

- **A conversation started from the page stays a website conversation.** Staff replies in the inbox show in the portal, and the customer's portal replies reach the same inbox thread.
- **AI replies follow the existing rules:**
  - human takeover is sticky;
  - the business AI switch applies;
  - conversation plan limits apply.
- The customer sees "A person from the team is handling this conversation" during a takeover.
- **Conversations on other channels** (email, WhatsApp and so on) are listed read-only, with "reply where it started". They are linked only through the customer's verified profile, never guessed.
- A closed conversation reopens when the customer writes again. Cancelled outbound messages are never shown.

## 10. Booking and service request foundations

- **Statuses:** REQUESTED, UNDER_REVIEW, ACCEPTED, DECLINED, CANCELLED, CLOSED.
- **Staff transitions** (`STAFF_TRANSITIONS`):

  | From | To |
  |---|---|
  | Requested or Under review | each other, Accepted, Declined, Closed, Cancelled |
  | Accepted | Cancelled, Closed |
  | Declined, Cancelled or Closed | Under review |

- **Accepted and Declined need a signed-in staff user** and are not allowed for enquiries. The AI can never accept: AI booking tools (`create_appointment_request`, `create_reservation_request`) record a REQUESTED request with source AI, one open request per lead.
- **No availability is invented:**
  - preferred dates and times are the customer's wishes;
  - dates in the past and too far ahead are refused;
  - nothing is checked against a calendar, because there is no availability engine until Phase 6.
- **The existing Reservations and Appointment requests page stays in step:** its confirm and decline actions move the linked request (CONFIRMED→ACCEPTED, DECLINED→DECLINED, REQUESTED→UNDER_REVIEW).
- `external_ref` is reserved for Phase 6 (a real booking record).

## 11. Customer notifications

`experience/notifications.py`, task `send_customer_notification`.

- **Events:** request received, updated, accepted, declined or cancelled, and staff reply. Staff replies are grouped, at most one notification per 30 minutes per conversation.
- **Service messages only. Marketing is never sent.**
- **Each notification is a row with an idempotency key, created at most once.** Its status is always true:

  | Status | Meaning |
  |---|---|
  | PENDING | Waiting for the background send |
  | SENT | The provider accepted it |
  | FAILED | The provider refused it (with the reason) |
  | UNKNOWN | The provider's answer was ambiguous, so it is never retried blindly |
  | NO_CHANNEL | No email or SMS channel is connected |
  | NO_CONTACT | The customer gave no usable contact for a channel |
  | OPTED_OUT | The customer withdrew consent for service messages |
  | DISABLED | The business turned customer updates off, or this event off |
  | PORTAL_ONLY | Shown in the portal only |

- **Every update is visible in the portal whatever happened to the message.** Staff see the true status on the request ("No email/SMS channel connected … shown here only").
- **Routing:** the customer's preferred contact first, then a verified email or phone. Messages contain a portal link and no other customer data.

## 12. Website implementation

**Public page** (`customer.html`):
- a single Vue 3 page using the business's brand colours, with no `v-html`;
- views: home, products and services with search and filters, item detail with images, contact (forms), portal (sign-in by code or link, requests, conversations, updates, details, preferences, privacy);
- tokens are kept in `localStorage` (`lg_cx_<slug>`, up to 10 per business);
- responsive at 320, 390, 768, 1024 px and desktop.

**Workspace** (`receptionist.html`), with navigation items `customer_page` and `customer_requests` from the server's navigation:
- **Customer page:**
  - *Page & branding:* publish, address, texts, colours, logo and cover, social links, the customer options, forms, enquiry topics and acknowledgement note;
  - *Catalogue:* search and filters, add or edit items with price range, specs, options and images, publish or hide;
  - *Public information:* toggles;
  - *Analytics.*
  - Members see everything read-only; the form is disabled and publish buttons are hidden. The server enforces the same rules.
- **Customer requests:**
  - an open count in the navigation, filters and search;
  - request detail with every field, a link to the conversation and the customer profile;
  - status actions, limited to what the server allows, with a message for the customer and an internal note;
  - history showing which events are internal;
  - every notification with its true status.
  - "Accept" asks for confirmation.

## 13. Flutter implementation

- **Customer mode:** from the sign-in screen, "Customer of a business? Open its page".
  - **CustomerEntryScreen:** enter an address or paste a link; recently opened pages are listed.
  - **BusinessPageScreen** has four tabs:
    - *About:* cover, logo, about, hours, locations, information, contact and social links;
    - *Catalogue:* search, kind and category filters, item detail with images, options, details and "Ask about this";
    - *Contact:* the business's forms, built from the template definitions, with a date picker, party size and choice fields. The idempotency key is fixed per form, so a retry is never a duplicate;
    - *My requests:* requests, conversations and updates, sign-in by code, sign-out, preferences and privacy requests.
  - Chat opens the web page in the browser.
- `CustomerApi` (`lib/services/customer_api.dart`) is separate from the workspace clients:
  - it only sends `X-Customer-Token`, never the account token;
  - it stores tokens per business in SharedPreferences;
  - it merges what every held token can see, and drops tokens the server no longer accepts (401);
  - a PORTAL token replaces the business's REQUEST tokens.
- The workspace side of Phase 5 (page settings, catalogue, request queue) is on the web only. The Flutter workspace skips the new navigation ids, because a client with no screen for an id skips it (M6 rule).

## 14. API endpoints

**Public (`/api/public/`).** No account. Portal routes need `X-Customer-Token`.

| Method | Path | Notes |
|---|---|---|
| GET | `b/<slug>/` | Page profile (published, or member preview) |
| GET | `b/<slug>/catalogue/?kind=&category=&q=&offset=` | Public items, 50 a page |
| GET | `b/<slug>/catalogue/<id>/` | One public item |
| GET | `images/<id>/` | Public image, only while it is used publicly |
| POST | `b/<slug>/requests/` | JSON, or multipart with `payload` and `attachments`; returns the request, the acknowledgement and an access token |
| POST | `b/<slug>/sign-in/` | `{contact}`; generic message and ticket |
| POST | `b/<slug>/sign-in/confirm/` | `{ticket, code}` or `{link_token}`; returns PORTAL access |
| GET | `b/<slug>/portal/` | Overview |
| POST | `b/<slug>/portal/sign-out/` | Revokes the token |
| PATCH | `b/<slug>/portal/profile/` | PORTAL only; change the name |
| POST | `b/<slug>/portal/contacts/` | PORTAL only; adds an unverified contact |
| GET, PUT | `b/<slug>/portal/preferences/` | PORTAL only |
| POST | `b/<slug>/portal/privacy/` | PORTAL only; `{kind: EXPORT or ERASE, note}` |
| GET | `b/<slug>/portal/requests/<ref>/` | |
| POST | `b/<slug>/portal/requests/<ref>/cancel/` | |
| GET, POST | `b/<slug>/portal/conversations/<id>/` | POST `{message}`, website conversations only |

**Rate limits:**

| Limit | Applies to |
|---|---|
| 120 per minute | Reads and the portal |
| 5 per minute and 20 per hour | Submissions |
| 10 per hour | Sign-in starts |
| 20 per hour | Code attempts |
| 15 per minute | Portal writes |

**Workspace (`/api/receptionist/businesses/<id>/`).** Account token; each action requires `customer_experience`.

| Method | Path | Who |
|---|---|---|
| GET, PATCH | `customer-experience/` | GET: members; PATCH: owners and admins |
| POST, DELETE | `customer-experience/logo/`, `…/cover/` | Owners and admins |
| GET | `customer-experience/analytics/?days=` | Members (request numbers scoped) |
| GET | `public-images/<id>/` | Members (preview) |
| GET, POST | `catalogue/` | Members; publishing needs owner or admin |
| GET, PATCH | `catalogue/<id>/` | Members; `is_public` needs owner or admin |
| POST | `catalogue/<id>/images/` | Members |
| PATCH, DELETE | `catalogue/images/<id>/` | Members |
| GET | `public-info/` | Members |
| PATCH | `public-info/<id>/` | Owners and admins |
| GET | `customer-requests/?status=&kind=&location=&q=&offset=` | Members (location and department scope applies) |
| GET, PATCH | `customer-requests/<id>/` | Members; `{status, note, response_note}` |
| POST | `customers/<id>/revoke-access/` | Owners and admins |

## 15. Database models and migrations

**One migration, `receptionist/migrations/0035_m11_customer_experience.py`.** It is additive only. It was applied to the local PostgreSQL, reversed to 0034 and applied again; `makemigrations --check` is clean.

**New models:**
- `CustomerExperienceSettings`
- `PublicImage`
- `CustomerRequest` (unique `reference`; conditional unique `(business, idempotency_key)`)
- `CustomerRequestEvent`
- `CustomerAccess` (unique `token_hash`)
- `CustomerNotification` (unique `idempotency_key`)
- `CustomerExperienceStat` (unique `(business, day, metric, ref)`)

**Changed models (new fields and choices only):**

| Model | Change |
|---|---|
| `KnowledgeEntry` | `is_public` (default false), `category`, `sort_order` |
| `ChatConversation` | `origin` |
| `ContactVerification` | `purpose` (VERIFY or LOGIN) |
| `MessageAttachment` | Status HELD |
| `FollowUp` | Source PAGE |
| `Customer` and `CustomerContact` | Source CUSTOMER_PAGE |
| `CustomerEvent` | PORTAL_SIGN_IN, PRIVACY_REQUEST |
| `AISettingsChange` | EXPERIENCE_UPDATED, EXPERIENCE_PUBLISHED, CATALOGUE_UPDATED |

## 16. Permissions and security

- **Tenant isolation:**
  - every public query starts from the page's business;
  - workspace actions use `get_object()` on the user's businesses, so another tenant's business gives 404;
  - a customer token is matched against its business;
  - image, item and request IDs are checked against the business.
- **Roles:**
  - owners and admins (`roles.can_curate_knowledge`) publish, brand and accept or decline;
  - members read, add catalogue items and work the request queue within their location and department scope (`scope.records_q()`).
- **Entitlement:** the capability `customer_experience` (registered as *partial*, depends on inbox and knowledge_centre) is checked on the server for every workspace action and for the public page. Navigation hides the items when it is off.
- **The AI cannot override any of this.** AI tools record requests as REQUESTED and go through the same services.
- **Tokens and codes:**
  - tokens: 32 random bytes, stored hashed, scoped and expiring, revocable;
  - sign-in tickets: signed, valid 30 minutes, the same shape for unknown contacts;
  - codes: hashed, attempt-limited.
- **Files:**
  - images: decoded, re-encoded and stripped (§4);
  - attachments: type-checked by the Phase 4 rules, and optionally scanned (§21);
  - public image URLs work only while the image is published.
- **Responses and limits:**
  - errors never include provider details or other customers' data;
  - the page shell escapes business text;
  - rate limits on every public endpoint (§14).

## 17. Privacy and consent

- **Consent on forms:**
  - every form needs an explicit "may use these details to reply";
  - marketing consent is a separate, unticked box, recorded through `privacy.record_consent`;
  - customers change service and marketing choices per channel in the portal.
- **No marketing messages are sent by Phase 5.** Turning marketing consent on only records the customer's wish.
- **Erasure** (`customers/privacy.erase`) now also anonymises requests, clears event notes, deletes the customer's access tokens and sign-in verifications, and blanks notification text.
- **Privacy requests from the portal** create a task for the business. The owner exports or erases from the profile (Phase 1 tools).
- **Analytics** store counts only. Visitor de-duplication uses a short-lived cache key made from an HMAC of the IP; no IP is stored in the database.

## 18. Analytics

**Recorded counters** (`CustomerExperienceStat`):
- page views (once per visitor per page per day);
- item views;
- enquiries;
- requests;
- portal sign-ins;
- portal visits.

**Calculated from records:**
- requests by kind and status;
- submission rate (per 100 page views);
- acceptance rate (accepted out of accepted plus declined);
- requests that became deals;
- returning customers (two or more requests);
- customers using the portal.

**When numbers are shown:**
- every metric carries its basis: `recorded`, `derived` or `insufficient_data`;
- rates are shown as "Not enough data yet" below 20 page views or 5 decided requests;
- nothing is estimated;
- members see request numbers only for their scope.

## 19. Testing

**Foundation: PostgreSQL test isolation (fixed before Phase 5 work, commit `65706db`).** There were two root causes, both in test code.

1. `SharedCacheThrottleTestCase.setUpClass` called `super().setUpClass()` (which opens the class-level transaction) and then raised `SkipTest` when Redis was unreachable. unittest skips `tearDownClass` after a `setUpClass` error, so the transaction was never closed. Later TransactionTestCase flushes failed with "pending trigger events", and then everything after them failed with "connection already closed".
   - **Fix:** check Redis before `super().setUpClass()`.
2. `DashboardSocketTests` ran Channels consumers whose `database_sync_to_async` calls `close_old_connections()`. Inside the TestCase transaction the connection's autocommit state differs from the settings, so Django closed the shared connection mid-transaction. On in-memory SQLite `close()` does nothing, which is why only PostgreSQL failed.
   - **Fix:** patch `channels.db.close_old_connections` in that test helper.

| | Before | After |
|---|---|---|
| PostgreSQL full run | 616 errors | 980/980 OK (1 skipped) |

No test was disabled and no assertion weakened.

**Phase 5 tests:**
- **Backend:** `receptionist/test_customer_experience.py` covers:
  - settings, publishing and audit; validation; entitlement and inactive tenants; navigation;
  - the public boundary (only public entries, hidden prices, opt-in locations, other businesses);
  - catalogue roles, images (re-encoding, SVG refused, served only when published);
  - enquiries into customer, conversation, lead, request and follow-up;
  - no linking by typed contact; idempotency; validation; bots and rate limits; attachments;
  - AI answers enquiries but not bookings;
  - lifecycle and permissions (members cannot accept; the AI cannot accept; scope);
  - access tokens, the portal (isolation, merged profiles, nothing internal shown), sign-in (enumeration-safe, codes, links, expiry, revocation, erasure);
  - notifications (sent once, failures, ambiguous sends, opt-out, no channel, staff-reply grouping);
  - analytics (counted once, insufficient data, scope);
  - ClamAV (a fake clamd server with the EICAR test string);
  - AI tools and the website widget on the page.
- **Web:** a Puppeteer smoke test of the workspace screens and the public page, with a local fixture that was removed afterwards. It covered:
  - owner and member;
  - validation errors, saving, catalogue add and publish, public-information toggle, analytics;
  - accepting a booking, and no Accept on enquiries;
  - no horizontal overflow at 320, 390, 768 and 1024 px.
- **Flutter:** `mobile/test/customer_mode_test.dart` covers:
  - address parsing;
  - token handling (the account token is never sent; dead tokens dropped; PORTAL replaces REQUEST);
  - error fields and rate limits;
  - the sign-in screen entry;
  - page, catalogue and booking form at 320, 390 and 768 px, including a validation round trip with the same idempotency key;
  - request cancel;
  - conversation reply.
- **Live check:** `CustomerApi` was also run once against the local backend (page, catalogue, submit, portal, request, reply). The AI answered through the normal pipeline.

Current results are in the roadmap (§ Test baseline).

## 20. Known limitations

- **Channels are not live.**
  - Email, SMS and WhatsApp delivery of sign-in codes and updates has only been tested with mocks and the local Mailgun stand-in.
  - Without a connected email or SMS channel, customers cannot sign in by code. They use the private link from their submission, and updates are shown in the portal only. The page says so.
- **No availability engine.** Requests are wishes, not bookings; accepting is a human decision (Phase 6).
- **Chat on the page is the website widget.** In Flutter it opens the web page.
- **The AI does not see form contact details.** It may ask for contact details the customer already gave on the form. The AI does not yet receive the request's contact fields.
- **No Flutter workspace screens for Phase 5.** Page settings, catalogue and the request queue are web only.
- **Flutter web:** the public API is same-origin for the web page. A Flutter web build on another origin is blocked by CORS (the origin and `X-Customer-Token` are not in the allowlist). Native apps are unaffected.
- **Not supported yet:** payments, ordering, delivery tracking and reviews.
- **Custom domains:** pages live under the LeadGenius host (`/b/<slug>/`); there are no per-business domains.
- **Analytics** count visitors with a daily IP-based key; they are approximate by nature and not a full web-analytics product.

## 21. Production requirements

- **`PUBLIC_SITE_URL`:** the HTTPS origin used in portal links in messages. Without it, the webhook base URL is used.
- **HTTPS everywhere.** Tokens are bearer tokens.
- **Private media storage** for `public/…` images and attachments; the API serves them, never direct bucket URLs.
- **Redis** for the throttles and the view de-duplication cache, and **Celery workers** for sign-in codes and notifications.
- **A connected and tested email or SMS channel**, if customers should sign in by code and get updates. This needs the owner's approval (Phase 4).
- **ClamAV.** Optional, and recommended before real customer files are accepted.
  - **Setup:** `ATTACHMENT_SCANNER=clamd` with `CLAMD_HOST`, `CLAMD_PORT` (3310) and `CLAMD_TIMEOUT`. Run the official `clamav/clamav` container next to the workers, with `freshclam` keeping signatures current.
  - **What it does:** attachments are streamed to clamd (INSTREAM).
    - Infected files are REJECTED.
    - If clamd is unreachable, files are HELD: not shown to anyone and not delivered. The outbound sweep rescans them.
  - **Cost:** the software is free (GPL). The cost is memory and a host. clamd keeps its signature database in RAM, roughly 1–1.5 GB, and briefly about double that while reloading signatures, unless concurrent reload is turned off. Plan for a 2–4 GB RAM container (often a small dedicated VM), roughly in the range of $10–30 a month on common cloud providers.
  - **Locally** the default is `none`, and nothing changes.
  - Turning it on is an infrastructure purchase, so it needs the owner's decision.

## 22. Future integration points

- **Phase 6 (restaurant and availability):** a real booking record linked through `CustomerRequest.external_ref`; availability checks before Accept; table and slot selection on the Table request form; order and delivery statuses in the portal.
- **Phase 7 (workflows):** request status changes and `CustomerNotification` events are natural triggers. The notification service is already idempotent.
- **Phase 8 (business intelligence):** `CustomerExperienceStat` and request records feed the metrics layer.
- **Payments:** a payment step after Accept (never before), recorded against the request.
- **Custom domains and SEO:** the shell already renders a title and description on the server; custom domains need TLS issuance per domain.
- **Native push for customers:** would need device registration under customer access, plus consent.
