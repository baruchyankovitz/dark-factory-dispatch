"""HTTP layer: authentication, check order, idempotency, persistence barrier."""
import json
import os
import re

from starlette.applications import Starlette
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from . import console, engine, importer, reads, validation as v
from .eta import Etas
from .errors import ApiError, validation
from .state import State, route_of
from .store import Store

STATUSES = ("placed", "dispatched", "picked_up", "delivered", "cancelled")


def err(status, code, message=""):
    return status, {"error": {"code": code, "message": message or code}}


class Ctx:
    def __init__(self, state, request, body, kind, ident, params):
        self.state, self.request, self.raw = state, request, body
        self.kind, self.ident, self.params = kind, ident, params
        self.path = request.url.path

    @property
    def caller(self):
        return "%s:%s" % (self.kind, self.ident)

    def json(self):
        try:
            return json.loads(self.raw)
        except (ValueError, RecursionError):
            raise validation("malformed JSON")

    def idem_key(self):
        key = self.request.headers.get("idempotency-key")
        if key is None or not 1 <= len(key) <= 200:
            raise validation("Idempotency-Key header of 1 to 200 characters required")
        return key

    def replay(self, key, body):
        """A stored response for this key, or None. Reuse is a conflict."""
        rec = self.state.idem.get((self.caller, key))
        if rec is None:
            return None
        if rec["path"] != self.path or rec["body"] != body:
            raise ApiError(409, "idempotency_key_reuse", "key used with a different request")
        return rec["status"], rec["response"]

    def check_time(self, at):
        if at < self.state.max_at:
            raise ApiError(409, "stale_time", "at is behind the latest accepted time")

    def finish(self, key, body, status, response):
        rec_response = json.loads(json.dumps(response))     # no aliasing of live state
        self.state.remember(self.caller, key, self.path, body, status, rec_response)
        return status, response

    def as_of(self):
        """The `as_of` query parameter: None if absent, else a time up to the latest `at`."""
        vals = self.request.query_params.getlist("as_of")
        if not vals:
            return None
        if len(vals) > 1 or not re.fullmatch(r"[0-9]{1,15}", vals[0]) \
                or int(vals[0]) > self.state.max_at:
            raise validation("as_of must be a time of the day, up to the latest accepted at")
        return int(vals[0])

    def query_limit_after(self, known):
        q = self.request.query_params
        limit = 50
        if "limit" in q:
            raw = q["limit"]
            if not re.fullmatch(r"[0-9]{1,6}", raw) or not 1 <= int(raw) <= 200:
                raise validation("limit must be 1 to 200")
            limit = int(raw)
        after = q.get("after")
        if "after" in q and after not in known:
            raise validation("after is not a known id")
        return limit, after


# ---- handlers: each returns (status, body) --------------------------------

def post_order(c):
    st = c.state
    body = c.json()
    rid, drop, price, at, scheduled, second = v.order_body(body, st.cfg["restaurants"])
    key = c.idem_key()
    hit = c.replay(key, body)
    if hit:
        return hit
    c.check_time(at)
    order = engine.try_place(st, c.ident, rid, drop, price, at, scheduled, second)
    if order is None:
        status, resp = err(409, "no_capacity", "order cannot be delivered")
        return c.finish(key, body, status, resp)
    st.raise_time(at)
    dispatches, touched = engine.dispatch_pass(st, st.max_at)
    routes = engine.finish_response(st, st.max_at, touched)
    return c.finish(key, body, 201, {"order": reads.public_order(order, etas=Etas(st)),
                                     "dispatches": dispatches, "routes": routes})


def post_cancel(c):
    st = c.state
    o = st.orders.get(c.params["order_id"])
    if o is None or o["customer_id"] != c.ident:
        raise ApiError(404, "not_found", "no such order")
    body = c.json()
    at = v.cancel_body(body)
    key = c.idem_key()
    hit = c.replay(key, body)
    if hit:
        return hit
    c.check_time(at)
    if o["status"] != "placed":
        status, resp = err(409, "too_late", "the order is no longer placed")
        return c.finish(key, body, status, resp)
    engine.cancel(st, o, at)
    st.raise_time(at)
    dispatches, touched = engine.dispatch_pass(st, st.max_at)
    routes = engine.finish_response(st, st.max_at, touched)
    return c.finish(key, body, 200, {"order": reads.public_order(o, etas=Etas(st)),
                                     "dispatches": dispatches, "routes": routes})


