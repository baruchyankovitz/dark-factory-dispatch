# Stage 2 hypotheses (ranked by expected gain; decisions first, constants last)

Value only counts price, lateness and refusal (courier pay is not in the value), so the lever is on-time
delivery of accepted orders: which orders are taken, how stops are ordered, which courier carries what.

1. **Re-plan, do not append.** The reference puts a new order at the best pair of positions and never revisits.
   After every request, re-optimise each courier's un-started tail (everything after the next stop of a courier
   on its way; the whole route for one not on its way) by exhaustive / bounded-step reordering of the stops. Cheap, exact search
   on <= 8 stops; fixes early insertions that later orders made stale.
2. **Move planned (undispatched) orders between couriers** when a better courier/position raises total value
   (re-insertion of the planned-but-not-dispatched orders on each request).
3. **Opportunity cost of courier time** (carries over from stage 1, kept there: +24): accept only if
   gain - lam * extra plan seconds >= thr * price, scaled by an observed scarcity (planned orders per courier
   seat). Stage 2: extra seconds = plan end-time increase (batched stops add less than a lone trip).
4. **Choose the insertion by value minus plan-time growth**, not value alone: favours batching onto a
   courier already heading there (shared legs) over a fresh courier.
5. **Dispatch timing**: the reference dispatches whenever a courier has room, which fixes the first stop
   ("on its way") early. Hold a planned order back (keep it in the plan, undispatched) while the courier's
   current first stop is far from done or a better stop may still arrive — only the next stop is frozen.
6. Parameter sweeps: acceptance threshold, scarcity ramp, lam. Last.
