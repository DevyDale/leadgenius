# Business platform (Milestone 6)

This is how LeadGenius decides what a business can use, what each person sees, and how a business is organised into locations and departments. Everything is decided in Django. The website and the Flutter app only display the server's answer.

Design decisions and the audit behind them are in `docs/M6_ARCHITECTURE_AUDIT.md`.

## Modules

| File | Responsibility |
|---|---|
| `receptionist/platform/capabilities.py` | The capability registry: every feature boundary, its status, dependencies, industries and implementing code |
| `receptionist/platform/entitlements.py` | The plan state (from the existing `accounts.Subscription` / trial), the plan → capability table, `Evaluator`, `EntitlementError`, and the moved limits (locations, bots, AI conversations, seats) |
| `receptionist/platform/enforcement.py` | The action → capability map that `BusinessViewSet.get_object()` checks on every business endpoint |
| `receptionist/platform/access.py` | Location and department scope for team members (`Scope`, `scope_for`) |
| `receptionist/platform/navigation.py` | Server-generated navigation for both clients |
| `receptionist/platform/dashboard.py` | Dashboard widgets computed from real records |
| `receptionist/platform/onboarding.py` | Progressive workspace questions and what each answer switches on |
| `receptionist/platform_views.py` | The HTTP endpoints (mixed into `BusinessViewSet`) |

## Capabilities

A capability is the unit of entitlement. Each one has an id, name, description, category, status, dependencies, optional industries, the code that implements it, and a note.

Statuses:

| Status | Meaning |
|---|---|
| `available` | Works fully |
| `partial` | Works, with limits stated in its note (e.g. restaurant orders: no online payment and no delivery) |
| `request_only` | Records requests for the team to confirm. Nothing is ever booked (reservations, appointments) |
| `planned` | Not built. Never entitled, never in navigation, and shown only as "coming later" |

A capability is never offered just because it is in the registry. The registry test requires every non-planned capability to name its implementation.

The industry modules (`agents/industries.py`) remain the presentation unit. Each module names the capability that gates it.

## Entitlements

`Evaluator.evaluate(capability)` returns a `Decision` with `allowed`, `reason`, `message` and `upgrade`. The checks run in this order:

1. `unknown_capability`
2. `not_available_yet` (planned)
3. `not_for_industry`
4. `restricted`: a LeadGenius staff restriction in Django admin (`BusinessCapabilitySetting.restricted`). A business can never set this itself.
5. `not_in_plan`, with an upgrade path
6. `dependency`

`Evaluator.active(capability)` adds the business's own switch. Each feature keeps the switch it already had:

| Capability | Switch |
|---|---|
| Agents | `AgentSetting.enabled` |
| AI actions | `Business.ai_actions_enabled` |
| Outbound | `BusinessCapabilitySetting.enabled` |

Outbound is the only capability with a generic on/off (`business_can_disable`).

### The plan table

There is one table, `entitlements.plan_capabilities()`. Changing what a plan includes means editing that table and nowhere else. Prices and allowances are in `accounts/pricing.py`.

**Plans are tiered by features (owner decision, December 2026).** This replaces the Milestone 6 table, in which every plan reproduced the old "everything" access. Australia (AUD) launches first; prices exclude GST.

| Plan | Price (AUD, ex GST) | Locations | AI chats / month | Seats | Adds |
|---|---|---|---|---|---|
| Starter | A$49/mo | 1 | 750 | 2 | AI receptionist, website chat, leads and customers, bookings, knowledge base, restaurant tools |
| Growth | A$149/mo | up to 7 | 3,000 | 10 | the AI team (sales, support, follow-up, business assistant), channels (email, SMS, WhatsApp…), sales pipeline and deals, follow-ups, sales reports, multiple locations |
| Scale | A$349/mo | up to 20 | 10,000 | 30 | departments, member access control, multiple pipelines, outbound prospecting and campaigns |
| Enterprise | contact sales | 21+ | custom | custom | everything |

