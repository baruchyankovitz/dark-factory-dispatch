#!/bin/bash
# runexp.sh <name> [seeds=tuning] [limit]  : policy in /tmp/opt3/pol/<name>.py on top of the fixed reference scratch copy
N=$1; SEEDS=${2:-tuning}; LIM=${3:-}
rm -rf /tmp/opt3/exp/$N; mkdir -p /tmp/opt3/exp/$N; cp -r /tmp/opt3/src2/stage-3 /tmp/opt3/exp/$N/
cp /tmp/opt3/pol/$N.py /tmp/opt3/exp/$N/stage-3/dispatch_service/policy.py
cd /Users/baruchyankvtz/dev/band-work/r06/seats/optimizer/measure/stage-3
/Users/baruchyankvtz/dev/factory-kit/factory/heavy /Users/baruchyankvtz/dev/band-work/r06/scratch-optimizer/svcvenv/bin/python measure.py --src-dir /tmp/opt3/exp/$N/stage-3 --seeds $SEEDS ${LIM:+--limit $LIM} --out /tmp/opt3/res-$N.$SEEDS.json > /tmp/opt3/res-$N.$SEEDS.log 2>&1
python3 report.py --ref /tmp/opt3/ref-$SEEDS.json --cand /tmp/opt3/res-$N.$SEEDS.json
