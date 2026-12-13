# LeadGenius website: design system and information architecture

As of 2026-12-10. Describes the redesigned web app (`frontend/static/html/receptionist.html`
with `frontend/static/css/app-shell.css`). It is also the reference for a future redesign of the
Flutter app, which this work did not change.

Principle: **hide technical complexity, not product capability.** Every feature, permission and
API is unchanged; what changed is grouping, wording, hierarchy and visual weight.

## 1. Information architecture

The server still decides which pages a person may see (`receptionist/platform/navigation.py`,
returned by `GET .../workspace/`). The web only groups and names them. A group is shown only when
at least one of its items is allowed. The navigation payload and its server sections are unchanged,
because the Flutter app renders them.

| Group | Page (web label) | Page id | Server nav id | Former web label |
|---|---|---|---|---|
| (top) | Home | `home` | – | Home |
| (top) | Inbox | `inbox` | `inbox` | Inbox |
| Customers | Customers | `customers` | `customers` | Customers |
| Customers | Opportunities (title "Customer opportunities"; industry term if the template has one) | `pipeline` | `leads` | Lead Pipeline |
| Customers | Sales | `sales` | `sales` | Sales |
| Operations | Restaurant, Orders & kitchen, Menu (restaurants) | `restaurant`, `orders` | `restaurant`, `orders`, `menu` | same |
| Operations | Appointment requests / Table requests (server label) | `requests` | `requests` | Requests |
| Operations | Support requests (title "Customer support requests") | `customer_requests` | `customer_requests` | Customer requests |
| Operations | Tasks & reminders | `follow_ups` | `follow_ups` | Follow-ups |
| Operations | Meetings | `meetings` | `outbound_leads` | Meetings (under "Outbound") |
| Growth | Performance | `performance` | `reports` | Business performance |
| Growth | Prospects | `leads` | `outbound_leads` | Leads (under "Outbound") |
| Growth | Campaigns | `campaigns` | `outbound_leads` | Campaigns |
| AI Assistant | AI team | `agents` | `ai_agents` | AI Agents |
| AI Assistant | Business information | `knowledge` | `knowledge` | Knowledge Bases |
| AI Assistant | AI team → Personality & testing (no menu link of its own) | `chatbot` | `chatbots` | Chat Bots / Chat assistant |
| AI Assistant | Website chat | `install` | `install` | Install |
| Administration | Business setup | `setup` | `business_setup` | Business setup |
| Administration | Communication channels | `channels` | `channels` (managers) | Channels |
| Administration | Customer page | `customer_page` | `customer_page` | Customer page |
| Administration | Settings, Billing | `settings`, `billing` | – | footer buttons |

Rules kept from before:
- A deep link (`?page=`) to a page the server does not allow falls back to Home.
- AI team has two views, Team and Personality & testing, switched at the top of the page. The
  menu shows one AI team link, active for both; `?page=chatbot` still opens Personality & testing.
- Business information and Personality & testing open on the business chosen in the sidebar. "All
  businesses" in their breadcrumb shows the per-business list.
- Cross-business pages (Performance, Prospects, Campaigns, Meetings) show "All businesses" above
  the title; Settings and Billing show "Account & team"; all other pages show the business name.

### Settings categories

Settings holds only what has no page of its own in the side menu. Business setup, Business
information, Communication channels and Billing are reached from the menu, never repeated here,
and the account menu no longer repeats Billing either.

- Your account: Security, Signed-in devices, Notifications.
- Team: Team & permissions, then Locations, Departments and Team access when the server allows them.
- AI: AI services, AI approvals.
- Other: Advanced (formerly "Danger zone").

Wide screens show the categories as a vertical list on the left; narrower screens show a
horizontal strip that scrolls.

### Getting started (Business setup → Overview)

There are seven steps, each with an "Open" button that goes to where the step is done:
1. Business details;
2. Products and services;
3. Business information;
4. Communication channels;
5. AI configuration;
6. Team;
7. Review and go live.

Ticks ("Done" / "To do") come only from the server's setup checklist (`profile`, `knowledge_*`,
`actions`, `live`). Steps the server does not track show no status rather than a guess.

## 2. Shell

```
┌────────────┬──────────────────────────────────────────────┐
│ Brand      │ Business name (scope)                        │
│ Business ▾ │ Page title                     [Notifications]│
│ All · +Add │ One plain sentence                           │
│────────────│──────────────────────────────────────────────│
│ Home       │                                              │
│ Inbox    3 │  page content                                │
│ CUSTOMERS ▾│                                              │
│  …         │                                              │
│ ADMIN…    ▾│                                              │
│────────────│                                              │
│ (o) email ⋯│                                              │
│ « Collapse │                                     (Dale)   │
└────────────┴──────────────────────────────────────────────┘
```

