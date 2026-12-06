# Restaurant Operations (Phase 6)

This document covers the restaurant platform built in LeadGenius 3.0 Phase 6. It includes the menu, tables, the reservation engine, the waitlist, walk-ins, dining sessions, orders, the kitchen display, staff duties, the AI tools, customer pages, notifications, analytics and payment-ready states.

The design audit that came before the code is `docs/PHASE6_ARCHITECTURE_AUDIT.md`.

**Status in one line.** Reservations, tables, the menu, walk-ins, the waitlist, staff and customer orders, and the kitchen display all work end to end on the backend, the website and Flutter. Two things are not built:

- **Online payment.** No payment provider is connected. Staff record money they took at the restaurant.
- **Delivery.** There is no delivery order type.

The capability registry therefore marks `restaurant_orders` as **partial**.

---

## 1. Architecture

The restaurant platform sits inside the existing system rather than beside it:

| Concern | Where | Reuses |
|---|---|---|
| Models | `receptionist/restaurant_models.py` (imported by `receptionist/models.py`) | `Business`, `BusinessLocation`, `Customer`, `ChatConversation`, `CapturedLead` |
| Services (all rules) | `receptionist/restaurant/` — `config`, `menu`, `tables`, `availability`, `reservations`, `waitlist`, `sessions`, `pricing`, `orders`, `permissions`, `notify`, `stats`, `portal` | `RestaurantError(message, code, status, fields, data)`, one error type for every refusal |
| Staff API | `receptionist/restaurant_views.py` → `RestaurantActions` mixin on `BusinessViewSet` | Token auth, tenant roles, `MemberAccess` location scope, audit events |
| Public / portal API | Functions in `restaurant_views.py`, routed in `experience_urls.py` under `/api/public/b/<slug>/` | Phase 5 customer page, customer access tokens, throttles |
| AI | `receptionist/tools/restaurant_tools.py` plus a `booking` agent spec | The existing tool registry, engine, approvals, audit and orchestrator. There is no second runtime |
| Notifications | `restaurant/notify.py` → `experience/notifications._create` | Phase 5 customer updates, consent and channel checks |
| Web | `frontend/static/js/restaurant-workspace.js` (Vue mixin `LGRestaurant`) plus pages in `receptionist.html`; restaurant views in `customer.html` | The same single-page app and design system |
| Flutter | `lib/screens/restaurant_screens.dart` (workspace) and `lib/screens/customer/restaurant_customer.dart` (customer mode) | `DashboardApi`, `CustomerApi`, the workspace tiles |

**The backend is authoritative.** The website, Flutter and the AI never work out any of these things themselves: availability, table allocation, prices, totals, discounts, tax, kitchen transitions, payment status or permissions. They show the server's answers, such as `allowed`, `allowed_status`, `can_seat`, `can_cancel` and `duties`, and send the user's choice back.

## 2. Configuration

Each business has one `RestaurantSettings` row, created lazily by `config.get(business)`. It is cached on the business instance for the request.

| Group | Fields |
|---|---|
| General | `currency` (ISO 4217, three letters), `cuisine` |
| Reservations | `reservations_enabled`; `confirmation_mode` (AUTO or MANUAL); `default_duration_minutes`; `buffer_minutes`; `slot_interval_minutes`; `min_advance_minutes`; `max_advance_days`; `max_party_size`; `cancellation_cutoff_minutes`; `late_arrival_grace_minutes`; `walk_ins_enabled`; `waitlist_enabled`; the policy texts (`reservation_policy`, `cancellation_policy`, `late_arrival_policy`) |
| Orders | `orders_enabled`; `online_orders_enabled`; `order_types` (DINE_IN, TAKEAWAY, COLLECTION); `tax_rate`, `tax_inclusive`, `tax_label`; `service_charge_rate`, `service_charge_dine_in_only`; `kitchen_delay_minutes` |

**Service periods** (`ServicePeriod`) set the days, start and end time, whether the period is reservable, and an optional `max_covers`. They can apply to all locations or to one. **Closures** (`RestaurantClosure`) close a date completely or replace its hours.

