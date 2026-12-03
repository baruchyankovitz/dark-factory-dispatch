#!/usr/bin/env python3
"""The factory's acceptance gate: a stage is accepted only if this exits 0.

    accept_check.py <clone> --stage N --revision <full hash> --harness-report <report.json>

It reads only what the seats committed and what the event harness wrote, and refuses unless:
  - the stage folder is complete at the revision and unchanged since, and earlier stages are accepted;
  - the verifier's suite was sealed once, before any verdict, and is unchanged since;
  - the verifier committed a PASS on exactly this revision, and its fault test for the stage;
  - the optimizer committed a report on exactly this revision with no broken scenario, response
    times within budget and, for a measured stage, no size class worse than the reference;
  - the event harness, in isolated mode on this revision, claims the stage.
Every refusal is printed as a finding for the seat that owns it.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import subprocess
import sys

LATENCY_SHARE = 0.30


class Gate:
    def __init__(self, repo: pathlib.Path):
        self.repo = repo
        self.findings: list[str] = []
        self.passed: list[str] = []

    def git(self, *args: str, check: bool = True) -> str:
        r = subprocess.run(["git", "-C", str(self.repo), *args], capture_output=True, text=True)
        if check and r.returncode:
            raise RuntimeError(r.stderr.strip() or f"git {' '.join(args)} failed")
        return r.stdout

    def show(self, rev: str, path: str) -> str | None:
        r = subprocess.run(["git", "-C", str(self.repo), "show", f"{rev}:{path}"],
                           capture_output=True)
        return r.stdout.decode() if r.returncode == 0 else None

    def tree(self, rev: str, path: str) -> str | None:
        out = self.git("rev-parse", f"{rev}:{path}", check=False).strip()
        return out or None

    def ok(self, what: str) -> None:
        self.passed.append(what)

    def fail(self, owner: str, what: str) -> None:
        self.findings.append(f"[{owner}] {what}")


def first_product_change(g: Gate, stage: int, base_tree: str | None) -> str | None:
    """First commit where the stage folder differs from the accepted previous folder (or empty)."""
    folder = f"stage-{stage}"
    for commit in g.git("rev-list", "--reverse", "HEAD", "--", folder).split():
        if g.tree(commit, folder) != base_tree:
            return commit
    return None


def is_ancestor(g: Gate, a: str, b: str) -> bool:
    return subprocess.run(["git", "-C", str(g.repo), "merge-base", "--is-ancestor", a, b]).returncode == 0


def accepted_revision(g: Gate, stage: int) -> str | None:
    text = g.show("HEAD", f"plan/stage-{stage}/accept.txt") or ""
    for line in text.splitlines():
        if line.startswith("ACCEPTABLE"):
            return line.split()[-1]
    return None


def check_folder(g: Gate, stage: int, rev: str) -> None:
    folder = f"stage-{stage}"
    if g.tree(rev, folder) is None:
        g.fail("implementer", f"{folder}/ does not exist at {rev}")
        return
    for name in ("Dockerfile", "RUN.md"):
        if g.show(rev, f"{folder}/{name}") is None:
            g.fail("implementer", f"{folder}/{name} is missing at {rev}")
    links = [l for l in g.git("ls-tree", "-r", rev, "--", folder).splitlines() if l.startswith("160000")]
    if links:
        g.fail("implementer", f"{folder} holds a nested repository: {links[0].split()[-1]}")
    if g.git("diff", "--name-only", rev, "HEAD", "--", folder).strip():
        g.fail("implementer", f"{folder}/ changed after {rev[:12]}; accept the revision that is at HEAD")
    else:
        g.ok(f"{folder}/ complete at the revision and unchanged since")
    if stage > 1:
        prev = f"stage-{stage - 1}"
        listed = (g.show("HEAD", "plan/ACCEPTED") or "").split()
        prev_rev = accepted_revision(g, stage - 1)
        if prev not in [p.rstrip("/") for p in listed] or not prev_rev:
            g.fail("architect", f"{prev} is not accepted (plan/ACCEPTED, plan/stage-{stage - 1}/accept.txt)")
        elif g.tree(prev_rev, prev) != g.tree("HEAD", prev):
            g.fail("implementer", f"{prev}/ changed after it was accepted at {prev_rev[:12]}")
        else:
            g.ok(f"{prev}/ accepted and unchanged")


def check_seal(g: Gate, stage: int) -> None:
    base = f"verification/stage-{stage}"
    seal = g.show("HEAD", f"{base}/seal")
    if seal is None:
        g.fail("verifier", f"{base}/seal is missing")
        return
    for line in seal.splitlines():
        if not line.strip():
            continue
        digest, _, path = line.strip().partition(" ")
        path = path.strip().lstrip("*")
        body = subprocess.run(["git", "-C", str(g.repo), "show", f"HEAD:{path}"], capture_output=True)
        if body.returncode:  # a path written from the stage's verification folder
            body = subprocess.run(["git", "-C", str(g.repo), "show", f"HEAD:{base}/{path}"],
                                  capture_output=True)
        if body.returncode:
            g.fail("verifier", f"sealed file {path} is missing")
        elif hashlib.sha256(body.stdout).hexdigest() != digest:
            g.fail("verifier", f"sealed file {path} changed after sealing")
    # The seal proves the suite came from the specification: the guard keeps the verifier out
    # of the stage folder until the seal is on main, and the hub refuses any later change to
    # the seal or a sealed file. Here: one seal commit, and it precedes every verdict.
    sealed_in = g.git("rev-list", "--reverse", "HEAD", "--", f"{base}/seal").split()
    if len(sealed_in) > 1:
        g.fail("verifier", f"{base}/seal changed after sealing ({len(sealed_in)} commits)")
    verdicts = g.git("rev-list", "--reverse", "HEAD", "--", f"{base}/verdict-*").split()
    if sealed_in and verdicts and not is_ancestor(g, sealed_in[0], verdicts[0]):
        g.fail("verifier", f"verdict {verdicts[0][:12]} was committed before the seal {sealed_in[0][:12]}")
    elif sealed_in:
        prev_rev = accepted_revision(g, stage - 1) if stage > 1 else None
        base_tree = g.tree(prev_rev, f"stage-{stage - 1}") if prev_rev else None
        first = first_product_change(g, stage, base_tree)
        order = ("before" if not first or is_ancestor(g, sealed_in[0], first) else "after")
        g.ok(f"suite sealed once, before every verdict, and unchanged since "
             f"(sealed {order} the first product change)")


def check_verdict(g: Gate, stage: int, rev: str) -> None:
    base = f"verification/stage-{stage}"
    verdict = g.show("HEAD", f"{base}/verdict-{rev}.md")
    if verdict is None:
        g.fail("verifier", f"no committed verdict on {rev} ({base}/verdict-{rev}.md)")
    elif verdict.strip().splitlines()[0].strip() != f"PASS {rev}":
        g.fail("verifier", f"the verdict on {rev[:12]} is not a PASS")
    else:
        g.ok("verifier PASS on exactly this revision")
    if g.show("HEAD", f"{base}/faults.md") is None:
        g.fail("verifier", f"no fault test for the stage ({base}/faults.md)")
    else:
        g.ok("fault test recorded")


def check_measure(g: Gate, stage: int, rev: str) -> None:
    path = f"measure/stage-{stage}/report-{rev}.json"
    text = g.show("HEAD", path)
    if text is None:
        g.fail("optimizer", f"no report on {rev} ({path})")
        return
    try:
        r = json.loads(text)
    except json.JSONDecodeError as e:
        g.fail("optimizer", f"{path} is not JSON: {e}")
        return
    good = True
    if r.get("revision") != rev:
        g.fail("optimizer", f"{path} measures {r.get('revision')}, not {rev}"); good = False
    if r.get("broken") != 0 or any(c.get("broken") for c in r.get("classes") or []):
        g.fail("optimizer", f"{path}: broken scenarios ({r.get('broken')})"); good = False
    p99, limit = r.get("p99_ms"), r.get("limit_ms")
    if not isinstance(p99, (int, float)) or not isinstance(limit, (int, float)):
        g.fail("optimizer", f"{path}: p99_ms and limit_ms must be numbers"); good = False
    elif p99 > LATENCY_SHARE * limit:
        g.fail("optimizer", f"{path}: p99 {p99} ms is over {LATENCY_SHARE:.0%} of the {limit} ms limit"); good = False
    measured = g.show("HEAD", f"plan/stage-{stage}/measured") is not None
    if measured:
        reference = (g.show("HEAD", f"plan/stage-{stage}/reference") or "").strip()
        if not reference:
            g.fail("architect", f"plan/stage-{stage}/reference is missing for a measured stage"); good = False
        if r.get("measured") is not True or r.get("reference") != reference:
            g.fail("optimizer", f"{path}: must be a measured report against reference {reference[:12]}"); good = False
        classes = r.get("classes") or []
        if len(classes) < 2:
            g.fail("optimizer", f"{path}: fewer than two size classes"); good = False
        for c in classes:
            if not isinstance(c.get("gain_mean"), (int, float)) or c["gain_mean"] < 0:
                g.fail("optimizer", f"{path}: class {c.get('name')} is worse than the reference ({c.get('gain_mean')})"); good = False
        if rev != reference and not (isinstance(r.get("gain_mean"), (int, float)) and r["gain_mean"] > 0):
            g.fail("optimizer", f"{path}: a revision other than the reference must gain ({r.get('gain_mean')})"); good = False
    if good:
        g.ok("optimizer report: nothing broken, within time" + (", no class below the reference" if measured else ""))


def check_harness(g: Gate, stage: int, rev: str, report: pathlib.Path) -> None:
    try:
        r = json.loads(report.read_text())
    except (OSError, json.JSONDecodeError) as e:
        g.fail("architect", f"harness report unreadable: {e}")
        return
    problems = []
    if r.get("revision") != rev:
        problems.append(f"it ran on {r.get('revision') or 'no revision'}")
    if r.get("mode") != "isolated":
        problems.append(f"mode is {r.get('mode')}")
    if str(r.get("claimed_stage")) != str(stage):
        problems.append(f"claimed stage is {r.get('claimed_stage')}")
    if problems:
        g.fail("architect" if problems[0].startswith(("it ran", "mode")) else "implementer",
               "harness: " + "; ".join(problems))
    else:
        g.ok(f"harness claims stage {stage} in isolated mode on this revision")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("repo", type=pathlib.Path)
    ap.add_argument("--stage", type=int, required=True)
    ap.add_argument("--revision", required=True)
    ap.add_argument("--harness-report", type=pathlib.Path, required=True)
    a = ap.parse_args()
    g = Gate(a.repo)
    try:
        rev = g.git("rev-parse", "--verify", f"{a.revision}^{{commit}}").strip()
    except RuntimeError:
        print(f"NOT ACCEPTABLE: {a.revision} is not a commit in {a.repo}")
        return 1
    if rev != a.revision:
        print(f"NOT ACCEPTABLE: give the full 40-character hash ({rev})")
        return 1
    if not is_ancestor(g, rev, "HEAD"):
        print(f"NOT ACCEPTABLE: {rev[:12]} is not in HEAD's history; pull first")
        return 1
    check_folder(g, a.stage, rev)
    check_seal(g, a.stage)
    check_verdict(g, a.stage, rev)
    check_measure(g, a.stage, rev)
    check_harness(g, a.stage, rev, a.harness_report)
    for p in g.passed:
        print(f"ok    {p}")
    for f in g.findings:
        print(f"FAIL  {f}")
    if g.findings:
        print(f"NOT ACCEPTABLE stage {a.stage} revision {rev}")
        return 1
    print(f"ACCEPTABLE stage {a.stage} revision {rev}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
