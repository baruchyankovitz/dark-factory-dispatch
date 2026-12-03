# FACTORY.md — a four-seat dark factory that enforces its own rules

This factory builds a staged service from a written specification with no human in the loop
after one task message per stage. Four Claude Code seats share one Band Desktop room per stage
and one git repository. What makes it different from a set of well-written prompts is that
the rules that decide whether the work can be trusted are **enforced by code the seats cannot
talk their way around**: a hook in front of every tool call, a hook on the shared repository,
and an acceptance program that reads the git history.

In the submitted run (r06) all four stages were accepted by the factory's own gates, with
one human message in each room. Stage 2 had to be dispatched twice after my laptop went to
sleep in the middle of the first attempt; §8 gives the details.

## 1. Seats

| Seat | Harness | Model | Effort | Owns | Never does |
|---|---|---|---|---|---|
| `architect` | Claude Code | claude-sonnet-5-5 | medium | the acceptance map (`plan/`), the handoff, rulings on ambiguity, gate 1 and gate 2, the final report | write or fix product code |
| `implementer` | Claude Code | claude-sonnet-5-5 | medium | the stage folder (`stage-N/`) | read the verifier's suite or the shipped test sources |
| `verifier` | Claude Code | **deepseek-v4-pro** | high | the acceptance suite, verdicts, attack pass, planted faults (`verification/`) | look at product code before its suite is sealed; fix code |
| `optimizer` | Claude Code | claude-sonnet-5-5 | high | measurement (`measure/`), and after gate 1 the decision module named in `plan/OWNERS` | change anything outside that module |

The verifier runs on a different model family on purpose: a checker that thinks like the
author tends to miss what the author missed. It reaches DeepSeek through Claude Code's
Anthropic-compatible endpoint, so the same hooks and usage logs apply to it.

Every mandate is built from the seat's own file plus a shared `protocol.md` (message types,
handoff rules, turn rules, git rules) by `factory/build_mandates.py`. Nothing in a mandate
names this track.

## 2. How a stage runs

1. **Dispatch.** The human pastes one task message: the stage, the specification path, the
   repository, the harness command and the factory tools. Nothing else is typed in the room.
2. **Map.** The architect turns every requirement into a numbered acceptance map
   (`plan/stage-N/map.md`) and splits the stage into 2–4 work items.
3. **Handoff.** One `HANDOFF` to all three seats carries the full specification text
   verbatim and the map by file and commit. Over 15,000 characters it goes in numbered parts,
   each sent as the reply to the first `ACK` on the previous part.
4. **Blind suite.** The verifier writes its acceptance suite from the specification and the
   map alone, and **seals** it (`verification/stage-N/seal`: SHA-256 and path of every suite
   file) within 20 minutes, then posts `MAP-REVIEW` and the seal hash.
5. **Build.** The implementer builds and commits as soon as something works; it never waits
   for the seal. It offers each work item as a `CANDIDATE` with an exact revision.
6. **Verdict.** The verifier judges each candidate from a clean clone and a clean container:
   sealed and added checks, the event harness, a restart test (`kill -9`), an attack pass and
   planted faults. `PASS` or `BLOCK`, always naming the revision.
7. **Gate 1.** A `PASS` on `scope: complete` makes that revision the reference. The
   architect hands the decision module to the optimizer in `plan/OWNERS`.
8. **Optimize.** The optimizer measures the reference and its candidates on tuning and
   held-out seeds with the event's simulator, scoring each day the way it is judged
   (`max(0, gain)`, 0 for a broken day), plus p99 latency in the container. Each candidate
   needs a verifier `PASS` and an optimizer `MEASURE` on the same revision.
9. **Gate 2.** The architect runs the harness in isolated mode and `accept_check.py`. Only
   `ACCEPTABLE` lets it write `plan/ACCEPTED`; then it posts `FINAL`.

## 3. Rules enforced in code