Every plan includes one location; more cost A$20/mo each, up to the plan's maximum. Yearly billing costs ten months. The feature lines on the pricing cards (web and mobile) are generated from the table (`entitlements.plan_feature_lines()`), so a card cannot promise what the server does not grant. `GROWTH_ADDS` and `SCALE_ADDS` list the capabilities each tier adds.

| Plan state | Source | Capabilities |
|---|---|---|
| `trial` | no subscription, `trial_ends_at` in the future | Growth, at one location, 1 bot, 300 AI chats, 3 seats |
| `starter` / `growth` / `scale` / `enterprise` | `active` or `past_due` subscription | that plan (`past_due`: Stripe is still retrying, so a failed card does not cut features mid-cycle) |
| `expired` | trial ended, no subscription | Starter, one location |
| `inactive` | subscription cancelled or unpaid | Starter, one location |

A downgrade never deletes data. Records made with a higher plan's feature (deals, departments, channels) stay in the database and come back on upgrade; the API refuses their screens with the standard 403 until then.

**Changing plan.** `POST /api/auth/subscription/change/ {plan, interval, location_count}` returns 409 with the new price first; the client repeats it with `confirmed: true`, and Stripe is updated with proration. A downgrade is refused while the account has more locations or team seats than the smaller plan allows. `POST /api/auth/billing/portal/` opens the Stripe Customer Portal for card and invoice changes (the portal must be saved once in the Stripe Dashboard).

### Refusals

Every refusal is the same 403 body:

```json
{"error": "Departments: Your plan does not include this.", "code": "capability_unavailable",
 "capability": "department_management", "reason": "not_in_plan",
 "upgrade": {"plans": ["scale", "enterprise"], "message": "Included in the Scale and Enterprise plans.",
             "contact_sales": true, "billing_page": "billing"}}
```

Both clients turn this into one message with the upgrade path.

### Where it is enforced

- **`BusinessViewSet.get_object()`** runs `enforcement.check()` for the mapped actions:
  - leads, export and placement: `lead_management`
  - priority queue, reply, export and placement: `inbox`
  - departments: `department_management`
  - team access: `member_access_control`
  - GET on organisation features stays readable once in use.
- **Endpoints that depend on the request check themselves:**
  - requests (by industry)
  - a second location (`multiple_locations`)
  - turning an agent on (`agents/{id}/` PATCH)
  - turning AI actions on (`tools/` PUT)
  - onboarding operations
  - adding a member restriction (removing one is always allowed)
- **Agents:** an agent's effective `enabled` is the business's choice AND entitlement (`agents/config.py`).
- **Tool engine:** tools mapped in `TOOL_CAPABILITY` need their capability, and AI-initiated tools also need `ai_actions` (`tools/engine.py`, refusal code `not_in_plan`).

### Limits (unchanged numbers and messages)

| Limit | Where |
|---|---|
| Locations | `enforce_location_allowance`: a business create and a new or reactivated branch |
| Bots | `enforce_bot_allowance` (trial) |
| New conversations | `conversation_limit_error`: trial total, paid rolling 30 days; since 6.1 also accounts without a paid plan (see "Milestone 6.1 hardening") |
| Seats | `seat_limit_error` (invites) |

## Locations

`BusinessLocation` belongs to a `Business`. It can be a branch, office, store, campus, property or other.

- One location per business can be the main one (database constraint).
- A business with no premises has no location and still works. Nothing invents one.
- The first location is free of checks: it is the premises the business already pays for.
- Each further active location needs `multiple_locations`. It also raises the billed location count with the existing 409 price confirmation and Stripe update (owner decision A).
- Billing counts the active locations across the account, at least one per business. Before Milestone 6 no business had branches, so every existing bill is unchanged.
- **Knowledge.** The main location writes the business's own LOCATION / HOURS knowledge entries, the same ones Business setup edits. Other branches each get one LOCATION entry, with its id in `config.knowledge_entry_id`. A branch marked inactive or deleted has its entry removed, so the receptionist stops describing it.
- **History.** The main location cannot be deactivated. A location with linked conversations, leads, departments or access cannot be deleted; mark it inactive instead.
- **Business setup sync.** Saving an address on the Business setup screen creates or updates the main location.

