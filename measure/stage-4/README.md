# Stage 3 measurement tooling (optimizer)

Same layout as stage 1 (see ../stage-1/README.md); simulator `stage=4` only (`make_day(seed, stage=4)`,
`World(day, Http(url), stage=4)`); couriers get capacity 1/2/2/3 from the generator.

* `classes.json` — small 750 orders/30 couriers, typical 3000/120, largest 5000/200 (stage-1 spec maxima).
* `seeds.json` — disjoint `tuning` (8/class) and `holdout` (12/class); counts may be cut by `--limit`.
* `measure.py` — `git archive` one revision of stage-4, play seeds against local service processes (one per day,
  workers = cores - 1), audit, write per-day results. Run under the heavy lock.
* `report.py` — gain/score per class vs `reference.json`, writes `report-<hash>.json`.
* `load.py` / `limits.sh` — worst-case lines on 2 vCPU / 3 GiB in the container: the largest day with every courier
  at capacity 4, the same 5,000 orders squeezed into 9,000 s (`dense`: long plans), GET /couriers, GET /console,
  as_of at every minute with 50 in flight, export/import, 50-in-flight POST /orders burst at one restaurant and
  one instant, mixed storm. p99 per operation from every request's time.
* `hypotheses.md` — ranked experiment queue.

## Stage 4 changes
* Simulator `stage=4`: cancellations (6 % of orders, 20-240 s after placing), 12 % of couriers going offline
  between 15 % and 85 % of the day, 2 % of stops reported by mistake and undone 30 s later, 12 % two-restaurant
  orders. A cancelled order is worth 0 (not counted); bound for gain = sum of all the day's order prices
  (`sum_prices`, as in stage 3).
* `lib.py` also records `cancelled` and `offline` counts per day; request times are split by report event.
* `load.py` phase `s4`: the dense largest day played to its middle, then 50 in flight at one instant:
  `offline` reports of couriers holding orders, and cancels of placed orders.
* Zero mark: `reference.json` = the stage-3 policy plus the six starting-policy changes, measured on holdout.
