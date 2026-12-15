"""Mental models as transformation operators, used as falsifiers (directive section 8; requirement SG-B28).

A mental model is useful to GREG when it changes the problem in a way whose effect on the answer is
known in advance. Each operator below rewrites a bounded request, solves the rewrite through the same
entry point, and checks the relation the operator predicts between the claimed answer and the new one:

- inversion: maximize f is minimize -f, so the optimum must come back with its sign flipped;
- tightening: if an integer optimum is truly optimal, demanding one unit better must be infeasible.
  The feasibility engine is real-valued, so its UNSAT confirms and an integer witness refutes; a
  fractional witness is settled by exhaustive integer search on small boxes, or not judged at all
  (the first version took real-valued SAT as a refutation and wrongly refuted two true optima);
- relabeling: renaming the nodes of a graph cannot change a shortest path's cost or reachability;
- scaling: multiplying one factor of a product estimate by k multiplies every bound by k;
- equivalent rewriting: ((e)*7)/7 has exactly the value of e.

The verdict per operator is CONFIRMED, REFUTED or NOT_APPLICABLE. A refutation says the claimed answer
and the transformed problem disagree; it does not say which is wrong, and it changes no receipt.
"""
from __future__ import annotations

import itertools
import math
from fractions import Fraction

K = 3
MAX_BOX = 100_000


def _num(x):
    return Fraction(str(x)) if isinstance(x, (int, float, str)) else None


def _inversion(req, out, solve):
    if req["operation"] != "optimize" or out.get("solver_status") not in ("OPTIMAL", "INFEASIBLE"):
        return None
    obj = req["data"]["objective"]
    flipped = {"coefficients": {n: -c for n, c in obj["coefficients"].items()},
               "sense": "min" if obj["sense"] == "max" else "max"}
    again = solve({**req, "data": {**req["data"], "objective": flipped}})["output"] or {}
    if out["solver_status"] == "INFEASIBLE":
        return again.get("solver_status") == "INFEASIBLE"
    return again.get("solver_status") == "OPTIMAL" and math.isclose(again["objective_value"], -out["objective_value"], abs_tol=1e-9)


def _tightening(req, out, solve):
    if req["operation"] != "optimize" or out.get("solver_status") != "OPTIMAL":
        return None
    obj, best = req["data"]["objective"], out.get("objective_value")
    if not all(isinstance(c, int) for c in obj["coefficients"].values()) or float(best) != int(best):
        return None                         # the one-unit step is only sound for integer objectives
    better = ({"coefficients": obj["coefficients"], "op": ">=", "rhs": int(best) + 1} if obj["sense"] == "max"
              else {"coefficients": obj["coefficients"], "op": "<=", "rhs": int(best) - 1})
    data = {"variables": req["data"]["variables"], "constraints": [*req["data"]["constraints"], better]}
    again = solve({"problem_id": req["problem_id"] + ":tightened", "operation": "constraints", "data": data})["output"] or {}
    if again.get("solver_status") == "UNSAT":
        return True                         # even the real relaxation cannot do better
    witness = {n: _num(v) for n, v in (again.get("solution") or {}).items()}
    if witness and all(v is not None and v.denominator == 1 for v in witness.values()):
        return False                        # an integer point one unit better: the claimed optimum is not optimal
    # The feasibility engine is real-valued; a fractional witness says nothing about integers. Decide
    # exactly by enumeration when the integer box is small, otherwise decline to judge.
    box = data["variables"]
    if math.prod(hi - lo + 1 for lo, hi in box.values()) > MAX_BOX:
        return None
    names = list(box)
    for values in itertools.product(*(range(lo, hi + 1) for lo, hi in box.values())):
        point = dict(zip(names, values))
        if all((sum(c["coefficients"].get(n, 0) * point[n] for n in names) <= c["rhs"]) if c["op"] == "<="
               else (sum(c["coefficients"].get(n, 0) * point[n] for n in names) >= c["rhs"]) for c in data["constraints"]):
            return False
    return True


def _relabeling(req, out, solve):
    if req["operation"] not in ("shortest_path", "state_search") or "reachable" not in out:
        return None
    d = req["data"]
    nodes = sorted({e[0] for e in d["edges"]} | {e[1] for e in d["edges"]} | {d["start"], d["goal"]})
    name = {n: f"r{len(nodes) - i}" for i, n in enumerate(nodes)}            # a reversed relabeling
    data = {"edges": [[name[a], name[b], w] for a, b, w in d["edges"]], "start": name[d["start"]], "goal": name[d["goal"]]}
    again = solve({**req, "data": data})["output"] or {}
    return again.get("reachable") == out["reachable"] and (out["reachable"] is False or
                                                           math.isclose(again.get("cost"), out.get("cost"), abs_tol=1e-9))


def _scaling(req, out, solve):
    if req["operation"] != "estimate" or not req["data"].get("factors") or any(k not in out for k in ("low", "central", "high")):
        return None
    factors = [dict(f) for f in req["data"]["factors"]]
    for key in ("low", "central", "high"):
        factors[0][key] = factors[0][key] * K
    again = solve({**req, "data": {**req["data"], "factors": factors}})["output"] or {}
    return all(isinstance(again.get(k), (int, float)) and math.isclose(again[k], K * out[k], rel_tol=1e-9, abs_tol=1e-9)
               for k in ("low", "central", "high"))


def _rewriting(req, out, solve):
    if req["operation"] != "calculate" or "exact" not in out:
        return None
    again = solve({**req, "data": {**req["data"], "expression": f"(({req['data']['expression']})*7)/7"}})["output"] or {}
    return _num(again.get("exact")) == _num(out["exact"])


OPERATORS = {"inversion": _inversion, "tightening": _tightening, "relabeling": _relabeling,
             "scaling": _scaling, "equivalent_rewriting": _rewriting}


def falsify(request: dict, receipt: dict, *, registry=None) -> dict:
    """Run every applicable operator against the receipt's claimed answer; read-only."""
    from .cortex import reason, registry_view
    registry = registry or registry_view()
    solve = lambda r: reason({**r, "problem_id": r["problem_id"] + ":t"}, registry=registry)  # noqa: E731
    out = receipt.get("output") or {}
    results = {}
    if receipt.get("abstention_state") == "NONE" and isinstance(out, dict):
        for name, op in OPERATORS.items():
            verdict = op(request, out, solve)
            if verdict is not None:
                results[name] = "CONFIRMED" if verdict else "REFUTED"
    state = "REFUTED" if "REFUTED" in results.values() else "CONFIRMED" if results else "NOT_APPLICABLE"
    return {"state": state, "operators": results, "receipt_id": receipt.get("receipt_id"),
            "note": "a refutation shows disagreement between the claim and a transformed problem; it edits no receipt",
            "authority_created": False}
