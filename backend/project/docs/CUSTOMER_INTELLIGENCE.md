# Customer intelligence (LeadGenius 3.0, Phase 1 / Milestone 7)

A business gets one **customer profile** per person. The profile is built from that person's conversations and captured leads, and from what the team records. This document covers the rules the code enforces, the API, and how to run it.

Code lives in:

- `receptionist/customers/`: `identity`, `memory`, `privacy`, `access`, `timeline` and `signals`
- `receptionist/customer_views.py`: the HTTP API
- the migration `0029_m7_customer_intelligence`

## 1. Data model

| Model | Purpose |
|---|---|
| `Customer` | The profile. It holds `status` (ACTIVE, ARCHIVED, MERGED or ERASED), `merged_into`, `primary_location`, `preferred_channel`, `tags`, `source`, and first-seen and last-seen times. |
| `CustomerContact` | An email address or phone number. It records whether the value is verified, when, by whom, and by which method. Each value is stored normalised. Within a business, a verified value can belong to only one profile; a database constraint enforces this. |
| `CustomerMemory` | A fact about the customer. It records whether the fact was stated or inferred, its source and confidence, its verification status (UNVERIFIED, VERIFIED or REJECTED), its consent basis, an optional location, and an expiry time. |
| `CustomerConsent` | An append-only history of consent per channel (ANY, EMAIL, PHONE, SMS or WHATSAPP) and per purpose (MARKETING or SERVICE). |
| `CustomerNote` | An internal staff note. |
| `CustomerMerge` | One merge. It records what was moved, so the merge can be undone. |
| `CustomerEvent` | The audit trail: who did what to the profile, and when. |

`ChatConversation.customer` and `CapturedLead.customer` are nullable foreign keys. The migration only adds tables, columns and constraints, and it can be reversed.

## 2. Identity resolution: what counts as the same person

A profile is linked to a person only on evidence:

1. **The same browser visitor** (the same widget `visitor_id`) in an earlier conversation.
2. **The same verified email address or phone number**, once a team member has verified it.
3. **Explicit confirmation** by an owner or admin, through a merge.

It is **never** linked on similar names, and never on unverified contact details. A new lead that shares an unverified email address with an existing profile creates its own profile. The pair then appears under *Possible duplicates*. Anonymous visitors stay separate.

**Verifying a contact** needs a written method, for example "Called the customer". If another profile already holds that verified value, the request is refused with 409 `verified_elsewhere`, and the response names the other profile. The two profiles can then be merged on purpose.

**Merging** is for owners and admins only. It moves the merged profile's conversations, leads, contacts, memories, consent rows and notes to the surviving profile. A contact the survivor already has stays on the merged profile. The merged profile is marked MERGED rather than deleted. Every merge records exactly what it moved, so **Undo merge** puts each item back. The undo is refused if it has already been done.

A merge is reversible by design. The directive treats irreversible identity merges as needing the owner's approval; none exists.

## 3. Memory: stated, inferred and verified

| Kind | Meaning | Default treatment |
|---|---|---|
| STATED | The customer said it, or staff recorded it directly | Shown as *Said in chat* or *Stated* |
| INFERRED | A guess made by staff or, later, by an AI | Shown as *Inferred*. It expires after `INFERRED_RETENTION_DAYS` (365) unless someone confirms it |
| VERIFIED (status) | A person confirmed it | Shown as *Confirmed*. Confirming removes the expiry |
| REJECTED (status) | A person marked it "Not true" | Hidden everywhere; kept only for the audit trail |

An inferred fact only becomes verified when a person confirms it. `as_dict` exposes `is_fact`. It is true only for verified memories and for stated memories that staff recorded. Clients must not treat any other memory as fact.

**Protected characteristics.** `memory.BLOCKED_TERMS` refuses facts that mention any of these:

- religion, ethnicity or race
- sexuality or gender identity
- politics or union membership
- diagnoses, disability, pregnancy or named illnesses
- mental health
- criminal record or immigration status

Nothing, staff or AI, may record or infer these characteristics. Service needs such as "allergic to nuts" or "needs step-free access" are not blocked: the customer stated them and the team needs them.

**Location.** A memory can belong to a location; for example, a preference at one branch. Staff with a restricted scope see only memories for their locations, plus memories with no location.

**Customer-facing AI.** In Phase 1, no AI module reads customer memory or notes. When agents gain access in Phase 3, they will use tools that check permissions and return only stated and verified facts. **Internal notes will never be returned to customer-facing AI.**

## 4. Consent

- Consent is recorded per channel and purpose as GRANTED or WITHDRAWN. Recording a grant requires evidence (how the consent was given). The history is append-only.
- `privacy.may_contact(customer, channel, purpose)` uses the most recent row for that channel. If none exists, it uses the most recent ANY row. If there is no row at all:
  - **marketing** is **not allowed** (opt-in);
  - **service** messages about the customer's own requests are **allowed** until they are withdrawn.
- Phase 4 (omnichannel) and the campaign engine must call `may_contact` before sending anything.

## 5. Export, erasure and retention

