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

## 2. Customer context for agents (as built)

Code: `customers/ai_context.py`. Setting: `Business.ai_customer_context`, `PREFERENCES` (default) or `OFF`, changed by owners and admins with `PUT agents/customer-context/`. Each change is audited as `AGENT_UPDATED`.

**Customer-facing agents** (`customer_facing(conversation)`):

- **Recognition.** Only through the conversation's own profile (`linked`) or an earlier conversation from the same browser in the same business (`same_browser`). A typed email or phone number is never used, because anyone can type one. Merged profiles resolve to the survivor. Erased or other-business profiles are never used. Nothing is merged automatically.
- **What is used.**
  - The customer's own stated facts, labelled *said in chat* or *stated*.
  - Staff-confirmed facts, labelled *confirmed*.
  - At most 8 facts, plus up to 3 earlier enquiries (what, when, and whether still awaiting confirmation).
  - Inferred facts are used only after a person has verified them.
- **Never used:** contact details, internal notes, consent evidence, deal values or staff names.
- **Location.** Location-specific facts are used only in a conversation at that location.
- **Consent.** Without marketing consent, the prompt says not to suggest offers.
- **Prompt wording.** The block says the recognition is not proof of identity, that earlier statements may be out of date, and that the information must not be read back.
- **Record.** The ids used are recorded on the turn (`AgentActivity.customer_context`). They are detached by erasure and moved by merge.

**Staff-facing agents** use two tools, `find_customers` and `get_customer_profile`. Both are staff-only and limited to what the asking member could open in the app (`visible_customers` and `memories_in_scope`). Every fact carries a trust label: confirmed, said in chat, stated, or inferred (a guess). The profile also shows `may_contact` for service and marketing, enquiries, deals, open follow-ups, support issues and internal notes (internal notes are marked team-only).

**Security fix (found by the Phase 3 security tests).** A department-restricted member could read facts that came from another department's enquiry, both in the customer API and through the agents. `customers/access.memories_in_scope` now hides memories whose `source_ref` is a lead in a department outside the member's scope.

## 3. Intent classification

Code: `agents/intents.py`. It is deterministic by default, so every chat turn stays one model call.

- **Labels**, in priority order: `human_request`, `complaint`, `support_request`, `cancellation`, `reservation_change`, `quote_request`, `purchase_intent`, `reservation_request`, `follow_up_request`, `service_request`, `comparison`, `pricing_question`, `product_question`, `contact_details`, `information`, `affirmation`, `negation`, `greeting`, `thanks`.
- **Pre-processing.** Contractions are expanded, then typos are corrected against a vocabulary:
  - a close match must share the first letter and be within 2 letters in length, or be one adjacent swap;
  - common words are never changed ("happy" never becomes "unhappy");
  - words under 5 letters are left alone.
- **Rules and confidence.** One regular expression per label, each with a confidence.
- **Negation.** A negator in the 4 words before a match, in the same clause, moves the match to `negated`. "I don't want to buy" therefore does not count as buying. A negation inside the match ("not working", "never arrived") is the signal itself.
- **Multiple intents.** All labels found are kept, ordered by priority.
- **Short replies.** A reply of 5 words or fewer ("8 people", "yes") inherits the previous customer message's intents at ×0.85, with source `context`, unless the reply is a "no".
- **Industry patterns.** `IndustryTemplate.intent_patterns` adds patterns per label. The restaurant template adds "party of N", private dining, and "hair in my soup".
- **Thresholds.**
  - `ROUTE_THRESHOLD` 0.65 may change which agent answers.
  - `ACTION_THRESHOLD` 0.8 applies to automatic steps, such as treating a message as a request for a person.
- **Optional model fallback.** Off by default (`AI_INTENT_MODEL_FALLBACK`):
  - it runs only when the rules find nothing specific in a message of 6 or more words;
  - it is one short `intent_classification` call on the fast model;
  - only known labels are accepted, and confidence is capped at 0.75;
  - a model guess may route a conversation but never sends it to a person on its own.
- **Products.** Mentioning a product is `product_question` or `pricing_question`, not `purchase_intent`.
- **Human requests.** `chatbot._wants_human` is negation-aware: "I don't need a human" is not a request for one.

Tests cover:

