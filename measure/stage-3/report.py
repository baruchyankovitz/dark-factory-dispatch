"""Compare a results file with the reference results; print stats; optionally write the
MEASURE report json.

  report.py --ref reference.json --cand results.json [--write report-<hash>.json]
            [--reference-rev <hash>] [--limits limits.json]

gain = 100 * (value - ref_value) / (sum_prices - ref_value)   (unclipped; broken day: -100)
score = max(0, gain), 0 for a broken day.  A difference smaller than 2 standard errors is noise."""
import argparse, json, statistics as st


def stats(xs):
    m = st.mean(xs) if xs else 0.0
    se = st.stdev(xs) / len(xs) ** 0.5 if len(xs) > 1 else 0.0
    return m, se


def compare(ref, cand):
    rv = {(d["class"], d["seed"]): d for d in ref["days"]}
    classes = {}
    for d in cand["days"]:
        r = rv.get((d["class"], d["seed"]))
        if r is None or r["broken"]:
            continue  # no zero mark for this scenario
        if d["broken"]:
            gain, score = -100.0, 0.0
        else:
            gain = 100.0 * (d["value"] - r["value"]) / (r["sum_prices"] - r["value"])
            score = max(0.0, gain)
        c = classes.setdefault(d["class"], {"g": [], "s": [], "b": 0, "refused": [], "seeds": []})
        c["g"].append(gain); c["s"].append(score); c["b"] += d["broken"]
        c["seeds"].append(d["seed"])
        if d["refused"] is not None:
            c["refused"].append(d["refused"])
    return classes


def build(classes, ref_rev, rev, seeds, limits):
    out = []
    for name in ("small", "typical", "largest"):
        if name not in classes:
            continue
        c = classes[name]
        gm, gse = stats(c["g"])
        out.append({"name": name, "scenarios": len(c["g"]), "broken": c["b"],
                    "gain_mean": round(gm, 3), "gain_min": round(min(c["g"]), 3),
                    "gain_se": round(gse, 3), "score_mean": round(st.mean(c["s"]), 3)})
    allg = [g for c in classes.values() for g in c["g"]]
    alls = [s for c in classes.values() for s in c["s"]]
    # judged: mean over days of different sizes -> mean of class means
    gmean = st.mean(x["gain_mean"] for x in out)
    smean = st.mean(x["score_mean"] for x in out)
    rep = {"revision": rev, "reference": ref_rev, "measured": True, "seeds": seeds, "classes": out,
           "broken": sum(x["broken"] for x in out), "gain_mean": round(gmean, 3),
           "score_mean": round(smean, 3)}
    rep.update({"p99_ms": limits.get("p99_ms") if limits else None,
                "limit_ms": limits.get("limit_ms", 1000) if limits else 1000})
    return rep


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref", required=True)
    ap.add_argument("--cand", required=True)
    ap.add_argument("--write")
    ap.add_argument("--reference-rev")
    ap.add_argument("--limits")
    a = ap.parse_args()
    ref, cand = json.load(open(a.ref)), json.load(open(a.cand))
    classes = compare(ref, cand)
    limits = json.load(open(a.limits)) if a.limits else None
    rep = build(classes, a.reference_rev or ref["revision"], cand["revision"], cand["seeds"], limits)
    for c in rep["classes"]:
        print(f"{c['name']:8s} n={c['scenarios']:2d} broken={c['broken']} gain {c['gain_mean']:7.3f} ± {c['gain_se']:.3f}"
              f"  min {c['gain_min']:7.3f}  score {c['score_mean']:.3f}")
    print(f"mean gain {rep['gain_mean']}  mean score {rep['score_mean']}  broken {rep['broken']}")
    slow = max((d["slowest_ms"] for d in cand["days"]), default=0)
    print(f"slowest single request seen in value runs: {slow} ms (local, 7 parallel workers; not a p99)")
    if a.write:
        json.dump(rep, open(a.write, "w"), indent=1)


if __name__ == "__main__":
    main()
