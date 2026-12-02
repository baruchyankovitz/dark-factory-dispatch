import sys,time,json
sys.path.insert(0,'/Users/baruchyankvtz/dev/band-work/r06/seats/optimizer/measure/stage-4')
import lib, load, httpx
from concurrent.futures import ThreadPoolExecutor
W=lib.W
import subprocess, os, signal
PYB='/Users/baruchyankvtz/dev/band-work/r06/scratch-optimizer/svcvenv/bin/python'
if os.environ.get('PROF'):
    _P=subprocess.Popen
    def _pp(cmd,**kw):
        return _P([cmd[0],'-m','cProfile','-o',os.environ['PROF']]+cmd[1:],**kw)
    subprocess.Popen=_pp
svc=lib.Service(sys.argv[1], PYB)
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
open('/tmp/opt4/stub.flag','w').close() if os.environ.get('STUB') else None
LOG='/tmp/opt4/place.log'
open(LOG,'a').write('MARK\n')
if mode=="none":
    pass
elif mode=="seq":
    r=[off(i)[0] for i in range(30)]; import statistics; print('seq ms: mean',round(statistics.mean(r)),'median',statistics.median(r),'sum',sum(r))
else:
    with ThreadPoolExecutor(50) as ex: r=list(ex.map(off,range(50)))
    print(sorted(r)[::5])
try:
    xs=[float(x) for x in open(LOG).read().split('MARK\n')[-1].split()]
    print('place calls',len(xs),'total ms',round(1000*sum(xs)),'mean ms',round(1000*sum(xs)/max(1,len(xs)),2))
except Exception as e: print('no place log',e)
if os.environ.get('PROF'):
    svc.proc.send_signal(signal.SIGINT); svc.proc.wait(30)
svc.stop()