- **Sidebar**, 248 px:
  - brand;
  - business picker, with "All businesses" (opens the business dialog) and "Add";
  - grouped links;
  - account menu: Profile & security, Preferences, Team & permissions, Sign out (Billing is in the Administration group);
- **Groups** work as an accordion: opening one closes the others, and the group holding the current page opens automatically. The collapse button sits on the logo row.
- **Compact rail**, 64 px: icons only, with each label kept as a tooltip and accessible name. Each
  group shows as its first icon; clicking it opens the sidebar on that group. On computers the
  state is kept in `localStorage.lg_nav_compact`.
- **Three layouts by width:**
  - **Phones (under 700 px):** a 56 px top bar shows the menu button, page title and bell; the
    sidebar becomes a drawer (min(300px, 86vw)) that closes on navigation, on Escape, or when the
    scrim is clicked.
  - **Tablets and unfolded foldables (700–1179 px):** the compact rail is always shown, with no
    collapse button. Tapping a group slides the full sidebar over the page (`navPeek`); picking a
    page, Escape or tapping outside tucks it away. The page does not move.
  - **Computers (1180 px and up):** the full sidebar, which can be collapsed to the rail.
- **Folded-phone cover screens (under 340 px):** the inbox view switch shrinks to share the width.
- **Page header**: scope line, title, one sentence (`pageDescriptions`), and page-wide actions on
  the right.
- **Counts on links**: inbox waiting, overdue tasks and open support requests. They are hidden in
  the compact rail.

## 3. Theme

The brand theme in `design-system.css` is kept as it is: dark navy glass panels, cyan → purple → pink
gradients, glow, and Orbitron for headings and numbers. `app-shell.css` adds no new colours. It only adds
shell tokens (`--sidebar-w` 248px, `--sidebar-compact-w` 64px, `--brand-gradient`, `--glow`) and
draws the new parts in the same theme.

### Density

The app uses one compact scale, set in the "Density pass" block at the end of `app-shell.css`:
page banner 12×16 px padding with a 38 px icon and a 17–21 px title; cards 14×16 px; buttons and
inputs 7 px tall padding at 13 px text; badges 11 px; stat numbers 20–26 px; 14 px between page
sections. New screens should use these sizes rather than the larger `design-system.css` defaults.

## 4. New components (app-shell.css)