def get_order(c):
    o = c.state.orders.get(c.params["order_id"])
    if o is None or (c.kind == "customer" and o["customer_id"] != c.ident):
        raise ApiError(404, "not_found", "no such order")
    as_of = c.as_of()
    if as_of is not None and o["placed_at"] > as_of:
        raise ApiError(404, "not_found", "no such order")
    return 200, reads.public_order(o, as_of, Etas(c.state))


def list_orders(c):
    st = c.state
    q = c.request.query_params
    status = q.get("status")
    if "status" in q and status not in STATUSES:
        raise validation("unknown status")
    limit, after = c.query_limit_after(st.orders)
    orders, more = reads.list_orders(st, status, limit, after, Etas(st))
    return 200, {"orders": orders, "has_more": more}


def get_courier(c):
    st = c.state
    cid = c.params["courier_id"]
    if c.kind == "courier" and cid != c.ident:
        raise ApiError(403, "forbidden", "not your record")
    if cid not in st.couriers:
        raise ApiError(404, "not_found", "no such courier")
    return 200, reads.public_courier(st.couriers[cid])


def get_couriers(c):
    st = c.state
    return 200, {"couriers": [reads.public_courier(st.couriers[i]) for i in st.courier_ids]}


ACTIONS = {"picked_up": "pickup", "second_picked_up": "second_pickup", "delivered": "dropoff"}


def check_report(st, courier, event, order_id, at):
    if event == "offline":
        if courier["offline"]:
            raise ApiError(409, "wrong_state", "the courier is already offline")
        return
    if event == "undo":
        last = courier["last"]
        if last is None or last["event"] not in ACTIONS:
            raise ApiError(409, "wrong_state", "the last report cannot be taken back")
        if last["order_id"] != order_id:
            raise ApiError(409, "wrong_order", "that is not the order of the last report")
        return
    if order_id not in courier["held"]:
        raise ApiError(409, "wrong_order", "the courier does not hold this order")
    route = route_of(courier)
    if route[0] != [order_id, ACTIONS[event]]:
        raise ApiError(409, "wrong_state", "that is not the first stop of the route")
    o = st.orders[order_id]
    if (event == "picked_up" and at < o["ready_at"]) or \
            (event == "second_picked_up" and at < o["second_ready_at"]):
        raise ApiError(409, "not_ready", "order is not ready yet")


def check_report_time(st, courier, event, order_id, at):
    """A report may be late (its at below the highest accepted at), but not behind the
    courier's previous accepted report or, for a pickup, the order's dispatch."""
    if event in ("offline", "undo"):
        if at < st.max_at:
            raise ApiError(409, "stale_time", "at is behind the latest accepted time")
        return
    last = courier["last_report_at"]
    o = st.orders.get(order_id)
    if (last is not None and at < last) or \
            (event in ("picked_up", "second_picked_up") and o is not None
             and o["dispatched_at"] is not None and at < o["dispatched_at"]):
        raise ApiError(409, "stale_time", "at is behind the courier's previous report")


def post_report(c):
    st = c.state
    cid = c.params["courier_id"]
    if cid != c.ident:
        raise ApiError(403, "forbidden", "not your reports")
    body = c.json()
    event, order_id, at = v.report_body(body)
    key = c.idem_key()
    hit = c.replay(key, body)
    if hit:
        return hit
    courier = st.couriers[cid]
    check_report_time(st, courier, event, order_id, at)
    try:
        check_report(st, courier, event, order_id, at)
    except ApiError as e:
        status, resp = err(e.status, e.code, e.message)
        return c.finish(key, body, status, resp)
    if event == "offline":
        engine.apply_offline(st, courier, at)
    elif event == "undo":
        engine.apply_undo(st, courier, at)
    else:
        engine.apply_report(st, courier, event, order_id, at)
    st.raise_time(at)
    dispatches, touched = engine.dispatch_pass(st, st.max_at)
    routes = engine.finish_response(st, st.max_at, touched | {cid})
    return c.finish(key, body, 200, {"courier": reads.public_courier(courier),
                                     "dispatches": dispatches, "routes": routes})


