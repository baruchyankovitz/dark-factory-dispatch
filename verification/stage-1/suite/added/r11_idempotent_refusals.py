#!/usr/bin/env python3
"""Added checks for R11 — idempotency stores and replays state refusals.

RULING R11 (plan/stage-1/map.md @ 699d3e3b02bf522d109fba33947af9614c446fe8),
supersedes R2/R5: 200/201 and every state refusal decided after the stale_time
check (409 no_capacity, wrong_order, wrong_state, not_ready) are stored and
replayed with identical status+body and nothing changes (max `at` not raised);
401/403/404/422, 409 stale_time and 409 idempotency_key_reuse are NOT stored.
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


@check("R11.wrong_state")
def r11_wrong_state_stored():
    S.fresh()
    s, p, r = S.place(S.order_body(0), key="K1")
    S.st(s, 201, "place order")
    oid = p["order"]["order_id"]
    body = {"event": "delivered", "order_id": oid, "at": 10}  # to_pickup -> wrong_state
    s, p, r = S.report("c1", body, key="R1")
    S.st(s, 409, "wrong_state report")
    S.eq(p["error"]["code"], "wrong_state", "wrong_state code")
    S.tick({"at": 100}, key="t1")             # raise max at to 100
    s, p, r = S.report("c1", body, key="R1")  # same key+body, at=10 now stale
    S.st(s, 409, "retry of wrong_state")
    S.eq(p["error"]["code"], "wrong_state", "replayed wrong_state, not stale_time")


@check("R11.not_ready")
def r11_not_ready_stored():
    S.fresh()
    s, p, r = S.place(S.order_body(0), key="K1")
    S.st(s, 201, "place order")
    oid = p["order"]["order_id"]
    body = {"event": "picked_up", "order_id": oid, "at": 100}  # < ready 600 -> not_ready
    s, p, r = S.report("c1", body, key="R2")
    S.st(s, 409, "not_ready report")
    S.eq(p["error"]["code"], "not_ready", "not_ready code")
    S.tick({"at": 700}, key="t1")
    s, p, r = S.report("c1", body, key="R2")
    S.st(s, 409, "retry of not_ready")
    S.eq(p["error"]["code"], "not_ready", "replayed not_ready, not stale_time")


@check("R11.wrong_order")
def r11_wrong_order_stored():
    S.fresh()
    body = {"event": "picked_up", "order_id": "ghost", "at": 10}  # courier idle -> wrong_order
    s, p, r = S.report("c1", body, key="R3")
    S.st(s, 409, "wrong_order report")
    S.eq(p["error"]["code"], "wrong_order", "wrong_order code")
    S.tick({"at": 100}, key="t1")
    s, p, r = S.report("c1", body, key="R3")
    S.st(s, 409, "retry of wrong_order")
    S.eq(p["error"]["code"], "wrong_order", "replayed wrong_order, not stale_time")


def main():
    passed = failed = 0
    for cid, fn in CHECKS:
        try:
            fn()
            print("PASS  %-18s %s" % (cid, fn.__name__))
            passed += 1
        except AssertionError as e:
            print("FAIL  %-18s %s -- %s" % (cid, fn.__name__, e))
            failed += 1
        except Exception as e:
            print("ERROR %-18s %s -- %r" % (cid, fn.__name__, e))
            failed += 1
    print("---")
    print("passed=%d failed=%d" % (passed, failed))
    sys.exit(0 if failed == 0 else 1)


if __name__ == "__main__":
    main()
