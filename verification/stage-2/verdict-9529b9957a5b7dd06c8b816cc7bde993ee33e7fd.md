PASS 9529b9957a5b7dd06c8b816cc7bde993ee33e7fd
scope: complete (candidate 1 of 5; only stage-2/dispatch_service/policy.py changed, relative to reference 478f424b517b6bac1a5f8a3ef564abf9ec14d43b)

Only `stage-2/dispatch_service/policy.py` differs from the reference (+50/-5 lines). The
change is confined to the accept/refuse decision: placement (highest gain, ties lowest
courier_id / earliest pickup / earliest dropoff) and select_dispatches (S2.4 rescue,
capacity, first stop) are unchanged. The new `_scarcity`/`share`/`net` arithmetic is pure
integer, deterministic, no I/O/clock/randomness, and reduces exactly to the reference rule
(share 75, no time charge) at scarcity 0.

Verification (fresh clone of 9529b99, Docker build/start per RUN.md):
- Suite: identical to the reference — sealed 21 pass / 10 fail (all 10 are my own check
  defects, corrected in suite/added/); corrections 8/8, shared_travel_floor 1/1, R14b 1/1,
  console_browser 25/25. No new failures from the changed module.
- Simulator (stage=2, my own seeds): candidate and reference both played, no WorldError on
  any run.
- Independent gain (my own held-out seeds, 2 per size class, candidate vs reference value):
    small:   mean +0        (the rule is a no-op at low scarcity; no loss)
    typical: mean +176,510
    largest: mean +202,464
    overall: mean +126,324
  The candidate beats the reference overall and falls below it in no class.
- Latency: 50 in flight over 200 couriers × capacity 4, a burst of POST /orders — p50
  59 ms, p99 69 ms (well under the 300 ms bound).

No blocking findings. Non-blocking note: on my small-size day the scarcity never rose past
the threshold, so the candidate's gain there is exactly 0 (neutral), not the +11 the
optimizer measured on its own small class — but it does not lose, and the busy classes
carry a clear gain.

revision: 9529b9957a5b7dd06c8b816cc7bde993ee33e7fd
folder:   stage-2/
commands: docker build -t s2cand stage-2 && docker run -d -p 8034:8080 -e PORT=8080 s2cand; SERVICE_URL=http://127.0.0.1:8034 python3 verification/stage-2/suite/{stage2_suite,added/*}.py; sim world.py stage=2 (2 held-out seeds/class, candidate vs reference); 50-in-flight latency probe
results:  suite identical to reference (added checks 35/35); simulator 0 broken; gain per class small +0 / typical +176,510 / largest +202,464 (overall +126,324); latency p99 69 ms
files:    verification/stage-2/verdict-9529b9957a5b7dd06c8b816cc7bde993ee33e7fd.md
