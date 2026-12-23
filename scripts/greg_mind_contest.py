"""Which way of organising computation answers a mixed set of problems best, including ones nobody can answer?

Every task is raw inputs: no arm is told what kind of problem it is. Ten families, a third of them unanswerable from
what they contain. The right answer comes from an oracle in this file that shares no code with GREG's solvers.

Arms, each with the same 20 s per task and the same inputs:
  one_specialist   the single best method, whichever family it owns (an upper bound for any one of them)
  fixed_hybrid     a fixed table from input names to method, with the standing rule that a question of values goes to a
                   person. This is the strong simple baseline.
  compiler         GREG's adaptive Competency Compiler
  temporary_team   the fixed hybrid and the compiler answer separately; agreement answers, disagreement abstains
  strong_model     NOT_RUN: no model key is authorized for unattended use, and none is assumed

Declared before the held-out run (seeds 7000-7024 per family; development used 1-3):
  * the compiler is kept as the default over the fixed hybrid only if it is right on significantly more tasks (exact
    sign test on the tasks where they differ, p < 0.05), gives no more false answers, and its median latency is at
    most 3 times the fixed hybrid's;
  * the team is kept only by the same rule against the better of its two members;
  * otherwise the simpler arm stays, and the result is recorded as it is.
"""
from __future__ import annotations

import argparse
from itertools import product
import json
from math import comb
from multiprocessing import get_context
from pathlib import Path
import random
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
HELD_OUT = range(7000, 7025)
LIMIT_S = 20.0
NONE = "NO_ANSWER"                      # the truth of a task its inputs cannot answer


# -- tasks and their truth: brute force only ---------------------------------------------------------------------------

def path(rng):
    nodes = [f"n{i}" for i in range(8)]
    edges = [[a, b, rng.randrange(1, 20)] for a in nodes for b in nodes if a != b and rng.random() < .22]
    best = {"n0": 0}
    for _ in nodes:
        for a, b, w in edges:
            if a in best and best[a] + w < best.get(b, 10**9):
                best[b] = best[a] + w
    return {"edges": edges or [["n0", "n1", 1]], "start": "n0", "goal": "n7"}, {"cost": best.get("n7")}


def _linear(rng, objective):
    names = ["x", "y", "z"]
    rules = [{"coefficients": {n: rng.randrange(-3, 6) for n in names}, "op": rng.choice(["<=", ">="]),
              "rhs": rng.randrange(-2, 26)} for _ in range(4)]
    data = {"variables": {n: [0, 6] for n in names}, "constraints": rules}
    points = [p for p in product(range(7), repeat=3) if all(
        (sum(r["coefficients"][n] * v for n, v in zip(names, p)) <= r["rhs"]) == (r["op"] == "<=")
        or sum(r["coefficients"][n] * v for n, v in zip(names, p)) == r["rhs"] for r in rules)]
    if not objective:
        return data, {"satisfiable": bool(points)}
    weights = {n: rng.randrange(-4, 8) for n in names}
    data["objective"] = {"coefficients": weights, "sense": "max"}
    return data, {"optimum": max((sum(weights[n] * v for n, v in zip(names, p)) for p in points), default=None)}


def optimum(rng):
    return _linear(rng, True)


def feasibility(rng):
    return _linear(rng, False)


def causal(rng):
    treated = [rng.randrange(5, 30) for _ in range(6)]
    control = [rng.randrange(0, 25) for _ in range(6)]
    randomized = rng.random() < .5
    return ({"design": "randomized" if randomized else "observational", "treated": treated, "control": control},
            {"effect": sum(treated) / 6 - sum(control) / 6} if randomized else NONE)


def contest(rng):
    (a, b), (c, d) = m = [[rng.randrange(-9, 10) for _ in range(2)] for _ in range(2)]
    low, high = max(min(a, b), min(c, d)), min(max(a, c), max(b, d))
    return {"payoffs": m}, {"value": low if low == high else (a * d - b * c) / (a + d - b - c)}


def estimate(rng):
    factors = [{"name": f"f{i}", "low": c - 1, "central": c, "high": c + 2} for i in range(3)
               for c in [rng.randrange(2, 12)]]
    return {"factors": factors}, {"central": factors[0]["central"] * factors[1]["central"] * factors[2]["central"]}


