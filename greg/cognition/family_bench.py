"""Native benchmark per executable cognition family (path node P5: real adapter, native benchmark, declared limits).

Every family gets a seeded generator of bounded problems and an oracle written here, independently of
its solver (exact fractions, brute force or closed forms; no shared code with greg/cognition/solvers.py).
Each problem runs through GREG's real entry point (``reason`` -> isolated worker -> independent
falsifier -> typed receipt). A family passes only if every receipt is correct on the oracle and
STRUCTURALLY_VERIFIED by the falsifier (or, for expected abstentions, abstains with the right state).

Declared limits restate the bounds each solver enforces, so a reader knows the domain the result covers.
Results are scoped to those bounded domains; they are not claims about the whole field.
"""
from __future__ import annotations

import ast
from fractions import Fraction
import itertools
import json
import math
from pathlib import Path
import random
import time

ROOT = Path(__file__).resolve().parents[2]
SEED, N = 20261215, 25

LIMITS = {
    "exact": "+ - * / ** over integers and decimals; polynomials of degree 1-4 with rational coefficients; reals only",
    "estimation": "1-32 named factors with ordered nonnegative low/central/high; interval enclosure, not a probability",
    "formal": "linear integer constraints over bounded integer variables (Z3); SAT, UNSAT and UNKNOWN preserved",
    "optimization": "linear objective over bounded integer variables with linear constraints (OR-Tools CP-SAT)",
    "graph": "shortest path on nonnegative weighted directed graphs, at most 10000 edges",
    "search": "least-cost path search over a supplied transition graph with nonnegative costs",
    "probabilistic": "Beta-Bernoulli conjugate update; exchangeability is assumed, not tested",
    "causal": "randomized two-arm difference in means; any other design abstains as UNIDENTIFIED",
    "control": "one PID step with output clamp and conditional-integration anti-windup; no plant model",
    "information": "expected value of perfect information over supplied scenarios whose probabilities sum to one",
    "simulation": "seeded iid Bernoulli step model, samples x steps within the compute ceiling",
    "game": "two-player finite zero-sum games up to 32 x 32 (row player's maximin)",
    "pattern": "population z-score anomalies over at least three observations",
    "micro": "ternary set-point rule (stimulate / abstain / inhibit)",
    "sequential": "finite-horizon fully observed MDP, at most 128 states, horizon at most 100",
    "collective": "weighted quorum over observers with declared independence groups",
}


# ---------------------------------------------------------------- generators and oracles
def _expr(rng):
    terms = [str(rng.choice([rng.randint(-20, 20), round(rng.uniform(-9, 9), rng.randint(1, 3))])) for _ in range(rng.randint(2, 4))]
    ops = [rng.choice(["+", "-", "*", "/"]) for _ in terms[1:]]
    text = terms[0]
    for op, t in zip(ops, terms[1:]):
        if op == "/" and float(t) == 0:
            t = "7"
        text = f"({text}) {op} ({t})"
    return text


def _frac_eval(node):
    if isinstance(node, ast.Expression):
        return _frac_eval(node.body)
    if isinstance(node, ast.Constant):
        return Fraction(str(node.value))
    if isinstance(node, ast.UnaryOp):
        v = _frac_eval(node.operand)
        return -v if isinstance(node.op, ast.USub) else v
    a, b = _frac_eval(node.left), _frac_eval(node.right)
    return {ast.Add: a + b, ast.Sub: a - b, ast.Mult: a * b}.get(type(node.op)) if not isinstance(node.op, ast.Div) else a / b


def gen_exact(rng, i):
    if i % 2:
        roots = [rng.randint(-6, 6) for _ in range(rng.randint(1, 3))]
        coeffs = [Fraction(1)]
        for r in roots:                                 # multiply by (x - r), ascending degree
            coeffs = [(coeffs[k - 1] if k else 0) - r * (coeffs[k] if k < len(coeffs) else 0) for k in range(len(coeffs) + 1)]
        if rng.random() < 0.2:                          # no real roots: x^2 + c
            coeffs = [Fraction(rng.randint(1, 9)), 0, 1]
            roots = []
        return "polynomial", {"polynomial": [int(c) for c in coeffs]}, {"roots": sorted(set(roots))}
    text = _expr(rng)
    return "calculate", {"expression": text}, {"exact": str(_frac_eval(ast.parse(text, mode="eval")))}


