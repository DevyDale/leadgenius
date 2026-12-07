# AI Reliability Overhaul

Status: implemented and verified locally on branch `leadgenius-3`, 2026-12-06. Not committed, pushed or deployed.

Live measurements use the development provider keys against the local Docker stack (Django, PostgreSQL, Redis, Celery). The owner approved the billable calls (up to about 600). The evaluation made 135 provider attempts, counted from the usage records of the AIEVAL workspace. No customer messages were sent and no paid accounts were created.

## 1. Existing AI architecture

Every AI call runs in Django. The web and Flutter apps never call a provider directly.

```
widget / channel / sandbox
  -> views.chat -> chatbot.route_and_respond     (records the turn, short transactions around the AI call)
      -> chatbot.answer_question                 (opens a stage timer: receptionist/timing.py)
          -> agents.orchestrator.select          (deterministic agent choice, no AI call)
          -> tone.smalltalk                      (greetings, thanks, goodbyes: instant, no AI)
          -> chatbot._answer
               human request / contact details / escalation rules
               services.query_business_knowledge (hybrid retrieval, confidence assessment)
               chatbot._restaurant_facts         (restaurants: hours and menu from their own records)
               actions path: tools/agent.reply   (tool calling, up to 3 model calls, tools/engine permissions)
               grounded path: _generate_grounded_reply (one model call)
  -> ai_providers.run(task)                      (policy plan, approvals, fallback chain, circuit breakers, 20 s deadline)
      -> ai_client.complete                      (OpenAI-compatible HTTP, 2 s connect / 5 s read timeout)
      -> ai_usage records                        (one row per attempt: provider, model, status, error class, tokens, latency)
```

Dale, the in-app guide, uses the same router through its own task (`product_guide`). See section 7.

## 2. Reported problems

- A customer saying "Hi" or a greeting variant was sometimes passed to the team instead of being greeted.
- Replies were slow or missing.
- The AI was inconsistent: some questions it could answer were refused, and after one refusal it went silent.
- The LeadGenius Guide (Dale) "wasn't working".

## 3. Reproduced failures

Baseline run on 2026-12-06 (`scratchpad/aieval/harness.py`): 39 turns over real HTTP to the public chat API, against two synthetic LIVE businesses (a dental clinic and a restaurant, under one AIEVAL tenant).

| Failure | Example | Count |
|---|---|---|
| Greeting variants escalated to the team | "Hii", "hi, how are you?", "hey good morning" | 3 of 8 greetings |
| Answerable questions escalated | "What does your business do?", "What is on your menu?", "Are you open today?", "Do you have fish on the menu?" | 5 |
| Unknown questions escalated | "Do you have parking?" | 3 |
| Tool result discarded | "What times are available tomorrow for 2 people?": the availability check ran, then every model was rate-limited and the customer got "I'm having trouble getting an answer" | 1 |
| Empty replies after an escalation | "How much is it?", "yes", "Can I book a table for 2 tomorrow at 19:00?" | 3 |
| Total escalated turns | | 14 of 39 |

The baseline also had 8 HTTP 429 responses. Those came from the harness pacing itself too fast for the chat throttle (20 messages a minute per visitor and business), not from the product. The harness was fixed before the later runs.

The first run after the fixes found four more defects, all since fixed:
- The model didn't know today's date. It checked tables for 2024-12-07 and 2025-02-19 when asked about "tomorrow".
- "Do you have fish?" got "no", although Grilled Tilapia is on the menu.
- "What are your opening hours?" asked after the parking question failed.
- "Are you open today?" was passed to the team.

## 4. Root causes

1. **Small talk matched exact phrases only.** A greeting not on the list ("Hii", "hey good morning") went to knowledge retrieval. Retrieval found nothing, so the turn was escalated.
2. **"Not found" escalated the conversation.** The `no_matching_knowledge`, `insufficient_knowledge` and `api_error` outcomes marked the conversation as escalated. An escalated conversation gets no AI replies, so every later question got an empty reply.
3. **Little provider capacity, and dead fallbacks.**
   - The Groq development key allows 8,000 tokens a minute. A tool-calling turn uses about 1,600–2,600 input tokens per model call, so only a few action turns fit per minute.
   - The fallbacks were not working: Cerebras returned HTTP 402 (payment required) and SambaNova returned HTTP 401 (invalid key).
   - Gemini, the only other working provider, was not in the customer chain.
   - So once Groq was rate-limited, nothing could answer.
