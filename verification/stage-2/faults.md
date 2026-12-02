# Stage 2 fault test

Method: in a scratch copy of the candidate (478f424), plant one fault at a time, rebuild,
run the suite, and record which check caught it. Each fault breaks a different critical
requirement.

| # | Requirement (map id) | Planted fault | Caught by |
|---|---|---|---|
| 1 | S2.1 capacity 1..4 | widened `int_in(capacity, 1, 4)` to `1, 10`, so capacity 5 resets 204 | `stage2_suite.py` S2.1 — "capacity 5 -> 422: expected 422, got 204" |
| 2 | S2.17 shared-travel floor | changed `10*blocks // n` to `-(-10*blocks // n)` (ceil) in `engine.py` | `suite/added/shared_travel_floor.py` — "courier pay for o1 … expected 875, got 877" |
| 3 | S2.18 as_of bound | removed the `as_of > max_at` refusal in `app.py` | `stage2_suite.py` S2.18 — "as_of > highest accepted -> 422: expected 422, got 200" |

Gap found and closed: the original S2.17 scenario (capacity 2) has 10*blocks always even,
so floor == ceil and a ceil fault was not caught. Added `suite/added/shared_travel_floor.py`
(capacity 4, four stacked dropoffs, n=4 leg with odd blocks) which catches the ceil fault.
