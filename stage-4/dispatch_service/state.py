"""In-memory service state and its persistence. Every mutation records its writes in
`self.ops`, which the caller hands to the store before responding.

A courier is a dict: courier_id, location, delivered_count, capacity,
  held   - ids of the orders it holds, in the order they were dispatched,
  plan   - [[order_id, action], ...]: its route's stops plus the stops of orders planned
           for it and not yet dispatched,
  moving - True from the response that sends it on its way until it reports its first stop,
  left_at - the `at` of the response that sent it on its way (it left from `location`, which
           only changes at a report),
  shift   - {"start", "end"} or None,
  last_report_at - `at` of its last accepted report, None if it has made none.
Its route is the plan restricted to the orders it holds (see `route_of`).
"""
import json

from .reads import Ledger


def jd(obj):
    return json.dumps(obj, separators=(",", ":"), sort_keys=True)


def loc_dict(t):
    return {"x": t[0], "y": t[1]}


def route_of(c):
    held = set(c["held"])
    return [s for s in c["plan"] if s[0] in held]


class State:
    def __init__(self):
        self.ops = []
        self.clear = False
        self._empty({"restaurants": {}, "couriers": {}, "customers": {}, "ops_token": None,
                      "traffic": [[0, 20]]})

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
        self.traffic = tuple((r[0], r[1]) for r in cfg["traffic"])
        self.couriers = {}
        for cid, c in cfg["couriers"].items():
            self.couriers[cid] = {"courier_id": cid, "location": loc_dict(c["location"]),
                                  "delivered_count": 0, "capacity": c.get("capacity", 1),
                                  "held": [], "plan": [], "moving": False, "left_at": 0,
                                  "shift": c.get("shift"), "last_report_at": None}
        self.courier_ids = sorted(self.couriers)
        self.orders = {}
        self.order_index = []
        self.ledger = Ledger()
        self.idem = {}
        self.max_at = 0
        self.next_order = 1
        self.stop_cache = {}

    def reset(self, cfg):
        self._empty(cfg)
        self.ops = [("config", jd(cfg))]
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
    def _adopt(self, cfg, max_at, next_order, couriers, orders, ledger, idem):
        self._empty(cfg)
        self.max_at, self.next_order = max_at, next_order
        for c in couriers:
            self.couriers[c["courier_id"]] = c
        for o in orders:
            self.orders[o["order_id"]] = o
        self.order_index = sorted((o["placed_at"], i) for i, o in self.orders.items())
        for e in ledger:
            self.ledger.append(e, self.orders[e["order_id"]])
        for rec in idem:
            self.idem[(rec["caller"], rec["key"])] = rec

    def load(self, rows):
        kv = dict(rows)
        if "config" not in kv:
            return
        st = json.loads(kv["state"])
        couriers = [json.loads(v) for k, v in kv.items() if k.startswith("courier:")]
        orders = [json.loads(v) for k, v in kv.items() if k.startswith("order:")]
        ledger = [json.loads(v) for k, v in sorted(kv.items()) if k.startswith("ledger:")]
        idem = [json.loads(v) for k, v in kv.items() if k.startswith("idem:")]
        self._adopt(json.loads(kv["config"]), st["max_at"], st["next_order"],
                    couriers, orders, ledger, idem)

    def export(self):
        return {"format": "dispatch-state", "version": 3, "config": self.cfg,
                "max_at": self.max_at, "next_order": self.next_order,
                "couriers": list(self.couriers.values()),
                "orders": [self.orders[i] for _, i in self.order_index],
                "ledger": self.ledger.entries, "idempotency": list(self.idem.values())}

    def import_doc(self, doc):
        """doc is validated and normalised (importer.validate); persists the full state."""
        self._adopt(doc["config"], doc["max_at"], doc["next_order"], doc["couriers"],
                    doc["orders"], doc["ledger"], doc["idempotency"])
        self.ops = [("config", jd(self.cfg)), self._state_op()]
        self.ops += [("courier:" + c, jd(v)) for c, v in self.couriers.items()]
        self.ops += [("order:" + i, jd(o)) for i, o in self.orders.items()]
        self.ops += [("ledger:%08d" % n, jd(e)) for n, e in enumerate(self.ledger.entries)]
        self.ops += [(self._idem_key(r["caller"], r["key"]), jd(r)) for r in self.idem.values()]
        self.clear = True

    # ---- small writers ---------------------------------------------------
    def put_order(self, o):
        self.ops.append(("order:" + o["order_id"], jd(o)))

    def put_courier(self, c):
        self.ops.append(("courier:" + c["courier_id"], jd(c)))

    def put_ledger(self, entry, order):
        self.ops.append(("ledger:%08d" % len(self.ledger.entries), jd(entry)))
        self.ledger.append(entry, order)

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
