# FINAL
Stage 1 (dispatch: one order per courier)
- Accepted revision: feaef51e4049c67315402ee17573415c85ed2ebf (optimizer candidate 2)
- Reference revision (gate 1): 7a20846574ce3fa52361e606eaef1c001d577e66
- Verdicts: 3 PASS (reference, optimizer c1 f89ac0f7, optimizer c2 feaef51e), 0 BLOCK. Implementer candidates: 2 (11cdb243 superseded by 7a208465 after ruling R11).
- Measured gain over the §12 reference (optimizer holdout, 12 seeds/class): small +13.38, typical +28.20, largest +31.33, mean +24.31; verifier's own seeds mean +26.69. Worst p99 122.8 ms at 50 in flight; ~54 MiB.
- Isolated harness: stage 1 pass; accept_check: ACCEPTABLE (plan/stage-1/accept.txt).
- Time: opened 2026-12-01T21:06:14Z, accepted 2026-12-01T23:17:37Z.
- Open: further policy gains (queue reorder / idle-courier steal showed none); stage 2 line of the harness fails as expected (not built); held-day score not observable locally.
