# Milestone 6: architecture audit (Part 1)

This audit was taken from the code and the development database on 3 December 2026, before any Milestone 6 change.

The working tree has uncommitted work from Milestones 1–5. Git's last commit is `df8c0b5`, and most of the project is modified or untracked. Nothing has been committed or reverted.

## 1. Current architecture overview

| Layer | What exists |
|---|---|
| Backend | Django 5.2 + DRF. Apps: `accounts` (users, tenants, memberships, invites, subscription, 2FA, sessions), `receptionist` (the product: businesses, bots, conversations, leads, knowledge, AI, tools, agents), `lead`/`campaign`/`interaction` (older outbound product), and `daleai` (an older assistant for outbound). |
| AI | M3 provider layer (`ai_client`, `ai_registry`, `ai_policy`, `ai_providers`, `ai_usage`), M4 tool engine (`receptionist/tools/`) and M5 agents (`receptionist/agents/`). |
| Async | Celery (worker + beat) on Redis, with 11 receptionist tasks: crawl, indexing, conflicts, push notifications, lead capture, usage records, tool approvals. |
| Data | PostgreSQL (Docker). Migration heads: accounts 0012, receptionist 0026, lead 0002, campaign 0003, interaction 0004, daleai 0003. |
| Billing | Stripe Checkout and webhooks. `accounts/pricing.py` is the single source of prices and limits. `accounts/billing.py` modifies live subscriptions. |
| Website | One Vue 3 page, `receptionist.html`, with a sidebar of static pages. Separate `auth1.html`, `onboarding.html` (a 3-slide product intro, not a setup flow) and `splash.html`. |
| Flutter | `mobile/`: five fixed tabs (Overview, Inbox, Leads, Workspace, Account), with more screens pushed from Workspace and Settings. It uses the same REST API. |

## 2. Business and tenant relationships

```
User ──owns──> Tenant (the customer account; trial_ends_at, Brevo, API key)
User ──TenantMembership(role OWNER|ADMIN|MEMBER, is_active)──> Tenant
Tenant ──1:1──> Subscription (plan, status, location_count, Stripe ids)
Tenant ──1:N──> receptionist.Business   ← today "Business" means one LOCATION
Business ──> bots (ChatbotPersona; one bot can stand for a "department" in the widget),
             conversations, leads (CapturedLead), knowledge, AI settings, tools, agents,
             industry + profile (M5)
```

**Key finding: `receptionist.Business` is the billed location.** Billing counts these rows:

- `BusinessViewSet._enforce_location_allowance` counts `tenant.businesses`.
- The price depends on `location_count`.
- Adding one past the paid count raises a 409 price-change confirmation and updates Stripe.

So a restaurant with two branches is two `Business` rows today. Each has its own knowledge, bots, agents and industry profile.

All access goes through `accounts.tenancy.accessible_tenants(user)`. That means the tenant owner plus active members. Business querysets are filtered by it, and the public widget endpoints look a business up by id or public id.

Development database: 16 tenants and 8 businesses. One tenant has 3 businesses; the others have 1. There are no subscriptions, all memberships are OWNER, and every business uses the `general` industry.

## 3. Subscription and entitlement capabilities

**Plans** (`pricing.PRICING_TIERS`): a plan is decided by the **number of locations**, not by features.

| Plan | Locations | AI conversations/month | Team seats | Marketed features |
|---|---|---|---|---|
| Starter | 1–2 | 750 | 1–2 | receptionist, auto-crawl, lead capture, pipeline, notifications, basic analytics |
| Growth | 3–7 | 3,000 | 3–10 | adds more locations, higher usage, priority notifications, advanced analytics, team management |
| Scale | 8–20 | 10,000 | 10–30 | adds large multi-location management, ROI reporting |
| Enterprise | 21+ | custom | custom | contact sales; no Stripe plan |
| Trial | 1 location, 1 bot, 300 conversations | 28 days | not capped | separate state, not a plan |

`tier_for_location_count()` **forces** the plan. A single-location business is always Starter and cannot buy Growth.

**Enforcement exists, but in four scattered places, with no capability concept:**

- the business (location) gate in `receptionist/views.py`;
- trial bot cap (`bots` POST);
- trial and paid conversation caps (`chat`);
- the seat cap at invite time (`accounts/views.py`).

The marketed feature differences ("advanced analytics", "team management") are **not enforced anywhere**: every plan and the trial get every feature.

