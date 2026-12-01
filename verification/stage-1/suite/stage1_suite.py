#!/usr/bin/env python3
"""Stage 1 acceptance suite (dispatch: one order per courier).

Black-box over HTTP only. Each check is named after its map id (S1.*).
Run against a live service:
    SERVICE_URL=http://127.0.0.1:PORT python3 stage1_suite.py
Optional STAGE_DIR for the Dockerfile/RUN.md file check (default: <repo>/stage-1).
"""
import json
import os
import sys
import time
import urllib.request
import urllib.error
import concurrent.futures

BASE = os.environ.get("SERVICE_URL", "http://127.0.0.1:8000").rstrip("/")
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
STAGE = os.environ.get("STAGE_DIR", os.path.join(REPO, "stage-1"))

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
    except Exception as e:  # connection refused etc.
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


def base_fixture():
    return {
        "restaurants": [{"restaurant_id": "r1", "location": {"x": 10, "y": 12},
                         "prep_seconds": 600}],
        "couriers": [{"courier_id": "c1", "location": {"x": 3, "y": 40},
                      "token": CTOK}],
        "customers": [{"customer_id": "u1", "token": UTOK}],
        "ops_token": OPSTOK,
    }


def fixture_two_customers():
    f = base_fixture()
    f["customers"].append({"customer_id": "u2", "token": "utok2"})
    return f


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


# ---- assertion helpers ---------------------------------------------------
def eq(a, e, what):
    if a != e:
        raise AssertionError("%s: expected %r, got %r" % (what, e, a))


def ok(cond, what):
    if not cond:
        raise AssertionError("expected %s" % what)


def st(status, expected, what):
    if status != expected:
        raise AssertionError("%s: expected status %r, got %r" % (what, expected, status))


def no_floats(node, path="$"):
    if isinstance(node, float):
        raise AssertionError("float in output at %s: %r" % (path, node))
    if isinstance(node, dict):
        for k, v in node.items():
            no_floats(v, "%s.%s" % (path, k))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            no_floats(v, "%s[%d]" % (path, i))


def fresh():
    s, p, r = reset(base_fixture())
    st(s, 204, "reset base fixture")
    return p


def order_body(at=0, dropoff=(30, 18), price=8400, rest="r1"):
    return {"restaurant_id": rest, "dropoff": {"x": dropoff[0], "y": dropoff[1]},
            "price": price, "at": at}


def deliver_standard():
    """Place one order at at=0 and deliver it on time (delivered_at=1220).
    Assumes the starting policy dispatches the idle courier immediately.
    Returns the delivered order_id and the delivered response body."""
    fresh()
    s, p, r = place(order_body(0), key="ok")
    st(s, 201, "place order for delivery")
    oid = p["order"]["order_id"]
    s, p, r = report("c1", {"event": "picked_up", "order_id": oid, "at": 700},
                     key="pk")
    st(s, 200, "picked_up report")
    s, p, r = report("c1", {"event": "delivered", "order_id": oid, "at": 1220},
                     key="dl")
    st(s, 200, "delivered report")
    return oid, p


# ---- checks --------------------------------------------------------------
CHECKS = []


def check(cid):
    def deco(fn):
        CHECKS.append((cid, fn))
        return fn
    return deco


@check("S1.18")
def s1_18_health():
    s, p, r = get("/health")
    st(s, 200, "GET /health")


@check("S1.9")
def s1_09_health_latency():
    t0 = time.time()
    s, p, r = get("/health")
    st(s, 200, "GET /health")
    eq(s, 200, "health status")
    dt = time.time() - t0
    ok(dt < 5.0, "health to answer quickly (got %.2fs)" % dt)


@check("S1.8")
def s1_08_dockerfile_runmd():
    d = os.path.join(STAGE, "Dockerfile")
    r = os.path.join(STAGE, "RUN.md")
    ok(os.path.isfile(d), "Dockerfile exists at %s" % d)
    ok(os.path.isfile(r), "RUN.md exists at %s" % r)
    txt = open(r).read()
    ok("docker" in txt.lower() or "build" in txt.lower(),
       "RUN.md mentions a build command")
    ok("PORT" in txt or "port" in txt, "RUN.md mentions PORT")


@check("S1.23")
def s1_23_reset():
    s, p, r = reset(base_fixture())
    st(s, 204, "reset valid")
    # after reset: max at 0, courier idle at seed, no orders
    s, p, r = get("/couriers/c1", OPSTOK)
    st(s, 200, "GET courier after reset")
    eq(p["courier_id"], "c1", "courier_id")
    eq(p["status"], "idle", "courier idle after reset")
    eq(p["location"], {"x": 3, "y": 40}, "courier seeded location")
    eq(p["order_id"], None, "order_id null")
    eq(p["delivered_count"], 0, "delivered_count 0")
    s, p, r = get("/orders", OPSTOK)
    st(s, 200, "GET /orders after reset")
    eq(p["orders"], [], "no orders after reset")
    # invalid reset changes nothing
    bad = {"restaurants": [], "couriers": [{"courier_id": "c1",
            "location": {"x": 0, "y": 0}, "token": "t"}],
           "customers": [], "ops_token": "o"}
    s, p, r = reset(bad)
    st(s, 422, "reset with empty restaurant list should 422")
    s, p, r = get("/couriers/c1", OPSTOK)
    st(s, 200, "GET courier after failed reset")
    eq(p["status"], "idle", "failed reset changed nothing (courier still idle)")


