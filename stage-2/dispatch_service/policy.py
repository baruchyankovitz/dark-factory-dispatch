"""Decision module: the section 12 starting policy.

Pure: no I/O, no clock, no randomness, no hidden state. The same input always
gives the same decisions. Every search is a fixed loop over the plans and queue positions.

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


def _run(free_at, free_loc, queue):
    """Like evaluate, plus the time the courier is free again: (feasible, value, end)."""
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
    return feasible, total, t


# Scarcity of courier time, observed from the queues: queued orders per courier, in percent.
# Below SCARCE_LOW nothing is scarce and the reference rule applies unchanged; at SCARCE_HIGH
# and above the full opportunity-cost rule applies; in between it ramps linearly.
SCARCE_LOW = 60
SCARCE_HIGH = 100
# Value of one courier second when time is scarce, in percent of one unit of value.
SECOND_VALUE_PCT = 150


def place(plans, order):
    """Best insertion as in the reference (largest gain, then lowest courier_id, then earliest
    position).  The order is accepted when its gain, less the courier time it uses (SECOND_VALUE_PCT per
    second, scaled by scarcity), still reaches a share of its price: 3/4 when time is
    plentiful, 3/5 when it is scarce."""
    best = None  # (gain, courier_id, position, extra seconds)
    queued = 0
    for plan in sorted(plans, key=lambda c: c.courier_id):
        queue = tuple(plan.queue)
        queued += len(queue)
        _, base, base_end = _run(plan.free_at, plan.free_loc, queue)
        for pos in range(len(queue) + 1):
            candidate = queue[:pos] + (order,) + queue[pos:]
            feasible, value, end = _run(plan.free_at, plan.free_loc, candidate)
            if not feasible:
                continue
            gain = value - base
            if best is None or gain > best[0]:
                best = (gain, plan.courier_id, pos, end - base_end)
    if best is None:
        return None
    gain, courier_id, pos, extra = best
    scarcity = queued * 100 // len(plans)
    w = min(100, max(0, (scarcity - SCARCE_LOW) * 100 // (SCARCE_HIGH - SCARCE_LOW)))
    # gain - 1.5*extra*w/100 >= (3/4 - 3/20*w/100) * price, all times 10000
    if gain * 10000 - extra * w * SECOND_VALUE_PCT < (7500 - 15 * w) * order.price:
        return None
    return courier_id, pos


def select_dispatches(plans):
    return [(c.courier_id, c.queue[0].order_id)
            for c in sorted(plans, key=lambda c: c.courier_id)
            if c.idle and c.queue]
