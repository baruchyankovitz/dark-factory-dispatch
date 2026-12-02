"""In-memory service state. Every mutation records its writes in `self.ops`,
which the caller hands to the store before responding."""
import bisect
import json

from . import policy
from .geo import travel_seconds
from .money import delivered_value, split, undelivered_value

P = policy.QueuedOrder


def jd(obj):
    return json.dumps(obj, separators=(",", ":"), sort_keys=True)


def tup(loc):
    return (loc["x"], loc["y"])


def loc_dict(t):
    return {"x": t[0], "y": t[1]}


class State:
    def __init__(self):
        self.ops = []
        self.clear = False
        self._empty({"restaurants": {}, "couriers": {}, "customers": {}, "ops_token": None})

    # ---- construction -------------------------------------------------
    def _empty(self, cfg):
        self.cfg = cfg
        self.tokens = {}
        if cfg["ops_token"] is not None:
            self.tokens[cfg["ops_token"]] = ("ops", "ops")
        for cid, c in cfg["couriers"].items():
            self.tokens[c["token"]] = ("courier", cid)
        for uid, u in cfg["customers"].items():
            self.tokens[u["token"]] = ("customer", uid)
        self.couriers = {}
        for cid, c in cfg["couriers"].items():
            self.couriers[cid] = {"courier_id": cid, "status": "idle",
                                  "location": loc_dict(c["location"]), "order_id": None,
                                  "delivered_count": 0, "queue": []}
        self.courier_ids = sorted(self.couriers)
        self.orders = {}
        self.order_index = []
        self.ledger = []
        self.ledger_pos = {}
        self.idem = {}
        self.max_at = 0
        self.next_order = 1

    def reset(self, cfg):
        self._empty(cfg)
        self.ops = []
        self.ops.append(("config", jd(cfg)))
        self.ops.extend(("courier:" + c, jd(v)) for c, v in self.couriers.items())
        self.ops.append(self._state_op())
        self.clear = True

    def take(self):
        ops, clear = self.ops, self.clear
        self.ops, self.clear = [], False
        return ops, clear

    def _state_op(self):
        return ("state", jd({"max_at": self.max_at, "next_order": self.next_order}))

    # ---- persistence ----------------------------------------------------
    def load(self, rows):
        kv = dict(rows)
        if "config" not in kv:
            return
        self._empty(json.loads(kv["config"]))
        st = json.loads(kv["state"])
        self.max_at, self.next_order = st["max_at"], st["next_order"]
        ledger = []
        for k, v in kv.items():
            if k.startswith("courier:"):
                self.couriers[k[8:]] = json.loads(v)
            elif k.startswith("order:"):
                o = json.loads(v)
                self.orders[o["order_id"]] = o
            elif k.startswith("ledger:"):
                ledger.append((int(k[7:]), json.loads(v)))
            elif k.startswith("idem:"):
                rec = json.loads(v)
                self.idem[(rec["caller"], rec["key"])] = rec
        self.order_index = sorted((o["placed_at"], i) for i, o in self.orders.items())
        self.ledger = [e for _, e in sorted(ledger, key=lambda p: p[0])]
        self.ledger_pos = {e["order_id"]: i for i, e in enumerate(self.ledger)}

    def export(self):
        return {"format": "dispatch-state", "version": 1, "config": self.cfg,
                "max_at": self.max_at, "next_order": self.next_order,
                "couriers": list(self.couriers.values()),
                "orders": [self.orders[i] for _, i in self.order_index],
                "ledger": self.ledger, "idempotency": list(self.idem.values())}

    def import_doc(self, doc):
        """doc is already validated; persists the full state."""
        self._empty(doc["config"])
        self.max_at, self.next_order = doc["max_at"], doc["next_order"]
        for c in doc["couriers"]:
            self.couriers[c["courier_id"]] = c
        for o in doc["orders"]:
            self.orders[o["order_id"]] = o
        self.order_index = sorted((o["placed_at"], i) for i, o in self.orders.items())
        self.ledger = list(doc["ledger"])
        self.ledger_pos = {e["order_id"]: i for i, e in enumerate(self.ledger)}
        for rec in doc["idempotency"]:
            self.idem[(rec["caller"], rec["key"])] = rec
        self.ops = [("config", jd(self.cfg)), self._state_op()]
        self.ops += [("courier:" + c, jd(v)) for c, v in self.couriers.items()]
        self.ops += [("order:" + i, jd(o)) for i, o in self.orders.items()]
        self.ops += [("ledger:%08d" % n, jd(e)) for n, e in enumerate(self.ledger)]
        self.ops += [(self._idem_key(r["caller"], r["key"]), jd(r)) for r in self.idem.values()]
        self.clear = True

    # ---- small writers ---------------------------------------------------
    def _put_order(self, o):
        self.ops.append(("order:" + o["order_id"], jd(o)))

    def _put_courier(self, c):
        self.ops.append(("courier:" + c["courier_id"], jd(c)))

    @staticmethod
    def _idem_key(caller, key):
        return "idem:%s\x00%s" % (caller, key)

    def remember(self, caller, key, path, body, status, response):
        rec = {"caller": caller, "key": key, "path": path, "body": body,
               "status": status, "response": response}
        self.idem[(caller, key)] = rec
        self.ops.append((self._idem_key(caller, key), jd(rec)))

    def raise_time(self, at):
        if at > self.max_at:
            self.max_at = at
        self.ops.append(self._state_op())

    # ---- views ------------------------------------------------------------
    def public_courier(self, c):
        return {k: c[k] for k in ("courier_id", "status", "location", "order_id",
                                  "delivered_count")}

    def _queued(self, oid):
        o = self.orders[oid]
        r = self.cfg["restaurants"][o["restaurant_id"]]
        return P(oid, tuple(r["location"]), o["ready_at"], tup(o["dropoff"]),
                 o["promised_by"], o["price"])

    def _free(self, c, now):
        """(idle, free_at, free_loc) of a courier."""
        if c["status"] == "idle":
            return True, now, tup(c["location"])
        o = self.orders[c["order_id"]]
        rloc = tuple(self.cfg["restaurants"][o["restaurant_id"]]["location"])
        drop = tup(o["dropoff"])
        if c["status"] == "to_pickup":
            pickup = max(o["dispatched_at"] + travel_seconds(tup(c["location"]), rloc),
                         o["ready_at"])
        else:
            pickup = o["picked_up_at"]
        return False, max(pickup + travel_seconds(rloc, drop), now), drop

    def plans(self, now):
        out = []
        for cid in self.courier_ids:
            c = self.couriers[cid]
            idle, free_at, free_loc = self._free(c, now)
            out.append(policy.CourierPlan(cid, idle, free_at, free_loc,
                                          tuple(self._queued(o) for o in c["queue"])))
        return out

    # ---- operations ---------------------------------------------------------
    def dispatch_pass(self, at):
        decisions = policy.select_dispatches(self.plans(at))
        out = []
        for cid, oid in decisions:
            c, o = self.couriers[cid], self.orders[oid]
            c["queue"].remove(oid)
            c["status"], c["order_id"] = "to_pickup", oid
            o["status"], o["courier_id"], o["dispatched_at"] = "dispatched", cid, at
            self._put_courier(c)
            self._put_order(o)
            out.append({"courier_id": cid, "order_id": oid})
        return out

    def try_place(self, customer_id, rid, drop, price, at):
        """Returns the new order, or None if refused."""
        r = self.cfg["restaurants"][rid]
        ready = at + r["prep_seconds"]
        promised = ready + travel_seconds(tuple(r["location"]), drop) + 900
        oid = "o%d" % self.next_order
        q = P(oid, tuple(r["location"]), ready, drop, promised, price)
        choice = policy.place(self.plans(at), q)
        if choice is None:
            return None
        cid, pos = choice
        self.next_order += 1
        order = {"order_id": oid, "customer_id": customer_id, "restaurant_id": rid,
                 "dropoff": loc_dict(drop), "price": price, "status": "placed",
                 "placed_at": at, "ready_at": ready, "promised_by": promised,
                 "courier_id": None, "dispatched_at": None, "picked_up_at": None,
                 "delivered_at": None}
        self.orders[oid] = order
        bisect.insort(self.order_index, (at, oid))
        c = self.couriers[cid]
        c["queue"].insert(pos, oid)
        self._put_courier(c)
        self._put_order(order)
        return order

    def apply_report(self, c, event, order_id, at):
        o = self.orders[order_id]
        rloc = self.cfg["restaurants"][o["restaurant_id"]]["location"]
        if event == "picked_up":
            o["status"], o["picked_up_at"] = "picked_up", at
            c["status"] = "to_dropoff"
            c["location"] = loc_dict(rloc)
        else:
            o["status"], o["delivered_at"] = "delivered", at
            c["status"], c["order_id"] = "idle", None
            c["location"] = dict(o["dropoff"])
            c["delivered_count"] += 1
            rest, cour, plat = split(o["price"], tuple(rloc), tup(o["dropoff"]))
            entry = {"order_id": order_id, "courier_id": c["courier_id"],
                     "restaurant_id": o["restaurant_id"], "price": o["price"],
                     "restaurant": rest, "courier": cour, "platform": plat}
            self.ops.append(("ledger:%08d" % len(self.ledger), jd(entry)))
            self.ledger_pos[order_id] = len(self.ledger)
            self.ledger.append(entry)
        self._put_courier(c)
        self._put_order(o)

    def summary(self):
        value = 0
        for o in self.orders.values():
            if o["delivered_at"] is not None:
                value += delivered_value(o["price"], o["promised_by"], o["delivered_at"])
            else:
                value += undelivered_value(o["price"], o["promised_by"], self.max_at)
        return {"at": self.max_at, "accepted": len(self.orders), "delivered": len(self.ledger),
                "value": value,
                "restaurant_total": sum(e["restaurant"] for e in self.ledger),
                "courier_total": sum(e["courier"] for e in self.ledger),
                "platform_total": sum(e["platform"] for e in self.ledger)}

    def list_orders(self, status, limit, after):
        start = 0
        if after is not None:
            o = self.orders[after]
            start = bisect.bisect_right(self.order_index, (o["placed_at"], after))
        out, more = [], False
        for _, oid in self.order_index[start:]:
            o = self.orders[oid]
            if status is not None and o["status"] != status:
                continue
            if len(out) == limit:
                more = True
                break
            out.append(o)
        return out, more

    def list_ledger(self, limit, after):
        start = 0 if after is None else self.ledger_pos[after] + 1
        chunk = self.ledger[start:start + limit]
        return chunk, start + limit < len(self.ledger)
