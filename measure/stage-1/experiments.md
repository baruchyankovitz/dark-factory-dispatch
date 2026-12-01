# Stage 1 experiments (optimizer)

Reference = revision 7a20846574ce3fa52361e606eaef1c001d577e66 (§12 policy). Gain = 100*(value-ref)/(sum_prices-ref),
unclipped; classes small (750 orders/30 couriers), typical (3000/120), largest (5000/200); tuning seeds 8 per class
(seeds.json), holdout 12 per class. Hypotheses were ranked on a fast in-process copy of the service that reproduces the
real service's value exactly (checked on two days), then every kept change was re-measured on the real service.

| # | hypothesis / change | tuning gain (small / typical / largest) | kept |
|---|---|---|---|
| 1a | Accept lower: threshold 0.5/0.25/0 (accept any positive-gain order) | +5.7 / -27 / -31 (0.5); worse below | reverted: myopic acceptance spends courier time later orders need |
| 1b | Refuse harder: threshold 0.9/0.95/1.0 | -70 / -0.6 / -2.3 (0.9) | reverted |
| 2 | Choose courier by gain less courier seconds used (lam 0.1..2), acceptance unchanged | all negative (-2..-27) | reverted: the reference's lowest-id tie-break packs load onto few couriers and that helps |
| 3 | Same with negative lam (prefer packing harder) | all negative | reverted |
| 4 | Decision change: accept only if gain - lam*extra_courier_seconds >= thr*price (opportunity cost of courier time), selection as reference. lam 1.0 thr 0.6 | +14.1 / +18.8 / +16.6 | promising, but loses on lighter loads (see 5) |
| 5 | Same, scaled by observed scarcity = queued orders per courier (0 below 60%, full at 100%): ref rule when time is plentiful | +14.3 / +22.5 / +24.6 (tuning); lighter-load classes (12.5 and 15 orders/courier) ~0 | KEPT: revision f89ac0f7 |

Candidate f89ac0f7 on holdout (12 seeds/class, real service, 0 broken): small +12.05 ± 0.61 (min +8.8), typical +21.31 ± 0.80 (min +17.0),
largest +23.06 ± 0.91 (min +19.3); mean +18.8. Worst p99 in container (2 vCPU, 3 GiB): 164 ms.

## Candidate 2 (feaef51e)
| 6 | Heavier price on a scarce courier second: 1.0 -> 1.5 per second (same rule, scarcity ramp 60-100% queued/courier). Ramp/lam/thr grids on the fast copy: lam 1.2 +13/+26/+28, lam 1.5 +15/+30/+32 (tuning), small light-load loss <= 0.07% of prices | kept: holdout small +13.4 ± 1.5, typical +28.2 ± 1.1, largest +31.3 ± 0.6 (mean +24.3), worst p99 123 ms in container |
| 7 | Reorder the chosen courier's queue (exhaustive <= 5 orders) after insertion | no change (queues are short) | reverted |
| 8 | Idle courier with empty queue takes the best order from another courier's queue | no change (+/-0.3) | reverted |
