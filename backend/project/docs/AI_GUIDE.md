# The AI product guide (Dale)

Dale is the guide inside the dashboard (web) and the app (Flutter). It
explains features, takes the user to them and points at the real control,
walks them through setup and checks that each step is really done, runs a
few safe actions for them, works out why the receptionist is not answering,
and suggests what needs attention. Everything it says about the account
comes from the database. When AI is down it still works for anything it can
answer from facts.

## How a question is answered

`POST /api/receptionist/guide/` (`dale_views.py` → `dale_guide.answer`):

1. **Intent router** (`guide/intents.py`). This uses regexes plus the
   feature catalog, and makes no AI call. It handles:
   - **diagnose**: "why isn't my bot answering?"
   - **progress**: "what should I do next?"
   - **guide**: "walk me through…"
   - **compare**
   - **show**: "where is…", "show me…"
   - **explain**: "what is…", "what does this page do?"

   A match returns `source: 'facts'`, a short reply and **cards**.
2. **AI** (`ai_providers.run` / `agent_loop`). This uses the curated
   `PRODUCT_GUIDE`, the role-scoped account snapshot (`dale_context`,
   which now includes the setup checklist) and the current page's feature.
   Read-only lookup tools are listed in `DALE_TOOLS`. "How/where/can I"
   answers get a navigate card when a feature matches.
3. **AI failed:**
   - If the question names a feature, the reply is that feature's facts
     card (`source: 'facts'`).
   - Otherwise it is `source: 'unavailable'`, and the clients use their
     scripted replies.

Every answer is saved in the user's thread, including its cards
(`DaleMessage.cards`), so history looks the same on web and in the app.

### Cards

| type | what it shows | buttons |
|---|---|---|
| `progress` | the setup checklist (`guide/progress.py`) | each open step: show me |
| `recommendations` | up to 3 suggestions, each with "why" | act, dismiss |
| `diagnosis` | each check ok/warn/fail with detail | fix link, safe action |
| `walkthrough` | steps, with done flags for the setup tour | start (owners/admins only for setup) |
| `feature` | what / why / how / notes | show me, walk me through |
| `compare` | two compact feature cards | explain |
| `navigate` | a place to go (`page`, `section`, `anchor`) | show me; `auto: true` goes there by itself |
| `action` | one action from `guide/actions.py` | confirm, run, then verify |

## Modules

| File | Role |
|---|---|
| `receptionist/guide/catalog.py` | The product knowledge. `FEATURES` covers 30 features, each with page, section, anchor, what/why/how/notes, industry, managers_only and keywords. `WALKTHROUGHS` has 4 tours: setup_assistant, knowledge_tour, inbox_tour and analytics_tour. Nothing in the guide describes a feature that is not in this file. |
| `guide/progress.py` | The setup checklist, from real records only: business profile, business information, opening hours, personality, turned on, on your website, first customer chat. |
| `guide/diagnose.py` | "Why isn't it answering?" It checks status, knowledge, plan allowance, website connection, channel errors, and this business's AI failures in the last hour. A check that cannot be read reports `unknown`. |
| `guide/actions.py` | Actions the guide may offer: `go_live`, `resume_assistant` and `learn_website`. They run through the existing endpoints, so roles and validation stay server-side. `verify()` re-reads the business afterwards. |
| `guide/recommend.py` | Suggestions built from the next setup step, dashboard counts (waiting chats, approvals, overdue follow-ups), knowledge gaps and channel errors. Dismissed items stay hidden for 3 days (30 days for setup items). |
| `guide/intents.py` | The router described above. |
| `guide/state.py` | `GuideState` (per user and business): completed walkthroughs, dismissed items, explained features, `proactive` on/off, and the active walkthrough. `GuideEvent` analytics rows are kept for 180 days. |
| `guide_views.py` | The structured API (below). |

Migration `0041_guide_state_events` is additive.

## API

All endpoints need a signed-in user. A `business_id` the user cannot open
returns 404. With no id, the user's first business is used.

| Method and path | Purpose |
|---|---|
| `GET guide/context/?business_id=&page=` | Progress, recommendations (empty when proactive is off), this page's feature, walkthroughs (with completed and startable flags), available actions, state. |
| `GET guide/catalog/` | Features and walkthroughs for the business's industry. |
| `GET guide/explain/<feature>/` | One feature card; remembered as explained. |
| `GET guide/diagnose/` | The diagnosis report. |
| `POST guide/verify/ {business_id, action}` | Did the action the client just ran really work? |
| `POST guide/state/` | Accepts `complete_walkthrough`, `active_walkthrough`, `dismiss`, `undismiss` or `proactive`. |
| `POST guide/events/` | One analytics event. It records no message text: only event, subject id, page, platform, outcome and duration. |
| `GET guide/analytics/?days=30` | Staff only. Aggregate counts: questions and answers by source, unanswered, feedback, walkthrough completion and average time, navigation success (spotlight target found), actions verified or failed, diagnostics, repeated questions. |