- ambiguous messages;
- multiple intents;
- changing intents;
- short replies and context;
- misspellings;
- negatives;
- unsupported requests ("write me a poem");
- the industry patterns;
- the model fallback (capped, never escalates, ignored if malformed, off by default).

## 4. Sales agent

Code: `agents/qualification.py` and `tools/qualification_fields.py`.

- **Field catalogue.** One shared list, so the tool's schema is fixed: requirements, budget, timeline, quantity, occasion, delivery method, preferences, property type, location, bedrooms, financing, service type, current situation, decision maker, and purchase intent (the agent's impression, never scored).
- **Industry profiles.**

  | Profile | Details, most important first |
  |---|---|
  | General | need, timing, budget, preferences, decision maker |
  | Restaurant | what (catering, set menu, private dining), guests, date, occasion, budget per person, dine-in/collection/delivery, dietary needs |
  | Real estate | property type, area, budget, bedrooms, move date, financing, decision maker |
  | Professional services | service, current situation, timing, budget, decision maker |
  | Retail (and e-commerce) | products, quantity, budget, timing, collection or delivery |

- **Business overrides.** A business can choose 1–8 details and reword the questions (`PATCH agents/sales/` with `qualification`, saved in `AgentSetting.options`). `{}` resets to the industry list.
- **Instructions.** The agent receives the business's list of details and questions with each turn.
- **Completeness score** (stored in `lead.details['qualification_score']`).
  - Points: field weights share 80 points; a phone number or email adds 15; a name adds 5.
  - Every point is stored with its reason, e.g. "How many: 40 guests (+20)".
  - The score is bucketed as early, developing or well qualified, and the next step is stored with it.
  - It is labelled as completeness and explicitly "not a probability that they will buy".
- **Workflow.** Understand the need, then ask one question at a time from the gaps (`get_qualification_gaps` returns `ask_next`), then record only stated details, then save contact details, then recommend the next step.
  - When well qualified, the next step is for the team to decide whether to open a deal.
  - Customer-facing AI can never create, move, win or lose deals: those tools are staff-only (tested).
  - The engine's idempotency prevents duplicate records.
- **Safety net for the 20B model** (`chatbot._qualification_safety_net`). Sometimes the sales agent answers or hands over without calling `record_qualification`. In that case, rules read the customer's own message for unmistakable details only:
  - an amount with a currency, or after "budget";
  - "40 guests";
  - "next Friday", "12th of December".

  The details are recorded through the tool engine, so grants, plan, approval and audit apply. The execution's model is `rules`, each field's source is `message_rules`, and the note says the details were "picked up by rules". It never overwrites what the agent recorded. If the business removed the tool, or approval is required, it does nothing more than the engine allows: an approval rule leaves the request waiting, and nothing is written.

## 5. Support agent

Code: `agents/support_policy.py`. It is decided in code before any model runs.

| Reason | When | Switchable |
|---|---|---|
| `safety` | Illness after eating, allergic reaction, injury, burns, glass in food, fire, gas. Not when negated ("no one got sick") | No (locked rule `safety_to_human`); applies whether or not the support agent is on |
| `financial` | Double charge, overcharge, refund demand, "paid but never received", fraud. Questions about the refund policy are still answered | `money_to_human` |
| `repeated_dissatisfaction` | A second complaint in the same conversation | `repeated_problems_to_human` |
| `unresolved` | 4 customer messages since the support agent took over, and the problem continues | `repeated_problems_to_human` |
| `complaint` | Every problem, if the business chose `complaints_to_human` (existing rule) | yes |

Reused, not duplicated:

