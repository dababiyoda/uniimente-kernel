"""One recorded, consequence-inert trace that exercises the Mind's mental models and Layer 5 loop on a real question.

The question is GREG's own: how to relieve the Canonical CI bottleneck. Missions signed with a TEST FOUNDER KEY (not
Alfonso) run through the canonical ``Body`` on a temporary home; every request is ``cognition.solve`` or
``cognition.compose`` on ``cognition:*``, read-only and $0. The inputs are read from this checkout (workflows, test
files, the ``greg.cognition`` import graph) and from ``ci-dev-summary.json``, a small summary of measured CI job
durations. Numbers nobody measured are labelled SYNTHETIC or ASSUMED in the request that uses them.

``geometry.consequence_class`` describes the decision an answer would inform, never the solve, which is read-only.

``exercised(trace)`` derives, from the retained receipts alone, which coverage items did their work, and where:

* an operator that computes: its analysis is on the receipt, its digest matches, and the number recomputed here by
  another route agrees (``INDEPENDENT``; nothing there calls the compiler);
* an operator that adds a requirement or dissent: its own text is on the receipt;
* an operator that changes the candidate set: a method it prefers was selected *because* it preferred it.

Exercising is not evidence of benefit: no baseline runs here and nobody acted on an answer.

    python scripts/greg_mind_exercise_trace.py                       # run and write trace.json
    python scripts/greg_mind_exercise_trace.py --check               # verify the committed trace
    python scripts/greg_mind_exercise_trace.py --summarise EXTRACT   # rebuild ci-dev-summary.json (development only)
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
from fractions import Fraction
import gzip
import hashlib
import itertools
import json
import math
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import greg_whole_machine_trace as T  # noqa: E402

OUT = ROOT / "docs" / "evidence" / "greg-mind-exercise" / "2026-12-23"
SUMMARY = OUT / "ci-dev-summary.json"
SCHEMA = "greg-mind-exercise-trace/1"
OUTCOMES = ("success", "failure", "cancelled")
MAIN, VIEWS, POLICY = "m:ci-relief", "m:ci-relief-first-pass", "m:ci-relief-policy"
SPLIT_OVERHEAD_MINUTES = 3        # ASSUMED: checkout and installs of one more runner; not measured
SPLITS = {"as_is": (), "halve_1": ("1",), "halve_10_10b": ("10", "10b"), "halve_all_three": ("1", "10", "10b")}
# Withheld methods a preference operator needs; each is attached by a signed CAPABILITY_ATTACH (test key).
ATTACH = tuple(f"cognition.{f}" for f in ("flow_maxflow", "probabilistic", "information", "decision_preposterior",
                                          "game", "mech_vcg", "control"))
AREAS = {"cortex": "test_cortex", "greg-cognition": "test_greg_co", "greg-missions": "test_greg_m",
         "greg-other": "test_greg_", "other": "test_"}      # first matching prefix wins


# ------------------------------------------------------------------ data
def summarise(extract: Path) -> dict:
    """Per-job summary of the first-party DEVELOPMENT extract. Any file not named as development is refused."""
    if extract.name != "ci_jobs_dev.json.gz":
        raise SystemExit(f"refused: {extract.name} is not the development extract")
    raw = extract.read_bytes()
    data = json.loads(gzip.decompress(raw))

    def minutes(job):
        a, b = (datetime.fromisoformat(job[k].replace("Z", "+00:00")) for k in ("started_at", "completed_at"))
        return (b - a).total_seconds() / 60
    done, outcome, joint, walls = defaultdict(list), defaultdict(Counter), Counter(), {k: [] for k in SPLITS}
    longest = Counter()
    for run in data["runs"]:
        jobs = {j["name"].split(" ")[0]: j for j in run["jobs"]}
        for key, job in jobs.items():
            outcome[key][job["conclusion"]] += 1
            if job["conclusion"] == "success":
                done[key].append(minutes(job))
        if {"1", "9"} <= set(jobs):
            joint[f"{jobs['1']['conclusion']}|{jobs['9']['conclusion']}"] += 1
        if {"1", "9", "10", "10b"} <= set(jobs) and all(j["conclusion"] == "success" for j in jobs.values()):
            longest[max(jobs, key=lambda k: minutes(jobs[k]))] += 1
            for name, split in SPLITS.items():
                walls[name].append(max(minutes(j) / 2 + SPLIT_OVERHEAD_MINUTES if k in split else minutes(j)
                                       for k, j in jobs.items()))
    n = len(walls["as_is"])

    def quarters(v):
        v = sorted(v)
        return [round(statistics.fmean(v[i * n // 4:(i + 1) * n // 4]), 2) for i in range(4)]
    return {"schema": "ci-dev-summary/1", "source": {
                "file": extract.name, "sha256": hashlib.sha256(raw).hexdigest(), "window": data["window"],
                "terms": data["terms"], "runs": len(data["runs"]), "split": "development"},
            "jobs": {k: {**{c: outcome[k][c] for c in OUTCOMES},
                         "median_minutes": round(statistics.median(done[k]), 2),
                         "mean_minutes": round(statistics.fmean(done[k]), 2), "max_minutes": round(max(done[k]), 2)}
                     for k in sorted(outcome)},
            "job_1_by_job_9": dict(sorted(joint.items())),
            "current_layout": {"runs": n, "longest_job": dict(sorted(longest.items())),
                               "split_overhead_minutes_assumed": SPLIT_OVERHEAD_MINUTES,
                               "mean_wall_minutes": {k: round(statistics.fmean(v), 2) for k, v in walls.items()},
                               "wall_quarter_means": {k: quarters(v) for k, v in walls.items()}}}


def test_areas() -> dict:
    """Unit and integration test lines per area, and the line count of every test file."""
    lines = {p.relative_to(ROOT).as_posix(): len(p.read_text().splitlines())
             for d in ("unit", "integration") for p in sorted((ROOT / "tests" / d).glob("test_*.py"))}
    areas = Counter()
    for path, n in lines.items():
        areas[next(a for a, prefix in AREAS.items() if Path(path).name.startswith(prefix))] += n
    return {"areas": dict(areas), "files": lines}


# ------------------------------------------------------------------ the requests
def requests(ci: dict, repo: dict, graph: dict, costs: list) -> dict:
    """name -> (expected state, geometry, data, models, assumptions). Each asks one part of the question."""
    jobs, layout = ci["jobs"], ci["current_layout"]
    med, current = {k: v["median_minutes"] for k, v in jobs.items()}, [k for k in jobs if k != "1b"]
    wall, quarter = layout["mean_wall_minutes"], layout["wall_quarter_means"]
    saved = {k: round(wall["as_is"] - v, 2) for k, v in wall.items() if k != "as_is"}
    network = {"edges": [[a, b, 1] for a, b in graph["edges"]], "source": "cortex", "sink": "contracts"}
    imports = {m: sorted(b for a, b in graph["edges"] if a == m) for m in graph["modules"]}
    # job 1's suite over three runners, one unit per 1,000 test lines
    load = {a.replace("-", "_"): max(1, round(n / 1000)) for a, n in repo["areas"].items()}
    shard = {"variables": {**{f"{a}__{s}": [0, 1] for a in load for s in range(3)}, "longest": [0, sum(load.values())]},
             "constraints": [{"coefficients": {f"{a}__{s}": 1 for s in range(3)}, "op": "==", "rhs": 1} for a in load]
             + [{"coefficients": {"longest": 1, **{f"{a}__{s}": -n for a, n in load.items()}}, "op": ">=", "rhs": 0}
                for s in range(3)], "objective": {"coefficients": {"longest": 1}, "sense": "min"}}
    rate = {k: jobs[k]["success"] / sum(jobs[k][c] for c in OUTCOMES) for k in current}
    joint = ci["job_1_by_job_9"]
    ran = {o: sum(n for k, n in joint.items() if k.startswith(o)) for o in OUTCOMES}
    beta = {"alpha": round(10 * rate["9"], 2), "beta": round(10 * (1 - rate["9"]), 2),
            "successes": jobs["1b"]["success"], "failures": jobs["1b"]["failure"]}
    price = [{"name": n, "low": lo, "central": mid, "high": hi} for n, lo, mid, hi in (
        ("minutes_per_run", 300, 480, 600), ("runs_per_month", 200, 330, 500), ("usd_per_minute", .005, .01, .03))]
    slots = {"job_slots": len(current), "runner_minutes_per_day": round(sum(med[k] for k in current), 2)}
    synthetic = "SYNTHETIC payoffs, chosen for this exercise; not measured"
    inert = {"consequence_class": "read_only"}
    internal = {"consequence_class": "internal_write", "reversibility": "reversible"}
    return {
        "import-cut": ("ANSWERED", {"geometry": "optimization", "graph_structure": True, **inert}, network,
                       {"control_point_analysis": network, "dependency_analysis": {"depends_on": imports}},
                       ["the imports that bind cortex to contracts bound change-based test selection",
                        "only top-level imports count"]),
        "shard-suite": ("ANSWERED", {"geometry": "optimization", "objective_type": "multi", "multi_actor": True,
                                     "evidence_requirement": "high", **internal}, shard, {
            "first_principles": {"claim": "splitting job 1 shortens a CI run",
                                 "premises": ["job 1 is the longest job of most runs", "time grows with test lines"],
                                 "analogies": ["job 10 was split into 10 and 10b"]},
            "constraint_analysis": {"capacities": {"job_slots": 20, "runner_minutes_per_day": 20 * 1440},
                                    "per_unit": slots},
            "marginal_analysis": {"levels": [{"quantity": q, "benefit": round(med["1"] - med["1"] / (q + 1), 2),
                                              "cost": 12 * q} for q in range(6)]},
            "power_law_reasoning": {"samples": sorted(repo["files"].values(), reverse=True)[:200]},
            "portfolio_concentration": {"weights": {f"job_{k}": med[k] for k in current}, "k": 3}},
                        ["ASSUMED: minutes follow test lines (1 unit = 1,000 lines); 20 concurrent job slots; one more "
                         "shard costs 12 minutes of upkeep", "tail index over the 200 longest test files",
                         "the second objective, runner minutes, is not in the model"]),
        "split-claim": ("ANSWERED", {"geometry": "constraint_feasibility", **internal}, {"claim": {
            "variables": {"wall": [0, 400]}, "property": {"coefficients": {"wall": 1}, "op": ">=", "rhs": 90},
            "constraints": [{"coefficients": {"wall": 1}, "op": ">=", "rhs": math.ceil(v)}
                            for v in (med["1"] / 2 + SPLIT_OVERHEAD_MINUTES, med["10b"])]}}, {
            "counterfactuals": {"interventions": {k: {"outcome": -wall[k], "counterfactual": -wall["as_is"]}
                                                  for k in saved}},
            "expected_value": {"options": {k: [[0.25, -m] for m in quarter[k]] for k in SPLITS}},
            "opportunity_cost": {"options": saved, "chosen": "halve_1"},
            "steelmanning": {"position": "split job 1 first",
                             "opposing_case": "job 10b is nearly as long: splitting job 1 alone moves the bottleneck"}},
                        [f"ASSUMED: a job splits into equal halves, each {SPLIT_OVERHEAD_MINUTES} minutes longer",
                         "the claim: with job 1 halved, a median run still takes at least 90 minutes"]),
        "paid-runners": ("WORLD_UNVERIFIED", {
            "geometry": "estimate", "consequence_class": "financial", "deterministic_or_stochastic": "stochastic",
            "uncertainty_structure": "interval", "reversibility": "reversible"}, {"factors": price}, {
            "fermi_decomposition": {"factors": price},
            "asymmetry_analysis": {"options": {"stay_free": [[1, 0]], "paid_trial": [[0.6, 400], [0.4, -300]],
                                               "annual_contract": [[0.7, 4000], [0.3, -6000]]}, "ruin_bound": 1000}},
                         ["SYNTHETIC: the price per runner minute is a placeholder, not a quote", synthetic]),
        "demand-model": ("ANSWERED", {"geometry": "estimate", **internal}, {"estimation_model": {
            "target": {"name": "runner_hours_per_day", "unit": "h"}, "expression": ["*", "runs", "hours_per_run"],
            "variables": [{"name": "runs", "unit": "1", "low": 5, "high": 25},
                          {"name": "hours_per_run", "unit": "h", "low": 5, "high": 10}],
            "dependencies": [], "reference_class": None, "seed": 1}}, {}, ["ASSUMED: both ranges, by eye"]),
        "release-check": ("WORLD_UNVERIFIED", {
            "geometry": "constraint_feasibility", "consequence_class": "irreversible",
            "reversibility": "irreversible"}, {"variables": {"tag_public": [0, 10], "check_ends": [0, 300]},
                                               "formalization_complete": True, "constraints": [
            {"coefficients": {"check_ends": 1, "tag_public": -1}, "op": ">=", "rhs": 1}]}, {},
                          ["may the release-exclusion check leave job 1? A published tag cannot be recalled",
                           "the workflow starts on the pushed tag, so the check ends after the tag is public",
                           "formalization_complete covers only this ordering question"]),
        "verifier-rate": ("ANSWERED", {"geometry": "prediction", "data_volume": beta["successes"], **inert}, beta, {
            "bayesian_updating": {"prior": {o: n / sum(ran.values()) for o, n in ran.items()},
                                  "likelihoods": [{o: joint.get(f"{o}|failure", 0) / ran[o] for o in ran}]},
            "weakest_link_reasoning": {"chain": {f"job_{k}": rate[k] for k in current}}},
                          ["reference class: job 9, the same verifier renamed, weighted as 10 runs (ASSUMED)",
                           "the discrete update asks what job 1 did, given that job 9 failed (measured joint counts)"]),
        "pilot-split": ("ANSWERED", {"uncertainty_structure": "beta", "decision_type": "act_or_test", **inert}, {
            "beta_evidence": {"alpha": 1, "beta": 1, "successes": 3, "failures": 3},
            "pilot_option": {"pilot_size": 10, "pilot_cost": 60},
            "decision_model": {"customers": 300, "value_per_success": 8, "fixed_cost": 1200}}, {
            "optionality": {"probabilities": {"grows": 0.7, "levels_off": 0.3}, "delay_cost": 50, "actions": {
                "build_shards_now": {"grows": 900, "levels_off": -300}, "leave_it": {"grows": 0, "levels_off": 0}}},
            "backcasting": {"goal": "under_60_minutes", "requires": {
                "under_60_minutes": ["split_1", "split_10", "split_10b"], "split_1": ["time_tests"],
                "split_10": ["time_gates"], "split_10b": ["time_gates"], "time_tests": [], "time_gates": [],
                "buy_runners": []}, "durations": {"time_tests": 1, "time_gates": 1, "split_1": 3, "split_10": 2,
                                                  "split_10b": 2, "under_60_minutes": 1}}},
                        [synthetic, "SYNTHETIC: six earlier splits, three of which helped", "units: minutes saved"]),
        "gate-inspection": ("ANSWERED", {"multi_actor": True, "adversarial_pressure": 0.5, **inert},
                            {"payoffs": [[3, -1], [-2, 2]]}, {},
                            [synthetic, "worst case: a defect lands in whichever half of the gates a run skips"]),
        "slot-allocation": ("ANSWERED", {"multi_actor": True, "objective_type": "welfare", **inert}, {
            "units": 2, "value_model": "private", "bidders": [{"values": [v]} for v in (9, 7, 5, 2)]}, {
            "regenerative_impact_analysis": {"plans": {
                "first_come": {"founder": 1, "contributors": 0, "agents": 1},
                "priority_slots": {"founder": 3, "contributors": -1, "agents": 2}}}},
                            ["SYNTHETIC urgencies of four branches that want one of two free CI slots", synthetic]),
        "duration-control": ("ANSWERED", {"static_or_dynamic": "dynamic", **inert}, {
            "observed": round(60 - med["1"], 2), "target": 0, "correction_limit": 60, "kp": 0.5}, {
            "systems_thinking": {"links": [
                ["test_lines", "run_minutes", 0.8], ["run_minutes", "changes_per_run", 0.5],
                ["changes_per_run", "failed_runs", 0.6], ["failed_runs", "test_lines", 0.4],
                ["run_minutes", "gate_splits", 0.5], ["gate_splits", "run_minutes", -0.7]]}},
                             ["the answer: minutes to move out of job 1 this round, towards 60",
                              "ASSUMED gain and link strengths"]),
        "area-to-job": ("ANSWERED", {"geometry": "optimization", "subgeometry": "assignment", **inert},
                        {"costs": costs}, {}, [f"SYNTHETIC: {T.TEST_LINES_PER_CI_MINUTE} test lines per CI minute",
                         "no attached method assigns one to one: Capability Genesis must form one"]),
    }


def params(name: str, req) -> dict:
    _, geometry, data, models, assumptions = req
    out = T.compile_params(f"ci-relief:{name}", geometry, data, assumptions)
    if models:
        out["compile"]["models"] = models
    return out


def mission(mission_id: str, steps: list, expression: str, capability: str, priority: int) -> dict:
    """``steps``: (check id, params, predicate field, expected value)."""
    checks, strategies = [], []
    for name, body, field, value in steps:
        step = {"capability": capability, "target": f"cognition:{name}", "params": body}
        checks.append({"check_id": name, "description": f"{name}: {field} is {value}", "sensor": step,
                       "predicate": {"op": "equals", "field": field, "value": value}})
        strategies.append({"action_id": f"solve-{name}", **step, "advances": [name], "rationale": f"answer {name}"})
    return {"mission_id": mission_id, "founder_expression": f"TEST FOUNDER KEY, not Alfonso: {expression}",
            "intended_effect": "recorded, consequence-inert answers; nothing is changed", "priority": priority,
            "closure": {"kind": "bounded"}, "success_checks": checks, "strategies": strategies,
            "light_cone": {"capabilities": [capability], "targets": ["cognition:*"],
                           "max_consequence_class": "read_only", "budget_usd": 0.0, "horizon": T.horizon()}}


def missions(reqs: dict) -> list[dict]:
    out = [mission(MAIN, [(n, params(n, r), "state", r[0]) for n, r in reqs.items()],
                   "how can GREG relieve its Canonical CI bottleneck?", "cognition.solve", 60)]
    if "verifier-rate" in reqs:
        data = reqs["verifier-rate"][2]
        views = [{"problem_id": "ci-relief:first-pass", "operation": "beta_update", "data": d, "assumptions": [why]}
                 for d, why in ((data, "prior from job 9"), ({**data, "alpha": 1, "beta": 1}, "flat prior"))]
        out.append(mission(VIEWS, [("two-views", {"requests": views}, "metaconsensus.state", "CONFLICT")],
                           "two independent views of the verifier's success rate", "cognition.compose", 50))
        policy = T.compile_params("ci-relief:policy", {"geometry": "normative", "consequence_class": "internal_write"},
                                  {"question": "May the mutation gates stop blocking a merge, to shorten runs?"}, [])
        policy["compile"]["human"] = {"competence_domain": "CI policy", "roles": ["founder"]}
        out.append(mission(POLICY, [("policy", policy, "state", "HUMAN_JUDGMENT_RECORDED")],
                           "decide whether mutation gates may stop blocking", "cognition.solve", 40))
    return out


# ------------------------------------------------------------------ independent recomputation
def _nx(edges, weighted=False):
    import networkx as nx
    g = nx.DiGraph()
    for u, v, *w in edges:
        g.add_edge(u, v, **({"capacity": w[0]} if weighted else {}))
    return nx, g


def _pareto_mle(x: list, k: int) -> float:
    from scipy.optimize import minimize_scalar
    top = sorted(x, reverse=True)[:k + 1]
    ratios = [v / top[k] for v in top[:k]]
    return minimize_scalar(lambda a: (a + 1) * sum(map(math.log, ratios)) - k * math.log(a), bounds=(1e-6, 1e3),
                           method="bounded", options={"xatol": 1e-10}).x


def _units(d):
    from scipy.optimize import linprog
    names = sorted(d["capacities"])
    return -linprog([-1], A_ub=[[d["per_unit"][r]] for r in names], b_ub=[d["capacities"][r] for r in names]).fun


def _control(d):
    nx, g = _nx(d["edges"], weighted=True)
    return {"max_flow": nx.maximum_flow_value(g, d["source"], d["sink"])}


def _dependents(d):
    nx, g = _nx([(m, p) for m, ps in d["depends_on"].items() for p in ps])
    g.add_nodes_from(d["depends_on"])
    return {"transitive_dependents": {m: len(nx.ancestors(g, m)) for m in g},
            "acyclic": nx.is_directed_acyclic_graph(g)}


def _backcast(d):
    nx, g = _nx([(p, n) for n, ps in d["requires"].items() for p in ps])
    need = nx.ancestors(g, d["goal"]) | {d["goal"]}
    chains = [sum(d["durations"].get(n, 0) for n in path) for s in need if not g.in_degree(s)
              for path in nx.all_simple_paths(g, s, d["goal"])]
    return {"critical_path_length": max(chains), "work": sum(d["durations"].get(n, 0) for n in need)}


def _loops(d):
    nx, g = _nx(d["links"])
    gain = {(u, v): w for u, v, w in d["links"]}
    signs = [math.prod(gain[e] for e in zip(c, c[1:] + c[:1])) for c in nx.simple_cycles(g)]
    return {"reinforcing": sum(s > 0 for s in signs), "balancing": sum(s < 0 for s in signs)}


def _wait(d):
    p, acts = d["probabilities"], d["actions"]
    policies = [sum(p[s] * acts[a][s] for s, a in zip(p, choice)) for choice in itertools.product(acts, repeat=len(p))]
    now = max(sum(p[s] * acts[a][s] for s in p) for a in acts)
    return {"commit_now_value": now, "option_value": max(0.0, max(policies) - d["delay_cost"] - now)}


def _ev(options):
    return {k: float(sum(Fraction(p) * Fraction(x) for p, x in rows)) for k, rows in options.items()}


def _posterior(d):
    joint = {h: Fraction(p) * math.prod(Fraction(row[h]) for row in d["likelihoods"]) for h, p in d["prior"].items()}
    return {h: float(v / sum(joint.values())) for h, v in joint.items()}


INDEPENDENT = {     # operator -> its analysis's numbers, recomputed from the declared inputs without the compiler
    "bayesian_updating": lambda d: {"posterior": _posterior(d)},
    "fermi_decomposition": lambda d: {"range": {k: math.prod(f[k] for f in d["factors"])
                                                for k in ("low", "central", "high")}},
    "expected_value": lambda d: {"expected_value": _ev(d["options"])},
    "opportunity_cost": lambda d: {"opportunity_cost": max(v for k, v in d["options"].items() if k != d["chosen"])},
    "optionality": _wait,
    "counterfactuals": lambda d: {"effect": {k: v["outcome"] - v["counterfactual"]
                                             for k, v in d["interventions"].items()}},
    "constraint_analysis": lambda d: {"max_units": _units(d)},
    "systems_thinking": _loops, "control_point_analysis": _control, "dependency_analysis": _dependents,
    "backcasting": _backcast,
    "weakest_link_reasoning": lambda d: {"chain_strength": sorted(d["chain"].values())[0],
                                         "series_reliability": math.exp(sum(map(math.log, d["chain"].values())))},
    "marginal_analysis": lambda d: {"max_net_quantity": max(
        d["levels"], key=lambda r: (r["benefit"] - r["cost"], -r["quantity"]))["quantity"]},
    "power_law_reasoning": lambda d: {"tail_index": _pareto_mle(d["samples"], math.isqrt(len(d["samples"])))},
    "portfolio_concentration": lambda d: {"hhi": sum(v * v for v in d["weights"].values())
                                          / sum(d["weights"].values()) ** 2},
    "asymmetry_analysis": lambda d: {"options": {k: {"expected_value": v, "max_loss": max(
        [0.0] + [-x for _, x in d["options"][k]])} for k, v in _ev(d["options"]).items()}},
    "regenerative_impact_analysis": lambda d: {"plans": {k: {"worse_off": sorted(p for p, v in c.items() if v < 0)}
                                                         for k, c in d["plans"].items()}},
}
STANCES = ("first_principles", "steelmanning")       # no number to recompute


def agrees(mine, theirs) -> bool:
    """Every value recomputed here is on the analysis, within 1e-6 relative."""
    if isinstance(mine, dict):
        return isinstance(theirs, dict) and all(k in theirs and agrees(v, theirs[k]) for k, v in mine.items())
    if isinstance(mine, (int, float)) and isinstance(theirs, (int, float)):
        return math.isclose(mine, theirs, rel_tol=1e-6, abs_tol=1e-9)
    return mine == theirs


def answers(reqs: dict) -> dict:
    """Solver answers recomputed: receipt result field -> value."""
    out = {}
    if "shard-suite" in reqs:
        d = reqs["shard-suite"][2]
        load = [-v for k, v in d["constraints"][-1]["coefficients"].items() if k != "longest"]
        out["shard-suite"] = {"objective_value": min(max(sum(n for n, s in zip(load, pick) if s == t) for t in range(3))
                                                     for pick in itertools.product(range(3), repeat=len(load)))}
    if "import-cut" in reqs:
        out["import-cut"] = {"value": _control(reqs["import-cut"][2])["max_flow"]}
    if "gate-inspection" in reqs:
        (a, b), (c, d) = reqs["gate-inspection"][2]["payoffs"]
        out["gate-inspection"] = {"value": (a * d - b * c) / (a + d - b - c)}      # 2x2 game with no saddle point
    if "area-to-job" in reqs:
        out["area-to-job"] = {"total": T.independent_assignment(reqs["area-to-job"][2]["costs"])["total"]}
    return out


# ------------------------------------------------------------------ what a trace exercised
TEXT = {"reversibility": ("requirements", "explicit founder decision for an irreversible"),
        "anti_ruin": ("requirements", "tail bound:"), "premortem": ("dissent", "premortem:"),
        "inversion": ("dissent", "inversion:"), "falsification": ("requirements", "falsification:"),
        "second_order_effects": ("requirements", "second-order effects"),
        "pareto_analysis": ("requirements", "pareto analysis:")}
PREFERRED = {"bottleneck": "cognition.flow_maxflow", "value_of_information": "composition:bayes_then_voi",
             "reference_class": "cognition.probabilistic", "game_theory": "cognition.game",
             "mechanism_design": "cognition.mech_vcg", "feedback_loops": "cognition.control"}


def operator_path(op: str, r: dict, models: dict) -> str | None:
    """Where receipt ``r`` shows operator ``op`` doing its work, or None."""
    row = next((t for t in r.get("transformations", []) if t["operator_id"] == op), None)
    if row is None:
        return None
    if op in INDEPENDENT or op in STANCES:
        analysis = (r.get("operator_analyses") or {}).get(op)
        good = analysis and row.get("analysis_digest") == T.sha(analysis) and (
            op in STANCES or agrees(INDEPENDENT[op](models[op]), analysis))
        return f"operator_analyses.{op}" if good else None
    if op in TEXT:
        field, mark = TEXT[op]
        return next((f"{field}.{i}" for i, line in enumerate(r[field]) if line.startswith(mark)), None)
    if op in PREFERRED:
        chosen = (r["selection_level"], r["method_or_composition_selected"]) == ("preferred_by_operator", PREFERRED[op])
        return "method_or_composition_selected" if chosen else None
    return "sensitivity.inputs" if op == "sensitivity_analysis" and (r.get("sensitivity") or {}).get("inputs") else None


def _some(mark, rows, key=str):
    return next((i for i, row in enumerate(rows) if mark in key(row)), None)


def _rejected(r):
    i = _some("SUPERSEDED", r["methods_rejected"], lambda x: x["why"])
    return None if i is None else f"methods_rejected.{i}"


def _attack(r):
    i = _some("independence_assumed", ((r["selected_receipt"] or {}).get("evaluator_result") or {}).get("findings", []),
              lambda x: x["kind"])
    return None if i is None else f"selected_receipt.evaluator_result.findings.{i}"


def _high_risk(r):
    raised = _some("fresh external evidence", r["requirements"])
    routed = r["method_or_composition_selected"] or ""
    return (f"requirements.{raised}" if r["consequence_class"] == "financial" and raised is not None
            and "formal" not in routed and "optimization" not in routed else None)


# Layer 3 and 5 items: request name -> the receipt path that shows the mechanism, or None
ITEMS = {
    "L3.opt.linear": ("shard-suite", lambda r: "result.objective_value" if r["method_or_composition_selected"]
                      == "cognition.optimization" and r["state"] == "ANSWERED" else None),
    "L3.adv.strongest_opposing": ("split-claim", lambda r: "operator_analyses.steelmanning"
                                  if (r.get("operator_analyses") or {}).get("steelmanning") else None),
    "L3.adv.assumption_attacks": ("demand-model", _attack),
    "L3.fc.reference_class": ("verifier-rate", lambda r: operator_path("reference_class", r, {})),
    "L3.human_adjudication": ("policy", lambda r: "result.decision" if r["state"] == "HUMAN_JUDGMENT_RECORDED"
                              else None),
    "L5.loop.observe_to_geometry": ("paid-runners", lambda r: "geometry" if r["derived_geometry"]["agrees"]
                                    and r["geometry"].get("uncertainty_structure") else None),
    "L5.loop.inhibit_weak_routes": ("gate-inspection", _rejected),
    "L5.loop.compare_alternatives": ("gate-inspection", lambda r: "methods_considered"
                                     if len(r["methods_considered"]) > 1 else None),
    "L5.loop.independent_first_pass": ("two-views", lambda r: "metaconsensus.questions" if len({
        x["receipt_id"] for x in r["receipts"]}) == 2 == len(r["metaconsensus"]["questions"]) else None),
    "L5.loop.dissent": ("two-views", lambda r: "metaconsensus.dissent" if r["metaconsensus"]["state"] == "CONFLICT"
                        and len(r["metaconsensus"]["dissent"]) == 2 else None),
    "L5.problem_geometry": ("shard-suite", lambda r: "geometry" if len(r["geometry"]) >= 5 else None),
    "L5.epistemic_vs_authority": ("paid-runners", lambda r: "authority_state" if r["authority_created"] is False
                                  and r["authority_state"] == "EXISTING_KERNEL_GATE_REQUIRED" else None),
    "L5.high_risk_rule": ("paid-runners", _high_risk),
    "L5.cognitive_receipts": ("shard-suite", lambda r: "receipt_id" if r["receipt_id"] == T.sha(
        {k: v for k, v in r.items() if k != "receipt_id"}) else None),
    "L5.reality_ledger": ("shard-suite", lambda r: "reality_ledger" if r.get("reality_ledger") else None),
    "L5.buildability": ("area-to-job/deficit", lambda r: "capability_deficit.buildability"
                        if r["capability_deficit"].get("buildability") else None),
    "L5.loop.residual_gap_genesis": ("area-to-job", lambda r: "method_or_composition_selected"
                                     if r["state"] == "ANSWERED" and r["selection_level"]
                                     == "formed_by_capability_genesis" else None),
}
ITEMS["L5.new_intelligence"] = ITEMS["L5.loop.residual_gap_genesis"]


def resolve(value, path: str):
    for part in path.split("."):
        value = value[int(part)] if isinstance(value, list) else value[part]
    return value


def exercised(trace: dict) -> dict:
    """item id -> evidence, derived only from the receipts the trace retains. No receipt, no claim."""
    steps = {s["name"]: s for s in trace["steps"] if "receipt" in s}

    def evidence(step, path):
        return {"step": step["name"], "ledger_seq": step["ledger_seq"], "ledger_hash": step["ledger_hash"],
                "path": path, "value_digest": T.sha(resolve(step["receipt"], path))}
    out = {}
    for op in (*INDEPENDENT, *STANCES, *TEXT, *PREFERRED, "sensitivity_analysis"):
        for s in steps.values():
            path = operator_path(op, s["receipt"], s.get("request", {}).get("compile", {}).get("models", {}))
            if path:
                out[f"MM.{op}"] = evidence(s, path)
                break
    for item, (name, find) in ITEMS.items():
        path = find(steps[name]["receipt"]) if name in steps else None
        if path:
            out[item] = evidence(steps[name], path)
    return out


# ------------------------------------------------------------------ the run
def run(only=None, *, out: Path | None = None) -> dict:
    """Run the missions on a temporary body and return the trace. ``only`` keeps the named requests (tests)."""
    from greg.body import Body
    from tests.greg_fixtures import Clock, drop, make_body, signed
    ci, repo = json.loads(SUMMARY.read_text()), test_areas()
    graph, cls = T.module_graph("greg/cognition", "greg.cognition"), T.MISSION_CLASSES["m:ci-plan-cognition"]
    costs = T.assignment_costs(T.test_groups(cls["groups"]), T.ci_jobs(cls["jobs"]))
    reqs = {k: v for k, v in requests(ci, repo, graph, costs).items() if only is None or k in only}
    specs, tmp = missions(reqs), Path(tempfile.mkdtemp(prefix="greg-mind-exercise-"))
    try:
        home, key, body_id, _ = make_body(tmp)

        def send(kind, body):
            drop(home, signed(key, body_id, kind, body))
        clock, answered = Clock(), set()
        with Body(home, clock=clock) as body:
            body.boot()
            for capability in ATTACH:
                send("CAPABILITY_ATTACH", {"capability_id": capability})
            body.tick()
            for spec in specs:
                send("MISSION", spec)
            for _ in range(60):
                body.tick()
                clock.advance(T.TICK_ADVANCE_SECONDS)
                for formed in {e.payload["capability_id"] for e in body.journal.replay("genesis.verified")} - answered:
                    answered.add(formed)
                    send("CAPABILITY_ATTACH", {"capability_id": formed})
                for ask in (e.payload for e in body.journal.replay("decision.requested")):
                    if ask["request_id"] in answered:
                        continue
                    answered.add(ask["request_id"])
                    if ask["kind"] == "HUMAN_JUDGMENT":
                        send("DECISION", {"request_id": ask["request_id"], "answer": "reject"})
                if len(body.journal.replay("mission.appraised")) == len(specs):
                    break
        return _trace(home, reqs, specs, ci, repo, graph, out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def receipts(home: Path) -> list[dict]:
    """Every cognition receipt the Gate retained, in ledger order."""
    from greg.body import observe
    with observe(home, actor="spiffe://uniimente.internal/greg/trace-observer") as journal:
        return [{"seq": r.seq, "hash": r.hash, "action_id": r.payload.get("action_id"),
                 "witness_id": r.payload.get("witness_id"), "receipt": r.payload["result"]["output"]}
                for r in journal.ledger.records if r.record_type == "receipt"
                and isinstance((r.payload.get("result") or {}).get("output"), dict)]


def _trace(home, reqs, specs, ci, repo, graph, out) -> dict:
    kept, steps, mine = receipts(home), [], answers(reqs)

    def step(name, found, **extra):
        if found:
            steps.append({"name": name, "ledger_seq": found["seq"], "ledger_hash": found["hash"],
                          "action_id": found["action_id"], "witness_id": found["witness_id"],
                          "receipt": found["receipt"], **extra})
    for name, req in reqs.items():
        rows = [k for k in kept if k["receipt"].get("problem_id") == f"ci-relief:{name}"]
        step(f"{name}/deficit", next((k for k in rows if k["receipt"]["state"] == "CAPABILITY_DEFICIT"), None))
        last = next((k for k in reversed(rows) if k["receipt"]["state"] == req[0]), rows[-1] if rows else None)
        checks = {}
        for op, block in req[3].items():
            if op in INDEPENDENT:
                value = INDEPENDENT[op](block)
                got = ((last or {}).get("receipt", {}).get("operator_analyses") or {}).get(op)
                checks[op] = {"recomputed": value, "agrees": agrees(value, got)}
        answer = {"answer": {"recomputed": mine[name], "agrees": agrees(mine[name], last["receipt"]["result"])}} \
            if name in mine and last else {}
        step(name, last, request=params(name, req), independent={**checks, **answer})
    if len(specs) > 1:
        step("two-views", next((k for k in kept if "metaconsensus" in k["receipt"]), None))
        step("policy", next((k for k in reversed(kept) if k["receipt"].get("problem_id") == "ci-relief:policy"), None))
    kinds = {"deficit.opened": ("mission_id", "function"), "genesis.verified": ("capability_id",),
             "mission.blocked": ("mission_id",), "mission.achieved": ("mission_id",),
             "mission.appraised": ("mission_id", "verdict"), "cognition.settled": ("mission_id", "method", "correct")}
    events = {k: [{f: e.get(f) for f in fields} for e in T.events(home, k)] for k, fields in kinds.items()}
    index = T.ledger_index(home)
    steps.append({"name": "governance", "gate": T.gate_audit(home), "events": events,
                  "test_key_attached": list(ATTACH), "ledger": {k: index[k] for k in ("head", "records",
                                                                                     "chain_verified")}})
    prev = None
    for i, s in enumerate(steps, 1):
        s["demonstration"], s["prev_step_hash"] = i, prev
        s["step_hash"] = prev = T.sha(s)
    commit = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip()
    facts = {"states": {s["name"]: s["receipt"].get("state", "COMPOSED") for s in steps if "receipt" in s},
             "disagreements": [f"{s['name']}:{k}" for s in steps for k, v in s.get("independent", {}).items()
                               if not v["agrees"]]}
    trace = {"schema": SCHEMA, "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
             "source_commit": commit, "signer": "TEST FOUNDER KEY, not Alfonso",
             "reality": "temporary body in a container; no founder use; VEPMC 0; no VPL claim; not a benchmark",
             "inputs": {"ci_dev_summary": T.sha(ci), "import_graph": graph["source_digest"],
                        "test_areas": repo["areas"], "test_files": len(repo["files"])},
             "steps": steps, "trace_head": prev, "reproducible_facts": facts, "reproducible_digest": T.sha(facts)}
    trace["exercised"] = exercised(trace)
    if out:
        out.mkdir(parents=True, exist_ok=True)
        (out / "trace.json").write_text(json.dumps(trace, indent=1) + "\n")
    return trace


def verify(trace: dict) -> tuple[bool, str]:
    """The step chain, and that the stated evidence is what the retained receipts show."""
    ok, why = T.verify_trace(trace)
    if ok and exercised(trace) != trace["exercised"]:
        return False, "the exercised items are not what the receipts show"
    return ok, why


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true", help="verify the committed trace; run nothing")
    ap.add_argument("--summarise", type=Path, metavar="EXTRACT", help="rebuild the summary from the dev extract")
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args(argv)
    if args.summarise:
        OUT.mkdir(parents=True, exist_ok=True)
        SUMMARY.write_text(json.dumps(summarise(args.summarise), indent=1) + "\n")
        return 0
    if args.check:
        ok, why = verify(json.loads((args.out / "trace.json").read_text()))
        print(why)
        return 0 if ok else 1
    trace = run(out=args.out)
    print(json.dumps({"exercised": len(trace["exercised"]), **trace["reproducible_facts"]}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
