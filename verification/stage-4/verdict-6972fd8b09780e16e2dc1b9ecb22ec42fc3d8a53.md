PASS 6972fd8b09780e16e2dc1b9ecb22ec42fc3d8a53
scope: complete

Implementer engine-only change on top of 6c5e991 (verifier PASS). policy.py and app.py are
untouched; only engine.py (+14) and state.py (+3) changed: courier_plan(st, c, now) caches
each courier's CourierPlan until that courier's record is next written (st.cver bumped in
put_courier), keyed on `now` for non-moving couriers.

Ran and counts:
- Sealed suite: 32 pass; the 4 remaining failures are my own withdrawn sealed-check defects
  (S4.1, S4.16, S4.29, S4.30), corrected in suite/added (corrections.py 4/4,
  console_browser.py). The API edge cases that mutate couriers (offline, undo, cancel,
  report, dispatch) all pass, so the cache is invalidated correctly on those paths.
- Decisions verified identical: my own 9 held-out seeds (3/class) give exactly the same
  values as 6c5e991 on every seed, 0 broken. Gain unchanged: small +10.17%, typical +14.08%,
  largest +12.04% (mean of class means +12.10%), no class below reference.

No blocking finding on this revision. The 300 ms container target on the 50-in-flight offline
line still depends on the optimizer's policy.py change (this revision removes the engine
overhead; the remaining cost is place()).
