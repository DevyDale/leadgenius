# Phase 6 — Restaurant Operations: Architecture Audit

**Date:** 2026-12-05. **Branch:** `leadgenius-3`, clean at `f168d8a` (Phase 5 docs).

This audit was written before any Phase 6 code. It records what exists, what is missing, and the design that the implementation follows. `docs/RESTAURANT_OPERATIONS.md` describes the result.

## 1. Current implementation (what the code does today)

| Area | Found | Verdict |
|---|---|---|
| Restaurant industry template | `agents/industries.py` `RESTAURANT` has profile fields (`cuisine`, `service_style`, `takes_reservations`, `max_party_size`, `reservation_policy`, `payment_methods` and others), knowledge categories, agent instructions and tool grants. Modules: menu is *partial*, reservations are *request_only*, orders are *planned* | Reuse; update the module statuses and the agent instructions |
| Restaurant settings | Only free-text profile fields. Opening hours come from a Knowledge Centre `HOURS` entry and `BusinessLocation.hours`. There is no currency, dining duration, buffer or advance window | **Build** a structured settings model |
| Reservation requests | `create_reservation_request` (AI tool) writes `lead.details['reservation']`, a FollowUp and (Phase 5) a `CustomerRequest` of kind BOOKING. The Reservations page (`platform_views.booking_requests`) confirms or declines these lead details. Nothing knows about tables or time | Keep as the *request* path; add a real reservation engine and a safe conversion from requests |
| Customer requests | `CustomerRequest` has statuses REQUESTED to ACCEPTED, with `external_ref` reserved for Phase 6 | Link `CustomerRequest` to the new `Reservation` (FK) and convert transactionally |
| Menu and products | Knowledge Centre PRODUCT and PRICING entries (text plus a JSON `data` field: price as a string, `specs`, `variants`). Phase 5 publishes them as a catalogue. There are no modifiers, allergen structure, availability schedule, stations or exact decimal prices | **Build** a dedicated menu, with a one-time *import from catalogue* so nothing is retyped |
| Booking Agent | It does not exist. The receptionist and the sales agent hold `create_reservation_request` | **Build** a `booking` AgentSpec in the existing registry, plus restaurant tools |
| AI tools | `tools/registry.py` holds strict schemas, risk levels, roles, idempotency and industry filters; `tools/engine.py` handles approvals, `TOOL_CAPABILITY` and audit (`ToolExecution`) | Reuse; register new tools |
| Locations and departments | `BusinessLocation` (with `hours` and `timezone`), `Department` (with a `config` JSON), `DepartmentMembership` (MEMBER or MANAGER) and `MemberAccess` (location and department scope). `platform/access.Scope` exposes `records_q()` and `can_see()` | Reuse: every restaurant record carries `location`; staff duties come from departments (§5) |
| Customer pages | Phase 5 public page, forms (including the `table` template), portal, `CustomerAccess` tokens and `CustomerNotification` | Extend with Menu, Reserve and Order sections, plus reservations and orders in the portal |
| Flutter navigation | The server-driven `navigation.build()` (item ids that clients map to screens). Phase 5 customer mode is in `screens/customer/` | Add items `restaurant`, `kitchen`, … and screens for them |
| Web workspace navigation | `receptionist.html` with `navShows(id)` and `pageNav` | Add a "Restaurant" group |
| Notifications | `experience/notifications.py`: idempotent `CustomerNotification` rows with true statuses, delivered through the Phase 4 adapters. Staff push notifications through `tasks.send_priority_push_notification` | Reuse, adding new events |
| Realtime | `interaction/consumers.DashboardConsumer` exists but is **not mounted**: `asgi.py` serves HTTP only | Mounting websockets is a deployment change, so the KDS uses short **polling** against a cheap `changes since` endpoint (the spec allows a polling fallback). No new realtime stack |
| Capabilities | `restaurant_menu` (partial), `restaurant_reservations` (request_only, depends on `ai_actions`), `restaurant_orders` (planned, so never entitled) | Add `restaurant_operations`; set `restaurant_menu` to available and `restaurant_orders` to partial |
| Analytics | `platform/dashboard.reservation_requests` reads lead details | Add restaurant analytics from the new records |
| Payments | Nothing exists | Build a payment *state* model only, with offline payments recorded by staff. No provider |

## 2. Missing capabilities (what genuinely has to be built)

1. Structured restaurant settings:
   - currency, time zone and tax;
   - service periods;
   - closures and special hours;
   - booking policy numbers.
2. Menus:
   - menus, categories, items, modifier groups and options;
   - allergen and dietary structure;
   - availability (status, pause until, service periods);
   - stations.
