"""Read-only views: the ledger with running totals, and orders, couriers and the summary as
they stood at a time of the day."""
import bisect

from .money import delivered_value, undelivered_value

PAST_FIELDS = ("dispatched_at", "picked_up_at", "delivered_at")


class Ledger:
    """Ledger entries in the order the deliveries were accepted, which is also the order of
    their `delivered_at`; with running sums so a past total is a bisect."""

    def __init__(self):
        self.entries = []
        self.pos = {}
        self.at = []          # delivered_at of each entry
        self.sums = [(0, 0, 0, 0)]    # restaurant, courier, platform, value after n entries

    def append(self, entry, order):
        r, c, p, v = self.sums[-1]
        self.pos[entry["order_id"]] = len(self.entries)
        self.entries.append(entry)
        self.at.append(order["delivered_at"])
        self.sums.append((r + entry["restaurant"], c + entry["courier"], p + entry["platform"],
                          v + delivered_value(order["price"], order["promised_by"],
                                              order["delivered_at"])))

    def upto(self, at):
        """Number of entries delivered at or before `at`."""
        return bisect.bisect_right(self.at, at)

    def page(self, limit, after):
        start = 0 if after is None else self.pos[after] + 1
        return self.entries[start:start + limit], start + limit < len(self.entries)


def public_order(o, as_of=None):
    d = {k: v for k, v in o.items() if k != "pay"}
    if as_of is None:
        return d
    for k in PAST_FIELDS:
        if d[k] is not None and d[k] > as_of:
            d[k] = None
    if d["dispatched_at"] is None:
        d["courier_id"] = None
    d["status"] = ("delivered" if d["delivered_at"] is not None else
                   "picked_up" if d["picked_up_at"] is not None else
                   "dispatched" if d["dispatched_at"] is not None else "placed")
    return d


def public_courier(c):
    route = [{"order_id": s[0], "action": s[1]} for s in c["plan"] if s[0] in c["held"]]
    return {"courier_id": c["courier_id"],
            "status": "idle" if not route else
            "to_dropoff" if route[0]["action"] == "dropoff" else "to_pickup",
            "location": c["location"], "order_id": route[0]["order_id"] if route else None,
            "delivered_count": c["delivered_count"], "capacity": c["capacity"],
            "order_ids": list(c["held"]), "route": route}


def summary(st, as_of=None):
    at = st.max_at if as_of is None else as_of
    n = st.ledger.upto(at)
    rest, cour, plat, value = st.ledger.sums[n]
    accepted = bisect.bisect_right(st.order_index, (at, "\U0010ffff"))
    for _, oid in st.order_index[:accepted]:
        o = st.orders[oid]
        d = o["delivered_at"]
        if d is None or d > at:
            value += undelivered_value(o["price"], o["promised_by"], at)
    return {"at": at, "accepted": accepted, "delivered": n, "value": value,
            "restaurant_total": rest, "courier_total": cour, "platform_total": plat}


def list_orders(st, status, limit, after):
    start = 0
    if after is not None:
        o = st.orders[after]
        start = bisect.bisect_right(st.order_index, (o["placed_at"], after))
    out, more = [], False
    for _, oid in st.order_index[start:]:
        o = st.orders[oid]
        if status is not None and o["status"] != status:
            continue
        if len(out) == limit:
            more = True
            break
        out.append(public_order(o))
    return out, more
