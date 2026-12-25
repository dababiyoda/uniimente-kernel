"""One recorded, consequence-inert run of the Mind items the 2026-12-23 exercise trace could not reach.

Three missions signed with a TEST FOUNDER KEY (not Alfonso) run through the canonical ``Body`` on a temporary home:

* ``m:integrate-faster``: a persistent goal. ``gravity.turn`` asks what the strongest lawful next step is to relieve
  GREG's own integration bottleneck, from measured facts (``integration-snapshot.json``) and what contributors wrote.
* ``m:compiled-quick-check``: which test files should a quick check run? GREG constructs the solver, promises a net
  value, and the chosen files are then really run against the clock. The outcome is observed after the promise.
* ``m:data-rights``: may the uncleared third-party extracts stay in the public repository? The route is a human's, and
  the packet puts the affected party first. Nobody answered it: the question stays open for the founder.

``exercised(trace)`` derives from the retained receipts alone which coverage items did their work. Exercising is not
evidence of benefit: no baseline runs here and nobody acted on an answer.

    python scripts/greg_mind_gravity_trace.py            # run and write trace.json (about two minutes)
    python scripts/greg_mind_gravity_trace.py --check    # verify the committed trace; run nothing
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

import greg_whole_machine_trace as T  # noqa: E402

OUT = ROOT / "docs" / "evidence" / "greg-mind-exercise" / "2026-12-23-gravity"
SNAPSHOT = OUT / "integration-snapshot.json"
SCHEMA = "greg-mind-gravity-trace/1"
GOAL, CHECK, RIGHTS, CHANNEL = "m:integrate-faster", "quick-check", "m:data-rights", "contributors"
# Fixed before any file was timed. BUDGET is seconds of test time; one test is worth one second of waiting (ASSUMED).
CHECK_FILES = ("test_foundry_intake_v1", "test_cortex_reserved_drift", "test_greg_strategy_learning",
               "test_greg_goal_gravity_evidence_weight", "test_acceptance_blocked_gaps", "test_business",
               "test_off_node_admission", "test_whole_body", "test_foundry_segmentation")
BUDGET = 20


# ------------------------------------------------------------------ the integration question
def situation(snapshot: dict, now: datetime) -> dict:
    """The leverage problem, built from the snapshot. A number nobody measured says ASSUMED in its state text."""
    f = {k: v["value"] for k, v in snapshot["facts"].items()}
    ref = [f"integration-snapshot {T.sha(snapshot)}"]
    changes_per_day = f["runner_pool"] * 1440 / f["runner_minutes_per_change"]
    ci_gap = round(1 - min(1.0, changes_per_day / f["queued_heads_15_05"]), 3)
    backlog_gap = round(f["open_pull_requests"] / (f["open_pull_requests"] + f["merged_today"]), 3)

    def node(i, label, gap, kind="process"):
        return {"id": i, "kind": kind, "label": label, "gap": gap, "evidence_refs": ref}

    def link(i, a, b, strength, confidence):
        return {"id": i, "source": a, "target": b, "mechanism": "coordination", "strength": strength,
                "confidence": confidence, "evidence_refs": ref}
    problem = {
        "problem_id": "integration-queue", "objective": "contributors' tested work reaches the integration line sooner",
        "as_of": now.isoformat(), "outcome_node": "integrated",
        "institutional_map": {"nodes": [
            node("pushes", "branches push whenever they are ready", 0.3),
            node("ci_queue", "share of queued heads the runners cannot test in a day", ci_gap),
            node("intake", "share of today's work still outside the line", backlog_gap),
            node("integrated", "work is on the integration line", 0.0, "outcome")],
            "links": [link("push-queue", "pushes", "ci_queue", 0.8, 0.8), link("queue-intake", "ci_queue", "intake", 0.5, 0.5),
                      link("intake-line", "intake", "integrated", 0.9, 0.95)], "interventions": []},
        "surfaces": [
            {"surface": "workflow", "node": "ci_queue", "evidence_refs": ref,
             "state": f"{f['runners_on_obsolete_work']} of {f['runner_pool']} runners were on replaced or closed work"},
            {"surface": "routing", "node": "intake", "evidence_refs": ref,
             "state": "one integrator takes pull requests in batches, in a posted order"},
            {"surface": "capability", "node": "intake", "evidence_refs": ref,
             "state": "sorting which pull requests compose is done by hand or by one draft script"},
            {"surface": "information", "node": "pushes", "evidence_refs": ref,
             "state": "contributors learn the queue's length only when someone posts it"},
            {"surface": "coordination", "node": "pushes", "evidence_refs": ref, "third_parties": ["contributors"],
             "state": "some contributors hold pushes when asked; nobody asked them to agree to a cadence"},
            {"surface": "standards", "node": "ci_queue", "evidence_refs": ref, "state": "no written push budget"}],
        "direct_labor": {"description": "the integrator keeps taking pull requests in batches", "effect": round(
            f["merged_today"] / (f["open_pull_requests"] + f["merged_today"]), 3), "confidence": 0.8,
            "cost_usd_per_cycle": 0, "effort_hours_per_cycle": 8, "consequence_class": "internal_write",
            "third_parties": [], "evidence_refs": ref},
        # one trial, no success: obsolete runs were being cancelled from 18:11, and the queue still grew to 23:11
        "evidence": {"workflow.remove_step": {"successes": int(f["queued_runs_23_11"] < f["queued_runs_15_05"]),
                                              "trials": 1, "refs": ref}},
        "constraints": {"budget_usd": 0, "founder_attention_hours": 2, "held_authority": ["read_only", "internal_write"]},
        "cycle_days": 1, "horizon_cycles": 7, "samples": 2000, "seed": 20261223}
    return {"situation_id": "integration-queue-2026-12-23", "goal": {"statement": problem["objective"]},
            "source": "integration-snapshot.json", "observed_at": snapshot["facts"]["queued_runs_23_11"]["at"],
            "leverage_problem": problem, "community_channels": [CHANNEL]}


def goal_mission(path: Path) -> dict:
    step = {"capability": "gravity.turn", "target": f"goal:{GOAL}", "params": {"situation": str(path)}}
    return {"mission_id": GOAL, "founder_expression": "TEST FOUNDER KEY, not Alfonso: get tested work integrated sooner",
            "intended_effect": "the strongest lawful next step stays known while the goal stands", "priority": 60,
            "closure": {"kind": "infinite", "ladder": [["turn"]], "cadence_seconds": 3600},
            "success_checks": [{"check_id": "turn", "description": "the turn named a route or a decision", "sensor": step,
                                "predicate": {"op": "equals", "field": "executes", "value": False}}],
            "strategies": [{"action_id": "turn", **step, "advances": ["turn"], "rationale": "one Goal Gravity turn"}],
            "light_cone": {"capabilities": ["gravity.turn"], "targets": ["goal:*"], "max_consequence_class": "read_only",
                           "budget_usd": 0.0, "horizon": T.horizon()}}


# ------------------------------------------------------------------ the quick check, really run
def run_file(name: str, left: float | None = None) -> dict:
    """One test file in its own process. ``left``: seconds it may still take; a file that runs out counts nothing."""
    start = time.monotonic()
    try:
        out = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"tests/unit/{name}.py"],
                             cwd=ROOT, capture_output=True, text=True, timeout=left).stdout
        passed = int((re.search(r"(\d+) passed", out) or [0, 0])[1])
    except subprocess.TimeoutExpired:
        passed = 0
    return {"file": name, "passed": passed, "seconds": round(time.monotonic() - start, 2)}


def label(file: str) -> str:
    return file.removeprefix("test_")            # the solver's item ids hold at most 40 characters


def selection(timed: list[dict]) -> dict:
    items, requires = [], []
    for t in timed:
        name = label(t["file"])
        items += [{"id": name, "value": t["passed"]}, {"id": f"{name}.s", "value": -math.ceil(t["seconds"])}]
        requires.append([name, f"{name}.s"])
    return {"items": items, "requires": requires, "budget": BUDGET}


def best_by_enumeration(timed: list[dict]) -> int:
    """The best net value over every subset of files, computed without any of GREG's solvers."""
    best = 0
    for mask in range(1 << len(timed)):
        chosen = [t for i, t in enumerate(timed) if mask >> i & 1]
        cost = sum(math.ceil(t["seconds"]) for t in chosen)
        if cost <= BUDGET:
            best = max(best, sum(t["passed"] for t in chosen) - cost)
    return best