4. **Tool results were dropped.** When the follow-up model call failed after a tool ran, the tool result was thrown away, even when another provider could have written the answer from it.
5. **No date in the prompt.** The model guessed "today", which produced wrong dates and refused bookings.
6. **Menu search matched words only.** `get_menu` searched names and descriptions for the customer's word. "fish" matched nothing, so the model said there was no fish.
7. **Follow-up questions were always merged with the previous question.** That fixed "how much is the first one?" but made a new question ("opening hours" after "parking") search for the wrong thing.
8. **The model was left to decide whether to look things up.** For "What is on your menu?" and "Are you open today?" the model answered HANDOFF instead of calling a tool, and the website text didn't contain the answer.
9. **Dale had no AI.** It matched keywords against a fixed list. Its greeting check also had a regex escaping bug (`/[^\\w\\s]/` in the page), so even "hello" was not recognised as a greeting.

## 5. Latency measurements

End-to-end time from the client, including HTTP, the database and the AI call. The same 39-turn script was used each time. Times are in milliseconds.

| Category | Baseline P50 / P95 | After fixes, run 1 | After fixes, run 2 (final) |
|---|---|---|---|
| Greetings (8) | 54 / 505 | 39 / 130 | 39 / 75 |
| Closings (2) | 33 / 35 | 33 / 34 | 36 / 41 |
| Business questions (5) | 684 / 1,313 | 1,035 / 1,760 | 921 / 2,020 |
| Known facts (2) | 656 / 1,211 | 978 / 1,467 | 1,151 / 1,594 |
| Unknown questions (2) | 60 / 65 | 70 / 88 | 51 / 74 |
| Restaurant (6) | 65 / 1,945 | 2,029 / 3,208 | 982 / 3,787 |
| Multi-turn (14) | 7 / 66 | 66 / 3,982 | 866 / 2,746 |
| **All (39)** | 59 / 1,737 (P99 2,820) | 827 / 3,208 (P99 4,025) | **840 / 2,746 (P99 3,787)** |

The baseline looks faster only because 14 turns were escalated and 8 were throttled. Those returned in about 7–60 ms without an answer. After the fixes, every turn is a real answer.