Validation is done by `config.apply()`, `save_period()` and `save_closure()`:

- A **tax rate is never invented**. It defaults to 0 and is applied only when the owner sets it.
- Switching reservations on is not blocked, but the engine offers no time until a reservable service period and an active, reservable table exist. The workspace says so.
- The Booking Agent is routed only when an active table exists (§19).

Every change is audited: `RESTAURANT_UPDATED` covers settings, floor and periods, and `MENU_UPDATED` covers the menu.

## 3. Menu models

```
Menu (location optional, visible, active, service_periods)
 └─ MenuCategory
     └─ MenuItem (price: Decimal, status, paused_until, available_from/until,
                  service_periods, station, allergens/allergens_known/allergen_note,
                  dietary, preparation_note, visible, source_entry → KnowledgeEntry)
         └─ ModifierGroup (min_select, max_select)
             └─ ModifierOption (price_delta: Decimal, available)
```

- **Prices** are `DecimalField` values, validated against the currency's smallest unit. UGX has no decimals, so `25000.50` is refused.
- **Images** reuse Phase 5 `PublicImage`, with role `MENU`. They are served only while the item and its menu are visible and active.
- **Catalogue import.** `POST restaurant/menus/<id>/import-catalogue/` turns knowledge catalogue entries into items, linked by `source_entry`. Entries without a valid price are listed as skipped rather than guessed.
- **Availability** is computed per moment by `menu.item_state()`. An item is unavailable if any of these hold:
  - its status is UNAVAILABLE;
  - it is paused until a time that has not passed;
  - the date is outside its `available_from`/`available_until` window;
  - the time is outside its service periods or its menu's;
  - the menu is inactive.

  The reason is returned as text, for example "Sold out" or "Not served now".

## 4. Modifiers

- Groups carry `min_select` and `max_select`. A required group has `min_select >= 1`.
- `orders.resolve_lines()` enforces three rules:
  - options belong to the item;
  - each option is chosen at most once;
  - the min/max rules hold per group.
- Unavailable options are refused.
- The chosen options are **snapshotted** onto the order line (`modifiers`: group, option id, name, price delta), so later menu edits never change a placed order.

## 5. Dietary and allergen handling

- An item's allergens are either **known** (`allergens_known=True`, with a list from a fixed vocabulary plus a free note) or **not stated**.
- The public text is one of:
  - "Contains: gluten, milk";
  - "The restaurant states no listed allergens.";
  - "Allergens not stated. Please check with the restaurant before ordering."
- The menu API always includes the notice: "Allergen information is as stated by the restaurant. If you have an allergy, please tell the staff before ordering."
- **The AI never infers allergen safety.**
  - `get_menu` returns the restaurant's stated text only.
  - The receptionist instructions keep the rule "never guess a price, an ingredient or whether a dish is safe for an allergy".
  - A "not stated" item is described as not stated.
- Dietary labels (vegetarian, vegan, halal and so on) are the restaurant's own labels. They are never derived from ingredients.

## 6. Areas and tables

- `DiningArea` belongs to a location. It has `visible`, which controls whether customers can choose it as a preference, and `active`.
- `RestaurantTable` has: `number` (unique per location), `min_seats`/`max_seats`, `reservable`, `active`, `notes`, `pos_x`/`pos_y` (floor-plan position, 0–100) and `status`.
- Statuses: AVAILABLE, RESERVED, OCCUPIED, CLEANING, OUT_OF_SERVICE.
  - Manual changes follow `tables.MANUAL`.
  - OCCUPIED is set only by seating.
  - Ending a session sets CLEANING.
  - Taking a table OUT_OF_SERVICE lists the future bookings it affects. Doing that when it has future allocations needs `force`.
- **The floor** (`GET restaurant/floor/`) returns each table with what is on it now, what is next today, and the count for later today.

## 7. Combinations

`TableCombination` lists two or more tables at the same location, with its own `min_seats`/`max_seats`.

