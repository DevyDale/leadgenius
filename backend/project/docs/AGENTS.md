# Specialised AI agents and industry templates (Milestone 5)

> One platform. One shared intelligence infrastructure (M3). One shared tool
> execution engine (M4). Several specialised agents. Several industry
> configurations. The same APIs for the website and the Flutter app.

An agent is **configuration**, not a new runtime. Each agent is:

- a registry entry (`AgentSpec`),
- plus a task profile (M3 provider routing and usage accounting),
- plus a set of tools it may be offered (M4 engine, which still enforces every rule),
- plus instructions.

No agent has its own model client, tool runner or database access.

## Modules

| File | Role |
|---|---|
| `receptionist/agents/registry.py` | `AgentSpec`, `EscalationRule`, `register()` (validates ids, audience, task, that every tool exists and fits the agent's role, and duplicates). |
| `receptionist/agents/definitions.py` | The five agents. |
| `receptionist/agents/industries.py` | Module catalogue with honest statuses, `IndustryTemplate`, the General and Restaurant templates, profile validation, planned industries. |
| `receptionist/agents/config.py` | `effective(business, agent_id)`: registry ∩ industry template ∩ business settings, cached per business. |
| `receptionist/agents/orchestrator.py` | `select()`: which customer-facing agent answers this message. Decided in code, no AI call. |
| `receptionist/agents/staff.py` | `ask()`: a team member asks a staff agent (Business Assistant, Follow-up). |
| `receptionist/agents/metrics.py` | Business summary and per-agent performance from real records. |
| `receptionist/tools/agent_tools.py` | Tools added in M5 (below). |
| `receptionist/agent_views.py` | API, mixed into `BusinessViewSet` (tenant-scoped `get_object()`). |

## The agents

| Agent | Audience | Default | Task profile | What it does |
|---|---|---|---|---|
| `receptionist` | customers | always on (cannot be turned off; pause the bot instead) | `action_answer` | The existing M1–M4 receptionist, adapted rather than reimplemented. It starts every conversation. |
| `sales` | customers | off | `sales_answer` | Takes over on purchase intent. Qualifies the customer (`record_qualification`), recommends from verified products and prices only, and saves contact details. |
| `support` | customers | off (on by recommendation for restaurants) | `support_answer` | Takes over when a problem is reported. Records the issue (`record_support_issue`), explains policies and escalates. Optional rule: complaints go straight to a person. |
| `booking` (Phase 6) | customers | off (recommended for restaurants) | `action_answer` | Restaurants only. Takes over on `reservation_request`/`reservation_change` intents, but only when it is enabled, reservations are on and an active table exists; otherwise the receptionist keeps the conversation. Books, changes and cancels through the availability engine's tools, so it can only book a time the engine offers (`docs/RESTAURANT_OPERATIONS.md` §19). |
| `follow_up` | team | on | `assistant_answer` | Finds overdue and forgotten leads, overdue follow-ups and idle deals; creates follow-ups and proposes deal conversions and stage moves (with approval). Never messages customers and never marks deals won or lost. |
| `assistant` | team | on | `assistant_answer` | The Business Assistant. Answers questions about the business from tool results only, and says so when it cannot see something. |

The Business Assistant replaces the older `daleai` "ask" endpoint. Milestone 6 removed that endpoint's canned answers and marked it deprecated (see docs/PLATFORM.md, "DaleAI ask deprecation").

## Tool permission matrix

A tool is offered to an agent only when every layer allows it. The engine re-checks at execution time, in this order (`engine.availability`):

1. The tool is available, and the context role (RECEPTIONIST or STAFF) is allowed.
2. The tool is in the agent's **effective** grant. A missing grant gives `not_permitted_for_agent`.
3. The tool is not limited to other industries. A mismatch gives `not_for_this_business`.
4. The existing receptionist and staff checks run: actions switched on, per-tool switch, membership.

The effective grant is computed as follows:

- registry `AgentSpec.tools`
- ∩ the template's `agent_tools[agent]` (when the template narrows it)
- ∩ the business's `AgentSetting.tools` (when set)

A business can only narrow the grant. `PATCH` refuses tools outside the allowed set. Agents never choose their own tools: the context is built by server code (`ExecutionContext.for_agent` / `for_staff_agent`) from the effective config.

Effective grants before any business narrowing (printed from `config.allowed_tools`):

| Agent | General template | Restaurant template |
|---|---|---|
| receptionist | create_lead, get_lead, update_lead, add_lead_note, create_follow_up_task, request_human_handoff, escalate_conversation, create_appointment_request, assign_lead | create_lead, get_lead, update_lead, add_lead_note, create_follow_up_task, request_human_handoff, escalate_conversation, **create_reservation_request** |
| sales | create_lead, get_lead, update_lead, add_lead_note, record_qualification, get_qualification_gaps, update_lead_status, assign_lead, create_follow_up_task, request_human_handoff, create_appointment_request | create_lead, get_lead, update_lead, add_lead_note, record_qualification, get_qualification_gaps, create_follow_up_task, request_human_handoff, **create_reservation_request** |
| support | get_lead, update_lead, add_lead_note, record_support_issue, create_follow_up_task, request_human_handoff, escalate_conversation | same |
| follow_up (team) | list_leads_needing_attention, list_customers_needing_follow_up, get_lead, get_interaction_history, add_lead_note, create_follow_up_task, assign_lead, notify_team_member (approval by default), list_follow_ups, list_deals, get_deal, create_deal_from_lead and move_deal_stage (approval by default), find_customers, get_customer_profile | same |
| assistant (team) | get_business_summary, get_day_summary, list_leads_needing_attention, list_conversations_needing_attention, list_customers_needing_follow_up, list_recent_requests, list_pending_approvals (owner/admin only), list_unanswered_questions, get_lead, get_interaction_history, create_follow_up_task, get_sales_summary, list_deals, get_deal, list_follow_ups, find_customers, get_customer_profile | same |

Support has no `create_lead`: it records issues on the conversation's lead.

`definitions.py` and `industries.py` are the source of truth.

**Staff agents act for the signed-in member** (`actor STAFF_AGENT`, role STAFF, membership required):

- They see only what that member may see. For example, `list_pending_approvals` returns `not_permitted` for members.
- Approval rules apply exactly as for any AI request. An assistant cannot approve its own action.

## Orchestration (`orchestrator.select`)

**Selection**

- The receptionist starts every conversation; `ChatConversation.active_agent` stays with whoever has it.
- Phase 3: the intent comes from `agents/intents.py` (labelled intents with confidence, negation, typo tolerance, short-reply context, industry patterns; optional capped model fallback, off by default). Problem labels move the conversation to `support` and buying labels to `sales` at `ROUTE_THRESHOLD` or above, only if that agent is enabled. See `docs/AGENT_INTELLIGENCE.md` §3.
- The rules are deliberately conservative. A missed hand-over leaves the receptionist answering, which is safe. False positives found in testing ("are you open late?", "is the fish served cold?") are covered by tests.
- Phase 3 support escalation policy (`agents/support_policy.py`), before any model call: safety (always), money disputes, repeated complaints, problems still open after 4 support messages. The support rule `complaints_to_human` still sends every complaint to a person. The problem is recorded first; the handover reason is `escalation:<reason>`.
- Every turn records why its agent answered (`AgentActivity.selection`).

**Limits and loop prevention**

- At most one handover per message.
- At most `MAX_HANDOVERS = 3` agent-to-agent handovers per conversation.
- Never straight back to the agent that just handed over.
- The M4 tool loop bounds (2 rounds × 3 calls) still apply.

**Context transfer**

- The receiving agent gets the same history, persona, tone and languages.
- It is told why it took over and not to greet the customer again.
- The customer never sees agent names; replies come from the business's persona.

**Recording**

- `route_and_respond` (phase 3) stores `active_agent` and `ChatMessage.agent`.
- It writes an `AgentHandover` row for agent changes and for every hand-over to a person (`to_agent='human'`, with the reason).
- Phase 3: one `AgentActivity` row per turn (intent, selection reason, outcome, tools run by the agent or by rules, customer context ids, flags, duration). Decisions only, never messages or reasoning.

**Human takeover** still stops every agent: an escalated or human-handled conversation gets no AI reply.

**Unanswered questions are not handovers** (AI reliability overhaul, 2026-12; `docs/AI_RELIABILITY_OVERHAUL.md`). When the information doesn't answer a question, or every provider fails, `chatbot._not_answered` tells the customer the question was passed to the team, captures the lead and records a knowledge gap. It does not escalate the conversation, so the agent still answers the next question. Before this change, one unknown question silenced the AI for the rest of the conversation. Only a request for a person, the support escalation policy, or an agent's explicit handoff hands over.

**Facts every agent gets** (same overhaul):
- today's and tomorrow's date and the local time (`chatbot._clock_line`);
- for restaurants, the current serving hours and menu from the restaurant's records (`chatbot._restaurant_facts`).

The receptionist can also use its lookup tools (`get_menu`, `check_table_availability`, `get_reservation_status`) without the customer using an action word (`chatbot.LOOKUP_TOOLS`).

### Truthfulness guards (in code, not left to the model)

- **Refused requests.** When `create_reservation_request` or `create_appointment_request` is refused or fails in a turn, and nothing later in that turn went through, the reply is written by `chatbot._refused_request_reply`, not by the model:
  - A fixable refusal (closed that day, outside hours, past date, too far ahead) gets the refusal plus "Would another day or time work for you?"
  - A refusal only the team can handle (group too large, no reservations) gets the refusal plus a real hand-over to the team.
  - Any other failure gets "I couldn't pass that request on just now…" plus a hand-over.

  Found in live testing: the model had told a customer a refused 30-person request was "passed along".
- **Requests are never bookings.** A reservation is stored as `details.reservation.status = REQUESTED, confirmed = false`, with the note "Table request (not confirmed)". The tool's `customer_message_hint` forbids "booked/reserved/confirmed".
- **Contact shortcut.** With AI actions on, a request that contains a phone number or a date (for example "table for 30 on 2026-12-05, phone 0772…") goes to the agent. It is no longer taken as "here are my details". A bare "John, 0772 000999" still is.

## Industry templates (`industries.py`)

An `IndustryTemplate` defines:

- the profile fields
- knowledge categories (built on Knowledge Centre kinds; some marked essential)
- recommended agents
- per-agent instructions and tool subsets
- modules
- terminology
- dashboard widgets
- customer-experience config (quick replies)
- workflows (with statuses)
- extra action words

Two templates exist: **General** and **Restaurant**. Ten others are listed as planned and shown as "Coming later".

**Module statuses are honest:**

| Status | Meaning | Modules |
|---|---|---|
| `available` | works today | inbox, leads, knowledge, agents, approvals, reports |
| `partial` | works, with gaps named in the note | menu (via the Knowledge Centre), tasks (follow-ups on leads) |
| `request_only` | requests are recorded for the team to confirm | reservations, appointments |
| `planned` | not built | orders, customers, channels |

### Restaurant

- **Profile:** description, phone, email, timezone, cuisine, service style, delivery, pickup, reservations (yes/no), largest group, reservation policy, payment methods, other policies.
- **Knowledge categories:** hours, location and menu (all essential); dishes; dietary and allergens (essential); delivery; pickup; reservations; offers; common questions.
- **The receptionist** answers menu, price, dietary, hours and delivery questions only from verified information, and never guesses an ingredient or allergen. It uses `create_reservation_request` instead of the appointment tool.
- **Phase 6** (`docs/RESTAURANT_OPERATIONS.md` §19). Once the restaurant runs reservations and orders in LeadGenius, the receptionist and sales agents also get these tools: `get_menu`, `check_table_availability`, `create_reservation`, `get_reservation_status`, `cancel_reservation`, `reschedule_reservation`, `join_waitlist` and `create_order`. Support gets the status, cancel and reschedule tools. Each tool is hidden while its restaurant switch is off (`feature_off`). The Booking Agent is a sixth, optional agent. The modules menu and reservations are now `available`, and orders is `partial`, with no online payment and no delivery.
- **Customer page (Phase 5).** Enquiries sent from a business's public page start a website conversation that the agents answer through the normal pipeline. Booking, appointment and service requests from the page are never answered by the AI: the team is notified and only a person can accept or decline them (`docs/CUSTOMER_EXPERIENCE.md` §6, §10).
- **The reservation tool** checks the following before recording anything:
  - name, phone, date, time and party size are present;
  - the business takes reservations;
  - the date is not in the past (in the business's time zone) and at most a year ahead;
  - the party is within the largest group allowed;
  - the time is within the opening hours in the HOURS entry.

  The team is notified by push.

**Saving the setup** (`PUT industry/`) validates the profile strictly: unknown keys are refused and the time zone is checked. It then writes the profile through the Knowledge Centre (`governance.save_entry`, verified, queued for indexing):

- a verified GENERAL "About {business}" entry
- the HOURS entry
- the LOCATION entry

The ids are kept in `profile._entries`, so saving again updates the same entries rather than duplicating them. The setup checklist counts the owner's own entries, never the generated About entry.

## API (all under `/api/receptionist/businesses/{id}/`)

| Method & path | Who | Notes |
|---|---|---|
| `GET agents/` | members | Agents with responsibilities, industry guidance, enabled, tools (granted / needs approval), escalation rules, `can_manage`, `actions_enabled`, `customer_context`; the sales agent adds `qualification` (profile, fields with points and questions, catalogue). |
| `PATCH agents/{agent}/` | owner/admin | `enabled`, `instructions` (≤1500 chars; cannot override the rules), `tools` (subset of allowed), `escalation` (locked rules refused). Audited as `AGENT_UPDATED`. |
| `PATCH agents/sales/` with `qualification` | owner/admin | `{fields: [...], questions: {...}}` (1–8 catalogue details) or `{}` to reset to the industry list. |
| `PUT agents/customer-context/` | owner/admin | `{customer_context: PREFERENCES|OFF}`. Audited. |
| `GET agents/performance/?days=30` | members | Per-agent metrics (below). Scoped to a restricted member's locations and departments; `ai_usage` is `null` for non-managers. |
| `GET agents/activity/` | owner/admin | Turns, recent handovers and agent actions. Filters: `agent`, `kind`, `location`, `department`, `outcome`, `days` or `date_from`/`date_to` (default 7 days). |
| `GET agents/observability/` | owner/admin | Summary: turns and outcomes per agent, intents, selection reasons, flags, tool outcomes, handovers, AI usage (estimated cost only; `verified_charges` always null). Same filters. |
| `POST agents/{agent}/ask/` | members | `{message, history}` → `{agent, reply, facts[] (with meta: period, scope, as_of, source, limitations), unverified_numbers, actions_waiting_for_approval}`. Staff agents only; 20 per minute per user; 403 when turned off; 503 when no provider answered. |
| `GET industry/` | members | Templates, planned industries, the template (fields, categories with done/count, modules, terminology, widgets, customer experience, workflows, recommended agents), profile, hours, location, setup steps. |
| `PUT industry/` | owner/admin | `industry`, `profile`, optional `hours` (`{mon: [{open, close}], sun: []}`) and `location`. 400 with `fields` on errors (nothing saved). The response adds `indexing`: `queued`, `not_queued` or `unchanged`. Audited as `PROFILE_UPDATED`. |
| `POST/PATCH businesses/` | | `industry` accepted (known templates only; changing it later needs owner/admin). |

Clients never orchestrate. Which agent answers is decided only on the server.

## Performance tracking (`metrics.py`)

Everything is computed from real rows. AI usage and cost reuse the M3 `AIUsageRecord` table: an `agent` column is set through a ContextVar (`ai_usage.agent_scope`). There is no second accounting system.

| Metric | Definition |
|---|---|
| answered | Conversations where the agent gave at least one answer (TIER1/TIER2). |
| resolved by AI | Answered, never handed to a person (no TIER3 reply, no `AgentHandover` to human), not ESCALATED, and quiet for 24 hours. **Answered ≠ resolved:** an answered conversation that later went to a person counts as answered only. |
| escalations | Handovers from the agent to a person. |
| leads captured | Leads with a name, email or phone from conversations the agent took part in. |
| tool executions | Completed, failed, awaiting approval and rejected, by `ToolExecution.agent`. |

- Replies from before agents existed carry no agent and count as the receptionist's.
- Background AI work (for example lead extraction) has no agent and is reported as unattributed.

## Data model (additive migrations only)

`0025_specialised_agents` adds:

- `Business.industry` and `.profile`
- `CapturedLead.details`, plus the action intent `REQUEST_RESERVATION`
- `ChatConversation.active_agent`, `ChatMessage.agent`, `AIUsageRecord.agent` and `ToolExecution.agent`
- `ToolExecution` actor `STAFF_AGENT`
- `LeadNote.kind` (NOTE, SUPPORT_ISSUE, QUALIFICATION)
- the `AgentSetting` and `AgentHandover` tables
- the audit actions `AGENT_UPDATED` and `PROFILE_UPDATED`

`0026_m5_database_defaults` gives the new columns database defaults (`SET DEFAULT` only, no rewrite). Processes still running older code, such as a Celery worker that was not restarted, can then keep inserting rows during a rolling deploy. Without it, those inserts failed with NOT NULL errors and AI usage records were lost (seen in development).

## Website and Flutter

- **Website** (`receptionist.html`):
  - Sidebar **AI Agents** page: cards with on/off, stats, and expandable responsibilities, instructions, actions and hand-over rules; a "Ask your team agents" chat; recent activity; the metric definitions.
  - Sidebar **Business setup** page: type of business, a profile form generated from the template, hours, location, the knowledge checklist (opens the Knowledge Centre on a new entry of the right kind), and the honest module list.
  - The New Business form asks for the type of business.
- **Flutter:** `AgentsScreen` and `BusinessSetupScreen`, opened from **Settings → AI team & business setup**, on the same endpoints. They show and edit configuration only: no orchestration or tool logic runs in the app.

## Channels (Phase 4)

The same agents answer email, WhatsApp, Instagram, Messenger and SMS through `chatbot.route_and_respond`. The only difference per channel is a style instruction from `messaging/style.py` (`Selection.channel_instructions`), which also forbids asking for card numbers, passwords or PINs and inventing links.

Agent replies on these channels are queued through the same delivery policy as staff replies. That policy covers consent, the 24-hour windows, takeover and the channel's AI switch. When the AI may not answer, the conversation goes to the team. See `docs/OMNICHANNEL.md` §8.

## Limitations (implemented vs. future)

- **Intent detection is rules first** (Phase 3, `agents/intents.py`). Phrasings the rules don't cover stay with the receptionist unless the optional model fallback (`AI_INTENT_MODEL_FALLBACK`, off by default) is switched on.
- **The Sales agent on the 20B model** sometimes hands over to a person without first calling `record_qualification`. Phase 3 adds a code safety net: details with an unmistakable form (amount with currency, "40 guests", a date) are recorded through the tool engine from the customer's own message. Details stated in free form ("we're a big family") are still lost if the model skips the tool.
- **Reservations are requests only.** There is no table inventory, availability engine or confirmation flow. Ordering, POS, kitchen display, payments, delivery fleet, inventory and marketing automation are out of scope. (WhatsApp, Instagram, Messenger, SMS and email *conversations* arrived in Phase 4; see docs/OMNICHANNEL.md.)
- **Deterministic refusal replies are in English.** Other customer-facing text follows the persona's languages.
- **Only two templates exist** (General, Restaurant). Terminology, dashboard widgets and quick replies are defined in the template, but the dashboards do not yet render template-specific widgets.
- **Groq free-tier rate limits (HTTP 429)** were hit during live tests. The M3 fallback answered (gpt-oss-120b), and once the assistant replied that it could not retrieve data. Production needs paid limits or more approved providers.
- **The legacy `daleai` ask endpoint** was deprecated in Milestone 6 and no longer answers; it is due for removal after its sunset date (docs/PLATFORM.md).