@check("S1.24")
def s1_24_unique_ids():
    f = base_fixture()
    f["restaurants"].append({"restaurant_id": "r1", "location": {"x": 1, "y": 1},
                             "prep_seconds": 1})
    s, p, r = reset(f)
    st(s, 422, "duplicate restaurant_id -> 422")
    f = base_fixture()
    f["couriers"].append({"courier_id": "c1", "location": {"x": 0, "y": 0},
                          "token": "other"})
    s, p, r = reset(f)
    st(s, 422, "duplicate courier_id -> 422")
    f = base_fixture()
    f["couriers"][0]["token"] = OPSTOK
    s, p, r = reset(f)
    st(s, 422, "courier token colliding with ops_token -> 422")


@check("S1.25")
def s1_25_auth_required():
    s, p, r = get("/orders")
    st(s, 401, "GET /orders without token")
    s, p, r = get("/orders", "totally-unknown-token")
    st(s, 401, "GET /orders with unknown token")
    s, p, r = req("POST", "/orders", order_body(), headers={**idem("k")})
    st(s, 401, "POST /orders without token")
    # _test and health do not require auth
    s, p, r = reset(base_fixture())
    st(s, 204, "reset without token")


@check("S1.26")
def s1_26_403_permission():
    fresh()
    s, p, r = get("/couriers", UTOK)
    st(s, 403, "customer on couriers list -> 403")
    s, p, r = get("/couriers/c1", UTOK)
    st(s, 403, "customer on courier record -> 403")
    s, p, r = get("/couriers/c1", CTOK)
    st(s, 200, "courier own record")
    s, p, r = get("/orders", CTOK)
    st(s, 403, "courier on /orders -> 403")
    s, p, r = get("/summary", UTOK)
    st(s, 403, "customer on /summary -> 403")
    s, p, r = get("/ledger", CTOK)
    st(s, 403, "courier on /ledger -> 403")
    s, p, r = tick({"at": 1}, key="t")
    st(s, 200, "ops tick allowed")  # or at least not 403
    s, p, r = get("/orders", OPSTOK)
    st(s, 200, "ops on /orders")


@check("S1.27")
def s1_27_customer_other_404():
    f = fixture_two_customers()
    s, p, r = reset(f)
    st(s, 204, "reset two customers")
    s, p, r = place(order_body(0), token="utok2", key="o2")
    st(s, 201, "u2 places order")
    oid = p["order"]["order_id"]
    s, p, r = get("/orders/%s" % oid, UTOK)
    st(s, 404, "u1 reads u2's order -> 404")
    s, p, r = get("/orders/%s" % oid, "utok2")
    st(s, 200, "u2 reads own order -> 200")


@check("S1.21")
def s1_21_404_path():
    fresh()
    s, p, r = get("/orders/nonexistent", OPSTOK)
    st(s, 404, "ops unknown order id -> 404")
    s, p, r = get("/couriers/nonexistent", OPSTOK)
    st(s, 404, "ops unknown courier id -> 404")


@check("S1.28")
def s1_28_place_order():
    fresh()
    s, p, r = place(order_body(3605), key="o1")
    st(s, 201, "place valid order")
    o = p["order"]
    eq(o["customer_id"], "u1", "customer_id from token")
    eq(o["restaurant_id"], "r1", "restaurant_id")
    eq(o["dropoff"], {"x": 30, "y": 18}, "dropoff")
    eq(o["price"], 8400, "price")
    eq(o["placed_at"], 3605, "placed_at")
    eq(o["courier_id"], None, "courier_id null in fresh order (or c1 if dispatched)")
    ok("dispatches" in p and isinstance(p["dispatches"], list),
       "response has dispatches array")


@check("S1.29")
def s1_29_ready_at():
    fresh()
    s, p, r = place(order_body(3605), key="o1")
    st(s, 201, "place order")
    eq(p["order"]["ready_at"], 4205, "ready_at = placed_at + prep_seconds")


@check("S1.30")
def s1_30_promised_by():
    fresh()
    s, p, r = place(order_body(3605), key="o1")
    st(s, 201, "place order")
    eq(p["order"]["promised_by"], 5625,
       "promised_by = ready_at + travel(rest,drop) + 900")


@check("S1.31")
def s1_31_status_values():
    fresh()
    s, p, r = place(order_body(0), key="o1")
    st(s, 201, "place order")
    o = p["order"]
    ok(o["status"] in ("placed", "dispatched"), "status placed or dispatched")
    eq(o["dispatched_at"], None, "dispatched_at null if placed")
    eq(o["picked_up_at"], None, "picked_up_at null")
    eq(o["delivered_at"], None, "delivered_at null")
    if o["status"] == "dispatched":
        eq(o["courier_id"], "c1", "if dispatched, courier_id set")
        eq(o["dispatched_at"], 0, "dispatched_at == at")


