"""Pre-registered diagnostics for admission run 2026-12-24-v16 (bandit_exact_dp and meta_active_inference_learning 1.1.0).

Committed with PREREGISTRATION.md before freeze.json. NOT inputs to the admission RULE, which reads only seeds
13100-13129. Two questions:

1. same_policy: does 1.1.0 decide exactly as 1.0.x did? The earlier code is read from git at the v15 freeze commit and
   run on the same problems (seeds 13200-13209, the benchmark's own sizes).
2. long_plans: what do the two methods do at the sizes they accept but 1.0.x could not deliver (seeds 13210-13229: two
   options and 30-38 trials, three options and 15-17)? Every answer goes through the canonical path, so size limits,
   worker and independent check all apply. The figure is regret per trial against the exact optimum.

  python docs/evidence/greg-genome-admission/2026-12-24-v16/diagnostics.py          # once, after the rule run
  python docs/evidence/greg-genome-admission/2026-12-24-v16/diagnostics.py --smoke  # before the freeze, other seeds
"""
from __future__ import annotations

import json
import random
import subprocess
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))
from greg.cognition.cortex import reason, registry_view  # noqa: E402
from greg.cognition.genomes import active_inference_learning as ail, bandits as bd  # noqa: E402

OUT = Path(__file__).with_name("diagnostics.json")
EARLIER = "886af7ae"                                 # the v15 freeze: bandit_exact_dp 1.0.0, ..._learning 1.0.1
FAMILIES = {bd.INTELLIGENCES[0].genome.family: bd.INTELLIGENCES[0], ail.FAMILY: ail.INTELLIGENCES[0]}
BUDGET = {"latency_s": 60.0}


def earlier():
    """{family: solve} as v15 measured them, loaded from git without touching the installed modules."""
    out = {}
    for name in ("active_inference_learning", "bandits"):
        source = subprocess.run(["git", "show", f"{EARLIER}:greg/cognition/genomes/{name}.py"], cwd=ROOT, check=True,
                                capture_output=True, text=True).stdout
        module = types.ModuleType(f"greg.cognition.genomes.v15_{name}")
        module.__package__ = "greg.cognition.genomes"
        sys.modules[module.__name__] = module
        exec(compile(source, f"{EARLIER}:{name}.py", "exec"), module.__dict__)
        if name == "bandits":
            module.ail = out["ail"]                  # its own sibling, not today's
        out["ail" if name == "active_inference_learning" else "bd"] = module
    return {bd.INTELLIGENCES[0].genome.family: out["bd"].dp_solve, ail.FAMILY: out["ail"].solve}


def long_problem(seed):
    r = random.Random(f"v16:long:{seed}")
    arms = 3 if seed % 3 == 2 else 2
    return {"arm_priors": [[float(r.choice((1, 1, 2, 3))), float(r.choice((1, 1, 2, 3)))] for _ in range(arms)],
            "horizon": r.randint(15, 17) if arms == 3 else r.randint(30, 38)}


def same_policy(seeds):
    before, rows = earlier(), []
    for seed in seeds:
        for family, item in FAMILIES.items():
            data, _ = item.instance(seed)
            old, new = before[family](data, BUDGET)["output"], item.solve(data, BUDGET)["output"]
            table = {".".join(str(c) for pair in counts for c in pair): arm
                     for counts, arm in ail.unpack(data, new["policy"]).items()}
            rows.append({"seed": seed, "family": family, "states": len(table), "identical_policy": table == old["policy"],
                         "identical_reward": new["expected_reward"] == old["expected_reward"]})
    return rows


def long_plans(seeds):
    registry, rows = registry_view(), []
    for family in FAMILIES:
        registry.set_state(f"cognition.{family}", "ATTACHED")
    for seed in seeds:
        data = long_problem(seed)
        best = ail.optimal_reward(data)
        row = {"seed": seed, "arms": len(data["arm_priors"]), "horizon": data["horizon"],
               "greedy_regret": (best - ail.baseline(data)["expected_reward"]) / data["horizon"]}
        for family, item in FAMILIES.items():
            r = reason({"problem_id": f"v16-long-{seed}", "operation": item.genome.operation, "data": data,
                        "geometry": {"latency_limit": 30}}, registry=registry)
            answered = r["abstention_state"] == "NONE"
            row[family] = {"answered": answered, "verdict": r["evaluator_result"].get("verdict"),
                           "bytes": len(json.dumps(r["output"])) if answered else None,
                           "regret": (best - r["output"]["expected_reward"]) / data["horizon"] if answered else None}
        rows.append(row)
    return rows


def main():
    smoke = "--smoke" in sys.argv
    if not smoke and OUT.exists():
        raise SystemExit(f"{OUT.name} exists; these diagnostics run once")
    same, long_ = ((range(0, 2), range(0, 3)) if smoke else (range(13200, 13210), range(13210, 13230)))
    report = {"same_policy": same_policy(same), "long_plans": long_plans(long_)}
    text = json.dumps(report, indent=1) + "\n"
    if smoke:
        print(text)
    else:
        OUT.write_text(text)
        print("same policy:", all(r["identical_policy"] and r["identical_reward"] for r in report["same_policy"]))
        for family in FAMILIES:
            rows = [r[family] for r in report["long_plans"]]
            print(family, "answered", sum(r["answered"] for r in rows), "of", len(rows))


if __name__ == "__main__":
    main()
