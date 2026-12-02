# Stage 4 fault test

Four faults, planted one at a time in a scratch clone of 6c5e991 (the accepted gate-2
revision), each breaking a different critical requirement. The sealed suite caught every
one.

| # | Requirement | Fault | Check that caught it |
|---|---|---|---|
| 1 | S4.14 — undo restores a delivered order and removes its ledger entry | `engine.apply_undo` delivered branch skips `st.drop_ledger(oid)` | S4.14 `s4_14_undo_delivered_restore` — "ledger entry removed: expected 0, got 1" |
| 2 | S4.9 — offline releases every order the courier holds with nothing picked up | `engine.apply_offline` sets `back = []` (releases nothing) | S4.9 `s4_09_offline_frees_unpicked` — "o1 back to placed: expected 'placed', got 'dispatched'" |
| 3 | S4.3 — cancel is only `too_late` outside `placed`; changing nothing otherwise | `app.post_cancel` drops the `o["status"] != "placed"` check | S4.3 `s4_03_cancel_dispatched` / `_pickedup` / `_cancelled` — "expected status 409, got 200" |
| 4 | S4.27 — two-restaurant money split (`second = floor(restaurants/2)`) | `money.split` computes `second = restaurants // 3` | S4.27 `s4_27_money` — "first restaurant part = 2940: expected 2940, got 3920" |

A gap would have been a fault the suite missed; none was found — each planted fault changed
exactly the response its check asserts on, and the check failed with a clear
expected-vs-actual message.