- a request for a person and CRITICAL urgency words (`chatbot._answer`);
- weak knowledge: the support agent records the problem, then hands over instead of inventing a solution (existing `no_verified_answer` rule and the agent's instructions).

When a policy reason applies, the problem is first recorded through the engine (`record_support_issue`, model `rules`). Then the conversation goes to a person, and the handover reason is `escalation:<reason>`.

**Support history.** It reuses the enquiry and its FollowUp; there is no separate ticket system. Each issue in `details['support_issues']` records:

- category (now including `SAFETY`) and severity;
- status (`OPEN`, `ESCALATED`, or `RESOLVED` once its follow-up is done);
- escalation reason;
- conversation, customer, department and location;
- the follow-up id;
- who recorded it (agent or rules).

The same open issue is updated, never duplicated. The history appears in the staff customer profile.

## 6. Follow-up agent

- **No duplicate tasks (gap G2).** `create_follow_up_task` returns the existing open follow-up if one with the same title (ignoring case and spacing) already exists on the lead. Staff can attach a task to the lead's deal (`deal_id`; scope-checked; it must be the lead's own or its customer's deal).
- **`list_customers_needing_follow_up`** (staff only; read-only). It is limited to the member's scope and lists:
  - customers with an open enquiry or deal and nothing planned;
  - unconfirmed table or appointment requests;
  - open deals quiet for a chosen number of days.

  Each row says whether the customer may be contacted for service and for marketing. If service contact was withdrawn, the suggested action is to review internally only.
- **Instructions.** Never suggest marketing contact without consent; check existing follow-ups before creating one. The agent still cannot contact customers.

## 7. Business Assistant

- **Scope fix (gap G1).** `list_recent_requests` now uses the member's scope.
- **`get_day_summary`** reports one calendar day ("yesterday", "today" or a date) in the business's timezone: conversations, handovers, enquiries, table and appointment requests, deals created and won, and follow-ups completed. Future days and unclear words are refused.
- **`list_conversations_needing_attention`** lists escalated conversations whose last message is the customer's, oldest wait first.
- **Grants.** The assistant also gets `list_customers_needing_follow_up`.
- **Report metadata.** Reporting tools return `meta`:
  - the period (from, to);
  - the filters;
  - whose view the figures cover ("the whole business", or the member's locations and departments);
  - `as_of`, the source, and the limitations.
- **Number check.** `staff.unverified_numbers` lists numbers in the reply that appear in none of the tool results it used, nor in the question, the conversation or today's date. The API returns them as `unverified_numbers`, and both apps show a warning.

  The check catches unsupported figures but cannot prove a number right: a correct sum of two results is flagged too, and a number that appears somewhere in a result for another reason passes.

## 8. Orchestration

- **Responsibilities** (unchanged):
  - the receptionist starts every conversation;
  - problems go to support, and buying to sales, only when that agent is enabled and the intent reaches `ROUTE_THRESHOLD`.
- **Limits** (unchanged):
  - one handover per message;
  - at most 3 per conversation;
  - never straight back to the agent that just handed over (tested over 12 switching messages);
  - tool loop: 2 rounds of at most 3 calls;
  - repeated identical calls are answered from the engine's idempotency record (`repeated_request`).
- **Human takeover.** It overrides everything: no agent call, no record.
- **Permissions.** Every action goes through `engine.request`. That includes the two code safety nets, so permissions and approval are always checked again.
- **Selection reason** is recorded for every turn:
  - `kept`;
  - `handover:<reason>`;
  - `blocked:limit` or `blocked:no_reversal`;
  - `to_human:<policy reason>`;
  - `agent_disabled`;
  - `low_confidence`;
  - `asked` for team questions.
- **Turn record.** Each customer turn and each team question writes one `AgentActivity` row: agent, kind, intent and confidence with all intents found, the selection reason, outcome, tier, tools run (each marked agent or rules), customer-context ids, flags, duration, location and department.
- **What is never stored there:** the customer's or team member's message, the reply, prompts, or the model's reasoning.

## 9. Observability

For owners and admins only; other tenants get 404.

- **`GET agents/observability/`** returns:
  - turns per agent, with outcomes and average duration;
  - intents and selection reasons;
  - flags: details recorded by rules, numbers not found, blocked handovers;
  - turns that used customer context;
  - tool outcomes and handovers;
  - AI usage.
- **AI usage** shows requests, failed attempts, tokens, and the estimated cost by currency (only calls with a known price). It also counts priced, unpriced and no-usage calls. `cost_is: "estimated"`, and `verified_charges` is always `null`, because provider bills are not connected. The note says it is not an invoice.
- **Filters.** Usage is recorded per business and agent, not per location or department. With a location or department filter (or a restricted viewer), usage is left out and the limitation is stated.
- **`GET agents/activity/`** adds `turns` and the same filters: `agent`, `kind`, `location`, `department`, `outcome`, `days` or `date_from` and `date_to` (business timezone, at most a year). The default period is now the last 7 days.
- **`GET agents/performance/`** (gap G3):
  - restricted members see counts only for their locations and departments, plus their own team-agent actions;
  - AI usage and cost are for owners and admins only (`ai_usage: null`, `ai_usage_visible: false` for others);
  - unrestricted members still see business-wide counts, as the platform defines.

## 10. New agents: evaluation

No new agent was added. Every candidate is either covered by an existing agent or depends on a system that does not exist yet.

| Candidate | Decision | Why |
|---|---|---|
| Booking agent | Not built | There is no booking engine; tables are requests the team confirms. Planned with the Phase 6 availability engine |
| Analytics agent | Not built | The Business Assistant answers from the same reporting tools, now with metadata and a number check. A metrics layer is Phase 8 |
| Customer Success agent | Not built | The Follow-up agent now covers customer-level follow-up with consent |

## 11. Clients

- **Website** (`receptionist.html`, AI Agents page):
  - the returning-customer switch;
  - the sales agent's "What it asks buyers" editor (details, points, questions, reset);
  - assistant answers showing each source's scope, with a warning for unverified numbers;
  - an activity view with filters (agent, audience, location, department, period), summaries, AI usage (estimated only, with the unpriced calls counted) and a turn-by-turn list linking to the chat.
- **Flutter** (`agents_screen.dart`):
  - the returning-customer switch;
  - an activity card with agent and period filters, summaries, estimated usage and its limitations, a turn-by-turn list with tool outcomes, and recent handovers and actions;
  - answers with scope and unverified-number warnings;
  - the existing screens for approvals (`ai_actions_screen`) and human takeover (`takeover_screen`) are unchanged.
  - The qualification editor is on the website only.

## 12. Data and API changes

- **Migration `0033`** (additive and reversible):
  - `Business.ai_customer_context`;
  - `AgentSetting.options`;
  - the `AgentActivity` model with two indexes.
- **Endpoints:**
  - new: `PUT agents/customer-context/` and `GET agents/observability/`;
  - extended: `GET agents/activity/` (turns, filters), `GET agents/performance/` (scoped), `PATCH agents/sales/` (`qualification`), `POST agents/<id>/ask/` (`unverified_numbers`, `facts[].meta`).
- **Tools:**
  - new: `find_customers`, `get_customer_profile`, `list_customers_needing_follow_up`, `get_day_summary`, `list_conversations_needing_attention`;
  - extended: `record_qualification` (catalogue fields, score), `record_support_issue` (`escalation_reason`, `SAFETY`), `create_follow_up_task` (de-duplication, `deal_id`).
- **Setting:** `AI_INTENT_MODEL_FALLBACK` (default off).
- **Task profile:** `intent_classification`.

## 13. AI reliability overhaul (2026-12)

See `docs/AI_RELIABILITY_OVERHAUL.md` for the measurements and root causes. What changed for the agents:

- **Small talk before intent.** `tone.smalltalk_kind` recognises greetings, wellbeing questions, thanks, goodbyes and acknowledgements by word set, not exact phrase ("Hii", "hey good morning", "Hi Ava"). They are answered instantly, before intent classification, retrieval or customer context. A bare "yes" or "ok" that answers the assistant's real question still goes to the agent with the conversation.
- **Unknowns don't escalate.** `chatbot._not_answered` notifies the team and records a knowledge gap without escalating, so the conversation stays with the AI (§8 orchestration is unchanged otherwise).
- **Context.** Every grounded and action prompt carries today's date and local time. Restaurant prompts carry the current serving hours and menu. Short follow-ups are searched on their own first and merged with the previous question only when that search is weak.
- **Observability.** `AgentActivity.stages` stores retrieval, AI and tool time per turn (migration `0038_ai_turn_stages`). The activity summary (§9) adds `latency` (P50/P95/P99 for AI answers and instant replies, plus average time per stage), and the usage section adds `availability_pct`, `fallback_answers` and `failures_by_cause`. The web AI Agents → Activity tab shows them as "Reply speed" and in "AI usage".
- **Evaluation.** `receptionist/test_ai_reliability.py` is the permanent deterministic suite for these behaviours.

