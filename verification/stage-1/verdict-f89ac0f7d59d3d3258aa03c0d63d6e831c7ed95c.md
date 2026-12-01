PASS f89ac0f7d59d3d3258aa03c0d63d6e831c7ed95c
scope: complete

Optimizer candidate (decision logic only). Verified against the spec, map, R11, and the
reference 7a208465.

- diff 7a20846..f89ac0f: only stage-1/dispatch_service/policy.py changed in the product
  (plus measure/plan/verification files owned by other seats).
- Suite: 47 sealed checks pass; the 10 sealed "failures" remain my own suite defects
  (corrected in suite/added/corrections.py, 10/10 pass); R11 checks 3/3 pass. Same as the
  reference — no new correctness defect.
- Simulator (world.py, stage 1): small/typical/large days play with no rule break;
  audit (orders/couriers/ledger/summary vs simulator record) clean.
- Independent gain (verifier's own held-out seeds, 3 per size class), scored as
  gain = 100*(value − ref_value)/(sum_prices − ref_value), 0 broken days:
    small    +14.04 (min +10.75)
    typical  +22.96 (min +18.15)
    largest  +24.57 (min +24.09)
    mean     +20.52
  Beats the reference in every class; no class below reference on average.
- Restart (SIGKILL): summary/order state and idempotency replay survive kill -9 + restart.
- Latency: 50-concurrent check passes; event harness stage 1 pass.

revision: f89ac0f7d59d3d3258aa03c0d63d6e831c7ed95c
folder:   stage-1/
commands:
  git clone <hub> /tmp/judgeopt && git checkout f89ac0f7d59d3d3258aa03c0d63d6e831c7ed95c
  heavy docker build -t opt-cand stage-1 && docker run -d --name optcand -p 8934:8080 -e PORT=8080 opt-cand
  git checkout 7a208465... && heavy docker build -t opt-ref stage-1 && docker run -d --name optref -p 8935:8080 opt-ref
  SERVICE_URL=:8934 python3 verification/stage-1/suite/stage1_suite.py (+ corrections.py, r11_*.py)
  (.venv) python /tmp/gaincheck.py   (candidate :8934 vs reference :8935, 3 seeds/class)
  docker kill -s KILL optcand && docker start optcand  (then re-check summary + idem replay)
results:
  suite: 47 pass / 10 known verifier-suite defects (corrected) / corrections 10 pass / R11 3 pass
  simulator: no rule break (3 sizes), audit clean
  gain: small +14.04, typical +22.96, largest +24.57, mean +20.52, 0 broken
  kill -9: summary value 8400 / delivered 1 preserved; idem replay 201 -> o1
files:
  verification/stage-1/verdict-f89ac0f7d59d3d3258aa03c0d63d6e831c7ed95c.md
