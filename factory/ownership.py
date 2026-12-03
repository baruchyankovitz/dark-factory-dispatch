#!/usr/bin/env python3
"""Path ownership for the shared result repository.

Installed as the shared (bare) repository's pre-receive hook: every new commit pushed must
touch only paths its author owns, must not change a stage folder listed in plan/ACCEPTED,
must not change a verifier seal or a file it seals once the seal exists, and must not add a
nested repository or build junk. Commits by any author who is not a
seat (the operator setting up or closing the repository) pass.

Can also be run by hand: ownership.py <author> <path>... prints what would be refused.
"""
from __future__ import annotations

import re
import subprocess
import sys

SEATS = ("architect", "implementer", "verifier", "optimizer")
FIXED = {
    "architect": [r"plan/"],
    "verifier": [r"verification/"],
    "optimizer": [r"measure/"],
    "implementer": [r"stage-\d+/", r"\.gitignore$"],
}
JUNK = re.compile(r"(^|/)(\.git/|__pycache__/|node_modules/|\.pytest_cache/)|\.pyc$")
NULL = "0" * 40


def git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout


def owners_at(rev: str) -> list[tuple[str, str]]:
    """plan/OWNERS at a revision: '<glob> <seat>' lines assigning stage paths to a seat."""
    try:
        text = git("show", f"{rev}:plan/OWNERS")
    except subprocess.CalledProcessError:
        return []
    rules = []
    for line in text.splitlines():
        parts = line.split("#", 1)[0].split()
        if len(parts) == 2 and parts[1] in SEATS:
            rules.append((parts[0], parts[1]))
    return rules


def glob_to_re(pattern: str) -> re.Pattern:
    out = ""
    i = 0
    while i < len(pattern):
        if pattern.startswith("**", i):
            out += ".*"
            i += 2
        elif pattern[i] == "*":
            out += "[^/]*"
            i += 1
        else:
            out += re.escape(pattern[i])
            i += 1
    if pattern.endswith("/"):
        out += ".*"
    return re.compile(out + r"\Z")


def accepted_at(rev: str) -> set[str]:
    try:
        return {l.strip().rstrip("/") for l in git("show", f"{rev}:plan/ACCEPTED").splitlines() if l.strip()}
    except subprocess.CalledProcessError:
        return set()


def sealed_at(rev: str, paths: list[str]) -> set[str]:
    """Seal files that exist at a revision, and the files they seal, for the stages touched."""
    out: set[str] = set()
    for stage in sorted({m.group(1) for p in paths if (m := re.match(r"verification/stage-(\d+)/", p))}):
        seal = f"verification/stage-{stage}/seal"
        try:
            text = git("show", f"{rev}:{seal}")
        except subprocess.CalledProcessError:
            continue
        out.add(seal)
        for line in text.splitlines():
            parts = line.strip().split(None, 1)
            if len(parts) == 2:
                out.add(parts[1].strip().lstrip("*"))
    return out


def seal_problems(commit: str, paths: list[str]) -> list[str]:
    """A seal pushed for the first time must name real files, from the repository root, with
    their exact SHA-256: once it exists it can never be corrected."""
    import hashlib
    out = []
    for p in paths:
        if not re.fullmatch(r"verification/stage-\d+/seal", p):
            continue
        try:
            text = git("show", f"{commit}:{p}")
        except subprocess.CalledProcessError:
            continue
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        if not lines:
            out.append(f"{p}: empty seal")
        for line in lines:
            parts = line.split(None, 1)
            if len(parts) != 2 or not re.fullmatch(r"[0-9a-f]{64}", parts[0]):
                out.append(f"{p}: '{line[:60]}' is not '<sha256> <path from the repository root>'")
                continue
            path = parts[1].strip().lstrip("*")
            body = subprocess.run(["git", "show", f"{commit}:{path}"], capture_output=True)
            if body.returncode:
                out.append(f"{p}: {path} is not in this commit; write paths from the repository "
                           f"root, e.g. {p.rsplit('/', 1)[0]}/suite/<file>")
            elif hashlib.sha256(body.stdout).hexdigest() != parts[0]:
                out.append(f"{p}: the SHA-256 of {path} does not match the file in this commit")
    return out


def refusals(author: str, paths: list[str], rules: list[tuple[str, str]], accepted: set[str]) -> list[str]:
    seat = author.strip().lower()
    out = []
    for path in paths:
        if JUNK.search(path):
            out.append(f"{path}: nested repository or build output")
            continue
        top = path.split("/", 1)[0]
        if top in accepted and re.fullmatch(r"stage-\d+", top):
            out.append(f"{path}: {top} is accepted and final")
            continue
        if seat not in SEATS:
            continue
        assigned = [s for g, s in rules if glob_to_re(g).match(path)]
        if assigned:
            if seat not in assigned:
                out.append(f"{path}: owned by {assigned[0]} (plan/OWNERS)")
            continue
        if not any(re.match(p, path) for p in FIXED[seat]):
            out.append(f"{path}: not owned by {seat}")
    return out


def check_commit(commit: str) -> list[str]:
    author = git("log", "-1", "--format=%an", commit).strip()
    parents = git("log", "-1", "--format=%P", commit).split()
    base = parents[0] if parents else None
    links = [l.split("\t")[-1] for l in git("diff-tree", "-r", "--root", "--no-commit-id", commit).splitlines()
             if l.split()[1:2] == ["160000"]]
    if base:
        paths = git("diff", "--name-only", base, commit).splitlines()
        rules, accepted = owners_at(base), accepted_at(base)
    else:
        paths = git("show", "--name-only", "--format=", commit).splitlines()
        rules, accepted = [], set()
    found = [f"{p}: nested repository" for p in links] + refusals(author, paths, rules, accepted)
    if author.strip().lower() in SEATS:
        frozen = sealed_at(base, paths) if base else set()
        found += seal_problems(commit, [p for p in paths if p not in frozen])
        found += [f"{p}: sealed; add a corrected check as a new file under suite/added/ and "
                  f"list the sealed one as withdrawn" for p in paths if p in frozen]
    return [f"{commit[:12]} by {author}: {r}" for r in found]


def pre_receive() -> int:
    problems = []
    for line in sys.stdin:
        old, new, ref = line.split()
        if new == NULL:
            problems.append(f"{ref}: deleting refs is not allowed")
            continue
        if old != NULL and git("merge-base", old, new).strip() != old:
            problems.append(f"{ref}: not a fast-forward; pull --rebase and push again")
            continue
        span = new if old == NULL else f"{old}..{new}"
        for commit in git("rev-list", "--reverse", span, "--not", "--all").split():
            problems += check_commit(commit)
    if problems:
        print("push refused by the factory's ownership rules:", file=sys.stderr)
        for p in problems:
            print("  " + p, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 2:
        found = refusals(sys.argv[1], sys.argv[2:], owners_at("HEAD"), accepted_at("HEAD"))
        print("\n".join(found) or "allowed")
        sys.exit(1 if found else 0)
    sys.exit(pre_receive())
