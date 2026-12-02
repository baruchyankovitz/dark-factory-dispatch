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


def order_body(body, restaurants):
    require_object(body, ("restaurant_id", "dropoff", "price", "at"))
    rid = non_empty_str(body["restaurant_id"], "restaurant_id")
    drop = location(body["dropoff"], "dropoff")
    price = int_in(body["price"], 1000, 100000, "price")
    at = at_value(body["at"])
    if rid not in restaurants:
        raise validation("unknown restaurant_id")
    return rid, drop, price, at


def report_body(body):
    require_object(body, ("event", "order_id", "at"))
    if body["event"] not in ("picked_up", "delivered"):
        raise validation("unknown event")
    return body["event"], non_empty_str(body["order_id"], "order_id"), at_value(body["at"])


def tick_body(body):
    require_object(body, ("at",))
    return at_value(body["at"])


def reset_body(body):
    require_object(body, ("restaurants", "couriers", "customers", "ops_token"))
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
        require_object(c, ("courier_id", "location", "token"), optional=("capacity",))
        cid = non_empty_str(c["courier_id"], "courier_id")
        if cid in couriers:
            raise validation("duplicate courier_id")
        unique_token(c["token"])
        couriers[cid] = {"courier_id": cid, "location": list(location(c["location"])),
                         "token": c["token"],
                         "capacity": int_in(c.get("capacity", 1), 1, 4, "capacity")}
    for u in body["customers"]:
        require_object(u, ("customer_id", "token"))
        uid = non_empty_str(u["customer_id"], "customer_id")
        if uid in customers:
            raise validation("duplicate customer_id")
        unique_token(u["token"])
        customers[uid] = {"customer_id": uid, "token": u["token"]}
    return {"restaurants": restaurants, "couriers": couriers, "customers": customers,
            "ops_token": ops}
