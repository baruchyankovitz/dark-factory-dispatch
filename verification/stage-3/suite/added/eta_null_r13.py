#!/usr/bin/env python3
"""Corrections per rulings R13 and R9b.

R13 (S3.24): eta is non-null ONLY when status is `dispatched` or `picked_up`;
`placed`, `delivered` and `refused` give null. The sealed S3.24 check asserted
delivered => non-null; that sealed check is withdrawn (see ../..//added) and this
file replaces it.

R9b (S3.1/S3.6): an unknown field inside a traffic entry (and a shift object) is
422 validation_failed.

Run: SERVICE_URL=http://127.0.0.1:PORT python3 eta_null_r13.py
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


def fixture(shift=None, courier_loc=(0, 0), rest_loc=(0, 0), prep=0):
    c = {"courier_id": "c1", "location": {"x": courier_loc[0], "y": courier_loc[1]},
         "token": CTOK}
    if shift is not None:
        c["shift"] = shift
    return {"restaurants": [{"restaurant_id": "r1",
                             "location": {"x": rest_loc[0], "y": rest_loc[1]},
                             "prep_seconds": prep}],
            "couriers": [c],
            "customers": [{"customer_id": "u1", "token": UTOK}],
            "ops_token": OPSTOK}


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


CHECKS = []


def check(cid):
    def deco(fn):
        CHECKS.append((cid, fn))
        return fn
    return deco


@check("S3.24")
def s3_24_eta_null_r13():
    # placed (undispatched, courier off shift) -> null
    s, p, r = reset(fixture(shift={"start": 5000, "end": 10000}))
    st(s, 204, "reset")
    s, p, r = place({"restaurant_id": "r1", "dropoff": {"x": 10, "y": 0},
                     "price": 8400, "at": 0}, key="o1")
    st(s, 201, "place undispatched")
    o = fld(p, "order")
    eq(fld(o, "status"), "placed", "status placed")
    eq(fld(o, "eta"), None, "eta null when placed")

    # dispatched -> non-null int
    s, p, r = reset(fixture())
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


@check("S3.1")
def s3_01_traffic_extra_key_422():
    # valid two-entry traffic accepted
    s, p, r = reset({**fixture(),
                     "traffic": [{"from": 0, "seconds_per_block": 20},
                                 {"from": 100, "seconds_per_block": 32}]})
    st(s, 204, "valid traffic accepted")
    # extra key in a traffic entry -> 422 (R9b)
    f = fixture()
    f["traffic"] = [{"from": 0, "seconds_per_block": 20, "bogus": 1}]
    s, p, r = reset(f)
    st(s, 422, "extra key in traffic entry -> 422")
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
