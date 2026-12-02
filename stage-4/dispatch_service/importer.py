"""Strict validation of an exported state document (spec section 11): a stage-4 export
(version 4) or one exported by an earlier stage's service (versions 3, 2 and 1).
Older documents are upgraded to the stage-4 form: no scheduled orders, no shifts, 20 s per
block, no cancelled order, no second restaurant, no offline courier and nothing to undo; a
stage-1 courier has capacity 1 and its route and holds come from its orders."""
from .errors import validation
from .validation import is_int

ORDER_KEYS = {"order_id", "customer_id", "restaurant_id", "dropoff", "price", "status",
              "placed_at", "ready_at", "promised_by", "courier_id", "dispatched_at",
              "picked_up_at", "delivered_at"}
ORDER_KEYS_V2 = ORDER_KEYS | {"pay"}
ORDER_KEYS_V3 = ORDER_KEYS_V2 | {"scheduled_for"}
COURIER_KEYS_V1 = {"courier_id", "status", "location", "order_id", "delivered_count", "queue"}
COURIER_KEYS = {"courier_id", "location", "delivered_count", "capacity", "held", "plan",
                "moving", "left_at"}
COURIER_KEYS_V3 = COURIER_KEYS | {"shift", "last_report_at"}
ORDER_KEYS_V4 = ORDER_KEYS_V3 | {"second_restaurant_id", "second_ready_at",
                                 "second_picked_up_at", "cancelled_at", "history"}
COURIER_KEYS_V4 = COURIER_KEYS_V3 | {"offline", "last"}

LEDGER_KEYS = {"order_id", "courier_id", "restaurant_id", "price", "restaurant", "courier",
               "platform"}
LEDGER_KEYS_V4 = LEDGER_KEYS | {"second_restaurant_id", "second_restaurant"}
ACTIONS = ("pickup", "second_pickup", "dropoff")
IDEM_KEYS = {"caller", "key", "path", "body", "status", "response"}
TOP_KEYS = {"format", "version", "config", "max_at", "next_order", "couriers", "orders",
            "ledger", "idempotency"}


def _need(cond):
    if not cond:
        raise validation("not a document this service exported")


def _keys(d, keys):
    _need(isinstance(d, dict) and set(d) == keys)


def _str(v):
    _need(isinstance(v, str) and v != "")


def _int(v, lo=0):
    _need(is_int(v) and v >= lo)


def _opt_int(v):
    _need(v is None or (is_int(v) and v >= 0))


def _loc_list(v):
    _need(isinstance(v, list) and len(v) == 2 and all(is_int(n) and 0 <= n <= 399 for n in v))


def _loc_dict(v):
    _keys(v, {"x", "y"})
    _need(all(is_int(v[k]) and 0 <= v[k] <= 399 for k in "xy"))


def _shift(v):
    _need(v is None or (isinstance(v, dict) and set(v) == {"start", "end"}
                        and all(is_int(v[k]) and v[k] >= 0 for k in v) and v["start"] < v["end"]))


def _traffic(rows):
    _need(isinstance(rows, list) and rows and all(
        isinstance(r, list) and len(r) == 2 and is_int(r[0]) and is_int(r[1])
        and 5 <= r[1] <= 120 for r in rows))
    _need(rows[0][0] == 0 and all(a[0] < b[0] for a, b in zip(rows, rows[1:])))


def _config(cfg, version):
    _keys(cfg, {"restaurants", "couriers", "customers", "ops_token"}
          | ({"traffic"} if version >= 3 else set()))
    if version >= 3:
        _traffic(cfg["traffic"])
    else:
        cfg["traffic"] = [[0, 20]]
    _str(cfg["ops_token"])
    tokens = {cfg["ops_token"]}
    for rid, r in cfg["restaurants"].items():
        _keys(r, {"restaurant_id", "location", "prep_seconds"})
        _need(r["restaurant_id"] == rid)
        _loc_list(r["location"])
        _int(r["prep_seconds"])
    for cid, c in cfg["couriers"].items():
        _keys(c, {"courier_id", "location", "token"}
              | ({"capacity"} if version >= 2 else set()) | ({"shift"} if version >= 3 else set()))
        _need(c["courier_id"] == cid)
        if version >= 3:
            _shift(c["shift"])
        else:
            c["shift"] = None
        if version >= 2:
            _need(is_int(c["capacity"]) and 1 <= c["capacity"] <= 4)
        else:
            c["capacity"] = 1
        _loc_list(c["location"])
        _str(c["token"])
        tokens.add(c["token"])
    for uid, u in cfg["customers"].items():
        _keys(u, {"customer_id", "token"})
        _need(u["customer_id"] == uid)
        _str(u["token"])
        tokens.add(u["token"])
    _need(len(tokens) == 2 + len(cfg["couriers"]) + len(cfg["customers"]) - 1)


