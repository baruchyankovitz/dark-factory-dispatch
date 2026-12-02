# Stage 2 attack pass

Ran before the first PASS on a complete candidate (478f424). Probes were grouped by class
and run as scripts (not one command per probe). No real defect was found; every apparent
failure traced to a probe-setup mistake or a legitimate policy refusal, not the service.

Classes tried and probe counts:

| Class | Probes | Notes |
|---|---|---|
| boundaries/validation | 12 | capacity 0/5/-1/bool/float/str; price 999/100001/float/str; at -1/float/str/bool; as_of non-digit/negative/float/repeated/unknown-id-first; malformed JSON, unknown & nested-extra fields; location extremes |
| sequences/rare | 6 | idempotent replay & key reuse; report replay; out-of-order (non-first) report; same-order cross-courier; redispatch on delivery; state-transfer (export/import) + idempotent replay after import |
| skew | 4 | one courier burst (capacity 4, 20 orders); 50-way concurrency on one courier; one key reused 20×; capacity-4 shared-travel (4 on board, odd blocks) |
| limits | 3 | 200 couriers × capacity 4 reset+place latency; as_of with 100/200 orders; as_of latency < 1 s |
| restart | 1 | kill -9 + restart, state/idempotency preserved (also a step-9 check) |

Total ~26 scripted probes across the five classes above, plus the stage-1-compatibility
import and the browser console run. Outcome: no blocking finding. The 5 apparent failures
were: 3 probe-setup mistakes (missing reset → 401, wrong courier token → 401/403, and
expecting a late order to be accepted → 409), and 1 legitimate policy refusal of a 14th
saturated-courier order (gain < 3/4 price, per the spec policy). None cite a spec
requirement the service violated.
