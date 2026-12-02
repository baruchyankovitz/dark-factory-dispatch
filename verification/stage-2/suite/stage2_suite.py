#!/usr/bin/env python3
"""Stage 2 acceptance suite (dispatch: routes, reading the past, console).

Black-box over HTTP only. Each check is named after its map id (S2.*).
Run against a live service:
    SERVICE_URL=http://127.0.0.1:PORT python3 stage2_suite.py [filter...]
Optional STAGE_DIR for the Dockerfile/RUN.md file check (default: <repo>/stage-2).
"""
import json
import os
import re
import sys
import time
import urllib.request
import urllib.error
import concurrent.futures

BASE = os.environ.get("SERVICE_URL", "http://127.0.0.1:8000").rstrip("/")
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
STAGE = os.environ.get("STAGE_DIR", os.path.join(REPO, "stage-2"))

OPSTOK = "opstok"
CTOK = "ctok"
UTOK = "utok"


def req(method, path, body=None, headers=None, timeout=8.0):
    url = BASE + path
    data = None
    hdrs = dict(headers or {})
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    r = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            status = resp.status
            raw = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        status = e.code
        raw = e.read().decode("utf-8", "replace")
    except Exception as e:
        return (None, None, "connection error: %r" % e)
    try:
        parsed = json.loads(raw) if raw.strip() else None
    except Exception:
        parsed = None
    return (status, parsed, raw)


def auth(tok):
    return {"Authorization": "Bearer " + tok}


def idem(key):
    return {"Idempotency-Key": key}


# ---- fixtures -------------------------------------------------------------
def base_fixture(capacity=None, couriers=None):
    f = {
        "restaurants": [{"restaurant_id": "r1", "location": {"x": 10, "y": 12},
                         "prep_seconds": 600}],
        "couriers": [{"courier_id": "c1", "location": {"x": 3, "y": 40},
                      "token": CTOK}],
        "customers": [{"customer_id": "u1", "token": UTOK}],
        "ops_token": OPSTOK,
    }
    if capacity is not None:
        f["couriers"][0]["capacity"] = capacity
    if couriers is not None:
        f["couriers"] = couriers
    return f


def tiny_fixture(capacity=2, ncouriers=1):
    """One restaurant at the courier location, zero prep: everything is on time."""
    couriers = []
    for i in range(ncouriers):
        cid = "c%d" % (i + 1)
        c = {"courier_id": cid, "location": {"x": 0, "y": 0},
             "token": "ctok%d" % (i + 1)}
        if capacity is not None:
            c["capacity"] = capacity
        couriers.append(c)
    return {
        "restaurants": [{"restaurant_id": "r1", "location": {"x": 0, "y": 0},
                         "prep_seconds": 0}],
        "couriers": couriers,
        "customers": [{"customer_id": "u1", "token": UTOK}],
        "ops_token": OPSTOK,
    }


def reset(payload):
    return req("POST", "/_test/reset", payload, timeout=15.0)


def place(body, token=UTOK, key="k1"):
    return req("POST", "/orders", body, headers={**auth(token), **idem(key)})


def report(cid, body, token=CTOK, key="k1"):
    return req("POST", "/couriers/%s/reports" % cid, body,
               headers={**auth(token), **idem(key)})


def tick(body, key="k1"):
    return req("POST", "/ticks", body, headers={**auth(OPSTOK), **idem(key)})


def get(path, token=None):
    h = auth(token) if token else {}
    return req("GET", path, headers=h)


# ---- assertion helpers ----------------------------------------------------
def eq(a, e, what):
    if a != e:
        raise AssertionError("%s: expected %r, got %r" % (what, e, a))


def ok(cond, what):
    if not cond:
        raise AssertionError("expected %s" % what)


def st(status, expected, what):
    if status != expected:
        raise AssertionError("%s: expected status %r, got %r" % (what, expected, status))


def field(d, key):
    if not isinstance(d, dict) or key not in d:
        raise AssertionError("missing field %r (got keys %r)" % (key, sorted(d.keys())))
    return d[key]


def fresh(fixture=None):
    s, p, r = reset(fixture if fixture is not None else base_fixture())
    st(s, 204, "reset fixture")
    return p


def order_body(at=0, dropoff=(30, 18), price=8400, rest="r1"):
    return {"restaurant_id": rest, "dropoff": {"x": dropoff[0], "y": dropoff[1]},
            "price": price, "at": at}