- A party can be allocated to a combination only if **every** table in it is free for the whole interval.
- Combinations are never invented. Only the ones the restaurant defined are used.
- Single tables are tried before combinations.

## 8. Reservation engine

`restaurant/availability.py` is the only place that decides whether a table is free.

- **Units.** A unit is a single table or a defined combination that seats the party. Units are ordered by best fit: fewest spare seats, singles before combinations.
- **Busy intervals.** An `ReservationTable` row with `active=True` occupies a table for `[start_at, end_at)`, where `end_at` already includes the buffer. Rows are created for PENDING, CONFIRMED, CHECKED_IN and SEATED reservations and for walk-in sessions.
- **`allocate(business, location, start, end, party, ...)`** must be called inside a transaction. It:
  1. locks every table row at the location in id order (`SELECT … FOR UPDATE OF self`), so concurrent bookings at one location are serialised without deadlocks;
  2. re-checks each unit;
  3. writes the allocation rows.
- **Database guard (PostgreSQL).** Migration `0037` adds an exclusion constraint: `EXCLUDE USING gist (table_id WITH =, tstzrange(start_at, end_at, '[)') WITH &&) WHERE (active)`. A double booking therefore cannot be stored even through a bug. Each insert runs in a savepoint. If the constraint fires, the engine moves on to the next unit.
- **`release(reservation|session, end_at)`** deactivates allocations, or trims them to "now" when a party leaves early.

## 9. Availability calculation

`availability.slots(business, location, date, party, area=None, staff=False)`:

1. **Refusals (`RestaurantError`).** Reservations are off; the party is larger than `max_party_size`, unless the request comes from staff; the date is outside `max_advance_days`; or the day is closed.
2. **Candidate start times.** For each reservable service period that day (closure hours replace normal hours), start at the period start and step by `slot_interval_minutes`. The last seating is when `start + duration` still ends inside the period.
3. **Filters.**
   - Drop times earlier than now plus `min_advance_minutes`, unless staff are asking.
   - Drop times where the period's `max_covers` would be exceeded. Covers count REQUESTED, PENDING, CONFIRMED, CHECKED_IN and SEATED.
   - Keep only times where at least one unit is free for `[start, start + duration + buffer)`.
4. **Result.** Customers get time and period only. Staff also get the unit options (table labels and seats).

Other calls:

- `check_request()` validates one exact request. When it fails, `reservations.unavailable()` returns the nearest free times as `alternatives`.
- `free_tables_now()` is what the waitlist and walk-ins use.

## 10. Lifecycle

```
REQUESTED ─┬─> PENDING ─┬─> CONFIRMED ─┬─> CHECKED_IN ─┬─> SEATED ─> COMPLETED
           │            │              │               ├─> CANCELLED
           │            │              ├─> SEATED      └─> NO_SHOW
           │            │              ├─> CANCELLED
           │            │              └─> NO_SHOW
           ├─> CONFIRMED├─> DECLINED
           ├─> DECLINED └─> CANCELLED
           └─> CANCELLED
```

Rules in `reservations.transition()` and `create()`:

- **Status at creation.** Staff bookings and bookings made in AUTO mode are created **CONFIRMED** with tables allocated. Customer and AI bookings in MANUAL mode are **PENDING**: tables are held until a person confirms or declines.
- **Non-staff callers may book only a slot the engine offers.** A `tables` value sent by a customer or by the AI is ignored. Party covers are re-checked under the lock.
- **Customers and the AI may only cancel,** and only before `start − cancellation_cutoff_minutes`.
- **NO_SHOW** is allowed only after `start + late_arrival_grace_minutes`.
- **CONFIRMED re-allocates** if the tables were released.
- **Terminal states** (COMPLETED, CANCELLED, NO_SHOW, DECLINED) release the tables.
- **Rescheduling** (`reschedule()`) re-runs the engine. A customer change in MANUAL mode goes back to PENDING.
- **Assigning tables** (`assign_tables()`) is staff only and goes through the same allocation and constraint.
- **Request conversion.** `convert_request()` turns a Phase 5 table *request* (`CustomerRequest`, kind BOOKING) into a reservation through the engine. The request becomes ACCEPTED.
- **History.** Every step writes a `ReservationEvent` (CREATED, STATUS, RESCHEDULED, TABLES, NOTE, CONVERTED) with the actor (STAFF, CUSTOMER, AI or SYSTEM) and the user.
- **Idempotency.** A repeated `idempotency_key` returns the existing reservation.