Conversations and leads have optional `business_location` and `department` fields. They are set by the team with the placement endpoints. A lead and its conversation are always placed together.

## Departments

- `Department` belongs to a business and optionally to a location.
- `DepartmentMembership` links users to departments; a user may be in several. Its role is `MEMBER` or `MANAGER`.
- Owners and admins manage every department.
- A manager may rename or describe their own department and add or remove ordinary members. Only owners and admins appoint managers.
- Placing a lead or conversation in a department pushes a notification to its members, through the existing team notification task.
- A department with assigned leads or conversations cannot be deleted; mark it inactive instead.

## Who sees what

These rules are owner decision C, in `platform/access.py`:

- Owners and admins see the whole business.
- A member with no `MemberAccess` row, or with scope `ALL`, sees everything, as before Milestone 6.
- `location_scope = SELECTED`: only records at the ticked locations.
- `department_scope = SELECTED`: only records of departments they belong to.
- Records not placed anywhere stay visible to everyone, so a restriction never hides the day-to-day inbox.
- Access is held per account membership. Ticked locations are per business.
- Restrictions keep applying if the plan later drops access control. Access never widens silently.

Scope is applied to:
- leads, lead export and lead update
- conversations: priority queue, detail, reply and export
- the summary and briefing counts
- the cross-business Home feeds (`overview/`, `quick-actions/`)
- dashboard widgets, requests, and the locations and departments lists

## Navigation

`navigation.build()` returns `sections`, `items` and `coming_later`. An item is listed only when all of these hold:
- its capability is offered,
- it is entitled and switched on,
- the role allows it.

The items are:
- overview, inbox, leads, requests, menu
- knowledge, ai_agents, chatbots, install, reports
- outbound_leads, campaigns, meetings
- business_setup, locations, departments, team, team_access, plan
- channels (Phase 4: owners and admins, capability `communication_integrations`, which is `partial`)
- customer_requests and customer_page (Phase 5: everyone in the business, capability `customer_experience`, which is `partial`; publishing and branding are owner/admin actions on the server). See `docs/CUSTOMER_EXPERIENCE.md`

The workspace response also carries `user.id`, so clients can tell "you are handling this" apart from a colleague.

Labels follow the industry: "Table requests" for restaurants (Phase 6: these are Phase 5 requests; real bookings are on the **Restaurant** page) and "Appointment requests" otherwise. Phase 6 adds the navigation items `restaurant` (capability `restaurant_operations`) and `orders` ("Orders & kitchen", capability `restaurant_orders`, which is `partial`) for restaurants. See `docs/RESTAURANT_OPERATIONS.md`. The leads label uses the template's terminology.

Progressive disclosure: locations, departments and team access appear only when the plan includes them, or once the business already uses them. A one-branch business is not shown enterprise set-up.

The website keeps its full sidebar until the workspace loads, then hides what the server does not list. The Flutter Workspace tab does the same with its tiles.

## Dashboard widgets

Each industry template lists its widgets (`IndustryTemplate.dashboard_widgets`). Each widget is one function over real records, scoped to the user. A widget appears only when the business is entitled to its capability.

| Widget | Shows |
|---|---|
| `new_leads` | New leads |
| `open_conversations` | Escalated conversations nobody has taken |
| `overdue_follow_ups` | Overdue follow-ups |
| `unassigned_leads` | Leads with no owner |
| `pending_approvals` | AI actions awaiting approval (owners and admins only) |
| `ai_performance` | `metrics.business_summary` |
| `reservation_requests` | Upcoming, unconfirmed table requests |
| `unanswered_questions` | Knowledge gaps |

## Requests (reservations and appointments)

The AI only ever records a request (`confirmed: false`). The team marks it `CONFIRMED` or `DECLINED` on the Reservations / Appointment requests page (`PATCH requests/{lead}/`). That records who decided and when, and adds an internal note.

LeadGenius does not message the customer. Both clients say so, and the team contacts the customer themselves.

## Onboarding

`GET/PUT onboarding/` stores answers on `Business.onboarding`:
- industry confirmed
- no premises
- team size
- operations
- completed

