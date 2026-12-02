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