| Mechanism | Where | What it refuses |
|---|---|---|
| `factory/guard.py` | Claude Code `PreToolUse` hook on every seat | reading the shipped test sources or a later stage's spec; harness runs that overshoot (`--all`, a stage above the open one, `--repo` without `--stage`); commands that name credentials; **the verifier reading, searching, diffing or running anything in the open stage's folder until its seal is on main** |
| `factory/ownership.py` | `pre-receive` hook on the shared repository | a push that touches paths its author does not own; any change to a stage listed in `plan/ACCEPTED`; a seal whose paths or hashes do not match on first push; any later change to a seal or a sealed file; nested repositories and build junk |
| `factory/accept_check.py` | run by the architect at gate 2 | a stage folder changed after its revision; a seal changed after sealing or newer than a verdict; no `PASS` on exactly this revision; no fault test; no optimizer report, a broken day, a class below the reference, or p99 over 30% of the limit; the harness not claiming the stage in isolated mode |
| `factory/heavy` | wraps builds and long measurements | two heavy jobs at once on one machine |

Why code and not instructions: in a development run (r05, §9) a ruling told the implementer
to commit before the seal to save time. Every seat followed the instruction they were given,
and the stage could not be accepted. Since then a ruling cannot set a factory rule aside, and
the rules that protect independence cannot be broken by any seat, including the lead.

## 4. Design choices and what they cost

| Choice | Why | Cost |
|---|---|---|
| Verifier on another model family (DeepSeek) | independent judgement, not a second opinion from the same model | one extra provider, one extra key; DeepSeek doubles its price at peak hours, so dispatches go outside them |
| Verifier blind until its seal, enforced by the guard | the suite comes from the specification, not from the code | about 17–20 minutes before the first verdict; some sealed checks turn out wrong and are withdrawn and replaced, with the reason recorded |
| Implementer never waits for the seal | waiting deadlocked development runs | the seal is evidence of independence, not of order |
| Dedicated optimizer that owns one module after gate 1 | the decision quality is 30% of the judging and needs its own seat and measurement | one more seat's tokens; every candidate goes through the verifier again |
| Optimizer scores as judged (`max(0, gain)`, broken day = 0, class means, holdout seeds) | a rule like "never lose a single day" ships the starting policy and scores 0 | more simulated days per decision |
| Mature libraries for infrastructure (Starlette, uvicorn) | a hand-written HTTP server in r05 broke the latency budget and had to be rewritten late | pinned dependencies installed at build time |
| One room per stage, one dispatch per stage | a stage can be checked, and balances topped up, between stages | four human messages instead of one |
| Short turns | a reply leaves the room only when its turn ends; a 63-minute turn hid a seal for an hour | more, smaller turns |

## 5. How the factory catches and recovers from bad work (r06)

- **The guard kept the verifier blind.** In stage 1 it refused the verifier's attempts to read
  product code before its seal three times, and again in stages 2, 3 and 4. The verifier sealed at 17
  minutes in stage 1 and judged after that.
- **A review that changed the code.** Stage 2's first candidate (`1ca8e29`) was `BLOCK`ed:
  with two couriers of capacity 1, an overdue order planned for a busy courier was not moved
  to the idle one at the tick. The verifier attached a minimal reproduction; the implementer
  fixed it in `478f424`; the verifier re-ran the reproduction and passed it.
- **Two seats found the same regression independently.** In stage 3 the verifier `BLOCK`ed
  `184a7dd`: on seed 7 the simulator rejected a route that changed the stop a moving courier
  was heading to (a stage-2 rule the stage-3 change broke). The optimizer, measuring the
  same revision, hit the same rule break on all six of its tuning days and traced it to one
  courier and one tick. The implementer fixed it in `c3053c4`; both re-checked.
