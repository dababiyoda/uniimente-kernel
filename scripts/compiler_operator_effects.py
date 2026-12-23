"""Effect benchmark of the Competency Compiler's computing mental-model operators (DEVELOPMENT ONLY).

    python scripts/compiler_operator_effects.py          # prints one line per operator and the JSON summary

For each operator that computes, N seeded synthetic decision problems are drawn from a declared generator, the
decision is made twice, once by a declared baseline that does not use the model and once by the operator's own
compute function in ``greg.cognition.compiler`` (the code the compiler runs), and the realised decision quality is
compared. The generators were written once, before any result was seen, and are not tuned to make an operator win;
several effects are definitional (the operator's rule is the optimum under the generator's own assumptions) and say
so in their ``kind``. A zero or negative effect is a valid result and is reported as measured.

Nothing here is held-out evidence or an admission: the seeds are development seeds (``SEEDS``), the problems are
synthetic, and the baselines are simple named heuristics, not the strongest practitioner method. The one-line
``summary`` of each operator is quoted verbatim in that operator's ``benchmark`` field, and
``tests/unit/test_greg_compiler_operators.py`` re-runs this file and checks the quote.
"""
from __future__ import annotations

import json
import math
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from greg.cognition import compiler as C  # noqa: E402

N = 200
SEEDS = range(N)


def _rng(op, seed):
    return random.Random(f"compiler-operator-effects/{op}/{seed}")


def _dirichlet(r, n, conc=1.0):
    xs = [r.gammavariate(conc, 1.0) for _ in range(n)]
    s = sum(xs)
    return [x / s for x in xs]


def _dist(r):
    k = r.randint(2, 4)
    ps = _dirichlet(r, k)
    return [[p, round(r.uniform(-10, 10), 3)] for p in ps]


def _ev(d):
    return sum(p * x for p, x in d)


# ------------------------------------------------------------------ one generator + metric per operator
def expected_value(seed):
    r = _rng("expected_value", seed)
    options = {f"o{i}": _dist(r) for i in range(r.randint(2, 5))}
    modal = {k: sorted(d, key=lambda o: (-o[0], -o[1]))[0][1] for k, d in options.items()}
    without = C._best(modal)
    with_ = C.expected_value({"options": options})["analysis"]["best_by_expected_value"]
    return _ev(options[with_]), _ev(options[without])


def opportunity_cost(seed):
    r = _rng("opportunity_cost", seed)
    values = {f"o{i}": round(r.uniform(-5, 10), 3) for i in range(r.randint(3, 6))}
    proposed = r.choice(sorted(values))
    without = values[proposed] if values[proposed] > 0 else 0.0        # accept the proposal if it is profitable
    a = C.opportunity_cost({"options": values, "chosen": proposed})["analysis"]
    pick = a["chosen"] if a["economic_profit"] >= 0 else a["best_forgone"]
    with_ = values[pick] if values[pick] > 0 else 0.0
    return with_, without


def optionality(seed):
    r = _rng("optionality", seed)
    states = [f"s{i}" for i in range(r.randint(2, 4))]
    probs = dict(zip(states, _dirichlet(r, len(states))))
    actions = {f"a{i}": {s: round(r.uniform(0, 10), 3) for s in states} for i in range(r.randint(2, 4))}
    delay = round(r.uniform(0, 3), 3)
    a = C.optionality({"probabilities": probs, "actions": actions, "delay_cost": delay})["analysis"]
    without = a["commit_now_value"]                                    # always commit now
    with_ = a["wait_value"] if a["option_value"] > 0 else a["commit_now_value"]
    return with_, without


def counterfactuals(seed):
    r = _rng("counterfactuals", seed)
    rows, truth = {}, {}
    for i in range(r.randint(3, 6)):
        base, effect = r.uniform(0, 10), r.uniform(-2, 4)
        rows[f"i{i}"] = {"outcome": base + effect, "counterfactual": base + r.gauss(0, 1.5)}   # a noisy estimate
        truth[f"i{i}"] = effect
    a = C.counterfactuals({"interventions": rows})["analysis"]
    return truth[a["best_by_effect"]], truth[a["best_by_outcome_alone"]]


def constraint_analysis(seed):
    r = _rng("constraint_analysis", seed)
    res = [f"r{i}" for i in range(r.randint(2, 5))]
    caps = {x: r.uniform(10, 100) for x in res}
    per = {x: r.uniform(0.5, 5) for x in res}

    def units(expand):
        return min((caps[x] * (1.2 if x == expand else 1.0)) / per[x] for x in res)
    without = units(C._best(per))                       # expand the heaviest consumer per unit
    with_ = units(C.constraint_analysis({"capacities": caps, "per_unit": per})["analysis"]["binding_constraint"])
    return with_, without


