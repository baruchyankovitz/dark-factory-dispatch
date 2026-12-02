#!/usr/bin/env python3
"""Corrections to sealed checks, per rulings R13/R9b and setup fixes.

Sealed checks that were wrong (see ../../added for the withdrawal list):
- S3.24: the sealed check asserted delivered => non-null eta (reversed by R13) and
  set up the "placed" case with a single off-shift courier, whose order the policy
  correctly refuses (409), so it never saw status `placed`. Replaced here.
- S3.11: the sealed check's `None` case never sent `"scheduled_for": null` (the
  fixture dropped it), so it did not exercise R10 (null => 422). Replaced here.
- S3.18: the sealed check assumed two co-located couriers split two orders one each,
  but the plan-of-stops policy batches both onto the first courier. Replaced with a
  two-restaurant setup that genuinely splits, and a late delivered report whose
  delivered_at is earlier than an already-accepted one.

Run: SERVICE_URL=http://127.0.0.1:PORT python3 corrections.py
"""
import json
import os
import sys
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
            return (resp.status, json.loads(resp.read().decode() or "null"), "")
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return (e.code, json.loads(raw), raw)
        except Exception:
            return (e.code, None, raw)
    except Exception as e:
        return (None, None, "connection error: %r" % e)


def auth(tok):
    return {"Authorization": "Bearer " + tok}


def idem(key):
    return {"Idempotency-Key": key}


def reset(payload):
    return req("POST", "/_test/reset", payload, timeout=15.0)


def place(body, token=UTOK, key="k1"):
    return req("POST", "/orders", body, headers={**auth(token), **idem(key)})


def report(cid, body, token=CTOK, key="k1"):
    return req("POST", "/couriers/%s/reports" % cid, body,
               headers={**auth(token), **idem(key)})


def get(path, token=None):
    h = auth(token) if token else {}
    return req("GET", path, headers=h)


def ok(cond, what):
    if not cond:
        raise AssertionError("expected %s" % what)


def eq(a, e, what):
    if a != e:
        raise AssertionError("%s: expected %r, got %r" % (what, e, a))


def st(status, expected, what):
    if status != expected:
        raise AssertionError("%s: expected status %r, got %r" % (what, expected, status))


def fld(d, k):
    if not isinstance(d, dict) or k not in d:
        raise AssertionError("missing %r (keys %r)" % (k, sorted(d.keys())))
    return d[k]


def fixture(restaurants, couriers):
    return {"restaurants": restaurants, "couriers": couriers,
            "customers": [{"customer_id": "u1", "token": UTOK}],
            "ops_token": OPSTOK}


CHECKS = []


def check(cid):
    def deco(fn):
        CHECKS.append((cid, fn))
        return fn
    return deco


@check("S3.24")
def s3_24_eta_null_r13():
    # placed (scheduled far future, undispatched) -> null
    s, p, r = reset(fixture(
        [{"restaurant_id": "r1", "location": {"x": 0, "y": 0}, "prep_seconds": 0}],
        [{"courier_id": "c1", "location": {"x": 0, "y": 0}, "token": CTOK}]))
    st(s, 204, "reset")
    s, p, r = place({"restaurant_id": "r1", "dropoff": {"x": 10, "y": 0},
                     "price": 8400, "at": 0, "scheduled_for": 10000}, key="o1")
    st(s, 201, "place far-future scheduled")
    o = fld(p, "order")
    eq(fld(o, "status"), "placed", "status placed")
    eq(fld(o, "eta"), None, "eta null when placed")

    # dispatched -> non-null int
    s, p, r = reset(fixture(
        [{"restaurant_id": "r1", "location": {"x": 0, "y": 0}, "prep_seconds": 0}],
        [{"courier_id": "c1", "location": {"x": 0, "y": 0}, "token": CTOK}]))
    st(s, 204, "reset2")
    s, p, r = place({"restaurant_id": "r1", "dropoff": {"x": 20, "y": 0},
                     "price": 8400, "at": 0}, key="o2")
    st(s, 201, "place dispatched")
    o = fld(p, "order")
    oid = fld(o, "order_id")
    eq(fld(o, "status"), "dispatched", "status dispatched")
    ok(isinstance(fld(o, "eta"), int), "eta int when dispatched")

    # picked_up -> non-null int
    s, p, r = report("c1", {"event": "picked_up", "order_id": oid, "at": 300},
                     key="pk")
    st(s, 200, "picked_up")
    s, p, r = get("/orders/%s" % oid, OPSTOK)
    eq(fld(p, "status"), "picked_up", "status picked_up")
    ok(isinstance(fld(p, "eta"), int), "eta int when picked_up")

    # delivered -> null (R13)
    s, p, r = report("c1", {"event": "delivered", "order_id": oid, "at": 500},
                     key="dl")
    st(s, 200, "delivered")
    s, p, r = get("/orders/%s" % oid, OPSTOK)
    eq(fld(p, "status"), "delivered", "status delivered")
    eq(fld(p, "eta"), None, "eta null when delivered (R13)")

    # as_of read -> null
    s, p, r = get("/orders/%s?as_of=300" % oid, OPSTOK)
    eq(fld(p, "eta"), None, "eta null in as_of read")