The website and Flutter read `billing-status` to show the plan. There are about 35 plan or trial references in the clients, all for display.

## 4. Industry template architecture (M5)

`receptionist/agents/industries.py` defines `IndustryTemplate`, which holds:

- profile fields
- knowledge categories
- recommended agents
- per-agent instructions and tool subsets
- modules
- terminology
- dashboard widgets
- customer-experience config
- workflows
- action words

There are two templates (General, Restaurant) and ten planned industries.

The `MODULES` catalogue already has honest statuses (available, partial, request_only, planned). **It is the natural seed for the capability registry; it should be extended, not duplicated.**

The template's `dashboard_widgets` are defined but not rendered. `Business.industry` and `Business.profile` are stored per Business, which today means per location.

## 5. Website navigation

`receptionist.html` has a **static** sidebar: Home, Business performance, Lead Pipeline | Outbound: Leads, Campaigns, Meetings | Knowledge Bases, Chat Bots, AI Agents, Business setup, Install | Settings, Billing.

- `validPages` is hard-coded, and nothing is hidden by industry, plan or role.
- The business switcher is a header `<select>`, and New Business is a modal.
- Settings tabs: Security, Notifications, AI providers, AI actions, Sessions, Team, Danger zone.
- The "Outbound" section (older `lead`/`campaign` product) is shown to every account.

## 6. Flutter navigation

`home_shell.dart` has five fixed tabs: Overview, Inbox, Leads, Workspace, Account. It uses a navigation rail on wide screens.

- **Workspace** is a static grid: Your AI team, Knowledge base, Install, Business performance, Leads, Campaigns, Meetings.
- **Settings** links to AI providers, AI actions, AI agents and Business setup.
- **Business selection** is `AppState.selectedBusinessId` with a `BusinessPickerButton`.
- No module visibility depends on industry, plan or role.

## 7. Roles and permissions

- **Tenant roles:** OWNER, ADMIN, MEMBER (`TenantMembership`). The tenant owner is always OWNER.
- **`receptionist/roles.py`:** `business_role()`. OWNER and ADMIN are "curators" (verify knowledge, manage AI, change agents, approve actions).
- **Gaps:**
  - `BusinessViewSet._require_owner` is named "owner" but lets **any member** edit or delete bots and personas.
  - Several management endpoints check membership only, not role.
  - There is no location or department scope: every member sees every business, conversation and lead in the tenant.
  - There is no "manager" concept.
- **Customer side:** the widget endpoints (`chat`, `bots` GET, `persona` GET, installation exchange/widget/plugin) are `AllowAny`. The bot GET serializer exposes only name, tone, languages, greeting and default flag. No tool, approval, note, analytics or settings endpoint is public. This separation holds today and must be kept.

## 8. Missing architectural components

1. **A capability registry.** It must cover existing and partial modules, link each to its implementation, and be shared with navigation.
2. **One entitlement service**, replacing the four scattered checks with `can(business, capability)` / `limit(business, key)`, and a consistent 403 entitlement error with an upgrade hint.
3. **A plan → capability matrix** read from the existing Subscription (no second billing record).
4. **Navigation generated on the server** from capability, industry, role and entitlement, consumed by both clients.
5. **A real location concept**, or a deliberate decision that Business *is* the location (see decision A).
6. **Departments**, plus membership and manager. Today "department" exists only as a label for widget bots.
7. **Member scoping**: per-membership location and department access.
8. **A guided setup (onboarding)**: today's onboarding is a marketing slideshow followed by a name and URL modal.
9. **A dashboard widget registry** that renders the template's `dashboard_widgets` from real data.
10. **A safe Dale `ask`**: it currently returns invented figures.

## 9. Recommended database changes (all additive)

| Change | Why |
|---|---|
| `BusinessLocation` (business FK, name, type, address, city, country, lat/lng, phone, email, timezone, hours JSON, status, is_primary, config JSON) | Branches of one business share its knowledge and agents. A **data migration** creates one primary location per existing Business only where the business has an address or a LOCATION entry. Businesses without premises are not given fake ones (see decision A). |
| `Department` (business FK, name, description, location FK nullable, manager FK nullable, status, config JSON) and `DepartmentMembership` (department, user, role MEMBER/MANAGER) | Organisational structure. |
| `MemberAccess` on `TenantMembership`: `location_scope` (ALL / SELECTED) and M2M `locations` | Location permissions. "No restriction" keeps today's behaviour. |
| Nullable `location` FK on `ChatConversation` and `CapturedLead`; nullable `department` FK on `ChatConversation` and `CapturedLead` | Only where routing and assignment are real today. Not on every model. |
| `BusinessCapabilitySetting` (business, capability, enabled, config) | Business-level on/off and administrative restriction, distinct from the plan. |
| No change to `Subscription` | The plan matrix lives in code next to `pricing.py`, so billing stays authoritative and unchanged. |

