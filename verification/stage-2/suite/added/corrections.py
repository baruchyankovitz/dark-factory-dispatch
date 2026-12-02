#!/usr/bin/env python3
"""Corrected checks for sealed stage-2 checks whose setup was wrong.

The sealed checks for these ids had two setup defects, both caught against the first
candidate (which was otherwise correct):

1. `tiny_fixture` minted courier tokens as "ctok1", "ctok2", ... while the sealed
   `report()` helper sends CTOK="ctok". Every check that reported to a courier from a
   `tiny_fixture` therefore got 401 (S2.7, S2.8, S2.10, S2.11-nonfirst, S2.17, S2.22).
   `tiny_fixture2` below mints "ctok" for c1.

2. S2.2 (holds<=capacity) placed orders at dropoffs x=1,11,21,31,41: the last is
   correctly refused (undeliverable with capacity 2), so expecting 201 was wrong.
   S2.4 (invariant 4) reused stage-1's undeliverable-o2 setup; the plan-of-stops policy
   correctly refuses an order whose pickup would be after its promised_by. Both are
   corrected to deliverable scenarios.

These assert the spec; the sealed checks are listed as withdrawn in `../added`.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stage2_suite as S

CHECKS = []


def check(cid):
    def deco(fn):
        CHECKS.append((cid, fn))
        return fn
    return deco


def tiny_fixture2(capacity=2, ncouriers=1):
    couriers = []
    for i in range(ncouriers):
        cid = "c%d" % (i + 1)
        tok = "ctok" if i == 0 else "ctok%d" % (i + 1)
        c = {"courier_id": cid, "location": {"x": 0, "y": 0}, "token": tok}
        if capacity is not None:
            c["capacity"] = capacity
        couriers.append(c)
    return {
        "restaurants": [{"restaurant_id": "r1", "location": {"x": 0, "y": 0},
                         "prep_seconds": 0}],
        "couriers": couriers,
        "customers": [{"customer_id": "u1", "token": S.UTOK}],
        "ops_token": S.OPSTOK,
    }


def fresh2(fixture):
    s, p, r = S.reset(fixture)
    S.st(s, 204, "reset fixture")
    return p


def route_valid2(route):
    """A route is valid iff each order's stops are [pickup, dropoff] (not yet picked)
    or [dropoff] (already picked up). Anything else is invalid."""
    seen = {}
    for stp in route:
        seen.setdefault(stp["order_id"], []).append(stp["action"])
    for oid, acts in seen.items():
        if acts == ["pickup", "dropoff"] or acts == ["dropoff"]:
            continue
        return False, "order %s has invalid stop sequence %r" % (oid, acts)
    return True, None


@check("S2.2")
def s2_02_holds_le_capacity():
    fresh2(tiny_fixture2(capacity=2))
    for i in range(5):
        s, p, r = S.place(S.order_body(0, dropoff=(i + 1, 0), rest="r1"), key="o%d" % i)
        S.st(s, 201, "place order %d" % i)
        s, pc, r = S.get("/couriers/c1", S.OPSTOK)
        S.st(s, 200, "GET courier after place %d" % i)
        cap = S.field(pc, "capacity")
        held = S.field(pc, "order_ids")
        S.ok(len(held) <= cap, "holds (%d) <= capacity (%d) after %d places"
             % (len(held), cap, i + 1))
        route = S.field(pc, "route")
        S.ok(len(route) <= 2 * cap, "route stops (%d) <= 2*capacity" % len(route))


@check("S2.4")
def s2_04_invariant4():
    # no idle courier left while an accepted order is undispatched past promised_by
    S.fresh()
    s, p, r = S.place(S.order_body(0), key="o1")   # r1 (10,12) prep 600, drop 30,18
    oid1 = S.field(p["order"], "order_id")
    s, p, r = S.place(S.order_body(1), key="o2")   # same restaurant -> deliverable after o1
    S.st(s, 201, "place o2")
    oid2 = S.field(p["order"], "order_id")
    S.report("c1", {"event": "picked_up", "order_id": oid1, "at": 700}, key="pk")
    s, p, r = S.report("c1", {"event": "delivered", "order_id": oid1, "at": 5000},
                       key="dl")
    S.st(s, 200, "delivered o1 late")
    ds = {(d["courier_id"], d["order_id"]) for d in S.field(p, "dispatches")}
    S.ok(("c1", oid2) in ds, "overdue order dispatched when courier freed (invariant 4)")
    s, pc, r = S.get("/couriers/c1", S.OPSTOK)
    S.ok(oid2 in S.field(pc, "order_ids"), "courier now holds o2")


@check("S2.7")
def s2_07_routes_array():
    fresh2(tiny_fixture2(capacity=2))
    s, p, r = S.place(S.order_body(0, dropoff=(5, 0), rest="r1"), key="o1")
    S.st(s, 201, "place")
    S.ok("routes" in p and isinstance(p["routes"], list), "place response has routes array")
    s, p, r = S.tick({"at": 10}, key="t1")
    S.st(s, 200, "tick")
    S.ok("routes" in p and isinstance(p["routes"], list), "tick response has routes array")
    s, p, r = S.get("/couriers/c1", S.OPSTOK)
    route = S.field(p, "route")
    if route:
        first = route[0]
        ev = "picked_up" if first["action"] == "pickup" else "delivered"
        s, p, r = S.report("c1", {"event": ev, "order_id": first["order_id"], "at": 1000},
                           key="pk")
        S.st(s, 200, "report first stop")
        S.ok("routes" in p and isinstance(p["routes"], list),
             "report response has routes array")
    for resp in [p]:
        if "routes" not in resp:
            continue
        seen = set()
        for item in resp["routes"]:
            cid = S.field(item, "courier_id")
            S.ok(cid not in seen, "routes names courier %s at most once" % cid)
            seen.add(cid)
            S.ok(isinstance(S.field(item, "stops"), list), "routes stops is a list")


@check("S2.8")
def s2_08_on_its_way():
    fresh2(tiny_fixture2(capacity=2))
    s, p, r = S.place(S.order_body(0, dropoff=(50, 0), rest="r1"), key="o1")
    oid1 = S.field(p["order"], "order_id")
    s, p, r = S.place(S.order_body(0, dropoff=(60, 0), rest="r1"), key="o2")
    oid2 = S.field(p["order"], "order_id")
    routes = {x["courier_id"]: x for x in S.field(p, "routes")}
    S.ok("c1" in routes, "response includes a route for the dispatched courier")
    r = S.field(routes["c1"], "stops")
    S.ok(r[0]["order_id"] == oid1 and r[0]["action"] == "pickup",
         "on-its-way courier keeps its first stop first (got %r)" % (r[0],))
    s, p, r = S.report("c1", {"event": "picked_up", "order_id": oid1, "at": 1000},
                       key="pk")
    S.st(s, 200, "picked_up first stop")
    routes = {x["courier_id"]: x for x in S.field(p, "routes")}
    if "c1" in routes:
        r = S.field(routes["c1"], "stops")
        ok_route, why = route_valid2(r)
        S.ok(ok_route, "report response reordered route is valid (%s)" % why)
        S.ok(not any(s2["order_id"] == oid1 and s2["action"] == "pickup" for s2 in r),
             "reported pickup stop removed from route")


@check("S2.10")
def s2_10_report_first_stop():
    fresh2(tiny_fixture2(capacity=2))
    S.place(S.order_body(0, dropoff=(5, 0), rest="r1"), key="o1")
    S.place(S.order_body(0, dropoff=(8, 0), rest="r1"), key="o2")
    s, pc, r = S.get("/couriers/c1", S.OPSTOK)
    route = S.field(pc, "route")
    first = route[0]
    ev = "picked_up" if first["action"] == "pickup" else "delivered"
    s, p, r = S.report("c1", {"event": ev, "order_id": first["order_id"], "at": 1000},
                       key="r1")
    S.st(s, 200, "report first stop allowed")


@check("S2.11")
def s2_11_wrong_state_nonfirst():
    fresh2(tiny_fixture2(capacity=2))
    s, p, r = S.place(S.order_body(0, dropoff=(50, 0), rest="r1"), key="o1")
    oid1 = S.field(p["order"], "order_id")
    s, p, r = S.place(S.order_body(0, dropoff=(60, 0), rest="r1"), key="o2")
    oid2 = S.field(p["order"], "order_id")
    s, pc, r = S.get("/couriers/c1", S.OPSTOK)
    route = S.field(pc, "route")
    nonfirst = None
    for o in (oid1, oid2):
        if not (route[0]["order_id"] == o and route[0]["action"] == "pickup"):
            nonfirst = o
            break
    if nonfirst is not None:
        s, p, r = S.report("c1", {"event": "picked_up", "order_id": nonfirst,
                                  "at": 1000}, key="r1")
        S.st(s, 409, "picked_up for non-first pickup -> 409")
        S.eq(S.field(p["error"], "code"), "wrong_state", "wrong_state")


@check("S2.17")
def s2_17_shared_travel():
    fresh2(tiny_fixture2(capacity=2))
    s, p, r = S.place(S.order_body(0, dropoff=(0, 1), rest="r1"), key="o1")
    oid1 = S.field(p["order"], "order_id")
    s, p, r = S.place(S.order_body(0, dropoff=(0, 3), rest="r1"), key="o2")
    oid2 = S.field(p["order"], "order_id")
    order_locs = {
        oid1: ({"x": 0, "y": 0}, {"x": 0, "y": 1}),
        oid2: ({"x": 0, "y": 0}, {"x": 0, "y": 3}),
    }
    s, pc, r = S.get("/couriers/c1", S.OPSTOK)
    start = S.field(pc, "location")
    sequence = []
    at = 1000
    for _ in range(20):
        s, pc, r = S.get("/couriers/c1", S.OPSTOK)
        route = S.field(pc, "route")
        if not route:
            break
        first = route[0]
        ev = "picked_up" if first["action"] == "pickup" else "delivered"
        at += 100
        s, p, r = S.report("c1", {"event": ev, "order_id": first["order_id"], "at": at},
                           key="r%d" % at)
        S.st(s, 200, "report %s %s" % (ev, first["order_id"]))
        sequence.append((first["order_id"], first["action"]))
    S.eq(len(sequence), 4, "four stops reported (2 orders fully delivered)")
    pay = S.compute_pay(start, sequence, order_locs)
    s, p, r = S.get("/ledger", S.OPSTOK)
    entries = {e["order_id"]: e for e in S.field(p, "entries")}
    S.ok(oid1 in entries and oid2 in entries, "both orders in ledger")
    for oid, expected_pay in pay.items():
        e = entries[oid]
        rest = e["price"] * 70 // 100
        expected_courier = min(600 + expected_pay, e["price"] - rest)
        S.eq(e["courier"], expected_courier,
             "courier pay for %s = min(600+pay, price-restaurant)" % oid)
        S.eq(e["restaurant"] + e["courier"] + e["platform"], e["price"],
             "parts sum to price for %s" % oid)


@check("S2.22")
def s2_22_import_roundtrip():
    fresh2(tiny_fixture2(capacity=2))
    s, p, r = S.place(S.order_body(0, dropoff=(5, 0), rest="r1"), key="o1")
    oid1 = S.field(p["order"], "order_id")
    s, p, r = S.place(S.order_body(0, dropoff=(8, 0), rest="r1"), key="o2")
    oid2 = S.field(p["order"], "order_id")
    s, p, r = S.report("c1", {"event": "picked_up", "order_id": oid1, "at": 1000},
                       key="pk")
    S.st(s, 200, "picked_up o1")
    s, p, r = S.get("/_test/export")
    S.st(s, 200, "export")
    doc = p
    fresh2(tiny_fixture2(capacity=1))
    s, p, r = S.req("POST", "/_test/import", doc, timeout=15.0)
    S.st(s, 204, "import returns 204")
    s, pc, r = S.get("/couriers/c1", S.OPSTOK)
    S.eq(S.field(pc, "capacity"), 2, "capacity preserved")
    held = S.field(pc, "order_ids")
    S.ok(sorted(held) == sorted([oid1, oid2]), "order_ids preserved")
    route = S.field(pc, "route")
    ok_route, why = route_valid2(route)
    S.ok(ok_route, "imported route valid (%s)" % why)
    s, po, r = S.get("/orders/%s" % oid1, S.OPSTOK)
    S.eq(S.field(po, "status"), "picked_up", "imported order state preserved")


def main():
    passed = failed = 0
    for cid, fn in CHECKS:
        try:
            fn()
            print("PASS  %-6s %s" % (cid, fn.__name__))
            passed += 1
        except AssertionError as e:
            print("FAIL  %-6s %s -- %s" % (cid, fn.__name__, e))
            failed += 1
        except Exception as e:
            print("ERROR %-6s %s -- %r" % (cid, fn.__name__, e))
            failed += 1
    print("---")
    print("passed=%d failed=%d total=%d" % (passed, failed, passed + failed))
    sys.exit(0 if failed == 0 else 1)


if __name__ == "__main__":
    main()