## Web (`frontend/static/html/receptionist.html`)

- **Panel home view.** The Dale panel opens on a home view with:
  - "Continue walkthrough";
  - the progress card;
  - "Worth a look" suggestions with dismiss;
  - a "You're on …" card with Explain and "Show me around";
  - quick asks;
  - a suggestions on/off switch.
- **Spotlight.** Elements carry `data-guide="page.part"` anchors. "Show me"
  uses the real navigation (`guideOpenTarget`), waits for the anchor, then
  dims the page around it. If the anchor is not on screen, the card says
  so rather than pointing at a guessed spot.
- **Walkthroughs.** Each tour has a step indicator, Next/Back/Skip/Exit,
  and resumes at the first step not yet done. Steps that have a check poll
  the context every 4 s and show "✓ Done" only when the database says so.
  Finishing a tour records it and lists anything still open.
- **Explain icons.** `.lg-explain` icons sit next to key page titles.
- **Nudge.** A one-time-per-session prompt for owners and admins with
  setup left. It respects the proactive switch and can be dismissed for
  30 days.

## App (`mobile/lib`)

| File | Role |
|---|---|
| `services/guide.dart` | `GuideApi` (endpoints above, sends `platform: 'app'`); `GuideRouter` (switches tab, then asks the screen that owns the page to open it); `GuideTarget` (marks a real widget by the web's anchor id); `GuideSpotlight` (overlay with a dimmed hole around the target, tour card, Next/Back/Skip/Exit, 4 s completion checks); `GuideContext` (progress, suggestions, badge). |
| `widgets/guide_cards.dart` | Every card type, drawn natively. Actions show a confirmation dialog, call the existing endpoint, then verify. |
| `widgets/dale_fab.dart` | Panel home view, cards under replies, "Helpful?" feedback, "show me" answers that go there by themselves, and a badge with the number of setup steps left (hidden when suggestions are off or setup is complete). |
| Screen openers | `workspace_screen.dart` opens knowledge, chatbot, agents, install, setup, channels, customer_page and AI approvals. `settings_screen.dart` opens billing. `tab_shortcuts.dart` (`guideToolOpeners`, registered by the shell) opens performance, customers, sales, follow_ups and campaigns. |
| Targets | The same 18 anchor ids as the web: home.attention, inbox.list, pipeline.board, customers.list, follow_ups.list, performance.metrics, channels.list, setup.overview, knowledge.stats, knowledge.tabs, knowledge.add, knowledge.trust, knowledge.website, chatbot.personality, agents.team, install.status, install.site, billing.plans. |
| "?" help sheet (`widgets/page_help.dart`) | The app's "Explain this". Adds "Point it out" (spotlight on the page's element) and "Walk me through" (only when the context says the tour is startable for this person). |

## Privacy and isolation

- Guide state and events belong to one user and one business.
- Events never hold message text or customer details.
- The snapshot Dale's AI sees holds counts and names only, never contact
  details.
- Members see what managers-only features are, but walkthroughs and
  actions that need an owner or admin are not startable for them; the
  server refuses them anyway.

## Tests

- `receptionist/test_guide.py` (32 tests):
  - catalog anchors exist in the web page;
  - feature matching;
  - new-owner checklist;
  - diagnosis and actions with verification;
  - member permissions;
  - continuity;
  - AI outage still answers from facts;
  - tenant isolation;
  - analytics without PII;
  - snapshot progress.
- `receptionist/test_ai_reliability.py` covers Dale's AI path.
- `mobile/test/guide_test.dart` covers:
  - cards;
  - the home view and badge from context;
  - proactive off;
  - a "show me" answer switching tab;
  - the spotlight finding a real widget, or saying it cannot.

## Limitations (honest list)

- **Few actions.** Only three actions run from the guide (turn on, turn
  back on, learn website again). Everything else is navigation plus
  explanation.
- **Spotlight coverage.** The spotlight works only where an anchor exists.
  The web and the app both have the same 18 anchors, covering every page
  the catalog points to. An element hidden for a role or plan is reported
  as "can't see this" rather than guessed.
- **Sections in the app.** The app has no per-section knowledge screens.
  "Unanswered questions" and "Learn website" open Business information,
  not a sub-tab.
- **Unchecked steps.** Walkthrough steps without a `check` (tour steps
  that only show a place) cannot confirm the user did anything; they
  simply move on.
- **Router wording.** The intent router is keyword-based. Unusual wording
  falls through to the AI, or to the scripted reply when AI is down.
- **No analytics UI.** Analytics is a staff-only API.
- **Proactive help is limited.** It consists of the panel suggestions plus
  one reminder per platform: on the web, a once-per-session nudge; in the
  app, a badge on the Dale button. Nothing interrupts the user unasked.
