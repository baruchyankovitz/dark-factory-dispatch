#!/usr/bin/env python3
"""Corrected checks replacing five withdrawn sealed checks (see verification/stage-4/added).

Each withdrawn check was a verifier test defect, not a candidate defect: the candidate's
behaviour was reproduced and confirmed correct. These corrections encode that behaviour.
"""
import json
import os
import sys
import urllib.request
import urllib.error

BASE = os.environ.get("SERVICE_URL", "http://127.0.0.1:8000").rstrip("/")
OPSTOK = "opstok"
CTOK = "ctok"
CTOK2 = "ctok2"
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
            return resp.status, json.loads(resp.read().decode() or "null")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode() or "null")


def auth(t):
    return {"Authorization": "Bearer " + t}


def idem(k):
    return {"Idempotency-Key": k}


def eq(a, e, what):
    if a != e:
        raise AssertionError("%s: expected %r, got %r" % (what, e, a))


def st(s, e, what):
    if s != e:
        raise AssertionError("%s: expected %r, got %r" % (what, e, s))


def field(d, k):
    if not isinstance(d, dict) or k not in d:
        raise AssertionError("missing field %r" % k)
    return d[k]


def reset(f):
    return req("POST", "/_test/reset", f)


def restaurant(rid, loc, prep=0):
    return {"restaurant_id": rid, "location": {"x": loc[0], "y": loc[1]},
            "prep_seconds": prep}


def courier(cid, loc, tok=CTOK, capacity=1, shift=None):
    c = {"courier_id": cid, "location": {"x": loc[0], "y": loc[1]},
         "token": tok, "capacity": capacity}
    if shift is not None:
        c["shift"] = shift
    return c


def placed_fixture():
    return {"restaurants": [restaurant("r1", (0, 0))],
            "couriers": [courier("c1", (0, 0), shift={"start": 1000, "end": 100000})],
            "customers": [{"customer_id": "u1", "token": UTOK}], "ops_token": OPSTOK}


CHECKS = []


def check(cid):
    def deco(fn):
        CHECKS.append((cid, fn))
        return fn
    return deco


@check("S4.1")
def s4_01_cancel_stale_time():
    s, _ = reset(placed_fixture()); st(s, 204, "reset")
    s, p = req("POST", "/orders",
               {"restaurant_id": "r1", "dropoff": {"x": 10, "y": 0}, "price": 8400,
                "at": 0}, {**auth(UTOK), **idem("o1")})
    st(s, 201, "place")
    oid = field(p["order"], "order_id")
    s, p = req("POST", "/ticks", {"at": 500}, {**auth(OPSTOK), **idem("t1")})
    st(s, 200, "tick to 500 (courier still off shift)")
    s, p = req("POST", "/orders/%s/cancel" % oid, {"at": 100}, {**auth(UTOK), **idem("c1")})
    st(s, 409, "cancel below highest accepted at -> 409")
    eq(field(p["error"], "code"), "stale_time", "stale_time")


@check("S4.6")
def s4_06_filter_summary():
    f = {"restaurants": [restaurant("r1", (0, 0))],
         "couriers": [courier("c1", (0, 0), shift={"start": 1000, "end": 100000}),
                      courier("c2", (0, 0), tok=CTOK2,
                              shift={"start": 1000, "end": 100000})],
         "customers": [{"customer_id": "u1", "token": UTOK}], "ops_token": OPSTOK}
    s, _ = reset(f); st(s, 204, "reset")
    s, p = req("POST", "/orders",
               {"restaurant_id": "r1", "dropoff": {"x": 10, "y": 0}, "price": 8400, "at": 0},
               {**auth(UTOK), **idem("o1")})
    st(s, 201, "place o1")
    o1 = field(p["order"], "order_id")
    s, p = req("POST", "/orders",
               {"restaurant_id": "r1", "dropoff": {"x": 20, "y": 0}, "price": 8400, "at": 0},
               {**auth(UTOK), **idem("o2")})
    st(s, 201, "place o2")
    s, p = req("POST", "/orders/%s/cancel" % o1, {"at": 100}, {**auth(UTOK), **idem("c1")})
    st(s, 200, "cancel o1")
    s, p = req("GET", "/orders?status=cancelled", None, auth(OPSTOK))
    eq([o["order_id"] for o in field(p, "orders")], [o1], "cancelled filter returns only o1")
    s, p = req("GET", "/summary", None, auth(OPSTOK))
    eq(field(p, "cancelled"), 1, "summary cancelled = 1")
    eq(field(p, "accepted"), 2, "accepted still counts cancelled")


@check("S4.16")
def s4_16_undo_frees_later_dispatches():
    f = {"restaurants": [restaurant("r1", (0, 0))],
         "couriers": [courier("c1", (0, 0), capacity=2)],
         "customers": [{"customer_id": "u1", "token": UTOK}], "ops_token": OPSTOK}
    s, _ = reset(f); st(s, 204, "reset")
    s, p = req("POST", "/orders",
               {"restaurant_id": "r1", "dropoff": {"x": 10, "y": 0}, "price": 8400, "at": 0},
               {**auth(UTOK), **idem("o1")})
    o1 = field(p["order"], "order_id")
    req("POST", "/couriers/c1/reports", {"event": "picked_up", "order_id": o1, "at": 0},
        {**auth(CTOK), **idem("pk")})
    s, p = req("POST", "/orders",
               {"restaurant_id": "r1", "dropoff": {"x": 20, "y": 0}, "price": 8400, "at": 0},
               {**auth(UTOK), **idem("o2")})
    o2 = field(p["order"], "order_id")
    eq(field(p["order"], "dispatched_at"), 0, "o2 dispatched at 0")
    s, p = req("POST", "/couriers/c1/reports", {"event": "undo", "order_id": o1, "at": 100},
               {**auth(CTOK), **idem("u1")})
    st(s, 200, "undo picked_up")
    # o2 was released (courier_id/dispatched_at nulled) and re-dispatched at the undo's at
    s, p = req("GET", "/orders/%s" % o2, None, auth(OPSTOK))
    eq(field(p, "dispatched_at"), 100, "o2 released and re-dispatched at the undo's at")


@check("S4.30")
def s4_30_offline_plan_takes_no_new_order():
    f = {"restaurants": [restaurant("r1", (0, 0))],
         "couriers": [courier("c1", (0, 0)), courier("c2", (0, 0), tok=CTOK2)],
         "customers": [{"customer_id": "u1", "token": UTOK}], "ops_token": OPSTOK}
    s, _ = reset(f); st(s, 204, "reset")
    req("POST", "/couriers/c1/reports", {"event": "offline", "at": 0},
        {**auth(CTOK), **idem("f1")})
    s, p = req("POST", "/orders",
               {"restaurant_id": "r1", "dropoff": {"x": 10, "y": 0}, "price": 8400, "at": 0},
               {**auth(UTOK), **idem("o1")})
    st(s, 201, "place")
    eq(field(p["order"], "courier_id"), "c2", "new order goes to c2, never offline c1")
    # a second order cannot go to offline c1 either (c2 is capacity 1 and now busy)
    s, p = req("POST", "/orders",
               {"restaurant_id": "r1", "dropoff": {"x": 20, "y": 0}, "price": 8400, "at": 0},
               {**auth(UTOK), **idem("o2")})
    st(s, 201, "place o2")
    eq(field(p["order"], "courier_id"), None, "o2 placed (c2 busy), not sent to offline c1")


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
    print("passed=%d failed=%d" % (passed, failed))
    sys.exit(0 if failed == 0 else 1)


if __name__ == "__main__":
    main()
