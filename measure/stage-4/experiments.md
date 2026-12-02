# Stage 4 experiments (optimizer)

Scratch = engine of reference c257e46 + policy variant; real service, simulator audit (stage=4), local processes.
Gain = 100*(value-ref)/(sum_prices-ref), unclipped. Tuning 8 seeds/class (4001.., 4101.., 4201..), holdout 12/class
(9901.., 9951.., 9971..). Reference value as % of day prices (tuning): small 46, typical 53, largest 57 (refused ~47-34 %).

| # | change (on top of the previous kept) | tuning gain small / typical / largest (mean) | kept |
|---|---|---|---|
| 1 | Carry over the stage-3 keepers adapted to two-restaurant stops: charge scarce courier seconds (plan-end increase, 2.0/s, scarcity ramp 20-90 % busy), accept share 75 -> 50 % as scarcity grows; dispatch window 1800 -> 7200 s | +11.2 / +11.9 / +13.0 (12.0) | kept |

Candidate 1 holdout (12/class) vs c257e46: small +12.6 ± 1.5 (min +1.8), typical +14.1 ± 0.5 (min +11.4), largest +13.4 ± 0.5 (min +10.7); mean +13.37; 0 broken.
| 2 | place() speed for the displaced-order retry (decisions unchanged): plan value/end once per plan, inline rate lookup, price-sum bound on candidates (exact) | tuning identical to #1 on 24/24 days, holdout identical 36/36 | kept (candidate 2) |
| 2x | Tried and dropped: search only the 40 nearest plans (reach proxy): +11.2/+9.2/+3.6, too lossy; plan-level upper bound from the shortest travel (not exact: a later departure can meet a lower rate), 9/24 days differ, no speed-up; convergence shortcut (rejoin plan state) slower | | reverted |

Offline probe (offtest.py, local process, dense largest day at 4,500 s, 188 couriers holding orders): one offline = ~30 ms, of which place() ~4.7 calls x ~3 ms and
the rest in the engine (a courier_plan rebuild of all 200 couriers per retried order, deepcopy of the response, persistence). engine-retry-plans.diff = scratch patch that builds the plans once per retry (for @implementer).
