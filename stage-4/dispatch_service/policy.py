"""Decision module: the stage-4 starting policy (the stage-3 policy with two-restaurant
orders, orders left unplanned and the idle-courier rule over unplanned orders).
Offline couriers are never passed in: the caller leaves them out.

Changes against the spec's starting policy (measured, see measure/stage-4/experiments.md): the order
is accepted when its gain, less the courier time it uses while courier time is scarce (a share of the
couriers have work), still reaches a share of its price (75% -> 50% as scarcity grows); planned orders
are dispatched when their first pickup is within DISPATCH_WINDOW = 7200 s.

Pure: no I/O, no clock, no randomness, no hidden state. The same input always
gives the same decisions.

Interface
---------
place(plans, order_stops, traffic) -> (courier_id, pickup_pos, dropoff_pos, pickup_actions) | None
    Where to put a newly placed order, or None to refuse it. `order_stops` is
    (pickup Stop, dropoff Stop), or (pickup, second_pickup, dropoff) for an order from two
    restaurants; its pickups are put next to each other, in either order. Positions are
    indexes in the courier's *new* plan: pickup_pos is where the first pickup goes,
    dropoff_pos the dropoff; pickup_actions names the pickup stops in the order they go.
select_dispatches(plans, now, traffic, unplanned=()) -> [(courier_id, order_id), ...]
    The planned orders each on-shift courier with room is given now, in plan order, those
    whose first pickup's ready_at is within DISPATCH_WINDOW of now; then the idle-courier
    rule, which also covers `unplanned`, a sequence of (promised_by, order_id).

`plans` is a sequence of CourierPlan. Locations are (x, y) tuples. `traffic` is a tuple of
(from, seconds_per_block) rows, rising by `from`, the first at 0.
"""
from bisect import bisect_right
from collections import namedtuple

from .money import delivered_value

# One stop of a plan. `ready_at` is only meaningful for a pickup.
# action is pickup, second_pickup or dropoff; `two` is True for the stops of a two-restaurant order.
Stop = namedtuple("Stop", "order_id action loc ready_at promised_by price two", defaults=(False,))
# start_time/start_loc: when and where the courier sets out for plans[0] (now, and where it
# stands, unless it is already on its way). lock: the lowest position a new pickup may take
# (a courier on its way keeps its next stop). held: ids of the orders the courier holds.
CourierPlan = namedtuple("CourierPlan", "courier_id capacity held start_time start_loc lock stops shift")
# shift: None, or (start, end). start_time is already no earlier than the shift start.

LATE = 1800
DISPATCH_WINDOW = 7200


def _dist(traffic, t, a, b):
    """travel_seconds: the rate in force at the moment of leaving, t."""
    rate = traffic[max(bisect_right(traffic, (t, 1 << 60)) - 1, 0)][1]
    return rate * (abs(a[0] - b[0]) + abs(a[1] - b[1]))


def _on_shift(shift, at):
    return shift is None or shift[0] <= at < shift[1]


def _advance(state, stop, plan_held, capacity, ctx):
    """Make `stop` from `state` = (time, loc, holds, value, seen). None if the plan becomes
    impossible, else the state after the stop.

    A courier holds an order from its dispatch to its delivery, and an order planned for it
    is dispatched only when it has room. So the holds count the orders it holds now that
    are not yet delivered, plus the planned orders picked up and not yet delivered, and a
    planned order's pickup needs a free place. Orders on board are always among them, so
    this is the "more orders on board than its capacity" rule made exact."""
    t, p, holds, total, seen = state
    traffic, shift_end = ctx
    if stop.action != "dropoff":
        if t > stop.promised_by:
            return None
        if stop.order_id not in plan_held:
            if stop.two and stop.order_id in seen:     # its other pickup took the place
                pass
            else:
                if shift_end is not None and t >= shift_end:
                    return None
                if holds + 1 > capacity:
                    return None
                holds += 1
                if stop.two:
                    seen = seen | {stop.order_id}
        return (max(t + _dist(traffic, t, p, stop.loc), stop.ready_at), stop.loc, holds, total,
                seen)
    arrive = t + _dist(traffic, t, p, stop.loc)
    if arrive - stop.promised_by > LATE:
        return None
    return arrive, stop.loc, holds - 1, total + delivered_value(stop.price, stop.promised_by,
                                                                arrive), seen


def _plain_end(plan, traffic):
    t, p = plan.start_time, plan.start_loc
    for s in plan.stops:
        t += _dist(traffic, t, p, s.loc)
        if s.action != "dropoff":
            t = max(t, s.ready_at)
        p = s.loc
    return t


def _plain_value(plan, traffic):
    """Value of the plan as it stands, whether or not it is still possible."""
    t, p, total = plan.start_time, plan.start_loc, 0
    for s in plan.stops:
        t += _dist(traffic, t, p, s.loc)
        if s.action != "dropoff":
            t = max(t, s.ready_at)
        else:
            total += delivered_value(s.price, s.promised_by, t)
        p = s.loc
    return total