def _last(v, order_ids):
    """What a courier's last report changed: None, or what apply_report/undo/offline keep."""
    if v is None:
        return
    _need(isinstance(v, dict) and isinstance(v.get("event"), str))
    if set(v) == {"event"}:
        _need(v["event"] in ("offline", "undo"))
        return
    _keys(v, {"event", "order_id", "location", "plan_index", "held_index", "pay", "since"})
    _need(v["event"] in ("picked_up", "second_picked_up", "delivered")
          and v["order_id"] in order_ids)
    _loc_dict(v["location"])
    _int(v["plan_index"])
    _opt_int(v["held_index"])
    _need(isinstance(v["pay"], dict) and all(k in order_ids and is_int(a)
                                             for k, a in v["pay"].items()))
    _need(isinstance(v["since"], list) and all(s in order_ids for s in v["since"]))


def _courier_v2(c, cfg, order_ids, version, orders):
    if version >= 4:
        _need(isinstance(c["offline"], bool))
        _last(c["last"], order_ids)
    else:
        c["offline"], c["last"] = False, None
    if version >= 3:
        _need(c["shift"] == cfg["couriers"][c["courier_id"]]["shift"])
        _opt_int(c["last_report_at"])
    else:
        c["shift"] = None
        c["last_report_at"] = _last_report(c, orders)
    _need(c["capacity"] == cfg["couriers"][c["courier_id"]]["capacity"])
    _need(isinstance(c["held"], list) and all(h in order_ids for h in c["held"]))
    _need(len(set(c["held"])) == len(c["held"]) <= c["capacity"])
    _need(isinstance(c["plan"], list))
    for s in c["plan"]:
        _need(isinstance(s, list) and len(s) == 2 and s[0] in order_ids
              and s[1] in (ACTIONS if version >= 4 else ACTIONS[::2]))
    _need(isinstance(c["moving"], bool))
    _int(c["left_at"])


def _order_v4(o, cfg):
    _need(o["second_restaurant_id"] is None or (
        o["second_restaurant_id"] in cfg["restaurants"]
        and o["second_restaurant_id"] != o["restaurant_id"]))
    _opt_int(o["second_ready_at"])
    _opt_int(o["second_picked_up_at"])
    _opt_int(o["cancelled_at"])
    _need(isinstance(o["history"], list) and all(
        isinstance(h, list) and len(h) == 3 and h[0] in cfg["couriers"]
        and is_int(h[1]) and is_int(h[2]) for h in o["history"]))


def _last_report(c, orders):
    """When the courier made its last report: the latest pick-up or delivery of its orders."""
    times = [t for o in orders if o["courier_id"] == c["courier_id"]
             for t in (o["picked_up_at"], o["delivered_at"]) if t is not None]
    return max(times) if times else None


def _upgrade_courier(c, cfg, orders, order_ids):
    """A stage-1 courier: its one order becomes its route, its queue its planned orders."""
    _need(c["status"] in ("idle", "to_pickup", "to_dropoff"))
    _need(c["order_id"] is None or c["order_id"] in order_ids)
    _need(isinstance(c["queue"], list) and all(q in order_ids for q in c["queue"]))
    by_id = {o["order_id"]: o for o in orders}
    held, plan, left_at = [], [], 0
    if c["status"] != "idle":
        _need(c["order_id"] is not None)
        o = by_id[c["order_id"]]
        held = [o["order_id"]]
        if c["status"] == "to_pickup":
            plan = [[o["order_id"], "pickup"], [o["order_id"], "dropoff"]]
            left_at = o["dispatched_at"] or 0
        else:
            plan = [[o["order_id"], "dropoff"]]
            left_at = o["picked_up_at"] or 0
    for q in c["queue"]:
        plan += [[q, "pickup"], [q, "dropoff"]]
    return {"courier_id": c["courier_id"], "location": c["location"],
            "delivered_count": c["delivered_count"], "capacity": 1, "held": held,
            "plan": plan, "moving": c["status"] != "idle", "left_at": left_at,
            "shift": None, "last_report_at": _last_report(c, orders),
            "offline": False, "last": None}


