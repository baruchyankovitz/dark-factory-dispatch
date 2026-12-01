"""Limits check: drive a running service through the worst-case lines of the stage-1 map
and report the 99th-percentile response time of each operation (computed from every
request's time; the slowest request is reported separately).

  load.py --url http://127.0.0.1:8080 --out limits.json [--container NAME] [--phases a,b,c,d]

Phases
  day     : the largest day (5,000 orders / 200 couriers / 300 restaurants) played one request at a
            time by the simulator, then the whole ledger/order list paged at limit 1..200
  burst   : 50 requests in flight: POST /orders (same restaurant, same instant = most skewed),
            then a mixed read/write storm (orders, reports-free reads, ticks, summary, ledger)
  restart : (needs --container, which must run with a kept volume) kill -9 / start the container,
            check the summary and an idempotent replay survive; time to first healthy response

The service must run on the stated limits (2 vCPU, 3 GiB) with nothing else running; this script
only measures.  Exit code 0 always; read the json."""
import argparse, json, math, subprocess, sys, threading, time, os
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lib  # noqa: E402
import httpx  # noqa: E402
W = lib.W


def p99(xs):
    xs = sorted(xs)
    return xs[max(0, math.ceil(0.99 * len(xs)) - 1)] if xs else 0.0


class Rec:
    def __init__(self):
        self.t, self.lock, self.errors = {}, threading.Lock(), []

    def add(self, op, started, status=None, ok=True):
        dt = time.monotonic() - started
        with self.lock:
            self.t.setdefault(op, []).append(dt)
            if not ok:
                self.errors.append((op, status))


def call(client, rec, op, method, path, token, body=None, key=None, params=None, expect=(200, 201)):
    h = {"Authorization": f"Bearer {token}"}
    if key:
        h["Idempotency-Key"] = key
    t = time.monotonic()
    try:
        r = client.request(method, path, json=body, params=params, headers=h, timeout=30)
    except Exception as e:  # timeout etc.
        rec.add(op, t, repr(e), ok=False)
        return None
    rec.add(op, t, r.status_code, ok=r.status_code in expect)
    return r


def phase_day(url, rec, seed):
    day = W.make_day(seed, stage=1, **lib.CLASSES["largest"])
    http = lib.TimedHttp(url)
    t = time.monotonic()
    world = W.World(day, http, stage=1)
    res = world.play()
    out = {"seconds": round(time.monotonic() - t, 1), "refused": res.refused, "value": res.value}
    for op, ts in http.times.items():
        rec.t.setdefault("day " + op, []).extend(ts)
    c = httpx.Client(base_url=url)
    ops, ops_token = world.ops, world.ops
    for lim in (1, 50, 200):  # page the whole order list and ledger
        after, n = None, 0
        while n < (5000 if lim > 1 else 300):
            r = call(c, rec, f"GET /orders limit={lim}", "GET", "/orders", ops_token,
                     params={"limit": lim, **({"after": after} if after else {})})
            b = r.json()
            n += len(b["orders"])
            if not b["has_more"]:
                break
            after = b["orders"][-1]["order_id"]
    after = None
    while True:
        r = call(c, rec, "GET /ledger limit=200", "GET", "/ledger", ops_token,
                 params={"limit": 200, **({"after": after} if after else {})})
        b = r.json()
        if not b["has_more"]:
            break
        after = b["entries"][-1]["order_id"]
    for _ in range(50):
        call(c, rec, "GET /summary", "GET", "/summary", ops_token)
    c.close()
    out["max_at"] = world.accepted_at
    return out, day, world


