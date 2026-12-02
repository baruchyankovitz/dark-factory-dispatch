"""The operations on the state: planning a new order, dispatching, applying a report.
Decisions come from `policy`; this module only builds its input and applies its output."""
import bisect

from . import policy
from .geo import blocks, travel_seconds
from .money import split
from .state import loc_dict, route_of

PICKUP, SECOND, DROPOFF = "pickup", "second_pickup", "dropoff"


def _tup(loc):
    return (loc["x"], loc["y"])


def stops_of(order):
    """The actions of an order's stops, in the order a dispatch adds them to a route."""
    if order["second_restaurant_id"] is None:
        return (PICKUP, DROPOFF)
    return (PICKUP, SECOND, DROPOFF)


def stop_of(st, oid, action):
    key = (oid, action)
    s = st.stop_cache.get(key)
    if s is None:
        o = st.orders[oid]
        two = o["second_restaurant_id"] is not None
        if action == DROPOFF:
            s = policy.Stop(oid, action, _tup(o["dropoff"]), 0, o["promised_by"], o["price"], two)
        else:
            rid, ready = ((o["restaurant_id"], o["ready_at"]) if action == PICKUP
                          else (o["second_restaurant_id"], o["second_ready_at"]))
            s = policy.Stop(oid, action, tuple(st.cfg["restaurants"][rid]["location"]), ready,
                            o["promised_by"], o["price"], two)
        st.stop_cache[key] = s
    return s


def courier_plan(st, c, now):
    """The policy's view of courier `c` at `now`. It is kept until the courier's record is
    next written: every change of a courier is followed by `put_courier` before the next
    plan is read. A courier on its way does not depend on `now`."""
    cid = c["courier_id"]
    ver, key = st.cver.get(cid, 0), None if c["moving"] else now
    hit = st.plan_cache.get(cid)
    if hit is not None and hit[0] == ver and hit[1] == key:
        return hit[2]
    plan = _courier_plan(st, c, now)
    st.plan_cache[cid] = (ver, key, plan)
    return plan


def _courier_plan(st, c, now):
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


def _active_plans(st, now):
    return [courier_plan(st, st.couriers[cid], now) for cid in st.courier_ids
            if not st.couriers[cid]["offline"]]


def plan_order(st, oid, now, plans=None, retry=False):
    """Try to plan a placed order in some courier's plan, as for a newly placed order.
    Returns whether it was planned; if not it is left unplanned. `plans` are the active plans
    already built for `now`; the plan that takes the order is rebuilt in them. `retry` is True
    only for an order displaced by an offline report or an undo."""
    if plans is None:
        plans = _active_plans(st, now)
    choice = policy.place(plans, tuple(stop_of(st, oid, a) for a in stops_of(st.orders[oid])),
                          st.traffic, retry=retry)
    if choice is None:
        st.unplanned.add(oid)
        return False
    cid, pick_pos, drop_pos, pickups = choice
    c = st.couriers[cid]
    for k, action in enumerate(pickups):
        c["plan"].insert(pick_pos + k, [oid, action])
    c["plan"].insert(drop_pos, [oid, DROPOFF])
    st.unplanned.discard(oid)
    st.put_courier(c)
    for k, p in enumerate(plans):
        if p.courier_id == cid:
            plans[k] = courier_plan(st, c, now)
            break
    return True


def _unplan(st, oid):
    """Take a placed order out of the plan that holds it, if any."""
    st.unplanned.discard(oid)
    for c in st.couriers.values():
        if any(s[0] == oid for s in c["plan"]) and oid not in c["held"]:
            c["plan"] = [s for s in c["plan"] if s[0] != oid]
            st.put_courier(c)
            return


def retry(st, oids, now):
    """Try each order in the plans as a newly placed order is, earliest promised_by first."""
    plans = _active_plans(st, now)
    for oid in sorted(oids, key=lambda i: (st.orders[i]["promised_by"], int(i[1:]))):
        plan_order(st, oid, now, plans, retry=True)


def try_place(st, customer_id, rid, drop, price, at, scheduled=None, second=None):
    """Returns the new order, or None if refused."""
    r = st.cfg["restaurants"][rid]
    ready = at + r["prep_seconds"] if scheduled is None else scheduled
    second_ready = None
    promised_from = ready
    if second is not None:
        r2 = st.cfg["restaurants"][second]
        second_ready = at + r2["prep_seconds"] if scheduled is None else scheduled
        promised_from = max(ready, second_ready)
        promised = (promised_from
                    + travel_seconds(tuple(r["location"]), tuple(r2["location"]), promised_from,
                                     st.traffic)
                    + travel_seconds(tuple(r2["location"]), drop, promised_from, st.traffic) + 900)
    else:
        promised = ready + travel_seconds(tuple(r["location"]), drop, ready, st.traffic) + 900
    oid = "o%d" % st.next_order
    order = {"order_id": oid, "customer_id": customer_id, "restaurant_id": rid,
             "dropoff": loc_dict(drop), "price": price, "status": "placed",
             "placed_at": at, "ready_at": ready, "promised_by": promised,
             "courier_id": None, "dispatched_at": None, "picked_up_at": None,
             "delivered_at": None, "pay": 0, "scheduled_for": scheduled,
             "second_restaurant_id": second, "second_ready_at": second_ready,
             "second_picked_up_at": None, "cancelled_at": None, "history": []}
    st.orders[oid] = order      # stop_of needs it; removed again on refusal
    if not plan_order(st, oid, at):
        st.unplanned.discard(oid)
        del st.orders[oid]
        for a in (PICKUP, SECOND, DROPOFF):
            st.stop_cache.pop((oid, a), None)
        return None
    st.next_order += 1
    bisect.insort(st.order_index, (at, oid))
    st.put_order(order)
    return order