## 11. Waitlist

`WaitlistEntry` records: name, contact, party size, date, preferred time, `notify_by` (EMAIL, SMS or none), status (WAITING, NOTIFIED, SEATED, CANCELLED, EXPIRED), priority and outcome.

- **Being on the waitlist is never a booking.** Every customer-facing response says so.
- For each active entry, staff see computed options: tables free right now (today only) and the nearest bookable times. The options are never stored.
- NOTIFIED sends a customer update only when the entry has a customer and `notify_by` is set. Delivery depends on a connected channel (§21).
- Customers can join from the customer page or the AI tool. They can leave from the portal (portal token only).

## 12. Walk-ins

`sessions.walk_in()` seats a party at a table that is free now. Staff can name the tables; otherwise the engine picks.

- It creates a `DiningSession` with allocations from now to now plus the duration and buffer.
- The tables become OCCUPIED.
- It can link a waitlist entry, which becomes SEATED.
- It is refused when walk-ins are off or no table fits.

## 13. Dining sessions

`DiningSession` represents a party at a table, from a reservation (`seat`) or a walk-in.

| Action | What happens |
|---|---|
| **Move** | Re-allocate to other tables; the engine checks they are free |
| **Extend** | Lengthen the allocation by N minutes, checked against what comes next |
| **End** | Trim the allocations to now, set the tables to CLEANING, mark the reservation COMPLETED |

Orders can belong to a session (dine-in).

## 14. Orders

- `Order` holds:
  - `number`: sequential per business, allocated under a lock on the settings row;
  - `reference`: customer-facing;
  - `order_type`, `status`, `payment_status`;
  - Decimal money fields;
  - `pricing`: the rates used, as text;
  - `source`;
  - `idempotency_key`: unique per business when set;
  - timestamps for each stage.
- `OrderLine` snapshots `name`, `unit_price`, `modifiers` (with deltas), `quantity` and `line_total`. Each line has its own kitchen status.
- Every change writes an `OrderEvent`.

| Status flow | |
|---|---|
| Order | DRAFT → SUBMITTED → ACCEPTED → IN_PREPARATION → READY → SERVED → COMPLETED; CANCELLED from any live state |
| Line | PENDING → PREPARING → READY → SERVED; READY → PREPARING (sent back); CANCELLED. The order rolls up to IN_PREPARATION and READY from its lines |

- **Staff orders** can be DRAFT and dine-in (linked to a session). Their lines can be replaced until accepted.
- **Online orders** (customer page, portal, AI) are **TAKEAWAY or COLLECTION only**. They are always SUBMITTED, have no discount and no session, and the restaurant must accept them.
- Customers can cancel only while an order is SUBMITTED.
- Cancelling a paid order needs the `payments` duty.

## 15. Pricing

All pricing is done by `restaurant/pricing.py`, using `Decimal` with no floats.

```
line_total     = (unit_price + Σ option deltas) × quantity
subtotal       = Σ line_total                        (rounded to the currency unit)
discount       = staff-only: fixed amount or percent, capped at subtotal, input-hardened
net            = subtotal − discount
service charge = net × rate          (only DINE_IN when service_charge_dine_in_only)
tax            = exclusive: net × rate / 100
                 inclusive: net × rate / (100 + rate)   (already inside net; not added)
total          = net + service charge (+ tax when exclusive)
```

