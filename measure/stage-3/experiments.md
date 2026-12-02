# Stage 3 experiments (optimizer)

Scratch = engine of c3053c4 (implementer's fix of the S2.8 on-its-way break found on 486c634) + the policy variant; real service, simulator audit
(stage=3), local processes. Gain = 100*(value-ref)/(sum_prices-ref), unclipped; tuning 8 seeds/class (3001-3008, 3101-3108, 3201-3208),
holdout 12/class (9601.., 9701.., 9801..). Reference value as % of day prices (tuning): small ~50, typical ~58, largest ~61 (refused 33-50 %).
Variants kept in scratch/ (policy_reference.py = c3053c4 policy; policy_e3f.py = best so far).

| # | change (all on top of the previous kept) | tuning gain small / typical / largest (mean) | kept |
|---|---|---|---|
| 1 | Carry over stage-2 keeper: charge scarce courier seconds (plan-end increase with rate(t) travel), share 75% -> 50% as scarcity 0->100 (busy couriers 50->90 %) | +4.6 / +4.9 / +4.4 (4.7) | kept |
| 2 | Dispatch window 1800 -> 600 / 3600 / 7200 / unlimited (couriers commit earlier; reference holds the order in plan until 1800 s before ready_at) | 600: -13.0/-13.9/-12.7; 3600: +6.8/+9.2/+8.8; 7200: +7.8/+9.0/+9.1 (8.6); unlimited: +7.2/+8.8/+8.7 (8.3) | kept 7200 |
| 3 | Scarce-second cost 1.0 -> 2.0 / 3.0 / 4.0 per second | 2.0: 12.5; 3.0: 12.8; 4.0: 10.7 | kept 2.0 |
| 3b | Scarce share 50 -> 35 / 62 | 6.8 / 12.8 | no |
| 3c | Scarcity ramp start 50 -> 20 % busy (cost 2.0) | +11.8 / +14.7 / +15.7 (14.0) | kept (= e3f) |
| 4 | Ramp 0-70, cost 3; ramp 20-90 cost 3 share 62; always scarce | -2.4 / +4.8 / -1.1 | reverted: too much scarcity hurts |
| 5 | Scarcity counted over on-shift couriers only (now read off an idle courier without a shift) | +10.0 / +14.8 / +14.1 (13.0) | reverted: no gain |

Candidate (e3f) holdout 12/class on c3053c4 engine: small +12.7 ± 1.3 (min +6.0), typical +15.3 ± 1.4 (min +2.5), largest +14.3 ± 0.8 (min +11.0); mean gain +14.07, 0 broken.
Reference c3053c4 holdout: 0 broken. Container limits for the reference (2 vCPU, 3 GiB): worst p99 200.9 ms (50 same-instant POST /orders).

## Candidate 1 = fbd91d5 (policy e3f; verifier verdict pending). Holdout 12/class vs c3053c4 holdout: small +12.7 ± 1.3, typical +15.3 ± 1.4, largest +14.3 ± 0.8; mean +14.07; 0 broken. Worst p99 261 ms (same-instant order burst; reference 201-216 ms, candidate re-run 253/258 ms).
Fine tuning on fbd91d5 (tuning 8/class, mean gain; e3f = 14.0): cost 2.5/s -> 12.4; ramp start 30 % -> 13.3; scarce share 55 % -> 13.1. Plateau: kept 200 / 20-90 / 50.