Where the time goes (final run, from the new stage timings on the restaurant's turns):
- Retrieval: 4–23 ms.
- Tools: about 18 ms.
- Model calls: everything else, about 750–1,700 ms each.
- An action turn makes 2–3 model calls, which is why the slowest answers (bookings, availability) take 2.6–3.8 s.

## 6. Provider health

Probed live with status codes, rate-limit headers and timings only. Keys were never printed.

| Provider | Status | Notes |
|---|---|---|
| Groq | Working | Development key: 8,000 tokens a minute and 1,000 requests a day for gpt-oss-20b. The main constraint on throughput. |
| Gemini (gemini-2.5-flash) | Working | Tool calling verified live: a tool call followed by a correct answer from the tool result. About 1.5–1.9 s per call with thinking off. Google routes the call to its current flash-lite model. `gemini-2.5-flash-lite` itself returns 404 (no longer offered to new users). |
| Cerebras | Not working | HTTP 402, payment required on the development account. |
| SambaNova | Not working | HTTP 401, invalid key. |
| OpenAI, Anthropic | Not configured | Opt-in providers, so they need explicit approval per business. |

Usage records for the evaluation (AIEVAL workspace, all runs and probes):

| Provider | Answered | Failed attempts (cause) |
|---|---|---|
| Groq | 59 | 21 (rate limit) |
| Gemini | 43 | 6 (unusable or empty answer), 2 (too slow), 1 (rate limit) |

18 answers needed a fallback model or provider: Groq's larger model or Gemini.

The router already skips a provider after an auth or account failure (5-minute circuit) and after a rate limit (for the provider's `retry-after`). An outage opens a 30-second circuit after 3 failures. So the dead Cerebras and SambaNova keys cost one failed attempt every 5 minutes, not one on every request.

## 7. Dale guide investigation

**Before:**
- The web Dale (`receptionist.html`, `DALE_GUIDES` / `DALE_FAQ` / `daleReplyFor`) and the Flutter Dale (`mobile/lib/services/dale_guide.dart`) only matched keywords against fixed answers.
- Anything unmatched got a page description.
- Some fixed answers were out of date. They said the receptionist "hands off" unknown questions, and that there is "no per-business permission split".
- The web greeting check never matched because of the regex escaping bug.

**Deprecated endpoints:**
- Neither app calls the deprecated `daleai` app.
- Its `/api/dale/conversations/ask/` endpoint still returns a deprecation response and logs the call.
- It was not revived.

**Now:**
- Dale is a task on the existing router: `product_guide` in `ai_registry.PLATFORM_TASK_PROFILES`, with a 12 s deadline and no retries. It is kept out of the per-business AI settings list.
- Endpoint: `POST /api/receptionist/guide/` (`receptionist/dale_views.py`).
  - Signed-in users only; 30 requests a minute per user.
  - The body carries the message (up to 500 characters), the current page, and the last 6 turns.
  - History is filtered to user and assistant text, so a client cannot add a system message.
  - The usage record is filed under the user's workspace.
- `receptionist/dale_guide.py` holds a curated product guide written from the reviewed scripted answers and corrected to current behaviour. The prompt makes Dale:
  - answer only from that guide;
  - never claim to see or change the account;
  - name the page and button to use;
  - answer in the user's language.
  - Bold and heading markdown is stripped from replies.
- Greetings, thanks and goodbyes are answered instantly with no model call. "Hi Dale" counts as a greeting.
- In both apps, quick-reply buttons stay instant with their reviewed answers. Typed questions go to the AI, with a typing indicator. If the AI can't answer (`source: "unavailable"`, network error or timeout), the scripted answer is shown, so Dale always replies. The web regex bug is fixed.

**Measured:**
- Greeting: about 20 ms.
- AI answers: 1.0–1.3 s.
- In the browser, a typed question returned an accurate answer in 1.3 s.
- With the endpoint blocked, the scripted answer appeared in about 40 ms.

## 8. Changes made

| Area | Change | Files |
|---|---|---|
| Small talk | Word-set recognition of greetings, wellbeing, thanks, goodbyes and acknowledgements; stretched words folded ("heyyy"); up to 10 words; ignores the assistant's and the business's names ("Hi Ava"). A bare "yes" or "ok" answering a real question goes to the AI with the conversation. | `tone.py` |
| Unknown questions | `_not_answered`: the customer is told the question was passed to the team (in 4 tones and 9 languages), the lead is captured and a knowledge gap recorded, but the conversation is **not** escalated, so the AI answers the next question. Asking for a person still hands over. | `chatbot.py`, `tone.py` |
| Date and time | Every grounded and action prompt states today's and tomorrow's date, weekday and local time in the business's timezone. | `chatbot._clock_line` |
| Restaurant records | Restaurant replies include today's and tomorrow's serving hours (after closures), the weekly hours, and up to 25 menu items with prices, dietary labels and allergens as stated. This adds no model calls. | `chatbot._restaurant_facts` |
| Menu search | A word that matches no item returns the full menu, marked "not matched by name", so the model decides from the real items. | `tools/restaurant_tools.get_menu` |
| Retrieval | The message is searched on its own (with a broader query for "what do you do?"-style questions). The previous question is merged in only when that search is weak, and the better result is kept. | `chatbot._answer` |
| Lookup tools | The receptionist can use the actions path when its agent holds a lookup tool (menu, availability, reservation status), not only for requests. | `chatbot.LOOKUP_TOOLS` |
| Tool-result fallback | If the model call after a tool fails, another provider writes the answer from the tool results, which are passed in as plain facts. | `tools/agent._without_tool_turns` |
| Provider chain | Gemini added to the customer chain after Groq's two models. `gemini-2.5-flash` marked as tool-calling. Gemini 2.5 calls run with `reasoning_effort: none`. | `settings.AI_WORKLOADS`, `ai_registry.py`, `ai_client.py` |
| Dale | AI guide endpoint, task profile, web and Flutter clients with scripted fallback. | `dale_guide.py`, `dale_views.py`, `urls.py`, `receptionist.html`, `mobile/lib/services/dale_guide.dart`, `mobile/lib/widgets/dale_fab.dart` |
| Observability | Per-turn stage timings, latency percentiles, availability, fallback answers and failure causes on the agents dashboard. | `timing.py`, migration `0038_ai_turn_stages`, `agents/observability.py`, `receptionist.html` |

## 9. Agent improvements

- **Intent and agent selection:** unchanged and deterministic (`orchestrator.select`). Small talk is now recognised before any intent, retrieval or customer-context work, so greetings never reach an agent.
- **Context:**
  - The date line, restaurant records, and better follow-up retrieval give each agent the facts it was missing.
  - Customer memory and channel style are unchanged.
- **Tools:**
  - The receptionist can look things up without the customer using an action word.
  - The menu tool no longer returns empty results for descriptive words.
  - A tool result is never discarded because one provider failed.
- **Handover:**
  - Only a request for a person, or an agent's explicit handoff, hands the conversation over.
  - "I don't know" is no longer a handover. The team is notified, and the conversation stays with the AI.
  - The existing check that corrects unbacked booking claims (`correct_unbacked_booking_claim`) still runs.

## 10. Knowledge retrieval improvements

- Standalone retrieval first; previous-question merging only as a fallback.
- An overview query for "what does your business do?"-style questions. Before, it escalated; now it answers from the "About" section.
- A weak retrieval for a restaurant no longer ends the turn, because the restaurant's own records can answer menu and hours questions.
- Unknown questions are still never answered by guessing. No model is called, and a knowledge gap is recorded for the owner to answer.

## 11. Reliability improvements

- **Fallback:**
  - The order is Groq (fast model), then Groq (larger model), then Gemini, then Cerebras and SambaNova (skipped while their circuits are open).
  - Live: 18 evaluation answers came from a fallback model or provider after Groq's fast model was rate-limited.
- **Timeouts:**
  - Each call has a 2 s connect and 5 s read timeout.
  - Customer turns have a 20 s deadline, with the last attempt's timeout shortened to fit.
  - Dale has a 12 s deadline on the server and a 15 s timeout in the apps.
- **Failure handling:**
  - When every provider fails, the customer gets a plain "trouble getting an answer" message.
  - The team is notified and the conversation stays open, so the next message is answered once a provider recovers.
  - Dale falls back to its script.
- **Validation:** `validate_ai_reply` still rejects empty, oversized and prompt-leaking replies.

## 12. Observability

- **Per turn (`AgentActivity.stages`):**
  - Retrieval, AI and tool time in milliseconds, with call counts, recorded by `receptionist/timing.py` (a context variable, so concurrent requests don't mix).
  - Only durations and counts are stored, never content.
  - Visible in the agents activity API (`turns[].stages`).
- **Agents dashboard** (AI Agents → Activity, `summary.latency` and `summary.usage`):
  - Typical (P50) and slowest-5% (P95) time for AI answers, and separately for instant replies.
  - Average time per stage.
  - Percentage of requests answered by any provider.
  - Answers that needed a backup provider.
  - Failed attempts by cause: rate limit, provider down, too slow, key rejected, account or payment problem, model unavailable, not set up, unusable answer.
- **Per AI attempt (`AIUsageRecord`, unchanged):** provider, model, status, error class, tokens, latency, fallback flag, agent and task. Dale's calls are recorded as task `product_guide` with the workspace and no business.
- **Diagnosing a slow or failed reply:**
  1. Open the turn in Activity and check `stages`. A large `ai_ms` with `ai_calls` of 3 means an action turn.
  2. Use the AI usage figures to see which provider failed and why.
  3. Check the circuit state in the logs (`AI <task>: every provider failed - [...]` or `recovered via ...`).

## 13. Evaluation results

**Live (final run, 39 turns):**
- 0 HTTP errors, 0 empty replies, 0 escalations.
- Every greeting and closing was instant.
- After the last fix, an extra live check found "What is on your menu?", "Are you open today?" and "Do you have vegetarian food?" all answered correctly from the restaurant's records (1.2–2.2 s).

Selected turns:

| Message | Expected | Actual (final) | Result |
|---|---|---|---|
| Hii | Greeting, instant | "Hey there! What can I help you with?" (39 ms) | Pass (baseline: escalated) |
| hi, how are you? | Wellbeing reply | "I'm here and happy to help! What can I do for you today?" | Pass (baseline: escalated) |
| What does your business do? | Answer from "About" | "We're a family dental clinic in Kampala, Uganda, offering services for adults and children…" | Pass (baseline: escalated) |
| How much is teeth whitening? | UGX 350,000 | "Teeth whitening is UGX 350,000…" | Pass |
| Do you have parking? | Not in the information: say so, notify the team | "I don't have that information here, so I've passed your question to our team…" | Pass |
| What are your opening hours? (next turn) | Answered despite the unknown before it | "We're open Monday to Friday from 8:00 am to 6:00 pm, Saturday 9:00 am to 1:00 pm…" | Pass (baseline: throttled; run 1: failed) |
| Do you have fish on the menu? | Grilled Tilapia, UGX 35,000 | "Yes, we have Grilled Tilapia for UGX 35,000 and it contains fish…" | Pass (baseline: escalated; run 1: "no") |
| How much is it? (follow-up) | UGX 35,000 | "The Grilled Tilapia is UGX 35,000…" | Pass (baseline: empty) |
| What times are available tomorrow for 2 people? | Real slots for tomorrow | "…including 18:00, 18:30, and 19:00…" | Pass (baseline: "trouble getting an answer"). The reply opened with an unneeded "Hello!". |
| Can I book a table for 2 tomorrow at 19:00? | Checks availability, asks for contact details | "I've checked and we do have a table for two free tomorrow at 19:00. Could I please grab your name…" | Pass (baseline: empty) |
| What is on your menu? | List the menu | Final harness run: passed to the team. **After the restaurant-records fix:** lists all three items with prices and allergens. | Fail, then fixed and checked live |
| Are you open today? | Dinner 18:00–22:00 | Final harness run: passed to the team. **After the fix:** "Yes, we're open for dinner tonight from 18:00 to 22:00…" | Fail, then fixed and checked live |
| Dale: "my website crawl keeps failing, what should I do" | Practical, accurate steps | "…it usually means the site can't be reached, isn't returning normal HTML, or timed out. On the Knowledge Bases page, click the "Learn website" button again…" | Pass |

**Deterministic suite:** `receptionist/test_ai_reliability.py` has 26 tests and needs no network. It pins every defect above:
- small talk and name greetings;
- ack after a question versus after the greeting;
- unknown then known;
- the date line in the prompt;
- the tool-result fallback;
- the menu fallback;
- restaurant facts, including closed days;
- Gemini in the chain with thinking off, and a rate limit falling back to Gemini;
- Dale's instant, AI and unavailable paths, its authentication, injection filtering and usage record.

**Regression:** the full backend suite on PostgreSQL ran 1,194 tests: OK, 1 skipped. Flutter: 122 tests pass, and `flutter analyze` shows only 3 older notes in untouched files.

**To repeat the live evaluation:** seed the AIEVAL businesses (`scratchpad/aieval/seed.py`, run inside the web container), then run `python3 harness.py <dental_id> <bistro_id> <label>`. One run is about 40 turns and about 60 billable calls.

## 14. Remaining limitations

- **Throughput on development keys.** Groq's 8,000 tokens a minute supports only a few action turns a minute. Beyond that, turns fall back to Gemini, which takes 1.5–2 s per call. Production needs a paid Groq tier or another approved fast provider.
- **Gemini sometimes returns an unusable answer.** 6 of its 52 attempts came back empty or incomplete, and 2 timed out. The router moves on when that happens, but each one adds a delay.
- **Cerebras and SambaNova keys are not usable** (402 and 401). They stay in the chain but are skipped while their circuits are open.
- **Action turns take 2.6–3.8 s** because tool calling needs 2–3 model calls. Streaming replies to the widget would make this feel faster, but it isn't built.
- **Restaurant records are capped at 25 menu items** in the prompt. Larger menus rely on the `get_menu` tool for the rest.
- **The model still adds small stylistic extras.** It sometimes opens with "Hello!" mid-conversation, and sometimes uses a markdown list in the customer widget.
- **The live evaluation is small** (39 turns per run on two synthetic businesses). P95 and P99 for each category rest on few samples.
- **Dale only knows its curated guide.** It must be updated when features change (`dale_guide.PRODUCT_GUIDE`). It cannot see account data, by design.
- **Stage timings start with this change.** Older turns have none.

## 15. Production recommendations

1. Use a paid Groq tier (or another approved low-latency provider), and give Gemini a paid key so the fallback is not also rate-limited.
2. Replace or remove the Cerebras and SambaNova keys.
3. Alert when the agents dashboard shows availability below 99%, the AI-answer P95 above 5 s, or rate-limit failures rising.
4. Re-run the live harness against staging before each release that touches prompts, tools or the provider chain, and keep the results next to the release notes.
5. Keep `test_ai_reliability.py` in CI, and add a test there for every new live failure.
6. Review knowledge gaps weekly. Each answered gap removes one "passed to the team" reply.
7. Consider streaming responses for action turns, and trimming tool definitions to cut input tokens per call.
