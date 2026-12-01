# Fault test (stage 1) — before first PASS

Three planted faults, one at a time, each breaking a different critical requirement.
Rebuilt and run against the suite; all three caught.

| Requirement | Fault planted | Check that caught it |
|---|---|---|
| S1.46 (split parts sum to price) | `platform = price - restaurant - courier + 1` | S1.46 — expected 1660, got 1661 |
| S1.15 (stale_time) | disabled `at < max_at` check | S1.15 — expected stale_time, got no_capacity |
| S1.50 (Idempotency-Key required) | missing key defaults to "default" | S1.50 — expected 422, got 201 |

No gap found: each fault was caught by an existing sealed check.