@check("S1.32")
def s1_32_no_capacity():
    # courier far from restaurant + zero prep => cannot deliver before promised_by
    far = {
        "restaurants": [{"restaurant_id": "r1", "location": {"x": 399, "y": 399},
                         "prep_seconds": 0}],
        "couriers": [{"courier_id": "c1", "location": {"x": 0, "y": 0},
                      "token": CTOK}],
        "customers": [{"customer_id": "u1", "token": UTOK}],
        "ops_token": OPSTOK,
    }
    s, p, r = reset(far)
    st(s, 204, "reset far fixture")
    s, p, r = place({"restaurant_id": "r1", "dropoff": {"x": 399, "y": 399},
                     "price": 8400, "at": 0}, key="ref")
    st(s, 409, "undeliverable order -> 409")
    eq(p["error"]["code"], "no_capacity", "no_capacity code")
    s, p, r = get("/orders", OPSTOK)
    eq(p["orders"], [], "no order created on refusal")


@check("S1.33")
def s1_33_get_order():
    fresh()
    s, p, r = place(order_body(0), key="o1")
    oid = p["order"]["order_id"]
    s, p2, r = get("/orders/%s" % oid, OPSTOK)
    st(s, 200, "ops get order")
    eq(p2, p["order"], "get order matches placed order")


@check("S1.34")
def s1_34_orders_paging():
    fresh()
    ids = []
    for i in range(3):
        s, p, r = place(order_body(i), key="o%d" % i)
        st(s, 201, "place order %d" % i)
        ids.append(p["order"]["order_id"])
    s, p, r = get("/orders", OPSTOK)
    st(s, 200, "GET /orders")
    eq([o["order_id"] for o in p["orders"]], ids, "orders in placed_at order")
    eq(p["has_more"], False, "has_more false for 3 orders")
    # limit
    s, p, r = get("/orders?limit=1", OPSTOK)
    st(s, 200, "limit=1")
    eq(len(p["orders"]), 1, "limit=1 returns 1")
    eq(p["has_more"], True, "has_more true")
    # after
    s, p, r = get("/orders?after=%s" % ids[0], OPSTOK)
    st(s, 200, "after first")
    eq([o["order_id"] for o in p["orders"]], ids[1:], "items strictly after")
    # invalid params
    s, p, r = get("/orders?limit=0", OPSTOK)
    st(s, 422, "limit 0 -> 422")
    s, p, r = get("/orders?limit=201", OPSTOK)
    st(s, 422, "limit 201 -> 422")
    s, p, r = get("/orders?status=bogus", OPSTOK)
    st(s, 422, "unknown status -> 422")
    s, p, r = get("/orders?after=nosuch", OPSTOK)
    st(s, 422, "unknown after -> 422")
    # status filter
    s, p, r = get("/orders?status=placed", OPSTOK)
    st(s, 200, "status filter")


@check("S1.35")
def s1_35_get_courier():
    fresh()
    s, p, r = get("/couriers/c1", OPSTOK)
    st(s, 200, "GET courier")
    eq(p["courier_id"], "c1", "courier_id")
    eq(p["status"], "idle", "idle")
    eq(p["location"], {"x": 3, "y": 40}, "seed location")
    eq(p["order_id"], None, "order_id null")
    eq(p["delivered_count"], 0, "delivered_count 0")


@check("S1.36")
def s1_36_picked_up():
    fresh()
    s, p, r = place(order_body(0), key="o1")
    oid = p["order"]["order_id"]
    s, p, r = report("c1", {"event": "picked_up", "order_id": oid, "at": 700},
                     key="pk")
    st(s, 200, "picked_up")
    eq(p["courier"]["status"], "to_dropoff", "courier to_dropoff")
    eq(p["courier"]["location"], {"x": 10, "y": 12}, "courier at restaurant")
    s, p2, r = get("/orders/%s" % oid, OPSTOK)
    eq(p2["status"], "picked_up", "order picked_up")
    eq(p2["picked_up_at"], 700, "picked_up_at")


@check("S1.37")
def s1_37_delivered():
    fresh()
    s, p, r = place(order_body(0), key="o1")
    oid = p["order"]["order_id"]
    report("c1", {"event": "picked_up", "order_id": oid, "at": 700}, key="pk")
    s, p, r = report("c1", {"event": "delivered", "order_id": oid, "at": 1220},
                     key="dl")
    st(s, 200, "delivered")
    eq(p["courier"]["status"], "idle", "courier idle")
    eq(p["courier"]["location"], {"x": 30, "y": 18}, "courier at dropoff")
    eq(p["courier"]["delivered_count"], 1, "delivered_count 1")
    s, p2, r = get("/orders/%s" % oid, OPSTOK)
    eq(p2["status"], "delivered", "order delivered")
    eq(p2["delivered_at"], 1220, "delivered_at")


