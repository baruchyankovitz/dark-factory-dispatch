#!/usr/bin/env python3
"""Assemble mandates/<seat>.md from src/<seat>.md plus the shared protocol."""
import pathlib
root = pathlib.Path(__file__).resolve().parent.parent
protocol = (root / "src/protocol.md").read_text()
for seat in ("architect", "implementer", "verifier", "optimizer"):
    body = (root / f"src/{seat}.md").read_text().rstrip() + "\n\n" + protocol
    (root / f"mandates/{seat}.md").write_text(body)
    print(seat, len(body.split()), "words")