def manhattan(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def order_of(resp, index=0):
    ds = resp.get("dispatches", [])
    return ds[index] if index < len(ds) else None


# ---- route / shared-travel helpers ---------------------------------------
def stop_loc(order_locs, stop):
    oid = stop["order_id"]
    rest, drop = order_locs[oid]
    return rest if stop["action"] == "pickup" else drop


def route_pickup_before_dropoff(route):
    seen_pickup = set()
    seen_dropoff = set()
    for s in route:
        oid = s["order_id"]
        if s["action"] == "dropoff":
            if oid not in seen_pickup:
                return False, "dropoff %s before its pickup" % oid
            if oid in seen_dropoff:
                return False, "dropoff %s twice" % oid
            seen_dropoff.add(oid)
        else:
            if oid in seen_pickup:
                return False, "pickup %s twice" % oid
            seen_pickup.add(oid)
    return True, None


def compute_pay(start_loc, sequence, order_locs):
    """sequence: list of (order_id, action). Returns {order_id: pay} for shared travel."""
    pay = {}
    onboard = set()
    prev = start_loc
    for oid, action in sequence:
        loc = order_locs[oid][0] if action == "pickup" else order_locs[oid][1]
        blocks = manhattan((prev["x"], prev["y"]), (loc["x"], loc["y"]))
        n = len(onboard)
        if n > 0:
            per = (10 * blocks) // n
            for o in onboard:
                pay[o] = pay.get(o, 0) + per
        if action == "pickup":
            onboard.add(oid)
        else:
            onboard.discard(oid)
        prev = loc
    return pay


# ---- checks ---------------------------------------------------------------
CHECKS = []


def check(cid):
    def deco(fn):
        CHECKS.append((cid, fn))
        return fn
    return deco


@check("S2.1")
def s2_01_capacity():
    # absent => 1
    fresh()
    s, p, r = get("/couriers/c1", OPSTOK)
    st(s, 200, "GET courier")
    eq(field(p, "capacity"), 1, "capacity defaults to 1 when absent")
    # explicit valid
    fresh(base_fixture(capacity=3))
    s, p, r = get("/couriers/c1", OPSTOK)
    st(s, 200, "GET courier")
    eq(field(p, "capacity"), 3, "capacity 3 accepted")
    # 1 and 4 bounds
    for c in (1, 4):
        s, p, r = reset(base_fixture(capacity=c))
        st(s, 204, "reset capacity %s" % c)
        s, p2, r = get("/couriers/c1", OPSTOK)
        eq(field(p2, "capacity"), c, "capacity %s" % c)
    # invalid
    for bad in (0, 5, -1, True, False, 1.5, "3", None):
        f = base_fixture()
        f["couriers"][0]["capacity"] = bad
        s, p, r = reset(f)
        st(s, 422, "capacity %r -> 422" % (bad,))


@check("S2.2")
def s2_02_holds_le_capacity():
    fresh(tiny_fixture(capacity=2))
    oids = []
    for i in range(5):
        s, p, r = place(order_body(0, dropoff=(i * 10 + 1, 0), rest="r1"), key="o%d" % i)
        st(s, 201, "place order %d" % i)
        oids.append(field(p["order"], "order_id"))
        s, pc, r = get("/couriers/c1", OPSTOK)
        st(s, 200, "GET courier after place %d" % i)
        cap = field(pc, "capacity")
        held = field(pc, "order_ids")
        ok(len(held) <= cap, "holds (%d) <= capacity (%d) after %d places"
           % (len(held), cap, i + 1))
        route = field(pc, "route")
        ok(len(route) <= 2 * cap, "route stops (%d) <= 2*capacity" % len(route))


@check("S2.3")
def s2_03_dispatch_valid_target():
    fresh(tiny_fixture(capacity=2))
    s, p, r = place(order_body(0, dropoff=(5, 0)), key="o1")
    st(s, 201, "place")
    ds = field(p, "dispatches")
    ok(len(ds) >= 1, "dispatch issued to idle courier")
    d = ds[0]
    eq(field(d, "courier_id"), "c1", "dispatch courier_id")
    oid = field(p["order"], "order_id")
    eq(field(d, "order_id"), oid, "dispatch order_id")
    s, po, r = get("/orders/%s" % oid, OPSTOK)
    st(s, 200, "GET order")
    eq(field(po, "status"), "dispatched", "order dispatched")
    eq(field(po, "courier_id"), "c1", "order courier_id")
    s, pc, r = get("/couriers/c1", OPSTOK)
    ok(oid in field(pc, "order_ids"), "courier holds the order")


@check("S2.4")
def s2_04_idle_iff_no_orders():
    fresh()
    s, p, r = get("/couriers/c1", OPSTOK)
    eq(field(p, "status"), "idle", "idle when holding nothing")
    eq(field(p, "order_ids"), [], "order_ids empty when idle")
    eq(field(p, "route"), [], "route empty when idle")
    s, p, r = place(order_body(0), key="o1")
    oid = field(p["order"], "order_id")
    s, pc, r = get("/couriers/c1", OPSTOK)
    ok(field(pc, "status") in ("to_pickup", "to_dropoff"), "not idle when holding")
    ok(field(pc, "order_ids") != [], "order_ids non-empty when holding")
    s, p, r = report("c1", {"event": "picked_up", "order_id": oid, "at": 700}, key="pk")
    st(s, 200, "picked_up")
    s, p, r = report("c1", {"event": "delivered", "order_id": oid, "at": 1220}, key="dl")
    st(s, 200, "delivered")
    s, pc, r = get("/couriers/c1", OPSTOK)
    eq(field(pc, "status"), "idle", "idle again after delivery")
    eq(field(pc, "order_ids"), [], "order_ids empty after delivery")
    eq(field(pc, "route"), [], "route empty after delivery")


@check("S2.4")
def s2_04_invariant4():
    # no idle courier left while an accepted order is undispatched past promised_by
    f = base_fixture(capacity=1)
    f["restaurants"].append({"restaurant_id": "r2", "location": {"x": 30, "y": 18},
                             "prep_seconds": 0})
    fresh(f)
    s, p, r = place({"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18},
                     "price": 8400, "at": 0}, key="o1")
    oid1 = field(p["order"], "order_id")
    s, p, r = place({"restaurant_id": "r2", "dropoff": {"x": 30, "y": 18},
                     "price": 8400, "at": 0}, key="o2")
    oid2 = field(p["order"], "order_id")
    report("c1", {"event": "picked_up", "order_id": oid1, "at": 700}, key="pk")
    s, p, r = report("c1", {"event": "delivered", "order_id": oid1, "at": 5000}, key="dl")
    st(s, 200, "delivered o1 late")
    ds = {(d["courier_id"], d["order_id"]) for d in field(p, "dispatches")}
    ok(("c1", oid2) in ds, "overdue order dispatched when courier freed (invariant 4)")


@check("S2.5")
def s2_05_route_validity():
    fresh(tiny_fixture(capacity=2))
    ids = []
    for i in range(2):
        s, p, r = place(order_body(0, dropoff=(i * 10 + 1, 0)), key="o%d" % i)
        ids.append(field(p["order"], "order_id"))
    s, pc, r = get("/couriers/c1", OPSTOK)
    route = field(pc, "route")
    held = field(pc, "order_ids")
    ok(sorted(held) == sorted(ids), "courier holds the two orders")
    ok_route, why = route_pickup_before_dropoff(route)
    ok(ok_route, "route pickup-before-dropoff (%s)" % why)
    stops = {}
    for stp in route:
        stops.setdefault(stp["order_id"], []).append(stp["action"])
    for oid in held:
        acts = stops.get(oid, [])
        ok("dropoff" in acts, "order %s has a dropoff in route" % oid)
        ok(acts.index("pickup") < acts.index("dropoff"),
           "order %s pickup precedes dropoff" % oid)


@check("S2.6")
def s2_06_dispatch_appends():
    fresh(tiny_fixture(capacity=2))
    s, p, r = place(order_body(0, dropoff=(5, 0)), key="o1")
    oid1 = field(p["order"], "order_id")
    s, pc, r = get("/couriers/c1", OPSTOK)
    r1 = field(pc, "route")
    # idle courier dispatched: pickup then dropoff
    eq([x["action"] for x in r1], ["pickup", "dropoff"], "single order route pickup,dropoff")
    eq([x["order_id"] for x in r1], [oid1, oid1], "single order route ids")
    # second dispatch while on its way keeps first stop and appends the new order
    s, p, r = place(order_body(0, dropoff=(8, 0)), key="o2")
    oid2 = field(p["order"], "order_id")
    s, pc, r = get("/couriers/c1", OPSTOK)
    r2 = field(pc, "route")
    ok_route, why = route_pickup_before_dropoff(r2)
    ok(ok_route, "route after 2nd dispatch valid (%s)" % why)
    ok(oid1 in [x["order_id"] for x in r2], "route still holds o1")
    ok(oid2 in [x["order_id"] for x in r2], "route holds o2")
    # dispatches never name an order twice
    ds = field(p, "dispatches")
    oids = [d["order_id"] for d in ds]
    eq(len(oids), len(set(oids)), "no order named twice in one response")


@check("S2.7")
def s2_07_routes_array():
    fresh(tiny_fixture(capacity=2))
    # placing an order -> 201 with routes
    s, p, r = place(order_body(0, dropoff=(5, 0)), key="o1")
    st(s, 201, "place")
    ok("routes" in p and isinstance(p["routes"], list), "place response has routes array")
    # tick -> 200 with routes
    s, p, r = tick({"at": 10}, key="t1")
    st(s, 200, "tick")
    ok("routes" in p and isinstance(p["routes"], list), "tick response has routes array")
    # report -> 200 with routes
    s, p, r = get("/couriers/c1", OPSTOK)
    route = field(p, "route")
    if route:
        first = route[0]
        ev = first["action"] if first["action"] == "pickup" else "delivered"
        oid = first["order_id"]
        s, p, r = report("c1", {"event": ev, "order_id": oid, "at": 1000}, key="pk")
        st(s, 200, "report first stop")
        ok("routes" in p and isinstance(p["routes"], list), "report response has routes")
    # routes entries are well-shaped and name a courier at most once
    for resp in [p]:
        if "routes" not in resp:
            continue
        seen = set()
        for item in resp["routes"]:
            cid = field(item, "courier_id")
            ok(cid not in seen, "routes names courier %s at most once" % cid)
            seen.add(cid)
            ok(isinstance(field(item, "stops"), list), "routes stops is a list")


@check("S2.8")
def s2_08_on_its_way():
    fresh(tiny_fixture(capacity=2))
    s, p, r = place(order_body(0, dropoff=(50, 0)), key="o1")
    oid1 = field(p["order"], "order_id")
    s, p, r = place(order_body(0, dropoff=(60, 0)), key="o2")
    oid2 = field(p["order"], "order_id")
    # the second placing response (courier already on its way to o1 pickup) must keep
    # that same first stop first
    routes = {x["courier_id"]: x for x in field(p, "routes")}
    ok("c1" in routes, "response includes a route for the dispatched courier")
    r = field(routes["c1"], "stops")
    ok(r[0]["order_id"] == oid1 and r[0]["action"] == "pickup",
       "on-its-way courier keeps its first stop first (got %r)" % (r[0],))
    # a report response may reorder all remaining stops
    s, p, r = report("c1", {"event": "picked_up", "order_id": oid1, "at": 1000}, key="pk")
    st(s, 200, "picked_up first stop")
    routes = {x["courier_id"]: x for x in field(p, "routes")}
    if "c1" in routes:
        r = field(routes["c1"], "stops")
        ok_route, why = route_pickup_before_dropoff(r)
        ok(ok_route, "report response reordered route is valid (%s)" % why)
        ok(not any(s["order_id"] == oid1 and s["action"] == "pickup" for s in r),
           "reported pickup stop removed from route")


@check("S2.9")
def s2_09_location_model():
    fresh()
    s, p, r = get("/couriers/c1", OPSTOK)
    eq(field(p, "location"), {"x": 3, "y": 40}, "seeded location")
    s, p, r = place(order_body(0), key="o1")
    oid = field(p["order"], "order_id")
    s, pc, r = get("/couriers/c1", OPSTOK)
    eq(field(pc, "location"), {"x": 3, "y": 40}, "dispatch does not change location")
    s, p, r = report("c1", {"event": "picked_up", "order_id": oid, "at": 700}, key="pk")
    st(s, 200, "picked_up")
    eq(field(p["courier"], "location"), {"x": 10, "y": 12}, "courier at restaurant after pickup")
    s, p, r = report("c1", {"event": "delivered", "order_id": oid, "at": 1220}, key="dl")
    st(s, 200, "delivered")
    eq(field(p["courier"], "location"), {"x": 30, "y": 18}, "courier at dropoff after delivery")


@check("S2.10")
def s2_10_report_first_stop():
    fresh(tiny_fixture(capacity=2))
    s, p, r = place(order_body(0, dropoff=(5, 0)), key="o1")
    oid1 = field(p["order"], "order_id")
    s, p, r = place(order_body(0, dropoff=(8, 0)), key="o2")
    oid2 = field(p["order"], "order_id")
    # report the actual first stop of the route -> allowed
    s, pc, r = get("/couriers/c1", OPSTOK)
    route = field(pc, "route")
    first = route[0]
    ev = "picked_up" if first["action"] == "pickup" else "delivered"
    s, p, r = report("c1", {"event": ev, "order_id": first["order_id"], "at": 1000}, key="r1")
    st(s, 200, "report first stop allowed")


@check("S2.11")
def s2_11_report_refusals():
    fresh()
    s, p, r = place(order_body(0), key="o1")
    oid = field(p["order"], "order_id")
    # unknown order id -> wrong_order (courier does not hold it)
    s, p, r = report("c1", {"event": "picked_up", "order_id": "nope", "at": 5}, key="r1")
    st(s, 409, "unknown order -> 409")
    eq(field(p["error"], "code"), "wrong_order", "wrong_order")
    # delivered while first stop is a pickup -> wrong_state
    s, p, r = report("c1", {"event": "delivered", "order_id": oid, "at": 10}, key="r2")
    st(s, 409, "delivered while to_pickup -> 409")
    eq(field(p["error"], "code"), "wrong_state", "wrong_state")
    # picked_up before ready_at -> not_ready (ready_at 600)
    s, p, r = report("c1", {"event": "picked_up", "order_id": oid, "at": 100}, key="r3")
    st(s, 409, "picked_up before ready -> 409")
    eq(field(p["error"], "code"), "not_ready", "not_ready")


@check("S2.11")
def s2_11_wrong_state_nonfirst():
    # an order held but whose stop is not first -> wrong_state
    fresh(tiny_fixture(capacity=2))
    s, p, r = place(order_body(0, dropoff=(50, 0)), key="o1")
    oid1 = field(p["order"], "order_id")
    s, p, r = place(order_body(0, dropoff=(60, 0)), key="o2")
    oid2 = field(p["order"], "order_id")
    s, pc, r = get("/couriers/c1", OPSTOK)
    route = field(pc, "route")
    first = route[0]
    # find an order whose pickup is NOT first
    nonfirst = None
    for o in (oid1, oid2):
        if not (route[0]["order_id"] == o and route[0]["action"] == "pickup"):
            nonfirst = o
            break
    if nonfirst is not None:
        s, p, r = report("c1", {"event": "picked_up", "order_id": nonfirst, "at": 1000},
                         key="r1")
        st(s, 409, "picked_up for non-first pickup -> 409")
        eq(field(p["error"], "code"), "wrong_state", "wrong_state")


@check("S2.12")
def s2_12_report_success_shape():
    fresh()
    s, p, r = place(order_body(0), key="o1")
    oid = field(p["order"], "order_id")
    s, p, r = report("c1", {"event": "picked_up", "order_id": oid, "at": 700}, key="pk")
    st(s, 200, "picked_up")
    for k in ("courier", "dispatches", "routes"):
        ok(k in p, "report response has %s" % k)
    ok(isinstance(p["dispatches"], list) and isinstance(p["routes"], list),
       "dispatches/routes are lists")
    eq(field(p["courier"], "status"), "to_dropoff", "courier shown as left by response")


@check("S2.13")
def s2_13_courier_record():
    fresh(base_fixture(capacity=2))
    s, p, r = get("/couriers/c1", OPSTOK)
    for k in ("courier_id", "status", "location", "order_id", "delivered_count",
              "capacity", "order_ids", "route"):
        ok(k in p, "courier record has %s" % k)
    eq(p["courier_id"], "c1", "courier_id")
    eq(p["status"], "idle", "status idle")
    eq(p["order_id"], None, "order_id null when idle")
    eq(p["delivered_count"], 0, "delivered_count 0")
    eq(p["capacity"], 2, "capacity")
    eq(p["order_ids"], [], "order_ids empty")
    eq(p["route"], [], "route empty")
    # after dispatch, status/order_id derive from first stop
    s, p, r = place(order_body(0), key="o1")
    oid = field(p["order"], "order_id")
    s, pc, r = get("/couriers/c1", OPSTOK)
    eq(field(pc, "status"), "to_pickup", "status to_pickup when first stop pickup")
    eq(field(pc, "order_id"), oid, "order_id = first stop's order")
    eq(field(pc, "order_ids"), [oid], "order_ids in dispatch order")


@check("S2.14")
def s2_14_get_couriers():
    fresh(tiny_fixture(capacity=1, ncouriers=2))
    s, p, r = get("/couriers", OPSTOK)
    st(s, 200, "GET /couriers ops")
    couriers = field(p, "couriers")
    ids = [c["courier_id"] for c in couriers]
    eq(ids, sorted(ids), "couriers in courier_id order")
    eq(sorted(ids), ["c1", "c2"], "both couriers listed")
    s, p, r = get("/couriers")
    st(s, 401, "GET /couriers no token -> 401")
    s, p, r = get("/couriers", UTOK)
    st(s, 403, "GET /couriers customer -> 403")


@check("S2.14")
def s2_14_get_couriers_200():
    couriers = [{"courier_id": "c%03d" % i, "location": {"x": i % 400, "y": i % 400},
                 "token": "ct%03d" % i, "capacity": (i % 4) + 1} for i in range(200)]
    f = tiny_fixture(capacity=None, ncouriers=0)
    f["couriers"] = couriers
    s, p, r = reset(f)
    st(s, 204, "reset 200 couriers")
    s, p, r = get("/couriers", OPSTOK)
    st(s, 200, "GET /couriers 200")
    ids = [c["courier_id"] for c in field(p, "couriers")]
    eq(len(ids), 200, "200 couriers listed")
    eq(ids, sorted(ids), "200 couriers in string order")


@check("S2.15")
def s2_15_location_unchanged_by_dispatch():
    fresh()
    s, p, r = place(order_body(0), key="o1")
    s, pc, r = get("/couriers/c1", OPSTOK)
    eq(field(pc, "location"), {"x": 3, "y": 40}, "location = seed, not moved by dispatch")


@check("S2.16")
def s2_16_courier_split_single():
    fresh()
    s, p, r = place(order_body(0), key="o1")
    oid = field(p["order"], "order_id")
    report("c1", {"event": "picked_up", "order_id": oid, "at": 700}, key="pk")
    report("c1", {"event": "delivered", "order_id": oid, "at": 1220}, key="dl")
    s, p, r = get("/ledger", OPSTOK)
    entries = field(p, "entries")
    eq(len(entries), 1, "one ledger entry")
    e = entries[0]
    eq(e["restaurant"], 5880, "restaurant part")
    eq(e["courier"], 860, "courier = min(600+10*blocks, price-restaurant) = 860")
    eq(e["platform"], 1660, "platform part")
    eq(e["restaurant"] + e["courier"] + e["platform"], e["price"], "parts sum to price")


@check("S2.17")
def s2_17_shared_travel():
    # capacity 2, odd shared blocks -> floor(10*blocks/n) is exercised
    fresh(tiny_fixture(capacity=2))
    s, p, r = place(order_body(0, dropoff=(0, 1)), key="o1")
    oid1 = field(p["order"], "order_id")
    s, p, r = place(order_body(0, dropoff=(0, 3)), key="o2")
    oid2 = field(p["order"], "order_id")
    order_locs = {
        oid1: ({"x": 0, "y": 0}, {"x": 0, "y": 1}),
        oid2: ({"x": 0, "y": 0}, {"x": 0, "y": 3}),
    }
    s, pc, r = get("/couriers/c1", OPSTOK)
    start = field(pc, "location")
    # drive the route, reporting each first stop, recording the actual traversal order
    sequence = []
    at = 1000
    for _ in range(20):
        s, pc, r = get("/couriers/c1", OPSTOK)
        route = field(pc, "route")
        if not route:
            break
        first = route[0]
        ev = "picked_up" if first["action"] == "pickup" else "delivered"
        at += 100
        s, p, r = report("c1", {"event": ev, "order_id": first["order_id"], "at": at},
                         key="r%d" % at)
        st(s, 200, "report %s %s" % (ev, first["order_id"]))
        sequence.append((first["order_id"], first["action"]))
    eq(len(sequence), 4, "four stops reported (2 orders fully delivered)")
    pay = compute_pay(start, sequence, order_locs)
    s, p, r = get("/ledger", OPSTOK)
    entries = {e["order_id"]: e for e in field(p, "entries")}
    ok(oid1 in entries and oid2 in entries, "both orders in ledger")
    for oid, expected_pay in pay.items():
        e = entries[oid]
        rest = e["price"] * 70 // 100
        expected_courier = min(600 + expected_pay, e["price"] - rest)
        eq(e["courier"], expected_courier,
           "courier pay for %s = min(600+pay, price-restaurant)" % oid)
        eq(e["restaurant"] + e["courier"] + e["platform"], e["price"],
           "parts sum to price for %s" % oid)
    # at least one leg had two orders on board (shared travel happened)
    shared_legs = 0
    onboard = set()
    prev = start
    for oid, action in sequence:
        loc = order_locs[oid][0] if action == "pickup" else order_locs[oid][1]
        if len(onboard) >= 2:
            shared_legs += 1
        if action == "pickup":
            onboard.add(oid)
        else:
            onboard.discard(oid)
        prev = loc
    ok(shared_legs >= 1, "a leg with >=2 orders on board occurred (shared travel)")


@check("S2.18")
def s2_18_as_of_validation():
    fresh()
    s, p, r = place(order_body(0), key="o1")
    oid = field(p["order"], "order_id")
    # valid
    s, p, r = get("/orders/%s?as_of=0" % oid, OPSTOK)
    st(s, 200, "as_of=0 valid")
    s, p, r = get("/summary?as_of=0", OPSTOK)
    st(s, 200, "summary as_of=0 valid")
    # invalid values -> 422
    for bad in ("abc", "-1", "1.5", "", "true"):
        s, p, r = get("/orders/%s?as_of=%s" % (oid, bad), OPSTOK)
        st(s, 422, "as_of=%r -> 422" % bad)
        eq(field(p["error"], "code"), "validation_failed", "validation_failed for %r" % bad)
    # > highest accepted at -> 422
    s, p, r = get("/orders/%s?as_of=1" % oid, OPSTOK)
    st(s, 422, "as_of > highest accepted -> 422")
    # repeated param -> 422
    s, p, r = get("/orders/%s?as_of=0&as_of=0" % oid, OPSTOK)
    st(s, 422, "repeated as_of -> 422")
    # order id 404 precedes as_of 422
    s, p, r = get("/orders/nonexistent?as_of=abc", OPSTOK)
    st(s, 404, "unknown order id -> 404 before as_of")
    # permission precedes both
    s, p, r = get("/summary?as_of=0", UTOK)
    st(s, 403, "customer on /summary as_of -> 403")


@check("S2.19")
def s2_19_as_of_not_found():
    fresh()
    s, p, r = place(order_body(100), key="o1")
    oid = field(p["order"], "order_id")
    s, p, r = get("/orders/%s?as_of=99" % oid, OPSTOK)
    st(s, 404, "order placed after as_of -> 404")
    s, p, r = get("/orders/%s?as_of=100" % oid, OPSTOK)
    st(s, 200, "order at as_of=100 visible")


@check("S2.20")
def s2_20_order_as_of_fields():
    fresh()
    s, p, r = place(order_body(0), key="o1")
    oid = field(p["order"], "order_id")
    # dispatched at placing (at=0)
    s, p, r = get("/orders/%s?as_of=0" % oid, OPSTOK)
    eq(field(p, "dispatched_at"), 0, "dispatched_at at as_of=0")
    eq(field(p, "picked_up_at"), None, "picked_up_at null at as_of=0")
    eq(field(p, "delivered_at"), None, "delivered_at null at as_of=0")
    eq(field(p, "status"), "dispatched", "status dispatched at as_of=0")
    report("c1", {"event": "picked_up", "order_id": oid, "at": 700}, key="pk")
    report("c1", {"event": "delivered", "order_id": oid, "at": 1220}, key="dl")
    s, p, r = get("/orders/%s?as_of=500" % oid, OPSTOK)
    eq(field(p, "picked_up_at"), None, "picked_up_at null at as_of=500")
    eq(field(p, "status"), "dispatched", "status dispatched at as_of=500")
    s, p, r = get("/orders/%s?as_of=700" % oid, OPSTOK)
    eq(field(p, "picked_up_at"), 700, "picked_up_at at as_of=700")
    eq(field(p, "delivered_at"), None, "delivered_at null at as_of=700")
    eq(field(p, "status"), "picked_up", "status picked_up at as_of=700")
    s, p, r = get("/orders/%s?as_of=1220" % oid, OPSTOK)
    eq(field(p, "delivered_at"), 1220, "delivered_at at as_of=1220")
    eq(field(p, "status"), "delivered", "status delivered at as_of=1220")


@check("S2.21")
def s2_21_summary_as_of():
    f = base_fixture(capacity=1)
    fresh(f)
    s, p, r = place({"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18},
                     "price": 8400, "at": 0}, key="o1")
    oid1 = field(p["order"], "order_id")
    s, p, r = place({"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18},
                     "price": 8400, "at": 100}, key="o2")
    oid2 = field(p["order"], "order_id")
    report("c1", {"event": "picked_up", "order_id": oid1, "at": 700}, key="pk")
    report("c1", {"event": "delivered", "order_id": oid1, "at": 1220}, key="dl")
    # as_of=0: only o1 placed
    s, p, r = get("/summary?as_of=0", OPSTOK)
    eq(field(p, "at"), 0, "summary at=as_of")
    eq(field(p, "accepted"), 1, "accepted at as_of=0")
    eq(field(p, "delivered"), 0, "delivered at as_of=0")
    eq(field(p, "value"), 0, "value at as_of=0")
    # as_of=1220: o1 delivered on time, o2 accepted not delivered
    s, p, r = get("/summary?as_of=1220", OPSTOK)
    eq(field(p, "at"), 1220, "summary at=1220")
    eq(field(p, "accepted"), 2, "accepted 2")
    eq(field(p, "delivered"), 1, "delivered 1")
    eq(field(p, "value"), 8400, "value = delivered o1 (on time) + o2 undelivered")
    eq(field(p, "restaurant_total"), 5880, "restaurant_total")
    eq(field(p, "courier_total"), 860, "courier_total")
    eq(field(p, "platform_total"), 1660, "platform_total")
    # no as_of -> stage-1 behaviour (highest accepted at = 1220)
    s, p, r = get("/summary", OPSTOK)
    eq(field(p, "at"), 1220, "no-as_of summary at = highest accepted at")


@check("S2.22")
def s2_22_import_roundtrip():
    fresh(tiny_fixture(capacity=2))
    s, p, r = place(order_body(0, dropoff=(5, 0)), key="o1")
    oid1 = field(p["order"], "order_id")
    s, p, r = place(order_body(0, dropoff=(8, 0)), key="o2")
    oid2 = field(p["order"], "order_id")
    report("c1", {"event": "picked_up", "order_id": oid1, "at": 1000}, key="pk")
    s, p, r = get("/_test/export")
    st(s, 200, "export")
    doc = p
    # fresh empty state then import
    fresh(tiny_fixture(capacity=1))
    s, p, r = req("POST", "/_test/import", doc, timeout=15.0)
    st(s, 204, "import returns 204")
    s, pc, r = get("/couriers/c1", OPSTOK)
    eq(field(pc, "capacity"), 2, "capacity preserved")
    held = field(pc, "order_ids")
    ok(sorted(held) == sorted([oid1, oid2]), "order_ids preserved")
    route = field(pc, "route")
    ok_route, why = route_pickup_before_dropoff(route)
    ok(ok_route, "imported route valid (%s)" % why)
    s, po, r = get("/orders/%s" % oid1, OPSTOK)
    eq(field(po, "status"), "picked_up", "imported order state preserved")


def _console():
    import urllib.request as _u
    import urllib.error as _e
    rr = _u.Request(BASE + "/console")
    try:
        with _u.urlopen(rr, timeout=8.0) as resp:
            return (resp.status, resp.headers.get("Content-Type", ""),
                    resp.read().decode("utf-8", "replace"))
    except _e.HTTPError as e:
        return (e.code, "", e.read().decode("utf-8", "replace"))
    except Exception:
        return (None, "", "")


@check("S2.23")
def s2_23_console_served():
    status, ctype, html = _console()
    st(status, 200, "GET /console")
    ok("text/html" in ctype, "content-type text/html (got %r)" % ctype)
    # served by the service itself, no external host in src/href/url
    bad = re.findall(r'(?:src|href|url)\s*[=:]\s*["\']?(https?://|//)', html)
    eq(bad, [], "no external host references in console HTML (got %r)" % bad)


@check("S2.24")
def s2_24_console_testids():
    status, ctype, html = _console()
    st(status, 200, "GET /console")
    for tid in ["console-token", "console-open", "console-refresh", "console-error",
                "summary-at", "summary-accepted", "summary-delivered", "summary-value",
                "couriers", "orders", "orders-status"]:
        ok('data-testid="%s"' % tid in html or "data-testid='%s'" % tid in html,
           "console exposes data-testid %s" % tid)
    # orders-status select has 5 options: "" and four statuses
    for val in ["placed", "dispatched", "picked_up", "delivered"]:
        ok('value="%s"' % val in html or "value='%s'" % val in html,
           "orders-status option %s present" % val)


@check("S2.25")
def s2_25_console_initial_state():
    status, ctype, html = _console()
    st(status, 200, "GET /console")
    # before console-open succeeds, no courier/order rows are populated
    ok("courier-" not in html, "no courier rows before open (SSR)")
    ok("order-" not in html, "no order rows before open (SSR)")


@check("S2.26")
def s2_26_console_refresh_present():
    status, ctype, html = _console()
    st(status, 200, "GET /console")
    ok("console-refresh" in html, "console-refresh button present")
    ok("console-token" in html, "console-token input present")


@check("S2.28")
def s2_28_policy_refuses_undeliverable():
    # far courier cannot reach restaurant before promised_by -> refused
    far = {
        "restaurants": [{"restaurant_id": "r1", "location": {"x": 399, "y": 399},
                         "prep_seconds": 0}],
        "couriers": [{"courier_id": "c1", "location": {"x": 0, "y": 0},
                      "token": CTOK, "capacity": 2}],
        "customers": [{"customer_id": "u1", "token": UTOK}],
        "ops_token": OPSTOK,
    }
    s, p, r = reset(far)
    st(s, 204, "reset far fixture")
    s, p, r = place({"restaurant_id": "r1", "dropoff": {"x": 399, "y": 399},
                     "price": 8400, "at": 0}, key="ref")
    st(s, 409, "undeliverable order refused")
    eq(field(p["error"], "code"), "no_capacity", "no_capacity")


@check("S2.2")
def s2_02_concurrency_50():
    fresh(tiny_fixture(capacity=4))
    def one(i):
        return place(order_body(0, dropoff=(min(i, 200), min(i, 200)), price=1000),
                     key="conc%d" % i)
    with concurrent.futures.ThreadPoolExecutor(max_workers=50) as ex:
        results = list(ex.map(one, range(50)))
    ok(all(r[0] in (201, 409) for r in results),
       "50 concurrent orders answered 201/409 (got %s)"
       % sorted(set(r[0] for r in results)))
    s, pc, r = get("/couriers/c1", OPSTOK)
    held = field(pc, "order_ids")
    ok(len(held) <= 4, "courier holds <= capacity 4 under concurrency (holds %d)"
       % len(held))


def main():
    only = sys.argv[1:] if len(sys.argv) > 1 else None
    passed = 0
    failed = 0
    for cid, fn in CHECKS:
        if only and not any(cid.startswith(o) for o in only):
            continue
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
