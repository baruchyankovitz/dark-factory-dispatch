# Stage 1 acceptance map (dispatch: one order per courier)
`C` = critical. Worst-case lines follow each limit.

## Global rules (§1)
- S1.1 C At most one courier per order, dispatched once (also under concurrency/retries).
- S1.2 C A courier carries at most one order at a time (never dispatched while to_pickup/to_dropoff).
- S1.3 C Dispatch names an idle courier + accepted, undispatched order.
- S1.4 C No response leaves a courier idle while an accepted order is undispatched past its promised_by (check after every response; ticks must dispatch).
- S1.5 C Delivered price split exactly once; parts sum to price.
- S1.6 Integer seconds, integer agorot, no floats in output.
- S1.7 Menus/payments etc. out of scope; referenced restaurants/couriers/customers exist.
## Delivery (§2)
- S1.8 Dockerfile + RUN.md; image builds with network at build, starts with -e PORT=<port>, no manual setup, no runtime outbound network (no downloads at start).
- S1.9 C Healthy (`GET /health` 200) within 60 s of start. Worst: cold start with a large persisted state (5,000 orders, many idem keys).
- S1.10 C Concurrency up to 50 in flight; per-request timeout 1 s (10 s for reset/import). Worst: 50 concurrent POST /orders at 5,000-order/200-courier scale; dispatch/placement decision must stay well <1 s at 200 couriers x queue sizes; GET /orders/ledger paging at 5,000 entries.
- S1.11 C Memory <=3 GiB, 2 vCPU. Worst: 300 restaurants, 200 couriers, 5,000 orders, all idempotency responses retained.
- S1.12 C State persists across container restart incl. SIGKILL: every response sent stays true (durable before responding: orders, dispatches, couriers, ledger, max `at`, idempotency responses). Worst: kill -9 immediately after a response, mid-burst of concurrent requests.
- S1.13 Data volume up to 300 restaurants, 200 couriers, 5,000 orders/day.
## Time and map (§3)
- S1.14 C `at` int >=0 on every state-changing request; time taken from `at`, never the clock.
- S1.15 C `at` < highest accepted at => 409 stale_time, nothing changed. Highest at rises only on 200/201. (Refusals e.g. 409 no_capacity/wrong_state do not raise it; equal at is fine.)
- S1.16 Locations {x,y} ints 0..399; travel = 20*(|dx|+|dy|).
- S1.17 Courier travels straight; takes exactly that long.
## Runtime contract (§4)
- S1.18 GET /health 200 when ready.
- S1.19 Error body {"error":{"code","message"}} with spec status.
- S1.20 422 validation_failed: malformed body, missing field, wrong type (incl. bool as int, float), out of range, unknown restaurant_id in body, unknown extra field in body or nested object (location).
- S1.21 Unknown path id => 404 not_found.
- S1.22 C Check order, first failure wins: token(401) -> permission(403) -> path ids(404) -> body(422) -> idempotency-key repeat/reuse(§10) -> stale_time(409) -> state (409 no_capacity/wrong_order/wrong_state/not_ready).
- S1.23 POST /_test/reset replaces all state, 204; invalid body 422 and changes nothing; after reset max at=0, all couriers idle at seeded location, no orders (also clears idempotency keys).
- S1.24 Ids and tokens unique non-empty strings (reset validates; duplicates => 422).
## Callers (§5)
- S1.25 Bearer token on all but /health and /_test/*; missing/unknown => 401 unauthenticated.
- S1.26 Known but not allowed => 403 forbidden: customer may POST /orders, GET own orders; courier own reports + own courier record; ops ticks + read all orders/couriers/summary/ledger. (A courier reading another courier: 403 or 404 per ruling R3.)
- S1.27 Another customer's order => 404 for a customer.
## Orders (§6)
- S1.28 POST /orders: price int 1000..100000, dropoff valid loc, restaurant_id, at; 201 {order,dispatches}; order has all listed fields; status placed; courier_id/dispatched_at/picked_up_at/delivered_at null; customer_id from token.
- S1.29 ready_at = placed_at + prep_seconds.
- S1.30 promised_by = ready_at + travel(restaurant,dropoff) + 900.
- S1.31 status in placed|dispatched|picked_up|delivered; if the placing response dispatches it, order in it shows dispatched (with courier_id, dispatched_at=at).
- S1.32 Refusal 409 no_capacity creates nothing (and, per S1.15, does not raise max at); service's own decision.
- S1.33 GET /orders/{id} returns order object (customer own, ops any).
- S1.34 GET /orders (ops): {"orders","has_more"}, ordered by placed_at then order_id (string compare); params status, limit 1..200 default 50, after (known order_id); unknown status / bad limit / unknown after => 422. `after` = items strictly after that order in the order. Worst: 5,000 orders paged at limit 1 and 200; order_ids that compare differently as numbers vs strings ("10" < "9").
## Couriers (§7)
- S1.35 GET /couriers/{id} shape {courier_id,status,location,order_id,delivered_count}; location = last report location or seed; order_id null when idle.
- S1.36 POST reports: picked_up allowed when to_pickup for this order and at>=ready_at: order picked_up, picked_up_at=at, courier to_dropoff located at restaurant.
- S1.37 delivered allowed when courier to_dropoff for this order: order delivered, delivered_at=at, courier idle at drop-off, delivered_count+1, split (§9) recorded.
- S1.38 Refusal order (nothing changes): wrong_order (not courier's current order, unknown id, courier with no order) -> wrong_state -> not_ready. All 409.
- S1.39 Success 200 {"courier":{...},"dispatches":[...]}; the courier shown reflects this response's own dispatches (e.g. delivered then immediately to_pickup).
- S1.40 Courier app behaviour assumed (leaves at dispatch at, waits until ready_at, etc.); service does not simulate time.
## Dispatches (§8)
- S1.41 C Dispatches only in `dispatches` of 201/200 from POST /orders, report, tick. Element {courier_id,order_id}.
- S1.42 POST /ticks (ops) {"at"} -> 200 {"dispatches":[...]}; valid at any at (subject to stale_time).
- S1.43 Dispatch effective at request at: order dispatched, courier_id, dispatched_at=at; courier to_pickup with order_id.
- S1.44 C Courier that reports delivered is idle at once and may be dispatched in the same response.
- S1.45 C One response never names a courier or order twice.
## Money (§9)
- S1.46 C split: restaurant=floor(price*70/100); courier=min(600+10*blocks, price-restaurant); platform=rest. blocks = Manhattan restaurant<->dropoff.
- S1.47 GET /ledger (ops): {"entries","has_more"}, one entry per delivered order in order delivered reports were accepted; limit (1..200, default 50) and after (order_id; must be a ledger entry? see R4); entry shape per spec.
- S1.48 Value table (§9) incl. late<=0, partial, >1800 negative floor(price/2), undelivered past promised_by+1800 => -floor(price/2) (fixed once past, even if delivered later), refused 0.
- S1.49 GET /summary (ops): {at,accepted,delivered,value,restaurant_total,courier_total,platform_total}; at = highest accepted at; value over accepted orders per table as of that at; totals sums over ledger.
## Retries (§10)
- S1.50 C Idempotency-Key header (1..200 chars) required on POST /orders, reports, ticks; missing/invalid => 422.
- S1.51 C Keys scoped per caller. Same key + same body => identical first response (status+body), nothing changes; includes refusals (409 no_capacity) and... (see R5 for other errors).
- S1.52 C Same key with different body or different path => 409 idempotency_key_reuse.
- S1.53 C Repeat recognised before stale_time check.
- S1.54 C Repeat recognised after restart (persisted).
## State transfer (§11)
- S1.55 GET /_test/export returns JSON with restaurants, couriers, customers, tokens, orders, ledger, max at, idempotency responses; POST /_test/import restores -> 204; behaves as exporter afterwards (incl. idempotent replays, subsequent dispatch decisions equal).
- S1.56 Import of a foreign/invalid document => 422, nothing changed. Persisted after import (restart).
## Starting policy / value (§12)
- S1.57 Policy is a starting point not a requirement. Score (30% of rubric): mean value of 3 held days vs starting policy (zero) to all-on-time (100). Measured stage.

## Rulings
- R1 (S1.15) Equal `at` is accepted; "highest at" updates on 200/201 only. Reset => 0.
- R2 (S1.22) Idempotency repeat check happens after body validation: a repeat's body is by definition valid, so a repeat of a 422'd request is not stored (errors other than the cached ones are not cached). Chosen reading: only 200/201 and 409 no_capacity responses are stored/replayed. Same key with different body still 409 idempotency_key_reuse only if the key is stored.
- R3 (S1.26) Courier reading another courier's record: 403 forbidden. Customer GET /couriers: 403. Courier/ops/customer on wrong endpoint: 403. Courier POSTing reports to another courier's path: 403 (permission before path ids). Unknown courier id in path with courier token: 404 only if the caller is that-kind-permitted... ruling: courier token on unknown/other id => 403; ops on unknown id => 404.
- R4 (S1.47) `after` on ledger must be an order_id present in the ledger, else 422; entries strictly after it.
- R5 (S1.51) SUPERSEDED by R11.
- R11 (S1.51, MAP-REVIEW #2) Stored and replayed with the first status+body: 200/201 and every state refusal decided after the stale_time check (409 no_capacity, wrong_order, wrong_state, not_ready). NOT stored: 401/403/404/422, 409 stale_time, 409 idempotency_key_reuse. Replaying a stored refusal at a later `at` returns the stored response, changes nothing, and does not raise max at. R2's storage clause is superseded likewise.
- R6 (S1.4) On every state-changing response, after applying the event, the service dispatches so that no idle courier is left while an accepted undispatched order is past promised_by; implementer may dispatch more eagerly (policy §12 dispatches each idle courier with a queue at every request).
- R7 (S1.48) "latest at" = max accepted at; summary value counts undelivered overdue orders at -floor(price/2) when max at > promised_by+1800.
- R8 (S1.28) price must be a JSON integer (reject bool, float, even 8400.0); `at` likewise.
- R9 (S1.3) Order may be dispatched on the placing response before ready_at; courier then waits.
- R10 Seats must not read the held-day simulator beyond using sim/world.py as a guide (stage 1 only).