def validate(doc):
    try:
        _keys(doc, TOP_KEYS)
        _need(doc["format"] == "dispatch-state" and doc["version"] in (1, 2, 3, 4)
              and is_int(doc["version"]))
        version = doc["version"]
        cfg = doc["config"]
        _config(cfg, version)
        _int(doc["max_at"])
        _int(doc["next_order"], 1)
        _need(all(isinstance(doc[k], list) for k in ("couriers", "orders", "ledger",
                                                     "idempotency")))
        order_ids = set()
        for o in doc["orders"]:
            _keys(o, ORDER_KEYS if version == 1 else ORDER_KEYS_V2 if version == 2
                  else ORDER_KEYS_V3 if version == 3 else ORDER_KEYS_V4)
            if version == 1:
                o["pay"] = 0
            else:
                _int(o["pay"])
            if version < 3:
                o["scheduled_for"] = None
            else:
                _opt_int(o["scheduled_for"])
            if version < 4:
                o.update(second_restaurant_id=None, second_ready_at=None,
                         second_picked_up_at=None, cancelled_at=None, history=[])
            else:
                _order_v4(o, cfg)
            _str(o["order_id"])
            _need(o["order_id"] not in order_ids)
            order_ids.add(o["order_id"])
            _need(o["restaurant_id"] in cfg["restaurants"])
            _need(o["customer_id"] in cfg["customers"])
            _loc_dict(o["dropoff"])
            _need(o["status"] in ("placed", "dispatched", "picked_up", "delivered")
                  or (version >= 4 and o["status"] == "cancelled"))
            _need(o["courier_id"] is None or o["courier_id"] in cfg["couriers"])
            for k in ("price", "placed_at", "ready_at", "promised_by"):
                _int(o[k])
            for k in ("dispatched_at", "picked_up_at", "delivered_at"):
                _opt_int(o[k])
        seen, upgraded = set(), []
        for c in doc["couriers"]:
            _keys(c, COURIER_KEYS_V1 if version == 1 else COURIER_KEYS if version == 2
                  else COURIER_KEYS_V3 if version == 3 else COURIER_KEYS_V4)
            _need(c["courier_id"] in cfg["couriers"] and c["courier_id"] not in seen)
            seen.add(c["courier_id"])
            _loc_dict(c["location"])
            _int(c["delivered_count"])
            if version >= 2:
                _courier_v2(c, cfg, order_ids, version, doc["orders"])
            else:
                upgraded.append(_upgrade_courier(c, cfg, doc["orders"], order_ids))
        _need(seen == set(cfg["couriers"]))
        if version == 1:
            doc["couriers"] = upgraded
        ledger_ids = set()
        for e in doc["ledger"]:
            _keys(e, LEDGER_KEYS_V4 if version >= 4 else LEDGER_KEYS)
            if version < 4:
                e.update(second_restaurant_id=None, second_restaurant=0)
            _need(e["second_restaurant_id"] is None
                  or e["second_restaurant_id"] in cfg["restaurants"])
            _int(e["second_restaurant"])
            _need(e["order_id"] in order_ids and e["order_id"] not in ledger_ids)
            ledger_ids.add(e["order_id"])
            _need(e["courier_id"] in cfg["couriers"] and e["restaurant_id"] in cfg["restaurants"])
            for k in ("price", "restaurant", "courier", "platform"):
                _int(e[k])
            _need(e["restaurant"] + e["second_restaurant"] + e["courier"] + e["platform"]
                  == e["price"])
        pairs = set()
        for r in doc["idempotency"]:
            _keys(r, IDEM_KEYS)
            _need(isinstance(r["caller"], str) and isinstance(r["key"], str))
            _need(isinstance(r["path"], str) and is_int(r["status"]))
            _need(isinstance(r["response"], dict))
            _need((r["caller"], r["key"]) not in pairs)
            pairs.add((r["caller"], r["key"]))
    except (KeyError, TypeError, AttributeError):
        raise validation("not a document this service exported")
    return doc