- Tax applies to the discounted net. The service charge is not taxed.
- Rounding is `ROUND_HALF_UP` to the currency's quantum. Zero-decimal currencies (UGX, KES, RWF, JPY and others) use 1; everything else uses 0.01.
- `quote` (staff and public) prices a basket without saving it.
- Totals are recomputed on the server at submission. A total sent by a client is ignored.

## 16. Payment states

`payment_status`: UNPAID, PENDING, PAID, PARTIALLY_PAID, FAILED, REFUNDED, PARTIALLY_REFUNDED.

- **No payment provider is connected.** Staff with the `payments` duty record money taken at the restaurant through `POST restaurant/orders/<id>/payments/`.
  - Method: CASH, CARD_TERMINAL, MOBILE_MONEY, BANK_TRANSFER or OTHER.
  - The record is stored as a `PaymentRecord` with `offline=True` and `verified=False`.
  - Over-payment is refused, and so are refunds larger than what was paid.
  - A refund needs a note explaining why money was given back.
- `payment_status_for()` derives the status from total, paid and refunded.
- **PENDING and FAILED are reserved for a future provider.** Nothing sets them today.
- No card numbers or CVV codes are ever accepted or stored.
- The AI cannot record payments, issue refunds or mark orders paid. No tool exists for any of these.

## 17. Kitchen

`GET restaurant/kitchen/` returns the kitchen board:

- contents: orders in ACCEPTED, IN_PREPARATION or READY, oldest first;
- an optional station filter (`KitchenStation`, assigned per item);
- minutes since acceptance, and `late` once past `kitchen_delay_minutes`.

**Polling.** Clients poll every 5 seconds with `?version=`. The version is `<last order update in µs>-<count>`. When nothing has changed, the server answers `{"unchanged": true}`.

Line actions go through `POST restaurant/kitchen/lines/<id>/`, and only to states in the line's `allowed` list. There are no WebSockets yet (§27).

## 18. Staff roles

There is no new user system. **Duties** (`restaurant/permissions.py`) come from the existing tenant role and departments:

| Who | Duties |
|---|---|
| OWNER / ADMIN, or manager of a restaurant department | all: configure, menu, menu_availability, front, service, kitchen, payments, reports |
| Member of a FRONT_OF_HOUSE department | front, service, payments, menu_availability |
| Member of a SERVICE department (waiter) | service |
| Member of a KITCHEN department | kitchen, menu_availability |
| Member of no restaurant department | front, service, kitchen, menu_availability |

- A department becomes a restaurant department when `Department.config['restaurant_role']` is set.
- Location scope comes from `MemberAccess`. Restricted members see only their locations' reservations, orders and floor.
- Every endpoint calls `duty.require()` on the server.
- Hiding a button is not the security. The tests call each endpoint with the wrong role and expect 403. An example: a kitchen member editing a price.
- `menu_availability` alone may change only `status` and `paused_until`. Any other field returns 403.

## 19. AI agents

**Tools** (`tools/restaurant_tools.py`, restaurant businesses only, LOW risk because the backend enforces every rule):

| Tool | What it does |
|---|---|
| `get_menu` | Menu items, prices and the restaurant's stated allergen text |
| `check_table_availability` | Free times for a date and party, via the engine |
| `create_reservation` | Books only an engine-offered slot. PENDING or CONFIRMED depending on mode; refusals return the reason and alternatives |
| `get_reservation_status` | Status of a reservation from this conversation or this customer only (`_own_reservation`) |
| `cancel_reservation` / `reschedule_reservation` | Same ownership check, cutoff enforced |
| `join_waitlist` | Says clearly that this is not a reservation |
| `create_order` | Takeaway or collection order. Prices are computed by the server and it is SUBMITTED, never accepted |

**Hiding tools.** `tools/engine.py` `RESTAURANT_SWITCHES` hides a tool (reason `feature_off`) when its switch is off, for example reservations or online orders.

**Grants:**
- The receptionist and sales agents receive the restaurant tools.
- Support receives the status, cancel and reschedule tools.

