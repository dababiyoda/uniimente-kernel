"""Pre-registered diagnostics for admission run 2026-12-23-v15 (bandit_gittins_next, meta_active_inference_probe).

Committed with PREREGISTRATION.md before freeze.json. NOT inputs to the admission RULE, which reads only seeds
3100-3129. They ask where each rule pays and where it breaks. Seeds 3200-3299: ten conditions of ten seeds, condition =
(seed - 3200) // 10. Every arm runs the same 200 recorded campaigns; the figure is the mean gap per pull between the best
option's true rate and the pulled option's. Run once, after the rule run, from the freeze commit; it refuses to
overwrite diagnostics.json. The smoke test before the freeze used the separate namespace "smoke" (--smoke).

  python docs/evidence/greg-genome-admission/2026-12-23-v15/diagnostics.py
"""
from __future__ import annotations

import json
import random
import sys
import time
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))
import numpy as np  # noqa: E402

from greg.cognition.genomes import bandits as b  # noqa: E402
from greg.cognition.genomes.admission import sign_test  # noqa: E402

OUT = Path(__file__).with_name("diagnostics.json")
SEEDS = range(3200, 3300)
CONDITIONS = ("index_short", "index_long", "index_many_options", "index_overconfident_wrong_prior", "index_drifting_rates",
              "probe_short", "probe_long", "probe_no_cheap_probe", "probe_true_cause_not_declared",
              "probe_against_an_index")
REPLAYS = 200
BUDGET = {"latency_s": 120.0}


def _weighted(weight):
    """The probe rule with another information weight: is the declared 2 sqrt(L) at a sensible place?"""
    def rule(belief, rates, left):
        m, info = b._best_option_information(belief, rates)
        return m * b.LN_PREFERENCE + weight * np.sqrt(left[:, None]) * info
    return b._probe_arm(rule)


def _solve(solve):
    def act(data):
        res = solve(data, BUDGET)
        if res["status"] != "ANSWER":
            raise RuntimeError(res)
        return res["output"]
    return act


INDEX_ARMS = {"candidate": _solve(b.index_solve), "greedy": b.index_greedy,
              "knowledge_gradient": b.index_knowledge_gradient, "scaled_information": b.index_scaled_information,
              "bayes_ucb": b.index_bayes_ucb}
PROBE_ARMS = {"candidate": _solve(b.probe_solve), "greedy": b.probe_greedy,
              "knowledge_gradient": b.probe_knowledge_gradient, "lookahead2": b.probe_lookahead2,
              "information_directed": b.probe_information_directed, "weight_1": _weighted(1.0), "weight_4": _weighted(4.0)}


def _beta_index(data):
    """The Gittins index on shared-cause options: each option gets the Beta prior matching its mean and variance under
    the declared hypotheses, and what one option teaches about another is lost."""
    p = np.array(data["hypothesis_prior"])
    priors = []
    for row in np.array(data["success_rates"]):
        m = float(p @ row)
        size = m * (1 - m) / max(float(p @ (row - m) ** 2), 1e-6) - 1
        priors.append([float(np.clip(m * size, 0.5, 50)), float(np.clip((1 - m) * size, 0.5, 50))])
    return INDEX_ARMS["candidate"]({"arm_priors": priors, "campaigns": data["campaigns"]})