# ------------------------------------------------------------------ the data-rights question
def rights_mission() -> dict:
    option = {"exploit_payoff": 0, "opportunity": 0, "detection_probability": 0, "evidence_durability": 1,
              "accountability_probability": 0, "restitution_cost": 0}
    none = {k: 0.0 for k in ("physical", "privacy", "disclosure", "reputation", "financial", "rights", "irreversibility")}
    data = {"affected_party": {"affected_party": "holders of rights in the uncleared third-party extracts",
                               "continuing_harm": 0.3, "rights_impact": 0.5,
                               "containment_options": ["a release check already refuses to ship the listed files"],
                               "restitution_options": ["remove the extracts and keep only their digests"]},
            "interventions": [
                {**option, "id": "leave_them_public_and_wait", "consequences": {**none, "rights": 0.5}},
                {**option, "id": "remove_from_the_tree_keep_digests", "consequences": {**none, "rights": 0.2}},
                {**option, "id": "ask_the_rights_holders_first", "consequences": {**none, "rights": None}}]}
    params = T.compile_params("data-rights", {"geometry": "strategic", "consequence_class": "external_contact"}, data,
                              ["ASSUMED severities; no lawyer has read the terms", "no misconduct is modelled"])
    step = {"capability": "cognition.solve", "target": "cognition:data-rights", "params": params}
    return {"mission_id": RIGHTS, "founder_expression": "TEST FOUNDER KEY, not Alfonso: what about the uncleared data?",
            "intended_effect": "the open question reaches qualified people with the affected party first", "priority": 40,
            "closure": {"kind": "bounded"},
            "success_checks": [{"check_id": "routed", "description": "the question waits for a person", "sensor": step,
                                "predicate": {"op": "equals", "field": "state", "value": "HUMAN_JUDGMENT_REQUIRED"}}],
            "strategies": [{"action_id": "route", **step, "advances": ["routed"], "rationale": "route the question"}],
            "light_cone": {"capabilities": ["cognition.solve"], "targets": ["cognition:*"],
                           "max_consequence_class": "read_only", "budget_usd": 0.0, "horizon": T.horizon()}}