def systems_thinking(seed):
    import numpy as np
    r = _rng("systems_thinking", seed)
    n = r.randint(4, 8)
    links = []
    for u in range(n):
        for v in range(n):
            if u != v and r.random() < 0.25:
                w = r.uniform(-1.6, 1.6)
                if abs(w) >= 0.1:
                    links.append([f"x{u}", f"x{v}", w])
    if not links:
        links = [["x0", "x1", 0.5]]
    m = np.zeros((n, n))
    for u, v, w in links:
        m[int(v[1:]), int(u[1:])] = w
    diverges = bool(max(abs(np.linalg.eigvals(m))) > 1.0)                 # x(t+1) = W x(t) grows without limit
    a = C.systems_thinking({"links": links})["analysis"]
    return float(a["can_amplify"] == diverges), float(not diverges), diverges   # baseline: chains never diverge


def control_point_analysis(seed):
    import networkx as nx
    r = _rng("control_point_analysis", seed)
    n = r.randint(6, 10)
    nodes = [f"v{i}" for i in range(n)]
    edges = {}
    for i in range(n - 1):                                            # a path guarantees s reaches t
        edges[(nodes[i], nodes[i + 1])] = r.randint(1, 20)
    for _ in range(2 * n):
        u, v = r.sample(nodes, 2)
        if (u, v) not in edges and (v, u) not in edges:
            edges[(u, v)] = r.randint(1, 20)
    data = {"edges": [[u, v, c] for (u, v), c in sorted(edges.items())], "source": nodes[0], "sink": nodes[-1]}

    def flow_after(edge):
        g = nx.DiGraph()
        for (u, v), c in edges.items():
            g.add_edge(u, v, capacity=c + (5 if (u, v) == edge else 0))
        return nx.maximum_flow_value(g, nodes[0], nodes[-1])
    base = flow_after(None)
    weakest = sorted(edges, key=lambda e: (edges[e], e))[0]          # upgrade the lowest-capacity edge
    cut = C.control_point_analysis(data)["analysis"]["control_points"]
    return flow_after(tuple(cut[0][:2])) - base, flow_after(weakest) - base


def dependency_analysis(seed):
    r = _rng("dependency_analysis", seed)
    n = r.randint(8, 15)
    nodes = [f"m{i}" for i in range(n)]
    depends = {x: sorted({nodes[j] for j in range(i) if r.random() < 0.25}) for i, x in enumerate(nodes)}
    fault = {x: r.uniform(0.01, 0.2) for x in nodes}
    dependents = C._dependents(C._graph_of(depends, "dependency_analysis", "depends_on"))

    def loss(hardened):                                               # expected nodes lost to single faults
        return sum(fault[f] * (1 + len(dependents[f])) for f in nodes if f != hardened)
    direct = {x: sum(x in d for d in depends.values()) for x in nodes}
    a = C.dependency_analysis({"depends_on": depends})["analysis"]
    return -loss(a["most_critical"]), -loss(C._best(direct))       # baseline: most direct dependents


