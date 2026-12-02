# Stage 4 acceptance map (dispatch: cancellations, offline couriers, undo, two-restaurant orders)
`C` = critical. All stage-1/2/3 requirements (plan/stage-N/map.md S<N>.*) hold except as listed under Changes. Section refs §n are stage-1.md.

## Cancellations
- S4.1 C `POST /orders/{id}/cancel` customer, body {"at": int}; needs Idempotency-Key and follows §10 (replay same response; same key different body => per §10). Another customer's order => 404 not_found.
- S4.2 C Order `placed` => becomes `cancelled`, cancelled_at = at; 200 {"order","dispatches","routes"} (dispatches made as for any response).
- S4.3 C Any other status (dispatched, picked_up, delivered, cancelled) => 409 too_late, nothing changes. (An order with one of two pickups reported counts as picked up => too_late.)
- S4.4 C `cancelled` fifth status; order gains `cancelled_at` (null unless cancelled; in as_of reads also null when cancelled after as_of — and then the order shows as it stood: placed).
- S4.5 C A cancelled order is never dispatched; value 0 even if already counted lost; does not count for invariant 4.
- S4.6 C GET /orders status=cancelled filter works; GET /summary gains `cancelled` (count); `accepted` still counts them; as_of: cancelled counts orders cancelled by then; a later-cancelled order is valued as it stood then.
  - Worst: cancel of an order already past promised_by+1800 (counted lost) then summary value; cancel + as_of reads before/after; cancel replay with same key.