def post_tick(c):
    st = c.state
    body = c.json()
    at = v.tick_body(body)
    key = c.idem_key()
    hit = c.replay(key, body)
    if hit:
        return hit
    c.check_time(at)
    st.raise_time(at)
    dispatches, touched = engine.dispatch_pass(st, at)
    routes = engine.finish_response(st, at, touched)
    return c.finish(key, body, 200, {"dispatches": dispatches, "routes": routes})


def get_ledger(c):
    limit, after = c.query_limit_after(c.state.ledger.pos)
    entries, more = c.state.ledger.page(limit, after)
    return 200, {"entries": entries, "has_more": more}


def get_summary(c):
    return 200, reads.summary(c.state, c.as_of())


# ---- plumbing ---------------------------------------------------------------

def build_app(db_path):
    state = State()
    store = Store(db_path)
    state.load(store.load_all())

    async def startup():
        import asyncio
        store.start(asyncio.get_running_loop())

    async def reply(status, body):
        await store.barrier()
        return JSONResponse(body, status_code=status)

    async def reply_error(e):
        status, body = err(e.status, e.code, e.message)
        return await reply(status, body)

    def api(allowed, fn):
        async def endpoint(request):
            try:
                kind = ident = None
                auth = request.headers.get("authorization", "")
                parts = auth.split(" ", 1)
                if len(parts) != 2 or parts[0].lower() != "bearer":
                    raise ApiError(401, "unauthenticated", "missing or unknown token")
                who = state.tokens.get(parts[1].strip())
                if who is None:
                    raise ApiError(401, "unauthenticated", "missing or unknown token")
                kind, ident = who
                if kind not in allowed:
                    raise ApiError(403, "forbidden", "not allowed")
                ctx = Ctx(state, request, await request.body(), kind, ident,
                          request.path_params)
                status, body = fn(ctx)
            except ApiError as e:
                state.ops = []
                return await reply_error(e)
            ops, clear = state.take()
            store.submit(ops, clear)
            return await reply(status, body)
        return endpoint

    def test_endpoint(fn):
        async def endpoint(request):
            try:
                status, body = fn(request, await request.body())
            except ApiError as e:
                return await reply_error(e)
            ops, clear = state.take()
            store.submit(ops, clear)
            await store.barrier()
            if status == 204:
                return Response(status_code=204)
            return JSONResponse(body, status_code=status)
        return endpoint

    def parse(raw):
        try:
            return json.loads(raw)
        except (ValueError, RecursionError):
            raise validation("malformed JSON")

    def do_reset(request, raw):
        cfg = v.reset_body(parse(raw))
        state.reset(cfg)
        return 204, None

    def do_import(request, raw):
        doc = importer.validate(parse(raw))
        state.import_doc(doc)
        return 204, None

    def do_export(request, raw):
        return 200, state.export()

    async def health(request):
        return JSONResponse({"status": "ok"})

    async def not_found(request):
        return await reply(*err(404, "not_found", "no such route"))

    A = "customer", "courier", "ops"
    routes = [
        Route("/health", health, methods=["GET"]),
        Route("/_test/reset", test_endpoint(do_reset), methods=["POST"]),
        Route("/_test/export", test_endpoint(do_export), methods=["GET"]),
        Route("/_test/import", test_endpoint(do_import), methods=["POST"]),
        Route("/orders", api(("customer",), post_order), methods=["POST"]),
        Route("/orders", api(("ops",), list_orders), methods=["GET"]),
        Route("/orders/{order_id}/cancel", api(("customer",), post_cancel), methods=["POST"]),
        Route("/orders/{order_id}", api(("customer", "ops"), get_order), methods=["GET"]),
        Route("/couriers", api(("ops",), get_couriers), methods=["GET"]),
        Route("/couriers/{courier_id}", api(("courier", "ops"), get_courier), methods=["GET"]),
        Route("/couriers/{courier_id}/reports", api(("courier",), post_report),
              methods=["POST"]),
        Route("/ticks", api(("ops",), post_tick), methods=["POST"]),
        Route("/ledger", api(("ops",), get_ledger), methods=["GET"]),
        Route("/summary", api(("ops",), get_summary), methods=["GET"]),
        Route("/console", console.page, methods=["GET"]),
        Route("/{rest:path}", not_found),
    ]
    return Starlette(routes=routes, on_startup=[startup])


def create():
    data_dir = os.environ.get("DATA_DIR", "/data")
    os.makedirs(data_dir, exist_ok=True)
    return build_app(os.path.join(data_dir, "dispatch.db"))