3. Dining areas, tables and table combinations.
4. A reservation domain:
   - the lifecycle and its history;
   - the availability engine;
   - allocation with concurrency protection;
   - a waitlist.
5. Dining sessions (walk-ins and seated reservations).
6. Orders:
   - lines with modifier snapshots;
   - a decimal pricing engine (discounts, tax, service charge);
   - the lifecycle and history;
   - idempotency.
7. A kitchen display (station tickets).
8. A payment state model with an offline-payment record.
9. Restaurant staff duties derived from existing departments.
10. AI tools and a Booking agent.
11. Restaurant analytics.

## 3. Proposed architecture

A new package, `receptionist/restaurant/`, holds services only, in the same style as `experience/`:

| Module | Responsibility |
|---|---|
| `settings.py` | Configuration, validation, clock (business-local time) |
| `menu.py` | Menu CRUD, availability evaluation, public menu, import from catalogue |
| `tables.py` | Areas, tables, combinations, table status machine |
| `availability.py` | Slot generation and allocation (pure functions plus queries) |
| `reservations.py` | Create, transition, reschedule, cancel, convert from `CustomerRequest`, waitlist |
| `sessions.py` | Walk-ins, seating, moving, releasing |
| `pricing.py` | Decimal pricing; no float anywhere |
| `orders.py` | Create, submit, lifecycle, kitchen tickets, payments |
| `permissions.py` | Staff duties (§5) |
| `notify.py` | Customer events through `experience.notifications` |
| `stats.py` | Analytics |

Views go in `restaurant_views.py` (a workspace mixin on `BusinessViewSet`, as Phase 5 did) and the public and portal routes in `experience_urls.py`. The AI tools go in `tools/restaurant_tools.py`.

## 4. Model relationships

```
Business ─1:1─ RestaurantSettings (currency, tax, service charge, policy numbers, modes)
   │
   ├─ ServicePeriod (location?, days[], start, end, reservable, max_covers, menu?)
   ├─ RestaurantClosure (location?, date, closed | special hours, note)
   │
   ├─ Menu (location?, name, visible, sort) ─ MenuCategory ─ MenuItem
   │        MenuItem: price Decimal(12,2), allergens[] + allergens_known, dietary[],
   │                  status AVAILABLE|UNAVAILABLE, paused_until, periods M2M, station?, image(PublicImage),
   │                  source_entry → KnowledgeEntry (import provenance)
   │        ModifierGroup (item, name, min, max, required) ─ ModifierOption (name, price_delta, available)
   ├─ KitchenStation (location?, name)
   │
   ├─ DiningArea (location, name, visible, active) ─ RestaurantTable (number, min/max seats, status, active)
   ├─ TableCombination (location, name, tables M2M, min/max seats)
   │
   ├─ Reservation (location, customer?, conversation?, customer_request?, reference, date, start_at, end_at,
   │               party_size, service_period?, status, source, contact fields, notes, created_by, confirmed_by)
   │      ├─ ReservationTable (reservation, table, start_at, end_at, active)   ← the allocation
   │      └─ ReservationEvent (history)
   ├─ WaitlistEntry (location, customer?, name, contact, party, preferred time, status, position, outcome)
   ├─ DiningSession (location, reservation?, customer?, party, tables, seated_at, ended_at, status)
   │
   └─ Order (location, number, type, customer?, session?, reservation?, status, payment_status, money Decimals,
             idempotency_key, source, notes)
          ├─ OrderLine (menu_item?, snapshot name/price, qty, modifiers JSON snapshot, line_total, station?, kitchen_status)
          ├─ OrderEvent (history)
          └─ PaymentRecord (method OFFLINE_CASH|OFFLINE_CARD|…, amount, recorded_by, verified, reference)
```

Every row carries `business`, and the operational rows also carry `location` (nullable only where a business has no locations). Customers are the existing `Customer` model, so there is no second customer table.

## 5. Permission design

There is no new user system. Duties are derived from what already exists:

