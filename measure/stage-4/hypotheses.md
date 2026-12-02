# Stage 4 hypotheses (ranked; decision changes before constants)

Reference = stage-3 policy (fbd91d5 optimizer policy, e3f) is NOT the zero mark: the zero mark is the *starting* policy of
stage 4 (stage-3 starting policy + six changes). First experiment carries over what stage 3 kept (scarce-courier-time
charge, 50 % share when scarce, dispatch window 7200 s), adapted to two-restaurant orders, then:

1. Re-plan displaced orders (offline/undo): try them across plans by value-of-insertion instead of earliest-promised-first.
2. Offline couriers: when an order that left an offline courier is unplaceable, hold it for the next courier to free up
   rather than leaving it unplanned (retry on every report/tick, not only at the event).
3. Reconsider orders waiting in plans when couriers go offline: move whole not-yet-picked plan segments to idle couriers.
4. Two-restaurant orders: choose pickup order (A,B vs B,A) by completion time incl. the wait for ready times; allow
   interleaving other stops between the two pickups when it saves waiting (reference keeps them adjacent).
5. Cancellation risk: an order still `placed` can be cancelled; dispatching late (7200 s window) keeps flexibility, but
   cancel probability is small (6 %) and only within 240 s of placing - hold dispatch of brand-new orders ~240 s? (likely no gain).
6. Parameter sweeps last.
