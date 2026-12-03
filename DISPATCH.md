# The dispatch message

This is the human input of a run: one message per room. `factory/setup.sh` fills in the
paths and writes two versions to the run folder:

- `DISPATCH-stage-1.txt` … `DISPATCH-stage-4.txt`: one room per stage (recommended).
  Open a new room with the four seats for each stage, send that stage's text once, and open
  the next room only after the band has posted `FINAL` for the stage. Save each room's
  download as `room-<N>.json`.
- `DISPATCH-all.txt`: one room for all four stages. Send it once and nothing after it. Save
  the download as `room.json`.

It says what to build, where, and with which tools. It chooses no design and carries
nothing from a later stage.

-----BEGIN-----
@architect You are the lead seat. With the band (@implementer, @verifier, @optimizer),
<SCOPE>

Specifications: <WORKSPACE>/tlv-buildathon-2026/challenges/<TRACK>/spec/<SPECS>
Open each one only when its stage starts.

Shared result repository: <RUN>/hub.git
Each seat works in its own clone of it: <RUN>/seats/<seat name>
Folders in the result repository: stage-1/, stage-2/, stage-3/, stage-4/

Event harness (run from <WORKSPACE>/tlv-buildathon-2026 with its .venv active):
  python -m harness run --track <TRACK> --repo <clone> --stage <N> --out <RUN>/checks/<new name>
  add --mode isolated for the final check of a stage; that is how it is judged.
How entries are judged: <WORKSPACE>/tlv-buildathon-2026/docs/participant-guide.md,
sections "Rubric" and "Do not write to the tests", and the track's score section if it has one.
SIM|Simulator and scenario generator supplied by the event:
SIM|  <RUN>/sim/world.py, used as the guide's
SIM|  score section describes, with the current stage's setting only.

Factory tools: <KIT>/factory
  heavy-job lock: <KIT>/factory/heavy <command>
  acceptance check: <KIT>/factory/accept_check.py
Harness output folders: <RUN>/checks/

Run to your final report without asking me anything.
-----END-----
