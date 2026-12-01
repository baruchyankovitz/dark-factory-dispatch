# Attack pass (stage 1) — before first PASS

34 probes across 4 classes, run against revision 7a20846574ce3fa52361e606eaef1c001d577e66.
**0 defects found.**

| Class | Count |
|---|---|
| boundaries | 18 |
| sequences | 7 |
| skew | 3 |
| limits | 6 |

Classes probed (values not recorded):
- boundaries: bool-as-int (price/at), price 999/1000/100000/100001, dropoff 399/400,
  negative and very large `at`, unknown top-level and nested fields, empty body,
  malformed JSON, duplicated JSON key, idempotency-key at 200 and 201 chars,
  special characters in ids.
- sequences: double deliver, pickup before dispatch, out-of-order `at`, interleaved
  reports/ticks, export/import continuity, foreign import, restart.
- skew: 30 orders on one courier, 10 on one restaurant, 20 sequential ticks.
- limits: 50 concurrent orders, 20 concurrent ticks (same and differing `at`),
  limit 200/201, empty summary/ledger.

Note: concurrent ticks with differing `at` correctly return 409 stale_time for the
out-of-order ones (not a defect). Same-`at` concurrent ticks: all 200, exactly one
dispatch (no double dispatch).
