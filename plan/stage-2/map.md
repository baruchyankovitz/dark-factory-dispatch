# Stage 2 acceptance map (dispatch: routes, reading the past, console)
`C` = critical. All stage-1 requirements (plan/stage-1/map.md, S1.*) still hold except as listed under Changes. Worst-case lines follow limits.

## Capacity
- S2.1 C Reset courier may carry `capacity` int 1..4 (bool/float/0/5/string => 422); absent => 1. Courier record shows `capacity`.
- S2.2 C A courier "holds" an order from dispatch until delivered. Invariant 2: holds <= capacity at all times (also across one response's multiple dispatches, under concurrency/retries).
- S2.3 C Invariant 3: dispatch names a courier holding < capacity and an accepted, undispatched order.
- S2.4 C Courier is `idle` iff it holds no order. Invariant 4 (S1.4: no idle courier left while an accepted order is undispatched past promised_by) unchanged; applies to couriers that are idle (hold nothing).
  - Worst: all couriers capacity 4 saturated; capacity 1 couriers; burst of orders at same `at`.
## Routes
- S2.5 C Route = ordered stops [{order_id, action: pickup|dropoff}]; exactly the stops held orders still need (pickup+dropoff for un-picked-up, dropoff for picked-up); pickup precedes dropoff of same order. Always true in every courier record and every response.
- S2.6 C A dispatch appends the order's pickup then dropoff to the END of the courier's route (before the response's `routes` replacement). One response may name a courier in several dispatches; never an order twice (S1.45 order part holds; courier-twice rule is relaxed).
- S2.7 C Every 200/201 response to POST /orders, report, tick carries `routes` array (may be empty) beside `dispatches`. Each item {courier_id, stops} replaces that courier's route; applied after the response's dispatches; names a courier at most once; must be a valid route (S2.5) for the orders the courier then holds. (Refusal 409 responses carry no routes requirement.)
- S2.8 C "On its way": from the moment a response leaves a courier with a route until it reports the route's first stop. While on its way, a new route must start with that same stop (so a route in a later response for it must keep its first stop first). Response to the courier's own report may reorder ALL remaining stops (it has not left yet).
  - Worst: courier with 4 orders mid-route while new orders arrive at ticks; insertion before the in-flight stop is forbidden; a report response that reorders.
- S2.9 Courier apps (replaces last paragraph of §7): idle courier stays; when a response gives it a route it leaves at that response's `at` for the first stop; reaches a stop `travel_seconds` after leaving; at pickup waits until ready_at; then reports; after the report's response it leaves at once at the report's `at` for the first stop of the route it now has; empty => idle. (Service does not simulate time; simulator does. Leg start location = previous stop / courier location.)
## Reports
- S2.10 C Report allowed when the reported stop is first stop of the courier's route (picked_up for pickup, delivered for dropoff); picked_up needs at >= ready_at. The stop leaves the route.
- S2.11 C Refusals, nothing changes, order: courier does not hold the order (incl. unknown id) 409 wrong_order; stop not first of route 409 wrong_state; picked_up before ready_at 409 not_ready. (Still after token/permission/path/body/idempotency/stale_time per S1.22.)
- S2.12 Success 200 {"courier","dispatches","routes"}; courier shown as this response's dispatches/routes leave it.
## Courier record / list
- S2.13 C Record {courier_id,status,location,order_id,delivered_count,capacity,order_ids,route}. order_ids = held orders in dispatch order; one response's dispatches in the order of its `dispatches`. route = current route. status idle (empty route) / to_pickup (first stop pickup) / to_dropoff (first stop dropoff); order_id = first stop's order or null.
- S2.14 GET /couriers (ops) -> {"couriers":[...]} every record in courier_id order (string order). Non-ops => 403, no token 401. Worst: 200 couriers.
- S2.15 location: last report location or seed (as S1.35); unchanged by dispatch.
## Shared travel
- S2.16 C courier part = min(600 + pay, price − restaurant). restaurant=floor(price*70/100), platform = remainder (§9 otherwise unchanged); parts sum to price.
- S2.17 C pay = sum over legs where the order is on board of floor(10*blocks/n), n = orders on board when courier leaves for that stop; leg = trip stop->next stop (blocks Manhattan between the two stop locations: restaurant location for pickup, dropoff location for dropoff); on board from the pickup stop until its dropoff stop (the leg arriving at the pickup: order not on board; the leg arriving at its dropoff: on board). Leg's n counts orders on board at departure; trip with none on board pays nothing. A courier's first leg from its idle location to first pickup pays nothing (n=0). Ledger entries/summary totals use this.
  - Worst: capacity 4, 4 orders on board, blocks not divisible by n (floor per order); long legs capped by price−restaurant.
## Reading the past
- S2.18 C GET /orders/{id} and /summary accept `as_of`: int 0..highest accepted at; else (non-int, negative, > highest accepted at, empty, float, bool-like) 422 validation_failed, checked after the order id (404 first) in path. Permissions as before (customer sees only own order via as_of; /summary ops only).
- S2.19 C With as_of: state as of everything that happened at or before as_of in order of occurrence, nothing later. Order placed after as_of => 404 not_found.
- S2.20 C Order as_of: dispatched_at/picked_up_at/delivered_at null if after as_of; courier_id null if not dispatched by then; status derived from those fields. Events at exactly as_of count. Multiple events at the same `at` all count (they happened at/before).
- S2.21 C Summary as_of: at = as_of; accepted = orders placed by then; delivered and three totals = orders delivered by then; value (§9) as of as_of: delivered if delivered by then; undelivered past promised_by+1800 if as_of > promised_by+1800 and not delivered by then (refused orders 0). as_of omitted = stage-1 behaviour. Must survive restart (history persisted). Worst: 5,000 orders, as_of queries at every minute of the day, 50 concurrent; must stay < 1 s.
## Upgrades
- S2.22 C POST /_test/import accepts a document exported by the stage-1 service: couriers capacity 1, no routes/order_ids in it; derive route/holds from current order states (held dispatched/picked_up orders: dispatched -> pickup,dropoff; picked_up -> dropoff); day continues from where export left it; a response completed before export (idempotency) is repeated exactly as it was (status+body, with no `routes` key added). Stage-2 export/import round-trips too (S1.55). as_of history for imported orders uses their recorded times.
  - Worst: stage-1 export with mid-day state (to_pickup/to_dropoff couriers, 5,000 orders, many idem keys).
## Console
- S2.23 C GET /console serves a page from the service itself, loads nothing from any other host (no CDN, fonts, external scripts/css/img). SSR or CSR both fine. No auth needed to fetch the page (token entered in page). Content-type text/html.
- S2.24 C Exposes data-testid attributes exactly as the spec table: console-token (text input), console-open, console-refresh, console-error, summary-at/-accepted/-delivered/-value (plain decimal integers), couriers (container; children are courier rows in courier_id order), courier-{id}, courier-{id}-status, courier-{id}-load ("1/2"), courier-{id}-route ("pickup o4 > dropoff o4", empty for idle), orders-status (select with 5 options: "" and four statuses), orders (children: first 50 of GET /orders with chosen status, in order), order-{id}, order-{id}-status, order-{id}-courier (empty when none).
- S2.25 C console-open reads the day with the token in console-token and shows it. Wrong/empty token (not the ops token): console-error visible with message and NO part of the day shown (also after a previously valid open: stale data must be removed). Correct: error absent or hidden. Before console-open succeeds: no summary, courier or order shown (no summary-*, courier-*, order-* elements populated).
- S2.26 console-refresh re-reads, keeping the token and the order filter. orders-status change filters orders. `couriers` container children only the courier rows (no extra child elements). Worst: 200 couriers, 5,000 orders (only first 50 shown); courier id characters in testids.
- S2.27 (App quality 20%) UI coherent, responsive, presentation-ready, clear states (empty, loading, error, filter); maintainable code.
## Starting policy
- S2.28 Policy is a starting point (zero mark of score). Measured stage. Policy text pasted in handoff; implementer builds it exactly as the reference revision; optimizer improves it.

## Changes from the previous stage
- C1 §1 Invariant 2 "a courier carries at most one order" -> holds at most `capacity` orders. (S1.2 replaced by S2.2.)
- C2 §1 Invariant 3 "idle courier + accepted order" -> courier holding fewer than capacity (S1.3 replaced by S2.3). S1.4 applies to couriers that hold nothing (idle).
- C3 §7 courier record gains capacity/order_ids/route; status/order_id derived from route (S1.35 extended, S2.13). `order_id` for a courier with several orders = first stop's order.
- C4 §7 last paragraph (courier leaves at dispatch) replaced by "What the courier apps do" (S1.40 replaced by S2.9).
- C5 §7 report rules: wrong_order = courier does not hold the order; wrong_state = stop not first of route (S1.36-38 replaced by S2.10-S2.12). Report response gains `routes`.
- C6 S1.45 "never names a courier twice" relaxed: a courier may be named in several dispatches; order still never twice. S1.41/S1.42: ticks, orders and reports responses all carry `routes`.
- C7 §9 courier part `10 × blocks` -> shared travel (S1.46 replaced by S2.16/S2.17).
- C8 §12 policy (queue) replaced by plan-of-stops policy (S1.57 -> S2.28).
- C9 S1.49 / S1.33 gain `as_of`.
- C10 S1.55/S1.56 (import) must also accept stage-1 exports (S2.22) — CRITICAL cross-stage: "Upgrades: POST /_test/import also accepts a document exported by the stage-1 service. Every courier in it has capacity 1, and the day continues from where the export left it. A response completed before the export is repeated exactly as it was." = S2.22 (critical).
- C11 S1.12/S1.54 persistence (SIGKILL) now covers routes, holds, leg/pay history, as_of history.
Everything else in S1.* stays by reference (S1.1, 1.5, 1.6, 1.8-1.34, 1.47-1.48, 1.50-1.54 etc.). S1.5/S1.46 "parts sum to price" holds under S2.16.

## Rulings
- R12 (S2.18) as_of "highest accepted at" = max accepted at at the time of the request (as S1.15). as_of equal to it is valid; larger => 422. Order id 404 precedes as_of 422; permission 403 precedes both. Repeats (`as_of=` param twice) => 422. Customer: GET own order with as_of allowed; /summary with as_of ops only.
- R13 (S2.17) Pay legs: every trip from stop to stop of the courier, including from its location to its first stop. Orders "on board when the courier leaves" = those picked up and not yet delivered at the departing stop (after the stop's action). So at leg departing from stop P (a pickup of order A), A is on board; at leg departing from dropoff of B, B is no longer on board. A leg from idle location to first pickup: n = 0, pays nothing. Pay accumulates per order across its on-board legs; stored at delivery (ledger entry at delivery uses pay known then — all legs of the order are complete by its delivery).
- R14 (S2.7) A route in a response for a courier holding no orders must be empty (or omitted). Routes arrays list only changed/rewritten couriers; implementer MAY omit unchanged ones but MUST include a courier whose route changed (a dispatch adds stops => its new full route must be included, otherwise the checker's route diverges). Safest: include a route for every courier whose route changed in the response.
- R15 (S2.8) "On its way" begins when a response leaves the courier with a route (dispatch response or a report response leaving it with a nonempty route) and ends when it reports that first stop. A courier that is on its way and receives an appended dispatch keeps its first stop. A courier idle (empty route) newly dispatched in the same response may get any order of its route (not yet on its way).
- R16 (S2.11) A report for an order held by the courier whose stop is not first (e.g. dropoff while pickup pending, or picked_up for an order that is held but later in the route) => wrong_state. wrong_order: order not held by the courier incl. unknown id and already delivered.
- R17 (S2.13) order_ids is the courier's held orders in dispatch order (removed at delivery); route holds stops; status from route as spec says.
- R18 (S2.22) Importing a stage-1 doc: couriers lack capacity => capacity 1; exported courier state to_pickup/to_dropoff -> route as in S2.22; hold order is the single order. Counts as "on its way" if it had a current order (it already left). Missing `routes`/pay history: pay for the one in-flight order = floor(10*blocks) legs from the restaurant to dropoff only when picked up; for a dispatched order not yet picked up, travel to the pickup is not on board. Delivered orders keep their stage-1 split (ledger as exported, not recomputed).
- R19 (S2.25) Console: CSR is fine. Wrong token must not retain old data. The `courier-{id}-load` shows held/capacity, e.g. "0/1".
- R20 (S2.1) `capacity` outside 1..4, or non-int (incl. bool/float) => 422 on reset.
- R21 Measured: the spec's stage-2 policy text is the zero mark. Idle-courier definition for the policy's "each courier with room" = holds < capacity.
- R14b (S2.7, MAP-REVIEW) Clarifies R14: a courier whose route changed in this response MUST appear in `routes`, including one that has just become idle (route non-empty -> empty): listed with empty `stops`. "Omitted" is allowed only for couriers whose route is unchanged by this response.
