#!/usr/bin/env python3
"""Added check for S2.17 shared-travel floor, the "blocks not divisible by n" case.

The corrected S2.17 scenario used capacity 2, where 10*blocks is always even, so
floor(10*blocks/n) == ceil(...) and a ceil bug would go unnoticed. This check uses
capacity 4 with four orders to far, stacked dropoffs, so the courier carries all four at
once: the first dropoff leg has n=4 and odd blocks (10*blocks/n is not an integer), which
is where floor vs ceil actually differ.

Run: SERVICE_URL=http://127.0.0.1:PORT python3 shared_travel_floor.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from stage2_suite import (  # noqa: E402
    place, report, get, reset, order_body, field, eq, ok, st, compute_pay,
    OPSTOK, UTOK)


def fixture():
    return {
        "restaurants": [{"restaurant_id": "r1", "location": {"x": 0, "y": 0},
                         "prep_seconds": 0}],
        "couriers": [{"courier_id": "c1", "location": {"x": 0, "y": 0},
                      "token": "ctok", "capacity": 4}],
        "customers": [{"customer_id": "u1", "token": UTOK}],
        "ops_token": OPSTOK,
    }


def run():
    s, p, r = reset(fixture())
    st(s, 204, "reset")
    drops = [(100, 0), (100, 1), (100, 2), (100, 3)]
    ids = []
    for i, d in enumerate(drops):
        s, p, r = place({"restaurant_id": "r1", "dropoff": {"x": d[0], "y": d[1]},
                         "price": 8400, "at": 0}, key="o%d" % i)
        st(s, 201, "place %d" % i)
        ids.append(field(p["order"], "order_id"))
    order_locs = {oid: ({"x": 0, "y": 0}, {"x": d[0], "y": d[1]})
                  for oid, d in zip(ids, drops)}
    s, pc, r = get("/couriers/c1", OPSTOK)
    start = field(pc, "location")
    sequence = []
    at = 0
    for _ in range(20):
        s, pc, r = get("/couriers/c1", OPSTOK)
        route = field(pc, "route")
        if not route:
            break
        first = route[0]
        ev = "picked_up" if first["action"] == "pickup" else "delivered"
        at += 1000
        s, p, r = report("c1", {"event": ev, "order_id": first["order_id"], "at": at},
                         key="r%d" % at)
        st(s, 200, "report %s %s" % (ev, first["order_id"]))
        sequence.append((first["order_id"], first["action"]))
    eq(len(sequence), 8, "eight stops reported (4 orders fully delivered)")
    pay = compute_pay(start, sequence, order_locs)
    # ensure a leg with n>=3 and blocks where 10*blocks/n is not an integer was hit
    onboard = set()
    prev = start
    exercised = False
    for oid, action in sequence:
        loc = order_locs[oid][0] if action == "pickup" else order_locs[oid][1]
        blocks = abs(prev["x"] - loc["x"]) + abs(prev["y"] - loc["y"])
        n = len(onboard)
        if n >= 3 and (10 * blocks) % n != 0:
            exercised = True
        if action == "pickup":
            onboard.add(oid)
        else:
            onboard.discard(oid)
        prev = loc
    ok(exercised, "a leg with n>=3 and non-integer 10*blocks/n occurred (floor is tested)")
    s, p, r = get("/ledger", OPSTOK)
    entries = {e["order_id"]: e for e in field(p, "entries")}
    eq(len(entries), 4, "four ledger entries")
    for oid, expected_pay in pay.items():
        e = entries[oid]
        rest = e["price"] * 70 // 100
        expected_courier = min(600 + expected_pay, e["price"] - rest)
        eq(e["courier"], expected_courier,
           "courier pay for %s = min(600+floor-pay, price-restaurant)" % oid)


if __name__ == "__main__":
    try:
        run()
        print("PASS  S2.17  shared_travel_floor")
    except AssertionError as e:
        print("FAIL  S2.17  shared_travel_floor -- %s" % e)
        sys.exit(1)
    except Exception as e:
        print("ERROR S2.17  shared_travel_floor -- %r" % e)
        sys.exit(1)