- **Export** (owner or admin): returns a JSON document with the profile, contacts, memories, consent history, notes, leads, conversations with their messages, and merges. Each export is audited.
- **Erasure** (owner or admin): the caller must type the customer's name, or `customer N` for an unnamed profile, to confirm. Erasure:
  - blanks the PII on linked leads and deletes their notes;
  - replaces the text of every linked message with `[erased at the customer's request]`;
  - deletes contacts, memories and notes, and clears consent evidence;
  - marks the profile ERASED and strips the details from its audit events.

  The profile row and its anonymous events remain, so totals and the audit trail stay consistent. **Erasure cannot be undone.** A later lead never re-attaches to an erased profile.
- **Retention:** `python manage.py purge_customer_memories` deletes expired memories, which are already hidden from every view. Schedule it daily with cron or a django-celery-beat periodic task. Scheduling it in production is an operations step (see the roadmap and `OPERATIONS.md` once it exists).

## 6. Access

- Every route checks `entitlements.require(business, 'customer_management')`. Any authenticated business member can use them, subject to scope.
- **Scope.** Members restricted to some locations or departments see a customer only if one of these holds:
  - the customer has a conversation or lead in their scope; or
  - the customer has no conversations or leads, and is either unplaced or placed in one of their locations.

  Profiles outside their scope return 404. The timeline shows only in-scope conversations and leads.
- **Owner and admin only:**
  - merge and undo merge
  - export and erase
  - deleting a contact or a memory

  Members can view profiles, add customers, contacts, memories, notes and consent, verify contacts, and confirm or reject memories.
- Every change writes a `CustomerEvent`.

## 7. API

Every path is under `/api/receptionist/businesses/{id}/`.

| Method and path | Purpose |
|---|---|
| `GET customers/` | Directory. Parameters: `q`, `status` (ACTIVE, ARCHIVED, MERGED or ERASED), `tag`, `location`, `source`, `verified`, `seen_after`, `seen_before`, `page`, and `page_size` (at most 100) |
| `POST customers/` | Create `{name, email, phone, location}` |
| `GET customers/duplicates/` | Pairs of profiles that share a normalised contact value |
| `GET or PATCH customers/{cid}/` | Profile. PATCH accepts `name`, `preferred_channel`, `primary_location`, `tags`, and `status` (ACTIVE or ARCHIVED) |
| `GET customers/{cid}/timeline/` | Conversations, leads, notes and audit events in scope |
| `POST customers/{cid}/notes/` | `{text}`, up to 2,000 characters |
| `POST customers/{cid}/contacts/` | `{kind, value}` |
| `PATCH or DELETE customers/{cid}/contacts/{ctid}/` | PATCH accepts `{verified: true, method}` and `{is_primary}`. DELETE is owner or admin only |
| `POST customers/{cid}/memories/` | `{key, fact, kind, location}` |
| `PATCH or DELETE customers/{cid}/memories/{mid}/` | PATCH accepts `{status}`. DELETE is owner or admin only |
| `POST customers/{cid}/consents/` | `{channel, purpose, status, evidence}` |
| `POST customers/{cid}/merge/` | `{other, reason}` (owner or admin) |
| `POST customers/merges/{mid}/revert/` | Undo a merge (owner or admin) |
| `GET customers/{cid}/export/` | Data export (owner or admin) |
| `POST customers/{cid}/erase/` | `{confirm}` (owner or admin) |

Errors use the platform shape `{error, code, fields?}`. The codes used here:

| Code | Meaning |
|---|---|
| `verified_elsewhere` | Another profile already holds this verified value |
| `already_reverted` | The merge has already been undone |
| `capability_unavailable` | The plan does not include customer management |

## 8. Clients

**Website** (`receptionist.html`, Customers page):

- directory with filters
- possible duplicates
- profile with contacts and verification, memory, consent, notes and the by-location view
- merges with undo and history
- owner and admin privacy tools (export and erase)

**Flutter** (`lib/screens/customers_screen.dart`, reached from the Customers tile on the Workspace screen):

- directory with search and *Load more*
- add customer
- profile with contacts and verification (method required), memory (Confirm or Not true, add stated or inferred), consent summary and recording, internal notes, and history

On mobile, **merge, export and erasure are left to the website on purpose**: they are deliberate desk tasks. The mobile app says so to owners and admins, and the server enforces the same rules whichever client is used.

## 9. Operations

```bash
# Link existing leads to customer profiles. Idempotent; safe to re-run.
python manage.py backfill_customers --dry-run
python manage.py backfill_customers                 # all businesses
python manage.py backfill_customers --business 12   # one business
python manage.py backfill_customers --undo          # removes untouched website-chat profiles only

# Daily retention job
python manage.py purge_customer_memories
```

From now on, new leads are linked automatically. A `post_save` signal on `CapturedLead` runs after commit. A linking failure is logged and never blocks capturing the lead.

## 10. Known limitations

- Automated verification (Phase 4) sends a one-time code and link over a connected email or SMS channel (docs/OMNICHANNEL.md §7). It works only once such a channel is connected; manual verification with a recorded method remains available.
- Email, WhatsApp, Instagram, Messenger and SMS senders become profiles through `ChannelIdentity` (docs/OMNICHANNEL.md §6). A channel address links to an existing profile only by a verified contact, and never merges automatically.
- The duplicate check compares normalised email and phone values only. That is intentional: it never matches on names.
- AI agents do not read profiles yet (Phase 3).
