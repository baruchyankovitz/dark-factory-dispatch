BLOCK 1ca8e2952502ba73dd9e86ea97e6ce4ca56f314c
scope: I1 of 4, I2 of 4, I3 of 4: S2.1-S2.22, S2.28 (built together; I4 console is next, /console is a placeholder page here)

## Blocking finding (1)

### S2.4 — Invariant 4 violated: an idle courier is left while an accepted order is undispatched past its promised_by

Reproduce (2 couriers, capacity 1 each):
1. `POST /_test/reset` — restaurants `[r1 (0,0) prep 0]`, couriers `[c1 (0,0) cap 1 token ctok1, c2 (0,0) cap 1 token ctok2]`, customer `u1`.
2. `POST /orders` `{restaurant_id r1, dropoff {1,0}, price 8400, at 0}` -> 201, dispatched to c1.
3. `POST /orders` `{restaurant_id r1, dropoff {2,0}, price 8400, at 0}` -> 201, `dispatches []`. o2 is accepted: `status "placed"`, `courier_id null`, `promised_by 940`.
4. `POST /ticks` `{at 2000}` -> 200, `dispatches []`.
5. `GET /couriers` -> c1 `order_ids [o1]` (`to_pickup`), c2 `order_ids []` (`idle`).

Expected: at the tick (`at 2000 > o2.promised_by 940`) the service must dispatch o2 to an
idle courier (c2), so that no response leaves an idle courier while an accepted,
undispatched order is past its `promised_by` (Invariant 4, §1; map S2.4).

Actual: o2 stays `placed` / undispatched (`courier_id null`) and c2 stays `idle`.

Root cause: the plan-of-stops policy assigns o2 to c1 by the lowest-`courier_id` tie-break
(both c1's plan and c2's plan value o2 at full price), so o2 is "planned for c1" and is
only dispatched when c1 frees up. The dispatch pass dispatches only "planned orders whose
pickups come first for a courier with room"; it has no invariant-4 pass that moves an
overdue planned order to an idle courier (stage-1 R6 required exactly that).

## What passed (not defects in this revision)

- Corrected checks `verification/stage-2/suite/added/corrections.py`: 8/8 pass.
- R14b added check: 1/1 pass.
- Restart (kill -9) durability: state preserved (routes, holds, as_of history, idempotent
  replay of a placed order).
- Held-out probing: capacity-4 holds<=4 under 8 orders, order-dispatched-once under 3
  couriers, as_of boundary (`=max` valid, `>max` 422) — all pass except the S2.4 case above.

Note: the sealed suite reported 8 failures that were my own setup defects (courier-token
mismatch in `tiny_fixture`, undeliverable-order scenarios, an event typo, and an
over-strict route helper); these are corrected in `corrections.py` and the sealed checks
are listed as withdrawn in `verification/stage-2/added`. The 2 remaining sealed failures
(S2.24, S2.26) are console checks, out of scope for this I1-I3 candidate.

revision: 1ca8e2952502ba73dd9e86ea97e6ce4ca56f314c
folder:   stage-2/
commands: docker build -t s2judge stage-2 && docker run -d -p 8031:8080 -e PORT=8080 -v s2judgedata:/data s2judge; SERVICE_URL=http://127.0.0.1:8031 python3 verification/stage-2/suite/stage2_suite.py; SERVICE_URL=http://127.0.0.1:8031 python3 verification/stage-2/suite/added/corrections.py; SERVICE_URL=http://127.0.0.1:8031 python3 verification/stage-2/suite/added/r14b_just_idled_in_routes.py; docker kill -s KILL s2judge && docker start s2judge (restart durability); held-out probe script
results:  sealed suite passed=21 failed=10 (8 check-setup bugs + 2 out-of-scope console); corrections 8/8 pass; R14b 1/1 pass; restart preserved all state; held-out: invariant-4 violation found (S2.4)
files:    verification/stage-2/suite/added/corrections.py, verification/stage-2/added, verification/stage-2/suite/added/r14b_just_idled_in_routes.py (commits c6174d8, f789fe1)
