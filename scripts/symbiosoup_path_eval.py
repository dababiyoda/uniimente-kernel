#!/usr/bin/env python3
"""How the soup does on the rules it was given, against its ablation, random tapes and a direct solver.

    python scripts/symbiosoup_path_eval.py OUT.json [first_seed last_seed]

Not an admission run. ``soup_with_culture`` starts from the organisms the soup found on seeds 0-9."""
import json
import multiprocessing
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from greg.cognition.genomes import symbiosoup as ss  # noqa: E402

ARMS = {"soup": ss._meet, "soup_with_culture": ss._meet, "crossover_instead_of_meeting": ss._crossover,
        "fresh_random_tapes": None}


def one(job):
    arm, seed, culture = job
    data, truth = ss.instance(seed)
    started, generations = time.process_time(), 0
    if arm == "direct_per_cell_fit":
        out = ss.direct_competitor(data)
    else:
        x, y, queries, _ = ss._parse(data)
        tape, generations, _ = ss.evolve(x, y, [bytes.fromhex(t) for t in culture], variation=ARMS[arm])
        out = None if tape is None else ss._result(tape, queries)
    return {"arm": arm, "seed": seed, "generations": generations, "cpu_s": round(time.process_time() - started, 2),
            "organism": out and out["organism"], **ss.score(data, truth, out)}


def main():
    first, last = (int(v) for v in sys.argv[2:4]) if len(sys.argv) > 3 else (500, 547)
    with multiprocessing.Pool() as pool:
        culture = [r["organism"] for r in pool.imap(one, [("soup", s, ()) for s in range(10)]) if r["organism"]]
        jobs = [(arm, seed, culture if arm == "soup_with_culture" else ())
                for seed in range(first, last + 1) for arm in (*ARMS, "direct_per_cell_fit")]
        rows = sorted(pool.imap_unordered(one, jobs), key=lambda r: (r["arm"], r["seed"]))
    summary = {}
    for arm in (*ARMS, "direct_per_cell_fit"):
        mine = [r for r in rows if r["arm"] == arm]
        summary[arm] = {"n": len(mine), **{c: sum(r["category"] == c for r in mine)
                                           for c in ("correct", "wrong", "abstain")},
                        "median_generations": sorted(r["generations"] for r in mine)[len(mine) // 2],
                        "mean_cpu_s": round(sum(r["cpu_s"] for r in mine) / len(mine), 2)}
    Path(sys.argv[1]).write_text(json.dumps({"seeds": [first, last], "culture_size": len(culture),
                                             "summary": summary, "rows": rows}, indent=1) + "\n")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
