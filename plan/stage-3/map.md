# Stage 3 acceptance map (dispatch: traffic, shifts, scheduled orders, delivery estimates)
`C` = critical. All stage-1/2 requirements (plan/stage-1/map.md S1.*, plan/stage-2/map.md S2.*) hold except as listed under Changes.

## Traffic
- S3.1 C Reset `traffic`: non-empty list of {from, seconds_per_block}; first `from` 0; `from` strictly rising; `seconds_per_block` int 5..120 (bool/float/string/0/4/121 => 422); `from` int. Absent => 20 s/block all day.
- S3.2 C rate(t) = seconds_per_block of the last entry with from <= t.
- S3.3 C travel_seconds(a,b,t) = rate(t) x manhattan(a,b), t = moment the courier LEAVES a; whole trip uses rate at start. Applies to courier apps (S2.9), eta, policy. Worst: trip that starts 1 s before a rate change, 120 s/block, 100-block trips.
- S3.4 C promised_by = ready_at + travel_seconds(restaurant, dropoff, ready_at) + 900 (rate at ready_at; scheduled orders too).
- S3.5 Courier share (§9/S2.17) still counts blocks, not seconds.
## Shifts
- S3.6 C Courier `shift` {start,end} ints (not bool), 0<=start<end, else 422; absent => all day. Courier record gains `shift` ({"start":..,"end":..} or null).
- S3.7 C On shift at `at` iff start <= at < end.
- S3.8 C A dispatch names a courier on shift at the request's `at` (= dispatched_at). Worst: dispatch exactly at `end`, at `start-1`, appended dispatch to courier already holding orders.
- S3.9 C A courier keeps orders when shift ends, finishes route; reports are never refused for shift.
- S3.10 C Invariant 4 counts only couriers on shift (and holding nothing): no response leaves an on-shift idle courier while an accepted order is undispatched past promised_by.
## Scheduled orders
- S3.11 C `scheduled_for` int (bool/float/string => 422); must be >= at + prep_seconds of restaurant, else 422 validation_failed. Equal allowed.
- S3.12 C ready_at = scheduled_for; promised_by from ready_at (S3.4).
- S3.13 C Order object gains `scheduled_for` (null if not scheduled).
- S3.14 Accepted or refused at placement as any order.
## Late reports
- S3.15 C A report is `stale_time` only if its at < at of that courier's previous accepted report, or (picked_up) < order's dispatched_at; same place in S1.22 check order. at lower than highest accepted at is otherwise fine. Courier with no previous report: only the dispatched_at rule. Ticks/orders keep S1 stale_time vs highest at.
- S3.16 C Takes effect at own at: picked_up_at/delivered_at = report at; courier located at the stop; picked_up still needs at >= ready_at (409 not_ready).
- S3.17 C Order value (§9) follows delivered_at, even if previously counted undelivered past promised_by+1800 (summary value corrects).
- S3.18 C Late report does not lower highest accepted at; ledger keeps delivered-report acceptance order.
- S3.19 C Dispatches in its response are made at highest accepted at (dispatched_at); courier leaves its stop then (courier apps: leaves at highest accepted at, not report at).
  - Worst: report at 3000 s below highest at, followed by a dispatch to that courier; chain of late reports; late delivered after summary already counted order as 1800-late.
## Delivery estimates
- S3.20 C Order gains `eta`, worked out from routes as they stand at highest accepted at, every trip exactly travel_seconds, couriers make stops in turn.
- S3.21 C A courier leaves for its first route stop when and where it set out: the time the response that sent it there made its dispatches (or the report response that left it a route: highest accepted at, from the stop), from its location then.
- S3.22 C Arrival = departure + travel_seconds(from, stop, departure); at pickup wait until ready_at; leaves next stop at once.
- S3.23 C A stop not yet reported is made no earlier than highest accepted at (arrival = max(computed, H) before pickup wait).
- S3.24 C eta = time its courier makes the dropoff. null unless status dispatched/picked_up, and null in any `as_of` read. Appears wherever an order object is shown (POST /orders response, GET /orders/{id}, list, reports?, export not needed) computed at the then highest accepted at.
  - Worst: 200 couriers cap 4, 5000 orders, GET /orders list and 50 concurrent reads <1 s; courier mid-route with H far past computed arrival.