def generate(seed, namespace="diag:v15"):
    """(condition, data, true rates per campaign: [K] or, when they drift, [K][T])."""
    cond = CONDITIONS[(seed - 3200) // 10]
    r = random.Random(f"{namespace}:{seed}")
    rng = np.random.default_rng([1524, r.getrandbits(32)])
    horizon = {"index_short": (6, 12), "probe_short": (6, 12), "index_long": (100, 120),
               "probe_long": (100, 120)}.get(cond, (30, 60))
    horizon = r.randint(*horizon)
    if cond.startswith("index"):
        arms = r.randint(16, 24) if cond == "index_many_options" else r.randint(4, 8)
        priors = [[float(r.choice((1, 1, 2, 3))), float(r.choice((1, 1, 2, 3)))] for _ in range(arms)]
        a, c = np.array(priors).T
        rates = rng.beta(a, c, size=(REPLAYS, arms))
        if cond == "index_overconfident_wrong_prior":         # 20 pseudo-counts per option, centred on 1 - the true mean
            means = [r.uniform(0.2, 0.8) for _ in range(arms)]
            priors = [[20 * (1 - m), 20 * m] for m in means]
            rates = np.clip(np.array(means) + rng.normal(0, 0.05, (REPLAYS, arms)), 0.01, 0.99)
        if cond == "index_drifting_rates":                    # each option's rate is redrawn with probability 0.03 a pull
            path = np.repeat(rates[:, :, None], horizon, axis=2)
            for t in range(1, horizon):
                new = rng.random((REPLAYS, arms)) < 0.03
                path[:, :, t] = np.where(new, rng.beta(a, c, size=(REPLAYS, arms)), path[:, :, t - 1])
            rates = path
        data = {"arm_priors": priors}
    else:
        prior, table = b._probe_world(r)
        if cond == "probe_no_cheap_probe":                    # every option drawn alike: none is a poorly paid informer
            table = [[0.1 + 0.8 * r.betavariate(1.2, 1.2) for _ in prior] for _ in table]
        worlds = rng.choice(len(prior), size=REPLAYS, p=prior)
        rates = np.array(table)[:, worlds].T
        if cond == "probe_true_cause_not_declared":           # the truth lies between two declared hypotheses
            other = rng.choice(len(prior), size=REPLAYS, p=prior)
            rates = 0.5 * (rates + np.array(table)[:, other].T)
        data = {"hypothesis_prior": prior, "success_rates": table}
    arms = rates.shape[1]
    data["campaigns"] = [{"counts": [[0, 0]] * arms, "remaining": horizon,
                          "outcomes": b._record(rng, row, horizon) if row.ndim == 1 else None} for row in rates]
    return cond, data, rates


def drifting(data, rates, rng):
    """Drift breaks the record contract (an outcome depends on when it is pulled), so campaigns run live, pull by pull,
    with common random numbers across arms. No arm is told about the drift."""
    n, arms, horizon = rates.shape
    luck, best, out = rng.random((n, horizon)), rates.max(axis=1), {}
    for name, act in INDEX_ARMS.items():
        counts, loss = np.zeros((n, arms, 2), int), 0.0
        for t in range(horizon):
            live = {"arm_priors": data["arm_priors"],
                    "campaigns": [{"counts": c, "remaining": horizon - t} for c in counts.tolist()]}
            k = np.array([p[0] for p in act(live)["pulls"]])
            p = rates[np.arange(n), k, t]
            counts[np.arange(n), k, np.where(luck[:, t] < p, 0, 1)] += 1
            loss += float((best[:, t] - p).mean())
        out[name] = loss / horizon
    return out


def one(args):
    seed, namespace = args
    cond, data, rates = generate(seed, namespace)
    row = {"seed": seed, "condition": cond, "options": rates.shape[1], "pulls": data["campaigns"][0]["remaining"]}
    if cond == "index_drifting_rates":
        return {**row, "regret_per_pull": drifting(data, rates, np.random.default_rng([1525, seed]))}
    arms = dict(INDEX_ARMS if cond.startswith("index") else PROBE_ARMS)
    if cond == "probe_against_an_index":
        arms["beta_matched_gittins"] = _beta_index
    regret, seconds = {}, {}
    for name, act in arms.items():
        start = time.perf_counter()
        out = act(data)
        seconds[name] = round(time.perf_counter() - start, 4)
        regret[name] = -b.replay_score(data, {"rates": rates.tolist()}, out)["quality"]
    return {**row, "regret_per_pull": regret, "seconds": seconds}


def summarise(rows):
    out = {}
    for cond in CONDITIONS:
        part = [r["regret_per_pull"] for r in rows if r["condition"] == cond]
        if not part:
            continue
        out[cond] = {}
        for name in part[0]:
            wins = sum(p["candidate"] < p[name] - 1e-12 for p in part)
            losses = sum(p["candidate"] > p[name] + 1e-12 for p in part)
            out[cond][name] = {"mean_regret": sum(p[name] for p in part) / len(part),
                               **({} if name == "candidate" else {"candidate_wins": wins, "candidate_losses": losses,
                                                                  "p_better": sign_test(wins, losses),
                                                                  "p_worse": sign_test(losses, wins)})}
    return out


def main():
    smoke = "--smoke" in sys.argv
    if OUT.exists() and not smoke:
        raise SystemExit("refusing to overwrite diagnostics.json: the diagnostics run once")
    seeds = [s for s in SEEDS if not smoke or s % 10 < 2]
    with Pool(3) as pool:
        rows = pool.map(one, [(s, "smoke" if smoke else "diag:v15") for s in seeds], chunksize=1)
    summary = summarise(rows)
    if not smoke:
        OUT.write_text(json.dumps({"run": "2026-12-23-v15-diagnostics", "summary": summary, "rows": rows}, indent=1) + "\n")
    for cond, arms in summary.items():
        print(cond, {k: (round(v["mean_regret"], 5), v.get("candidate_wins"), v.get("candidate_losses"))
                     for k, v in arms.items()})


if __name__ == "__main__":
    main()
