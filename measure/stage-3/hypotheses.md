# Stage 3 hypotheses (ranked by expected gain; decisions first, constants last)

Reference = the spec's stage-2 policy + three changes (rate at leaving, shift window, no dispatch earlier than
1,800 s before ready_at). Value counts price, lateness, refusal; courier pay is not in it. Stage-3 days
(make_day stage=3): traffic 20/28/20/32/22 s per block, 60% of couriers on a shift (30% 0-55% of day, 30%
40%-end), 15% scheduled orders (placed up to 4 h early), 5% late reports (<= 600 s).

1. **Carry over the stage-2 keeper**: opportunity cost of scarce courier time when accepting (+12 in stage 2),
   adapted: extra plan seconds use rate(t) travel; scarcity counts couriers *on shift* with a plan.
2. **Shift-aware assignment**: a courier whose shift ends soon, or has not started, is a worse home for a new order
   than its plan suggests (the reference only forbids leaving after the end). Prefer couriers with shift slack
   >= the plan's span so held-back capacity is not stranded; do not give an order to a courier that must leave
   after shift end (already impossible) but also avoid plans that squeeze against the end.
3. **Dispatch window**: the reference releases an order 1,800 s before ready_at, fixing the courier's first stop
   early (a courier waiting at a pickup is idle). Release later (e.g. exactly when leaving now arrives at ready_at,
   i.e. depart = ready_at - travel) so the courier can serve other orders meanwhile; fall back to the reference
   window when couriers are scarce (observed from the service state).
4. **Traffic timing**: legs started just before a rate rise are cheap, after it expensive; compare the two
   orderings of stops/insertion places using rate at the departure, not the average (the plan already uses it,
   so the lever is choice among places, not the arithmetic).
5. **Scheduled orders**: they are known hours ahead; plan them with the courier already near the restaurant at
   ready_at instead of the nearest-now courier (reference commits them at placement to the best-value plan).
6. Parameter sweeps: acceptance threshold, scarcity ramp, lam, window length. Last.