def backcasting(seed):
    r = _rng("backcasting", seed)
    n = r.randint(10, 20)
    tasks = [f"t{i}" for i in range(n)]
    requires = {x: sorted({tasks[j] for j in range(i) if r.random() < 0.2}) for i, x in enumerate(tasks)}
    durations = {x: r.randint(1, 5) for x in tasks}
    goal = tasks[r.randint(n // 2, n - 1)]
    order = C._topological(requires)
    r.shuffle(order)
    listed, done, time = list(order), set(), 0                       # baseline: work the task list in order
    while goal not in done:
        for x in listed:
            if x not in done and set(requires[x]) <= done:
                done.add(x)
                time += durations[x]
                break
    a = C.backcasting({"goal": goal, "requires": requires, "durations": durations})["analysis"]
    return -a["work"], -time


def weakest_link_reasoning(seed):
    r = _rng("weakest_link_reasoning", seed)
    chain = {f"l{i}": r.uniform(0.5, 1.0) for i in range(r.randint(3, 8))}

    def strength(improved):
        return min(min(1.0, v + 0.1) if k == improved else v for k, v in chain.items())
    random_link = r.choice(sorted(chain))                             # baseline: an uninformed choice
    return (strength(C.weakest_link_reasoning({"chain": chain})["analysis"]["weakest_link"]),
            strength(random_link))


def marginal_analysis(seed):
    r = _rng("marginal_analysis", seed)
    a, c1, c2, fixed = r.uniform(5, 20), r.uniform(0.5, 3), r.uniform(0.05, 0.5), r.uniform(0, 10)
    levels = [{"quantity": q, "benefit": a * math.sqrt(q) * 3 + r.gauss(0, 2) * (q > 0),
               "cost": (fixed if q else 0) + c1 * q + c2 * q * q} for q in range(11)]
    net = {lv["quantity"]: lv["benefit"] - lv["cost"] for lv in levels}
    profitable = [lv["quantity"] for lv in levels if lv["benefit"] >= lv["cost"]]
    without = net[profitable[-1]] if profitable else 0.0                # do as much as covers its total cost
    with_ = net[C.marginal_analysis({"levels": levels})["analysis"]["recommended_quantity"]]
    return with_, without


def power_law_reasoning(seed):
    r = _rng("power_law_reasoning", seed)
    if r.random() < 0.3:
        xs, heavy = [r.lognormvariate(0, 0.5) for _ in range(200)], False
    else:
        alpha = r.uniform(0.8, 3.5)
        xs, heavy = [r.paretovariate(alpha) for _ in range(200)], alpha <= 2.0
    flagged = C.power_law_reasoning({"samples": xs})["analysis"]["mean_unreliable"]
    return float(flagged == heavy), float(not heavy), heavy      # baseline: assume the mean is reliable


def portfolio_concentration(seed):
    r = _rng("portfolio_concentration", seed)
    mu = [r.uniform(0.02, 0.06) for _ in range(5)]
    beta = [r.uniform(0.5, 1.5) for _ in range(5)]
    allocations = [_dirichlet(r, 5, conc) for conc in (0.2, 1.0, 5.0)]

    def p_loss(w):                                                    # one-factor normal returns: P(return < -15%)
        mean = sum(a * m for a, m in zip(w, mu))
        var = (sum(a * b for a, b in zip(w, beta)) * 0.12) ** 2 + sum((a * 0.3) ** 2 for a in w)
        return 0.5 * (1 + math.erf((-0.15 - mean) / math.sqrt(2 * var)))
    exp = [sum(a * m for a, m in zip(w, mu)) for w in allocations]
    without = max(range(3), key=lambda i: exp[i])                     # baseline: highest expected return
    near = [i for i in range(3) if exp[i] >= exp[without] - 0.005]
    hhi = {i: C.portfolio_concentration({"weights": {f"h{j}": a for j, a in enumerate(allocations[i])}})
           ["analysis"]["hhi"] for i in near}
    with_ = min(near, key=lambda i: (hhi[i], i))
    return -p_loss(allocations[with_]), -p_loss(allocations[without])


def asymmetry_analysis(seed):
    r = _rng("asymmetry_analysis", seed)
    options = {}
    for i in range(r.randint(3, 5)):
        k = r.randint(2, 4)
        ps = _dirichlet(r, k)
        options[f"o{i}"] = [[p, round(r.uniform(-60, 40), 3)] for p in ps]
    a = C.asymmetry_analysis({"options": options, "ruin_bound": 30})["analysis"]
    without = a["best_by_expected_value"]
    with_ = a["recommended"] or without

    def survival(name):                                               # 100 units, 20 rounds, 200 paths
        alive = 0
        for path in range(200):
            rr = random.Random(f"asym-path/{seed}/{name}/{path}")
            wealth = 100.0
            for _ in range(20):
                u, acc = rr.random(), 0.0
                for p, x in options[name]:
                    acc += p
                    if u <= acc:
                        wealth += x
                        break
                else:
                    wealth += options[name][-1][1]
                if wealth <= 0:
                    break
            alive += wealth > 0
        return alive / 200
    return survival(with_), survival(without)


def regenerative_impact_analysis(seed):
    r = _rng("regenerative_impact_analysis", seed)
    people = [f"p{i}" for i in range(r.randint(4, 6))]
    plans = {f"plan{i}": {p: round(r.uniform(-3, 5), 3) for p in people} for i in range(r.randint(3, 5))}
    a = C.regenerative_impact_analysis({"plans": plans})["analysis"]
    harmed = {k: len(v["worse_off"]) for k, v in a["plans"].items()}
    with_ = a["recommended"] or a["best_by_total"]
    return -harmed[with_], -harmed[a["best_by_total"]]                # baseline: largest total


def bayesian_updating(seed):
    r = _rng("bayesian_updating", seed)
    hyp = [f"h{i}" for i in range(r.randint(2, 4))]
    prior = dict(zip(hyp, _dirichlet(r, len(hyp), 0.5)))
    lik = {h: r.uniform(0.05, 0.95) for h in hyp}
    a = C.bayesian_updating({"prior": prior, "likelihoods": [lik]})["analysis"]
    post = a["posterior"]                                             # P(correct | evidence) of the chosen one
    return post[a["most_probable"]], post[a["most_likely_by_evidence_alone"]]


BENCHMARKS = {
    "bayesian_updating": (bayesian_updating, "P(chosen hypothesis is true)", "most likely by the evidence alone "
                          "(base-rate neglect)", "definitional"),
    "expected_value": (expected_value, "expected payoff of the choice", "best most-probable payoff", "definitional"),
    "opportunity_cost": (opportunity_cost, "value realised", "accept the proposed option when it is profitable",
                         "definitional"),
    "optionality": (optionality, "expected value", "always commit now", "definitional under its stated assumption"),
    "counterfactuals": (counterfactuals, "true effect of the choice", "best outcome level (no counterfactual)",
                        "noisy counterfactual estimates (sd 1.5)"),
    "constraint_analysis": (constraint_analysis, "units after a 20% expansion", "expand the heaviest per-unit use",
                            "definitional"),
    "systems_thinking": (systems_thinking, "accuracy predicting divergence of x(t+1)=Wx(t)", "chains never diverge",
                         "predictive, not definitional"),
    "control_point_analysis": (control_point_analysis, "max-flow gain from +5 on one edge", "upgrade the lowest-"
                               "capacity edge", "not definitional (cuts need not be unique)"),
    "dependency_analysis": (dependency_analysis, "minus expected nodes lost to single faults", "harden the node with "
                            "most direct dependents", "fault rates unknown to both rules"),
    "backcasting": (backcasting, "minus time to the goal", "work the declared task list in order", "definitional"),
    "weakest_link_reasoning": (weakest_link_reasoning, "chain strength after +0.1 on one link", "an uninformed "
                               "(random) link", "definitional"),
    "marginal_analysis": (marginal_analysis, "net value at the chosen level", "largest quantity whose benefit covers "
                          "its cost", "noisy, possibly non-concave benefits"),
    "power_law_reasoning": (power_law_reasoning, "accuracy flagging alpha <= 2", "assume the mean is reliable",
                            "predictive, 200 samples, k = sqrt(n)"),
    "portfolio_concentration": (portfolio_concentration, "minus P(loss > 15%)", "highest expected return",
                                "one-factor normal model"),
    "asymmetry_analysis": (asymmetry_analysis, "survival over 20 rounds (ruin bound 30 of 100)", "highest expected "
                           "value", "trade-off: may give up expected value"),
    "regenerative_impact_analysis": (regenerative_impact_analysis, "minus participants made worse off",
                                     "largest total change", "definitional"),
}


def measure(operator_id: str) -> dict:
    fn, metric, baseline, kind = BENCHMARKS[operator_id]
    rows = [fn(seed) for seed in SEEDS]
    pairs = [row[:2] for row in rows]
    wins = sum(a > b + 1e-12 for a, b in pairs)
    losses = sum(b > a + 1e-12 for a, b in pairs)
    with_ = sum(a for a, _ in pairs) / N
    without = sum(b for _, b in pairs) / N
    return {"operator_id": operator_id, "n": N, "seeds": f"{SEEDS.start}-{SEEDS.stop - 1}", "metric": metric,
            "baseline": baseline, "kind": kind, "with": with_, "without": without, "delta": with_ - without,
            "wins": wins, "ties": N - wins - losses, "losses": losses,
            # a predictive benchmark also reports the accuracy of always predicting the more frequent class, so an
            # accuracy is never read without its base rate
            **({"majority_class_accuracy": max(sum(r[2] for r in rows), N - sum(r[2] for r in rows)) / N}
               if len(rows[0]) == 3 else {})}


def summary(result: dict) -> str:
    return (f"effect benchmark (scripts/compiler_operator_effects.py, dev seeds {result['seeds']}, synthetic, "
            f"{result['kind']}): {result['metric']} {result['with']:.3f} with vs {result['without']:.3f} "
            f"without (baseline: {result['baseline']}); delta {result['delta']:+.3f}; "
            f"{result['wins']}-{result['ties']}-{result['losses']} win-tie-loss"
            + (f"; always predicting the majority class scores {result['majority_class_accuracy']:.3f}"
               if "majority_class_accuracy" in result else ""))


def main() -> int:
    results = {op: measure(op) for op in BENCHMARKS}
    for op, res in results.items():
        print(f"{op}: {summary(res)}")
    print(json.dumps(results, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
