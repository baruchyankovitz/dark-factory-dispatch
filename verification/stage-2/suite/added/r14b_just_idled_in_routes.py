#!/usr/bin/env python3
"""Added check for R14b (S2.7): a courier whose route changed to empty (it just
delivered its last order and became idle) MUST be listed in the response's `routes`
with empty stops. Runs against the sealed suite's helpers.

Run: SERVICE_URL=http://127.0.0.1:PORT python3 r14b_just_idled_in_routes.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from stage2_suite import (  # noqa: E402
    order_body, field, eq, ok, st, fresh, place, report)


def run():
    fresh()
    s, p, r = place(order_body(0), key="o1")
    oid = field(p["order"], "order_id")
    report("c1", {"event": "picked_up", "order_id": oid, "at": 700}, key="pk")
    s, p, r = report("c1", {"event": "delivered", "order_id": oid, "at": 1220},
                     key="dl")
    st(s, 200, "delivered")
    ok("routes" in p and isinstance(p["routes"], list),
       "delivered response has routes array")
    routes = {x["courier_id"]: x for x in p["routes"]}
    ok("c1" in routes, "just-idled courier listed in routes (R14b)")
    eq(field(routes["c1"], "stops"), [], "just-idled courier route listed as empty")


if __name__ == "__main__":
    try:
        run()
        print("PASS  R14b   r14b_just_idled_in_routes")
    except AssertionError as e:
        print("FAIL  R14b   r14b_just_idled_in_routes -- %s" % e)
        sys.exit(1)
    except Exception as e:
        print("ERROR R14b   r14b_just_idled_in_routes -- %r" % e)
        sys.exit(1)
