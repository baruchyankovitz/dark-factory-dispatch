# Stage 3 attack pass

Run once, before the first PASS on a complete candidate, against c3053c4 (fresh clone,
local run per RUN.md). 33 probes, one script per class (all in one harness here for the
room log). Held-out values/seeds not recorded.

| Class | Probes | Outcome |
|---|---|---|
| Traffic boundaries (spb 5/120, huge from, negative from, far-drop promised_by) | 4 | pass |
| Shift boundaries (0..86400, 86399..86400, start 86400) | 3 | pass* |
| scheduled_for boundary (==at+prep, -1, huge) | 3 | pass |
| Late-report edges (at==dispatched_at, at==picked_up_at, chain late delivered) | 4 | pass |
| Malformed / unknown field / type / out-of-range (order extra key, at bool, dropoff float, x=400, price 999/100001, unknown restaurant, scheduled_for bool) | 8 | pass |
| Idempotency (replay same body, same key diff body, key >200) | 3 | pass |
| stale_time vs late-report interaction | 1 | pass |
| Concurrency (50 concurrent orders, holds <= capacity) | 2 | pass |
| eta at full capacity 4 | 5 | pass |

* "shift start 86400" returned 204 — my probe was wrong: the spec requires only
  0 <= start < end (no upper bound), so start=86400,end=86401 is valid. Not a defect.

No rule violations found beyond the S2.8 finding already reported (fixed in c3053c).
