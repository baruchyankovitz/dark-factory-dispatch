# FINAL
Stage 1 (dispatch: one order per courier)
- Accepted revision: feaef51e4049c67315402ee17573415c85ed2ebf (optimizer candidate 2)
- Reference revision (gate 1): 7a20846574ce3fa52361e606eaef1c001d577e66
- Verdicts: 3 PASS, 0 BLOCK. Measured gain over the §12 reference (optimizer holdout): mean +24.31.
- Time: opened 2026-12-01T21:06:14Z, accepted 2026-12-01T23:17:37Z.

Stage 2 (routes, reading the past, console)
- Accepted revision: 9529b9957a5b7dd06c8b816cc7bde993ee33e7fd (optimizer candidate 1)
- Reference revision (gate 1): 478f424b517b6bac1a5f8a3ef564abf9ec14d43b
- Verdicts: 3 PASS (reference, optimizer c1), 1 BLOCK (1ca8e29, invariant 4 / S2.4, fixed in 478f424). Rounds: implementer 2 candidates, optimizer 1 (six further experiments, none better).
- Measured gain over the spec starting policy (optimizer holdout, 12 seeds/class, 0 broken): small +11.4, typical +12.0, largest +12.2; mean score +12.2; p99 205 ms at 50 in flight, 200 couriers x capacity 4. Verifier's own seeds: small 0, typical/largest positive.
- Isolated harness: stage 2 pass; accept_check ACCEPTABLE (plan/stage-2/accept.txt).
- Time: opened 2026-12-02T08:19:05Z, accepted about 2026-12-02T10:58Z.
- Open: held-day score not observable locally; small days show little gain on the verifier's seeds; moving planned orders between couriers untried; stage 3 line fails as expected.

Stage 3 (traffic, shifts, scheduled orders, delivery estimates)
- Accepted revision: fbd91d5cb3818ce120e796d937ec26981641240b (optimizer candidate 1)
- Reference revision (gate 1): c3053c47f664842ff60da27afa03a89f131ed405
- Verdicts: 2 PASS (reference, optimizer c1), 1 BLOCK (184a7dd, S2.8 first stop of a moving courier flipped, fixed in c3053c4). Rounds: implementer 3 candidates, optimizer 1 (three further tuning variants measured lower).
- Measured gain over the spec starting policy (optimizer holdout, 12 seeds/class, 0 broken): small +12.7, typical +15.3, largest +14.3, mean +14.07; verifier's seeds mean +14.6. Worst p99 261.2 ms in the 2 vCPU container.
- Isolated harness: stage 3 pass; accept_check ACCEPTABLE (plan/stage-3/accept.txt).
- Time: opened 2026-12-02T11:38:17Z, accepted about 2026-12-02T13:58Z.
- Open: held-day score not observable locally; p99 margin of the burst line is 261 ms vs a 300 ms optimizer ceiling; stage-4 line fails as expected (not opened).

Stage 4 (cancellations, offline couriers, undo, two-restaurant orders)
- Accepted revision: acb62ba166e30218f4afc7932c397806e5eb07b7 (optimizer candidate 3, over the implementer's engine changes 6c5e991, 6972fd8, aff0f63)
- Reference revision (gate 1): c257e467b8ed7d82fdb6593095e9dd9953504fb2
- Verdicts: 6 PASS (reference, 0b6b1b8, 1b3362f, 6c5e991, 6972fd8, acb62ba), 0 BLOCK. Rounds: implementer 3 candidates (I1-I3, complete, two engine speedups), optimizer 3.
- Measured gain over the spec starting policy (optimizer holdout, 12 seeds/class, 0 broken): small +12.22, typical +13.97, largest +13.16, mean +13.12; verifier's own seeds mean +12.03. Worst p99 246 ms (50 offline reports in flight, 2 vCPU container); the first acceptance check on 6c5e991 failed on p99 601 ms (>300 ms) and a missing fault test, fixed by a targeted bounded search for displaced-order retries (gain cost about 0.25) and engine plan caching.
- Isolated harness: stage 4 pass; accept_check ACCEPTABLE (plan/stage-4/accept.txt).
- Time: opened 2026-12-02T20:13:09Z, accepted about 2026-12-02T23:25Z.
- Open: held-day score not observable locally; undo of a pre-import report on a courier imported from an earlier-stage export is 409 wrong_state (no undo record); 50 simultaneous offlines of loaded couriers remain the slowest line (246 ms).