## Offline
- S4.7 C `POST /couriers/{id}/reports` {"event":"offline","at"}; with order_id => 422 validation_failed. Never late: at < highest accepted at => 409 stale_time. (Plus normal courier validation/404.)
- S4.8 C Courier offline for rest of day; courier record gains boolean `offline`. Second offline => 409 wrong_state.
- S4.9 C Every order courier holds with nothing picked up (no pickup reported, for two-restaurant: neither) goes back to `placed`: courier_id, dispatched_at null; stops leave route; may be redispatched to another courier.
- S4.10 C Courier keeps the other orders it holds (any pickup reported) and finishes its route; reports from it still accepted.
- S4.11 C No dispatch names an offline courier; invariant 4 does not count one. Invariant 1: order dispatched to at most one courier at a time; a dispatch names a `placed` order.
- S4.12 C Response 200 {"courier","dispatches","routes"}; offline courier has not left yet so remaining stops may be reordered in it (its route after the response holds only kept orders' stops).
  - Worst: offline with full capacity of unpicked orders, then dispatches in the same response; offline right after a stop report; offline for courier holding 4 orders with one picked up.
## Undo
- S4.13 C `{"event":"undo","order_id","at"}`; at < highest accepted at => 409 stale_time. Refusal order, each changes nothing: courier's last accepted report not picked_up/second_picked_up/delivered (incl. none, offline, undo) => 409 wrong_state; order_id not that report's order => 409 wrong_order. (Validation/404 checks before as in stage 2; order of stale_time vs these: stale_time first, as for other never-late events — ruling R3.)
- S4.14 C Undo restores: stop is first stop of the courier's route again; picked_up_at / second_picked_up_at / delivered_at null again with status that follows; delivered order held by courier again in its place in order_ids; its ledger entry removed; courier delivered_count decremented; order valued as not delivered.
- S4.15 C The `pay` the report added to orders on board is taken off again (stage-2 shared travel); courier located where it was before that report.
- S4.16 C Every order dispatched to the courier in that report's response or since goes back to `placed` (as offline).
- S4.17 C Courier on its way to the stop again: sets out at the undo's `at` from where it was before the report (eta/courier app/stage-3 departure); a new route for it must start with that stop. Courier apps/simulator: the stop is made after the undo.
- S4.18 C as_of: the stop was never made (as_of reads show the pre-report state for that stop for any as_of), everything else the undo changes it changes at its own at.
- S4.19 C Response 200 {"courier","dispatches","routes"}.
  - Worst: undo of delivered with later dispatches to that courier (several orders), then re-report; undo of second_picked_up; undo then summary/ledger/as_of consistency; chain deliver/undo/deliver; undo after late report.
## Two restaurants
- S4.20 C POST /orders optional `second_restaurant_id`; must name a known restaurant != restaurant_id, else 422 validation_failed (not string, same, unknown).
- S4.21 C Order gains second_restaurant_id, second_ready_at, second_picked_up_at (null for one-restaurant orders; as_of: second_picked_up_at null if after as_of).
- S4.22 C second_ready_at = placed_at + prep_seconds(second) or scheduled_for if scheduled; earliest scheduled_for still from first restaurant prep alone.
- S4.23 C ready = max(ready_at, second_ready_at); promised_by = ready + travel(restaurant, second, ready) + travel(second, dropoff, ready) + 900.
- S4.24 C Three stops pickup, second_pickup, dropoff; pickups in either order, dropoff after both. Dispatch appends pickup, second pickup, dropoff to route end. Capacity/room accounting per order as before.
- S4.25 C `picked_up` reports first restaurant stop, needs at >= ready_at, sets picked_up_at whether or not the second is done. New `second_picked_up` event, needs at >= second_ready_at, sets second_picked_up_at; courier located at that restaurant; stage-2 refusals apply to both (wrong_state, wrong_order, not_ready, stale_time...); at either pickup the courier app waits for that restaurant's ready time, as does eta; late second_picked_up follows stage-3 late picked_up rules.
- S4.26 C Status: `picked_up` once both pickups reported, else stays `dispatched`. Courier status `to_pickup` when first stop is either kind of pickup. An order with one pickup reported counts as picked up for cancel (too_late) and offline (courier keeps it).
- S4.27 C Money: on board from first pickup (either) until delivered; pay is its share of legs in that time. restaurants=floor(price*70/100); second_restaurant=floor(restaurants/2); restaurant=restaurants-second_restaurant; courier=min(600+pay, price-restaurants); platform=price-restaurants-courier. Ledger entry gains second_restaurant_id, second_restaurant (null, 0 for one-restaurant); summary restaurant_total sums both parts.
  - Worst: two-restaurant order with pay over cap, odd restaurants amount, second pickup after dropoff stop of another order, undo of second_picked_up, eta with different ready times.
## Upgrades
- S4.28 C POST /_test/import accepts exports of any earlier stage (1,2,3): no cancelled, no second restaurant, no offline courier; response completed before the export repeated exactly (status+body, no new keys). Stage-4 export round-trips (cancelled_at, offline, second pickup data, undo history: last accepted report per courier, ledger). SIGKILL persistence covers all new state. Worst: stage 1/2/3 exports mid-day.
## Console
- S4.29 `orders-status` sixth option `cancelled`; `courier-{id}-route` shows `second_pickup o4`; `summary-cancelled` shows summary cancelled. All earlier console elements hold.
## Starting policy
- S4.30 Measured stage. Policy = stage-3 policy plus six changes (quoted in handoff): two-restaurant orders tried with pickups adjacent in either order; cancelled leaves plan; offline: plan keeps only held orders, displaced orders tried in other plans earliest promised_by first, unplanned where refused; offline plan takes no new order; after undo plan starts with stop taken back and loses orders returned to placed, each re-tried in every plan earliest promised_by first; undispatched order past promised_by goes to idle on-shift non-offline courier, lowest id.

## Changes from the previous stage
- C1 §1 Invariant 1 "an order is dispatched to one courier" -> at most one at a time; a dispatch names a `placed` order (S4.11). (Inv 3/4 unchanged except offline/cancelled excluded, S4.5, S4.11.)
- C2 Order statuses 4 -> 5 (`cancelled`); summary/filters/console extended (S4.4-6, S4.29).
- C3 Courier `status`/stops: `to_pickup` for either pickup kind; stage-2 route stop kinds gain `second_pickup` (S4.24-26).
- C4 S3.4 promised_by = ready + travel(dropoff) + 900 -> for two-restaurant orders per S4.23 (one-restaurant unchanged).
- C5 S2 money: restaurant share split between two restaurants; ledger and restaurant_total (S4.27). S2 "on board" begins at first pickup of either kind.
- C6 S2.22/S3.25 import: also accepts stage-3 exports (S4.28) — C CROSS-STAGE: "`POST /_test/import` also accepts a document exported by the service of any earlier stage. No order in it is cancelled or has a second restaurant, and no courier is offline. A response completed before the export is repeated exactly as it was." (critical, = S4.28).
- C7 Courier record gains `offline`; reports gain events offline, undo, second_picked_up (stage 1-3 "events" lists extend). Stage-3 "late report" S3.15 does not apply to offline/undo (never late).
- C8 S3.27 policy replaced by S4.30 (stage-3 policy + changes).
- C9 Stage-3 S3.22 eta/departure: undo sets departure at undo's at from pre-report location (S4.17); both pickups waited (S4.25).
Everything else stays by reference; every S2/S3 limit (<1 s, concurrency, SIGKILL) covers the new state.

## Rulings
- R1 (undo "last accepted report") = the courier's last accepted report of any event (picked_up, second_picked_up, delivered, offline, undo). After an undo, last report is `undo` => a second undo is 409 wrong_state. A refused report is not "accepted".
- R2 (undo location) "where it was before that report" = the location the courier had just before the undone report was accepted (record location, which for a late report is as stage 3 located it). Implementers keep per-report undo records (location, previous last-report, pay added per order, dispatches in response and since).
- R3 (undo checks order) validation 422 / 404 courier first, then stale_time, then wrong_state, then wrong_order (spec lists the last two "in this order"; stale_time stated before). Offline: 422 (order_id present), 409 stale_time, 409 wrong_state(second offline).
- R4 (undo "since") orders dispatched to the courier in that report's response or any later response go back to `placed` even if one of them has had its pickup reported — impossible: after the undone report the courier's last accepted report is that report (else undo is refused), so none has a pickup reported. Hence all such orders are unpicked.
- R5 (undo highest accepted at) an accepted undo/offline at raises the highest accepted at like any accepted report; an undo does not lower it. The undone report's `at` stays in highest.
- R6 (offline, "idle or right after stop") the app's constraint, service need not check; but offline of a courier holding picked orders is allowed in any state; second offline 409.
- R7 (cancelled order value) value 0 even if counted lost; summary "accepted" includes it, invariant 4 excludes it; cancelling frees capacity on courier? a placed order is not held, so no.
- R8 (as_of + cancel) a read as_of before cancelled_at shows the order `placed` with cancelled_at null; as_of >= cancelled_at shows cancelled with cancelled_at.
- R9 (two-restaurant, `dispatched` status) order stays `dispatched` after the first pickup; picked_up_at is set on first pickup report, `picked_up` status only when both done; eta stays non-null while dispatched/picked_up; delivered requires both pickups reported (else 409 wrong_state per S2 delivered-before-pickup refusal).
- R10 (two-restaurant scheduled) second_ready_at = scheduled_for; ready = max = scheduled_for; promised_by uses the two legs at ready.
- R11 (offline response routes) courier keeps route with only kept stops, reordered as policy wishes; response `dispatches` may reassign the freed orders to others.
- R12 (REVISED after MAP-REVIEW) §10 applies to POST /couriers/{id}/reports, so offline and undo (and second_picked_up) carry an Idempotency-Key like every report (missing/invalid => 422, replay per §10), as stage 3 already does; cancel requires one and replays per §10.
- R13 (MAP-REVIEW) a refused order is never created (§6), so cancel of its id is 404 not_found; `too_late` covers dispatched, picked_up, delivered, cancelled.
