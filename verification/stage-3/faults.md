# Stage 3 fault test

Run once, before the first PASS on a complete candidate, against a scratch clone of
c3053c4. One fault planted at a time, service rebuilt/restarted, suite run to confirm the
check that catches it. Each fault breaks a different critical requirement.

| Requirement broken | Fault | Check that caught it |
|---|---|---|
| S3.2/S3.3/S3.4 (traffic rate) | geo.rate always returns 20 (traffic ignored) | S3.2 rate_boundary, S3.3 travel_rate_at_departure, S3.4 promised_by all FAIL |
| S3.6 (shift validation) | validation.shift accepts start >= end (check neutralised) | S3.6 shift_validation_and_record FAIL |
| S3.20 (eta) | eta.of returns None for every order | S3.20 eta_computed FAIL |

No gap: every planted fault was caught by the sealed suite. Files restored to c3053c4 after.