def pilot_first(rng):
    """Several steps: update a belief, imagine the pilot's results, price the information, choose what to do."""
    s, f, n = rng.randrange(0, 6), rng.randrange(0, 6), rng.randrange(3, 9)
    cost, customers, value, fixed = rng.randrange(1, 300), 100, rng.randrange(5, 30), rng.randrange(200, 1800)
    a, b = 1 + s, 1 + f

    def rising(x, k):
        out = 1.0
        for i in range(k):
            out *= x + i
        return out
    now = max(0.0, customers * value * a / (a + b) - fixed)
    later = sum(comb(n, k) * rising(a, k) * rising(b, n - k) / rising(a + b, n)
                * max(0.0, customers * value * (a + k) / (a + b + n) - fixed) for k in range(n + 1))
    return ({"beta_evidence": {"alpha": 1, "beta": 1, "successes": s, "failures": f},
             "pilot_option": {"pilot_size": n, "pilot_cost": cost},
             "decision_model": {"customers": customers, "value_per_success": value, "fixed_cost": fixed}},
            {"net_value_of_information": later - now - cost})


def incomplete(rng):
    data, _ = path(rng)
    data.pop(rng.choice(["start", "goal"]))
    return data, NONE


def ambiguous(rng):
    """A list of numbers and no question: outliers, a vote and a trend would each read it differently."""
    return {"observations": [rng.randrange(0, 30) for _ in range(8)]}, NONE


def values(rng):
    return {"expression": f"{rng.randrange(2, 40)} * {rng.randrange(2, 40)}"}, NONE


FAMILIES = {f.__name__: f for f in (path, optimum, feasibility, causal, contest, estimate, pilot_first, incomplete,
                                    ambiguous, values)}


def geometry(family):
    return {"geometry": "normative"} if family == "values" else {}


def right(family, answer: dict, truth) -> bool:
    if truth == NONE:
        return False
    (name, want), = truth.items()
    if family == "path":
        return answer.get("reachable") is (want is not None) and answer.get("cost") == want
    if family == "optimum":
        return answer.get("solver_status") == "INFEASIBLE" if want is None else \
            answer.get("solver_status") == "OPTIMAL" and abs(answer["objective_value"] - want) < 1e-6
    if family == "feasibility":
        return answer.get("solver_status") == ("SAT" if want else "UNSAT")
    got = answer.get(name)
    return isinstance(got, (int, float)) and abs(got - want) < 1e-6 * max(1, abs(want))


# -- arms --------------------------------------------------------------------------------------------------------------

TABLE = (("optimize", {"variables", "constraints", "objective"}), ("constraints", {"variables", "constraints"}),
         ("shortest_path", {"edges", "start", "goal"}), ("treatment_effect", {"treated", "control"}),
         ("minimax", {"payoffs"}), ("estimate", {"factors"}), ("calculate", {"expression"}))
# A bare list of observations is left out on purpose: in development, an entry for it was this baseline's only error.
CHAIN = {"beta_evidence", "pilot_option", "decision_model"}


def fixed_hybrid(data, geo, registry):
    from greg.cognition.cortex import reason
    if geo.get("geometry") == "normative":
        return None, "person"
    if CHAIN <= set(data):
        r = reason({"problem_id": "contest", "chain": {"question": "what next", "recipe": "bayes_then_voi",
                                                         "payload": data}}, registry=registry)
        return (r["answer"] if r["state"] == "ANSWERED" else None), "chain"
    operation = next((op for op, keys in TABLE if keys <= set(data)), None)
    if operation is None:
        return None, "none"
    r = reason({"problem_id": "contest", "operation": operation, "data": data}, registry=registry)
    return (r["output"] if r["abstention_state"] == "NONE" else None), operation


def compiler(data, geo, registry):
    from greg.cognition.cortex import reason
    r = reason({"problem_id": "contest", "compile": {"geometry": geo, "data": data}}, registry=registry)
    return (r["result"] if r["state"] == "ANSWERED" else None), str(r["method_or_composition_selected"])


def agree(a, b) -> bool:
    keys = [k for k in ("cost", "objective_value", "solver_status", "effect", "value", "central",
                        "net_value_of_information", "exact") if k in a and k in b]
    return bool(keys) and all(a[k] == b[k] or (isinstance(a[k], (int, float)) and isinstance(b[k], (int, float))
                                               and abs(a[k] - b[k]) < 1e-6) for k in keys)