**Booking Agent:**
- Defined as an `AgentSpec` (`booking`, `front_desk`, `industries=('restaurant',)`, off by default).
- The orchestrator routes the `reservation_request` and `reservation_change` intents to it only when all three hold:
  - it is enabled;
  - reservations are on;
  - an active table exists.
- Otherwise the receptionist keeps the conversation. The handover reason is `booking_intent`.

**What the AI cannot do.** No tool exists for any of the following:
- override availability;
- invent prices;
- confirm an unavailable booking;
- invent an order status;
- mark an order paid;
- refund;
- override staff decisions.

Tool results state exactly what happened ("PENDING means the table is held and the restaurant will confirm").

## 20. Customer experience integration

**Customer page** (`/b/<slug>/`, `customer.html`):
- When `offers.restaurant` is true and the backend's `GET restaurant/` answers, the page shows **Menu**, **Book a table** and **Order**.
- **Menu:** dietary labels, allergen text and availability.
- **Book a table:** the date and party come from the server's times, with an idempotency key. On `no_table`, the server's alternatives and the waitlist are offered.
- **Order:** add with modifiers, then a server quote with "Prices are calculated by the restaurant", then send. "Pay at the restaurant" is stated; there is no online payment.

**Access tokens.** Booking or ordering returns a REQUEST-scope access token (as in Phase 5). The portal ("My requests") then lists:
- table bookings, with change and cancel while `can_change`/`can_cancel`;
- orders, with cancel while SUBMITTED, and payment status and note;
- waitlist places, with leave (portal sign-in only).

**Flutter customer mode** offers the same features: `RestaurantHomeCard`, `RestaurantMenuScreen`, `ReserveScreen`, `OrderScreen`, and `RestaurantPortalSection` in "My requests". It goes through `CustomerApi`, which never sends the account token.

There is no second customer database. Bookings and orders link to the existing `Customer` (found or created from verified portal access, or from the contact given), and the portal shows them through Phase 5 `CustomerAccess`.

## 21. Notifications

`restaurant/notify.py` creates customer updates through the Phase 5 `experience/notifications._create`. That path brings consent checks, preferences and dedupe keys.

| Area | Events |
|---|---|
| Reservations | RES_REQUESTED, RES_CONFIRMED, RES_CHANGED, RES_CANCELLED, RES_DECLINED |
| Orders | ORDER_ACCEPTED, ORDER_PREPARING, ORDER_READY, ORDER_COMPLETED, ORDER_CANCELLED |
| Waitlist | WAITLIST_UPDATE |

Updates always appear in the portal. **Email, SMS and social sending happen only when a real channel is connected** (Phase 4). Without one, the update is stored with its true status (not sent), and staff contact the customer themselves. Mock delivery is never reported as delivery.

Portal security fix made in this phase: REQUEST-scope tokens now see only the updates for their own request, reservation or order.

## 22. Analytics

`GET restaurant/reports/?from=&to=[&location=]` (`stats.summary`) returns:

| Section | Contents |
|---|---|
| Reservations | Count by status and by source, covers, average party, no-show rate (of those due), covers by period |
| Dining | Parties seated, walk-ins, walk-in covers, average minutes at the table |
| Orders | Count by status and by type, average preparation minutes, top items, unpaid or part-paid count |
| Money (three separate figures, each with its note) | `ordered_value`: totals of orders not cancelled. **Not revenue**, because orders may be unpaid. `staff_recorded_payments`: recorded by staff, not verified. `verified_revenue`: payments confirmed by a provider. It is **0**, because no provider is connected |
| Waitlist | Joined, by status |

No figure is estimated or extrapolated. Ratios are `null` when there is no data.

## 23. API

All staff endpoints live under `/api/receptionist/businesses/<id>/restaurant/`. All need a token, and each checks its duty.

