# CRM and sales management (LeadGenius 3.0, Phase 2 / Milestone 8)

This document starts with the architecture audit that came before any code (section 1), then describes the design as built (sections 2 onwards).

## 1. Architecture audit (before implementation)

### 1.1 What exists

| Area | Today |
|---|---|
| Leads | `receptionist.CapturedLead`: one per chat conversation. It has a fixed `status` (NEW, CONTACTED, QUALIFIED, BOOKED, WON, LOST), `assigned_to`, `estimated_value` (a decimal), `follow_up_at`, `recommended_action`, `details.qualification`, a location and department, and `customer` (from Phase 1). `lead.Lead` is a separate outbound-prospecting model, and it stays separate. |
| Lead UI | Website: the `pipeline` page is a table with the six fixed statuses (`pipelineColumns`) and a PATCH on `leads/{id}`. Flutter: `leads_screen.dart` and `pipeline_snapshot.dart`. |
| Customers | Phase 1: `Customer`, its contacts, memory, consent, notes and events, the identity service (`sync_from_lead`, `resolve`) and the timeline. |
| Follow-ups | Only the single `CapturedLead.follow_up_at` field and `recommended_action`. They are set by the `create_follow_up_task` tool, by appointment and reservation requests, and from the UI. There is no history, no completion, no assignee apart from the lead's own, and no alerts. The overdue count shows on the dashboard widget and in agent metrics. |
| Notifications | Web Push through LeadPulse (`push.dispatch_push`). Celery tasks: `send_team_notification`, `send_priority_push_notification` and `notify_tool_approval`. Recipient filtering: `access.allowed_recipients` and `can_receive` (M6.1). There is no in-app notification store and no mobile push (Firebase was removed; see the roadmap's owner decisions). |
| Scheduling | `django_celery_beat` is installed and the `beat` container runs, but **no periodic schedule is defined**. Campaign processing is triggered from the web. |
| AI | Tool registry with `ToolSpec`, an engine with approval, idempotency and audit, and `ExecutionContext`. Agents: receptionist, sales, support, follow_up and assistant. Insight tools: `get_business_summary`, `list_leads_needing_attention` and others. |
| Platform | Capability registry, entitlements (plan matrix), navigation, dashboard widget registry, `access.Scope` (`records_q` works on any model with `business_location` and `department` fields), and the `PlatformActions` mixin pattern. |

### 1.2 Reused, extended, missing

| Item | Status |
|---|---|
| **Reused as is:** `CapturedLead` (stays *the* lead record), `Customer` and identity resolution, `Scope.records_q` and `can_see`, entitlements, navigation, dashboard widgets, the tool registry and engine, agent specs, `allowed_recipients`, `push.dispatch_push`, `roles.CURATOR_ROLES` | Reuse |
| `create_follow_up_task`, the lead PATCH of `follow_up_at`, the overdue widget, agent metrics | **Extend**: they now write `FollowUp` records. `CapturedLead.follow_up_at` remains as a mirror of the lead's next open follow-up, so existing screens and agents keep working. |
| Customer timeline and profile | **Extend** with deals and follow-ups |
| Industry templates | **Extend** with sales-pipeline templates (`crm/templates.py`). Stage names live in data, never in code paths. |
| Pipelines, stages, deals, deal activity, lost reasons, follow-up records, alert records, sales reports, lead-to-deal conversion | **Missing**: built in Phase 2 |

### 1.3 Duplication risks and how they are avoided

- **Deal vs lead vs customer.** A deal is one commercial opportunity. It references a `Customer` and optionally the `CapturedLead` it came from, and never copies their contact data. A lead can be converted at most once (a unique constraint on `Deal.lead`).
- **Lead status vs deal stage.** `CapturedLead.status` stays the enquiry's own status, unchanged. Configurable stages apply to deals. Conversion does not silently rewrite the lead.
- **Follow-up systems.** Only one exists: `FollowUp`. The old lead field is kept in sync from it, and existing values are backfilled into it.

### 1.4 Permission implications

- Deals and follow-ups carry `business_location` and `department`, so `Scope.records_q` and `can_see` apply unchanged.
- Owners and admins configure pipelines, stages and lost reasons, delete deals, and reopen closed deals.
- Any member can work deals and follow-ups within their scope.
- An assignee must be an active member who may see the record.
- **Security gaps found in existing code:**
  - The staff-facing AI tools `get_lead`, `list_leads_needing_attention` and `get_business_summary` did not apply the acting user's location or department scope (`_lead` without a conversation filtered by business only).
  - The `customers` industry module was still marked *planned*.

  Both are fixed in this phase.

### 1.5 Migrations

The migrations only add tables and nullable columns:

- **New tables:** `Pipeline`, `PipelineStage`, `LostReason`, `Deal`, `DealContact`, `DealActivity`, `FollowUp`, `CrmAlert` and `CrmSettings`.
- **Columns:** none are dropped. `CapturedLead.follow_up_at` stays.

A data step (`backfill_follow_ups`) creates `FollowUp` rows from existing `follow_up_at` values. It is idempotent and can be reversed with `--undo`.

### 1.6 Implementation sequence (as followed)

1. Models and migration.
2. Pipeline service and templates.
3. Deals.
4. Conversion.
5. Lost reasons.
6. Follow-ups and the lead mirror.
7. Alerts (Celery beat).
8. Timelines.
9. Reports.
10. API.
11. Website.
12. Flutter.
13. AI tools and agents, plus the scope fix.
14. Security tests.
15. Regression.
16. Docs.

## 2. Data model (as built)

All tables are in `receptionist` and scoped to a business. Migrations: `0030_m8_crm` (tables), `0031_m8_backfill_follow_ups` (data), `0032_m8_restrict_deal_refs` (deletion rules).

| Model | Purpose | Notes |
|---|---|---|
| `Pipeline` | A named sequence of stages | `status` ACTIVE/ARCHIVED; at most one `is_default` per business (constraint) |
| `PipelineStage` | One step | `category` OPEN/WON/LOST; optional `probability` 0–100; stages in use are deactivated, never deleted |
| `LostReason` | Why deals are lost | Configurable per business; `requires_note` (the default "Other" needs one) |
| `Deal` | An opportunity | Links to `Customer` (SET_NULL), `CapturedLead` (unique: a lead converts once), location, department, assignee. `estimated_value`/`won_value` are `Decimal(14,2)` with a 3-letter currency. `version` for optimistic locking. A LOST deal must have a reason (check constraint) |
| `DealContact` | Extra customers on a deal | Unique per deal + customer |
| `DealActivity` | The deal's history | Created, converted, stage/pipeline changes, assignment, value and close-date changes, won, lost, reopened, notes, proposals, follow-ups |
| `FollowUp` | **The** task system | Optional links to customer, lead and deal; kind, priority, due/remind times, assignee, completion notes; source STAFF/AI/LEGACY |
| `CrmSettings` | Per business | Currency, overdue alerts on/off, escalation after N hours, daily summary and its hour |
| `CrmAlert` | One alert to one person | Unique per (follow-up, person, kind, due time) and per (business, person, kind, period), which makes sending idempotent |

**Deletion rules.** A deal's `pipeline`, `stage` and `lost_reason` use `RESTRICT`. A stage, pipeline or reason that deals use cannot be deleted on its own, but deleting a whole business (or tenant) still cascades. `PROTECT` blocked that, which `0032` fixed.

**The lead's follow-up date.** `CapturedLead.follow_up_at` is kept as a mirror of the lead's earliest open `FollowUp`. Writes go through `followups.set_lead_follow_up`, so the old lead editor, the AI tools and the new queue all agree.

## 3. Pipelines and stages

- **Defaults on first use.** `crm/pipelines.ensure_defaults` creates a default pipeline from the business's industry template, plus the default lost reasons, the first time Sales is opened. It locks the business row, so two first requests cannot both create defaults.
- **Templates** (`crm/templates.py`): general, restaurant, real estate, professional services, retail. A manager can pick a template when adding a pipeline, or edit the stages freely afterwards.
- **Stage rules:**
  - A pipeline needs at least one active stage of each category: OPEN, WON and LOST.
  - Names must be unique within the pipeline.
  - Probabilities are whole numbers from 0 to 100.
  - Removing a stage that open deals use is refused (`stage_in_use`, 409).
  - Removing a stage that only closed deals use deactivates it.
- **More than one active pipeline** needs the `multiple_pipelines` capability.
- **Who can change what.** Owners and admins configure pipelines, stages, lost reasons and alert settings. Members can only read them.

## 4. Deals

- **Moving a deal** (`deals.move_stage`) only goes to an OPEN stage of the same pipeline.
  - The client sends the stage it saw the deal at (`from_stage`). If someone else moved the deal first, the request is refused as `stale` (409), so concurrent moves never silently overwrite each other.
  - The deal row is locked without joins (see `ConcurrentStageMoveTests`, which runs on Postgres).
  - Dropping a deal on a WON or LOST stage is refused with `use_close_action`: closing needs the win or lose action.
- **Win** records `won_value`. It defaults to the estimate and is labelled everywhere as "recorded by your team, not a verified payment".
- **Lose** needs an active lost reason, and a note when the reason requires one (`reason_required`, `note_required`). The stage the deal was at is kept (`closed_from_stage`).
- **Reopen** is for managers only. The deal goes back to the stage it was closed from, if that stage is still active and in progress; otherwise it goes to the pipeline's first stage. A manager can also name the stage.
- **Editing.** Saves carry `version`; a mismatch returns `stale` (409).
  - Once a deal is closed, only the title, description, owner, source and priority can change. Estimates are frozen.
- **Delete** is for managers only. It records a `DEAL_DELETED` event on the customer's timeline.
- **Customers.** Merging customers moves their deals and follow-ups to the surviving profile (`identity._MOVABLE`).
  - Export includes them.
  - Erasure blanks deal titles ("Deal {id}"), descriptions, lost notes, activity details and follow-up texts. The figures are kept for reporting.

## 5. Lead → deal conversion

`deals.convert_lead` runs in one transaction:

1. Lock the lead.
2. If a deal already exists for it, refuse with `already_converted` (409) and return `deal_id`. The one-deal-per-lead constraint backs this at the database level.
3. Resolve the customer:
   - through `identity.resolve` when the lead has contact details;
   - otherwise through `sync_from_lead`.
4. Create the deal in the default pipeline's first stage, with the lead's location, department, assignee and estimate.
5. Move the lead's open follow-ups onto the deal.
6. Add a `LeadNote`.

The lead's status and its conversation are not changed. On the website and in the app, "Turn into a deal" opens the new deal, or the existing one if the lead was already converted.

## 6. Follow-ups

- **Queue** (`followups.queue`):
  - Views: `overdue`, `today` (business-local day), `upcoming`, `completed`, `open` (the default), `all`.
  - `assigned` can be `me`, `unassigned`, `my_departments` or a user id.
  - Filters: priority, customer, lead, deal, location, department, due range (`due_from`, `due_to`).
  - Counts: overdue, today, upcoming, mine and unassigned.
  - Everything is filtered by the viewer's scope.
- **Completion** records notes, who and when. It can schedule the next follow-up with the same links in the same request. **Completing a follow-up never changes a deal's stage or wins it.**
- **Cancel** keeps the row, for history.
- **AI** follow-ups (`create_follow_up_task`, appointment and reservation requests, support issues) create `FollowUp` rows with source AI. There is no second task list.
- **Legacy dates.** Migration `0031` (and `manage.py backfill_follow_ups [--business N] [--dry-run] [--undo]`) creates LEGACY follow-ups from existing `follow_up_at` values. Undo removes only untouched open LEGACY rows.

## 7. Alerts

Two Celery Beat tasks, in `CELERY_BEAT_SCHEDULE`:

| Task | Every | Does |
|---|---|---|
| `crm_follow_up_alerts` | 5 min | Reminders when `remind_at` has passed (within 1 day). OVERDUE alerts when `due_at` has passed (within 7 days), if the business's overdue alerts are on. ESCALATION when a follow-up is overdue by more than the business's `escalate_after_hours` (if set) |
| `crm_daily_summaries` | 1 h | At the business-local hour chosen in settings (off by default), one summary per person of their overdue and due-today follow-ups, counted within their own scope |

- **Recipients.** Alerts go to the assignee, or to owners and admins when there is no assignee. Escalations go to owners, admins and the managers of the follow-up's department. Every recipient is filtered by `access.allowed_recipients`, so nobody is alerted about a record they cannot see.
- **No duplicates.** The unique constraints on `CrmAlert` make each alert idempotent: a second scan creates nothing. Delivery uses `skip_locked` and marks each alert pushed once.
- **Channels.**
  - Every alert is stored and shown in the app (website Follow-ups page, Flutter alerts screen).
  - It is also pushed through the existing Web Push dispatcher to the person's registered browsers (`devices_delivered`).
  - The Flutter app has no native push (an owner decision; see roadmap §5).
  - No email or SMS is sent.
- **Verified on the dev stack.** Beat dispatches both tasks and the worker runs them. On a fixture, one overdue follow-up produced exactly one alert. A second run produced none. A member who wasn't assigned saw nothing.

## 8. Sales report (`GET reports/sales/`)

- **Parameters:** `start`, `end` (business-local dates; default the last 30 days), `location`, `department`, `employee`, `pipeline`.
- **Scope.** Every figure is computed only from records the viewer can see.

| Figure | Definition |
|---|---|
| New leads | Leads created in the period with a name, email or phone |
| Qualified | Of those, leads marked Qualified/Booked/Won or converted to a deal |
| Lead to deal rate | Converted ÷ new |
| Win rate | Won ÷ (won + lost), for deals closed in the period |
| Average sales cycle | Days from creation to won, for deals won in the period |
| **Estimated pipeline** | Sum of open deals' estimates, **per currency**. An estimate |
| **Weighted pipeline** | Each open deal's estimate × its probability (deal's own, else stage's). Deals without a probability are left out and counted |
| **Won value** | Amounts recorded when deals were marked won in the period. Not payments |
| **Verified revenue** | Always `available: false`, with the reason. It needs a payment or POS integration, which does not exist |
| Lost reasons | Count per reason, for deals lost in the period |
| Follow-ups | Due in the period (up to now), completed, completion rate, completed on time, overdue now, open and overdue per assignee |
| By location | New and qualified leads per location |

Currencies are never converted or added together. Money is `Decimal` on the server and a decimal string in JSON. Neither client does arithmetic on it in floating point.

## 9. API (all under `/api/receptionist/businesses/{id}/`)

| Method and path | Who | Capability |
|---|---|---|
| `GET crm/overview/` | members | `deal_management` |
| `POST crm/pipelines/`, `PATCH crm/pipelines/{p}/`, `PUT crm/pipelines/{p}/stages/`, `PUT crm/lost-reasons/`, `PATCH crm/settings/` | owners and admins | `deal_management` (a second active pipeline also needs `multiple_pipelines`) |
| `GET deals/` (`view=board` up to 500, otherwise paged; `q`, `status`, `stage`, `customer`, `location`, `department`, `lead`, `assigned`, `pipeline`), `POST deals/` | members | `deal_management` |
| `GET` and `PATCH deals/{d}/`, `DELETE deals/{d}/` (managers) | members | `deal_management` |
| `POST deals/{d}/move/`, `win/`, `lose/`, `reopen/` (managers), `notes/`, `contacts/` | members | `deal_management` |
| `POST leads/{l}/convert/` | members | `deal_management` |
| `GET` and `POST follow-ups/`, `GET` and `PATCH follow-ups/{f}/`, `POST follow-ups/{f}/complete/`, `cancel/` | members | `follow_ups` |
| `GET` and `POST crm/alerts/` (your own alerts; mark read) | members | `follow_ups` |
| `GET reports/sales/` | members | `sales_reports` |

- **Error format.** Errors are `{error, code, fields?}`. Codes include `stale`, `already_converted` (with `deal_id`), `use_close_action`, `stage_in_use`, `reason_required` and `note_required`.
- **Hidden records.** A record outside the viewer's scope returns 404, never 403, so its existence is not revealed.

## 10. AI

The new tools go through the tools engine (`tools/crm_tools.py`). They take the scope from the trusted `ExecutionContext` and never from tool arguments.

| Tool | Roles | Risk |
|---|---|---|
| `get_sales_summary`, `list_deals`, `get_deal`, `list_follow_ups` | staff | low, read-only |
| `get_qualification_gaps` | customer-facing (the chat's own lead) and staff | low |
| `create_deal_from_lead`, `move_deal_stage` | staff | medium, **approval required by default** |

- **No tool can mark a deal won or lost.**
- **Agents:**
  - The Follow-up agent can list follow-ups and deals and propose conversions and stage moves.
  - The Assistant can read sales figures and is told to say "estimate" and "won value", never "revenue".
  - The Sales agent gets `get_qualification_gaps`.
- **No customer data.** No CRM tool returns customer memory, consent evidence or internal notes.
- **Security fix in this phase.** The older staff tools (`get_lead`, `list_leads_needing_attention`, `get_business_summary`) now apply the acting person's location and department scope.

## 11. Clients

- **Website** (`receptionist.html`):
  - **Sales** has four tabs: board (drag and drop; dropping on Won or Lost opens the close form), list, reports and set up (managers).
  - The deal window: stage, win, lose, reopen, details with a version check, follow-ups, notes and proposals, activity.
  - **Follow-ups** page: views, filters, complete with the next one, reschedule, cancel, alerts.
  - Leads have "Turn into a deal". Customer profiles list their deals.
  - Checked at 1280, 820, 390 and 320 px.
- **Flutter:**
  - Sales tile: deals by stage, deal window, sales report.
  - Follow-ups tile: queue, complete, reschedule, cancel, in-app alerts.
  - "Turn into a deal" on the lead sheet, and Deals on customer profiles.
  - Desk tasks stay on the website: pipeline, stage and lost-reason setup, deleting deals, and linking customers or contacts to a new deal.

## 12. Deployment

1. `python manage.py migrate` applies 0030–0032. 0031 backfills follow-ups. It is idempotent, and its reverse removes only untouched LEGACY rows.
2. Restart web, worker **and beat**, so the two new schedules are picked up.
3. Optional: `python manage.py backfill_follow_ups --dry-run` to see what a re-run would create.
4. No new environment variables, services or paid integrations.

## 13. Capability status and known limitations

| Capability | Status |
|---|---|
| Pipelines, stages, templates, lost reasons | Fully implemented |
| Deals, lifecycle, history, optimistic locking | Fully implemented |
| Lead → deal conversion (once per lead) | Fully implemented |
| Follow-up queue, completion with the next one, the lead mirror, AI follow-ups | Fully implemented |
| Overdue, reminder, escalation and daily-summary alerts | Fully implemented in the app and in browsers (Web Push). Native mobile push is not built (owner decision) |
| Sales report: estimated, weighted and won values | Fully implemented |
| Verified revenue | Awaiting external integration (payments or POS) |
| Sales forecasting | Planned (`sales_forecasting` capability is `planned`) |
| Flutter CRM | Partially implemented: working deals and follow-ups; setup and deletion on the website |

**Known limitations:**

- Currencies are reported separately, with no conversion.
- The board shows up to 500 deals per pipeline; the list view pages through all of them.
- A lead's status is not tied to its deal's stage.
- Outbound `lead.Lead` records are not part of the CRM.
- Alerts older than the reminder window (1 day) or the overdue window (7 days) are not sent, so old backlog does not flood people.
