import sys,time,json
sys.path.insert(0,'/Users/baruchyankvtz/dev/band-work/r06/seats/optimizer/measure/stage-4')
import lib, load, httpx
from concurrent.futures import ThreadPoolExecutor
W=lib.W
svc=lib.Service(sys.argv[1], '/Users/baruchyankvtz/dev/band-work/r06/scratch-optimizer/svcvenv/bin/python')
day=load.worst_day(7004,length=9000)
http=lib.TimedHttp(svc.url); world=W.World(day,http,stage=4)
while world.result.at<4500 and world.step(): pass
at=world.accepted_at
held=[(cid,c) for cid,c in world.couriers.items() if c["held"] and not c["offline"] and not c["mistaken"]]
print(len(held), "unplanned?", len([o for o in world.result.orders.values() if o["courier_id"] is None and o.get("cancelled_at") is None]))
mode=sys.argv[2]
def off(i):
    cid,c=held[i]; t=time.monotonic()
    r=httpx.post(svc.url+f"/couriers/{cid}/reports",json={"event":"offline","at":at},headers={"Authorization":"Bearer "+c["token"],"Idempotency-Key":f"o{i}"},timeout=60)
    return round(1000*(time.monotonic()-t)),r.status_code
if mode=="seq":
    print([off(i) for i in range(8)])
else:
    with ThreadPoolExecutor(50) as ex: r=list(ex.map(off,range(50)))
    print(sorted(r)[::5])
svc.stop()
