"""Decision module: the stage-2 starting policy (a plan of stops per courier).

Pure: no I/O, no clock, no randomness, no hidden state. The same input always
gives the same decisions.

Interface
---------
place(plans, order_stops) -> (courier_id, pickup_pos, dropoff_pos) | None
    Where to put a newly placed order, or None to refuse it. `order_stops` is
    (pickup Stop, dropoff Stop). Positions are indexes in the courier's *new* plan.
select_dispatches(plans) -> [(courier_id, order_id), ...]
    The planned orders each courier with room is given now, pickups first in its plan.

`plans` is a sequence of CourierPlan. Locations are (x, y) tuples.
"""
from collections import namedtuple

from .money import delivered_value

# One stop of a plan. `ready_at` is only meaningful for a pickup.
Stop = namedtuple("Stop", "order_id action loc ready_at promised_by price")
# start_time/start_loc: when and where the courier sets out for plans[0] (now, and where it
# stands, unless it is already on its way). lock: the lowest position a new pickup may take
# (a courier on its way keeps its next stop). held: ids of the orders the courier holds.
CourierPlan = namedtuple("CourierPlan", "courier_id capacity held start_time start_loc lock stops")

LATE = 1800


def _dist(a, b):
    return 20 * (abs(a[0] - b[0]) + abs(a[1] - b[1]))


def _advance(state, stop, plan_held, capacity):
    """Make `stop` from `state` = (time, loc, holds, value). None if the plan becomes
    impossible, else the state after the stop.

    A courier holds an order from its dispatch to its delivery, and an order planned for it
    is dispatched only when it has room. So the holds count the orders it holds now that
    are not yet delivered, plus the planned orders picked up and not yet delivered, and a
    planned order's pickup needs a free place. Orders on board are always among them, so
    this is the "more orders on board than its capacity" rule made exact."""
    t, p, holds, total = state
    if stop.action == "pickup":
        if t > stop.promised_by:
            return None
        if stop.order_id not in plan_held:
            if holds + 1 > capacity:
                return None
            holds += 1
        return max(t + _dist(p, stop.loc), stop.ready_at), stop.loc, holds, total
    arrive = t + _dist(p, stop.loc)
    if arrive - stop.promised_by > LATE:
        return None
    return arrive, stop.loc, holds - 1, total + delivered_value(stop.price, stop.promised_by,
                                                                arrive)


def _plain_value(plan):
    """Value of the plan as it stands, whether or not it is still possible."""
    t, p, total = plan.start_time, plan.start_loc, 0
    for s in plan.stops:
        t += _dist(p, s.loc)
        if s.action == "pickup":
            t = max(t, s.ready_at)
        else:
            total += delivered_value(s.price, s.promised_by, t)
        p = s.loc
    return total


def _finish(state, stops, held, capacity):
    for s in stops:
        state = _advance(state, s, held, capacity)
        if state is None:
            return None
    return state


def _best_in_plan(plan, pickup, dropoff):
    """(gain, pickup_pos, dropoff_pos) of the best possible place, or None."""
    stops, cap, held = plan.stops, plan.capacity, frozenset(plan.held)
    n = len(stops)
    base = _plain_value(plan)
    state = (plan.start_time, plan.start_loc, len(held), 0)
    for k in range(plan.lock):          # the stops that stay in front
        state = _advance(state, stops[k], held, cap) if state else None
    best = None
    for i in range(plan.lock, n + 1):
        if state is None:
            break
        mid = _advance(state, pickup, held, cap)
        for j in range(i, n + 1):        # dropoff goes before original stop j
            if mid is None:
                break
            end = _advance(mid, dropoff, held, cap)
            if end is not None:
                end = _finish(end, stops[j:], held, cap)
            if end is not None:
                gain = end[3] - base
                if best is None or gain > best[0]:
                    best = (gain, i, j + 1)
            if j < n:
                mid = _advance(mid, stops[j], held, cap)
        if i < n:
            state = _advance(state, stops[i], held, cap)
    return best


def place(plans, order_stops):
    pickup, dropoff = order_stops
    best = None  # (gain, courier_id, pickup_pos, dropoff_pos)
    for plan in sorted(plans, key=lambda c: c.courier_id):
        found = _best_in_plan(plan, pickup, dropoff)
        if found is not None and (best is None or found[0] > best[0]):
            best = (found[0], plan.courier_id, found[1], found[2])
    if best is None or best[0] * 4 < 3 * dropoff.price:
        return None
    return best[1], best[2], best[3]


def select_dispatches(plans, now):
    """Each courier with room gets the planned orders whose pickups come first in its plan.
    Then no courier may stay idle (hold nothing) while an accepted order is undispatched past
    its `promised_by` (invariant 4): such an order planned for a courier that is busy goes to
    an idle courier instead, the oldest promise first, the lowest courier_id first. The pair
    (courier_id, order_id) of an order moved this way names a courier other than its planner."""
    plans = sorted(plans, key=lambda c: c.courier_id)
    out, given = [], set()
    for plan in plans:
        room = plan.capacity - len(plan.held)
        held = set(plan.held)
        planned = [s.order_id for s in plan.stops
                   if s.action == "pickup" and s.order_id not in held]
        out.extend((plan.courier_id, oid) for oid in planned[:room])
        given.update(planned[:room])
    idle = [p.courier_id for p in plans
            if not p.held and not any(c == p.courier_id for c, _ in out)]
    overdue = sorted((s.promised_by, s.order_id) for plan in plans for s in plan.stops
                     if s.action == "pickup" and s.order_id not in plan.held
                     and s.order_id not in given and s.promised_by < now)
    out.extend((cid, oid) for cid, (_, oid) in zip(idle, overdue))
    return out