| Who | Duties |
|---|---|
| OWNER or ADMIN | Everything: `configure`, `menu`, `front`, `service`, `kitchen`, `payments`, `reports` |
| Manager of a department whose `config.restaurant_role` is set | Everything except billing-like owner settings (`configure`, `menu`, `reports`, and all operational duties) |
| MEMBER in a department with `config.restaurant_role` | FRONT_OF_HOUSE gives `front`, `service` and `payments`. SERVICE (waiter) gives `service`. KITCHEN gives `kitchen` and `menu_availability` |
| MEMBER with no restaurant department | `front`, `service`, `kitchen`, `menu_availability` (today's rule: members do the work until an owner restricts them). Not `configure`, `menu`, `payments` or `reports` |

- **Location scope** (`MemberAccess`) applies to every restaurant query via `Scope.can_see_location`.
- **Enforcement:** each endpoint calls `permissions.require(user, business, duty, location)`. Hiding buttons is only cosmetic.

## 6. API design (summary)

- **Workspace:** `/api/receptionist/businesses/<id>/restaurant/…`
  - `settings`, `service-periods`, `closures`
  - `menus`, `menu-categories`, `menu-items`, `modifier-groups`, `stations`, `menu/import-catalogue`
  - `areas`, `tables`, `tables/<id>/status`, `combinations`, `floor`
  - `availability`
  - `reservations` (create, transition, reschedule, assign tables), `requests/<id>/convert`
  - `waitlist`, `walk-ins`, `sessions`
  - `orders`, `orders/<id>/transition`, `orders/<id>/payments`
  - `kitchen` (tickets, with a `since` parameter for polling), `kitchen/lines/<id>`
  - `analytics`, `me` (the duties of the signed-in user)
- **Public:** `/api/public/b/<slug>/menu/`, `availability/`, `reservations/`, `orders/`, `orders/quote/`. **Portal:** `portal/reservations/<ref>/`, `portal/reservations/<ref>/cancel/` and `portal/orders/<number>/`.

## 7. Operational workflows

- **Reservation (customer):**
  1. Request available times (engine).
  2. POST a chosen slot.
  3. In one transaction: lock the location's tables, then allocate. Policy `auto_confirm` decides between CONFIRMED and PENDING (unconfirmed, tables held). If allocation fails the reservation is not created and other slots are returned.
- **Reservation (staff):** the same engine. Staff may override a table choice, but never into a conflict.
- **AI:** `check_table_availability`, then `create_reservation`, which runs the same service. The AI says "confirmed" only when the tool result says CONFIRMED.
- **Walk-in:**
  1. Find free tables for now.
  2. Start a dining session; the table becomes OCCUPIED.
  3. End the session; the table moves to CLEANING, then AVAILABLE.
- **Order:**
  1. Quote (pricing engine).
  2. Submit with an idempotency key.
  3. ACCEPTED, then IN_PREPARATION. Kitchen line statuses roll up: the order is READY when every line is ready.
  4. SERVED or COLLECTED, then COMPLETED.
  5. Payment state is separate.
- **Conversion:** a Phase 5 `CustomerRequest(kind=BOOKING)` becomes a `Reservation` in one transaction. The request is linked and moved to ACCEPTED only when the reservation is CONFIRMED. History is kept.

## 8. Concurrency strategy

- Allocations are rows in `ReservationTable(table, start_at, end_at, active)`.
- Before allocating, `SELECT … FOR UPDATE` locks the location's table rows, in a stable order (by id). Two bookings for the same location are therefore serialised, and the overlap check plus insert run inside that lock.
- On PostgreSQL an **exclusion constraint** (`btree_gist`, `EXCLUDE USING gist (table_id WITH =, tstzrange(start_at, end_at) WITH &&) WHERE active`) makes a double booking impossible even if code is wrong. The migration adds it only on PostgreSQL. SQLite relies on the lock-free serialised check, since SQLite serialises writers anyway.
- Dining sessions use the same `ReservationTable` rows (`kind=SESSION`), so walk-ins and reservations cannot overlap either.
- There are concurrency tests with real threads on PostgreSQL: N parallel bookings for one table, exactly one succeeds.

## 9. Migration strategy

- New models in additive migrations: `0036_m12_restaurant` and `0037`, the PostgreSQL-only exclusion constraint via `RunSQL` with a reverse.
- `CustomerRequest.reservation` is a nullable FK.
- No existing data is rewritten. Conversion from requests is an explicit staff action.

## 10. Dependencies and risks

| Risk | Mitigation |
|---|---|
| Scope is very large | Backend and tests first, then web, AI, Flutter, docs. Anything partial is labelled partial |
| Time zones | All times are stored as aware UTC datetimes and computed in the location's time zone, falling back to the business's (`profile.timezone`) |
| Money | `Decimal` with explicit quantisation (ROUND_HALF_UP to 2 places); currency on the order |
| No realtime | Polling every 5 to 10 seconds. Mounting Channels is a deployment decision |
| AI over-claiming | Tool results carry `confirmed: true` only from the service; the customer-message hints and the existing refusal path are reused |
| Payments | No provider is connected. PAID only through a staff-recorded offline payment (audited) |
| Notifications | Customer events go through `CustomerNotification` (true statuses); providers still await credentials |