| Group | Endpoints |
|---|---|
| Setup | `me/` · `settings/` (GET, PATCH) · `periods/`, `periods/<id>/` · `closures/`, `closures/<id>/` |
| Menu | `menus/`, `menus/<id>/`, `menus/<id>/import-catalogue/` · `categories/`, `categories/<id>/` · `stations/`, `stations/<id>/` · `items/`, `items/<id>/`, `items/<id>/modifiers/`, `items/<id>/images/` · `modifiers/<id>/` · `images/<id>/` |
| Floor | `floor/` · `areas/`, `areas/<id>/` · `tables/`, `tables/<id>/`, `tables/<id>/status/` · `combinations/`, `combinations/<id>/` |
| Reservations | `availability/` · `reservations/` (GET list with `date`/`from`/`to`/`status`/`q`; POST) · `reservations/<id>/` (GET, PATCH reschedule) · `reservations/<id>/action/` (`confirm`, `decline`, `cancel`, `check_in`, `no_show`, `mark_pending`, `seat`, `complete`, `tables`, `note`) · `convert-request/<request id>/` |
| Service | `waitlist/`, `waitlist/<id>/` · `walk-ins/` · `sessions/`, `sessions/<id>/action/` (`move`, `end`, `extend`) |
| Orders | `orders/quote/` · `orders/` · `orders/<id>/` (GET, PATCH lines) · `orders/<id>/status/` · `orders/<id>/payments/` |
| Kitchen | `kitchen/` · `kitchen/lines/<id>/` |
| Reports | `reports/` |

Public endpoints live under `/api/public/b/<slug>/`. They are throttled, and every POST also requires the page to be published:

| Group | Endpoints |
|---|---|
| Information | `restaurant/` · `menu/` · `availability/?date=&party_size=[&area=]` |
| Customer actions | `reservations/` · `waitlist/` · `orders/quote/` · `orders/` |
| Portal (customer token) | `portal/reservations/<ref>/[cancel|change/]` · `portal/orders/<ref>/[cancel/]` · `portal/waitlist/<id>/cancel/` |

Errors have the shape `{"error", "code", "fields"?, ...data}`. For example, `no_table` carries `alternatives`.

## 24. Migrations

| Migration | Contents | Reversible |
|---|---|---|
| `0036_m12_restaurant` | Creates the restaurant tables: settings, periods, closures, stations, menus, categories, items, modifier groups and options, areas, tables, combinations, reservations, sessions, allocations, reservation events, waitlist, orders, lines, order events, payment records. Adds `reservation`/`order` FKs to `CustomerAccess` and `CustomerNotification`, and the MENU image role. Additive: existing fields only get longer choice lists (new audit events, notification events and the MENU image role), with no column changed or dropped | Yes (Django reverse) |
| `0037_m12_table_allocation_exclusion` | PostgreSQL only: `CREATE EXTENSION IF NOT EXISTS btree_gist` and the `restaurant_table_no_overlap` exclusion constraint. A no-op on other databases | Yes: `backwards` drops the constraint and leaves the extension |

## 25. Security

- **Tenant isolation.** Every query filters by business, and every object is fetched with `business=`.
- **Location scope.** Member scope is applied to reservations, orders, floor, kitchen lines and reports.
- **Duties.** Enforced per endpoint on the server (§18). Discounts need `payments`; menu changes need `menu`.
- **Public routes.**
  - They are separate functions, not staff endpoints. They need a restaurant business, the capability and a published page.
  - They have throttles and a honeypot.
  - Table choices, discounts, sessions, drafts and totals sent by clients are dropped or ignored.
  - Staff-only information (tables, notes) is never returned.
- **Customer tokens.**
  - A REQUEST token sees only its own reservation or order.
  - A PORTAL token sees the customer's records.
  - Updates are filtered accordingly. This phase fixed a leak where a REQUEST token with no request id could see other updates.
- **AI.**
  - Tools check that the reservation belongs to this conversation or customer.
  - They cannot pass `tables`, discounts or payment.
  - Every call is audited as a `ToolExecution`.
- **Concurrency.** Row locks, the exclusion constraint and an order-number lock (§8 and §14).
- **Payments.** No card data is ever accepted, and every payment record is marked offline and unverified.

## 26. Testing

