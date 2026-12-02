# Stage 3 measurement tooling (optimizer)

Same layout as stage 1 (see ../stage-1/README.md); simulator `stage=3` only (`make_day(seed, stage=3)`,
`World(day, Http(url), stage=3)`); couriers get capacity 1/2/2/3 from the generator.

* `classes.json` — small 750 orders/30 couriers, typical 3000/120, largest 5000/200 (stage-1 spec maxima).
* `seeds.json` — disjoint `tuning` (8/class) and `holdout` (12/class); counts may be cut by `--limit`.
* `measure.py` — `git archive` one revision of stage-3, play seeds against local service processes (one per day,
  workers = cores - 1), audit, write per-day results. Run under the heavy lock.
* `report.py` — gain/score per class vs `reference.json`, writes `report-<hash>.json`.
* `load.py` / `limits.sh` — worst-case lines on 2 vCPU / 3 GiB in the container: the largest day with every courier
  at capacity 4, the same 5,000 orders squeezed into 9,000 s (`dense`: long plans), GET /couriers, GET /console,
  as_of at every minute with 50 in flight, export/import, 50-in-flight POST /orders burst at one restaurant and
  one instant, mixed storm. p99 per operation from every request's time.
* `hypotheses.md` — ranked experiment queue.