## Upgrades
- S3.25 C POST /_test/import accepts export of ANY earlier stage (1 and 2): no scheduled, no shifts, 20 s/block; response completed before export repeated exactly as it was (status+body, no new keys). Stage-3 export round-trips (S1.55): traffic, shift, scheduled_for, departure records, late-report history. Worst: stage-1 and stage-2 exports mid-day.
## Console
- S3.26 C `courier-{id}-shift` shows "3600-28800"; empty for no shift. (All S2.23-27 hold.)
## Starting policy
- S3.27 Measured stage. Policy = stage-2 policy with three changes (pasted in handoff): S3.28 plan travel uses rate when courier would leave; courier whose last report was late leaves no earlier than highest accepted at then. S3.29 plan starts no earlier than shift start; impossible if courier would leave for a pickup at or after shift end. S3.30 an order not dispatched earlier than 1800 s before ready_at; courier with room dispatched planned orders within that time, in plan order, passing over others.

## Changes from the previous stage
- C1 §3 travel_seconds constant 20/block -> rate(t) x blocks (S3.3). Replaces S1 travel and promised_by definitions (S3.4).
- C2 §1 Invariant 3/4: courier must be on shift (S3.8, S3.10).
- C3 Order ready_at = created at + prep -> scheduled_for for scheduled orders (S3.12).
- C4 S1.22 stale_time for reports relaxed (S3.15); highest accepted at stays (S3.18).
- C5 S2.9 courier apps: travel uses rate at leaving; late report leaves at highest at (S3.19).
- C6 Order object gains scheduled_for, eta; courier record gains shift.
- C7 S2.22 import: also stage-2 exports (stage-1 already) (S3.25) — C CROSS-STAGE: "POST /_test/import also accepts a document exported by the service of any earlier stage. No order in it is scheduled, no courier has a shift, and a block takes 20 seconds all day. A response completed before the export is repeated exactly as it was." = S3.25 (critical).
- C8 S2.28 policy replaced by S3.27-30.
Everything else stays by reference. Any S2.* limits (<1 s, SIGKILL persistence S2.C11) now also cover traffic, shifts, scheduled_for, departure records.

## Rulings
- R1 (S3.15) "previous accepted report" = the courier's last accepted report (picked_up or delivered, any order). Equal at allowed. Failed/refused reports don't count.
- R2 (S3.8) on-shift test is evaluated at the dispatch's dispatched_at (the response's highest accepted at, also for report responses with late at).
- R3 (S3.19/S3.21) After a report response, if the courier has a route it leaves at highest accepted at H from the stop location; with an empty route it idles; a later dispatch (tick/order) sends it at that response's H from its location.
- R4 (S3.21) Courier appended-to while on its way keeps its original departure (time, location). For imported couriers with a route: departure location = courier location, time = max(courier's last report time (0 if none), dispatched_at of its first held order if it was then idle) — for a stage-1 export: to_pickup => dispatched_at; to_dropoff => picked_up_at.
- R5 (S3.23) arrival(stop) = max(departure + travel, H); pickup then max(arrival, ready_at); next departure = that time. Applied for each unreported stop.
- R6 (S3.24) eta is shown from whichever time the object is rendered (current H), incl. POST /orders and report responses' order objects (state after the response). `as_of` => null. Customers see own orders' eta.
- R7 (S3.20) imported orders keep recorded promised_by; no recomputation for earlier-stage data.
- R8 (S3.17/as_of) as_of events use the event's own at: late delivered with at<=as_of counts for as_of even though accepted later. Summary as_of value follows delivered_at.
- R9 (S3.1) unknown extra keys inside traffic entries ignored as elsewhere in reset; non-list/empty/non-dict entry => 422.
- R10 (S3.11) scheduled_for checked against the request's `at` and the restaurant's prep_seconds after normal field validation; bool => 422; null => treated as absent? NO: null => 422 (not int).
- R11 (S3.6) shift must be an object with exactly integer start/end; missing key, null, bool => 422.
- R12 (S3.10) Idle for Invariant 4 = on shift at `at` and holding no order; a courier not yet started or ended does not count.
- R13 (S3.24, MAP-REVIEW) eta is non-null only when status is `dispatched` or `picked_up`; `placed`, `delivered`, `refused` => null (the spec names statuses). A delivered order's route no longer holds it.
- R9b (S3.1/S3.6, MAP-REVIEW) supersedes R9: S1.20 holds — a field not named for an object (inside a traffic entry or a shift object too) => 422 validation_failed.
- R2b (S3.8) confirmed: on-shift evaluated at dispatched_at (highest accepted at); for late reports that is H, not the report's at.
