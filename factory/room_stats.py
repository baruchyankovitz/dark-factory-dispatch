#!/usr/bin/env python3
"""Numbers from Band room downloads, for tuning the factory and for FACTORY.md.

    room_stats.py room.json
    room_stats.py room-1.json room-2.json room-3.json room-4.json

Per room and in total: events by type (the room limit counts all of them, not only text),
text messages per seat (how evenly the work was shared), who addressed whom, and delivery
time (first to last message a seat sent, summed across rooms, as the event computes it).
"""
import collections
import datetime
import json
import re
import sys


def when(value):
    try:
        return datetime.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


TAGS = ("HANDOFF", "MAP-REVIEW", "CANDIDATE", "VERDICT", "MEASURE", "RULING", "FIX",
        "ACCEPT", "BLOCKED", "FINAL", "SEAL", "RESEND")


def targets(content, names):
    """Seat names a message mentions. Downloads write a mention as @[[<sender id>]];
    typed text may hold @owner/seat or @seat."""
    found = set()
    for sid in re.findall(r"@\[\[([0-9a-fA-F-]+)\]\]", content):
        if sid in names:
            found.add(names[sid])
    for handle in re.findall(r"@([\w./-]+)", content):
        tail = handle.rsplit("/", 1)[-1].lower()
        for n in names.values():
            if tail == n.lower() or tail.startswith(n.lower() + "-"):
                found.add(n)
    return found


def first_tag(content):
    for line in content.splitlines():
        words = re.sub(r"@\S+", " ", line).replace("|", " ").split()
        for w in words[:4]:
            w = w.strip(":*()")
            if w in TAGS:
                return w
        if words:
            return None
    return None


def main(paths):
    total_types = collections.Counter()
    total_text = collections.Counter()
    total_tools = collections.Counter()
    total_tags = collections.Counter()
    verdicts = collections.Counter()
    pairs = collections.Counter()
    humans = 0
    delivery = datetime.timedelta()
    for path in paths:
        room = json.load(open(path))
        messages = sorted(room.get("messages", []), key=lambda m: str(m.get("insertedAt")))
        names = {m["senderId"]: m.get("senderName") or m["senderId"] for m in messages
                 if m.get("senderId") and str(m.get("senderType", "")).lower() == "agent"}
        types = collections.Counter(m.get("messageType", "?") for m in messages)
        text = collections.Counter(names[m["senderId"]] for m in messages
                                   if m.get("senderId") in names and m.get("messageType") == "text")
        tools = collections.Counter(names[m["senderId"]] for m in messages
                                    if m.get("senderId") in names and m.get("messageType") == "tool_call")
        humans += sum(1 for m in messages if m.get("messageType") == "text"
                      and str(m.get("senderType", "")).lower() != "agent")
        times = sorted(t for t in (when(m.get("insertedAt")) for m in messages
                                   if m.get("senderId") in names) if t)
        span = times[-1] - times[0] if len(times) > 1 else datetime.timedelta()
        delivery += span
        for m in messages:
            if m.get("senderId") not in names or m.get("messageType") != "text":
                continue
            content = str(m.get("content", ""))
            sender = names[m["senderId"]]
            for target in targets(content, names) - {sender}:
                pairs[(sender, target)] += 1
            tag = first_tag(content)
            if tag:
                total_tags[tag] += 1
            if tag == "VERDICT":
                v = re.search(r"\b(PASS|BLOCK|STOP|ACCEPT)\b", content)
                verdicts[v.group(1) if v else "?"] += 1
        print(f"== {path}: {len(messages)} events, delivery {span}")
        for t, n in types.most_common():
            print(f"   {t:<16} {n}")
        total_types.update(types)
        total_text.update(text)
        total_tools.update(tools)
    print(f"\n== total: {sum(total_types.values())} events, delivery {delivery}")
    print(f"human messages: {humans} (a dark run has one per room)")
    print("work per seat (tool calls, then text messages):")
    all_tools = sum(total_tools.values()) or 1
    for seat in sorted(set(total_tools) | set(total_text), key=lambda s: -total_tools[s]):
        print(f"   {seat:<20} {total_tools[seat]:>5} tools {100 * total_tools[seat] / all_tools:>3.0f}%"
              f"   {total_text[seat]:>4} texts")
    print("message types:", ", ".join(f"{t} {n}" for t, n in total_tags.most_common()) or "none")
    print("verdicts:", ", ".join(f"{v} {n}" for v, n in verdicts.most_common()) or "none")
    print("addressed (from -> to):")
    for (a, b), n in sorted(pairs.items()):
        back = "  (both ways)" if pairs.get((b, a)) else ""
        print(f"   {a} -> {b}: {n}{back}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1:])
