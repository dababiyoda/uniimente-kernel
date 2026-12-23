"""Successor EFE / knowledge-gradient router, pre-registered with admission run 2026-12-23-v15.

The rule, fixed here: three or more arms -> knowledge gradient; otherwise the v13 stump unchanged (horizon <= 24 ->
expected free energy, above -> knowledge gradient). Compared with v13's best single method (expected free energy) on
seeds 3300-3539, condition = seed % 9, the v13 generator in the namespace "comp:v15".

LIFT needs both: a one-sided sign test p < 0.05 over the paired instances, and a lower mean regret per pull. Exact DP has
regret zero on every instance here, so even a lift would not make this router the right choice inside DP's bounds.
Runs once; refuses to overwrite router.json.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[3]))
_spec = importlib.util.spec_from_file_location("v13comp", HERE.parent / "2026-12-15-v13" / "composition.py")
c = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(c)

OUT, SEEDS, BEST = HERE / "router.json", range(3300, 3540), "candidate"


def pick(features):
    return "knowledge_gradient" if features["arms"] >= 3 or features["horizon"] > 24 else "candidate"


def one(args):
    seed, namespace = args
    cond, data, _ = c.make(seed, namespace)
    optimum, features = c.g.optimal_reward(data), c.features(data)
    regret = {name: (optimum - c.SINGLES[name](data)["expected_reward"]) / data["horizon"]
              for name in ("candidate", "knowledge_gradient")}
    choice = pick(features)
    return {"seed": seed, "condition": cond, "features": features, "regret_per_pull": {**regret, "routed": regret[choice]},
            "picked": choice}


def main():
    smoke = "--smoke" in sys.argv
    if OUT.exists() and not smoke:
        raise SystemExit("refusing to overwrite router.json: the test runs once")
    seeds = list(SEEDS)[:9] if smoke else list(SEEDS)
    with Pool(3) as pool:
        rows = pool.map(one, [(s, "smoke" if smoke else "comp:v15") for s in seeds], chunksize=1)
    r = [x["regret_per_pull"] for x in rows]
    wins = sum(x["routed"] < x[BEST] - 1e-12 for x in r)
    losses = sum(x["routed"] > x[BEST] + 1e-12 for x in r)
    mean = {k: sum(x[k] for x in r) / len(r) for k in r[0]}
    p = c.sign_test(wins, losses)
    out = {"run": "2026-12-23-v15-router", "best_single": BEST, "wins": wins, "losses": losses,
           "ties": len(r) - wins - losses, "p_one_sided": p, "mean_regret": mean,
           "verdict": "LIFT" if p < 0.05 and mean["routed"] < mean[BEST] else "NO_LIFT", "rows": rows}
    if not smoke:
        OUT.write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps({k: v for k, v in out.items() if k != "rows"}, indent=1))


if __name__ == "__main__":
    main()