## 10. Recommended API changes

| Endpoint | Purpose |
|---|---|
| `GET businesses/{id}/workspace/` | One call for both clients: capabilities (status, entitled, reason, upgrade hint), navigation (sections, items, labels from the template's terminology), limits and usage, the user's role and scopes, and dashboard widget ids. |
| `GET/POST/PATCH/DELETE businesses/{id}/locations/` | Location management (owner/admin; entitlement `multiple_locations` beyond the first). |
| `GET/POST/PATCH/DELETE businesses/{id}/departments/` plus `…/members/` | Department management (entitlement `department_management`). |
| `PATCH team/members/{id}/access/` | Location and department scope per member. |
| `GET/PUT businesses/{id}/onboarding/` | Progressive setup state, built on M5's `industry/` and setup steps rather than duplicating them. |
| `GET businesses/{id}/dashboard/` | Widget data from real records (reusing `agents/metrics.business_summary` and lead queries). |
| Entitlement error shape | `403 {"error", "code": "capability_unavailable" or "plan_limit", "capability", "upgrade": {...}}`. |
| `POST api/dale/conversations/ask/` | Stops inventing figures. Returns a structured deprecation response pointing to `agents/assistant/ask/`, with `Deprecation`/`Sunset` headers. |

## 11. Migration and rollback strategy

- Every schema change is additive: new tables and nullable FKs. Nothing is renamed or dropped.
- Data migrations, such as primary locations, are written with a reverse that deletes only the rows they created (tagged in `config.created_by = 'migration'`).
- The entitlement layer starts with a matrix that **reproduces today's access exactly**, so no existing customer loses a feature at deploy (see decision B).
- **Rollback:** migrate back to receptionist 0026 and accounts 0012. The new tables are dropped, and no existing row is modified apart from the nullable FKs, which are then removed.
- **Deploy:** migrate, then restart web, worker and beat.

## 12. Implementation sequence

1. Capability registry, seeded from the M5 `MODULES` catalogue plus existing features.
2. Entitlement service, with the plan matrix over the existing Subscription. Move the four scattered limits into it, keeping their messages and status codes.
3. Enforce entitlements on protected APIs (agents, actions, locations, departments, reports).
4. The `workspace/` endpoint with generated navigation.
5. Locations: model, data migration, API, member location scope, conversation and lead association.
6. Departments: model, membership, manager, API, assignment of conversations and leads.
7. Onboarding: progressive state over M5 setup.
8. Dashboard widget registry, with widgets for which real data exists.
9. Dale `ask` deprecation.
10. Website: generated sidebar, Settings (Locations, Departments, Team access), plan and capabilities page, onboarding.
11. Flutter: generated tabs and Workspace grid, location and department screens, entitlement-aware screens.
12. Security and regression tests on both clients.

## Decisions (made by the product owner, 3 December 2026)

- **A: count branches.** Billed locations = branches with premises across the account, with a minimum of 1 per Business. Existing businesses keep their counts and prices. Adding a branch uses the existing price-confirmation and Stripe update flow.
- **B: reproduce today.** No current customer loses access. Existing limits move into the entitlement service unchanged. New enterprise capabilities (departments, member access control) are on Scale and Enterprise. The matrix is one editable table.
- **C: everything until assigned.** Restrictions apply only after an owner or admin assigns specific locations or departments to a member.

### The questions as asked

| | Decision | Why it matters |
|---|---|---|
| A | What is a "location" now that a Business can have branches, and what does billing count? | Today billing counts Business rows. Adding branches under a Business either changes what is billed or lets businesses add branches without paying per location. |
| B | Which capabilities each plan includes | Plans are chosen by location count. Gating features (for example the Sales agent) to Growth would make them impossible to buy for any 1–2 location business, and existing customers would lose features they use today. |
| C | What a member without explicit location or department assignments can see | "Everything", as today, is backwards compatible. "Nothing until assigned" is stricter but would lock existing members out. |