- **The gate held, and the lead did not waive it.** In stage 4 the first `accept_check`
  refused `6c5e991`: no fault test yet, and the 50-couriers-offline-at-once line had p99
  601 ms, over the factory's 300 ms ceiling (the spec allows 1 s). The architect answered
  "I cannot waive it" and approved a narrow interface change instead: the retry of displaced
  orders searches a bounded set of plans. The optimizer traded a little value
  (+13.37 to +13.12) for p99 246 ms, the verifier planted four faults, and the stage passed.
  This is exactly where r05 had failed (§9).
- **Planted faults.** Stage 1: 3 planted, 3 caught. Stage 2: 3 planted, 3 caught; one of
  them needed a new check (`suite/added/shared_travel_floor.py`) before it was caught.
  Stage 3: 3 caught. Stage 4: 4 planted, each caught by a sealed check.
- **Attack passes.** Stage 1: 34 probes (boundaries, sequences, clock skew, limits), no
  defect. Stage 2: about 26 probes, no defect.
- **Wrong checks are withdrawn, not edited.** In stages 1 and 2, ten sealed checks each turned
  out to be the verifier's own mistakes. They stay sealed and unchanged; each is listed as
  withdrawn in `verification/stage-N/added` with a corrected check beside it.
- **The gate refuses until the evidence exists.** At stage 1's gate the first
  `accept_check` run failed because the verdict and the measurement report for the chosen
  revision were not yet committed; the seats committed them and the second run passed.
- **Restart and upgrade.** Every verdict includes `kill -9` and a restart; stage 2 also
  imported a real mid-day stage-1 export.

## 6. Results of the submitted run (r06)

| Stage | Delivery in room | Verdicts | Accepted revision | Held-out gain over the starting policy (small / typical / largest, mean) | Worst p99 at 50 in flight |
|---|---|---|---|---|---|
| 1 | 2 h 11 min | 3 PASS | `feaef51` | +13.4 / +28.2 / +31.3, **mean +24.3** | 122.8 ms |
| 2 | 2 h 35 min | 1 BLOCK, 2 PASS | `9529b99` | +11.4 / +12.0 / +12.2, **mean +12.2** | 205 ms |
| 3 | 2 h 20 min | 1 BLOCK, 2 PASS | `fbd91d5` | +12.7 / +15.3 / +14.3, **mean +14.1** (verifier's own seeds: +14.6) | 261 ms |
| 4 | 3 h 12 min | 6 PASS | `acb62ba` | +12.2 / +14.0 / +13.2, **mean +13.1** | 246 ms |

Gain is `100 × (value − starting) / (sum of order prices − starting)`, measured by the
optimizer on held-out seeds with the event's simulator; the verifier re-measures each
candidate on its own seeds. The judges' held days are not available locally.

Delivery is measured from the first to the last text message a seat sent in the stage's
room: **10 h 18 min** for the four stages together (10 h 40 min if every seat event counts,
such as joining the room and tool calls). Stage 2's time covers the second attempt only
(§8).

One human message per room; every seat addressed every other seat and was answered. Work
was spread across the seats. Share of tool calls per stage: verifier 37–54%, optimizer
20–33%, implementer 11–21%, architect 9–13% (`python3 factory/room_stats.py room-N.json`).
The verifier does the most work by design: it builds, attacks and re-measures every
candidate from a clean clone.

## 7. Measured spend

Tokens come from `usage.json` (`python -m harness usage`, 17 seat sessions; §8 says which
session was left out and what is not in it). Cost is at list prices.

| Model | Seats | Sessions | Input | Cache write | Cache read | Output | Cost |
|---|---|---|---:|---:|---:|---:|---:|
| `claude-sonnet-5-5` | architect, implementer, optimizer | 12 | 1,696 | 13,079,606 | 69,273,025 | 612,270 | **$45.75** |
| `deepseek-v4-pro` | verifier | 5 | 692,815 | 0 | 112,546,688 | 976,191 | **$6.16** |
| **Total** | | 17 | | | | 1,588,461 | **$51.91** |

- **Sonnet** is priced with the event harness's own table (`PRICES` in `harness/usage.py`:
  $2 input, $2.50 cache write, $0.10 cache read, $10 output per million tokens). Cache
  writes are most of it: $32.70, against $6.93 for cache reads and $6.12 for output.