Operations are only implemented things, offered per industry. Each maps to capabilities, and saving applies them through each feature's existing switch, with audit records. An operation outside the plan is shown but cannot be ticked, and the server refuses it with the standard 403.

Before the owner answers, the form shows what is switched on today, so saving it untouched changes nothing.

The Milestone 5 setup checklist (profile, essential knowledge, AI actions, live on website) continues on the same page.

## Endpoints

All of these are under `/api/receptionist/businesses/{id}/`.

| Method | Path | Who |
|---|---|---|
| GET | `workspace/` | members (limits: owners/admins) |
| GET | `dashboard/` | members |
| PATCH | `capabilities/{capability}/` | owners/admins; only `business_can_disable` capabilities |
| GET, POST | `locations/` | GET members (scoped); POST owners/admins |
| PATCH, DELETE | `locations/{id}/` | owners/admins |
| GET, POST | `departments/` | GET members (scoped); POST owners/admins |
| PATCH, DELETE | `departments/{id}/` | PATCH owners/admins or its managers; DELETE owners/admins |
| POST | `departments/{id}/members/` | owners/admins or its managers |
| PATCH, DELETE | `departments/{id}/members/{user}/` | owners/admins or its managers |
| GET | `team/access/` | owners/admins |
| PATCH | `team/access/{membership}/` | owners/admins |
| GET, PUT | `onboarding/` | GET members; PUT owners/admins |
| GET | `requests/` | members (scoped) |
| PATCH | `requests/{lead}/` | members who can see it |
| PATCH | `leads/{id}/placement/` | members who can see it |
| PATCH | `conversations/{id}/placement/` | members who can see it |

None of these are public. The public widget endpoints (chat, bots, persona, conversation detail by visitor key) are unchanged and expose no internal tool or platform data.

## Audit

Every change writes an `AISettingsChange` row. The new actions are:
- `CAPABILITY_UPDATED`
- `LOCATION_UPDATED`
- `DEPARTMENT_UPDATED`
- `ACCESS_UPDATED`
- `ONBOARDING_UPDATED`

Onboarding-driven agent and AI-action switches also write `AGENT_UPDATED` and `ACTIONS_ENABLED` / `ACTIONS_DISABLED`.

## Migrations and rollback

- **`0027_m6_platform_foundation`** is additive:
  - `Business.onboarding` (db default `{}`)
  - the location and department fields on conversations and leads (nullable, `SET_NULL`)
  - the new tables
  - the choices-only change to `AISettingsChange.action`
- **`0028_m6_primary_locations`** creates a main location only for businesses that already have a LOCATION knowledge entry, tagged `config.created_by = "migration"`. Its reverse deletes exactly those rows.
- **Rollback:** `python manage.py migrate receptionist 0026`. This was tested forwards, backwards and forwards on the development database. Rolling back drops the M6 tables and columns, so locations, departments and access created after deploy are lost; take a database backup first. No existing record is changed or deleted by the forward migrations.

## DaleAI ask deprecation

`POST /api/dale/conversations/ask/` used to answer with invented figures, such as "12 high-priority contacts" and "8.5% reply rate", taken from no data. In Milestone 6:

- **Fabricated answers:** the canned answers were removed straight away.
- **Response:** the endpoint still exists for any external client. It returns 200 with the same keys (`session_id`, `question`, `answer`, `confidence`), plus `deprecated: true` and `deprecation {code, replacement, sunset, documentation}`. The answer says the assistant is retired and points to the Business Assistant. `confidence` is `null`.
- **Headers:** `Deprecation: true`, `Sunset: Wed, 30 Jun 2027 00:00:00 GMT` and a `Link` header.
- **History:** the question and the deprecation reply are still saved as `DaleConversation` rows, as before.
- **Logging:** each call is logged at WARNING so remaining callers can be found.
- **Callers:** neither the website nor the Flutter app calls it. Milestone 6.1 updated every guide that showed it (root `FRONTEND_COMPLETE.md`, `PHASE_1_2_COMPLETE.md`, `PHASE_3_GUIDE.md`, `SYSTEM_READY.md`) to mark it deprecated and point to the Business Assistant.
- **Removal plan:**
  1. After the sunset date, check the logs for calls.
  2. If there are none, remove the `ask` action and `DaleAskSerializer`.
  3. Keep the stored `DaleConversation` rows.
  4. Remove the deprecation notes from the root guides.

