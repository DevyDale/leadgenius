# AI tool execution (Milestone 4)

> AI proposes. Django validates. Permissions authorise. The execution engine
> executes. Humans approve when required. The audit system records.

All tool execution goes through one engine owned by Django:
`receptionist/tools/engine.py`. Neither the website nor the Flutter app runs
tools. They only change settings and record human decisions, through the
endpoints below.

## Modules

| File | Role |
|---|---|
| `receptionist/tools/registry.py` | `ToolSpec` and `register()`. Strict argument validation (`validate_arguments`). OpenAI-format definitions (`additionalProperties: false`). |
| `receptionist/tools/handlers.py` | The 12 tool implementations and their registrations. They only touch real models. |
| `receptionist/tools/context.py` | `ExecutionContext`: the trusted identity (business, conversation, role, actor, user), built only by server code. |
| `receptionist/tools/engine.py` | `request()`, `approve()`, `reject()`. Availability, approval policy, idempotency, the run with rollback and timeout, redaction, records. |
| `receptionist/tools/agent.py` | The bounded AI → tool → AI loop the receptionist uses. |
| `receptionist/tool_views.py` | Business-scoped management API, mixed into `BusinessViewSet`. |
| `receptionist/tasks.py` | `notify_tool_approval` and `send_team_notification`: push notifications sent through Celery. |

### Models (migration `0024_ai_tool_execution`, additive only)

| Model | What it holds |
|---|---|
| `Business.ai_actions_enabled` | Master switch. Default `False`, so existing businesses behave exactly as before. |
| `ToolSetting` | Per business and tool: `enabled`, and `approval` = `DEFAULT`, `ALWAYS` or `AUTO`. |
| `ToolExecution` | The audit record of every request, including refused and invalid ones. Fields: tool, redacted arguments, risk, actor, requester, provider and model, AI request id, status, decision, result, error, idempotency key, attempts and timings. `(business, idempotency_key)` is unique. |
| `LeadNote` | Internal notes on a `CapturedLead`. A note created by an action links to its execution. |

## Execution flow

1. **Retrieve.** The chatbot retrieves knowledge as before (`answer_question`).
2. **Offer.** If the business turned actions on and this is a live conversation (never the sandbox), the agent offers the tools this context may use. The task is `action_answer`, which `ai_policy` only routes to models whose registry entry has `tool_calling=True`. Other models never receive tool definitions.
3. **Validate.** For each tool call, `engine.request()` does the following:
   - Unknown tool: recorded as FAILED `unknown_tool`.
   - Not available (role, master switch, tool disabled, wrong business, no conversation): FAILED with the reason.
   - Arguments: checked strictly for type, enum, format, length and range. Unknown fields are refused, so a model cannot pass `business_id` or `tenant_id`.
4. **Trusted context.** Business, tenant and conversation come from the `ExecutionContext`, never from arguments. The receptionist may only act on its own conversation and that conversation's lead (`out_of_scope` otherwise), and it sees contact fields only.
5. **Approval.** If approval is required, the execution is stored as `AWAITING_APPROVAL`, owners and admins get a push notification, and the model is told nothing happened yet.
6. **Execute.** Otherwise the engine runs the handler:
   - The execution row is locked and runs only if it is REQUESTED or APPROVED.
   - The handler runs in a savepoint. On Postgres a `statement_timeout` applies, plus an elapsed-time check against the tool's `timeout_seconds`.
   - On failure or timeout, every database change is rolled back and the execution is FAILED.
   - A transient database error is retried once.
7. **Record.** Results and errors are redacted, then saved.
8. **Return.** The model receives a structured outcome (`ok`, `status`, `summary`, `data`, `error`), never a simulated success.
9. **Reply.** The loop allows at most 3 calls per round and 2 rounds. The last round sends `tool_choice: none`, so the reply always ends in text.
10. **Fallback.** If the AI fails or hands off, the existing safe replies are used. If the customer's details were already saved, the reply thanks them instead of asking again.

## Tools