def phase_burst(url, rec, seed):
    day = W.make_day(seed, stage=1, **lib.CLASSES["largest"])
    reset = day["reset"]
    c0 = httpx.Client(base_url=url)
    assert c0.post("/_test/reset", json=reset, timeout=10).status_code == 204
    cust = reset["customers"]
    rest = reset["restaurants"][0]  # every order from one restaurant at one instant
    ops_token = reset["ops_token"]
    clients = [httpx.Client(base_url=url) for _ in range(50)]
    n = [0]
    nl = threading.Lock()

    def place(i):
        with nl:
            n[0] += 1
            k = n[0]
        cu = cust[k % len(cust)]
        body = {"restaurant_id": rest["restaurant_id"],
                "dropoff": {"x": 200 + (k * 7) % 40, "y": 200 + (k * 13) % 40},
                "price": 3000 + (k * 37) % 90000, "at": 1000}
        call(clients[i % 50], rec, "burst POST /orders", "POST", "/orders", cu["token"],
             body, key=f"burst-{k}", expect=(201, 409))

    with ThreadPoolExecutor(50) as ex:
        list(ex.map(place, range(1500)))
    # mixed storm at 50 in flight
    def mixed(i):
        c = clients[i % 50]
        cu = cust[i % len(cust)]
        m = i % 5
        if m == 0:
            call(c, rec, "storm POST /orders", "POST", "/orders", cu["token"],
                 {"restaurant_id": reset["restaurants"][i % 300]["restaurant_id"],
                  "dropoff": {"x": (i * 11) % 400, "y": (i * 17) % 400}, "price": 5000 + i, "at": 1000},
                 key=f"storm-{i}", expect=(201, 409))
        elif m == 1:
            call(c, rec, "storm POST /ticks", "POST", "/ticks", ops_token, {"at": 1000}, key=f"tick-{i}")
        elif m == 2:
            call(c, rec, "storm GET /orders", "GET", "/orders", ops_token, params={"limit": 200})
        elif m == 3:
            call(c, rec, "storm GET /couriers/{id}", "GET", f"/couriers/{reset['couriers'][i % 200]['courier_id']}", ops_token)
        else:
            call(c, rec, "storm GET /summary", "GET", "/summary", ops_token)

    with ThreadPoolExecutor(50) as ex:
        list(ex.map(mixed, range(2000)))
    for c in clients:
        c.close()
    return {"orders_after_burst": c0.get("/summary", headers={"Authorization": f"Bearer {ops_token}"}).json()}


def docker(*a):
    return subprocess.run(["docker", *a], capture_output=True, text=True)


def phase_restart(url, container, rec):
    # state in place from previous phases; compare summary and replay an idempotent order
    c = httpx.Client(base_url=url)
    cur = c.get("/_test/export", timeout=10).json() if False else None
    # find an ops token from the burst phase's reset body is not available here: caller passes via env
    ops = os.environ["OPS_TOKEN"]
    cust_token = os.environ["CUST_TOKEN"]
    before = c.get("/summary", headers={"Authorization": f"Bearer {ops}"}).json()
    body = {"restaurant_id": os.environ["REST_ID"], "dropoff": {"x": 5, "y": 5}, "price": 7777, "at": before["at"] + 1}
    r1 = c.post("/orders", json=body, headers={"Authorization": f"Bearer {cust_token}", "Idempotency-Key": "restart-1"})
    docker("kill", "-s", "KILL", container)
    t = time.monotonic()
    docker("start", container)
    up = None
    for _ in range(600):
        try:
            if httpx.get(url + "/health", timeout=1).status_code == 200:
                up = time.monotonic() - t
                break
        except Exception:
            time.sleep(0.1)
    c = httpx.Client(base_url=url)
    r2 = c.post("/orders", json=body, headers={"Authorization": f"Bearer {cust_token}", "Idempotency-Key": "restart-1"})
    after = c.get("/summary", headers={"Authorization": f"Bearer {ops}"}).json()
    return {"healthy_after_s": up, "replay_same": (r1.status_code, r1.json()) == (r2.status_code, r2.json()),
            "summary_before": before, "summary_after": after}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--container")
    ap.add_argument("--phases", default="day,burst")
    ap.add_argument("--seed", type=int, default=7001)
    a = ap.parse_args()
    rec, out = Rec(), {"url": a.url, "limit_ms": 1000}
    phases = a.phases.split(",")
    if "day" in phases:
        out["day"], _, _ = phase_day(a.url, rec, a.seed)
    if "burst" in phases:
        out["burst"] = phase_burst(a.url, rec, a.seed)
    ops = {}
    for op, ts in sorted(rec.t.items()):
        ops[op] = {"n": len(ts), "p50_ms": round(1000 * sorted(ts)[len(ts) // 2], 1),
                   "p99_ms": round(1000 * p99(ts), 1), "max_ms": round(1000 * max(ts), 1)}
    out["ops"] = ops
    out["p99_ms"] = max(v["p99_ms"] for v in ops.values())
    out["errors"] = len(rec.errors)
    out["error_samples"] = rec.errors[:10]
    if a.container:
        d = docker("stats", "--no-stream", "--format", "{{.MemUsage}} {{.CPUPerc}}", a.container)
        out["docker_stats"] = d.stdout.strip()
    json.dump(out, open(a.out, "w"), indent=1)
    for op, v in ops.items():
        print(f"{op:36s} n={v['n']:6d} p50={v['p50_ms']:8.1f} p99={v['p99_ms']:8.1f} max={v['max_ms']:8.1f} ms")
    print("worst p99 ms:", out["p99_ms"], " errors:", out["errors"], " docker:", out.get("docker_stats"))


if __name__ == "__main__":
    main()