The authoritative assistant is the Business Assistant (`POST businesses/{id}/agents/assistant/ask/`, docs/AGENTS.md), which answers only from tool results.

The other `daleai` endpoints read stored rows and are unchanged.

## Milestone 6.1 hardening

### Administrative changes are OWNER/ADMIN only

`enforcement.check_role` (run by `PlatformActions.get_object()`) refuses these BusinessViewSet actions to anyone who is not the tenant owner or an active OWNER/ADMIN member, with 403 "Only the business owner or an admin can change this.": `update`, `partial_update`, `destroy`, `archive`, `reactivate`, `go_live`, `update_knowledge`, and the website connection actions (`connect_website`, `wordpress_connect_start`, `webflow_connect_start`, `verify_website`, `activate_website`, `website_appearance`, `disconnect_website`, `wp_inject_test`, `wp_inject_apply`).

The same rule now applies to:

- **Bots and personas:** `persona` PUT, `bots` POST, `bots/{id}` PUT and DELETE (`_require_owner`). Reading them stays public, because the widget needs it.
- **Creating a business:** tenant owner or OWNER/ADMIN member.
- **Invites:** only the owner or an admin can invite. Only the owner can invite someone as OWNER or ADMIN, so a member or admin cannot raise their own access with a second account.
- **DaleAI account configuration:** update, delete and `toggle_feature` (`/api/dale/config/`). Members can still read it. Creating a configuration is refused with 405, because it is created with the account.

These were already restricted and are unchanged: agent and tool settings, AI provider settings, industry, knowledge policy, billing and integrations. Members keep the inbox, leads, replies, placement within their scope, crawling, the knowledge sandbox and their own push subscription.

### Notifications follow the REST access rules

Every push goes through `access.allowed_recipients` / `filter_subscriptions` / `can_receive`. These apply the same `Scope` that filters the REST APIs: active role, then location and department. The check runs again when the Celery task sends, so someone removed after the task was queued gets nothing.

- **Priority push** (`send_priority_push_notification`): only people who could open the conversation. The conversation must belong to the business in the task. Devices with no known user are skipped, and so are devices of users outside the account.
- **Team notification** (`send_team_notification` and the `notify_team_member` AI tool): the tool fails with `not_permitted` rather than sending a restricted member a conversation they cannot open.
- **Department notifications** (placement): only department members whose scope includes the record.
- **Tool approvals** (`notify_tool_approval`): active owners and admins only.
- **Dashboard WebSocket** (`interaction/consumers.py`): not mounted (`project/asgi.py` serves HTTP only). If it is mounted later, it accepts only the tenant owner or an active OWNER/ADMIN member, and takes the account from the signed-in user, never from the client. Its events are account-wide outbound activity with no location or department, so restricted members are never subscribed.

### Outbound switch is enforced on the server

Leads, campaigns, interactions and meetings belong to the account, while `outbound_prospecting` is switched per business. `entitlements.outbound_error(tenant)` allows outbound when the plan includes it and at least one of the account's businesses has it allowed and switched on. An account with no business follows the plan alone. Refusals are 403 with `code: outbound_disabled`.

| Operation | When switched off |
|---|---|
| Campaign `start`, `add-leads` (sends the first step at once) | 403 |
| One-off email `interactions/send_email/` | 403, nothing sent or logged |
| Lead `verify_email` (paid third-party check) | 403 |
| `campaigns/process-due/` (the Campaigns page calls it on load) | 200, `processed: 0`, `outbound_disabled: <reason>` |
| `send_step_message` / `assign_lead_to_campaign` / `process_due_campaign_leads` (Celery and the scheduler) | skipped: nothing sent, nothing logged, the lead stays ACTIVE and resumes when switched back on |
| Reading, `pause`, deleting, editing drafts, lead capture webhook, inbound email webhook | unchanged |

