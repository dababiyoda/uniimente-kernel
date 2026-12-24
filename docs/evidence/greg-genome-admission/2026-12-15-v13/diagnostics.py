"""Pre-registered diagnostic contracts for admission run 2026-12-15-v13 (meta_active_inference_learning 1.0.0).

Committed with PREREGISTRATION.md before freeze.json and before any held-out instance exists. These contracts are
NOT inputs to the admission RULE: the rule reads only seeds 2500-2529 through the harness. They answer the founder's
section VI-VIII questions: under which conditions does the expected-free-energy term pay, and how does it compare with
greedy, Bayes-UCB, knowledge gradient and exact finite-horizon DP (an operational competitor where it is cheap).

Seeds 2700-2799: ten conditions of ten seeds, condition = (seed - 2700) // 10 (2530-2629 were claimed first; 2600-2629 turned out spent by the 2026-10-21 operations admission, so the range moved before anything ran). Run once, after the rule run, from the
freeze commit:  python docs/evidence/greg-genome-admission/2026-12-15-v13/diagnostics.py
It refuses to overwrite diagnostics.json. Nothing here is tuned: every parameter below is fixed in this commit.
"""
from __future__ import annotations

import json
import math
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))
from greg.cognition.genomes import active_inference_learning as g  # noqa: E402

OUT = Path(__file__).with_name("diagnostics.json")
SEEDS = range(2700, 2800)
CONDITIONS = ("short_horizon", "long_horizon", "strong_priors", "weak_priors", "near_identical_arms",
              "separated_arms", "three_arms_native", "misspecified_uninformative_truth",
              "misspecified_overconfident_prior", "tight_budget")
BUDGET_S = 0.05            # tight_budget: candidate latency budget; other arms timed against the same figure


