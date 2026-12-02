"""The operations on the state: planning a new order, dispatching, applying a report.
Decisions come from `policy`; this module only builds its input and applies its output."""
import bisect

from . import policy
from .geo import blocks, travel_seconds
from .money import split
from .state import loc_dict, route_of

PICKUP, DROPOFF = "pickup", "dropoff"


def _tup(loc):
    return (loc["x"], loc["y"])


def stop_of(st, oid, action):
    key = (oid, action)
    s = st.stop_cache.get(key)
    if s is None:
        o = st.orders[oid]
        if action == PICKUP:
            r = st.cfg["restaurants"][o["restaurant_id"]]
            s = policy.Stop(oid, action, tuple(r["location"]), o["ready_at"],
                            o["promised_by"], o["price"])
        else:
            s = policy.Stop(oid, action, _tup(o["dropoff"]), 0, o["promised_by"], o["price"])
        st.stop_cache[key] = s
    return s


def courier_plan(st, c, now):
    moving = c["moving"]
    shift = c["shift"]
    lock = 0
    if moving:
        held = set(c["held"])
        lock = next((i for i, s in enumerate(c["plan"]) if s[0] in held), -1) + 1
    start = c["left_at"] if moving else now
    if shift is not None:
        start = max(start, shift["start"])
    return policy.CourierPlan(c["courier_id"], c["capacity"], tuple(c["held"]), start,
                              _tup(c["location"]), lock,
                              tuple(stop_of(st, s[0], s[1]) for s in c["plan"]),
                              None if shift is None else (shift["start"], shift["end"]))


def try_place(st, customer_id, rid, drop, price, at, scheduled=None):
    """Returns the new order, or None if refused."""
    r = st.cfg["restaurants"][rid]
    ready = at + r["prep_seconds"] if scheduled is None else scheduled
    promised = ready + travel_seconds(tuple(r["location"]), drop, ready, st.traffic) + 900
    oid = "o%d" % st.next_order
    order = {"order_id": oid, "customer_id": customer_id, "restaurant_id": rid,
             "dropoff": loc_dict(drop), "price": price, "status": "placed",
             "placed_at": at, "ready_at": ready, "promised_by": promised,
             "courier_id": None, "dispatched_at": None, "picked_up_at": None,
             "delivered_at": None, "pay": 0, "scheduled_for": scheduled}
    st.orders[oid] = order      # stop_of needs it; removed again on refusal
    pair = (stop_of(st, oid, PICKUP), stop_of(st, oid, DROPOFF))
    plans = [courier_plan(st, st.couriers[cid], at) for cid in st.courier_ids]
    choice = policy.place(plans, pair, st.traffic)
    if choice is None:
        del st.orders[oid]
        st.stop_cache.pop((oid, PICKUP), None)
        st.stop_cache.pop((oid, DROPOFF), None)
        return None
    cid, pick_pos, drop_pos = choice
    st.next_order += 1
    bisect.insort(st.order_index, (at, oid))
    c = st.couriers[cid]
    c["plan"].insert(pick_pos, [oid, PICKUP])
    c["plan"].insert(drop_pos, [oid, DROPOFF])
    st.put_courier(c)
    st.put_order(order)
    return order


def _move_order(st, oid, to):
    """Take a planned order out of the plan that holds it and plan it for courier `to`."""
    for c in st.couriers.values():
        if [oid, PICKUP] in c["plan"] and oid not in c["held"]:
            c["plan"].remove([oid, PICKUP])
            c["plan"].remove([oid, DROPOFF])
            st.put_courier(c)
            break
    st.couriers[to]["plan"] += [[oid, PICKUP], [oid, DROPOFF]]


def dispatch_pass(st, at):
    """Dispatch what the policy says, at `at` (the highest accepted at). Returns
    (dispatches, touched couriers)."""
    plans = []      # only couriers that are idle or have planned orders can matter here
    for cid in st.courier_ids:
        c = st.couriers[cid]
        if not c["held"] or len(c["plan"]) > len(route_of(c)):
            plans.append(courier_plan(st, c, at))
    touched = set()
    out = []
    for cid, oid in policy.select_dispatches(plans, at, st.traffic):
        c, o = st.couriers[cid], st.orders[oid]
        if [oid, PICKUP] not in c["plan"]:
            _move_order(st, oid, cid)
        c["held"].append(oid)
        o["status"], o["courier_id"], o["dispatched_at"] = "dispatched", cid, at
        st.put_order(o)
        out.append({"courier_id": cid, "order_id": oid})
        touched.add(cid)
    return out, touched


def finish_response(st, at, touched):
    """Send every courier with a route that is not on its way yet, and return the routes
    of the touched couriers."""
    routes = []
    for cid in sorted(touched):
        c = st.couriers[cid]
        route = route_of(c)
        if route and not c["moving"]:
            c["moving"], c["left_at"] = True, at
        if route and c["plan"][0] != route[0]:
            # planned stops ahead of the stop the courier is on its way to would take its
            # place in the route when those orders are dispatched; the stop in progress leads
            c["plan"].remove(route[0])
            c["plan"].insert(0, route[0])
        st.put_courier(c)
        routes.append({"courier_id": cid,
                       "stops": [{"order_id": s[0], "action": s[1]} for s in route]})
    return routes


def apply_report(st, c, event, order_id, at):
    o = st.orders[order_id]
    rloc = st.cfg["restaurants"][o["restaurant_id"]]["location"]
    here = _tup(c["location"])
    stop = [order_id, PICKUP if event == "picked_up" else DROPOFF]
    there = tuple(rloc) if event == "picked_up" else _tup(o["dropoff"])
    # the leg just travelled is paid once, shared by the orders on board when it began
    board = [st.orders[i] for i in c["held"] if st.orders[i]["picked_up_at"] is not None]
    for b in board:
        b["pay"] += 10 * blocks(here, there) // len(board)
        st.put_order(b)
    c["plan"].remove(stop)
    c["moving"] = False
    c["last_report_at"] = at
    if event == "picked_up":
        o["status"], o["picked_up_at"] = "picked_up", at
        c["location"] = loc_dict(there)
    else:
        o["status"], o["delivered_at"] = "delivered", at
        c["held"].remove(order_id)
        c["location"] = dict(o["dropoff"])
        c["delivered_count"] += 1
        rest, cour, plat = split(o["price"], o["pay"])
        st.put_ledger({"order_id": order_id, "courier_id": c["courier_id"],
                       "restaurant_id": o["restaurant_id"], "price": o["price"],
                       "restaurant": rest, "courier": cour, "platform": plat}, o)
    st.put_courier(c)
    st.put_order(o)