@check("S3.11")
def s3_11_scheduled_for_null_422():
    s, p, r = reset(fixture(
        [{"restaurant_id": "r1", "location": {"x": 0, "y": 0}, "prep_seconds": 600}],
        [{"courier_id": "c1", "location": {"x": 0, "y": 0}, "token": CTOK}]))
    st(s, 204, "reset")
    # explicit null scheduled_for -> 422 (R10)
    s, p, r = place({"restaurant_id": "r1", "dropoff": {"x": 10, "y": 0},
                     "price": 8400, "at": 0, "scheduled_for": None}, key="n1")
    st(s, 422, "explicit null scheduled_for -> 422")
    eq(fld(p["error"], "code"), "validation_failed", "validation_failed")


@check("S3.18")
def s3_18_ledger_acceptance_order():
    # two restaurants far apart force a clean split: o1->c1, o2->c2.
    s, p, r = reset(fixture(
        [{"restaurant_id": "r1", "location": {"x": 0, "y": 0}, "prep_seconds": 0},
         {"restaurant_id": "r2", "location": {"x": 200, "y": 0}, "prep_seconds": 0}],
        [{"courier_id": "c1", "location": {"x": 0, "y": 0}, "token": CTOK},
         {"courier_id": "c2", "location": {"x": 200, "y": 0}, "token": "ctok2"}]))
    st(s, 204, "reset")
    s, p, r = place({"restaurant_id": "r1", "dropoff": {"x": 5, "y": 0},
                     "price": 8400, "at": 0}, key="o1")
    st(s, 201, "place o1")
    o1 = fld(p["order"], "order_id")
    eq(fld(p["order"], "courier_id"), "c1", "o1 -> c1")
    s, p, r = place({"restaurant_id": "r2", "dropoff": {"x": 205, "y": 0},
                     "price": 8400, "at": 0}, key="o2")
    st(s, 201, "place o2")
    o2 = fld(p["order"], "order_id")
    eq(fld(p["order"], "courier_id"), "c2", "o2 -> c2")

    # c1 delivers o1 at 1000 (accepted first)
    report("c1", {"event": "picked_up", "order_id": o1, "at": 100}, key="pk1")
    s, p, r = report("c1", {"event": "delivered", "order_id": o1, "at": 1000},
                     key="dl1")
    st(s, 200, "c1 delivered o1")
    # c2 delivers o2 at 500, a late report accepted after o1's, with an earlier at
    report("c2", {"event": "picked_up", "order_id": o2, "at": 200}, key="pk2",
           token="ctok2")
    s, p, r = report("c2", {"event": "delivered", "order_id": o2, "at": 500},
                     key="dl2", token="ctok2")
    st(s, 200, "c2 delivered o2 (late)")
    s, p, r = get("/ledger", OPSTOK)
    ids = [e["order_id"] for e in fld(p, "entries")]
    eq(ids, [o1, o2], "ledger in acceptance order (o1 accepted first)")
    # o2 delivered_at is earlier than o1's, yet o2 is listed second
    byid = {e["order_id"]: e for e in fld(p, "entries")}
    ok(byid[o2]["courier_id"] == "c2", "o2 ledger entry courier")


@check("S3.1")
def s3_01_traffic_extra_key_422():
    s, p, r = reset({**fixture(
        [{"restaurant_id": "r1", "location": {"x": 0, "y": 0}, "prep_seconds": 0}],
        [{"courier_id": "c1", "location": {"x": 0, "y": 0}, "token": CTOK}]),
        "traffic": [{"from": 0, "seconds_per_block": 20},
                    {"from": 100, "seconds_per_block": 32}]})
    st(s, 204, "valid traffic accepted")
    f = fixture(
        [{"restaurant_id": "r1", "location": {"x": 0, "y": 0}, "prep_seconds": 0}],
        [{"courier_id": "c1", "location": {"x": 0, "y": 0}, "token": CTOK}])
    f["traffic"] = [{"from": 0, "seconds_per_block": 20, "bogus": 1}]
    s, p, r = reset(f)
    st(s, 422, "extra key in traffic entry -> 422 (R9b)")
    eq(fld(p["error"], "code"), "validation_failed", "validation_failed")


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