def _finish(state, stops, held, capacity, ctx):
    for s in stops:
        state = _advance(state, s, held, capacity, ctx)
        if state is None:
            return None
    return state


def _best_in_plan(plan, pickups, dropoff, traffic):
    """(gain, pickup_pos, dropoff_pos) of the best possible place, or None. `pickups` are the
    stops that go next to each other, in this order."""
    stops, cap, held = plan.stops, plan.capacity, frozenset(plan.held)
    n, k = len(stops), len(pickups)
    base = _plain_value(plan, traffic)
    base_end = _plain_end(plan, traffic)
    ctx = (traffic, None if plan.shift is None else plan.shift[1])
    state = (plan.start_time, plan.start_loc, len(held), 0, frozenset())
    for m in range(plan.lock):          # the stops that stay in front
        state = _advance(state, stops[m], held, cap, ctx) if state else None
    best = None
    for i in range(plan.lock, n + 1):
        if state is None:
            break
        mid = state
        for s in pickups:
            mid = _advance(mid, s, held, cap, ctx) if mid else None
        for j in range(i, n + 1):        # dropoff goes before original stop j
            if mid is None:
                break
            end = _advance(mid, dropoff, held, cap, ctx)
            if end is not None:
                end = _finish(end, stops[j:], held, cap, ctx)
            if end is not None:
                gain = end[3] - base
                if best is None or gain > best[0]:
                    best = (gain, i, j + k, end[0] - base_end)
            if j < n:
                mid = _advance(mid, stops[j], held, cap, ctx)
        if i < n:
            state = _advance(state, stops[i], held, cap, ctx)
    return best


SCARCE_LOW = 20
SCARCE_HIGH = 90
PLENTY_SHARE = 75
SCARCE_SHARE = 50
SECOND_COST = 200


def _scarcity(plans):
    busy = 100 * sum(1 for p in plans if p.stops) // max(1, len(plans))
    if busy <= SCARCE_LOW:
        return 0
    if busy >= SCARCE_HIGH:
        return 100
    return 100 * (busy - SCARCE_LOW) // (SCARCE_HIGH - SCARCE_LOW)


def _pickup_orders(order_stops):
    """The orders in which the pickups may go, and the dropoff."""
    *pickups, dropoff = order_stops
    if len(pickups) == 1:
        return [tuple(pickups)], dropoff
    return [tuple(pickups), (pickups[1], pickups[0])], dropoff


def place(plans, order_stops, traffic):
    variants, dropoff = _pickup_orders(order_stops)
    best = None  # (gain, courier_id, pickup_pos, dropoff_pos, extra_seconds, pickups)
    for plan in sorted(plans, key=lambda c: c.courier_id):
        for pickups in variants:
            found = _best_in_plan(plan, pickups, dropoff, traffic)
            if found is not None and (best is None or found[0] > best[0]):
                best = (found[0], plan.courier_id) + found[1:] + (pickups,)
    if best is None:
        return None
    scarce = _scarcity(plans)
    share = PLENTY_SHARE + (SCARCE_SHARE - PLENTY_SHARE) * scarce // 100
    net = best[0] * 100 - SECOND_COST * scarce * best[4] // 100
    if net < share * dropoff.price:
        return None
    return best[1], best[2], best[3], tuple(s.action for s in best[5])


def select_dispatches(plans, now, traffic, unplanned=()):
    """Each on-shift courier with room gets the planned orders whose first pickups come first
    in its plan and whose ready_at is at most DISPATCH_WINDOW after `now`, passing over the
    others. Then no on-shift courier may stay idle (hold nothing) while an accepted order is
    undispatched past its `promised_by` (invariant 4): such an order, planned for a courier
    that is busy or for none, goes to an idle courier instead, the oldest promise first, the
    lowest courier_id first. The pair (courier_id, order_id) of an order moved this way names
    a courier other than its planner."""
    plans = sorted(plans, key=lambda c: c.courier_id)
    out, given = [], set()
    for plan in plans:
        if not _on_shift(plan.shift, now):
            continue
        room = plan.capacity - len(plan.held)
        held = set(plan.held)
        planned, seen = [], set()
        for s in plan.stops:
            if s.action != "dropoff" and s.order_id not in held and s.order_id not in seen:
                seen.add(s.order_id)
                if s.ready_at - DISPATCH_WINDOW <= now:
                    planned.append(s.order_id)
        out.extend((plan.courier_id, oid) for oid in planned[:room])
        given.update(planned[:room])
    idle = [p.courier_id for p in plans
            if _on_shift(p.shift, now) and not p.held
            and not any(c == p.courier_id for c, _ in out)]
    overdue = set((s.promised_by, s.order_id) for plan in plans for s in plan.stops
                  if s.action != "dropoff" and s.order_id not in plan.held
                  and s.order_id not in given and s.promised_by < now)
    overdue.update(u for u in unplanned if u[0] < now)
    out.extend((cid, oid) for cid, (_, oid) in zip(idle, sorted(overdue)))
    return out
