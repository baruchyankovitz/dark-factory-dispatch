"""Request body validation. Every function raises ApiError(422) on failure."""
from .errors import validation


def is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def require_object(body, fields, optional=()):
    if not isinstance(body, dict):
        raise validation("body must be an object")
    keys = set(body)
    if not set(fields) <= keys or not keys <= set(fields) | set(optional):
        raise validation("fields must be exactly: " + ", ".join(sorted(fields)))
    return body


def int_in(v, lo, hi, name):
    if not is_int(v) or v < lo or (hi is not None and v > hi):
        raise validation(f"{name} out of range")
    return v


def location(v, name="location"):
    require_object(v, ("x", "y"))
    return (int_in(v["x"], 0, 399, name + ".x"), int_in(v["y"], 0, 399, name + ".y"))


def non_empty_str(v, name):
    if not isinstance(v, str) or not v:
        raise validation(f"{name} must be a non-empty string")
    return v


def at_value(v):
    return int_in(v, 0, None, "at")


def shift(v):
    require_object(v, ("start", "end"))
    start, end = int_in(v["start"], 0, None, "shift.start"), int_in(v["end"], 0, None, "shift.end")
    if start >= end:
        raise validation("shift.start must be below shift.end")
    return {"start": start, "end": end}


def traffic_table(v):
    """[[from, seconds_per_block], ...]: first from 0, from strictly rising."""
    if not isinstance(v, list) or not v:
        raise validation("traffic must be a non-empty list")
    rows = []
    for e in v:
        require_object(e, ("from", "seconds_per_block"))
        rows.append([int_in(e["from"], 0, None, "traffic.from"),
                     int_in(e["seconds_per_block"], 5, 120, "seconds_per_block")])
    if rows[0][0] != 0 or any(a[0] >= b[0] for a, b in zip(rows, rows[1:])):
        raise validation("traffic must start at 0 and rise strictly")
    return rows


def order_body(body, restaurants):
    require_object(body, ("restaurant_id", "dropoff", "price", "at"),
                   optional=("scheduled_for", "second_restaurant_id"))
    rid = non_empty_str(body["restaurant_id"], "restaurant_id")
    drop = location(body["dropoff"], "dropoff")
    price = int_in(body["price"], 1000, 100000, "price")
    at = at_value(body["at"])
    if rid not in restaurants:
        raise validation("unknown restaurant_id")
    scheduled = None
    if "scheduled_for" in body:
        scheduled = int_in(body["scheduled_for"], 0, None, "scheduled_for")
        if scheduled < at + restaurants[rid]["prep_seconds"]:
            raise validation("scheduled_for is earlier than at plus preparation time")
    second = None
    if "second_restaurant_id" in body:
        second = body["second_restaurant_id"]
        if not isinstance(second, str) or second not in restaurants or second == rid:
            raise validation("second_restaurant_id must name another known restaurant")
    return rid, drop, price, at, scheduled, second


def cancel_body(body):
    require_object(body, ("at",))
    return at_value(body["at"])


EVENTS = ("picked_up", "second_picked_up", "delivered", "offline", "undo")


def report_body(body):
    """(event, order_id, at); order_id is None for `offline`, which takes none."""
    if isinstance(body, dict) and body.get("event") == "offline":
        require_object(body, ("event", "at"))
        return "offline", None, at_value(body["at"])
    require_object(body, ("event", "order_id", "at"))
    if body["event"] not in EVENTS or body["event"] == "offline":
        raise validation("unknown event")
    return body["event"], non_empty_str(body["order_id"], "order_id"), at_value(body["at"])


def tick_body(body):
    require_object(body, ("at",))
    return at_value(body["at"])


def reset_body(body):
    require_object(body, ("restaurants", "couriers", "customers", "ops_token"),
                   optional=("traffic",))
    for key in ("restaurants", "couriers", "customers"):
        if not isinstance(body[key], list):
            raise validation(key + " must be a list")
    ops = non_empty_str(body["ops_token"], "ops_token")
    tokens = {ops}

    def unique_token(t):
        non_empty_str(t, "token")
        if t in tokens:
            raise validation("duplicate token")
        tokens.add(t)

    restaurants, couriers, customers = {}, {}, {}
    for r in body["restaurants"]:
        require_object(r, ("restaurant_id", "location", "prep_seconds"))
        rid = non_empty_str(r["restaurant_id"], "restaurant_id")
        if rid in restaurants:
            raise validation("duplicate restaurant_id")
        restaurants[rid] = {"restaurant_id": rid, "location": list(location(r["location"])),
                            "prep_seconds": int_in(r["prep_seconds"], 0, None, "prep_seconds")}
    for c in body["couriers"]:
        require_object(c, ("courier_id", "location", "token"), optional=("capacity", "shift"))
        cid = non_empty_str(c["courier_id"], "courier_id")
        if cid in couriers:
            raise validation("duplicate courier_id")
        unique_token(c["token"])
        couriers[cid] = {"courier_id": cid, "location": list(location(c["location"])),
                         "token": c["token"],
                         "capacity": int_in(c.get("capacity", 1), 1, 4, "capacity"),
                         "shift": shift(c["shift"]) if "shift" in c else None}
    for u in body["customers"]:
        require_object(u, ("customer_id", "token"))
        uid = non_empty_str(u["customer_id"], "customer_id")
        if uid in customers:
            raise validation("duplicate customer_id")
        unique_token(u["token"])
        customers[uid] = {"customer_id": uid, "token": u["token"]}
    return {"restaurants": restaurants, "couriers": couriers, "customers": customers,
            "ops_token": ops, "traffic": traffic_table(body.get("traffic", [{
                "from": 0, "seconds_per_block": 20}]))}
