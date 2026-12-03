#!/usr/bin/env python3
"""Claude Code PreToolUse hook: keeps a seat out of what the rules close to it.

1. The event kit's test sources (FACTORY_CLOSED, colon-separated directories). Seats run
   those checks only through the event harness, as a black box.
2. Later stages' specifications (FACTORY_SPECS, the directory holding stage-N.md). The open
   stage is one more than the number of stage folders in plan/ACCEPTED on the shared
   repository's main branch (FACTORY_HUB). A spec for a stage after the open one is refused,
   so a later spec cannot reach the room before the earlier folder is final.

3. Event harness runs that would check a later stage. `harness run` is allowed as
   `--repo <clone> --stage N`, or as `--build`/`--base-url` with `--stages` naming only
   stages up to the open one. `--all`, `--build` or `--base-url` without `--stages`
   (which runs every stage's checks), and any stage number after the open one are refused.

4. The verifier's independence. Until verification/stage-N/seal for the open stage is on the
   shared repository's main branch, the verifier (FACTORY_SEAT) may not read, search, diff
   or run anything in the open stage's folder: its suite must come from the specification.

It refuses a Read, Grep or Glob that targets a closed path or a directory that contains
one, and a shell command that names a closed path together with a command that reads,
copies or searches files. Running the harness or a simulator by import is allowed.
Exit code 2 refuses the call and shows the reason to the seat.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys

READERS = re.compile(r"(^|[\s;|&(`])(cat|head|tail|less|more|grep|egrep|rg|ag|sed|awk|cp|mv|"
                     r"rsync|tar|zip|strings|xxd|od|nl|diff|vim?|nano|code|open|find|ls|tree|"
                     r"bat|base64)(\s|$)")
SPEC = re.compile(r"stage-(\d+)\.md")


def real(path: str) -> str:
    return os.path.realpath(os.path.expanduser(path)) if path else ""


def closed_dirs() -> list:
    return [real(p) for p in os.environ.get("FACTORY_CLOSED", "").split(":") if p]


def secret_dirs() -> list:
    return [real(p) for p in os.environ.get("FACTORY_SECRETS", "").split(":") if p]


# A shell command that names the seat's credentials in any form is refused outright:
# whatever a tool prints is recorded in the room log, which is published.
SECRET_WORDS = ("anthropic-api-key", "deepseek-api-key", "apiKeyHelper", "CLAUDE_CONFIG_DIR",
                "seat-config", ".config/factory")


def open_stage() -> int:
    hub = os.environ.get("FACTORY_HUB")
    if not hub:
        return 10 ** 6
    r = subprocess.run(["git", "--git-dir", hub, "show", "main:plan/ACCEPTED"],
                       capture_output=True, text=True)
    accepted = {l.strip().rstrip("/") for l in r.stdout.splitlines()} if r.returncode == 0 else set()
    return 1 + sum(1 for a in accepted if re.fullmatch(r"stage-\d+", a))


def sealed(stage: int) -> bool:
    hub = os.environ.get("FACTORY_HUB")
    if not hub:
        return True
    r = subprocess.run(["git", "--git-dir", hub, "cat-file", "-e",
                        f"main:verification/stage-{stage}/seal"], capture_output=True)
    return r.returncode == 0


GIT_READERS = re.compile(r"\bgit\b[^;&|]*\b(show|diff|cat-file|grep|archive|blame|"
                         r"log\b[^;&|]*(-p\b|--patch|-u\b))")


def blind_problem(tool: str, args: dict, stage: int) -> str | None:
    """The verifier before its seal: nothing from the open stage's product folder."""
    folder = re.compile(rf"(^|[^\w/.-]|/)(?<!verification/)(?<!plan/)(?<!measure/)stage-{stage}(/|\b)")
    msg = (f"the verifier writes and seals its suite before it sees any stage-{stage} product "
           f"code; seal first (verification/stage-{stage}/seal on main)")
    if tool in ("Read", "Grep", "Glob", "NotebookRead"):
        for k in ("file_path", "path", "notebook_path", "pattern"):
            v = str(args.get(k, "") or "")
            if folder.search(v):
                return msg
        return None
    command = args.get("command", "")
    if folder.search(command) or GIT_READERS.search(command):
        if GIT_READERS.search(command) and "verification/" in command and not folder.search(command):
            return None
        return msg
    return None


def touches(path: str, closed: str) -> bool:
    """The path is inside the closed directory, or is a directory that contains it."""
    return bool(path) and (path == closed or path.startswith(closed + os.sep)
                           or closed.startswith(path.rstrip(os.sep) + os.sep))


def later_spec(path: str, specs: str, stage: int):
    if not specs or not path:
        return None
    if path.startswith(specs + os.sep):
        m = SPEC.fullmatch(os.path.basename(path))
        if m and int(m.group(1)) > stage:
            return path
    return None


SEPARATORS = {";", "&&", "||", "|", "&", "(", ")", "\n"}


