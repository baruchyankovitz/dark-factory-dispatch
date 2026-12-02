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

## Experiments 3-8 on candidate 2 (tuning 8/class; candidate 2 = #1 = mean +12.03: +11.2 / +11.9 / +13.0)
| # | change | tuning gain small / typical / largest (mean) | kept |
|---|---|---|---|
| 3 | Choose the plan and position by net value (gain less 2.0 per scarce second) instead of gain | +10.4 / +11.2 / +9.1 (10.3) | reverted |
| 3b | Same with half / full weight on the extra seconds for the choice only, acceptance unchanged | 50 %: 11.3; 100 %: 11.7 | reverted |
| 4 | Tie between equal gains goes to the fewer extra seconds (not the lowest courier_id) | +11.5 / +11.6 / +11.8 (11.7) | reverted (lowest courier_id keeps high ids fresh) |
| 5 | Plentiful accept share 75 -> 65 % | 11.5 / 12.1 / 11.6 (11.8) | reverted |
| 6 | Scarce-second cost 2.0 -> 1.5 | 11.9 / 11.1 / 11.2 (11.4) | reverted |
| 7 | Scarce accept share 50 -> 55 % | 10.0 / 13.3 / 13.2 (12.1) | no: noise (small class falls) |
Speed variants of place() (not decisions): nearest-40 plans +11.2 / +9.2 / +3.6 (reverted); plan-level upper bound (inexact, 9/24 days differ); rejoin-the-plan shortcut (slower).
Plateau as in stage 3. In candidate 2's days accepted orders are ~72 % of prices, on-time ~41 %, value ~62 %: the refused 28 % is the main loss, lateness costs ~9 points.
Cancelled orders are ~ the undelivered ones (no accepted order is left unplanned at the end).

## 300 ms on the 50-offline-in-flight line (exactness required: identical values on the 60 days)
Container p99 of that line: 0b6b1b8 1009 ms, 1b3362f 728, 6c5e991 601, 6972fd8 590. Per offline request ~12 ms, of which place() (about 5 calls x 2-3 ms over ~200 plans) is ~80 % after the engine fixes.
| variant | result |
|---|---|
| e3: candidate-level price-sum bound, plans nearest first | exact (24/24 days identical), no faster |
| e4: rejoin-the-plan shortcut in the suffix finish | exact, slower |
| e5: plan-level bound from the shortest travel only | not exact (9/24 differ): a later departure can meet a lower rate |
| e14: plan-level bound = new order's value at the lowest-rate arrival + what the plan's other orders are short of their price (valid), plans searched best-bound first, ties exact | exact (24/24), slower (3.2 vs 2.2 ms per place call): bound too loose to prune |
| e15: e14 + skip plans whose bound is below the least accept share (50 %) | exact (24/24), slower than e7 |
| e16: search only the K best-bound plans, K=30 / 60 | mean gain -14.3 / +6.1: ruins value |
| nearest-40 plans by reach | +11.2/+9.2/+3.6: loses value |
Conclusion: with identical decisions the best is 6972fd8 (590 ms); a further 2x needs a different search (not exact), which loses value on the largest days.

## Candidate 3 (ruling: place(retry=True) with a bounded search)
Retry of orders displaced by offline/undo searches the RETRY_PLANS plans whose courier comes nearest the pickup (min distance from its start or any stop), all plans only if none of them can take the order; new orders keep the full search.
Container, 50 offline in flight (p99): K=30 330 ms, K=12 246 ms, K=6 257 ms (floor ~240 ms is engine/framework). Chosen K=12.
Tuning (K=30, 8/class): +11.2 / +12.5 / +12.5 (12.06 vs 12.03 for the full search). Holdout K=12 (12/class): small +12.22 ± 1.46, typical +13.97 ± 0.57, largest +13.16 ± 0.47, mean +13.12 (6972fd8: +13.37), 0 broken.
