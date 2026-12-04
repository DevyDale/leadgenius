# Agent intelligence and orchestration (LeadGenius 3.0, Phase 3 / Milestone 9)

Phase 3 extends the agent platform built in Milestones 3–5 (providers, tools, agents) and the Phase 1–2 data (customers, CRM). It does not add a second runtime. Every agent still answers through `ai_providers.run`, acts only through `tools/engine.request`, and is configured through `AgentSetting`.

## 1. Architecture audit (before implementation)

### 1.1 Existing agents and responsibilities

| Agent | Audience | Default | Task profile | Job |
|---|---|---|---|---|
| `receptionist` | customer | always on | `action_answer` | Answers from the knowledge base, captures details, requests appointments and tables, hands over |
| `sales` | customer | off | `sales_answer` | Qualifies buyers with `record_qualification` and `get_qualification_gaps` |
| `support` | customer | off | `support_answer` | Records problems with `record_support_issue` and escalates |
| `follow_up` | staff | on | `assistant_answer` | Overdue follow-ups, neglected deals, internal tasks, conversion and stage-move proposals (with approval) |
| `assistant` | staff | on | `assistant_answer` | Answers the team's questions from tool results |

Registered in code (`agents/definitions.py`). A business can narrow tools, add instructions and toggle escalation rules (`AgentSetting`). Industry templates (`agents/industries.py`, general and restaurant) can narrow tools and add instructions.

### 1.2 Tools and permissions

- **Registered tools.** 30 in total (`tools/handlers.py`, `agent_tools.py`, `crm_tools.py`). Each declares its roles (customer-facing or staff), risk, approval default, idempotency and an industry restriction.
- **Engine checks** (`engine.availability`), on every call:
  - the role;
  - the agent's grant;
  - the industry;
  - the plan capability (`TOOL_CAPABILITY`);
  - whether AI actions are switched on, for customer-facing AI;
  - membership, for staff;
  - whether the business switched the tool off.
- **Approval.** It applies to AI actors (customer-facing AI and staff agents); a person acting directly needs none. Approving re-runs the handler as the approver (`for_execution`), so permissions are checked again at execution time.
- **Customer-facing AI** is bound to its own conversation (`handlers._lead`).
- **Staff tools** use the acting person's location and department scope. This was fixed in Phase 2, but `list_recent_requests` was missed (gap G1 below).

### 1.3 Handover behaviour

`agents/orchestrator.select` runs once per customer message, with no AI call.

- Two regular expressions decide `problem` (move to support) or `purchase` (move to sales).
- At most 3 agent handovers per conversation, and never straight back to the agent that just handed over.
- Handing to a person is decided in `chatbot._answer` in these cases:
  - "talk to a human" phrases;
  - CRITICAL words;
  - a complaint rule;
  - the AI's own handoff tool or a HANDOFF reply;
  - weak knowledge.
- `AgentHandover` rows are written only when something changes, so the reason an agent was *kept* is not recorded.
- **Human takeover.** A staff reply marks the conversation ESCALATED. The AI then stops (checked before and after the model call) until staff close the conversation.

### 1.4 Customer and CRM integrations

- **Customer profiles** (Phase 1) are linked to conversations by `sync_from_lead`. It uses the conversation, then the same browser's earlier conversations. It never uses a typed email or phone, and it never merges.
- **No agent reads customer intelligence today.** Phase 1 deliberately deferred that to this phase.
- **CRM** (Phase 2): staff agents read deals, follow-ups and sales figures, and propose conversions and stage moves. Customer-facing agents only write to their own lead.

### 1.5 Reliability limitations found

1. **Intent detection** is two keyword regexes, with:
   - no negation ("I don't want to buy anything");
   - no context ("yes", "20 people" after a quote question);
   - no typo tolerance;
   - no confidence;
   - no recognition of reservation changes or cancellations.
   - `chatbot._wants_human` is a five-phrase list.
2. **Sales.** `QUALIFICATION_FIELDS` is one generic list for every industry. There is no score. `docs/AGENTS.md` already records that the 20B model sometimes hands over without calling `record_qualification`, and nothing in code compensates.
3. **Support.**
   - Escalation depends on the model calling a tool, or on the complaints rule.
   - Safety and money problems are not recognised in code.
   - A recorded issue has no status, escalation reason or link to the follow-up created for it.
4. **Follow-up agent.**
   - Has no customer-level view and no consent awareness.
   - `create_follow_up_task` from a staff agent has no de-duplication: asking twice creates two identical tasks (gap G2).
5. **Business Assistant.**
   - Its figures are grounded only by instructions; there is no check of the reply.
   - Tool results carry no period, filters or freshness.
   - There are no tools for:
     - conversations needing management attention;
     - customers without a follow-up;
     - a specific past day ("yesterday").
6. **Orchestration.** No per-turn record exists of the intent, why an agent was chosen, or what happened.

### 1.6 Monitoring that exists

| Feature | Where | Gap |
|---|---|---|
| Agent performance (conversations, answered, resolved, escalations, leads, tool success, AI usage per agent) | `agents/metrics.agent_performance`, `GET agents/performance/` | Visible to **every member**, business-wide, ignoring location and department scope (gap G3) |
| Activity: handovers plus agent tool calls | `GET agents/activity/` (managers) | No intent, selection reason, outcome or duration; no filters beyond agent |
| Tool executions and approvals | `GET tool-executions/`, `tool-approvals/` | Fine; reused |
| AI usage (provider, model, task, tokens, cost status) | `AIUsageRecord`, `GET ai/usage/` | Fine; reused. Cost is shown only when the registry has pricing (`cost_status`) |

### 1.7 Missing functionality (what this phase adds)

- Customer context for agents, with trust levels, consent, location, scope and controls.
- A structured intent classifier.
- Industry qualification profiles, a transparent score, and a code safety net for stated details.
- Support escalation policy and support history.
- Customer-level follow-up recommendations that respect consent and avoid duplicates.
- Assistant reporting tools with metadata, and a check of numbers in replies.
- A per-turn activity record with decision reasons, plus an observability API and UI with filters.
- Fixes for G1–G3.

### 1.8 Implementation sequence

1. Audit (this section).
2. Customer context.
3. Intents.
4. Sales.
5. Support.
6. Follow-up.
7. Assistant.
8. Orchestration and activity record.
9. Observability.
10. New-agent evaluation.
11. Website.
12. Flutter.
13. Security review.
14. Regression.
15. Docs.

Each step is committed separately with its tests.