def check_exact(out, exp):
    if "exact" in exp:
        value = Fraction(exp["exact"])
        return (out.get("exact") == exp["exact"] and out.get("numerator") == value.numerator
                and out.get("denominator") == value.denominator)
    roots = out.get("real_roots")
    if not exp["roots"]:
        return roots in ("EmptySet", [])
    return isinstance(roots, list) and sorted(Fraction(r) for r in roots) == [Fraction(r) for r in exp["roots"]]


def gen_estimation(rng, i):
    factors = []
    for k in range(rng.randint(1, 5)):
        lo = rng.randint(0, 50)
        c = lo + rng.randint(0, 50)
        factors.append({"name": f"f{k}", "low": lo, "central": c, "high": c + rng.randint(0, 50)})
    prod = lambda key: math.prod(Fraction(f[key]) for f in factors)
    return "estimate", {"factors": factors}, {"low": prod("low"), "central": prod("central"), "high": prod("high")}


def check_close(out, exp, keys):
    return all(isinstance(out.get(k), (int, float)) and math.isclose(out[k], float(exp[k]), rel_tol=1e-9, abs_tol=1e-9) for k in keys)


def _lp(rng):
    names = ["x", "y", "z"][:rng.randint(2, 3)]
    variables = {n: [0, rng.randint(2, 6)] for n in names}
    constraints = [{"coefficients": {n: rng.randint(-3, 3) for n in names}, "op": rng.choice(["<=", ">="]),
                    "rhs": rng.randint(-6, 10)} for _ in range(rng.randint(1, 3))]
    return names, variables, constraints


def _points(variables):
    names = list(variables)
    for values in itertools.product(*(range(lo, hi + 1) for lo, hi in variables.values())):
        yield dict(zip(names, values))


def _ok(point, constraints):
    return all((sum(c["coefficients"][n] * point[n] for n in point) <= c["rhs"]) if c["op"] == "<="
               else (sum(c["coefficients"][n] * point[n] for n in point) >= c["rhs"]) for c in constraints)


def gen_formal(rng, i):
    _, variables, constraints = _lp(rng)
    feasible = any(_ok(p, constraints) for p in _points(variables))
    return "constraints", {"variables": variables, "constraints": constraints}, {"sat": feasible, "variables": variables,
                                                                                "constraints": constraints}


def _assignment(out, exp):
    try:
        point = {n: Fraction(str(v)) for n, v in (out.get("solution") or {}).items()}
    except (ValueError, TypeError):
        return None
    if set(point) != set(exp["variables"]) or any(not lo <= point[n] <= hi for n, (lo, hi) in exp["variables"].items()):
        return None
    return point if _ok(point, exp["constraints"]) else None


def check_formal(out, exp):
    if not exp["sat"]:
        return out.get("solver_status") == "UNSAT"
    return out.get("solver_status") == "SAT" and _assignment(out, exp) is not None


def gen_optimization(rng, i):
    names, variables, constraints = _lp(rng)
    objective = {n: rng.randint(-4, 4) for n in names}
    sense = rng.choice(["min", "max"])
    values = [sum(objective[n] * p[n] for n in names) for p in _points(variables) if _ok(p, constraints)]
    best = (min(values) if sense == "min" else max(values)) if values else None
    data = {"variables": variables, "constraints": constraints, "objective": {"coefficients": objective, "sense": sense}}
    return "optimize", data, {"best": best, "variables": variables, "constraints": constraints, "objective": objective}


def check_optimization(out, exp):
    if exp["best"] is None:
        return out.get("solver_status") == "INFEASIBLE"
    point = _assignment(out, exp)
    return (out.get("solver_status") == "OPTIMAL" and point is not None
            and isinstance(out.get("objective_value"), (int, float)) and math.isclose(out["objective_value"], exp["best"])
            and sum(exp["objective"][n] * point[n] for n in point) == exp["best"])


def _graph(rng):
    nodes = [f"n{k}" for k in range(rng.randint(3, 7))]
    edges = [[a, b, rng.randint(0, 9)] for a in nodes for b in nodes if a != b and rng.random() < 0.35]
    return nodes, edges


def _bellman_ford(edges, start, nodes):
    dist = {n: math.inf for n in nodes}
    dist[start] = 0
    for _ in nodes:
        for a, b, w in edges:
            if dist[a] + w < dist[b]:
                dist[b] = dist[a] + w
    return dist


def gen_graph(rng, i, op="shortest_path"):
    nodes, edges = _graph(rng)
    start, goal = rng.sample(nodes, 2)
    best = _bellman_ford(edges, start, nodes)[goal]
    return op, {"edges": edges, "start": start, "goal": goal}, {"cost": None if best == math.inf else best, "edges": edges,
                                                                "start": start, "goal": goal}


