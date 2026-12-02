#!/usr/bin/env python3
"""Stage 4 acceptance suite (dispatch: cancellations, offline couriers, undo,
two-restaurant orders).

Black-box over HTTP only. Each check is named after its map id (S4.*).
Run against a live service:
    SERVICE_URL=http://127.0.0.1:PORT python3 stage4_suite.py [filter...]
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
U2TOK = "utok2"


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
                             % (key, sorted(d.keys()) if isinstance(d, dict) else d))
    return d[key]


# ---- fixtures -------------------------------------------------------------
def restaurant(rid, loc, prep=0):
    return {"restaurant_id": rid, "location": {"x": loc[0], "y": loc[1]},
            "prep_seconds": prep}


def courier(cid, loc, tok=CTOK, capacity=1, shift=None):
    c = {"courier_id": cid, "location": {"x": loc[0], "y": loc[1]},
         "token": tok, "capacity": capacity}
    if shift is not None:
        c["shift"] = shift
    return c


def fixture(rests, couriers, customers=None, traffic=None):
    f = {"restaurants": rests, "couriers": couriers,
         "customers": customers or [{"customer_id": "u1", "token": UTOK}],
         "ops_token": OPSTOK}
    if traffic is not None:
        f["traffic"] = traffic
    return f


def base_fixture(prep=0, rest_loc=(0, 0), courier_loc=(0, 0), capacity=1,
                 shift=None, couriers=None):
    cs = couriers if couriers is not None else \
        [courier("c1", courier_loc, capacity=capacity, shift=shift)]
    return fixture([restaurant("r1", rest_loc, prep)], cs)


def two_rest(rest1=(0, 0), rest2=(0, 0), prep1=0, prep2=0,
             couriers=None):
    cs = couriers if couriers is not None else [courier("c1", (0, 0))]
    return fixture([restaurant("r1", rest1, prep1), restaurant("r2", rest2, prep2)],
                   cs)


# a fixture whose single courier is off shift until 1000, so an order placed at
# 0 with a small dropoff is accepted (201) but stays `placed` (undispatched).
def placed_fixture():
    return base_fixture(prep=0, rest_loc=(0, 0),
                        couriers=[courier("c1", (0, 0),
                                          shift={"start": 1000, "end": 100000})])


def reset(payload):
    return req("POST", "/_test/reset", payload, timeout=15.0)


def place(body, token=UTOK, key="k1"):
    return req("POST", "/orders", body, headers={**auth(token), **idem(key)})


def cancel(order_id, body, token=UTOK, key="k1"):
    return req("POST", "/orders/%s/cancel" % order_id, body,
               headers={**auth(token), **idem(key)})


def report(cid, body, token=CTOK, key="k1"):
    return req("POST", "/couriers/%s/reports" % cid, body,
               headers={**auth(token), **idem(key)})


def tick(body, key="k1"):
    return req("POST", "/ticks", body, headers={**auth(OPSTOK), **idem(key)})


def get(path, token=None):
    h = auth(token) if token else {}
    return req("GET", path, headers=h)


def fresh(fx):
    s, p, r = reset(fx)
    st(s, 204, "reset fixture")
    return p


def order_body(at=0, dropoff=(10, 0), price=8400, rest="r1",
               scheduled_for=None, second=None):
    b = {"restaurant_id": rest, "dropoff": {"x": dropoff[0], "y": dropoff[1]},
         "price": price, "at": at}
    if scheduled_for is not None:
        b["scheduled_for"] = scheduled_for
    if second is not None:
        b["second_restaurant_id"] = second
    return b


def place_placed(key="k1", price=8400, drop=(10, 0)):
    """Place an order that is accepted but stays `placed` (off-shift courier)."""
    fresh(placed_fixture())
    s, p, r = place(order_body(0, dropoff=drop, price=price), key=key)
    st(s, 201, "place (placed)")
    return p


CHECKS = []


def check(cid):
    def deco(fn):
        CHECKS.append((cid, fn))
        return fn
    return deco


# ---- S4.1 cancel endpoint: auth, 404, idempotency, validation -------------
@check("S4.1")
def s4_01_cancel_endpoint_basics():
    fresh(fixture([restaurant("r1", (0, 0))],
                  [courier("c1", (0, 0), shift={"start": 1000, "end": 100000})],
                  [{"customer_id": "u1", "token": UTOK},
                   {"customer_id": "u2", "token": U2TOK}]))
    s, p, r = place(order_body(0), key="o1")
    st(s, 201, "place o1")
    oid = field(p["order"], "order_id")
    eq(field(p["order"], "status"), "placed", "order stays placed")
    # another customer cancels u1's order -> 404
    s, p, r = cancel(oid, {"at": 100}, token=U2TOK, key="c1")
    st(s, 404, "another customer's order -> 404")
    # missing idempotency -> 422
    s, p, r = req("POST", "/orders/%s/cancel" % oid, {"at": 100},
                  headers=auth(UTOK))
    st(s, 422, "cancel without Idempotency-Key -> 422")
    # malformed body (no at) -> 422
    s, p, r = cancel(oid, {}, key="c2")
    st(s, 422, "cancel without at -> 422")
    # wrong type at -> 422
    s, p, r = cancel(oid, {"at": "100"}, key="c3")
    st(s, 422, "cancel at wrong type -> 422")
    # unknown order -> 404
    s, p, r = cancel("nope", {"at": 100}, key="c4")
    st(s, 404, "cancel unknown order -> 404")
    # stale_time: at below highest accepted at
    s, p, r = cancel(oid, {"at": 50}, key="c5")
    st(s, 409, "cancel at below highest accepted -> 409")
    eq(field(p["error"], "code"), "stale_time", "stale_time")


@check("S4.1")
def s4_01_cancel_idempotency():
    p = place_placed(key="o1")
    oid = field(p["order"], "order_id")
    s, p, r = cancel(oid, {"at": 100}, key="cx")
    st(s, 200, "cancel")
    body1 = json.dumps(p, sort_keys=True)
    s, p, r = cancel(oid, {"at": 100}, key="cx")
    st(s, 200, "cancel replay 200")
    eq(json.dumps(p, sort_keys=True), body1, "replay returns identical body")
    s, p, r = cancel(oid, {"at": 200}, key="cx")
    st(s, 409, "same key different body -> 409")
    eq(field(p["error"], "code"), "idempotency_key_reuse", "idempotency_key_reuse")


# ---- S4.2 cancel placed -> cancelled --------------------------------------
@check("S4.2")
def s4_02_cancel_placed():
    p = place_placed(key="o1", price=8400)
    oid = field(p["order"], "order_id")
    s, p, r = cancel(oid, {"at": 900}, key="c1")
    st(s, 200, "cancel placed -> 200")
    o = field(p, "order")
    eq(field(o, "status"), "cancelled", "status cancelled")
    eq(field(o, "cancelled_at"), 900, "cancelled_at = at")
    ok("dispatches" in p and "routes" in p, "response carries dispatches and routes")


# ---- S4.3 cancel other statuses -> 409 too_late ---------------------------
@check("S4.3")
def s4_03_cancel_dispatched():
    fresh(base_fixture(prep=0, rest_loc=(0, 0), courier_loc=(0, 0)))
    s, p, r = place(order_body(0, dropoff=(10, 0)), key="o1")
    st(s, 201, "place")
    oid = field(p["order"], "order_id")
    eq(field(p["order"], "status"), "dispatched", "dispatched")
    s, p, r = cancel(oid, {"at": 100}, key="c1")
    st(s, 409, "cancel dispatched -> 409")
    eq(field(p["error"], "code"), "too_late", "too_late")


@check("S4.3")
def s4_03_cancel_pickedup():
    fresh(base_fixture(prep=0, rest_loc=(0, 0), courier_loc=(0, 0)))
    s, p, r = place(order_body(0, dropoff=(10, 0)), key="o1")
    oid = field(p["order"], "order_id")
    report("c1", {"event": "picked_up", "order_id": oid, "at": 0}, key="pk")
    s, p, r = cancel(oid, {"at": 100}, key="c1")
    st(s, 409, "cancel picked_up -> 409")
    eq(field(p["error"], "code"), "too_late", "too_late")


@check("S4.3")
def s4_03_cancel_cancelled():
    p = place_placed(key="o1")
    oid = field(p["order"], "order_id")
    s, p, r = cancel(oid, {"at": 100}, key="c1")
    st(s, 200, "first cancel")
    s, p, r = cancel(oid, {"at": 200}, key="c2")
    st(s, 409, "cancel cancelled -> 409")
    eq(field(p["error"], "code"), "too_late", "too_late")


# ---- S4.4 cancelled status + as_of ----------------------------------------
@check("S4.4")
def s4_04_cancelled_status_and_asof():
    p = place_placed(key="o1")
    oid = field(p["order"], "order_id")
    s, p, r = get("/orders/%s" % oid, OPSTOK)
    eq(field(p, "cancelled_at"), None, "cancelled_at null before cancel")
    eq(field(p, "status"), "placed", "placed before cancel")
    cancel(oid, {"at": 500}, key="c1")
    s, p, r = get("/orders/%s" % oid, OPSTOK)
    eq(field(p, "status"), "cancelled", "cancelled after cancel")
    eq(field(p, "cancelled_at"), 500, "cancelled_at = 500")
    s, p, r = get("/orders/%s?as_of=100" % oid, OPSTOK)
    eq(field(p, "status"), "placed", "as_of before cancel: placed")
    eq(field(p, "cancelled_at"), None, "as_of before cancel: cancelled_at null")
    s, p, r = get("/orders/%s?as_of=500" % oid, OPSTOK)
    eq(field(p, "status"), "cancelled", "as_of at cancel: cancelled")
    eq(field(p, "cancelled_at"), 500, "as_of at cancel: cancelled_at 500")


# ---- S4.5 cancelled never dispatched, value 0 -----------------------------
@check("S4.5")
def s4_05_cancelled_value_zero():
    p = place_placed(key="o1", price=8400)
    oid = field(p["order"], "order_id")
    s, p, r = cancel(oid, {"at": 100}, key="c1")
    st(s, 200, "cancel")
    s, p, r = get("/summary", OPSTOK)
    eq(field(p, "value"), 0, "cancelled order value 0")
    eq(field(p, "accepted"), 1, "accepted includes cancelled")
    eq(field(p, "delivered"), 0, "cancelled not delivered")


@check("S4.5")
def s4_05_cancelled_after_counted_lost():
    fresh(base_fixture(prep=0, rest_loc=(0, 0), courier_loc=(0, 0)))
    s, p, r = place(order_body(0, dropoff=(10, 0), price=8400), key="o1")
    st(s, 201, "place")
    oid = field(p["order"], "order_id")
    promised = field(p["order"], "promised_by")  # 1100
    s, p, r = report("c1", {"event": "offline", "at": 0}, key="f1")
    st(s, 200, "offline frees order")
    s, p, r = get("/orders/%s" % oid, OPSTOK)
    eq(field(p, "status"), "placed", "back to placed")
    s, p, r = tick({"at": promised + 1800 + 100}, key="t1")
    st(s, 200, "tick past overdue")
    s, p, r = get("/summary", OPSTOK)
    eq(field(p, "value"), -4200, "counted lost before cancel")
    s, p, r = cancel(oid, {"at": promised + 1800 + 100}, key="c1")
    st(s, 200, "cancel")
    s, p, r = get("/summary", OPSTOK)
    eq(field(p, "value"), 0, "cancelled value 0 even after counted lost")


# ---- S4.6 filter + summary cancelled + accepted count + as_of -------------
@check("S4.6")
def s4_06_filter_summary():
    fresh(placed_fixture())
    s, p, r = place(order_body(0, dropoff=(10, 0)), key="o1")
    st(s, 201, "place o1")
    o1 = field(p["order"], "order_id")
    s, p, r = place(order_body(0, dropoff=(20, 0)), key="o2")
    st(s, 201, "place o2")
    o2 = field(p["order"], "order_id")
    s, p, r = cancel(o1, {"at": 100}, key="c1")
    st(s, 200, "cancel o1")
    s, p, r = get("/orders?status=cancelled", OPSTOK)
    ids = [o["order_id"] for o in field(p, "orders")]
    eq(ids, [o1], "status=cancelled returns only cancelled order")
    s, p, r = get("/summary", OPSTOK)
    eq(field(p, "cancelled"), 1, "summary cancelled = 1")
    eq(field(p, "accepted"), 2, "accepted still counts cancelled order")
    s, p, r = get("/summary?as_of=50", OPSTOK)
    eq(field(p, "cancelled"), 0, "as_of before cancel: cancelled 0")
    s, p, r = get("/summary?as_of=100", OPSTOK)
    eq(field(p, "cancelled"), 1, "as_of at cancel: cancelled 1")


# ---- S4.7 offline report validation ---------------------------------------
@check("S4.7")
def s4_07_offline_validation():
    fresh(base_fixture(prep=0, rest_loc=(0, 0), courier_loc=(0, 0)))
    s, p, r = report("c1", {"event": "offline", "order_id": "o1", "at": 100}, key="f1")
    st(s, 422, "offline with order_id -> 422")
    eq(field(p["error"], "code"), "validation_failed", "validation_failed")
    s, p, r = report("c1", {"event": "offline"}, key="f2")
    st(s, 422, "offline without at -> 422")
    # reporting for another courier -> 403 (courier may only report for itself)
    fresh(base_fixture(prep=0, rest_loc=(0, 0), courier_loc=(0, 0),
                       couriers=[courier("c1", (0, 0)),
                                 courier("c2", (0, 0), tok=CTOK2)]))
    s, p, r = report("c2", {"event": "offline", "at": 100}, token=CTOK, key="f3")
    st(s, 403, "report for another courier -> 403")
    s, p, r = tick({"at": 5000}, key="t1")
    st(s, 200, "tick")
    s, p, r = report("c1", {"event": "offline", "at": 100}, key="f4")
    st(s, 409, "offline at < highest accepted at -> 409")
    eq(field(p["error"], "code"), "stale_time", "stale_time")


# ---- S4.8 offline boolean + second offline ---------------------------------
@check("S4.8")
def s4_08_offline_flag():
    fresh(base_fixture(prep=0, rest_loc=(0, 0), courier_loc=(0, 0)))
    s, p, r = get("/couriers/c1", OPSTOK)
    eq(field(p, "offline"), False, "offline false initially")
    s, p, r = report("c1", {"event": "offline", "at": 100}, key="f1")
    st(s, 200, "offline")
    s, p, r = get("/couriers/c1", OPSTOK)
    eq(field(p, "offline"), True, "offline true after report")
    s, p, r = report("c1", {"event": "offline", "at": 200}, key="f2")
    st(s, 409, "second offline -> 409")
    eq(field(p["error"], "code"), "wrong_state", "wrong_state")


# ---- S4.9 offline frees unpicked orders ------------------------------------
@check("S4.9")
def s4_09_offline_frees_unpicked():
    fresh(base_fixture(prep=0, rest_loc=(0, 0), courier_loc=(0, 0), capacity=4))
    s, p, r = place(order_body(0, dropoff=(10, 0)), key="o1")
    st(s, 201, "place o1")
    o1 = field(p["order"], "order_id")
    s, p, r = place(order_body(0, dropoff=(20, 0)), key="o2")
    st(s, 201, "place o2")
    o2 = field(p["order"], "order_id")
    eq(field(p["order"], "courier_id"), "c1", "o2 dispatched to c1")
    s, p, r = report("c1", {"event": "offline", "at": 100}, key="f1")
    st(s, 200, "offline")
    for oid in (o1, o2):
        s, p, r = get("/orders/%s" % oid, OPSTOK)
        eq(field(p, "status"), "placed", "%s back to placed" % oid)
        eq(field(p, "courier_id"), None, "%s courier_id null" % oid)
        eq(field(p, "dispatched_at"), None, "%s dispatched_at null" % oid)
    s, p, r = get("/couriers/c1", OPSTOK)
    eq(field(p, "order_ids"), [], "courier holds nothing")
    eq(field(p, "route"), [], "courier route empty")


# ---- S4.10 offline keeps picked orders -------------------------------------
@check("S4.10")
def s4_10_offline_keeps_picked():
    fresh(base_fixture(prep=0, rest_loc=(0, 0), courier_loc=(0, 0), capacity=2))
    s, p, r = place(order_body(0, dropoff=(10, 0)), key="o1")
    st(s, 201, "place o1")
    o1 = field(p["order"], "order_id")
    report("c1", {"event": "picked_up", "order_id": o1, "at": 0}, key="pk")
    s, p, r = place(order_body(0, dropoff=(20, 0)), key="o2")
    st(s, 201, "place o2")
    o2 = field(p["order"], "order_id")
    eq(field(p["order"], "courier_id"), "c1", "o2 dispatched to c1 (capacity 2)")
    s, p, r = report("c1", {"event": "offline", "at": 100}, key="f1")
    st(s, 200, "offline")
    s, p, r = get("/orders/%s" % o1, OPSTOK)
    eq(field(p, "courier_id"), "c1", "o1 still held by c1")
    eq(field(p, "status"), "picked_up", "o1 still picked_up")
    s, p, r = get("/orders/%s" % o2, OPSTOK)
    eq(field(p, "status"), "placed", "o2 back to placed")
    eq(field(p, "courier_id"), None, "o2 courier null")
    s, p, r = report("c1", {"event": "delivered", "order_id": o1, "at": 200}, key="dl")
    st(s, 200, "c1 delivers kept order o1")


# ---- S4.11 no dispatch to offline; invariant 1 -----------------------------
@check("S4.11")
def s4_11_no_dispatch_to_offline():
    fresh(base_fixture(prep=0, rest_loc=(0, 0), courier_loc=(0, 0),
                       couriers=[courier("c1", (0, 0)),
                                 courier("c2", (0, 0), tok=CTOK2)]))
    s, p, r = report("c1", {"event": "offline", "at": 0}, key="f1")
    st(s, 200, "c1 offline")
    s, p, r = place(order_body(0, dropoff=(10, 0)), key="o1")
    st(s, 201, "place")
    oid = field(p["order"], "order_id")
    eq(field(p["order"], "courier_id"), "c2", "order dispatched to c2, not offline c1")
    ds = field(p, "dispatches")
    cids = [d["courier_id"] for d in ds if d["order_id"] == oid]
    eq(len(cids), 1, "order dispatched to exactly one courier")


# ---- S4.12 offline response shape + route ----------------------------------
@check("S4.12")
def s4_12_offline_response_shape():
    fresh(base_fixture(prep=0, rest_loc=(0, 0), courier_loc=(0, 0), capacity=2))
    s, p, r = place(order_body(0, dropoff=(10, 0)), key="o1")
    st(s, 201, "place o1")
    o1 = field(p["order"], "order_id")
    report("c1", {"event": "picked_up", "order_id": o1, "at": 0}, key="pk")
    s, p, r = place(order_body(0, dropoff=(20, 0)), key="o2")
    st(s, 201, "place o2")
    s, p, r = report("c1", {"event": "offline", "at": 100}, key="f1")
    st(s, 200, "offline")
    ok("courier" in p and "dispatches" in p and "routes" in p,
       "offline response has courier/dispatches/routes")
    for rt in field(p, "routes"):
        if rt["courier_id"] == "c1":
            acts = [s["order_id"] for s in rt["stops"]]
            ok(all(oid == o1 for oid in acts), "c1 route holds only kept order o1 stops")


# ---- S4.13 undo validation + refusal order ---------------------------------
@check("S4.13")
def s4_13_undo_refusals():
    fresh(base_fixture(prep=0, rest_loc=(0, 0), courier_loc=(0, 0)))
    s, p, r = report("c1", {"event": "undo", "order_id": "o1", "at": 0}, key="u1")
    st(s, 409, "undo with no report -> 409")
    eq(field(p["error"], "code"), "wrong_state", "wrong_state")
    s, p, r = tick({"at": 5000}, key="t1")
    st(s, 200, "tick")
    s, p, r = report("c1", {"event": "undo", "order_id": "o1", "at": 100}, key="u2")
    st(s, 409, "undo below highest at -> 409")
    eq(field(p["error"], "code"), "stale_time", "stale_time (before wrong_state)")


@check("S4.13")
def s4_13_undo_wrong_order():
    fresh(base_fixture(prep=0, rest_loc=(0, 0), courier_loc=(0, 0)))
    s, p, r = place(order_body(0, dropoff=(10, 0)), key="o1")
    st(s, 201, "place")
    oid = field(p["order"], "order_id")
    report("c1", {"event": "picked_up", "order_id": oid, "at": 0}, key="pk")
    s, p, r = report("c1", {"event": "undo", "order_id": "other", "at": 100}, key="u1")
    st(s, 409, "undo wrong order -> 409")
    eq(field(p["error"], "code"), "wrong_order", "wrong_order")


# ---- S4.14 undo restores a delivered order ---------------------------------
@check("S4.14")
def s4_14_undo_delivered_restore():
    fresh(base_fixture(prep=0, rest_loc=(0, 0), courier_loc=(0, 0)))
    s, p, r = place(order_body(0, dropoff=(10, 0), price=8400), key="o1")
    st(s, 201, "place")
    oid = field(p["order"], "order_id")
    report("c1", {"event": "picked_up", "order_id": oid, "at": 0}, key="pk")
    s, p, r = report("c1", {"event": "delivered", "order_id": oid, "at": 200}, key="dl")
    st(s, 200, "delivered")
    s, p, r = get("/couriers/c1", OPSTOK)
    eq(field(p, "delivered_count"), 1, "delivered_count 1 after deliver")
    s, p, r = get("/ledger", OPSTOK)
    eq(len(field(p, "entries")), 1, "one ledger entry after deliver")
    s, p, r = report("c1", {"event": "undo", "order_id": oid, "at": 300}, key="u1")
    st(s, 200, "undo delivered")
    s, p, r = get("/orders/%s" % oid, OPSTOK)
    eq(field(p, "delivered_at"), None, "delivered_at null again")
    eq(field(p, "status"), "picked_up", "order back to picked_up (held again)")
    eq(field(p, "courier_id"), "c1", "order held by courier again")
    s, p, r = get("/couriers/c1", OPSTOK)
    eq(field(p, "delivered_count"), 0, "delivered_count decremented")
    ok(oid in field(p, "order_ids"), "order back in order_ids")
    s, p, r = get("/ledger", OPSTOK)
    eq(len(field(p, "entries")), 0, "ledger entry removed")
    s, p, r = get("/summary", OPSTOK)
    eq(field(p, "delivered"), 0, "summary delivered 0")


# ---- S4.15 undo removes pay + restores location ----------------------------
@check("S4.15")
def s4_15_undo_restores_location():
    fresh(base_fixture(prep=0, rest_loc=(0, 0), courier_loc=(0, 0)))
    s, p, r = place(order_body(0, dropoff=(10, 0), price=8400), key="o1")
    st(s, 201, "place")
    oid = field(p["order"], "order_id")
    report("c1", {"event": "picked_up", "order_id": oid, "at": 0}, key="pk")
    report("c1", {"event": "delivered", "order_id": oid, "at": 200}, key="dl")
    s, p, r = get("/couriers/c1", OPSTOK)
    eq(field(p, "location"), {"x": 10, "y": 0}, "located at dropoff after deliver")
    s, p, r = report("c1", {"event": "undo", "order_id": oid, "at": 300}, key="u1")
    st(s, 200, "undo")
    s, p, r = get("/couriers/c1", OPSTOK)
    eq(field(p, "location"), {"x": 0, "y": 0}, "location restored to pre-report")


# ---- S4.16 undo frees orders dispatched in/since that report ---------------
@check("S4.16")
def s4_16_undo_frees_later_dispatches():
    fresh(base_fixture(prep=0, rest_loc=(0, 0), courier_loc=(0, 0), capacity=2))
    s, p, r = place(order_body(0, dropoff=(10, 0)), key="o1")
    st(s, 201, "place o1")
    o1 = field(p["order"], "order_id")
    report("c1", {"event": "picked_up", "order_id": o1, "at": 0}, key="pk")
    s, p, r = place(order_body(0, dropoff=(20, 0)), key="o2")
    st(s, 201, "place o2")
    o2 = field(p["order"], "order_id")
    eq(field(p["order"], "courier_id"), "c1", "o2 dispatched to c1")
    s, p, r = report("c1", {"event": "undo", "order_id": o1, "at": 100}, key="u1")
    st(s, 200, "undo picked_up")
    s, p, r = get("/orders/%s" % o2, OPSTOK)
    eq(field(p, "status"), "placed", "o2 back to placed")
    eq(field(p, "courier_id"), None, "o2 courier null")


# ---- S4.17 undo: courier on its way again, departs at undo's at ------------
@check("S4.17")
def s4_17_undo_redeparture():
    fresh(base_fixture(prep=0, rest_loc=(10, 0), courier_loc=(0, 0)))
    s, p, r = place(order_body(0, dropoff=(20, 0)), key="o1")
    st(s, 201, "place")
    oid = field(p["order"], "order_id")
    report("c1", {"event": "picked_up", "order_id": oid, "at": 200}, key="pk")
    s, p, r = report("c1", {"event": "undo", "order_id": oid, "at": 500}, key="u1")
    st(s, 200, "undo")
    s, p, r = get("/couriers/c1", OPSTOK)
    rt = field(p, "route")
    ok(len(rt) >= 1 and rt[0]["order_id"] == oid and rt[0]["action"] == "pickup",
       "new route starts with the undone pickup stop")
    s, p, r = get("/orders/%s" % oid, OPSTOK)
    eq(field(p, "eta"), 500 + 200 + 200, "eta departs at undo's at 500")


# ---- S4.18 as_of: undone stop never made -----------------------------------
@check("S4.18")
def s4_18_undo_asof():
    fresh(base_fixture(prep=0, rest_loc=(0, 0), courier_loc=(0, 0)))
    s, p, r = place(order_body(0, dropoff=(10, 0)), key="o1")
    st(s, 201, "place")
    oid = field(p["order"], "order_id")
    report("c1", {"event": "picked_up", "order_id": oid, "at": 100}, key="pk")
    report("c1", {"event": "delivered", "order_id": oid, "at": 200}, key="dl")
    s, p, r = report("c1", {"event": "undo", "order_id": oid, "at": 300}, key="u1")
    st(s, 200, "undo")
    s, p, r = get("/orders/%s?as_of=250" % oid, OPSTOK)
    eq(field(p, "delivered_at"), None, "as_of: delivered stop never made")
    s, p, r = get("/orders/%s?as_of=50" % oid, OPSTOK)
    eq(field(p, "picked_up_at"), None, "as_of before pickup: picked_up_at null")


# ---- S4.19 undo response shape ---------------------------------------------
@check("S4.19")
def s4_19_undo_response_shape():
    fresh(base_fixture(prep=0, rest_loc=(0, 0), courier_loc=(0, 0)))
    s, p, r = place(order_body(0, dropoff=(10, 0)), key="o1")
    st(s, 201, "place")
    oid = field(p["order"], "order_id")
    report("c1", {"event": "picked_up", "order_id": oid, "at": 0}, key="pk")
    s, p, r = report("c1", {"event": "undo", "order_id": oid, "at": 100}, key="u1")
    st(s, 200, "undo")
    ok("courier" in p and "dispatches" in p and "routes" in p,
       "undo response has courier/dispatches/routes")


# ---- S4.20 second_restaurant_id validation ---------------------------------
@check("S4.20")
def s4_20_second_restaurant_validation():
    fresh(two_rest(rest1=(0, 0), rest2=(0, 0)))
    s, p, r = place(order_body(0, second="r2"), key="o1")
    st(s, 201, "valid second_restaurant_id accepted")
    eq(field(p["order"], "second_restaurant_id"), "r2", "second_restaurant_id r2")
    s, p, r = place(order_body(0, second="r1"), key="o2")
    st(s, 422, "second == restaurant_id -> 422")
    s, p, r = place(order_body(0, second="nope"), key="o3")
    st(s, 422, "unknown second restaurant -> 422")
    s, p, r = place(order_body(0, second=7), key="o4")
    st(s, 422, "non-string second_restaurant_id -> 422")


# ---- S4.21 order fields + as_of --------------------------------------------
@check("S4.21")
def s4_21_second_restaurant_fields():
    fresh(base_fixture(prep=0))
    s, p, r = place(order_body(0, dropoff=(10, 0)), key="o1")
    st(s, 201, "place one-restaurant")
    eq(field(p["order"], "second_restaurant_id"), None, "second_restaurant_id null")
    eq(field(p["order"], "second_ready_at"), None, "second_ready_at null")
    eq(field(p["order"], "second_picked_up_at"), None, "second_picked_up_at null")
    fresh(two_rest(rest1=(0, 0), rest2=(5, 0), prep1=0, prep2=0))
    s, p, r = place(order_body(0, second="r2"), key="o2")
    st(s, 201, "place two-restaurant")
    eq(field(p["order"], "second_restaurant_id"), "r2", "second_restaurant_id set")
    eq(field(p["order"], "second_ready_at"), 0, "second_ready_at = 0")
    eq(field(p["order"], "second_picked_up_at"), None, "second_picked_up_at null")


# ---- S4.22 second_ready_at = placed_at + prep(second) or scheduled ---------
@check("S4.22")
def s4_22_second_ready_at():
    fresh(two_rest(rest1=(0, 0), rest2=(5, 0), prep1=600, prep2=400))
    s, p, r = place(order_body(0, second="r2"), key="o1")
    st(s, 201, "place")
    eq(field(p["order"], "second_ready_at"), 400, "second_ready_at = 0 + prep2 = 400")
    s, p, r = place(order_body(0, second="r2", scheduled_for=800), key="o2")
    st(s, 201, "place scheduled")
    eq(field(p["order"], "second_ready_at"), 800, "scheduled second_ready_at = 800")
    s, p, r = place(order_body(0, second="r2", scheduled_for=500), key="o3")
    st(s, 422, "scheduled_for below first prep -> 422")


# ---- S4.23 ready = max; promised_by two legs -------------------------------
@check("S4.23")
def s4_23_promised_by():
    fresh(two_rest(rest1=(0, 0), rest2=(5, 0), prep1=600, prep2=0))
    s, p, r = place(order_body(0, second="r2", dropoff=(10, 0)), key="o1")
    st(s, 201, "place")
    o = field(p, "order")
    eq(field(o, "ready_at"), 600, "ready_at = 600")
    eq(field(o, "second_ready_at"), 0, "second_ready_at = 0")
    eq(field(o, "promised_by"), 600 + 20 * 5 + 20 * 5 + 900,
       "promised_by = ready + two legs + 900")


# ---- S4.24 three stops, dropoff after both ---------------------------------
@check("S4.24")
def s4_24_three_stops():
    fresh(two_rest(rest1=(0, 0), rest2=(5, 0), prep1=0, prep2=0))
    s, p, r = place(order_body(0, second="r2", dropoff=(10, 0)), key="o1")
    st(s, 201, "place two-restaurant")
    oid = field(p["order"], "order_id")
    s, p, r = get("/couriers/c1", OPSTOK)
    rt = field(p, "route")
    acts = [(s["order_id"], s["action"]) for s in rt]
    eq(acts, [(oid, "pickup"), (oid, "second_pickup"), (oid, "dropoff")],
       "route = pickup, second_pickup, dropoff")


# ---- S4.25 picked_up / second_picked_up events -----------------------------
@check("S4.25")
def s4_25_second_picked_up():
    fresh(two_rest(rest1=(0, 0), rest2=(5, 0), prep1=0, prep2=0))
    s, p, r = place(order_body(0, second="r2", dropoff=(10, 0)), key="o1")
    st(s, 201, "place")
    oid = field(p["order"], "order_id")
    s, p, r = report("c1", {"event": "picked_up", "order_id": oid, "at": 0}, key="pk")
    st(s, 200, "picked_up")
    eq(field(p["courier"], "location"), {"x": 0, "y": 0}, "courier at r1 after picked_up")
    s, p, r = report("c1", {"event": "second_picked_up", "order_id": oid, "at": 0},
                     key="pk2")
    st(s, 200, "second_picked_up")
    eq(field(p["courier"], "location"), {"x": 5, "y": 0},
       "courier at r2 after second_picked_up")


@check("S4.25")
def s4_25_second_picked_up_not_ready():
    fresh(two_rest(rest1=(0, 0), rest2=(5, 0), prep1=0, prep2=600))
    s, p, r = place(order_body(0, second="r2", dropoff=(10, 0)), key="o1")
    st(s, 201, "place")
    oid = field(p["order"], "order_id")
    report("c1", {"event": "picked_up", "order_id": oid, "at": 0}, key="pk")
    # second_ready_at = 600; second_picked_up at 0 < 600 -> not_ready
    s, p, r = report("c1", {"event": "second_picked_up", "order_id": oid, "at": 0},
                     key="pk2")
    st(s, 409, "second_picked_up before second_ready_at -> 409")
    eq(field(p["error"], "code"), "not_ready", "not_ready")


# ---- S4.26 status rules ----------------------------------------------------
@check("S4.26")
def s4_26_status_rules():
    fresh(two_rest(rest1=(0, 0), rest2=(5, 0), prep1=0, prep2=0))
    s, p, r = place(order_body(0, second="r2", dropoff=(10, 0)), key="o1")
    st(s, 201, "place")
    oid = field(p["order"], "order_id")
    eq(field(p["order"], "status"), "dispatched", "dispatched before pickups")
    report("c1", {"event": "picked_up", "order_id": oid, "at": 0}, key="pk")
    s, p, r = get("/orders/%s" % oid, OPSTOK)
    eq(field(p, "status"), "dispatched", "still dispatched after one pickup")
    eq(field(p, "picked_up_at"), 0, "picked_up_at set")
    eq(field(p, "second_picked_up_at"), None, "second_picked_up_at null")
    report("c1", {"event": "second_picked_up", "order_id": oid, "at": 0}, key="pk2")
    s, p, r = get("/orders/%s" % oid, OPSTOK)
    eq(field(p, "status"), "picked_up", "picked_up once both pickups reported")


@check("S4.26")
def s4_26_one_pickup_cancel_offline():
    fresh(two_rest(rest1=(0, 0), rest2=(5, 0), prep1=0, prep2=0))
    s, p, r = place(order_body(0, second="r2", dropoff=(10, 0)), key="o1")
    st(s, 201, "place")
    oid = field(p["order"], "order_id")
    report("c1", {"event": "picked_up", "order_id": oid, "at": 0}, key="pk")
    s, p, r = cancel(oid, {"at": 100}, key="c1")
    st(s, 409, "cancel after one pickup -> 409 too_late")
    s, p, r = report("c1", {"event": "offline", "at": 200}, key="f1")
    st(s, 200, "offline")
    s, p, r = get("/orders/%s" % oid, OPSTOK)
    eq(field(p, "courier_id"), "c1", "courier keeps order with one pickup")


# ---- S4.27 two-restaurant money --------------------------------------------
@check("S4.27")
def s4_27_money():
    fresh(two_rest(rest1=(0, 0), rest2=(0, 0), prep1=0, prep2=0))
    s, p, r = place(order_body(0, second="r2", dropoff=(10, 0), price=8400), key="o1")
    st(s, 201, "place")
    oid = field(p["order"], "order_id")
    report("c1", {"event": "picked_up", "order_id": oid, "at": 0}, key="pk")
    report("c1", {"event": "second_picked_up", "order_id": oid, "at": 0}, key="pk2")
    s, p, r = report("c1", {"event": "delivered", "order_id": oid, "at": 100}, key="dl")
    st(s, 200, "delivered two-restaurant order")
    s, p, r = get("/ledger", OPSTOK)
    entries = field(p, "entries")
    eq(len(entries), 1, "one ledger entry")
    e = entries[0]
    eq(field(e, "restaurant_id"), "r1", "restaurant_id r1")
    eq(field(e, "second_restaurant_id"), "r2", "second_restaurant_id r2")
    eq(field(e, "restaurant"), 2940, "first restaurant part = 2940")
    eq(field(e, "second_restaurant"), 2940, "second restaurant part = 2940")
    eq(field(e, "courier"), 700, "courier = min(600+pay=100, 2520) = 700")
    eq(field(e, "platform"), 1820, "platform = 8400-5880-700 = 1820")
    eq(field(e, "restaurant") + field(e, "second_restaurant")
       + field(e, "courier") + field(e, "platform"), 8400, "parts sum to price")
    s, p, r = get("/summary", OPSTOK)
    eq(field(p, "restaurant_total"), 5880, "restaurant_total sums both parts")


# ---- S4.29 console (light) --------------------------------------------------
@check("S4.29")
def s4_29_console():
    rr = urllib.request.Request(BASE + "/console")
    try:
        with urllib.request.urlopen(rr, timeout=8.0) as resp:
            status = resp.status
            html = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        status = e.code
        html = e.read().decode("utf-8", "replace")
    except Exception:
        status, html = None, ""
    st(status, 200, "GET /console")
    ok("cancelled" in html, "console references the cancelled option")
    ok("summary-cancelled" in html, "console references summary-cancelled")
    ok("second_pickup" in html, "console references second_pickup")


# ---- S4.30 starting policy (observable rules) ------------------------------
@check("S4.30")
def s4_30_offline_plan_takes_no_new_order():
    fresh(base_fixture(prep=0, rest_loc=(0, 0), courier_loc=(0, 0),
                       couriers=[courier("c1", (0, 0)),
                                 courier("c2", (0, 0), tok=CTOK2)]))
    report("c1", {"event": "offline", "at": 0}, key="f1")
    for i in range(3):
        s, p, r = place(order_body(0, dropoff=(10 + i, 0)), key="o%d" % i)
        st(s, 201, "place o%d" % i)
        eq(field(p["order"], "courier_id"), "c2", "new order goes to c2, never offline c1")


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