`receptionist/test_restaurant.py` has 90 tests, in these classes:

- Configuration
- Menu
- Tables
- Availability
- Reservations
- Sessions
- Pricing
- Orders
- Permissions and API
- Public API
- Concurrency
- AI tools

**PostgreSQL-only concurrency tests** (`TransactionTestCase` with threads; skipped on SQLite):
- `test_concurrent_bookings_for_the_last_table_create_exactly_one`
- `test_concurrent_walk_in_and_booking_never_share_a_table`

**Changes to existing tests.** Tests were updated where Phase 6 changed the facts they assert:
- capabilities: menu and reservations are now available, orders partial;
- navigation: restaurant items;
- agents: Booking is the sixth agent;
- tools: the eight new tools.

No assertion was weakened.

**Flutter:** `test/restaurant_test.dart` has 7 tests:
- the booking token is kept and the account token is never sent;
- only server times are offered;
- `no_table` shows the alternatives and the waitlist;
- the order shows the server's total;
- a kitchen-only role sees only the kitchen;
- line bumps post to the server;
- an order shows only allowed steps, and payment recording needs the duty.

**Browser smoke tests (Puppeteer, dev stack):**
- customer page: menu, booking, ordering, portal cancel, no overflow at 360 px;
- workspace: every restaurant tab, orders, accepting an order, kitchen board, no overflow at 390 px.

## 27. Limitations

| Limitation | Notes |
|---|---|
| Online payment | **Not built.** There is no provider, so the "pay at the restaurant" wording is used everywhere |
| Delivery | **Not built.** Orders are dine-in (staff), takeaway or collection |
| Kitchen updates | The kitchen display polls every 5 seconds. There is no WebSocket push |
| Floor plan | A grid of table cards with positions stored. There is no drag-and-drop editor on mobile; layout is edited on the web |
| Mobile workspace | Covers today's bookings, waitlist, walk-ins, floor, seated parties, dish availability, orders, payments recording and the kitchen. Menu editing, settings, combinations and reports are web-only |
| Customer messages | Sent only through a connected channel. Without one, they appear in the portal only |
| Configuration | One currency per business. Tax is a single rate. There are no per-item tax classes |
| Exclusion constraint | PostgreSQL only. SQLite relies on serialised writers and the row locks |
| Deposits | No deposits and no card guarantees for bookings |
| Reports | Covers and preparation times come from recorded events. There is no POS reconciliation |

## 28. Production requirements

- PostgreSQL with the `btree_gist` extension available. Migration `0037` creates it; this needs a role allowed to `CREATE EXTENSION`, or a DBA to pre-create it.
- `PUBLIC_SITE_URL` set to the production HTTPS origin, for links in customer updates.
- At least one connected channel (Phase 4: Mailgun email or Twilio SMS) before customers can expect booking and order messages. Each needs the owner's approval and a live test.
- Object storage for menu images (`MEDIA_ROOT` today; see roadmap §2).
- The restaurant entitlements (`restaurant_operations`, `restaurant_menu`, `restaurant_reservations`, `restaurant_orders`) on the plans that should offer them.
- A timezone set on each restaurant location. Slots are computed in local time.

## 29. Future payment integrations

The payment model is provider-ready but provider-free:

- `PaymentRecord` already has `kind` (PAYMENT or REFUND), `method`, `amount`, `currency`, `reference`, `offline` and `verified`.
- A provider adapter would create `verified=True` records only from **signed provider webhooks**, never from client callbacks.
- It would use PENDING while a checkout is open and FAILED on provider failure.
- `verified_revenue` in reports would then become non-zero.
- Refunds would go through the provider's API and be recorded only when the provider confirms them.

Likely candidates for East Africa and international customers are Flutterwave, Pesapal and MTN/Airtel mobile money, plus Stripe, which already exists for LeadGenius subscriptions. **No provider has been chosen.** It needs the owner's approval (roadmap §5).

Card details would be entered only on the provider's hosted page, so LeadGenius never handles card numbers or CVV codes.
