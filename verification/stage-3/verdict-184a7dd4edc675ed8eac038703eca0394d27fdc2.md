BLOCK 184a7dd4edc675ed8eac038703eca0394d27fdc2
scope: complete (revision for the rulings)

## Blocking finding (1)

### S2.8 — a courier on its way keeps its next stop (continuing stage-2 requirement)

The stage-3 map keeps S2.8 unchanged (it is not in the Changes list). S2.8: "A courier on
its way keeps its next stop … While it is on its way, a new route for it must start with
that same stop."

Reproduce (reference simulator, `/Users/baruchyankvtz/dev/band-work/r06/sim/world.py`):

```python
from world import make_day, World, Http
day = make_day(7, stage=3, orders=200, couriers=30, restaurants=30)
World(day, Http("http://127.0.0.1:<port>"), stage=3).play()
```

raises

```
WorldError: route {'courier_id': 'c003', 'stops': [{'order_id': 'o11', 'action': 'pickup'},
{'order_id': 'o5', 'action': 'pickup'}, {'order_id': 'o5', 'action': 'dropoff'},
{'order_id': 'o11', 'action': 'dropoff'}]} at 6965 changes the stop the courier is on its way to
```

The same WorldError fires on the typical day (courier c027 at 8420) and the largest day
(courier c047 at 9413) with seed 7, so it is systematic, not a rare edge.

Expected: while a courier is moving toward its route's first stop, a response that gives it
a new route must keep that same first stop (only the response to that courier's own report
may reorder the remaining stops).

Actual: the service emits a `routes` entry whose first stop differs from the stop the courier
is already on its way to — a later-dispatched order's pickup is placed in front of the
in-flight stop. The courier's plan can carry a not-yet-dispatched order's stops before the
held (in-flight) stop, and when that order is later dispatched the route's first stop flips.

## Non-blocking notes

- My three sealed checks S3.11 / S3.18 / S3.24 were wrong (setups/expectations), found against
  this revision which is otherwise correct on them; they are withdrawn and corrected in
  `suite/added/corrections.py` (all 4 corrected checks pass).

## What passed

- Sealed suite + corrections: every S3.1–S3.26 requirement passes (24 sealed pass; the 3
  sealed failures are the withdrawn checks, each confirmed correct by `corrections.py`).
- Event harness: stage 1 pass, stage 2 pass, stage 3 pass (highest contiguous stage 3).
- Simulator: small seeds 11 and 3 pass; small/typical/largest seed 7 all hit the S2.8 rule.

next: after S2.8 is fixed and re-offered, I re-run the suite + harness + simulator, then
continue with earlier-stage suites, restart (SIGKILL), console browser, attack pass, fault test.

revision: 184a7dd4edc675ed8eac038703eca0394d27fdc2
folder:   stage-3
commands: fresh clone + checkout 184a7dd; local run per RUN.md (venv: starlette 0.46.2, uvicorn 0.34.3);
  SERVICE_URL=… suite/stage3_suite.py; SERVICE_URL=… suite/added/corrections.py;
  harness run --track dispatch --repo <clone> --stage 3;
  world.make_day(seed, stage=3) + World(...).play() for small/typical/largest.
results:  suite 24 pass / 3 withdrawn; corrections 4 pass; harness stage 1,2,3 pass;
  simulator WorldError (S2.8) on small/typical/largest seed 7.
files:    verification/stage-3/added; verification/stage-3/suite/added/corrections.py;
  verification/stage-3/verdict-184a7dd4edc675ed8eac038703eca0394d27fdc2.md
