"""Delivery estimates (spec: Delivery estimates): when each order on its way will be
delivered if every courier makes its route in turn and every trip takes its travel_seconds."""
from .geo import travel_seconds
from .state import route_of


class Etas:
    """Lazy per-courier estimates, worked out from the state as it stands now."""

    def __init__(self, st):
        self.st = st
        self.done = {}

    def _courier(self, c):
        st = self.st
        etas = {}
        t, here, h = (c["left_at"] if c["moving"] else st.max_at), c["location"], st.max_at
        here = (here["x"], here["y"])
        for oid, action in route_of(c):
            o = st.orders[oid]
            if action != "dropoff":
                r = st.cfg["restaurants"][o["restaurant_id"] if action == "pickup"
                                          else o["second_restaurant_id"]]["location"]
                there = (r[0], r[1])
            else:
                there = (o["dropoff"]["x"], o["dropoff"]["y"])
            t = max(t + travel_seconds(here, there, t, st.traffic), h)
            if action != "dropoff":
                t = max(t, o["ready_at"] if action == "pickup" else o["second_ready_at"])
            else:
                etas[oid] = t
            here = there
        return etas

    def of(self, o):
        """The eta of order `o` as shown now, None unless it is on its way."""
        if o["status"] not in ("dispatched", "picked_up"):
            return None
        cid = o["courier_id"]
        if cid not in self.done:
            self.done[cid] = self._courier(self.st.couriers[cid])
        return self.done[cid].get(o["order_id"])
