"""Stage-1 measurement library: play simulator days against a service started as a local
process (one fresh process and data dir per day), outside any container.

Uses the event-supplied simulator /Users/baruchyankvtz/dev/band-work/r06/sim/world.py with
stage=4 only.  Value never depends on response time here; latency is measured separately
(load.py, in the container)."""
import json, os, shutil, socket, subprocess, sys, tempfile, time

SIM = os.environ.get("SIM_DIR", "/Users/baruchyankvtz/dev/band-work/r06/sim")
sys.path.insert(0, SIM)
import world as W  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
CLASSES = json.load(open(os.path.join(HERE, "classes.json")))


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class TimedHttp(W.Http):
    """Http that records every request's wall time, by operation."""

    def __init__(self, url):
        super().__init__(url, limit=60.0)  # value runs: response time is measured separately (load.py)
        self.times = {}

    def _rec(self, op, started):
        self.times.setdefault(op, []).append(time.monotonic() - started)

    def get(self, path, token, **params):
        t = time.monotonic()
        try:
            return super().get(path, token, **params)
        finally:
            self._rec("GET " + _norm(path), t)

    def post(self, path, token, body, key):
        t = time.monotonic()
        try:
            return super().post(path, token, body, key)
        finally:
            ev = body.get("event")
            self._rec("POST " + _norm(path) + (f" [{ev}]" if ev else ""), t)


def _norm(path):
    parts = path.split("/")
    if len(parts) > 2 and parts[1] in ("couriers", "orders"):
        parts[2] = "{id}"
    return "/".join(parts)


class Service:
    """A local service process: `python -m dispatch_service.main` run in `stage_dir`."""

    def __init__(self, stage_dir, py):
        self.dir = tempfile.mkdtemp(prefix="meas-data-")
        self.port = free_port()
        env = dict(os.environ, PORT=str(self.port), DATA_DIR=self.dir)
        self.proc = subprocess.Popen([py, "-m", "dispatch_service.main"], cwd=stage_dir, env=env,
                                     stdout=subprocess.DEVNULL,
                                     stderr=open(os.environ.get("SVC_ERR", os.devnull), "ab"))
        self.url = f"http://127.0.0.1:{self.port}"
        import httpx
        for _ in range(300):
            try:
                if httpx.get(self.url + "/health", timeout=1).status_code == 200:
                    return
            except Exception:
                time.sleep(0.1)
        self.stop()
        raise RuntimeError("service did not become healthy")

    def stop(self):
        self.proc.kill()
        self.proc.wait()
        shutil.rmtree(self.dir, ignore_errors=True)


def run_day(stage_dir, py, cls, seed):
    """One day. Returns a dict; `broken` is set if a rule broke, a request took over 1 s,
    or the audit found a difference from the simulator's record."""
    day = W.make_day(seed, stage=4, **CLASSES[cls])
    prices = sum(o["price"] for o in day["orders"])
    out = {"class": cls, "seed": seed, "orders": len(day["orders"]), "sum_prices": prices,
           "broken": False, "reason": None, "value": None, "refused": None}
    svc = Service(stage_dir, py)
    http = TimedHttp(svc.url)
    started = time.monotonic()
    try:
        world = W.World(day, http, stage=4)
        res = world.play()
        W.audit(world)
        out.update(value=res.value, refused=res.refused, accepted=len(res.orders),
                   delivered=len(res.delivered),
                   accepted_price=sum(o["price"] for o in res.orders.values()),
                   ontime_price=sum(o["price"] for o in res.orders.values()
                                    if o["delivered_at"] is not None and o["delivered_at"] <= o["promised_by"]),
                   undelivered=len(res.orders) - len(res.delivered),
                   cancelled=sum(o.get("cancelled_at") is not None for o in res.orders.values()),
                   offline=sum(c["offline"] for c in world.couriers.values()))
    except BaseException as e:  # a broken day is worth nothing
        out.update(broken=True, reason=f"{type(e).__name__}: {str(e)[:300]}")
    finally:
        out["seconds"] = round(time.monotonic() - started, 1)
        out["slowest_ms"] = round(1000 * max((max(v) for v in http.times.values()), default=0), 1)
        http.close()
        svc.stop()
    return out