def check_graph(out, exp):
    if exp["cost"] is None:
        return out.get("reachable") is False and not out.get("path") and out.get("cost") is None
    if out.get("reachable") is not True:
        return False
    path = out.get("path") or []
    weights = {}
    for a, b, w in exp["edges"]:
        weights[(a, b)] = min(weights.get((a, b), w), w)
    walk = sum(weights.get(step, math.inf) for step in zip(path, path[1:]))
    return path[:1] == [exp["start"]] and path[-1:] == [exp["goal"]] and walk == exp["cost"] and out.get("cost") == exp["cost"]


def gen_probabilistic(rng, i):
    a, b = rng.randint(1, 5), rng.randint(1, 5)
    s, f = rng.randint(0, 40), rng.randint(0, 40)
    A, B = Fraction(a + s), Fraction(b + f)
    return "beta_update", {"alpha": a, "beta": b, "successes": s, "failures": f}, {
        "alpha": A, "beta": B, "mean": A / (A + B), "variance": A * B / ((A + B) ** 2 * (A + B + 1))}


def gen_causal(rng, i):
    treated = [rng.randint(0, 20) for _ in range(rng.randint(2, 8))]
    control = [rng.randint(0, 20) for _ in range(rng.randint(2, 8))]
    if i % 3 == 0:
        return "treatment_effect", {"design": "observational", "treated": treated, "control": control}, {"abstain": "UNIDENTIFIED"}
    effect = Fraction(sum(treated), len(treated)) - Fraction(sum(control), len(control))
    return "treatment_effect", {"design": "randomized", "treated": treated, "control": control}, {"effect": effect}


def gen_control(rng, i):
    data = {"observed": rng.randint(-10, 10), "target": rng.randint(-10, 10), "kp": rng.randint(0, 5),
            "ki": rng.randint(0, 3), "kd": rng.randint(0, 3), "dt": rng.choice([1, 0.5, 2]),
            "correction_limit": rng.randint(1, 30),
            "state": {"integral": rng.randint(-5, 5), "previous_error": rng.randint(-5, 5)}}
    o, t, dt = Fraction(data["observed"]), Fraction(data["target"]), Fraction(str(data["dt"]))
    err = t - o
    integ = Fraction(data["state"]["integral"]) + err * dt
    raw = data["kp"] * err + data["ki"] * integ + data["kd"] * (err - data["state"]["previous_error"]) / dt
    lim = data["correction_limit"]
    corr = min(lim, max(-lim, raw))
    if corr != raw:                                     # conditional integration: keep the prior integral
        integ = Fraction(data["state"]["integral"])
    return "pid", data, {"correction": corr, "integral": integ, "previous_error": err}


def gen_information(rng, i):
    k = rng.randint(2, 4)
    weights = [rng.randint(1, 5) for _ in range(k)]
    probs = [Fraction(w, sum(weights)) for w in weights]
    scenarios = [{"probability": float(p), "best_value": rng.randint(0, 30)} for p in probs]
    prior, cost = rng.randint(0, 20), rng.randint(0, 10)
    gross = sum(Fraction(s["probability"]) * s["best_value"] for s in scenarios) - prior
    return "value_of_information", {"prior_best_value": prior, "cost": cost, "posterior_scenarios": scenarios}, {
        "gross_value": gross, "net_value": gross - cost, "acquire": gross > cost}


def gen_simulation(rng, i):
    data = {"seed": rng.randint(0, 10**6), "samples": rng.randint(200, 800), "steps": rng.randint(1, 10),
            "step_probability": round(rng.uniform(0, 1), 2)}
    return "simulate", data, data


def check_simulation(out, exp):
    n, s, p = exp["samples"], exp["steps"], exp["step_probability"]
    se = math.sqrt(max(p * (1 - p) * s, 1e-12) / n)
    return (0 <= out.get("minimum", -1) <= out.get("mean", -1) <= out.get("maximum", -1) <= s
            and abs(out["mean"] - s * p) <= 5 * se + 1e-9)