| Component | Class | Look |
|---|---|---|
| Page banner | `.lg-workspace-header`, `.lg-page-icon` | glass card with a gradient border, a gradient icon tile for each page, the Orbitron gradient title, and one sentence |
| Accordion menu | `.lg-nav-group-head`, `.lg-nav-group-items` | Home and Inbox, then five group rows; only the group holding the current page opens, so the menu fits without scrolling |
| Business picker | `.lg-biz-card` | one row: avatar, name, "All businesses" and "Add" |
| Account menu | `.lg-user-btn`, `.lg-user-pop` | gradient avatar and a glass pop-up |
| Rich empty state | `.lg-empty-rich`, `.lg-empty-icon` | dashed glass panel, glowing pulsing icon, gradient title, one sentence and the next action |
| Notice | `.lg-notice`, `.lg-notice-info` | tinted bar with a coloured left edge |
| Option group | any group of `.lg-btn[aria-pressed]`, `.lg-sl-tabs` | segmented control with the chosen option in the brand gradient |
| On/off setting | `.lg-seg` | two-option segmented switch |
| Learn more | `details.lg-more` | detail text hidden behind one link |
| AI team roster | `.lg-ag-bar`, `.lg-ag-roster`, `.lg-ag-node` | one control bar (Team / Personality & testing, period pills, refresh); a gradient banner "N of M on duty" with the returning-customer switch, the Receptionist as the lead node handing over to customer specialists, and the team agents plus Ask your team and Activity; clicking a node opens that agent's panel (gradient avatar, Orbitron name, stat tiles, settings in collapsible sections) |
| Inbox | `.lg-ib-bar`, `.lg-ib-tab`, `.lg-ib-views`, `.lg-ib-view` | tab header (icon tile, label, one-line status, glowing underline, waiting count); three panes: a Views rail (All open, Waiting, Assigned to you, Unread, AI answering, With your team, Closed, Everything, then Refine for channel/assignee/priority/location/department), the list, the conversation. The rail shrinks to icons while a conversation is open and becomes a scrolling strip below 1280 px. Views only set the existing list filters. |
| Request pages | `.lg-rq-bar`, `.lg-rq-tab`, `.lg-rq-card`, `.lg-cx-row` | one bar with status tabs (count on the open/current tab) and filters on the right; a one-line notice; appointment requests as cards (avatar, status dot, highlighted time, contact, actions in the footer); support requests as a list with a kind icon, plus a "Pick a request" panel until one is opened |
| Growth pages | `.lg-pf-*`, `.lg-pr-card`, `.lg-cp-card`, `.lg-cp-steps` | Performance: a "customer journey" banner (`.lg-jr`) with four glowing stage nodes on a gradient line and display-only conversion rates between them; a tapered pipeline funnel (`.lg-fn`); "Needs your attention" from the per-business counts; a ranked leaderboard (`.lg-lb`) with gold/silver/bronze ranks and a share-of-conversations bar. Prospects: cards with a score ring. Campaigns: cards with channel tile, status pill (Running / Draft / Paused / Finished) and stats from the server; detail page with a hero, stat cards, the sequence as a timeline and prospects as rows. |
| Website chat | `.lg-wc`, `.lg-wc-steps`, `.lg-wc-preview` | three steps (Connect website → Check it works → Go live) whose ticks come only from the server's connection and business status; one card with the address form or the progress of the existing install flow; settings and disconnect behind "Learn more"; a browser mock on the right showing the chat in the chosen colour, with swatches (Save colour once connected) |
| Business information | `.lg-kb-hero`, `.lg-kb-stat`, `.lg-kb-tabs`, `.lg-kb-row` | a "What your AI knows" banner with the server headline, tiles for website pages / your entries / documents (each opens its tab), the trust chips and Trust settings; one tab bar (Your information, Unanswered questions and Disagreements only when there are some, Documents, Website) showing one section at a time; entries as rows with a kind icon, trust badge, a green Verify pill and icon buttons for edit, mark outdated and remove |
| Admin page pattern | `.lg-adm`, `.lg-strip`, `.lg-sec`, `.lg-sec-head`, `.lg-rows`, `.lg-row`, `.lg-tag`, `.lg-adm-form`, `.lg-adm-save` | used by Business setup, Communication channels, Customer page and Billing, so they look the same: full content width, so it lines up with the page header; one slim status strip (or an At a glance card) (e.g. "4 of 5 setup steps done" with a thin progress bar, "1 working" with Connect, "Not published · address" with copy and Preview); the shared tab bar; then plain section cards, each with a gradient icon tile, a 15 px title and one line, holding rows separated by hairlines (icon or number, title and one line, then a status tag, switch, icon buttons or a chevron on the right). Settings are switch rows, two per line on wide screens; forms are two-column; each form has one save button at its end. No banners, chip clouds or tile grids on these pages. |
| Switch | `.lg-sw`, `.lg-sw-row` | a real checkbox drawn as a gradient switch; `.lg-sw-row` is a labelled row with the switch on the right |
| Settings rail | `.lg-st-head`, `.lg-settings-tabs` | categories under small group headings (Your account, Team, AI, Other) with icon tiles; the chosen item glows |
| Sidebar business picker | `.lg-bz` | gradient card: logo tile, "Business · N" and the name over a native select, then "All businesses" and "Add" |
| Sidebar account bar | `.lg-me-av`, `.lg-me-role` | avatar with a ring and online dot, the email name, role chip and an unverified-email warning; the menu opens with the full email and role |
| Home (command center) | `.lg-cc-bar`, `.lg-cc-stats`, `.lg-cc-feed`, `.lg-cc-rail` | no page header: a greeting bar (date, greeting, one-line summary, notifications bell, then "Finish setup" or "Open inbox"); one row of equal "Today" tiles from the dashboard widgets (one tile per widget, all the same size, in a single row up to six; two per row on phones, with an odd last tile spanning the row); then the "To do" feed beside a 340 px rail, both ending on the same line. The feed has filter chips (All, Waiting, New, Overdue), shows five items with "Show all N" on narrower screens, and every row action has the same width (Reply, Contacted, Snooze + Done). The rail holds the AI receptionist status, "Your businesses" (N/M live, click to switch) and "Leads by stage" (a stacked bar plus one row per stage, from the overview's lead stages). Above 1150 px the page is exactly one screen tall: the feed list scrolls inside its card instead of leaving empty space under the cards, and the last rail card keeps clear of the Dale button. Under 1150 px the rail drops below the feed at full width; tile icons hide between 900 and 1320 px so labels fit |
| AI services (Settings) | `.lg-ai-pills`, `.lg-ai-kpis`, `.lg-ai-models2` | admin page pattern: a strip "X of Y AI services in use"; Activity with 7/30/90-day pills, KPI tiles and a Breakdown behind a disclosure; Services rows with an approval switch, "Use default" and model chips; Jobs rows showing the main model and up to two fallbacks as a chip chain ("Automatic" when not set); Recent changes rows |
| Inbox | `.lg-ib2`, `.lg-ib-bar`, `.lg-ib-seg`, `.lg-ib-chips`, `.lg-ib-row`, `.lg-ib-av`, `.lg-ib-head`, `.lg-ib-composer`, `.lg-ib-side` | no page header: one slim bar (Inbox and the business, a Conversations / Analytics switch, Channels, bell). Two panes fill the window on desktop: the list (search, a Refine pop-over, short view chips such as Waiting 3 and Mine, then rows of identical height with an initials avatar carrying a channel badge, name, status tags, time and a one-line preview) and the conversation (avatar header with Take over / Hand back / Close and a details toggle, one coloured status line, a bubble thread with the customer on the left and AI or team on the right, and the reply box pinned to the bottom). Assignment and priority sit at the top of the details panel; under 1280 px that panel opens as an overlay; under 820 px the list and conversation take turns |
| At a glance | `.lg-glance`, `.lg-glance-tiles`, `.lg-glance-ring`, `.lg-cxg-preview` | the first card on Communication channels, Business setup and Customer page: a plain-language headline ("Customers can reach you on 2 channels", "Almost ready", "Your page is not published yet"), one sentence, one main action, and one visual: a tile per channel with its state (an unconnected tile opens Connect), a progress ring that counts only the steps the list marks Done / To do (the others are tagged Optional), or a live mini preview of the public page in its colours |
| Billing | `.lg-bl3`, `.lg-bl-strip`, `.lg-bl-plans3`, `.lg-bl-card`, `.lg-bl-compare`, `.lg-bl-table`, `.lg-bl-inc` | calm and spacious (28 px between blocks): a slim status strip (plan or trial state in plain words, a thin trial bar, "N locations billed"); "Choose a plan" with four equal cards holding only a badge line (Most popular / Current plan), name, price, three facts with icons (locations, AI chats a month, team seats) and one button; the full feature list as one "Compare all features" table behind a disclosure (a plan has every line of the plans before it, as the server's "Everything in …, plus" says); then "What's in your plan" as rows: one "N features switched on" row that expands, and a row per locked feature tagged with the first plan that has it ("Scale and up") |
| Getting started | `.lg-guide-steps` | numbered steps; a finished step shows a gradient tick |

Content rules:
- Few words: one lead line, with everything else behind "Learn more".
- A card never repeats its page's title (`.lg-dup-title`).
- Every empty list says what will appear there and offers the next action.

## 5. Interaction patterns

- **One primary action per area.** Cyan is reserved for it; everything else is secondary or
  ghost.
- **Attention first.** Home opens with a "To do" feed (people waiting, new enquiries, overdue
  follow-ups). Each item can be handled in place, and the day's numbers sit in the rail beside it.
- **Plain words.** Pages are named for what the owner does, not for how it is built ("Business
  information", not "Knowledge Bases"). Technical terms stay available inside the page where they
  matter (crawl status, provider names in Channels).
- **Progressive disclosure.** Collapsible groups, compact rail and setup steps
  that link out instead of repeating forms.
- **Server is the source of truth.** Visibility, labels for industry terms, channel states and
  setup progress all come from Django. The web never infers a status.

## 6. Notes for the Flutter redesign

- Use the same grouping (section 1) over the same server item ids. Keep the server sections as
  they are, or add an optional `group` key there if both clients should share it.
- Use the brand theme from `design-system.css` (`--cyan`, `--purple`, `--pink`, `--bg`, glass surfaces and gradients) for `ThemeData`, with gradient accents on the primary actions, the selected menu item, page icons and empty-state icons.
- The app uses the same three widths (`home_shell.dart`): a floating bottom bar under 700 px; a
  `NavigationRail` with labels under the icons from 700 to 1179 px; an extended rail with labels
  beside the icons from 1180 px. On the rail layouts a tab's screens open in a nested navigator
  (`AppNavigator.contentKey`) beside the rail, so the rail stays on screen, as the web sidebar does.
  The navigator sits in its own semantics container; without it, screen readers lose the rail.
- The getting-started guide and the settings groups are client-only lists over existing
  endpoints.
- Dale's server guide (`receptionist/dale_guide.py`) now lists the new web names with the old
  names in brackets. Its page map (`PAGES`) still uses the names both apps shared before.
