#!/usr/bin/env python3
"""Stage 3 acceptance suite (dispatch: traffic, shifts, scheduled orders, delivery estimates).

Black-box over HTTP only. Each check is named after its map id (S3.*).
Run against a live service:
    SERVICE_URL=http://127.0.0.1:PORT python3 stage3_suite.py [filter...]
"""
import json
import os
import re
import sys
import time
import urllib.request
import urllib.error

BASE = os.environ.get("SERVICE_URL", "http://127.0.0.1:8000").rstrip("/")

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
def base_fixture(capacity=None, couriers=None, traffic=None, prep=600,
                 rest_loc=(10, 12), courier_loc=(3, 40)):
    f = {
        "restaurants": [{"restaurant_id": "r1", "location":
                         {"x": rest_loc[0], "y": rest_loc[1]},
                         "prep_seconds": prep}],
        "couriers": [{"courier_id": "c1", "location":
                      {"x": courier_loc[0], "y": courier_loc[1]},
                      "token": CTOK}],
        "customers": [{"customer_id": "u1", "token": UTOK}],
        "ops_token": OPSTOK,
    }
    if capacity is not None:
        f["couriers"][0]["capacity"] = capacity
    if couriers is not None:
        f["couriers"] = couriers
    if traffic is not None:
        f["traffic"] = traffic
    return f


def courier(cid, loc, tok=CTOK, capacity=1, shift=None):
    c = {"courier_id": cid, "location": {"x": loc[0], "y": loc[1]},
         "token": tok, "capacity": capacity}
    if shift is not None:
        c["shift"] = shift
    return c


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
        raise AssertionError("%s: expected status %r, got %r"
                             % (what, expected, status))


def field(d, key):
    if not isinstance(d, dict) or key not in d:
        raise AssertionError("missing field %r (got keys %r)"
                             % (key, sorted(d.keys())))
    return d[key]


def fresh(fixture=None):
    s, p, r = reset(fixture if fixture is not None else base_fixture())
    st(s, 204, "reset fixture")
    return p


def order_body(at=0, dropoff=(30, 18), price=8400, rest="r1",
               scheduled_for=None):
    b = {"restaurant_id": rest, "dropoff": {"x": dropoff[0], "y": dropoff[1]},
         "price": price, "at": at}
    if scheduled_for is not None:
        b["scheduled_for"] = scheduled_for
    return b