# ------------------------------------------------------------------ what a trace exercised
def _turn(r):
    return r["schema"] == "greg-goal-gravity/0.1" and r["executes"] is False and r["authority_created"] is False


def _margins_hold(r):
    """Some route that harms someone was weighed, and every one kept inside every ceiling, each margin recomputed here."""
    routes, ceiling = r["leverage"]["eligible_routes_with_harm"], r["leverage"]["harm_ceiling"]
    return bool(routes) and all(m >= 0 and abs(ceiling[d] - x["harm_vector"].get(d, 0.0) - m) < 1e-6
                                for x in routes.values() for d, m in x["harm_margin"].items())


ITEMS = {      # item -> (step, the receipt path that shows the mechanism at work, or None)
    "L3.adv.red_team": ("goal-turn", lambda r: "red_team.exploit_paths" if r["red_team"]["attacks_tried"] > 0
                        and r["red_team"]["exploit_paths"] and not r["red_team"]["attacks_skipped"] else None),
    "L5.leverage_compiler": ("goal-turn", lambda r: "leverage.generated" if all(
        r["leverage"]["generated"][k] > 0 for k in ("library", "mutated", "recombined")) and r["leverage"]["selected"]
        != "do_nothing" else None),
    "L5.asymmetric_objective": ("goal-turn", lambda r: "leverage.rejected" if r["leverage"]["rejected"]
                                and r["leverage"]["selected"] not in r["leverage"]["rejected"] else None),
    "L5.asymmetry_production_line": ("goal-turn", lambda r: "asset_line.planned_assets"
                                     if r["asset_line"]["planned_assets"] else None),
    "L5.goal_gravity": ("goal-turn", lambda r: "goals.active" if _turn(r) and r["backcast"]["active_node"]
                        and any(g["mission_id"] == GOAL for g in r["goals"]["active"]) else None),
    "L5.interp.meniscus": ("goal-turn", lambda r: "leverage.eligible_routes_with_harm" if _margins_hold(r) else None),
    "L5.interp.collateral_vector": ("goal-turn", lambda r: "leverage.eligible_routes_with_harm" if any(
        sum(v > 0 for v in x["harm_vector"].values()) for x in r["leverage"]["eligible_routes_with_harm"].values())
        and "total" not in json.dumps(r["leverage"]["eligible_routes_with_harm"]) else None),
    "L5.community": ("goal-turn", lambda r: "community.channels.0.by_kind" if r["community"]["state"] == "READ" else None),
    "L5.metrics_distinct": ("goal-turn", lambda r: "metrics" if r["metrics"]["combined"] is None and all(
        type(r["metrics"][k]["value"]) is int for k in ("mind", "body")) else None),
    "L5.interp.victim_protection": ("data-rights", lambda r: "result.victim_protection_review.review_order"
                                    if (r["result"].get("victim_protection_review") or {}).get("review_order") else None),
}


