"""EFE / knowledge-gradient composition test (founder 2026-12-15, sections VI and X), pre-registered with v13.

Two phases, in this order, each run once:
  --fit       exploration generator only (namespace "explore:v13", seeds 0-179). Chooses the best single method and
              the routing stump; writes fit.json. Committed before --evaluate runs.
  --evaluate  held-out seeds 2800-2859 (namespace "comp:v13"); refuses unless fit.json exists and evaluation.json
              does not. Writes evaluation.json.

Conditions: the nine diagnostics.py conditions other than tight_budget, condition = seed % 9. Truth is regret per
pull against exact DP under the declared priors (conditions 8 and 9 are also scored under the true rates, reported
only). No parameter below may change after --fit has been run.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import math
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[3]))
from greg.cognition.genomes import active_inference_learning as g  # noqa: E402

_spec = importlib.util.spec_from_file_location("v13diag", HERE / "diagnostics.py")
d = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(d)

FIT, EVAL = HERE / "fit.json", HERE / "evaluation.json"
EXPLORE = range(0, 180)
HELDOUT = range(2800, 2860)
CONDS = tuple(c for c in d.CONDITIONS if c != "tight_budget")
ALPHA = 0.05


def make(seed, namespace):
    """The diagnostics generator with condition = seed % 9 (tight_budget excluded)."""
    cond = CONDS[seed % len(CONDS)]
    base = 2700 + 10 * d.CONDITIONS.index(cond)       # only selects the condition branch; rng is namespaced
    _, data, truth, _ = d.generate(base, namespace=f"{namespace}:{seed}")
    return cond, data, truth


def features(data):
    priors, T = g._model(data)
    means = sorted((a / (a + b) for a, b in priors), reverse=True)
    mass = sum(a + b for a, b in priors) / len(priors)
    return {"horizon": T, "arms": len(priors), "prior_mass": mass, "mean_gap": means[0] - means[1],
            "pulls_per_mass": T / mass}


def run_candidate(data):
    res = g.solve(data, {"latency_s": 60})
    return res["output"]


SINGLES = {"candidate": run_candidate, "knowledge_gradient": g.knowledge_gradient,
           "bayes_lookahead2": g.bayes_lookahead2, "greedy": g.baseline, "bayes_ucb": d.bayes_ucb}


def majority(data):
    """Static combination, no fitting: per state, the candidate's action unless KG and bayes_lookahead2 agree on
    another arm (majority of three planners sharing the same posterior)."""
    def chooser(priors, counts, left):
        c = g._plan(priors, counts, left, 1.0)[0]
        l2 = g._plan(priors, counts, left, 0.0)[0]
        posts = [g._post(priors, counts, k) for k in range(len(priors))]
        means = [a / (a + b) for a, b in posts]
        now = max(means)
        vals = []
        for k, (a, b) in enumerate(posts):
            other = max(means[j] for j in range(len(posts)) if j != k)
            m = means[k]
            gain = m * max((a + 1) / (a + b + 1), other) + (1 - m) * max(a / (a + b + 1), other) - now
            vals.append(m + (left - 1) * gain)
        kg = next(k for k, v in enumerate(vals) if v >= max(vals))
        return kg if kg == l2 != c else c
    return g._arm_policy(data, chooser)


def evaluate_rows(seeds, namespace):
    rows = []
    for s in seeds:
        cond, data, truth = make(s, namespace)
        opt = g.optimal_reward(data)
        row = {"seed": s, "condition": cond, "features": features(data), "arms": {}}
        for name, fn in {**SINGLES, "majority": majority}.items():
            t0 = time.perf_counter()
            out = fn(data)
            e = {"regret_per_T": (opt - out["expected_reward"]) / data["horizon"],
                 "seconds": time.perf_counter() - t0}
            if truth:
                e["true_value"] = d.value_under_rates(data, out["policy"], truth)
            row["arms"][name] = e
        rows.append(row)
        print(json.dumps({"seed": s, "cond": cond, "r": {k: round(v["regret_per_T"], 5) for k, v in row["arms"].items()}}), flush=True)
    return rows


def fit_stump(rows):
    """Choose candidate or knowledge_gradient per instance by one feature and threshold: the stump with the lowest
    mean exploration regret; ties broken by feature order, then the lower threshold."""
    best = None
    for f in ("horizon", "arms", "prior_mass", "mean_gap", "pulls_per_mass"):
        for thr in sorted({r["features"][f] for r in rows}):
            for low in ("candidate", "knowledge_gradient"):
                high = "knowledge_gradient" if low == "candidate" else "candidate"
                m = sum(r["arms"][low if r["features"][f] <= thr else high]["regret_per_T"] for r in rows) / len(rows)
                if best is None or m < best[0] - 1e-15:
                    best = (m, f, thr, low, high)
    return {"mean_regret": best[0], "feature": best[1], "threshold": best[2], "at_or_below": best[3], "above": best[4]}


def sign_test(wins, losses):
    n = wins + losses
    return sum(math.comb(n, i) for i in range(wins, n + 1)) / 2 ** n if n else 1.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fit", action="store_true")
    ap.add_argument("--evaluate", action="store_true")
    a = ap.parse_args()
    if a.fit:
        if FIT.exists():
            raise SystemExit("fit.json exists; the fit runs once")
        rows = evaluate_rows(EXPLORE, "explore:v13")
        means = {k: sum(r["arms"][k]["regret_per_T"] for r in rows) / len(rows) for k in SINGLES}
        FIT.write_text(json.dumps({"best_single": min(means, key=means.get), "single_means": means,
                                   "stump": fit_stump(rows), "rows": rows}, indent=1) + "\n")
        return
    if not a.evaluate:
        raise SystemExit("--fit or --evaluate")
    if not FIT.exists() or EVAL.exists():
        raise SystemExit("evaluate needs a committed fit.json and no evaluation.json")
    fit = json.loads(FIT.read_text())
    st, best = fit["stump"], fit["best_single"]
    rows = evaluate_rows(HELDOUT, "comp:v13")
    for r in rows:
        pick = st["at_or_below"] if r["features"][st["feature"]] <= st["threshold"] else st["above"]
        r["arms"]["routed"] = dict(r["arms"][pick], picked=pick)
    out = {"best_single": best, "stump": st, "comparisons": {}}
    for arm in ("routed", "majority"):
        w = sum(1 for r in rows if r["arms"][arm]["regret_per_T"] < r["arms"][best]["regret_per_T"] - 1e-12)
        l = sum(1 for r in rows if r["arms"][arm]["regret_per_T"] > r["arms"][best]["regret_per_T"] + 1e-12)
        out["comparisons"][arm] = {"vs": best, "wins": w, "losses": l, "ties": len(rows) - w - l,
                                   "p_one_sided": sign_test(w, l),
                                   "mean_regret": sum(r["arms"][arm]["regret_per_T"] for r in rows) / len(rows),
                                   "best_single_mean": sum(r["arms"][best]["regret_per_T"] for r in rows) / len(rows),
                                   "lift": w > l and sign_test(w, l) < ALPHA}
    out["rows"] = rows
    EVAL.write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out["comparisons"], indent=1))


if __name__ == "__main__":
    main()