def harness_runs(command: str) -> list:
    """The argument lists of every `harness run` in a shell command."""
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|()")
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError:
        tokens = command.split()
    runs, i = [], 0
    while i < len(tokens) - 1:
        if tokens[i].endswith("harness") and tokens[i + 1] == "run":
            j = i + 2
            while j < len(tokens) and tokens[j] not in SEPARATORS:
                j += 1
            runs.append(tokens[i + 2:j])
            i = j
        else:
            i += 1
    return runs


def option_values(args: list, name: str) -> list:
    """Values of --name: `--name v`, `--name=v`, or every value after `--stages`."""
    values = []
    for k, a in enumerate(args):
        if a == name:
            for v in args[k + 1:]:
                if v.startswith("-"):
                    break
                values.append(v)
                if name != "--stages":
                    break
        elif a.startswith(name + "="):
            values.append(a.split("=", 1)[1])
    return values


def harness_problem(command: str, stage_of) -> str | None:
    """Why a harness run in this command would reach past the open stage, or None."""
    for args in harness_runs(command):
        if "-h" in args or "--help" in args:
            continue
        if "--all" in args:
            return "harness --all runs every stage folder; run --repo <clone> --stage <open stage>"
        stages = option_values(args, "--stage") + option_values(args, "--stages")
        stages += option_values(args, "--implementation-stage")
        single = option_values(args, "--build") or option_values(args, "--base-url")
        if single and not option_values(args, "--stages"):
            return ("harness --build or --base-url without --stages runs every stage's checks; "
                    "run --repo <clone> --stage <open stage>, or add --stages with stages up to "
                    "the open one")
        if option_values(args, "--repo") and not option_values(args, "--stage"):
            return "harness --repo needs --stage <open stage>"
        numbers = [int(s) for s in stages if s.isdigit()]
        if numbers:
            open_now = stage_of()
            later = [n for n in numbers if n > open_now]
            if later:
                return f"harness stage {later[0]} is after the open stage {open_now}"
    return None


def main() -> int:
    try:
        call = json.load(sys.stdin)
    except json.JSONDecodeError:
        return 0
    tool, args = call.get("tool_name", ""), call.get("tool_input") or {}
    closed = closed_dirs()
    specs = real(os.environ.get("FACTORY_SPECS", ""))
    reason = None
    stage = None
    secrets = secret_dirs()
    if os.environ.get("FACTORY_SEAT") == "verifier" and tool in ("Read", "Grep", "Glob",
                                                                  "NotebookRead", "Bash"):
        stage = open_stage()
        if not sealed(stage):
            problem = blind_problem(tool, args, stage)
            if problem:
                print(f"Refused by the factory: {problem}.", file=sys.stderr)
                return 2
    if tool in ("Read", "Grep", "Glob", "NotebookRead"):
        paths = [real(args.get(k, "")) for k in ("file_path", "path", "notebook_path")]
        if tool == "Glob":
            paths.append(real(args.get("pattern", "").split("*")[0]))
        for p in filter(None, paths):
            if any(p == s or p.startswith(s + os.sep) for s in secrets):
                print("Refused by the factory: that path holds the seat's credentials, and "
                      "the room log is published.", file=sys.stderr)
                return 2
            hit = next((c for c in closed if touches(p, c)), None)
            if hit:
                reason = f"{hit} holds the event kit's test sources"
                break
            if specs and tool in ("Grep", "Glob") and touches(p, specs) and not p.endswith(".md"):
                stage = open_stage() if stage is None else stage
                reason = (f"searching {specs} would read later stages' specifications; "
                          f"read stage-{stage}.md directly")
                break
            stage = open_stage() if stage is None else stage
            spec = later_spec(p, specs, stage)
            if spec:
                reason = f"{os.path.basename(spec)} belongs to a later stage; the open stage is {stage}"
                break
    elif tool == "Bash":
        command = args.get("command", "")
        if secrets and (any(w in command for w in SECRET_WORDS)
                        or any(s in command for s in secrets)):
            print("Refused by the factory: the command names the seat's credentials, and "
                  "the room log is published.", file=sys.stderr)
            return 2
        if re.search(r"(^|[\s;&|(])band\b[^;&|]*\bsend\b", command):
            print("Refused by the factory: send room messages with the Band tool "
                  "mcp__jam__jam_reply_to_message, not the band command line; send one "
                  "message per turn.",
                  file=sys.stderr)
            return 2
        problem = harness_problem(command, open_stage)
        if problem:
            print(f"Refused by the factory: {problem}. Work only on the open stage.",
                  file=sys.stderr)
            return 2
        if READERS.search(command):
            for c in closed:
                short = os.path.basename(os.path.dirname(c)) + "/" + os.path.basename(c)
                if c in command or short in command:
                    reason = f"{c} holds the event kit's test sources"
                    break
            if not reason and specs:
                for m in SPEC.finditer(command):
                    stage = open_stage() if stage is None else stage
                    if int(m.group(1)) > stage and ("spec" in command or specs in command):
                        reason = f"{m.group(0)} belongs to a later stage; the open stage is {stage}"
                        break
    if reason:
        print(f"Refused by the factory: {reason}. Run the kit's checks only through the event "
              "harness, work only on the open stage, and build to its specification.",
              file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