def generate(seed, namespace="diag:v13"):
    """(condition, data, true_rates or None, latency budget). Deterministic in the seed. The smoke test before the
    freeze used namespace "smoke" only, so no held-out instance was drawn."""
    r = random.Random(f"{namespace}:{seed}")
    cond = CONDITIONS[(seed - 2700) // 10]
    pick = lambda: float(r.choice((1, 1, 2, 3)))        # the genome's native prior draw
    truth = None
    budget = 30.0
    if cond == "short_horizon":
        priors, T = [[pick(), pick()] for _ in range(2)], r.randint(4, 6)
    elif cond == "long_horizon":
        priors, T = [[pick(), pick()] for _ in range(2)], r.randint(30, 36)
    elif cond == "strong_priors":
        priors = []
        for _ in range(2):
            n, m = r.randint(20, 40), r.uniform(0.2, 0.8)
            priors.append([round(n * m, 3), round(n * (1 - m), 3)])
        T = r.randint(18, 24)
    elif cond == "weak_priors":
        priors, T = [[r.choice((0.5, 1.0)), r.choice((0.5, 1.0))] for _ in range(2)], r.randint(18, 24)
    elif cond == "near_identical_arms":
        m, n = r.uniform(0.3, 0.7), r.randint(2, 6)
        priors = [[round(n * (m + d), 3), round(n * (1 - m - d), 3)] for d in (0.0, r.uniform(-0.02, 0.02))]
        T = r.randint(18, 24)
    elif cond == "separated_arms":
        n = r.randint(2, 6)
        lo, hi = r.uniform(0.1, 0.3), r.uniform(0.7, 0.9)
        priors = [[round(n * lo, 3), round(n * (1 - lo), 3)], [round(n * hi, 3), round(n * (1 - hi), 3)]]
        r.shuffle(priors)
        T = r.randint(18, 24)
    elif cond == "three_arms_native":
        priors, T = [[pick(), pick()] for _ in range(3)], r.randint(12, 14)
    elif cond == "misspecified_uninformative_truth":
        priors, T = [[pick(), pick()] for _ in range(2)], r.randint(18, 24)
        truth = [r.betavariate(0.5, 0.5) for _ in range(2)]
    elif cond == "misspecified_overconfident_prior":
        # A confident prior (40 pseudo-counts) that ranks the arms the wrong way round.
        lo, hi = r.uniform(0.15, 0.35), r.uniform(0.65, 0.85)
        priors = [[40 * hi, 40 * (1 - hi)], [40 * lo, 40 * (1 - lo)]]
        truth = [lo, hi]
        T = r.randint(18, 24)
    else:  # tight_budget
        priors, T = [[pick(), pick()] for _ in range(2)], r.randint(18, 24)
        budget = BUDGET_S
    priors = [[min(50.0, max(0.5, float(a))), min(50.0, max(0.5, float(b)))] for a, b in priors]
    return cond, {"arm_priors": priors, "horizon": T}, truth, budget


# ------------------------------------------------------------------ arms (each returns a policy table + claim)
def exact_dp(data):
    """Operational competitor: the Bayes-optimal policy itself, by backward induction (optimal under the priors)."""
    priors, T = g._model(data)
    memo = {}

    def v(counts, left):
        if left == 0:
            return 0.0
        if counts in memo:
            return memo[counts]
        best = max(q(counts, left, k) for k in range(len(priors)))
        memo[counts] = best
        return best

    def q(counts, left, k):
        a, b = g._post(priors, counts, k)
        m = a / (a + b)
        return m * (1 + v(g._step(counts, k, True), left - 1)) + (1 - m) * v(g._step(counts, k, False), left - 1)

    def chooser(pr, counts, left):
        qs = [q(counts, left, k) for k in range(len(priors))]
        best = max(qs)
        return next(k for k, x in enumerate(qs) if x >= best - 1e-12)
    return g._arm_policy(data, chooser)


def bayes_ucb(data):
    """Exploration baseline: Bayes-UCB (Kaufmann, Cappe, Garivier 2012), quantile 1 - 1/(t+1), deterministic."""
    from scipy.stats import beta

    def chooser(priors, counts, left):
        t = sum(s + f for s, f in counts) + 1
        idx = [beta.ppf(1 - 1 / (t + 1), *g._post(priors, counts, k)) for k in range(len(priors))]
        best = max(idx)
        return next(k for k, x in enumerate(idx) if x >= best)
    return g._arm_policy(data, chooser)


def candidate(data, budget):
    res = g.solve(data, {"latency_s": budget})
    return res


ARMS = {"greedy": g.baseline, "bayes_ucb": bayes_ucb, "knowledge_gradient": g.knowledge_gradient,
        "bayes_lookahead2": g.bayes_lookahead2, "exact_dp": exact_dp}


def value_under_rates(data, table, rates):
    """Exact expected total successes of a policy table when the arms' true rates are `rates` (misspecification)."""
    priors, T = g._model(data)
    memo = {}

    def go(counts, left):
        if left == 0:
            return 0.0
        if counts in memo:
            return memo[counts]
        k = table[g._key(counts)]
        p = rates[k]
        out = p * (1 + go(g._step(counts, k, True), left - 1)) + (1 - p) * go(g._step(counts, k, False), left - 1)
        memo[counts] = out
        return out
    return go(tuple((0, 0) for _ in priors), T)


def main():
    if OUT.exists():
        raise SystemExit("refusing to overwrite diagnostics.json: the contracts run once")
    rows = []
    for seed in SEEDS:
        cond, data, truth, budget = generate(seed)
        opt = g.optimal_reward(data)
        T = data["horizon"]
        row = {"seed": seed, "condition": cond, "data": data, "true_rates": truth, "optimal_bayes": opt, "arms": {}}
        t0 = time.perf_counter()
        res = candidate(data, budget)
        dt = time.perf_counter() - t0
        entry = {"seconds": round(dt, 4), "status": res["status"]}
        if res["status"] == "UNKNOWN" or res["output"] is None:
            entry["abstained"] = True
        else:
            out = res["output"]
            t1 = time.perf_counter()
            checks = g.verify(data, out, res["certificate"])
            entry.update(verify_seconds=round(time.perf_counter() - t1, 4), verify_failed=[k for k, ok in checks.items() if not ok],
                         value=out["expected_reward"], regret_per_T=(opt - out["expected_reward"]) / T,
                         states=len(out["policy"]), bytes=len(json.dumps(out)))
            if truth:
                entry["value_true"] = value_under_rates(data, out["policy"], truth)
        row["arms"]["candidate"] = entry
        for name, fn in ARMS.items():
            t0 = time.perf_counter()
            out = fn(data)
            dt = time.perf_counter() - t0
            e = {"seconds": round(dt, 4), "value": out["expected_reward"], "regret_per_T": (opt - out["expected_reward"]) / T,
                 "states": len(out["policy"]), "within_budget": dt <= budget}
            if truth:
                e["value_true"] = value_under_rates(data, out["policy"], truth)
            row["arms"][name] = e
        if truth:
            row["oracle_true"] = T * max(truth)
        rows.append(row)
        print(json.dumps({"seed": seed, "condition": cond,
                          "regret": {k: round(v.get("regret_per_T", float("nan")), 5) for k, v in row["arms"].items()}}),
              flush=True)
    OUT.write_text(json.dumps({"run": "2026-12-15-v13-diagnostics", "rows": rows}, indent=1) + "\n")


if __name__ == "__main__":
    main()