| Tool | Risk | Approval by default | What it really does |
|---|---|---|---|
| `create_lead` | LOW | no | Fills empty contact fields on this conversation's `CapturedLead`. It never overwrites; changes go through `update_lead`. |
| `get_lead` | LOW | no | Reads the lead. The receptionist sees contact fields only. |
| `update_lead` | LOW | no | Corrects contact fields. |
| `update_lead_status` | MEDIUM | yes | Moves the pipeline stage, with an optional reason note. |
| `assign_lead` | MEDIUM | yes | Assigns to an active member of the same tenant. The match must be exact and unique. |
| `add_lead_note` | LOW | no | Adds a `LeadNote` (internal only). |
| `get_interaction_history` | LOW | n/a | Staff role only, never offered to the receptionist. |
| `request_human_handoff` | LOW | no | Escalates the conversation and sends a priority push to the team. Once per conversation. |
| `escalate_conversation` | LOW | no | Escalates with HIGH or CRITICAL urgency. Once per conversation. |
| `create_follow_up_task` | LOW | no | Creates a `FollowUp` (source AI) on the lead and sets `recommended_action`. Since Phase 2 the lead's `follow_up_at` is a mirror of its earliest open follow-up (`docs/CRM.md`). |
| `notify_team_member` | MEDIUM | yes | Queues a push notification to that member's devices. Fails `no_devices` if they have none. |
| `create_appointment_request` | MEDIUM | yes | Records the request on the lead and adds a "not confirmed" note. `confirmed` is always `false`. **It is not a booking**: LeadGenius has no calendar or availability. Since Phase 5 it also records a `CustomerRequest` (source AI, status REQUESTED, one open request per lead) that staff accept or decline; `create_reservation_request` does the same (`docs/CUSTOMER_EXPERIENCE.md` §10). |

Phase 2 adds the CRM tools in `tools/crm_tools.py` (`docs/CRM.md` §10): `get_sales_summary`, `list_deals`, `get_deal` and `list_follow_ups` (staff, LOW, read-only); `get_qualification_gaps` (LOW); `create_deal_from_lead` and `move_deal_stage` (staff, MEDIUM, approval by default). None can mark a deal won or lost. Since Phase 2, staff tools apply the acting person's location and department scope.

Phase 3 (`docs/AGENT_INTELLIGENCE.md`) adds and extends tools. All of them still run through the engine above.
- **New:** `get_day_summary` and `list_conversations_needing_attention` (staff, LOW, read-only, scoped; business time zone) and `list_customers_needing_follow_up` (staff, LOW, read-only; capability `customer_management`; shows whether service or marketing contact is allowed).
- **`record_qualification`:** stores a transparent `qualification_score`. A call made by the code safety net (model `rules`) only fills gaps and is marked as coming from rules.
- **`record_support_issue`:** stores status, the escalation reason, the conversation, customer, department and location, and who recorded it. It does not duplicate an open issue. It has a new `SAFETY` category.
- **`create_follow_up_task`:** returns `already_existed` when the lead has an open follow-up with the same title. It accepts a `deal_id` for staff only, and that deal must be in scope and belong to the lead or its customer.
- **Staff reports:** `meta` gives the period, scope, as-of time, source and limitations.

No HIGH-risk tool is registered. `register()` refuses a HIGH-risk tool that
could run without approval, and the API refuses `AUTO` approval for one.

Phase 6 (`docs/RESTAURANT_OPERATIONS.md` §19) adds the restaurant tools in `tools/restaurant_tools.py`. They are restaurant-only and LOW risk, because every rule is enforced by the restaurant services rather than by the model:

- `get_menu`, `check_table_availability`, `create_reservation`, `get_reservation_status`, `cancel_reservation`, `reschedule_reservation`, `join_waitlist` and `create_order`.
- A reservation is created only for a slot the availability engine offers, so it is PENDING or CONFIRMED according to the restaurant's mode.
- Status, cancel and reschedule work only on a reservation from this conversation or this customer.
- `create_order` takes takeaway or collection orders, priced by the server and left SUBMITTED until staff accept them.
- `RESTAURANT_SWITCHES` in `engine.py` hides a tool (`feature_off`) while reservations, the waitlist or online orders are switched off.
- No tool records payments, refunds, discounts or table choices.

### Deferred, and why

| Tool | Why it is deferred |
|---|---|
| Confirmed appointment booking (non-restaurant) | There is no calendar integration for appointments, so claiming a booking would be false. Restaurants have real table bookings since Phase 6 |
| Sending email or SMS to customers | There is no verified outbound channel for receptionist leads yet. That is Milestone 8. |
| Tools on the outbound `lead.Lead` (tenant-level) | That model is not business-scoped. It needs its own permission model first. |
| Refunds, payments, arbitrary queries, code or HTTP | Out of scope, and never allowed. |

### Reliability changes (2026-12, `docs/AI_RELIABILITY_OVERHAUL.md`)

- **Tool results are never thrown away.** If the model call after a tool fails on every tool-capable model, `tools/agent._without_tool_turns` folds the tool calls and results into the system message as plain facts, and the `knowledge_answer` chain writes the reply from them. Actions marked "not done" are stated as not done.
- **`get_menu` and descriptive words.** A search word that matches no item name, description or category ("fish", "vegetarian") returns the full menu (up to 40 items), marked `matched_by_name: false`, so the model decides from the real items, dietary labels and allergens. An empty menu says so.
- **Gemini runs tool calls.** `gemini-2.5-flash` is registered as tool-calling (verified live) and is in the customer chain after Groq, so action turns survive a Groq rate limit. Gemini 2.5 calls run with thinking off (`reasoning_effort: none`).
- **Timing.** `tools/engine.request` time is recorded per turn as `tools_ms` (`receptionist/timing.py`, `AgentActivity.stages`).

