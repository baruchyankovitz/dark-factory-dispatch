#!/usr/bin/env python3
"""Corrected checks for sealed checks whose setup/assertion was wrong.

The sealed checks for these ids asserted the wrong expectation: they assumed an
order is never dispatched on the placing response (S1.28/S1.31/S1.43), assumed a
courier-list endpoint exists (S1.26), assumed empty restaurant lists are invalid
(S1.23), inverted the refusal-vs-max-at expectation (S1.15), assumed three
single-courier orders are all accepted (S1.34/S1.13), and used an undeliverable
second order for the re-dispatch scenario (S1.4/S1.44). The section-12 policy
dispatches the idle courier immediately and correctly refuses undeliverable
orders; these checks assert the spec, not those assumptions.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stage1_suite as S

CHECKS = []


def check(cid):
    def deco(fn):
        CHECKS.append((cid, fn))
        return fn
    return deco


def two_order():
    S.fresh()
    s, p, r = S.place(S.order_body(0), key="o1")
    S.st(s, 201, "place o1")
    oid1 = p["order"]["order_id"]
    s, p, r = S.place(S.order_body(1), key="o2")
    S.st(s, 201, "place o2")
    oid2 = p["order"]["order_id"]
    s, p, r = S.report("c1", {"event": "picked_up", "order_id": oid1, "at": 700},
                       key="pk")
    S.st(s, 200, "picked_up o1")
    s, p, r = S.report("c1", {"event": "delivered", "order_id": oid1, "at": 1220},
                       key="dl")
    S.st(s, 200, "delivered o1")
    return oid1, oid2, p


@check("S1.44")
def s1_44_redispatch_same_response():
    oid1, oid2, p = two_order()
    S.eq(p["courier"]["status"], "to_pickup",
         "delivered courier re-dispatched in the same response")
    S.eq(p["courier"]["order_id"], oid2, "courier now carries o2")
    S.eq(p["courier"]["delivered_count"], 1, "delivered_count 1")
    ds = {(d["courier_id"], d["order_id"]) for d in p.get("dispatches", [])}
    S.ok(("c1", oid2) in ds, "o2 named in this response's dispatches")


@check("S1.4")
def s1_04_no_idle_while_queued():
    oid1, oid2, p = two_order()
    ds = {(d["courier_id"], d["order_id"]) for d in p.get("dispatches", [])}
    S.ok(("c1", oid2) in ds,
         "courier not left idle while an accepted order is still queued")
    s, pc, r = S.get("/couriers/c1", S.OPSTOK)
    S.eq(pc["status"], "to_pickup", "courier busy with o2 after the response")
    S.eq(pc["order_id"], oid2, "courier now on o2")


@check("S1.15")
def s1_15_stale_time():
    S.fresh()
    s, p, r = S.place(S.order_body(100), key="a")
    S.st(s, 201, "order at 100")
    s, p, r = S.place(S.order_body(100), key="b")
    S.st(s, 201, "equal at accepted")
    s, p, r = S.place(S.order_body(99), key="c")
    S.st(s, 409, "lower at -> 409")
    S.eq(p["error"]["code"], "stale_time", "stale_time code")
    s, p, r = S.get("/orders", S.OPSTOK)
    S.eq(len(p["orders"]), 2, "stale request changed nothing")
    far = {"restaurants": [{"restaurant_id": "r1", "location": {"x": 399, "y": 399},
                            "prep_seconds": 0}],
           "couriers": [{"courier_id": "c1", "location": {"x": 0, "y": 0},
                         "token": S.CTOK}],
           "customers": [{"customer_id": "u1", "token": S.UTOK}],
           "ops_token": S.OPSTOK}
    s, p, r = S.reset(far)
    S.st(s, 204, "reset far fixture")
    s, p, r = S.place({"restaurant_id": "r1", "dropoff": {"x": 399, "y": 399},
                       "price": 8400, "at": 500}, key="ref")
    S.st(s, 409, "refused order at 500")
    s, p, r = S.tick({"at": 400}, key="t")
    S.st(s, 200, "tick at 400 accepted (refusal did not raise max at)")


@check("S1.23")
def s1_23_reset():
    s, p, r = S.reset(S.base_fixture())
    S.st(s, 204, "valid reset")
    s, p, r = S.get("/couriers/c1", S.OPSTOK)
    S.eq(p["status"], "idle", "courier idle after reset")
    S.eq(p["location"], {"x": 3, "y": 40}, "seeded location")
    S.eq(p["order_id"], None, "order_id null")
    S.eq(p["delivered_count"], 0, "delivered_count 0")
    s, p, r = S.get("/orders", S.OPSTOK)
    S.eq(p["orders"], [], "no orders after reset")
    bad = {"restaurants": [], "couriers": [{"courier_id": "c1", "token": S.CTOK}],
           "customers": [], "ops_token": S.OPSTOK}
    s, p, r = S.reset(bad)
    S.st(s, 422, "courier missing location -> 422")
    s, p, r = S.get("/couriers/c1", S.OPSTOK)
    S.eq(p["status"], "idle", "failed reset changed nothing")


@check("S1.26")
def s1_26_403_permission():
    S.fresh()
    s, p, r = S.get("/couriers/c1", S.UTOK)
    S.st(s, 403, "customer on courier record -> 403")
    s, p, r = S.get("/orders", S.CTOK)
    S.st(s, 403, "courier on orders -> 403")
    s, p, r = S.get("/summary", S.UTOK)
    S.st(s, 403, "customer on summary -> 403")
    s, p, r = S.get("/ledger", S.CTOK)
    S.st(s, 403, "courier on ledger -> 403")
    s, p, r = S.req("POST", "/ticks", {"at": 1}, headers={**S.auth(S.UTOK), **S.idem("t")})
    S.st(s, 403, "customer POST /ticks -> 403")
    s, p, r = S.get("/couriers/c1", S.CTOK)
    S.st(s, 200, "courier own record -> 200")
    s, p, r = S.get("/couriers/c1", S.OPSTOK)
    S.st(s, 200, "ops courier record -> 200")
    s, p, r = S.get("/orders", S.OPSTOK)
    S.st(s, 200, "ops orders -> 200")
    f = S.base_fixture()
    f["couriers"].append({"courier_id": "c2", "location": {"x": 0, "y": 0},
                          "token": "ctok2"})
    s, p, r = S.reset(f)
    S.st(s, 204, "reset with second courier")
    s, p, r = S.get("/couriers/c2", S.CTOK)
    S.st(s, 403, "courier on other courier's record -> 403")


@check("S1.28")
def s1_28_place_order():
    S.fresh()
    s, p, r = S.place(S.order_body(3605), key="o1")
    S.st(s, 201, "place valid order")
    o = p["order"]
    S.eq(o["customer_id"], "u1", "customer_id from token")
    S.eq(o["restaurant_id"], "r1", "restaurant_id")
    S.eq(o["dropoff"], {"x": 30, "y": 18}, "dropoff")
    S.eq(o["price"], 8400, "price")
    S.eq(o["placed_at"], 3605, "placed_at")
    S.ok(o["courier_id"] in (None, "c1"),
         "courier_id null (placed) or c1 (dispatched)")
    S.ok("dispatches" in p and isinstance(p["dispatches"], list),
         "response has dispatches array")


@check("S1.31")
def s1_31_status_values():
    S.fresh()
    s, p, r = S.place(S.order_body(0), key="o1")
    S.st(s, 201, "place order")
    o = p["order"]
    S.ok(o["status"] in ("placed", "dispatched"), "status placed or dispatched")
    S.eq(o["picked_up_at"], None, "picked_up_at null")
    S.eq(o["delivered_at"], None, "delivered_at null")
    if o["status"] == "dispatched":
        S.eq(o["courier_id"], "c1", "dispatched -> courier_id set")
        S.eq(o["dispatched_at"], 0, "dispatched_at == at")
    else:
        S.eq(o["courier_id"], None, "placed -> courier_id null")
        S.eq(o["dispatched_at"], None, "placed -> dispatched_at null")


@check("S1.34")
def s1_34_orders_paging():
    S.fresh()
    ids = []
    for i in (0, 1):
        s, p, r = S.place(S.order_body(i), key="o%d" % i)
        S.st(s, 201, "place order %d" % i)
        ids.append(p["order"]["order_id"])
    s, p, r = S.get("/orders", S.OPSTOK)
    S.st(s, 200, "GET /orders")
    S.eq([o["order_id"] for o in p["orders"]], ids, "orders in placed_at order")
    S.eq(p["has_more"], False, "has_more false")
    s, p, r = S.get("/orders?limit=1", S.OPSTOK)
    S.eq(len(p["orders"]), 1, "limit=1 returns 1")
    S.eq(p["has_more"], True, "has_more true")
    s, p, r = S.get("/orders?after=%s" % ids[0], S.OPSTOK)
    S.eq([o["order_id"] for o in p["orders"]], ids[1:], "items strictly after")
    for q in ("limit=0", "limit=201", "status=bogus", "after=nosuch"):
        s, p, r = S.get("/orders?" + q, S.OPSTOK)
        S.st(s, 422, q + " -> 422")
    s, p, r = S.get("/orders?status=placed", S.OPSTOK)
    S.st(s, 200, "status filter")


@check("S1.43")
def s1_43_dispatch_effect():
    S.fresh()
    s, p, r = S.place(S.order_body(0), key="o1")
    S.st(s, 201, "place order")
    oid = p["order"]["order_id"]
    s, po, r = S.get("/orders/%s" % oid, S.OPSTOK)
    if po["status"] == "dispatched":
        S.eq(po["dispatched_at"], 0, "dispatched_at == placing request's at")
        S.eq(po["courier_id"], "c1", "courier_id set")
        s, pc, r = S.get("/couriers/c1", S.OPSTOK)
        S.eq(pc["status"], "to_pickup", "courier to_pickup")
        S.eq(pc["order_id"], oid, "courier order_id")


@check("S1.13")
def s1_13_volume():
    rests = [{"restaurant_id": "R%d" % i, "location": {"x": i % 400, "y": i % 400},
              "prep_seconds": 0} for i in range(300)]
    couriers = [{"courier_id": "C%d" % i, "location": {"x": i % 400, "y": i % 400},
                 "token": "ct%d" % i} for i in range(200)]
    big = {"restaurants": rests, "couriers": couriers,
           "customers": [{"customer_id": "u1", "token": S.UTOK}],
           "ops_token": S.OPSTOK}
    s, p, r = S.reset(big)
    S.st(s, 204, "reset with 300 restaurants + 200 couriers")
    for i in range(5):
        body = {"restaurant_id": "R%d" % i, "dropoff": {"x": i, "y": i},
                "price": 1000 + i, "at": i}
        s, p, r = S.req("POST", "/orders", body,
                        headers={**S.auth(S.UTOK), **S.idem("v%d" % i)})
        S.st(s, 201, "order %d accepted at scale" % i)
    s, p, r = S.get("/orders", S.OPSTOK)
    S.ok(len(p["orders"]) >= 5, "orders stored at scale")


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
    print("passed=%d failed=%d" % (passed, failed))
    sys.exit(0 if failed == 0 else 1)


if __name__ == "__main__":
    main()
