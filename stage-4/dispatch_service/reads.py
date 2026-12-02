"""Read-only views: the ledger with running totals, and orders, couriers and the summary as
they stood at a time of the day."""
import bisect

from .money import delivered_value, undelivered_value

PAST_FIELDS = ("picked_up_at", "second_picked_up_at", "delivered_at", "cancelled_at")
PRIVATE_FIELDS = ("pay", "history")


def dispatch_at(o, as_of):
    """(courier_id, dispatched_at) of the order as it stood at `as_of`: dispatches an
    undo or an offline report took back count until then."""
    periods = o["history"] + ([[o["courier_id"], o["dispatched_at"], None]]
                              if o["dispatched_at"] is not None else [])
    for cid, d, released in periods:
        if d <= as_of and (released is None or as_of < released):
            return cid, d
    return None, None


class Ledger:
    """Ledger entries in the order the deliveries were accepted. A late report can deliver an
    order at a time before an earlier entry's, so `delivered_at` need not rise along the
    entries; running sums serve the usual case (it does) with a bisect, a scan otherwise."""

    def __init__(self):
        self.entries = []
        self.keys = []        # storage key of each entry; rises along the entries
        self.next_key = 0
        self.pos = {}
        self.at = []          # delivered_at of each entry
        self.vals = []        # value of each entry's order
        self.sums = [(0, 0, 0, 0)]    # restaurant, courier, platform, value after n entries
        self.sorted = True

    def append(self, entry, order, key=None):
        r, c, p, v = self.sums[-1]
        if key is None:
            key = self.next_key
        self.next_key = key + 1
        self.keys.append(key)
        val = delivered_value(order["price"], order["promised_by"], order["delivered_at"])
        self.sorted = self.sorted and (not self.at or order["delivered_at"] >= self.at[-1])
        self.pos[entry["order_id"]] = len(self.entries)
        self.entries.append(entry)
        self.at.append(order["delivered_at"])
        self.vals.append(val)
        self.sums.append((r + entry["restaurant"] + entry["second_restaurant"],
                          c + entry["courier"], p + entry["platform"], v + val))

    def remove(self, order_id, orders):
        """Take an entry out (an undone delivery); returns its storage key."""
        i = self.pos[order_id]
        top = self.next_key
        entries, keys = self.entries, self.keys
        key = keys[i]
        rest = [(entries[n], orders[entries[n]["order_id"]], keys[n])
                for n in range(i + 1, len(entries))]
        del entries[i:], keys[i:], self.at[i:], self.vals[i:], self.sums[i + 1:]
        del self.pos[order_id]
        self.sorted = all(entries_at >= prev for prev, entries_at in zip(self.at, self.at[1:]))
        for e, o, k in rest:
            self.append(e, o, k)
        self.next_key = max(self.next_key, top)
        return key

    def totals(self, at):
        """(delivered count, restaurant, courier, platform, value) of deliveries made at or
        before `at`."""
        if self.sorted:
            n = bisect.bisect_right(self.at, at)
            return (n,) + self.sums[n]
        n = r = c = p = v = 0
        for e, d, val in zip(self.entries, self.at, self.vals):
            if d <= at:
                n += 1
                r, c, p, v = (r + e["restaurant"] + e["second_restaurant"], c + e["courier"],
                              p + e["platform"], v + val)
        return n, r, c, p, v

    def page(self, limit, after):
        start = 0 if after is None else self.pos[after] + 1
        return self.entries[start:start + limit], start + limit < len(self.entries)


def public_order(o, as_of=None, etas=None):
    d = {k: v for k, v in o.items() if k not in PRIVATE_FIELDS}
    if as_of is None:
        d["eta"] = etas.of(o) if etas is not None else None
        return d
    d["eta"] = None
    for k in PAST_FIELDS:
        if d[k] is not None and d[k] > as_of:
            d[k] = None
    d["courier_id"], d["dispatched_at"] = dispatch_at(o, as_of)
    both = d["picked_up_at"] is not None and (d["second_restaurant_id"] is None
                                              or d["second_picked_up_at"] is not None)
    d["status"] = ("delivered" if d["delivered_at"] is not None else
                   "picked_up" if both else
                   "cancelled" if d["cancelled_at"] is not None else
                   "dispatched" if d["dispatched_at"] is not None else "placed")
    return d


def public_courier(c):
    route = [{"order_id": s[0], "action": s[1]} for s in c["plan"] if s[0] in c["held"]]
    return {"courier_id": c["courier_id"],
            "status": "idle" if not route else
            "to_dropoff" if route[0]["action"] == "dropoff" else "to_pickup",
            "location": c["location"], "order_id": route[0]["order_id"] if route else None,
            "delivered_count": c["delivered_count"], "capacity": c["capacity"],
            "shift": c["shift"], "offline": c["offline"],
            "order_ids": list(c["held"]), "route": route}


def summary(st, as_of=None):
    at = st.max_at if as_of is None else as_of
    n, rest, cour, plat, value = st.ledger.totals(at)
    accepted = bisect.bisect_right(st.order_index, (at, "\U0010ffff"))
    cancelled = 0
    for _, oid in st.order_index[:accepted]:
        o = st.orders[oid]
        d, c = o["delivered_at"], o["cancelled_at"]
        if c is not None and c <= at:
            cancelled += 1
        elif d is None or d > at:
            value += undelivered_value(o["price"], o["promised_by"], at)
    return {"at": at, "accepted": accepted, "delivered": n, "cancelled": cancelled,
            "value": value,
            "restaurant_total": rest, "courier_total": cour, "platform_total": plat}


def list_orders(st, status, limit, after, etas=None):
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
        out.append(public_order(o, None, etas))
    return out, more