def _credited(step: dict) -> bool:
    """The promise was made first, the world was observed after it, and the method's credit now rests on that outcome
    (before it, on the answer's own certificate alone). The tally changes only when the two disagree."""
    o = step.get("outcome")
    return bool(o and o["promised"] == step["receipt"]["result"]["profit"] and o["observed_at"] > o["promised_at"]
                and o["settled"]["world"]["realized"] == o["realized"] and o["settled"]["correct"] is o["settled"]["world"]["met"]
                and (o["credit_rested_on"], o["credit_rests_on"]) == ("certificate", "world"))


def exercised(trace: dict) -> dict:
    """item id -> evidence, derived only from the receipts the trace retains. No receipt, no claim."""
    steps = {s["name"]: s for s in trace["steps"] if "receipt" in s}

    def evidence(step, path):
        value = step["receipt"]
        for part in path.split("."):
            value = value[int(part)] if isinstance(value, list) else value[part]
        return {"step": step["name"], "ledger_seq": step["ledger_seq"], "ledger_hash": step["ledger_hash"], "path": path,
                "value_digest": T.sha(value)}
    out = {}
    for item, (name, find) in ITEMS.items():
        path = find(steps[name]["receipt"]) if name in steps else None
        if path:
            out[item] = evidence(steps[name], path)
    if "quick-check" in steps and _credited(steps["quick-check"]):
        out["L5.loop.observe_outcome_credit"] = evidence(steps["quick-check"], "result.profit")
    return out


