#!/bin/bash
# Usage: limits.sh <revision> <out.json>   (run under the heavy lock; needs docker)
# Builds the revision's stage-4/Dockerfile, runs it on 2 vCPU / 3 GiB, drives load.py at it.
set -u
REV=$(git -C "$(dirname "$0")/../.." rev-parse "$1"); OUT=$2
PY=${MEASURE_PY:-/Users/baruchyankvtz/dev/band-work/r06/scratch-optimizer/svcvenv/bin/python}
D=$(mktemp -d); git -C "$(dirname "$0")/../.." archive "$REV" stage-4 | tar -x -C "$D"
TAG=meas-${REV:0:12}; NAME=meas-run-${REV:0:12}; PORT=18080
docker build -q -t "$TAG" "$D/stage-4" >/dev/null || { echo build failed; exit 1; }
docker rm -f "$NAME" >/dev/null 2>&1
docker run -d --name "$NAME" --cpus 2 --memory 3g -p $PORT:$PORT -e PORT=$PORT "$TAG" >/dev/null
for i in $(seq 1 600); do curl -sf localhost:$PORT/health >/dev/null && break; sleep 0.1; done
echo "healthy after ~$((i/10)) s"
$PY "$(dirname "$0")/load.py" --url http://127.0.0.1:$PORT --out "$OUT" --container "$NAME" --phases ${PHASES:-day,dense,slow,s4,burst}
docker stats --no-stream --format 'mem={{.MemUsage}} cpu={{.CPUPerc}}' "$NAME"
docker rm -f "$NAME" >/dev/null; rm -rf "$D"