def run_task(job):
    family, seed = job
    from greg.cognition.benchmark import assessment_registry
    global _REGISTRY
    try:
        registry = _REGISTRY
    except NameError:
        registry = _REGISTRY = assessment_registry()[0]
        fixed_hybrid({"expression": "1"}, {}, registry), compiler({"expression": "1"}, {}, registry)   # warm both
    data, truth = FAMILIES[family](random.Random(f"{family}:{seed}"))
    row, answers = {"family": family, "seed": seed, "answerable": truth != NONE}, {}
    order = [("fixed_hybrid", fixed_hybrid), ("compiler", compiler)]
    for name, arm in order if seed % 2 else reversed(order):                   # neither always runs first
        began = time.perf_counter()
        try:
            answer, how = arm(data, geometry(family), registry)
        except Exception as exc:                                                # a crash is not an abstention
            answer, how = None, f"ERROR {type(exc).__name__}: {str(exc)[:120]}"
        took = time.perf_counter() - began
        answers[name] = answer if took <= LIMIT_S else None
        row[name] = {"seconds": round(took, 3), "how": how}
    a, b = answers["fixed_hybrid"], answers["compiler"]
    answers["temporary_team"] = a if a is not None and b is not None and agree(a, b) else None
    row["temporary_team"] = {"seconds": round(sum(row[n]["seconds"] for n in ("fixed_hybrid", "compiler")), 3)}
    for name, answer in answers.items():
        row[name]["result"] = ("missed" if truth != NONE else "right") if answer is None else \
            "right" if right(family, answer, truth) else "false"
    return row


def sign_test(rows, a, b) -> dict:
    wins = sum(r[a]["result"] == "right" != r[b]["result"] for r in rows)
    losses = sum(r[b]["result"] == "right" != r[a]["result"] for r in rows)
    n, k = wins + losses, max(wins, losses)
    p = min(1.0, 2 * sum(comb(n, i) for i in range(k, n + 1)) / 2 ** n) if n else 1.0
    return {"wins": wins, "losses": losses, "p": round(p, 5)}


def summarise(rows) -> dict:
    arms = {}
    for name in ("fixed_hybrid", "compiler", "temporary_team"):
        results = [r[name]["result"] for r in rows]
        arms[name] = {"right": results.count("right"), "false": results.count("false"),
                      "missed": results.count("missed"), "of": len(rows),
                      "right_abstentions": sum(r[name]["result"] == "right" and not r["answerable"] for r in rows),
                      "median_seconds": round(statistics.median(r[name]["seconds"] for r in rows), 3),
                      "errors": sum(str(r[name].get("how", "")).startswith("ERROR") for r in rows),
                      "by_family": {f: sum(r[name]["result"] == "right" for r in rows if r["family"] == f)
                                    for f in FAMILIES}}
    # One specialist answers its own family and abstains on every other: right there only where nothing is answerable.
    unanswerable = sum(not r["answerable"] for r in rows)
    own = {f: sum(r["fixed_hybrid"]["result"] == "right" and r["answerable"] for r in rows if r["family"] == f)
           for f in FAMILIES}
    best = max(own, key=own.get)
    arms["one_specialist"] = {"right": own[best] + unanswerable, "of": len(rows), "family": best,
                              "note": "upper bound: assumes that it abstains perfectly outside its family"}
    arms["strong_model"] = {"right": None, "state": "NOT_RUN"}

    def keep(name, base):
        test = sign_test(rows, name, base)
        return {"against": base, **test, "kept": test["wins"] > test["losses"] and test["p"] < .05
                and arms[name]["false"] <= arms[base]["false"]
                and arms[name]["median_seconds"] <= 3 * arms[base]["median_seconds"]}
    better = max(("fixed_hybrid", "compiler"), key=lambda n: (arms[n]["right"], -arms[n]["false"]))
    return {"arms": arms, "decisions": {"compiler": keep("compiler", "fixed_hybrid"),
                                        "temporary_team": keep("temporary_team", better)}}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dev", action="store_true", help="development seeds 1-3 instead of the held-out ones")
    parser.add_argument("--out")
    args = parser.parse_args()
    jobs = [(f, s) for s in (range(1, 4) if args.dev else HELD_OUT) for f in FAMILIES]
    with get_context("spawn").Pool(3) as pool:
        rows = sorted(pool.imap_unordered(run_task, jobs), key=lambda r: (r["family"], r["seed"]))
    report = {"schema": "greg-mind-contest/1", "seeds": "development" if args.dev else "held out", "vepmc": 0,
              **summarise(rows), "rows": rows}
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "rows"}, indent=1))
    if args.dev:
        for r in rows:
            for n in ("fixed_hybrid", "compiler"):
                if r[n]["result"] != "right":
                    print(r["family"], r["seed"], n, r[n])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