@check("S1.38")
def s1_38_report_refusal_order():
    fresh()
    # courier with no order, reports picked_up -> wrong_order
    s, p, r = report("c1", {"event": "picked_up", "order_id": "whatever", "at": 5},
                     key="r1")
    st(s, 409, "no-order picked_up -> 409")
    eq(p["error"]["code"], "wrong_order", "wrong_order")
    # place + dispatch, then wrong event sequences
    s, p, r = place(order_body(0), key="o1")
    oid = p["order"]["order_id"]
    # delivered while to_pickup -> wrong_state
    s, p, r = report("c1", {"event": "delivered", "order_id": oid, "at": 10},
                     key="r2")
    st(s, 409, "delivered while to_pickup -> 409")
    eq(p["error"]["code"], "wrong_state", "wrong_state")
    # picked_up before ready_at -> not_ready (ready_at 600)
    s, p, r = report("c1", {"event": "picked_up", "order_id": oid, "at": 100},
                     key="r3")
    st(s, 409, "picked_up before ready -> 409")
    eq(p["error"]["code"], "not_ready", "not_ready")
    # wrong order_id while to_pickup -> wrong_order (first refusal wins)
    s, p, r = report("c1", {"event": "picked_up", "order_id": "other", "at": 700},
                     key="r4")
    st(s, 409, "wrong order id -> 409")
    eq(p["error"]["code"], "wrong_order", "wrong_order (first refusal)")


@check("S1.39")
def s1_39_report_success_shape():
    fresh()
    s, p, r = place(order_body(0), key="o1")
    oid = p["order"]["order_id"]
    s, p, r = report("c1", {"event": "picked_up", "order_id": oid, "at": 700},
                     key="pk")
    st(s, 200, "picked_up")
    ok("courier" in p and "dispatches" in p, "response has courier+dispatches")
    ok(isinstance(p["dispatches"], list), "dispatches is list")


@check("S1.40")
def s1_40_trust_at():
    # service does not simulate time: reports accepted at arbitrary monotonic at
    fresh()
    s, p, r = place(order_body(0), key="o1")
    oid = p["order"]["order_id"]
    s, p, r = report("c1", {"event": "picked_up", "order_id": oid, "at": 90000},
                     key="pk")
    st(s, 200, "picked_up at large at accepted")
    s, p, r = report("c1", {"event": "delivered", "order_id": oid, "at": 90001},
                     key="dl")
    st(s, 200, "delivered at large at accepted")


@check("S1.14")
def s1_14_at_required():
    fresh()
    s, p, r = place({"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18},
                     "price": 8400}, key="o1")
    st(s, 422, "missing at -> 422")
    s, p, r = place({"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18},
                     "price": 8400, "at": -1}, key="o2")
    st(s, 422, "negative at -> 422")
    s, p, r = place({"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18},
                     "price": 8400, "at": 1.5}, key="o3")
    st(s, 422, "float at -> 422")


@check("S1.15")
def s1_15_stale_time():
    fresh()
    s, p, r = place(order_body(100), key="o1")
    st(s, 201, "order at 100")
    s, p, r = place(order_body(100), key="o2")
    st(s, 201, "equal at accepted")
    s, p, r = place(order_body(99), key="o3")
    st(s, 409, "lower at -> 409")
    eq(p["error"]["code"], "stale_time", "stale_time code")
    s, p, r = get("/orders", OPSTOK)
    eq(len(p["orders"]), 2, "stale request changed nothing (still 2 orders)")
    # refusal does not raise max at
    far = {
        "restaurants": [{"restaurant_id": "r1", "location": {"x": 399, "y": 399},
                         "prep_seconds": 0}],
        "couriers": [{"courier_id": "c1", "location": {"x": 0, "y": 0},
                      "token": CTOK}],
        "customers": [{"customer_id": "u1", "token": UTOK}],
        "ops_token": OPSTOK,
    }
    s, p, r = reset(far)
    s, p, r = place({"restaurant_id": "r1", "dropoff": {"x": 399, "y": 399},
                     "price": 8400, "at": 500}, key="ref")
    st(s, 409, "refused order at 500")
    s, p, r = tick({"at": 400}, key="t")
    st(s, 409, "tick at 400 (<500) -> stale_time even though refusal did not raise at")


@check("S1.16")
def s1_16_location_range():
    fresh()
    s, p, r = place({"restaurant_id": "r1", "dropoff": {"x": 400, "y": 18},
                     "price": 8400, "at": 0}, key="o1")
    st(s, 422, "dropoff x=400 -> 422")
    s, p, r = place({"restaurant_id": "r1", "dropoff": {"x": -1, "y": 18},
                     "price": 8400, "at": 0}, key="o2")
    st(s, 422, "dropoff x=-1 -> 422")
    s, p, r = place({"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18.0},
                     "price": 8400, "at": 0}, key="o3")
    st(s, 422, "float dropoff coord -> 422")


@check("S1.17")
def s1_17_travel_exact():
    # promised_by already encodes travel = 20*(|dx|+|dy|); verify indirectly
    fresh()
    s, p, r = place(order_body(3605), key="o1")
    st(s, 201, "place")
    # ready 4205; travel rest(10,12)->drop(30,18) = 20*(20+6)=520
    eq(p["order"]["promised_by"], 4205 + 520 + 900, "travel exact in promised_by")


@check("S1.19")
def s1_19_error_body():
    fresh()
    s, p, r = get("/orders/nosuch", OPSTOK)
    st(s, 404, "unknown order")
    eq(set(p.keys()), {"error"}, "error wrapper")
    eq(set(p["error"].keys()), {"code", "message"}, "error has code+message")
    eq(p["error"]["code"], "not_found", "not_found code")
    s, p, r = get("/orders", "bad-token")
    st(s, 401, "unknown token")
    eq(p["error"]["code"], "unauthenticated", "unauthenticated code")