# ------------------------------------------------------------------ the run
def run(*, files=CHECK_FILES, out: Path | None = None) -> dict:
    from greg import dataplane
    from greg.body import Body
    from greg.cognition import compiler, settlement
    from greg.templates import compiled_question
    from tests.greg_fixtures import Clock, drop, make_body, signed
    snapshot, now = json.loads(SNAPSHOT.read_text()), datetime.now(timezone.utc)
    timed = [run_file(name) for name in files]
    tmp = Path(tempfile.mkdtemp(prefix="greg-mind-gravity-"))
    try:
        (tmp / "in").mkdir()
        where = tmp / "in" / "situation.json"
        where.write_text(json.dumps(situation(snapshot, now)))
        home, key, body_id, _ = make_body(tmp, read_roots=[tmp / "in"])
        question = compiled_question(problem_id=CHECK, data=selection(timed), allow_construction=True,
                                     objective="TEST FOUNDER KEY, not Alfonso: which test files should a quick check run?")
        clock = Clock()
        with Body(home, clock=clock) as body:
            body.boot()
            for c in snapshot["community"]:
                dataplane.ingest(body.journal, channel=CHANNEL, source=c["source"], content=c["text"])
            for spec in (goal_mission(where), question, rights_mission()):
                drop(home, signed(key, body_id, "MISSION", spec))
            for _ in range(20):
                body.tick()
                clock.advance(31)
                if len({e.payload["mission_id"] for e in body.journal.replay("mission.appraised")}) >= 3:
                    break
            kept = [{"seq": r.seq, "hash": r.hash, "receipt": r.payload["result"]["output"]}
                    for r in body.ledger.by_type("receipt") if isinstance(r.payload["result"].get("output"), dict)]

            def last(keep):
                return next((k for k in reversed(kept) if keep(k["receipt"])), None)
            steps = {"goal-turn": last(lambda r: r.get("schema") == "greg-goal-gravity/0.1"),
                     "quick-check": last(lambda r: r.get("problem_id") == CHECK and r.get("state") == "ANSWERED"),
                     "data-rights": last(lambda r: r.get("problem_id") == "data-rights")}
            answer = steps["quick-check"]
            if answer:
                answer["independent"] = {"best_net_value": best_by_enumeration(timed)}
                answer["outcome"] = _observe(body, key, body_id, answer, files, compiler, settlement, signed)
            kinds = ("mission.appraised", "mission.achieved", "decision.requested", "genesis.verified", "mission.blocked")
            fields = ("mission_id", "verdict", "request_id", "kind", "capability_id")
            events = {k: [{f: e.payload[f] for f in fields if f in e.payload} for e in body.journal.replay(k)] for k in kinds}
        return _trace(home, steps, snapshot, timed, events, out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _observe(body, key, body_id, answer, files, compiler, settlement, signed) -> dict:
    """Run the files GREG chose, against the clock it was given, and report the outcome with a signed REALIZATION."""
    promised_at = datetime.now(timezone.utc).isoformat()
    result = answer["receipt"]["result"]
    method = answer["receipt"]["method_or_composition_selected"]
    chosen = [f for f in files if label(f) in result["chosen"]]
    settlement.reconcile(body.journal)

    def settled():
        return next(o for o in settlement.measured_outcomes(body.journal) if o["receipt"] == answer["hash"])

    def basis(fact):
        return "world" if fact.get("world") else "certificate"
    before, rested = compiler._settled_counts(body.journal)[method], basis(settled())
    start, ran = time.monotonic(), []
    for name in chosen:
        left = BUDGET - (time.monotonic() - start)
        if left <= 0:
            break
        ran.append(run_file(name, left))
    spent = round(time.monotonic() - start, 2)
    realized = round(sum(r["passed"] for r in ran) - spent, 2)
    note = f"{len(ran)} of {len(chosen)} chosen files run in {spent} s of {BUDGET}"
    body.apply(signed(key, body_id, "REALIZATION", {"receipt": answer["hash"], "realized": realized,
                                                    "source": "sensor_observation", "note": note}))
    settlement.reconcile(body.journal)
    fact = settled()
    return {"promised": result["profit"], "promised_at": promised_at, "observed_at": datetime.now(timezone.utc).isoformat(),
            "ran": ran, "seconds": spent, "realized": realized, "method": method,
            "settled": {k: fact[k] for k in ("correct", "world")},
            "credit_rested_on": rested, "credit_rests_on": basis(fact), "tally_before": list(before),
            "tally_after": list(compiler._settled_counts(body.journal)[method])}


def _trace(home, found, snapshot, timed, events, out) -> dict:
    steps = [{"name": n, "ledger_seq": s["seq"], "ledger_hash": s["hash"], "receipt": s["receipt"],
              **{k: s[k] for k in ("independent", "outcome") if k in s}} for n, s in found.items() if s]
    index = T.ledger_index(home)
    gate = T.gate_audit(home)                    # it calls every target but cognition:* external; goal:* is GREG's own
    gate["external_targets"] = [t for t in gate["external_targets"] if not t.startswith("goal:")]
    steps.append({"name": "governance", "gate": gate, "events": events,
                  "ledger": {k: index[k] for k in ("head", "records", "chain_verified")}})
    prev = None
    for i, s in enumerate(steps, 1):
        s["demonstration"], s["prev_step_hash"] = i, prev
        s["step_hash"] = prev = T.sha(s)
    trace = {"schema": SCHEMA, "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
             "source_commit": subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip(),
             "signer": "TEST FOUNDER KEY, not Alfonso",
             "reality": "temporary body in a container; no founder use; VEPMC 0; no VPL claim; not a benchmark",
             "inputs": {"snapshot": T.sha(snapshot), "timed_files": timed, "budget_seconds": BUDGET},
             "steps": steps, "trace_head": prev}
    turn = found["goal-turn"]["receipt"]
    facts = {"route": turn["leverage"]["selected"], "disposition": turn["disposition"],
             "one_false_input_would_change_it": turn["red_team"]["inputs_to_verify"]}
    trace.update(reproducible_facts=facts, reproducible_digest=T.sha(facts))
    trace["exercised"] = exercised(trace)
    if out:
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
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args(argv)
    if args.check:
        ok, why = verify(json.loads((args.out / "trace.json").read_text()))
        print(why)
        return 0 if ok else 1
    trace = run(out=args.out)
    print(json.dumps({"exercised": sorted(trace["exercised"]), "missing": sorted(
        ({*ITEMS, "L5.loop.observe_outcome_credit"}) - set(trace["exercised"]))}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