No new channel was added or activated: SMS, WhatsApp, LinkedIn and Voice stay unsupported (`campaign/tasks.UNSUPPORTED_CHANNELS`).

### AI conversation limits without a paid plan

`conversation_limit_error` uses only numbers already in `accounts/pricing.py`:

| Account | New-conversation limit |
|---|---|
| Active subscription | The plan's monthly allowance, rolling 30 days (unchanged) |
| `past_due` subscription | The same plan allowance. Stripe is still retrying, so a failed card does not cut off a paying customer mid-cycle. |
| On trial | `TRIAL_MAX_CONVERSATIONS` in total (unchanged) |
| Trial ended, no trial date (older accounts), or subscription cancelled | `TRIAL_MAX_CONVERSATIONS` in total. Before 6.1 these had no cap. |

Replies inside an existing conversation are never refused. Unpaid accounts are counted over all time, not per month, so letting a trial lapse never creates a free monthly allowance. `limits_summary` reports the same figure (`period: "without a plan"`).

Rollout check: at the time of writing no development account was over the allowance. Before deploying, list production accounts that would be refused at once (no `active`/`past_due` subscription and at least `TRIAL_MAX_CONVERSATIONS` conversations):

```python
from accounts import pricing
from accounts.models import Tenant
from receptionist.models import ChatConversation
for t in Tenant.objects.all():
    sub = getattr(t, 'subscription', None)
    if sub is None or sub.status not in ('active', 'past_due'):
        n = ChatConversation.objects.filter(business__tenant=t).count()
        if n >= pricing.TRIAL_MAX_CONVERSATIONS:
            print(t.pk, t.name, n)
```

Contact any account listed before release.

### Location billing

**Decision: making a location inactive never changes billing automatically.** The reasons:

- `update_subscription_price` uses `proration_behavior='create_prorations'`. Lowering the Stripe quantity on deactivation would create an immediate credit.
- Reactivating the location later would create an immediate charge.
- An owner toggling a branch would therefore create unexpected charges and credits.

What happens instead:

- **Deactivating:** `Subscription.location_count` and the Stripe subscription stay as they are. The PATCH response includes `billing {billed_locations, active_locations, note}`. When fewer locations are active than are billed, the web and Flutter apps show the note, "contact support to lower the number of billed locations".
- **Reusing a paid slot:** reactivating or adding a location within the billed count costs nothing and calls nothing.
- **Going above the billed count:** this still needs the 409 price confirmation, after which Stripe is raised as before.
- **Fix in 6.1:** a confirmed add below the billed count used to push the *lower* count to Stripe, which created a credit. `enforce_location_allowance` now only ever raises the billed count.
- **Records:** no existing billing record is changed.

**Administrative process to lower billed locations** (support staff, on the owner's request):

1. Confirm the owner's request and the target count: at least `billable_locations(tenant)`, which is the active branches, minimum one per business.
2. In the Stripe Dashboard, update the subscription's price to the amount for that count (`pricing.price_cents_for(plan, count, interval)`). Choose **no proration** so the change applies from the next invoice, unless a credit has been agreed.
3. In Django admin, set `Subscription.location_count` to match Stripe.
4. Record the change and reason in the support ticket. The Stripe webhook copies `plan`, `interval` and `location_count` from the subscription's metadata, so also update the metadata in Stripe, or the next webhook puts the old count back.

## Known limitations

These are tracked in the Milestone 6 and 6.1 reports.

- **Billing count:** lowering the billed location count is a manual support process (see "Location billing"). This is deliberate.
- **Outbound granularity:** outbound data is account-level, so the switch is account-wide: on if any business has it on. A per-business outbound split would need a business link on outbound records, which is a data migration that was not made.
- **Placement:** placing leads and conversations is API-only. Neither client has placement controls yet.
- **Agent access:** agents and the tool engine do not apply member scope. AI tools act for the business as before, and staff tools are restricted by role. `notify_team_member` does respect the recipient's scope.
- **Legacy push devices:** a push subscription saved without a user, before devices were linked to people, no longer receives alerts, because its recipient's access cannot be checked. The person subscribes again from Settings.