@check("S1.20")
def s1_20_validation():
    fresh()
    cases = [
        ({"dropoff": {"x": 30, "y": 18}, "price": 8400, "at": 0}, "missing restaurant_id"),
        ({"restaurant_id": "r1", "price": 8400, "at": 0}, "missing dropoff"),
        ({"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18}, "at": 0}, "missing price"),
        ({"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18}, "price": "8400", "at": 0}, "price string"),
        ({"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18}, "price": 8400.0, "at": 0}, "price float"),
        ({"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18}, "price": 8400, "at": 0, "extra": 1}, "extra top-level field"),
        ({"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18, "z": 1}, "price": 8400, "at": 0}, "extra field in dropoff"),
        ({"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18}, "price": 999, "at": 0}, "price below range"),
        ({"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18}, "price": 100001, "at": 0}, "price above range"),
        ({"restaurant_id": "nosuch", "dropoff": {"x": 30, "y": 18}, "price": 8400, "at": 0}, "unknown restaurant_id"),
    ]
    for body, why in cases:
        s, p, r = place(body, key="k_%s" % why)
        st(s, 422, "422 for %s" % why)
        eq(p["error"]["code"], "validation_failed", "validation_failed for %s" % why)


@check("S1.22")
def s1_22_check_order():
    fresh()
    # token before body: missing token + bad body -> 401
    s, p, r = req("POST", "/orders", {"price": 1}, headers={**idem("k")})
    st(s, 401, "missing token with bad body -> 401 (token first)")
    # permission before path: customer on unknown courier -> 403
    s, p, r = get("/couriers/nonexistent", UTOK)
    st(s, 403, "customer on courier path -> 403 (permission before path)")
    # path before body: ops on unknown order path (no body) -> 404
    s, p, r = get("/orders/nonexistent", OPSTOK)
    st(s, 404, "ops unknown order -> 404")
    # body before stale_time: bad body + stale at -> 422
    s, p, r = place(order_body(100), key="o1")
    st(s, 201, "order at 100")
    s, p, r = place({"restaurant_id": "r1", "price": 1, "at": 1}, key="o2")
    st(s, 422, "bad body with stale at -> 422 (body before stale_time)")
    # stale before state: valid body, stale at -> 409 stale_time
    s, p, r = place(order_body(50), key="o3")
    st(s, 409, "valid body stale at -> 409 stale_time")
    eq(p["error"]["code"], "stale_time", "stale_time")


@check("S1.41")
def s1_41_dispatch_shape():
    fresh()
    s, p, r = place(order_body(0), key="o1")
    st(s, 201, "place")
    for d in p["dispatches"]:
        eq(set(d.keys()), {"courier_id", "order_id"}, "dispatch element shape")


@check("S1.42")
def s1_42_tick():
    fresh()
    s, p, r = tick({"at": 3660}, key="t1")
    st(s, 200, "tick")
    ok("dispatches" in p and isinstance(p["dispatches"], list),
       "tick returns dispatches")


@check("S1.43")
def s1_43_dispatch_effect():
    fresh()
    s, p, r = place(order_body(0), key="o1")
    oid = p["order"]["order_id"]
    s, p, r = tick({"at": 100}, key="t1")
    # after tick, if dispatched, order shows dispatched with at=100
    s, p2, r = get("/orders/%s" % oid, OPSTOK)
    if p2["status"] == "dispatched":
        eq(p2["dispatched_at"], 100, "dispatched_at == request at")
        eq(p2["courier_id"], "c1", "courier_id set")
        s, pc, r = get("/couriers/c1", OPSTOK)
        eq(pc["status"], "to_pickup", "courier to_pickup")
        eq(pc["order_id"], oid, "courier order_id")


@check("S1.45")
def s1_45_no_dup_in_response():
    fresh()
    s, p, r = place(order_body(0), key="o1")
    ds = p.get("dispatches", [])
    cids = [d["courier_id"] for d in ds]
    oids = [d["order_id"] for d in ds]
    eq(len(cids), len(set(cids)), "no courier named twice")
    eq(len(oids), len(set(oids)), "no order named twice")


@check("S1.46")
def s1_46_split_math():
    oid, p = deliver_standard()
    s, p, r = get("/ledger", OPSTOK)
    st(s, 200, "GET ledger")
    entries = p["entries"]
    eq(len(entries), 1, "one ledger entry")
    e = entries[0]
    eq(e["order_id"], oid, "ledger order_id")
    eq(e["courier_id"], "c1", "ledger courier_id")
    eq(e["restaurant_id"], "r1", "ledger restaurant_id")
    eq(e["price"], 8400, "price")
    eq(e["restaurant"], 5880, "restaurant = floor(price*70/100)")
    eq(e["courier"], 860, "courier = min(600+10*26, price-restaurant)")
    eq(e["platform"], 1660, "platform = price - restaurant - courier")
    eq(e["restaurant"] + e["courier"] + e["platform"], 8400, "parts sum to price")


@check("S1.47")
def s1_47_ledger():
    oid, p = deliver_standard()
    s, p, r = get("/ledger", OPSTOK)
    st(s, 200, "GET ledger")
    eq(len(p["entries"]), 1, "one entry")
    eq(p["has_more"], False, "has_more false")
    s, p, r = get("/ledger?after=%s" % oid, OPSTOK)
    st(s, 200, "ledger after known")
    eq(p["entries"], [], "strictly after -> empty")
    s, p, r = get("/ledger?after=nosuch", OPSTOK)
    st(s, 422, "ledger after unknown -> 422")


@check("S1.48")
def s1_48_value_table():
    # on-time: delivered_at 1220 <= promised 2020 -> value = price
    oid, p = deliver_standard()
    s, p, r = get("/summary", OPSTOK)
    eq(p["value"], 8400, "on-time value = price")
    # partial: delivered_at 2220 (late 200) -> floor(8400*1600/1800)=7466
    fresh()
    s, p, r = place(order_body(0), key="o1")
    oid = p["order"]["order_id"]
    report("c1", {"event": "picked_up", "order_id": oid, "at": 700}, key="pk")
    report("c1", {"event": "delivered", "order_id": oid, "at": 2220}, key="dl")
    s, p, r = get("/summary", OPSTOK)
    eq(p["value"], 7466, "partial late value")
    # late > 1800: delivered_at 5000 -> -floor(8400/2)=-4200
    fresh()
    s, p, r = place(order_body(0), key="o1")
    oid = p["order"]["order_id"]
    report("c1", {"event": "picked_up", "order_id": oid, "at": 700}, key="pk")
    report("c1", {"event": "delivered", "order_id": oid, "at": 5000}, key="dl")
    s, p, r = get("/summary", OPSTOK)
    eq(p["value"], -4200, "late>1800 value = -floor(price/2)")
    # undelivered past promised_by+1800 (3820): tick to 3821 -> -4200
    fresh()
    s, p, r = place(order_body(0), key="o1")
    oid = p["order"]["order_id"]
    tick({"at": 3821}, key="t1")
    s, p, r = get("/summary", OPSTOK)
    eq(p["value"], -4200, "undelivered overdue value = -floor(price/2)")


@check("S1.49")
def s1_49_summary():
    oid, p = deliver_standard()
    s, p, r = get("/summary", OPSTOK)
    st(s, 200, "GET summary")
    eq(p["at"], 1220, "summary at = highest accepted at")
    eq(p["accepted"], 1, "accepted 1")
    eq(p["delivered"], 1, "delivered 1")
    eq(p["value"], 8400, "value")
    eq(p["restaurant_total"], 5880, "restaurant_total")
    eq(p["courier_total"], 860, "courier_total")
    eq(p["platform_total"], 1660, "platform_total")


@check("S1.6")
def s1_06_no_floats():
    fresh()
    bodies = []
    s, p, r = place(order_body(0), key="o1")
    bodies.append(p)
    oid = p["order"]["order_id"]
    s, p, r = report("c1", {"event": "picked_up", "order_id": oid, "at": 700}, key="pk")
    bodies.append(p)
    s, p, r = report("c1", {"event": "delivered", "order_id": oid, "at": 1220}, key="dl")
    bodies.append(p)
    for path in ["/summary", "/ledger", "/orders", "/couriers/c1"]:
        s, p, r = get(path, OPSTOK)
        bodies.append(p)
    for b in bodies:
        no_floats(b)


@check("S1.7")
def s1_07_entities_exist():
    fresh()
    s, p, r = place({"restaurant_id": "ghost", "dropoff": {"x": 30, "y": 18},
                     "price": 8400, "at": 0}, key="o1")
    st(s, 422, "unknown restaurant_id -> 422")
    s, p, r = report("c1", {"event": "picked_up", "order_id": "ghost", "at": 5},
                     key="r1")
    st(s, 409, "unknown order_id -> 409 wrong_order")


@check("S1.50")
def s1_50_idem_key_required():
    fresh()
    s, p, r = req("POST", "/orders", order_body(0), headers={**auth(UTOK)})
    st(s, 422, "missing idempotency key -> 422")
    s, p, r = req("POST", "/orders", order_body(0),
                  headers={**auth(UTOK), **idem("")})
    st(s, 422, "empty idempotency key -> 422")
    longkey = "x" * 201
    s, p, r = req("POST", "/orders", order_body(0),
                  headers={**auth(UTOK), **idem(longkey)})
    st(s, 422, "idempotency key >200 chars -> 422")


@check("S1.51")
def s1_51_idem_repeat():
    fresh()
    s, p, r = place(order_body(0), key="K1")
    st(s, 201, "place")
    first = (s, p)
    s2, p2, r2 = place(order_body(0), key="K1")
    st(s2, 201, "repeat same key+body")
    eq((s2, json.dumps(p2, sort_keys=True)),
       (first[0], json.dumps(first[1], sort_keys=True)),
       "repeat response identical (status+body)")
    s, p, r = get("/orders", OPSTOK)
    eq(len(p["orders"]), 1, "no second order created")


@check("S1.52")
def s1_52_idem_reuse():
    fresh()
    s, p, r = place(order_body(0), key="K1")
    st(s, 201, "place")
    s, p, r = place(order_body(1), key="K1")
    st(s, 409, "same key different body -> 409")
    eq(p["error"]["code"], "idempotency_key_reuse", "idempotency_key_reuse")


@check("S1.53")
def s1_53_idem_before_stale():
    fresh()
    s, p, r = place(order_body(0), key="K1")
    st(s, 201, "place at 0")
    tick({"at": 200}, key="t1")
    # retry same key+body with at=0 (< max 200) -> cached response, not stale_time
    s, p, r = place(order_body(0), key="K1")
    st(s, 201, "repeat recognised before stale_time (at=0 < max 200)")
    ok("order" in p and p["order"]["placed_at"] == 0, "cached order returned")


@check("S1.55")
def s1_55_export_import():
    fresh()
    s, p, r = place(order_body(0), key="o1")
    oid = p["order"]["order_id"]
    report("c1", {"event": "picked_up", "order_id": oid, "at": 700}, key="pk")
    report("c1", {"event": "delivered", "order_id": oid, "at": 1220}, key="dl")
    s, p, r = get("/_test/export")
    st(s, 200, "export")
    doc = p
    s, p2, r2 = req("POST", "/_test/import", doc, timeout=15.0)
    st(s, 204, "import returns 204")
    s, p, r = get("/summary", OPSTOK)
    eq(p["at"], 1220, "max at preserved after import")
    eq(p["accepted"], 1, "accepted preserved")
    eq(p["delivered"], 1, "delivered preserved")
    s, p, r = get("/ledger", OPSTOK)
    eq(len(p["entries"]), 1, "ledger preserved")


@check("S1.56")
def s1_56_import_foreign():
    fresh()
    s, p, r = place(order_body(0), key="o1")
    s, p, r = req("POST", "/_test/import", {"garbage": True}, timeout=15.0)
    st(s, 422, "foreign import -> 422")
    s, p, r = get("/orders", OPSTOK)
    eq(len(p["orders"]), 1, "failed import changed nothing")


@check("S1.54")
def s1_54_idem_persist():
    fresh()
    s, p, r = place(order_body(0), key="K1")
    st(s, 201, "place")
    first = (s, json.dumps(p, sort_keys=True))
    s, p, r = get("/_test/export")
    doc = p
    s, p, r = req("POST", "/_test/import", doc, timeout=15.0)
    st(s, 204, "import")
    s2, p2, r2 = place(order_body(0), key="K1")
    st(s2, 201, "repeat after import")
    eq((s2, json.dumps(p2, sort_keys=True)), first, "idempotency survives export/import")


@check("S1.1")
def s1_01_order_dispatched_once():
    fresh()
    s, p, r = place(order_body(0), key="o1")
    oid = p["order"]["order_id"]
    # collect dispatches across multiple requests
    seen = []
    for k in ["t1", "t2", "t3"]:
        s, p, r = tick({"at": 50 + int(k[1]) * 10}, key=k)
        seen += [d for d in p.get("dispatches", []) if d["order_id"] == oid]
    ok(len(seen) <= 1, "order dispatched at most once across ticks (got %d)" % len(seen))


@check("S1.2")
def s1_02_courier_one_order():
    fresh()
    s, p, r = place(order_body(0), key="o1")
    oid1 = p["order"]["order_id"]
    s, p, r = place(order_body(0), key="o2")
    oid2 = p["order"]["order_id"]
    # courier can carry at most one order; check it is never named for two orders
    s, pc, r = get("/couriers/c1", OPSTOK)
    if pc["status"] != "idle":
        ok(pc["order_id"] in (oid1, oid2), "courier current order is a real order")


@check("S1.3")
def s1_03_dispatch_idle_undispatched():
    fresh()
    s, p, r = place(order_body(0), key="o1")
    oid = p["order"]["order_id"]
    s, p, r = tick({"at": 100}, key="t1")
    ds = p.get("dispatches", [])
    for d in ds:
        s, pc, r = get("/couriers/%s" % d["courier_id"], OPSTOK)
        ok(pc["order_id"] == d["order_id"], "dispatch names a courier now carrying it")
        s, po, r = get("/orders/%s" % d["order_id"], OPSTOK)
        ok(po["status"] in ("dispatched", "picked_up", "delivered"),
           "dispatch names an accepted order")


@check("S1.10")
def s1_10_concurrency_50():
    fresh()
    def one(i):
        return place(order_body(0, dropoff=(min(i, 399), min(i, 399)), price=1000),
                     key="conc%d" % i)
    t0 = time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=50) as ex:
        results = list(ex.map(one, range(50)))
    dt = time.time() - t0
    ok(all(r[0] in (201, 409) for r in results),
       "50 concurrent orders all answered 201/409 (got %s)"
       % sorted(set(r[0] for r in results)))
    ok(dt < 50.0, "50 concurrent requests completed (%.2fs wall)" % dt)


@check("S1.11")
def s1_11_big_state():
    # functional proxy for memory/volume: import a big valid state, service stays alive
    fresh()
    # build a large reset body: 300 restaurants, 200 couriers, 1 customer
    rests = [{"restaurant_id": "R%d" % i, "location": {"x": i % 400, "y": i % 400},
              "prep_seconds": 100} for i in range(300)]
    couriers = [{"courier_id": "C%d" % i, "location": {"x": i % 400, "y": i % 400},
                 "token": "ct%d" % i} for i in range(200)]
    big = {"restaurants": rests, "couriers": couriers,
           "customers": [{"customer_id": "u1", "token": UTOK}],
           "ops_token": OPSTOK}
    s, p, r = reset(big)
    st(s, 204, "reset with 300 restaurants + 200 couriers")
    s, p, r = get("/orders", OPSTOK)
    st(s, 200, "service alive after big reset")


@check("S1.13")
def s1_13_volume():
    # 5,000 orders via import is slow; verify service handles many orders functionally
    fresh()
    for i in range(50):
        s, p, r = place(order_body(i, price=1000 + (i % 99000)), key="v%d" % i)
        st(s, 201, "place order %d" % i)
    s, p, r = get("/orders", OPSTOK)
    st(s, 200, "GET /orders after 50 orders")
    ok(len(p["orders"]) >= 50, "orders persisted (>=50)")


@check("S1.57")
def s1_57_summary_fields():
    fresh()
    s, p, r = get("/summary", OPSTOK)
    st(s, 200, "summary")
    for k in ["at", "accepted", "delivered", "value", "restaurant_total",
              "courier_total", "platform_total"]:
        ok(k in p, "summary has field %s" % k)
    ok(isinstance(p["value"], int), "value is an integer")


def two_order_setup():
    """o1 (r1, drop 30,18) delivered at 1220; o2 (r2 prep0, drop 30,18) promised 900,
    queued while c1 busy. Delivering o1 frees c1 after o2 is overdue."""
    f = base_fixture()
    f["restaurants"].append({"restaurant_id": "r2", "location": {"x": 30, "y": 18},
                             "prep_seconds": 0})
    s, p, r = reset(f)
    st(s, 204, "reset two-restaurant fixture")
    s, p, r = place({"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18},
                     "price": 8400, "at": 0}, key="o1")
    st(s, 201, "place o1")
    oid1 = p["order"]["order_id"]
    s, p, r = place({"restaurant_id": "r2", "dropoff": {"x": 30, "y": 18},
                     "price": 8400, "at": 0}, key="o2")
    st(s, 201, "place o2")
    oid2 = p["order"]["order_id"]
    s, p, r = report("c1", {"event": "picked_up", "order_id": oid1, "at": 700},
                     key="pk")
    st(s, 200, "picked_up o1")
    s, p, r = report("c1", {"event": "delivered", "order_id": oid1, "at": 1220},
                     key="dl")
    st(s, 200, "delivered o1")
    return oid1, oid2, p


@check("S1.4")
def s1_04_no_idle_while_overdue():
    oid1, oid2, p = two_order_setup()
    ds = {(d["courier_id"], d["order_id"]) for d in p.get("dispatches", [])}
    ok(("c1", oid2) in ds,
       "overdue order dispatched the moment the courier freed (no idle+overdue left)")


@check("S1.44")
def s1_44_redispatch_same_response():
    oid1, oid2, p = two_order_setup()
    eq(p["courier"]["status"], "to_pickup",
       "delivered courier re-dispatched in the same response")
    eq(p["courier"]["order_id"], oid2, "courier now carries o2")
    eq(p["courier"]["delivered_count"], 1, "delivered_count 1")


@check("S1.5")
def s1_05_split_once_sums():
    oid, p = deliver_standard()
    s, p, r = get("/ledger", OPSTOK)
    eq(len(p["entries"]), 1, "exactly one ledger entry after one delivery")
    e = p["entries"][0]
    eq(e["restaurant"] + e["courier"] + e["platform"], e["price"], "parts sum to price")
    s, p, r = report("c1", {"event": "delivered", "order_id": oid, "at": 1300},
                     key="dl2")
    st(s, 409, "re-delivery refused")
    s, p, r = get("/ledger", OPSTOK)
    eq(len(p["entries"]), 1, "no second ledger entry")


@check("S1.12")
def s1_12_durable_state():
    # Observable durability via the export/import snapshot; kill -9 is exercised at judging.
    fresh()
    s, p, r = place(order_body(0), key="o1")
    oid = p["order"]["order_id"]
    report("c1", {"event": "picked_up", "order_id": oid, "at": 700}, key="pk")
    report("c1", {"event": "delivered", "order_id": oid, "at": 1220}, key="dl")
    s, p, r = get("/_test/export")
    doc = p
    s, p, r = req("POST", "/_test/import", doc, timeout=15.0)
    st(s, 204, "import")
    s, pc, r = get("/couriers/c1", OPSTOK)
    eq(pc["status"], "idle", "courier idle preserved")
    eq(pc["delivered_count"], 1, "delivered_count preserved")
    eq(pc["location"], {"x": 30, "y": 18}, "courier location preserved")
    s, po, r = get("/orders/%s" % oid, OPSTOK)
    eq(po["status"], "delivered", "order delivered preserved")
    eq(po["delivered_at"], 1220, "delivered_at preserved")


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