### Communication capabilities

- Results of contact tools in customer conversations include `contact_options`: the only channels the team can follow up by, and why the others are unavailable.
- `create_follow_up_task` takes an optional `channel`. The customer-facing AI is refused (`channel_unavailable`) for a channel this customer cannot be reached on, including every `PHONE_CALL`.
- A queued result carries a `delivery_note` saying it has not reached anyone.

See COMMUNICATION_CAPABILITIES.md.

## Approval workflow

- Who decides: only the business owner or an admin (`roles.can_manage_ai`). Members, other tenants and the AI itself cannot. A decision always needs an authenticated person.
- A decision locks the row. A second decision returns 409 `already_decided`.
- Approving revalidates before running: the tool must still be registered, available and enabled; the arguments must still be valid; the conversation must still exist; and the handler re-checks current data. If anything fails, the execution is FAILED with the reason, and the person sees it.
- Requests older than 7 days expire: they become CANCELLED with the code `expired`.
- An approved action runs with the approver as the acting user, but keeps the original requester's role.

## Idempotency

The key is `sha256(business | conversation | tool | canonical arguments)`, or just `business | conversation | tool` for once-per-conversation tools. Lookups (`get_lead`, `get_interaction_history`) are never deduplicated. Identical requests, including two racing each other, hit the unique constraint, and the first execution is returned with `repeated_request: true`. A finished execution never runs again.

## API

All endpoints sit under `/api/receptionist/businesses/{id}/` and need token authentication. They are scoped to businesses the user belongs to; any other business returns 404.

| Method | Path | Who | Body or response |
|---|---|---|---|
| GET | `tools/` | members | `{actions_enabled, can_manage, pending_approvals, tools:[{id, name, description, category, risk, for_receptionist, enabled, approval, requires_approval, default_requires_approval, available, parameters, output, timeout_seconds}]}` |
| PUT | `tools/` | owner/admin | `{"actions_enabled": bool}`. Audited as `ACTIONS_ENABLED` or `ACTIONS_DISABLED`. |
| PATCH | `tools/{tool_id}/` | owner/admin | `{"enabled": bool, "approval": "DEFAULT"\|"ALWAYS"\|"AUTO"}`. Audited as `TOOL_UPDATED`. `AUTO` is refused for HIGH risk. |
| GET | `tool-approvals/` | owner/admin | Pending executions, oldest first. |
| GET | `tool-executions/?status=&tool=` | owner/admin | Latest 100 executions. |
| GET | `tool-executions/{uuid}/` | owner/admin | One execution. |
| POST | `tool-executions/{uuid}/approve/` | owner/admin | `{"note": "…"}` (500 characters max). Returns the execution after it runs. 409 if already decided or expired. |
| POST | `tool-executions/{uuid}/reject/` | owner/admin | `{"note": "…"}` |

There is deliberately **no endpoint that runs a tool**. `ai_actions_enabled`
is not writable through `PATCH businesses/{id}/`.

`GET businesses/{id}/leads/` now includes `internal_notes`, which is read-only.

## Security notes

- Arguments are strict, with no extra keys. The tenant, business and conversation always come from the server context.
- Credential-like keys (password, token, api_key, secret, card, cvv, pin) are replaced with `[redacted]` before storing, and card-like digit runs are masked. Internal exception text never reaches the model or the user; they see "The action could not be completed."
- The model is told to treat results as facts, never to claim success for pending or failed actions, and never to call an appointment request a booking. The code enforces this independently: the customer reply after a handoff is the fixed handoff text.
- Turning actions off, or turning a tool off, takes effect on the next message. Pending approvals for a disabled tool fail on approval.

- On other channels (Phase 4), a tool result still never goes to the customer directly. The agent's reply is queued through `messaging/outbound.py`, and the delivery policy can refuse it. A refused AI reply is CANCELLED with the reason and the conversation goes to the team.

## Limits and settings

| Setting | Value |
|---|---|
| Tool rounds per reply (`MAX_TOOL_ROUNDS`) | 2 |
| Calls per round (`MAX_TOOL_CALLS_PER_ROUND`) | 3 |
| Per-tool timeout | 5 s default |
| `action_answer` deadline | 20 s, with no same-model retry |
| Approval expiry | 7 days |

## Verified

- **Live, 2026-12-03.** Groq `openai/gpt-oss-20b` called `create_lead` and `create_appointment_request` with the customer's exact words. Its reply said the team would confirm, not that the appointment was booked.
- **Bug fixed during the live test.** Tool-only replies omit `content`; the client now handles that.
- **Not verified live.** Tool calling on any other provider. Cerebras, SambaNova and Gemini are not flagged as tool-capable, so they never receive tools.