- **DeepSeek** has no row in that table, so the harness shows it as unpriced. I priced it
  from DeepSeek's list (api-docs.deepseek.com, December 2026): off-peak $0.66 per million
  input tokens on a cache miss, $0.022 on a cache hit and $1.98 per million output tokens,
  double at peak hours (03:00–06:00 and 08:00–12:00 Israel time on weekdays). Each of the
  verifier's 516 messages is priced by its own timestamp; the per-message totals match
  `usage.json` exactly.
- **DeepSeek by stage:** $0.86, $2.76, $1.14 and $1.40. Stage 2 ran mostly at peak hours
  ($2.59 of its $2.76); the other stages ran entirely off-peak.
- The verifier wrote 61% of all output tokens for 12% of the cost.
- Not in this table: the first, discarded attempt at stage 2, which cost $6.65 more (§8).
  With it, the run cost $58.56.

## 8. Human input, the stage-2 rerun, memory and usage

I report this plainly because Agent Teamwork asks for no steering and no reruns.

- **One message per room.** Each stage was started by pasting `dispatch/DISPATCH-stage-N.txt`
  into a new room with the four seats. Nothing else was typed in any submitted room, and no
  seat asked the human anything.
- **Stage 2 was dispatched twice.** The first attempt started at about 07:05 on
  December 2. At about 08:44 my laptop's lid was closed and the machine slept in the middle
  of the stage. I chose to start the stage over rather than resume it, and deleted the
  room. A cleanup script stopped the seats, backed up everything from the attempt (the
  shared repository, its eight seat sessions, its working files and containers, and a
  download of the room's last 312 messages, 08:42 to 09:04), checked the backup, and only
  then removed the attempt from the run and reset the shared repository to `f2f80e1`
  (stage 1 accepted). I dispatched stage 2 again from the same dispatch file in a new room
  at 10:17. The band's first commit of the
  second attempt, `1063614`, has `f2f80e1` as its parent. Under the guide's rules this is a
  rerun. The nine commits of the first attempt are not in this history; the backup is
  kept and I can share it on request.
- **What the second attempt's numbers leave out.** `room-2.json`, stage 2's delivery time
  and `usage.json` cover only the second attempt, because the harness reads the seat
  folders and the first attempt was removed from them. Priced the same way from its
  backed-up sessions, the first attempt cost **$6.65** (Sonnet $5.66, DeepSeek $0.99), so
  everything spent on this run, both attempts included, is **$58.56**.
- **Memory was empty at the start.** Seats start through `factory/seat-claude`, which gives
  each one a clean Claude Code configuration folder: no global `CLAUDE.md` or `AGENTS.md`,
  no skills, plugins or MCP servers, no claude.ai connectors. Every seat memory folder was
  empty when checked after the run, and the run's folders were created at 22:57 on
  December 1, minutes before the first dispatch. A seat's standing instructions are exactly
  its file in `mandates/` (set with `configure-seats.sh`), plus the guard and its
  environment from `factory/setup.sh`.
- **One session left out of `usage.json`.** Session `75a1c262-2926-40a4-aafe-9d876c4d2053`
  was the operator's setup session (it ran in the previous run's architect folder and
  touched this run's folder while creating it). It was excluded with `--exclude`, as the
  guide allows. It held 32,129 Sonnet output tokens.
- **What the operator committed.** Only files at the root of this repository and the
  factory's own tools (`README.md`, `FACTORY.md`, `mandates/`, `room-N.json`, `usage.json`,
  `factory/`, `src/`, `dispatch/`, `configure-seats.sh`, `DISPATCH.md`), on top of the
  band's 96 commits, which are pushed unchanged. Nothing under `stage-N/`, `plan/`,
  `verification/` or `measure/` was written by a person.