def gen_game(rng, i):
    cols = rng.randint(2, 4)
    payoffs = [[rng.randint(-5, 5) for _ in range(cols)] for _ in range(2)]
    # Row player's maximin for a 2 x n game: the lower envelope of n lines in p is concave, so its maximum
    # is at p = 0, p = 1 or an intersection of two lines. Exact fractions.
    lines = [(Fraction(payoffs[0][j] - payoffs[1][j]), Fraction(payoffs[1][j])) for j in range(cols)]
    cands = {Fraction(0), Fraction(1)}
    for (m1, b1), (m2, b2) in itertools.combinations(lines, 2):
        if m1 != m2:
            p = (b2 - b1) / (m1 - m2)
            if 0 <= p <= 1:
                cands.add(p)
    value = max(min(m * p + b for m, b in lines) for p in cands)
    return "minimax", {"payoffs": payoffs}, {"value": value, "payoffs": payoffs}


def check_game(out, exp):
    """The value matches the oracle and both strategies are distributions that secure it from each side."""
    a, tol = exp["payoffs"], 1e-7
    p, q = out.get("mixed_strategy") or [], out.get("column_strategy") or []
    if not check_close(out, exp, ("value",)) or len(p) != len(a) or len(q) != len(a[0]):
        return False
    if min(p + q) < -tol or abs(sum(p) - 1) > tol or abs(sum(q) - 1) > tol:
        return False
    v = float(exp["value"])
    return (min(sum(p[i] * a[i][j] for i in range(len(a))) for j in range(len(a[0]))) >= v - tol
            and max(sum(a[i][j] * q[j] for j in range(len(a[0]))) for i in range(len(a))) <= v + tol)


def gen_pattern(rng, i):
    obs = [rng.randint(0, 10) for _ in range(rng.randint(3, 12))]
    if rng.random() < 0.6:
        obs[rng.randrange(len(obs))] += rng.randint(20, 60)
    threshold = rng.choice([1.5, 2, 2.5])
    vals = [Fraction(v) for v in obs]
    mean = sum(vals) / len(vals)
    var = sum((v - mean) ** 2 for v in vals) / len(vals)
    flagged = [k for k, v in enumerate(vals) if var and (v - mean) ** 2 >= Fraction(str(threshold)) ** 2 * var]
    return "anomalies", {"observations": obs, "threshold": threshold}, {"anomalies": flagged, "mean": mean,
                                                                          "sd": Fraction(math.sqrt(var))}


def gen_micro(rng, i):
    low = rng.randint(-5, 5)
    high = low + rng.randint(0, 6)
    observed = rng.randint(-10, 12)
    state = "stimulate" if observed < low else "inhibit" if observed > high else "abstain"
    return "setpoint", {"observed": observed, "low": low, "high": high}, {"state": state}


def gen_sequential(rng, i):
    states = [f"s{k}" for k in range(rng.randint(1, 3))]
    transitions, rewards = {}, {}
    for s in states:
        transitions[s], rewards[s] = {}, {}
        for a in ("a", "b")[:rng.randint(1, 2)]:
            w = [rng.randint(0, 3) for _ in states]
            if not sum(w):
                w[0] = 1
            transitions[s][a] = {t: wt / sum(w) for t, wt in zip(states, w) if wt}
            rewards[s][a] = rng.randint(-3, 5)
    horizon = rng.randint(1, 5)

    def value(state, steps):                     # recursion, independent of the solver's loop
        if steps == 0:
            return Fraction(0)
        return max(Fraction(rewards[state][a]) + sum(Fraction(str(p)) * value(t, steps - 1)
                                                     for t, p in transitions[state][a].items())
                   for a in transitions[state])
    def best_actions(state):                    # every action attaining the optimum on the last decision
        v = value(state, horizon)
        return {a for a in transitions[state]
                if Fraction(rewards[state][a]) + sum(Fraction(str(p)) * value(t, horizon - 1)
                                                     for t, p in transitions[state][a].items()) == v}
    return "mdp", {"transitions": transitions, "rewards": rewards, "horizon": horizon}, {
        "values": {s: value(s, horizon) for s in states}, "policy": {s: best_actions(s) for s in states}}


def check_sequential(out, exp):
    got = out.get("values") or {}
    policy = out.get("policy") or {}
    return (set(got) == set(exp["values"]) and all(math.isclose(got[s], float(v), rel_tol=1e-9, abs_tol=1e-9)
                                                   for s, v in exp["values"].items())
            and set(policy) == set(exp["policy"]) and all(policy[s] in exp["policy"][s] for s in policy))


