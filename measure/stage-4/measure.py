"""Play a set of seeds against one revision of stage-4; write per-day results.

  measure.py --rev <hash|HEAD> --seeds tuning|holdout [--classes small,typical] [--limit N]
             --out results.json [--workers N] [--src-dir <dir with dispatch_service>]

The revision is exported with `git archive` into a temp dir, so what is measured is exactly
that commit.  Run it as one job under the heavy-job lock:
  /Users/baruchyankvtz/dev/factory-kit/factory/heavy python measure.py ...
"""
import argparse, json, os, subprocess, sys, tempfile
from concurrent.futures import ProcessPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lib  # noqa: E402

DEFAULT_PY = os.environ.get("MEASURE_PY", "/Users/baruchyankvtz/dev/band-work/r06/scratch-optimizer/svcvenv/bin/python")


def _job(a):
    return lib.run_day(*a)


def export(rev, repo):
    full = subprocess.check_output(["git", "-C", repo, "rev-parse", rev], text=True).strip()
    d = tempfile.mkdtemp(prefix="meas-src-")
    ar = subprocess.Popen(["git", "-C", repo, "archive", full, "stage-4"], stdout=subprocess.PIPE)
    subprocess.check_call(["tar", "-x", "-C", d], stdin=ar.stdout)
    ar.wait()
    return full, os.path.join(d, "stage-4")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rev", default="HEAD")
    ap.add_argument("--repo", default=os.path.abspath(os.path.join(HERE, "..", "..")))
    ap.add_argument("--src-dir", help="measure this stage dir instead of a revision (scratch copy)")
    ap.add_argument("--seeds", default="tuning")
    ap.add_argument("--classes", default="small,typical,largest")
    ap.add_argument("--limit", type=int, default=None, help="at most N seeds per class")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    ap.add_argument("--py", default=DEFAULT_PY)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    seeds = json.load(open(os.path.join(HERE, "seeds.json")))[a.seeds]
    if a.src_dir:
        rev, stage_dir = "scratch:" + a.src_dir, a.src_dir
    else:
        rev, stage_dir = export(a.rev, a.repo)
    jobs = [(stage_dir, a.py, c, s) for c in a.classes.split(",") for s in seeds[c][:a.limit]]
    # biggest first so the pool stays busy
    jobs.sort(key=lambda j: -lib.CLASSES[j[2]]["orders"])
    with ProcessPoolExecutor(a.workers) as ex:
        days = list(ex.map(_job, jobs))
    json.dump({"revision": rev, "seeds": a.seeds, "days": days}, open(a.out, "w"), indent=1)
    for d in days:
        print(d["class"], d["seed"], "BROKEN " + d["reason"] if d["broken"] else d["value"], d["seconds"], "s")


if __name__ == "__main__":
    main()