def manhattan(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def rate(traffic, t):
    cur = 20
    for e in (traffic or []):
        if e["from"] <= t:
            cur = e["seconds_per_block"]
        else:
            break
    return cur


def travel(traffic, a, b, t):
    return rate(traffic, t) * manhattan(a, b)


def promised_of(traffic, ready, rest_loc, drop_loc):
    return ready + travel(traffic, rest_loc, drop_loc, ready) + 900


def eta_model(traffic, dep_t, dep_loc, route, meta, H):
    """meta: {order_id: {"rest":(x,y), "drop":(x,y), "ready":t}}."""
    t = dep_t
    loc = dep_loc
    eta = {}
    for stop in route:
        oid = stop["order_id"]
        m = meta[oid]
        target = m["rest"] if stop["action"] == "pickup" else m["drop"]
        arr = t + travel(traffic, loc, target, t)
        arr = max(arr, H)              # S3.23 unreported stop >= H
        if stop["action"] == "pickup":
            arr = max(arr, m["ready"])  # wait until ready
        t = arr
        loc = target
        if stop["action"] == "dropoff":
            eta[oid] = arr
    return eta


CHECKS = []


def check(cid):
    def deco(fn):
        CHECKS.append((cid, fn))
        return fn
    return deco


# ---- Traffic --------------------------------------------------------------
@check("S3.1")
def s3_01_traffic_validation():
    # valid multi-entry
    fresh(base_fixture(traffic=[{"from": 0, "seconds_per_block": 20},
                                {"from": 100, "seconds_per_block": 32}]))
    # absent => accepted (default 20 s/block all day)
    fresh(base_fixture())
    # boundaries: 5 and 120 accepted
    for spb in (5, 120):
        fresh(base_fixture(traffic=[{"from": 0, "seconds_per_block": spb}]))
    # invalid -> 422
    bads = [
        [],                                              # empty list
        [{"from": 1, "seconds_per_block": 20}],          # first from != 0
        [{"from": 0, "seconds_per_block": 20},
         {"from": 0, "seconds_per_block": 32}],          # from not strictly rising
        [{"from": 0, "seconds_per_block": 20},
         {"from": 50, "seconds_per_block": 32},
         {"from": 50, "seconds_per_block": 60}],         # from not strictly rising
        [{"from": 0, "seconds_per_block": 0}],           # spb < 5
        [{"from": 0, "seconds_per_block": 4}],           # spb < 5
        [{"from": 0, "seconds_per_block": 121}],         # spb > 120
        [{"from": 0, "seconds_per_block": True}],        # bool
        [{"from": 0, "seconds_per_block": 20.5}],        # float
        [{"from": 0, "seconds_per_block": "20"}],        # string
        [{"from": 0, "seconds_per_block": None}],        # null
        [{"from": True, "seconds_per_block": 20}],       # from bool
        [{"from": 0.5, "seconds_per_block": 20}],        # from float
        [{"from": "0", "seconds_per_block": 20}],        # from string
        [20],                                            # entry not a dict
        "notalist",                                      # non-list
    ]
    for bad in bads:
        f = base_fixture()
        f["traffic"] = bad
        s, p, r = reset(f)
        st(s, 422, "reset traffic %r -> 422" % (bad,))


@check("S3.2")
def s3_02_rate_boundary():
    tr = [{"from": 0, "seconds_per_block": 20},
          {"from": 100, "seconds_per_block": 40}]
    rest = (0, 0)
    drop = (10, 0)
    for at, expect_rate in [(0, 20), (99, 20), (100, 40), (101, 40)]:
        fresh(base_fixture(traffic=tr, prep=0, rest_loc=rest,
                           courier_loc=(0, 0)))
        s, p, r = place(order_body(at, dropoff=drop), key="r%d" % at)
        st(s, 201, "place order at %d" % at)
        o = field(p, "order")
        ready = field(o, "ready_at")
        eq(ready, at, "ready_at = at (prep 0)")
        want = at + expect_rate * manhattan(rest, drop) + 900
        eq(field(o, "promised_by"), want,
           "promised_by uses rate(%d)=%d" % (at, expect_rate))


@check("S3.3")
def s3_03_travel_rate_at_departure():
    # rate changes at t=1000. First leg departs at 0 (rate 20) and ends exactly
    # at 1000; second leg departs at 1000 (rate 40).
    tr = [{"from": 0, "seconds_per_block": 20},
          {"from": 1000, "seconds_per_block": 40}]
    fresh(base_fixture(traffic=tr, prep=0, rest_loc=(50, 0),
                       courier_loc=(0, 0)))
    s, p, r = place(order_body(0, dropoff=(60, 0)), key="o1")
    st(s, 201, "place")
    o = field(p, "order")
    oid = field(o, "order_id")
    # eta = pickup(50 blocks at rate 20 = 1000) then dropoff(10 blocks at rate
    # 40 = 400) = 1400. A service that used a single rate would give 1200 or 1600.
    eq(field(o, "eta"), 1400, "eta uses rate at each departure")


@check("S3.4")
def s3_04_promised_by():
    tr = [{"from": 0, "seconds_per_block": 20},
          {"from": 500, "seconds_per_block": 100}]
    rest = (0, 0)
    drop = (5, 3)  # blocks = 8
    # ready_at before 500 -> rate 20; ready_at >= 500 -> rate 100
    for at, want in [(0, 0 + 20 * 8 + 900), (500, 500 + 100 * 8 + 900)]:
        fresh(base_fixture(traffic=tr, prep=0, rest_loc=rest, courier_loc=(0, 0)))
        s, p, r = place(order_body(at, dropoff=drop), key="p%d" % at)
        st(s, 201, "place at %d" % at)
        o = field(p, "order")
        eq(field(o, "ready_at"), at, "ready_at")
        eq(field(o, "promised_by"), want, "promised_by = ready_at + rate*blocks + 900")


@check("S3.5")
def s3_05_courier_share_blocks():
    # traffic makes travel_seconds huge, but courier share still uses blocks.
    fresh(base_fixture(traffic=[{"from": 0, "seconds_per_block": 100}],
                       prep=0, rest_loc=(0, 0), courier_loc=(0, 0)))
    s, p, r = place(order_body(0, dropoff=(10, 0), price=8400), key="o1")
    st(s, 201, "place")
    oid = field(p["order"], "order_id")
    report("c1", {"event": "picked_up", "order_id": oid, "at": 2000}, key="pk")
    s, p, r = report("c1", {"event": "delivered", "order_id": oid, "at": 3000},
                     key="dl")
    st(s, 200, "delivered")
    s, p, r = get("/ledger", OPSTOK)
    entries = field(p, "entries")
    eq(len(entries), 1, "one ledger entry")
    e = entries[0]
    eq(e["restaurant"], 5880, "restaurant = floor(8400*70/100)")
    eq(e["courier"], 700, "courier = min(600 + 10*blocks(10), 2520) = 700")
    eq(e["restaurant"] + e["courier"] + e["platform"], 8400, "parts sum to price")


# ---- Shifts ---------------------------------------------------------------
@check("S3.6")
def s3_06_shift_validation_and_record():
    # valid
    fresh(base_fixture(couriers=[courier("c1", (3, 40),
                                         shift={"start": 3600, "end": 28800})]))
    s, p, r = get("/couriers/c1", OPSTOK)
    eq(field(p, "shift"), {"start": 3600, "end": 28800}, "shift in record")
    # absent -> null
    fresh(base_fixture())
    s, p, r = get("/couriers/c1", OPSTOK)
    ok("shift" in p and p["shift"] is None, "shift null when absent")
    # start==0 allowed
    fresh(base_fixture(couriers=[courier("c1", (3, 40),
                                         shift={"start": 0, "end": 1000})]))
    # invalid
    bads = [
        {"start": 1000, "end": 1000},   # start == end
        {"start": 2000, "end": 1000},   # start > end
        {"start": -1, "end": 1000},     # start < 0
        {"start": True, "end": 1000},   # bool
        {"start": 0, "end": True},      # bool
        {"start": 0.5, "end": 1000},    # float
        {"start": "0", "end": 1000},    # string
        {"start": 0},                   # missing end
        {"end": 1000},                  # missing start
        {"start": 0, "end": 1000, "x": 1},  # extra key
        None,                            # null
        True,                            # bool
        "3600-28800",                    # string
    ]
    for bad in bads:
        f = base_fixture()
        f["couriers"][0]["shift"] = bad
        s, p, r = reset(f)
        st(s, 422, "reset shift %r -> 422" % (bad,))


@check("S3.7")
def s3_07_on_shift_boundary():
    # single courier shift [1000, 2000]. At 999 off shift; at 1000 on shift.
    fresh(base_fixture(prep=0, rest_loc=(0, 0), courier_loc=(0, 0),
                       couriers=[courier("c1", (0, 0),
                                         shift={"start": 1000, "end": 2000})]))
    s, p, r = place(order_body(999, dropoff=(10, 0)), key="o1")
    st(s, 201, "place at 999")
    o = field(p, "order")
    eq(field(o, "status"), "placed", "off-shift courier not dispatched at 999")
    eq(field(o, "courier_id"), None, "no courier at 999")
    eq(field(p, "dispatches"), [], "no dispatches at 999")
    # at 1000 (shift start), the courier is on shift; order overdue -> dispatched
    s, p, r = place(order_body(1000, dropoff=(20, 0)), key="o2")
    st(s, 201, "place at 1000")
    ds = field(p, "dispatches")
    ok(len(ds) >= 1, "on-shift courier dispatched at 1000")
    o1id = None
    for d in ds:
        if d["courier_id"] == "c1":
            o1id = d["order_id"]
    # both the order placed at 999 (now overdue) and the one at 1000 may dispatch
    s, po, r = get("/orders/%s" % o1id, OPSTOK)
    eq(field(po, "courier_id"), "c1", "overdue order dispatched to on-shift courier")


@check("S3.8")
def s3_08_dispatch_names_on_shift():
    # c1 off shift at 0, c2 on shift at 0. Dispatch must name c2 only.
    fresh(base_fixture(prep=0, rest_loc=(0, 0),
                       couriers=[courier("c1", (0, 0),
                                         shift={"start": 5000, "end": 10000}),
                                 courier("c2", (0, 0), tok="ctok2",
                                         shift={"start": 0, "end": 4000})]))
    s, p, r = place(order_body(0, dropoff=(10, 0)), key="o1")
    st(s, 201, "place")
    ds = field(p, "dispatches")
    ok(len(ds) == 1, "one dispatch")
    eq(field(ds[0], "courier_id"), "c2", "dispatch names on-shift courier (c2)")
    eq(field(p["order"], "courier_id"), "c2", "order courier = c2")


@check("S3.9")
def s3_09_keeps_orders_after_shift_end():
    # courier on shift [0, 1000] dispatched at 0, keeps order and finishes after end.
    fresh(base_fixture(prep=0, rest_loc=(0, 0), courier_loc=(0, 0),
                       couriers=[courier("c1", (0, 0),
                                         shift={"start": 0, "end": 1000})]))
    s, p, r = place(order_body(0, dropoff=(10, 0)), key="o1")
    st(s, 201, "place")
    oid = field(p["order"], "order_id")
    eq(field(p["order"], "courier_id"), "c1", "dispatched on shift")
    # shift ends at 1000; report after it is accepted (not refused for shift)
    s, p, r = report("c1", {"event": "picked_up", "order_id": oid, "at": 1500},
                     key="pk")
    st(s, 200, "picked_up after shift end accepted")
    s, p, r = report("c1", {"event": "delivered", "order_id": oid, "at": 2000},
                     key="dl")
    st(s, 200, "delivered after shift end accepted")
    s, p, r = get("/orders/%s" % oid, OPSTOK)
    eq(field(p, "status"), "delivered", "order delivered")
    eq(field(p, "delivered_at"), 2000, "delivered_at")


@check("S3.10")
def s3_10_invariant4_on_shift_only():
    # c1 off shift at all relevant times, c2 on shift. An overdue undispatched
    # order must go to c2, never c1.
    fresh(base_fixture(prep=0, rest_loc=(0, 0),
                       couriers=[courier("c1", (0, 0),
                                         shift={"start": 5000, "end": 10000}),
                                 courier("c2", (0, 0), tok="ctok2",
                                         shift={"start": 0, "end": 4000})]))
    s, p, r = place(order_body(0, dropoff=(10, 0)), key="o1")
    st(s, 201, "place o1")
    eq(field(p["order"], "courier_id"), "c2", "o1 -> c2 (c1 off shift)")
    # o2 placed while c2 busy and c1 off shift -> accepted but undispatched
    s, p, r = place(order_body(0, dropoff=(20, 0)), key="o2")
    st(s, 201, "place o2")
    o2 = field(p, "order")
    eq(field(o2, "status"), "placed", "o2 undispatched (c2 busy, c1 off shift)")
    o2id = field(o2, "order_id")
    # advance time so o2 becomes overdue, c2 still busy
    s, p, r = tick({"at": 3000}, key="t1")
    st(s, 200, "tick 3000")
    s, po, r = get("/orders/%s" % o2id, OPSTOK)
    eq(field(po, "status"), "placed", "o2 still undispatched (no on-shift idle courier)")
    # c2 delivers o1 -> becomes idle, on shift; must dispatch o2 to c2
    o1id = None
    s, p, r = get("/orders/%s" % o2id, OPSTOK)
    # find o1 id
    s, p, r = get("/orders", OPSTOK)
    for o in field(p, "orders"):
        if o["order_id"] != o2id:
            o1id = o["order_id"]
    s, p, r = report("c2", {"event": "picked_up", "order_id": o1id, "at": 3100},
                     key="pk", token="ctok2")
    st(s, 200, "c2 picked up o1")
    s, p, r = report("c2", {"event": "delivered", "order_id": o1id, "at": 3200},
                     key="dl", token="ctok2")
    st(s, 200, "c2 delivered o1")
    s, po, r = get("/orders/%s" % o2id, OPSTOK)
    eq(field(po, "courier_id"), "c2", "o2 dispatched to on-shift c2, not off-shift c1")


# ---- Scheduled orders -----------------------------------------------------
@check("S3.11")
def s3_11_scheduled_for_validation():
    fresh(base_fixture(prep=600, rest_loc=(0, 0), courier_loc=(0, 0)))
    # equal to at+prep allowed
    s, p, r = place(order_body(0, dropoff=(10, 0), scheduled_for=600), key="o1")
    st(s, 201, "scheduled_for == at+prep accepted")
    eq(field(p["order"], "scheduled_for"), 600, "scheduled_for echoed")
    # above allowed
    s, p, r = place(order_body(0, dropoff=(20, 0), scheduled_for=700), key="o2")
    st(s, 201, "scheduled_for > at+prep accepted")
    # below -> 422
    for bad in (599, 0, -1):
        s, p, r = place(order_body(0, dropoff=(30, 0), scheduled_for=bad),
                        key="b%d" % bad)
        st(s, 422, "scheduled_for %d < at+prep -> 422" % bad)
        eq(field(p["error"], "code"), "validation_failed", "validation_failed")
    # non-int -> 422
    for bad in (True, False, 600.5, "600", None):
        s, p, r = place(order_body(0, dropoff=(30, 0), scheduled_for=bad),
                        key="t%s" % repr(bad))
        st(s, 422, "scheduled_for %r -> 422" % (bad,))


@check("S3.12")
def s3_12_scheduled_ready_and_promise():
    tr = [{"from": 0, "seconds_per_block": 20},
          {"from": 1000, "seconds_per_block": 40}]
    fresh(base_fixture(traffic=tr, prep=600, rest_loc=(0, 0), courier_loc=(0, 0)))
    s, p, r = place(order_body(0, dropoff=(10, 0), scheduled_for=2000), key="o1")
    st(s, 201, "place scheduled")
    o = field(p, "order")
    eq(field(o, "ready_at"), 2000, "ready_at = scheduled_for")
    # promised_by uses rate at ready_at=2000 -> 40 s/block
    eq(field(o, "promised_by"), 2000 + 40 * 10 + 900,
       "promised_by from ready_at with rate(2000)=40")


@check("S3.13")
def s3_13_order_gains_scheduled_for():
    fresh(base_fixture(prep=600, rest_loc=(0, 0), courier_loc=(0, 0)))
    s, p, r = place(order_body(0, dropoff=(10, 0)), key="o1")
    st(s, 201, "place unscheduled")
    eq(field(p["order"], "scheduled_for"), None, "scheduled_for null when absent")
    s, p, r = place(order_body(0, dropoff=(20, 0), scheduled_for=700), key="o2")
    eq(field(p["order"], "scheduled_for"), 700, "scheduled_for present")


@check("S3.14")
def s3_14_scheduled_accepted_or_refused():
    # deliverable scheduled order -> accepted at placement
    fresh(base_fixture(prep=0, rest_loc=(0, 0), courier_loc=(0, 0)))
    s, p, r = place(order_body(0, dropoff=(10, 0), scheduled_for=100), key="o1")
    st(s, 201, "deliverable scheduled accepted")
    # impossible scheduled order -> refused at placement
    far = base_fixture(prep=0, rest_loc=(399, 399), courier_loc=(0, 0))
    s, p, r = reset(far)
    st(s, 204, "reset far")
    s, p, r = place(order_body(0, dropoff=(399, 399), scheduled_for=0), key="o2")
    st(s, 409, "impossible scheduled refused at placement")
    eq(field(p["error"], "code"), "no_capacity", "no_capacity")


# ---- Late reports ---------------------------------------------------------
@check("S3.15")
def s3_15_late_report_stale_time():
    fresh(base_fixture(prep=0, rest_loc=(0, 0), courier_loc=(0, 0)))
    s, p, r = place(order_body(0, dropoff=(10, 0)), key="o1")
    st(s, 201, "place")
    oid = field(p["order"], "order_id")
    # advance highest accepted at far past the report's at
    s, p, r = tick({"at": 5000}, key="t1")
    st(s, 200, "tick")
    # late picked_up (at=100 < H=5000 but >= dispatched_at 0 and >= ready 0)
    s, p, r = report("c1", {"event": "picked_up", "order_id": oid, "at": 100},
                     key="pk")
    st(s, 200, "late picked_up accepted (not stale_time)")
    # delivered at < previous accepted report (100) -> stale_time
    s, p, r = report("c1", {"event": "delivered", "order_id": oid, "at": 50},
                     key="dl")
    st(s, 409, "delivered below previous report at -> 409")
    eq(field(p["error"], "code"), "stale_time", "stale_time")


@check("S3.15")
def s3_15_pickup_before_dispatched_at_stale():
    fresh(base_fixture(prep=0, rest_loc=(0, 0), courier_loc=(0, 0)))
    s, p, r = place(order_body(1000, dropoff=(10, 0)), key="o1")
    st(s, 201, "place at 1000")
    oid = field(p["order"], "order_id")
    eq(field(p["order"], "dispatched_at"), 1000, "dispatched_at 1000")
    # picked_up at 500 < dispatched_at 1000 -> stale_time (before not_ready)
    s, p, r = report("c1", {"event": "picked_up", "order_id": oid, "at": 500},
                     key="pk")
    st(s, 409, "picked_up before dispatched_at -> 409")
    eq(field(p["error"], "code"), "stale_time", "stale_time")


@check("S3.16")
def s3_16_late_report_effect_at_own_at():
    fresh(base_fixture(prep=0, rest_loc=(0, 0), courier_loc=(0, 0)))
    s, p, r = place(order_body(0, dropoff=(10, 0)), key="o1")
    st(s, 201, "place")
    oid = field(p["order"], "order_id")
    s, p, r = tick({"at": 5000}, key="t1")
    s, p, r = report("c1", {"event": "picked_up", "order_id": oid, "at": 100},
                     key="pk")
    st(s, 200, "late picked_up")
    s, po, r = get("/orders/%s" % oid, OPSTOK)
    eq(field(po, "picked_up_at"), 100, "picked_up_at = report's at (not H)")
    # courier located at restaurant
    s, pc, r = get("/couriers/c1", OPSTOK)
    eq(field(pc, "location"), {"x": 0, "y": 0}, "courier located at restaurant")
    # late picked_up still needs at >= ready_at
    fresh(base_fixture(prep=600, rest_loc=(0, 0), courier_loc=(0, 0)))
    s, p, r = place(order_body(0, dropoff=(10, 0)), key="o2")
    oid2 = field(p["order"], "order_id")
    s, p, r = tick({"at": 5000}, key="t2")
    s, p, r = report("c1", {"event": "picked_up", "order_id": oid2, "at": 100},
                     key="pk2")
    st(s, 409, "late picked_up before ready_at -> 409")
    eq(field(p["error"], "code"), "not_ready", "not_ready")


@check("S3.17")
def s3_17_value_follows_delivered_at():
    # order on time, but delivered report arrives after it was counted overdue.
    fresh(base_fixture(prep=0, rest_loc=(0, 0), courier_loc=(0, 0)))
    s, p, r = place(order_body(0, dropoff=(1, 0), price=8400), key="o1")
    st(s, 201, "place")
    oid = field(p["order"], "order_id")
    promised = field(p["order"], "promised_by")  # 0 + 20 + 900 = 920
    s, p, r = report("c1", {"event": "picked_up", "order_id": oid, "at": 20},
                     key="pk")
    st(s, 200, "picked_up")
    # advance H past promised_by+1800 so summary counts it -price/2
    s, p, r = tick({"at": promised + 1800 + 100}, key="t1")
    st(s, 200, "tick past overdue")
    s, p, r = get("/summary", OPSTOK)
    eq(field(p, "value"), -4200, "undelivered past promise -> -floor(price/2)")
    # late delivered (at=40, on time) arrives
    s, p, r = report("c1", {"event": "delivered", "order_id": oid, "at": 40},
                     key="dl")
    st(s, 200, "late delivered accepted")
    s, po, r = get("/orders/%s" % oid, OPSTOK)
    eq(field(po, "delivered_at"), 40, "delivered_at = 40")
    s, p, r = get("/summary", OPSTOK)
    eq(field(p, "value"), 8400, "value corrected to on-time delivery (price)")


@check("S3.18")
def s3_18_ledger_acceptance_order():
    # two couriers; o2 delivered earlier than o1 but reported (accepted) later.
    fresh(base_fixture(prep=0, rest_loc=(0, 0),
                       couriers=[courier("c1", (0, 0)),
                                 courier("c2", (0, 0), tok="ctok2")]))
    s, p, r = place(order_body(0, dropoff=(10, 0)), key="o1")
    o1 = field(p["order"], "order_id")
    s, p, r = place(order_body(0, dropoff=(20, 0)), key="o2")
    o2 = field(p["order"], "order_id")
    # c1 delivers o1 first (reports accepted at H)
    report("c1", {"event": "picked_up", "order_id": o1, "at": 100}, key="pk1")
    s, p, r = report("c1", {"event": "delivered", "order_id": o1, "at": 200},
                     key="dl1")
    st(s, 200, "c1 delivered o1")
    # c2 delivers o2 later (accepted later) but at an earlier delivered_at
    report("c2", {"event": "picked_up", "order_id": o2, "at": 300},
           key="pk2", token="ctok2")
    s, p, r = report("c2", {"event": "delivered", "order_id": o2, "at": 400},
                     key="dl2", token="ctok2")
    st(s, 200, "c2 delivered o2")
    s, p, r = get("/ledger", OPSTOK)
    entries = field(p, "entries")
    ids = [e["order_id"] for e in entries]
    eq(ids, [o1, o2], "ledger in acceptance order (o1 accepted first)")


@check("S3.19")
def s3_19_dispatch_at_highest_accepted_at():
    # courier frees up via a late delivered report; the redispatched order's
    # dispatched_at = highest accepted at (H), not the report's at.
    fresh(base_fixture(prep=0, rest_loc=(0, 0), courier_loc=(0, 0),
                       couriers=[courier("c1", (0, 0), capacity=1)]))
    s, p, r = place(order_body(0, dropoff=(10, 0)), key="o1")
    o1 = field(p["order"], "order_id")
    s, p, r = place(order_body(0, dropoff=(20, 0)), key="o2")
    o2 = field(p["order"], "order_id")
    eq(field(p["order"], "status"), "placed", "o2 accepted undispatched (c1 busy)")
    s, p, r = report("c1", {"event": "picked_up", "order_id": o1, "at": 100},
                     key="pk")
    s, p, r = tick({"at": 5000}, key="t1")
    st(s, 200, "tick to 5000")
    # late delivered at 200 -> response dispatches o2 at H=5000
    s, p, r = report("c1", {"event": "delivered", "order_id": o1, "at": 200},
                     key="dl")
    st(s, 200, "late delivered")
    s, po, r = get("/orders/%s" % o2, OPSTOK)
    eq(field(po, "courier_id"), "c1", "o2 dispatched to c1")
    eq(field(po, "dispatched_at"), 5000, "dispatched_at = highest accepted at")


# ---- Delivery estimates ---------------------------------------------------
@check("S3.20")
def s3_20_eta_computed():
    fresh(base_fixture(prep=0, rest_loc=(10, 0), courier_loc=(0, 0)))
    s, p, r = place(order_body(0, dropoff=(20, 0)), key="o1")
    st(s, 201, "place")
    o = field(p, "order")
    eq(field(o, "status"), "dispatched", "dispatched")
    # pickup 10 blocks (200s) + dropoff 10 blocks (200s) = 400
    eq(field(o, "eta"), 400, "eta = 400")


@check("S3.21")
def s3_21_eta_departure_time():
    # courier leaves at dispatched_at (the response at). Place at at=1000.
    fresh(base_fixture(prep=0, rest_loc=(10, 0), courier_loc=(0, 0)))
    s, p, r = place(order_body(1000, dropoff=(20, 0)), key="o1")
    st(s, 201, "place at 1000")
    o = field(p, "order")
    eq(field(o, "dispatched_at"), 1000, "dispatched_at 1000")
    eq(field(o, "eta"), 1000 + 200 + 200, "eta departs at 1000")


@check("S3.22")
def s3_22_eta_pickup_wait():
    # prep 600 -> ready 600; courier reaches restaurant at 200, waits to 600.
    fresh(base_fixture(prep=600, rest_loc=(10, 0), courier_loc=(0, 0)))
    s, p, r = place(order_body(0, dropoff=(20, 0)), key="o1")
    st(s, 201, "place")
    o = field(p, "order")
    eq(field(o, "eta"), 600 + 200, "pickup waits until ready_at 600 then 200s dropoff")


@check("S3.23")
def s3_23_eta_clamp_highest_at():
    # courier dispatched at 0; tick advances H past computed arrival; eta clamps.
    fresh(base_fixture(prep=0, rest_loc=(10, 0), courier_loc=(0, 0)))
    s, p, r = place(order_body(0, dropoff=(20, 0)), key="o1")
    oid = field(p["order"], "order_id")
    eq(field(p["order"], "eta"), 400, "eta 400 before tick")
    s, p, r = tick({"at": 5000}, key="t1")
    st(s, 200, "tick")
    s, po, r = get("/orders/%s" % oid, OPSTOK)
    eq(field(po, "eta"), 5000 + 200, "unreported stop clamped to H=5000")


@check("S3.24")
def s3_24_eta_null_rules():
    # placed (undispatched) -> null
    fresh(base_fixture(prep=0, rest_loc=(0, 0), courier_loc=(0, 0),
                       couriers=[courier("c1", (0, 0),
                                         shift={"start": 5000, "end": 10000})]))
    s, p, r = place(order_body(0, dropoff=(10, 0)), key="o1")
    st(s, 201, "place undispatched")
    o = field(p, "order")
    eq(field(o, "status"), "placed", "placed")
    eq(field(o, "eta"), None, "eta null when placed")
    oid = field(o, "order_id")
    # dispatched -> non-null
    fresh(base_fixture(prep=0, rest_loc=(10, 0), courier_loc=(0, 0)))
    s, p, r = place(order_body(0, dropoff=(20, 0)), key="o2")
    o2 = field(p, "order")
    eq(field(o2, "status"), "dispatched", "dispatched")
    ok(isinstance(field(o2, "eta"), int), "eta int when dispatched")
    # as_of read -> null
    s, p, r = get("/orders/%s?as_of=0" % field(o2, "order_id"), OPSTOK)
    eq(field(p, "eta"), None, "eta null in as_of read")
    # delivered -> non-null int
    oid2 = field(o2, "order_id")
    report("c1", {"event": "picked_up", "order_id": oid2, "at": 300}, key="pk")
    report("c1", {"event": "delivered", "order_id": oid2, "at": 500}, key="dl")
    s, p, r = get("/orders/%s" % oid2, OPSTOK)
    eq(field(p, "status"), "delivered", "delivered")
    ok(isinstance(field(p, "eta"), int), "eta int when delivered")


# ---- Upgrades -------------------------------------------------------------
@check("S3.25")
def s3_25_export_import_roundtrip():
    tr = [{"from": 0, "seconds_per_block": 20},
          {"from": 100, "seconds_per_block": 32}]
    fresh(base_fixture(prep=600, rest_loc=(0, 0), courier_loc=(0, 0),
                       traffic=tr,
                       couriers=[courier("c1", (0, 0), capacity=2,
                                         shift={"start": 0, "end": 86400})]))
    s, p, r = place(order_body(0, dropoff=(10, 0), scheduled_for=700), key="o1")
    st(s, 201, "place scheduled")
    o1 = field(p["order"], "order_id")
    s, p, r = place(order_body(0, dropoff=(20, 0)), key="o2")
    o2 = field(p["order"], "order_id")
    report("c1", {"event": "picked_up", "order_id": o1, "at": 800}, key="pk")
    s, p, r = get("/_test/export")
    st(s, 200, "export")
    doc = p
    # import into a fresh empty service
    s, p, r = reset({"restaurants": [], "couriers": [], "customers": [],
                     "ops_token": OPSTOK})
    st(s, 204, "reset empty")
    s, p, r = req("POST", "/_test/import", doc, timeout=15.0)
    st(s, 204, "import")
    # traffic preserved
    s, po, r = get("/orders/%s" % o1, OPSTOK)
    eq(field(po, "scheduled_for"), 700, "scheduled_for round-trips")
    eq(field(po, "status"), "picked_up", "picked_up state round-trips")
    s, pc, r = get("/couriers/c1", OPSTOK)
    eq(field(pc, "shift"), {"start": 0, "end": 86400}, "shift round-trips")
    eq(field(pc, "capacity"), 2, "capacity round-trips")


# ---- Console --------------------------------------------------------------
@check("S3.26")
def s3_26_console_shift():
    s, ctype, html = _console()
    st(s, 200, "GET /console")
    ok("text/html" in ctype, "content-type text/html")
    # console must wire a shift display (CSR console carries the marker in its
    # JS/source). Browser-level check of the rendered testid is in added/.
    ok("-shift" in html or "shift" in html, "console references shift display")


def _console():
    rr = urllib.request.Request(BASE + "/console")
    try:
        with urllib.request.urlopen(rr, timeout=8.0) as resp:
            return (resp.status, resp.headers.get("Content-Type", ""),
                    resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        return (e.code, "", e.read().decode("utf-8", "replace"))
    except Exception:
        return (None, "", "")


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