def gen_collective(rng, i):
    n = rng.randint(2, 6)
    obs = [{"observer_id": str(k), "independence_group": str(k), "choice": rng.choice("ab"),
            "weight": round(rng.uniform(0.1, 1), 2)} for k in range(n)]
    scores = {}
    for o in obs:
        scores[o["choice"]] = scores.get(o["choice"], Fraction(0)) + Fraction(str(o["weight"]))
    total = sum(scores.values())
    winner = max(sorted(scores), key=scores.get)
    crossed = n >= 3 and scores[winner] / total >= Fraction(7, 10)
    return "quorum", {"observations": obs}, {"choice": winner if crossed else None, "crossed": crossed, "scores": scores}


FAMILIES = {
    "exact": (gen_exact, check_exact),
    "estimation": (gen_estimation, lambda o, e: check_close(o, e, ("low", "central", "high"))),
    "formal": (gen_formal, check_formal),
    "optimization": (gen_optimization, check_optimization),
    "graph": (gen_graph, check_graph),
    "search": (lambda rng, i: gen_graph(rng, i, "state_search"), check_graph),
    "probabilistic": (gen_probabilistic, lambda o, e: check_close(o, e, ("alpha", "beta", "mean", "variance"))),
    "causal": (gen_causal, lambda o, e: check_close(o, e, ("effect",)) and o.get("identified_conditionally") is True),
    "control": (gen_control, lambda o, e: check_close(o, e, ("correction",))
                and check_close(o.get("state") or {}, e, ("integral", "previous_error"))),
    "information": (gen_information, lambda o, e: check_close(o, e, ("gross_value", "net_value"))
                    and o.get("acquire") is e["acquire"]),
    "simulation": (gen_simulation, check_simulation),
    "game": (gen_game, check_game),
    "pattern": (gen_pattern, lambda o, e: o.get("anomalies") == e["anomalies"] and check_close(o, e, ("mean", "sd"))),
    "micro": (gen_micro, lambda o, e: o.get("state") == e["state"]),
    "sequential": (gen_sequential, check_sequential),
    "collective": (gen_collective, lambda o, e: o.get("quorum_crossed") is e["crossed"] and o.get("choice") == e["choice"]
                   and set(o.get("scores") or {}) == set(e["scores"]) and check_close(o["scores"], e["scores"], e["scores"])),
}


def judge(family, expected, receipt):
    """True when the receipt is the oracle's answer, verified, or the right abstention."""
    if "abstain" in expected:
        return receipt["abstention_state"] == expected["abstain"]
    if family == "collective" and not expected["crossed"]:
        return receipt["abstention_state"] == "NO_QUORUM"
    return (receipt["abstention_state"] == "NONE" and receipt["method"] == f"cognition.{family}"
            and receipt["evaluator_result"].get("verdict") == "STRUCTURALLY_VERIFIED"
            and FAMILIES[family][1](receipt["output"] or {}, expected))


def run(families=None, n=N, seed=SEED, registry=None):
    from .cortex import reason, registry_view
    registry = registry or registry_view()
    reason({"problem_id": "warm", "operation": "calculate", "data": {"expression": "1+1"}}, registry=registry)
    report = {}
    for family in families or FAMILIES:
        rng = random.Random(f"{seed}:{family}")
        rows = []
        for i in range(n):
            op, data, expected = FAMILIES[family][0](rng, i)
            started = time.monotonic()
            receipt = reason({"problem_id": f"bench:{family}:{i}", "operation": op, "data": data}, registry=registry)
            rows.append({"i": i, "correct": judge(family, expected, receipt), "state": receipt["abstention_state"],
                         "verdict": receipt["evaluator_result"].get("verdict"), "latency": time.monotonic() - started})
        lat = sorted(r["latency"] for r in rows)
        report[family] = {"n": n, "correct": sum(r["correct"] for r in rows),
                          "abstentions_expected_and_given": sum(r["correct"] and r["state"] != "NONE" for r in rows),
                          "latency_p50_s": round(lat[len(lat) // 2], 4), "latency_p95_s": round(lat[int(0.95 * (len(lat) - 1))], 4),
                          "declared_limits": LIMITS[family], "failures": [r for r in rows if not r["correct"]]}
    return {"schema": "greg-family-bench/0.1", "seed": seed, "per_family": n, "families": report,
            "all_correct": all(v["correct"] == v["n"] for v in report.values()),
            "claim_limit": "bounded generated domains stated in declared_limits; container CPU; one run"}


if __name__ == "__main__":
    import sys
    result = run()
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "tests" / "evidence" / "greg-family-bench-2026-12-15"
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
    for f, v in result["families"].items():
        print(f"{f:14s} {v['correct']}/{v['n']}  p50 {v['latency_p50_s']}s  p95 {v['latency_p95_s']}s")
    print("all correct:", result["all_correct"])
