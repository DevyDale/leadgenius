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
