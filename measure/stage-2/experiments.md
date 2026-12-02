# Stage 2 experiments (optimizer)

Reference = 478f424b517b6bac1a5f8a3ef564abf9ec14d43b (the spec's plan-of-stops policy + S2.4 idle rescue). Gain = 100*(value-ref)/(sum_prices-ref),
unclipped. Classes small 750 orders/30 couriers, typical 3000/120, largest 5000/200; tuning 8 seeds/class, holdout 12/class (seeds.json).
Value runs: local service process, real service code, simulator audit (stage=2); latency measured separately in the container (limits.sh).
Reference tuning value as % of day prices: small 84.2, typical 93.5, largest 95.6 (refused 12.7/4.2/2.7 %).

| # | hypothesis / change | tuning gain small / typical / largest | kept |
|---|---|---|---|
| 1 | Re-plan: after inserting an order, take each movable order of the chosen courier out and re-insert at its best pair of places (3 passes) | -1.8 / -2.2 / - (noise, SE ~2) | reverted: no gain |
| 2a | Accept lower: threshold 50% / 0% of price (no opportunity cost) | small -9.7 / -69 | reverted: myopic acceptance hurts |
| 2b | Opportunity cost: accept if gain - lam*extra_plan_seconds >= thr*price, fixed lam=1.0/s thr 0.4-0.7 | typical -16..+6.7, noisy | not stable |
| 3 | Same, scaled by observed scarcity (share of couriers with a plan: 0 below 50%, full at 90%; reference rule when time is plentiful), thr 50%, lam 1.0/s | +13.8 / +11.9 / +8.5 | KEPT (candidate 1) |
| 3 sweep | thr 45/55, lam 0.8/1.2, ramp 40-80 / 60-95 | mean 8.4 / 10.7 / 7.6 / 9.9 / 10.6 / 11.0 (plateau, noise ~2-3) | kept 50/1.0/50-90 |
| 4 | Choose the courier/place by gain - lam*extra (not by gain), acceptance as 3 | typical -8.8, largest -25 | reverted (same lesson as stage 1: the highest-gain tie-break packs load) |

Candidate 1 (revision 9529b995) holdout 12 seeds/class, real service, 0 broken: small +11.4 ± 2.7 (min -5.5), typical +12.0 ± 1.1 (min +6.9), largest +12.2 ± 2.3 (min -5.0);
mean gain +11.9, mean score +12.2. Worst p99 in container (2 vCPU, 3 GiB, capacity 4 x 200 couriers, 50 in flight): 205 ms.

## After candidate 1 (9529b995, verifier PASS) — all on tuning seeds, 8/class, built on 9529b99; none kept
| # | hypothesis / change | tuning gain small / typical / largest | kept |
|---|---|---|---|
| 5 | Choose the courier by gain minus lam*extra seconds (SEL=1/2) | +13.9 / -8.8 / -25 ; +11.4 / -4.8 / -22 | reverted |
| 6 | Among couriers within 3% / 10% of the best gain take the one adding the fewest seconds | +11.1 / -10.9 / -30 ; +3.0 / -48.7 / -88.7 | reverted: the reference tie-break (lowest courier_id = packing load) is much better than "nearest" |
| 7 | Among couriers within 0 / 3% of the best gain take the busiest (most stops) | +12.0 / +3.1 / -7.8 ; +8.9 / -9.3 / -23.0 | reverted |
| 8 | Nearest-courier tie-break only while time is plentiful (scarcity 0 / <= 40) | +7.2 / +11.5 / +3.2 ; +8.5 / +5.2 / -3.9 | reverted |
| 9 | Scarcity from seats used (planned+held orders / total capacity), ramps 30-70, 20-60, 40-90 | mean 11.1 / 11.2 / 11.0 vs 11.4 | reverted: same plateau, signal does not matter |
| 1b | Re-plan the chosen courier's stops after insertion (see #1) | -2.0 (noise) | reverted |

Conclusion: the plateau of candidate 1 (thr 50 %, 1.0 per scarce second, ramp 50-90 % of couriers busy) holds in every variant tried; the gain
comes from accepting more orders when time is scarce but pricing the courier time they use. Remaining budget is kept for verification of candidate 1.