def _release(st, o, at):
    """A dispatched order goes back to placed: its stops leave its courier's plan."""
    c = st.couriers[o["courier_id"]]
    c["held"].remove(o["order_id"])
    c["plan"] = [s for s in c["plan"] if s[0] != o["order_id"]]
    o["history"].append([o["courier_id"], o["dispatched_at"], at])
    o["status"], o["courier_id"], o["dispatched_at"] = "placed", None, None
    st.put_order(o)
    st.put_courier(c)


def cancel(st, o, at):
    _unplan(st, o["order_id"])
    o["status"], o["cancelled_at"] = "cancelled", at
    st.put_order(o)


def dispatch_pass(st, at):
    """Dispatch what the policy says, at `at` (the highest accepted at). Returns
    (dispatches, touched couriers)."""
    plans = []      # only couriers that are idle or have planned orders can matter here
    for cid in st.courier_ids:
        c = st.couriers[cid]
        if not c["offline"] and (not c["held"] or len(c["plan"]) > len(route_of(c))):
            plans.append(courier_plan(st, c, at))
    unplanned = [(st.orders[i]["promised_by"], i) for i in st.unplanned]
    touched = set()
    out = []
    for cid, oid in policy.select_dispatches(plans, at, st.traffic, unplanned):
        c, o = st.couriers[cid], st.orders[oid]
        if not any(s[0] == oid for s in c["plan"]):
            _unplan(st, oid)
            c["plan"] += [[oid, a] for a in stops_of(o)]
        c["held"].append(oid)
        o["status"], o["courier_id"], o["dispatched_at"] = "dispatched", cid, at
        if c["last"] is not None and "since" in c["last"]:
            c["last"]["since"].append(oid)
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


def _picked(o):
    return o["picked_up_at"] is not None or o["second_picked_up_at"] is not None


def apply_report(st, c, event, order_id, at):
    o = st.orders[order_id]
    here = _tup(c["location"])
    action = {"picked_up": PICKUP, "second_picked_up": SECOND, "delivered": DROPOFF}[event]
    stop = [order_id, action]
    there = stop_of(st, order_id, action).loc
    rec = {"event": event, "order_id": order_id, "location": dict(c["location"]),
           "plan_index": c["plan"].index(stop), "held_index": None, "pay": {}, "since": []}
    # the leg just travelled is paid once, shared by the orders on board when it began
    board = [st.orders[i] for i in c["held"] if _picked(st.orders[i])]
    for b in board:
        share = 10 * blocks(here, there) // len(board)
        b["pay"] += share
        rec["pay"][b["order_id"]] = share
        st.put_order(b)
    c["plan"].remove(stop)
    c["moving"] = False
    c["last_report_at"] = at
    c["last"] = rec
    if event == "delivered":
        o["status"], o["delivered_at"] = "delivered", at
        rec["held_index"] = c["held"].index(order_id)
        c["held"].remove(order_id)
        c["location"] = dict(o["dropoff"])
        c["delivered_count"] += 1
        two = o["second_restaurant_id"] is not None
        rest, second, cour, plat = split(o["price"], o["pay"], two)
        st.put_ledger({"order_id": order_id, "courier_id": c["courier_id"],
                       "restaurant_id": o["restaurant_id"], "price": o["price"],
                       "restaurant": rest, "second_restaurant_id": o["second_restaurant_id"],
                       "second_restaurant": second, "courier": cour, "platform": plat}, o)
    else:
        o["picked_up_at" if event == "picked_up" else "second_picked_up_at"] = at
        if o["picked_up_at"] is not None and (o["second_restaurant_id"] is None
                                              or o["second_picked_up_at"] is not None):
            o["status"] = "picked_up"
        c["location"] = loc_dict(there)
    st.put_courier(c)
    st.put_order(o)


def apply_offline(st, c, at):
    """The courier stops taking work: what it holds and has picked nothing up for, and what
    is planned for it, goes back to the other plans."""
    c["offline"] = True
    c["last_report_at"], c["last"] = at, {"event": "offline"}
    back = [st.orders[i] for i in c["held"] if not _picked(st.orders[i])]
    for o in back:
        _release(st, o, at)
    planned = {s[0] for s in c["plan"] if s[0] not in c["held"]}
    c["plan"] = [s for s in c["plan"] if s[0] in c["held"]]
    st.put_courier(c)
    retry(st, [o["order_id"] for o in back] + sorted(planned), at)


def apply_undo(st, c, at):
    """Take back the courier's last report of a stop."""
    rec = c["last"]
    oid = rec["order_id"]
    o = st.orders[oid]
    back = [st.orders[i] for i in rec["since"]]
    for b in back:
        _release(st, b, at)
    for i, amount in rec["pay"].items():
        st.orders[i]["pay"] -= amount
        st.put_order(st.orders[i])
    event = rec["event"]
    if event == "delivered":
        st.drop_ledger(oid)
        c["delivered_count"] -= 1
        c["held"].insert(min(rec["held_index"], len(c["held"])), oid)
        o["delivered_at"], o["status"] = None, "picked_up"
    else:
        o["picked_up_at" if event == "picked_up" else "second_picked_up_at"] = None
        o["status"] = "dispatched"
    c["plan"].insert(min(rec["plan_index"], len(c["plan"])),
                     [oid, {"picked_up": PICKUP, "second_picked_up": SECOND,
                            "delivered": DROPOFF}[event]])
    c["location"] = dict(rec["location"])
    c["moving"], c["left_at"] = True, at
    c["last_report_at"], c["last"] = at, {"event": "undo"}
    st.put_courier(c)
    st.put_order(o)
    retry(st, [b["order_id"] for b in back], at)
