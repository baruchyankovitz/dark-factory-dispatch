import sys, json, collections
sys.path.insert(0, "/Users/baruchyankvtz/dev/band-work/r06/seats/optimizer/measure/stage-3")
import lib
W = lib.W
exp, cls, seed = sys.argv[1], sys.argv[2], int(sys.argv[3])
day = W.make_day(seed, stage=3, **lib.CLASSES[cls])
svc = lib.Service(f"/tmp/opt3/exp/{exp}/stage-3", "/Users/baruchyankvtz/dev/band-work/r06/scratch-optimizer/svcvenv/bin/python")
http = lib.TimedHttp(svc.url)
world = W.World(day, http, stage=3)
res = world.play(); svc.stop()
L = collections.Counter(); tot = collections.Counter(); val = collections.Counter()
for oid, o in res.orders.items():
    late = o["delivered_at"] - o["promised_by"]
    b = "ontime" if late <= 0 else "<5m" if late < 300 else "<15m" if late < 900 else "<30m"
    sch = "sched" if o.get("scheduled_for") is not None or o.get("ready_at", 0) and False else "reg"
    L[b] += 1; val[b] += o["price"]
print(exp, cls, seed, "accepted", len(res.orders), "refused", res.refused, dict(L), {k: round(v/1e6,2) for k,v in val.items()})
print(list(res.orders.values())[0].keys())
