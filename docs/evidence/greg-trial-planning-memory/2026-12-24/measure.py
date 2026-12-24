"""Peak memory of the four trial-planning genomes, of their verifiers and of the two arms each was compared with.

Post hoc: admission runs v13, v15 and v16 did not record memory. Development seeds 0-9, plus the largest problem each
genome accepts. Every call runs in its own forked process, so no cache carries over. The figure is the peak of what the
call allocated through Python and NumPy (``tracemalloc``), without the interpreter itself. Not an input to any admission
rule. Run from the repository root: ``PYTHONPATH=. python docs/evidence/greg-trial-planning-memory/2026-12-24/measure.py``
"""
import json
import multiprocessing
from pathlib import Path
import statistics
import subprocess
import tracemalloc

from greg.cognition.genomes import library

SEEDS = range(10)
BUDGET = {"latency_s": 300.0, "compute": 100000}


def zeros(options, left):
    return [{"counts": [[0, 0]] * options, "remaining": left}]


def spread(options, causes):
    return [[0.05 + 0.9 * ((7 * i + 5 * h) % 17) / 16 for h in range(causes)] for i in range(options)]


def priors(options):
    """All different, so no option can share another's table."""
    return [[1.0 + i / 8, 1.0 + (5 * i % 64) / 8] for i in range(options)]


PLANS = {"2 options, 38 trials": {"arm_priors": priors(2), "horizon": 38},
         "3 options, 17 trials": {"arm_priors": priors(3), "horizon": 17}}
LARGEST = {
    "bandit_exact_dp": PLANS,
    "meta_active_inference_learning": PLANS,
    "bandit_gittins_next": {"64 options, 200 trials left": {"arm_priors": priors(64), "campaigns": zeros(64, 200)}},
    "meta_active_inference_probe": {"12 options, 32 causes, 1000 trials left": {
        "hypothesis_prior": [1 / 32] * 32, "success_rates": spread(12, 32), "campaigns": zeros(12, 1000)}},
}


def peak(job):
    """(answered, peak bytes) of one call in this fresh process."""
    family, arm, data = job
    item = library.executables()[family]
    out = item.solve(data, BUDGET) if arm in ("candidate", "verifier") else None
    if arm == "verifier":
        tracemalloc.start()
        done = all(v for k, v in item.verify(data, out["output"], out["certificate"]).items() if k != "detail")
    else:
        tracemalloc.start()
        result = item.solve(data, BUDGET) if arm == "candidate" else getattr(item, arm)(data)
        done = result["status"] == "ANSWER" if arm == "candidate" else result is not None
    size = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    return done, size


def main():
    ex, jobs = library.executables(), []
    for family, large in LARGEST.items():
        problems = [(f"seed {s}", ex[family].instance(s)[0]) for s in SEEDS] + list(large.items())
        jobs += [(name, (family, arm, data)) for name, data in problems
                 for arm in ("candidate", "verifier", "baseline", "competitor")]
    with multiprocessing.get_context("fork").Pool(maxtasksperchild=1) as pool:
        sizes = pool.map(peak, [job for _, job in jobs], chunksize=1)
    report = {"commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(), "unit": "bytes",
              "genomes": {}}
    for (name, (family, arm, _)), (done, size) in zip(jobs, sizes):
        assert done, (family, arm, name)
        g = report["genomes"].setdefault(family, {"version": ex[family].genome.version, "development": {}, "largest": {}})
        if name.startswith("seed"):
            g["development"].setdefault(arm, []).append(size)
        else:
            g["largest"].setdefault(name, {})[arm] = size
    for g in report["genomes"].values():
        g["development"] = {arm: {"median": round(statistics.median(v)), "max": max(v)}
                            for arm, v in g["development"].items()}
    Path(__file__).with_name("memory.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
