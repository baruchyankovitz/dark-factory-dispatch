# Stage 1 measurement tooling (optimizer)

Python: a venv with `httpx`, `starlette`, `uvicorn` (`MEASURE_PY`, default the scratch venv).
Simulator: `/Users/baruchyankvtz/dev/band-work/r06/sim/world.py`, stage=1 only.

* `classes.json` — size classes (small 750 orders/30 couriers/40 restaurants, typical 3000/120/120,
  largest 5000/200/300 — the spec's maxima; same ~25 orders per courier as the sim's default day).
* `seeds.json` — disjoint `tuning` (8 per class) and `holdout` (12 per class) seeds. Never tune on holdout.
* `measure.py` — export one revision with `git archive`, play seeds against local service processes
  (one fresh process + data dir per day, 7 in parallel), run the simulator's audit; writes per-day results.
  Run under the heavy lock. Value runs ignore response time (measured by `load.py`).
* `report.py` — gain = 100*(value-ref)/(sum_prices-ref) unclipped, score = max(0,gain), broken day = gain -100/score 0;
  per class mean ± standard error; writes `report-<hash>.json`.
* `load.py` — limits: largest day + paging + 50-in-flight burst/storm; p99 per operation from every request.
* `reference.json` — holdout results of the reference revision (the zero mark).
* `experiments.md` — the experiment log.