## 9. How the factory got here (development runs)

| Run | What broke | What changed |
|---|---|---|
| r02 | holdout measurement took longer than the stage | seed counts sized by timed runs; fast local measurement under the lock |
| r03 | the Mac slept; room messages sent from the shell were blocked; the implementer waited for a seal that never came | keep-awake on install; room messages only through Band's reply tool |
| r04 | a long handoff split across tool calls; only one reply per message per turn passed | one message per turn; a 15,000-character cap; numbered parts acknowledged in a chain |
| r05 | stage 1 scored well but was refused: a ruling allowed a commit before the seal; sealed files were rewritten; a 63-minute turn hid the seal | the implementer never waits; the guard keeps the verifier blind instead; the hub freezes sealed files; rulings cannot set rules aside; short turns; mature libraries |

## 10. Standing it up

Everything the factory needs is in this repository: `mandates/` (built from `src/` by
`factory/build_mandates.py`), `factory/` (hooks, acceptance program, run setup, seat
launcher, room statistics, heavy-job lock), `configure-seats.sh` and the dispatch template
`DISPATCH.md`. `dispatch/` holds the four texts sent in this run.

Requirements: Band Desktop with four seats, Claude Code, Docker (on macOS, Colima works:
`colima start --dns 1.1.1.1 --dns 8.8.8.8`), Python 3.12, the event kit checked out as
`<workspace>/tlv-buildathon-2026`, an Anthropic API key and, for the verifier, a DeepSeek
API key.

1. Clone this repository as `<workspace>/factory-kit` (the scripts find each other by
   that layout; `configure-seats.sh` assumes `~/dev/factory-kit`, edit `KIT` otherwise).
2. Put each key alone in a file under `~/.config/factory/` (`anthropic-api-key`,
   `deepseek-api-key`), mode 600. Seats read them through `apiKeyHelper`; the guard refuses
   any command that names them.
3. Rebuild the mandates if you change `src/`: `python3 factory/build_mandates.py`.
4. Create a run: `FACTORY_VERIFIER_PROVIDER=deepseek FACTORY_SONNET_AUTH=api bash factory/setup.sh <workspace> <run> dispatch`.
   It checks Docker and the network first, then makes a bare `hub.git` with the ownership
   hook, one clone per seat with its settings and guard, and the dispatch texts.
5. Start each Band seat through `factory/seat-claude` (a clean Claude Code configuration
   per seat), then point the seats at their clones and set their instructions from
   `mandates/`: `bash configure-seats.sh <run> <owner>`, in your own terminal.
6. Keep the machine on power with the lid open for the whole run.
7. Open a room per stage with the four seats, paste `DISPATCH-stage-N.txt`, and type nothing
   else until `FINAL`. Download the room as `room-N.json`.
8. Read a finished room with `python3 factory/room_stats.py room-N.json`.

To point the factory at a different problem, change the dispatch text and the specification
paths; the mandates and tools stay as they are.

## 11. What I would change

- **A seat that judges the user interface as its first demanding user**, not only whether
  its states are correct. The console is correct in every state the spec names, but plain.
- **More planted faults per stage** (about 15 instead of 3 or 4), spread across the map.
- **The judging formula written into the dispatch**, so the optimizer does not have to read
  it from the guide; and the optimizer's full time budget used before it stops.
- **Two builders on disjoint slices** where a stage splits naturally (service and console).
- **A dry run of the sealed suite against a stub**, to cut the number of withdrawn checks.
- **Seats in sandboxes**, so only the coding seat can touch the repository it owns, on top
  of the hooks.
- **A run that survives the machine sleeping**: the stage-2 rerun (§8) came from a laptop
  lid, not from the factory.
