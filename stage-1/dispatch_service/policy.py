"""Decision module: the section 12 starting policy.

Pure: no I/O, no clock, no randomness, no hidden state. The same input always
gives the same decisions.

Interface
---------
place(plans, order) -> (courier_id, position) | None
    Where to queue a newly placed order, or None to refuse it.
select_dispatches(plans) -> [(courier_id, order_id), ...]
    Which queued order each idle courier is given now.

`plans` is a sequence of CourierPlan; `order` is a QueuedOrder.
"""
from collections import namedtuple

from .geo import travel_seconds
from .money import delivered_value

# loc values are (x, y) tuples.
QueuedOrder = namedtuple("QueuedOrder", "order_id rloc ready_at dloc promised_by price")
# idle: courier can be dispatched now. free_at / free_loc: when and where the
# courier is next free (for an idle courier: now, and where it stands).
CourierPlan = namedtuple("CourierPlan", "courier_id idle free_at free_loc queue")


def evaluate(free_at, free_loc, queue):
    """Return (feasible, value) of carrying `queue` in turn."""
    t, p = free_at, free_loc
    total = 0
    feasible = True
    for o in queue:
        if t > o.promised_by:
            feasible = False
        pickup = max(t + travel_seconds(p, o.rloc), o.ready_at)
        arrive = pickup + travel_seconds(o.rloc, o.dloc)
        if arrive - o.promised_by > 1800:
            feasible = False
        total += delivered_value(o.price, o.promised_by, arrive)
        t, p = arrive, o.dloc
    return feasible, total


def place(plans, order):
    best = None  # (gain, courier_id, position)
    for plan in sorted(plans, key=lambda c: c.courier_id):
        queue = tuple(plan.queue)
        base = evaluate(plan.free_at, plan.free_loc, queue)[1]
        for pos in range(len(queue) + 1):
            candidate = queue[:pos] + (order,) + queue[pos:]
            feasible, value = evaluate(plan.free_at, plan.free_loc, candidate)
            if not feasible:
                continue
            gain = value - base
            if best is None or gain > best[0]:
                best = (gain, plan.courier_id, pos)
    if best is None or best[0] * 4 < 3 * order.price:
        return None
    return best[1], best[2]


def select_dispatches(plans):
    return [(c.courier_id, c.queue[0].order_id)
            for c in sorted(plans, key=lambda c: c.courier_id)
            if c.idle and c.queue]
