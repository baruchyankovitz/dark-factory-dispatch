# Dark Factory — dispatch track

**BAND Dark Factory Buildathon, Tel Aviv 2026.** Team: Baruch Yankovitz (solo).
Track: `dispatch`, all four stages.

Four coding-agent seats in Band Desktop build a delivery-dispatch service from the written
specification, one stage at a time, with one human message per stage. The idea behind it:
building got fast, checking did not. So the checking is independent, and the rules that
make it trustworthy are enforced in code the seats cannot argue with.

- **Presentation:** [presentation.pdf](presentation.pdf)
- **Video:** https://youtu.be/GQHZXJLklwk
- **How the factory works, what it cost, what went wrong:** [`FACTORY.md`](FACTORY.md)

## Results of the submitted run

| Stage | Time in room | Verdicts | Accepted revision | Held-out gain, mean | Worst p99 |
|---|---|---|---|---|---|
| 1 | 2 h 11 min | 3 PASS | `feaef51` | +24.3 | 122.8 ms |
| 2 | 2 h 35 min | 1 BLOCK, 2 PASS | `9529b99` | +12.2 | 205 ms |
| 3 | 2 h 20 min | 1 BLOCK, 2 PASS | `fbd91d5` | +14.1 | 261 ms |
| 4 | 3 h 12 min | 6 PASS | `acb62ba` | +13.1 | 246 ms |

Gain is the share of the distance from the starting policy to every order delivered on
time, × 100, measured by the band on held-out seeds with the event's simulator. A day below
the starting policy counts as 0, as the judges score it. The judges' held days are not in
the package, so these are the band's own measurements. Stage 2 was dispatched twice;
[`FACTORY.md` §8](FACTORY.md#8-human-input-the-stage-2-rerun-memory-and-usage) says why.

## The band

| Seat | Model | Owns |
|---|---|---|
| architect | claude-sonnet-5-5 | acceptance map, handoffs, rulings, acceptance gates |
| implementer | claude-sonnet-5-5 | the stage folder |
| verifier | deepseek-v4-pro | a suite written and sealed before it sees the stage's new code; verdicts, attacks, planted faults |
| optimizer | claude-sonnet-5-5 | measurement, and the decision module after the first gate |

All four run in Claude Code. Mandates: [`mandates/`](mandates).

## How to read this repository

```text
README.md, FACTORY.md     this file and the factory description
mandates/                 one mandate per seat (built from src/ by factory/build_mandates.py),
                          and global-CLAUDE.txt, which every seat also loaded (FACTORY.md §8)
room-1.json … room-4.json the four stage rooms, downloaded from Band unchanged
usage.json                tokens per model (python -m harness usage)
stage-1/ … stage-4/       the service at each stage: Dockerfile, RUN.md, source
plan/                     the architect: stage-N/map.md (requirements to checks),
                          stage-N/accept.txt (gate output), OWNERS, ACCEPTED
verification/             the verifier: stage-N/seal (hashes of the sealed suite),
                          stage-N/suite/ (sealed checks; suite/added/ for later ones),
                          verdict-<revision>.md, faults.md, added, attacks.md (stages
                          1-3), screens/ (stages 2-3)
measure/                  the optimizer: per-stage tooling, experiments.md,
                          report-<revision>.json, reference.json
factory/                  the controls: guard.py (hook on every read, search and shell
                          call), ownership.py (hook on the shared repository),
                          accept_check.py (acceptance program), setup.sh, seat-claude, room_stats.py, heavy
src/, configure-seats.sh, DISPATCH.md, dispatch/   mandate sources, seat setup, the
                          dispatch template and the four texts sent in this run
```

Good places to start:

- A review that changed the code: stage 2's BLOCK in
  `verification/stage-2/verdict-1ca8e2952502ba73dd9e86ea97e6ce4ca56f314c.md`, then the fix
  `478f424` and the PASS that followed.
- The gate that held: stage 4's first `accept_check` refusal and the architect's answer in
  `room-4.json`.
- The verifier working blind: its tool calls in each room before `verification/stage-N/seal`
  lands on main. The guard refused two attempts to list the open stage's folder
  (`room-3.json` at 11:48:55Z, `room-4.json` at 20:14:41Z). It did read the accepted previous
  stage's code (FACTORY.md §5).
- A push the hub refused: `room-1.json` at 22:54:38Z. The optimizer's merge commit carried a
  file the verifier owns.

## Running a stage

Each `stage-N/RUN.md` says how to build and start that stage's service from a clean
container. To check a folder with the event harness, from the event kit:

```sh
python -m harness run --track dispatch --repo <this repo> --stage N --mode isolated
```
