PASS 478f424b517b6bac1a5f8a3ef564abf9ec14d43b
scope: complete

Ran the full judging path on exactly 478f424 (fresh clone, Docker build/start per RUN.md).
No blocking findings.

- Suite: sealed suite 21 pass, 10 fail — the 10 are all my own check defects, not this
  revision (8 corrected in `suite/added/corrections.py`, all 8 pass; S2.24/S2.25 are
  HTTP-only checks that cannot see the CSR console, replaced by `console_browser.py`).
  Added checks all pass: R14b 1/1, corrections 8/8, shared_travel_floor 1/1,
  console_browser 25/25.
- Invariant 4 (S2.4) fix verified: my 2-courier repro now dispatches the overdue order to
  the idle courier at the tick.
- Event harness (`--stage 2`): stage 1 pass, stage 2 pass, highest contiguous stage 2.
- Simulator (stage=2, my own seeds): small/typical/largest all play with no WorldError.
- Browser console (playwright/chromium): every state at 375 px and desktop — before-open
  empty, wrong-token error + nothing shown, correct-token day (summary fields as decimal
  ints, load "2/2", route, special-char courier id "c<2>"), filter, refresh keeps
  token+filter, no horizontal overflow at 375 px. Screenshots committed to screens/.
- Nothing earlier broke: stage-1 suite 48 pass + 10 corrected pass (the 9 sealed stage-1
  failures are the known stage-1 check bugs, already withdrawn in stage-1's `added`).
- Stage-1 compatibility: a real stage-1 export (mid-day: one to_dropoff courier, one
  delivered) imports into stage-2 — couriers get capacity 1, route/holds derived, ledger
  preserved, the day continues.
- Restart: kill -9 mid-work then restart preserves routes/holds/as_of history and
  idempotent replay.
- Attack pass: ~26 probes across boundary/sequence/skew/limit/restart classes, no real
  defect (see attacks.md).
- Fault test: 3 planted faults (capacity, shared-travel floor, as_of bound) each caught
  (see faults.md); the floor check required an added scenario with n=4 odd blocks.
- Worst-case latency: 200 couriers × capacity 4 with loaded plans, a placement answers in
  0.005 s.

revision: 478f424b517b6bac1a5f8a3ef564abf9ec14d43b
folder:   stage-2/
commands: docker build -t s2judge2 stage-2 && docker run -d -p 8032:8080 -e PORT=8080 -v s2judgedata2:/data s2judge2; SERVICE_URL=http://127.0.0.1:8032 python3 verification/stage-2/suite/stage2_suite.py; .../added/corrections.py; .../added/r14b_just_idled_in_routes.py; .../added/shared_travel_floor.py; PLAYWRIGHT_BROWSERS_PATH=~/Library/Caches/ms-playwright .../added/console_browser.py; SERVICE_URL=http://127.0.0.1:8032 python3 verification/stage-1/suite/stage1_suite.py; .../stage-1/suite/added/corrections.py; python harness run --track dispatch --repo <clone> --stage 2 (pass); sim world.py stage=2 small/typical/largest; kill -9 + restart; stage-1 export -> stage-2 import; attack + fault scripts
results:  sealed 21 pass / 10 fail (all my own check bugs); added checks 35/35 pass; harness stage 2 pass; simulator 3/3 sizes no WorldError; stage-1 suite 48+10 pass; compat import OK; restart OK; attack 0 findings; fault 3/3 caught; latency 0.005 s
files:    verification/stage-2/suite/added/{corrections,r14b_just_idled_in_routes,shared_travel_floor,console_browser}.py, verification/stage-2/added, verification/stage-2/faults.md, verification/stage-2/attacks.md, verification/stage-2/screens/*.png (commit e02e0d7)
