"""Thin IntelligenceGenome wrapper for #20 temporal_check (explicit-state LTL/CTL)."""
from __future__ import annotations

import random
from typing import Any

from .contract import Executable, IntelligenceGenome, answer

LINEAGE = (
    "PART_B_20_TEMPORAL_CHECK",
    "Gerth-Peled-Vardi-Wolper (1995) LTL-to-GBA tableau + Tarjan SCC",
    "Clarke-Emerson (1981) CTL fixed-point model checking",
)


def solve(data: dict[str, Any], budget: dict[str, Any]) -> dict[str, Any]:
    from greg.cognition.temporal_check import check_temporal_model

    if not isinstance(data, dict):
        return answer(None, {"reason": "INVALID_INPUT", "authority_created": False}, status="ABSTAIN", missing=["data must be dict"])
    res = check_temporal_model(
        data.get("states"),
        data.get("initial"),
        data.get("transitions"),
        data.get("labels"),
        property_kind=str(data.get("property_kind", "auto")),
        formula=data.get("formula"),
        max_states=int(data.get("max_states", 10_000)),
        max_depth=int(data.get("max_depth", 64)),
    )
    return answer(res["output"], res["certificate"], status=res["status"], missing=res["missing"])


def verify(data: dict[str, Any], output: Any, cert: Any) -> dict[str, bool]:
    from greg.cognition.temporal_check import verify_temporal_result

    return verify_temporal_result(data, output, cert)


def instance(seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    kind = int(seed) % 4
    if kind == 0:
        # Livelock cycle violating F settled (gives rich lasso stem + cycle for seed 0).
        data = {
            "states": ["init", "review", "retry", "settled"],
            "initial": ["init"],
            "transitions": {
                "init": ["review"],
                "review": ["retry", "settled"],
                "retry": ["review"],
                "settled": ["settled"],
            },
            "labels": {"init": [], "review": ["pending"], "retry": ["pending"], "settled": ["settled"]},
            "formula": {"op": "F", "arg": "settled"},
        }
        truth = {"verdict": "VIOLATED", "kind": "liveness_lasso"}
    elif kind == 1:
        # Safety violation G !bad.
        data = {
            "states": ["draft", "approve", "bad", "done"],
            "initial": ["draft"],
            "transitions": {"draft": ["approve"], "approve": ["bad", "done"], "bad": ["bad"], "done": ["done"]},
            "labels": {"draft": [], "approve": [], "bad": ["bad"], "done": ["settled"]},
            "formula": {"op": "G", "arg": {"op": "not", "arg": "bad"}},
        }
        truth = {"verdict": "VIOLATED", "kind": "safety_violation"}
    elif kind == 2:
        # Satisfied deadlock-free safety FSM.
        data = {
            "states": ["idle", "work", "verify", "done"],
            "initial": ["idle"],
            "transitions": {"idle": ["work"], "work": ["verify"], "verify": ["done"], "done": ["idle"]},
            "labels": {"idle": [], "work": ["busy"], "verify": ["busy"], "done": ["settled"]},
            "formula": {"op": "AG", "arg": {"op": "not", "arg": "bad"}},
        }
        truth = {"verdict": "SATISFIED", "kind": "ctl_ag_safe"}
    else:
        # Deadlock planted at 'stuck'.
        data = {
            "states": ["start", "check", "stuck", "ok"],
            "initial": ["start"],
            "transitions": {"start": ["check"], "check": ["stuck", "ok"], "stuck": [], "ok": ["ok"]},
            "labels": {"start": [], "check": [], "stuck": ["stuck"], "ok": ["settled"]},
            "formula": "deadlock_free",
        }
        truth = {"verdict": "VIOLATED", "kind": "deadlock"}
    return data, truth


def score(data: dict[str, Any], truth: dict[str, Any], output: Any) -> dict[str, Any]:
    if not isinstance(output, dict) or "verdict" not in output:
        return {"quality": 0.0, "category": "abstain"}
    ok = output["verdict"] == truth["verdict"]
    return {"quality": 1.0 if ok else -1.0, "category": "correct" if ok else "wrong"}


def baseline(data: dict[str, Any]) -> dict[str, Any] | None:
    # Bounded random-walk sampler (no exhaustive guarantee).
    rng = random.Random(2000)
    trans = data.get("transitions") or {}
    inits = data.get("initial") or []
    if not inits:
        return None
    s = inits[0]
    for _ in range(16):
        nxts = trans.get(s) or []
        if not nxts:
            return {"verdict": "VIOLATED", "reachable_count": 0, "deadlock_count": 1, "trace_stem": [s], "trace_cycle": []}
        s = rng.choice(nxts)
    return {"verdict": "SATISFIED", "reachable_count": 0, "deadlock_count": 0, "trace_stem": [], "trace_cycle": []}


def competitor(data: dict[str, Any]) -> dict[str, Any] | None:
    # Bounded depth-6 BFS safety/deadlock check (misses deep cycles or liveness).
    from collections import deque

    trans = data.get("transitions") or {}
    lbls = data.get("labels") or {}
    inits = data.get("initial") or []
    formula = data.get("formula")
    q = deque((s, 0) for s in inits)
    seen = set()
    deadlocks = 0
    while q:
        u, d = q.popleft()
        if u in seen:
            continue
        seen.add(u)
        nxts = trans.get(u) or []
        if not nxts:
            deadlocks += 1
            if formula == "deadlock_free":
                return {"verdict": "VIOLATED", "reachable_count": len(seen), "deadlock_count": deadlocks, "trace_stem": [u], "trace_cycle": []}
        if "bad" in (lbls.get(u) or []) and isinstance(formula, dict) and formula.get("op") in ("G", "AG"):
            return {"verdict": "VIOLATED", "reachable_count": len(seen), "deadlock_count": deadlocks, "trace_stem": [u], "trace_cycle": []}
        if d < 6:
            for v in nxts:
                if v not in seen:
                    q.append((v, d + 1))
    return {"verdict": "SATISFIED", "reachable_count": len(seen), "deadlock_count": deadlocks, "trace_stem": [], "trace_cycle": []}


def subregion(data: dict[str, Any]) -> str:
    f = data.get("formula")
    if f == "deadlock_free":
        return "deadlock_free"
    if isinstance(f, dict) and f.get("op") in ("EX", "AX", "EF", "AF", "EG", "AG", "EU", "AU"):
        return "ctl"
    return "ltl"


INTELLIGENCES = [
    Executable(
        genome=IntelligenceGenome(
            intelligence_id="solver.verification.ltl_ctl_checker",
            version="1.0.0",
            family="temporal_check",
            layer=3,
            operation="model_check_temporal",
            epistemic_class="deductive",
            subgeometry="explicit-state finite Kripke FSM deadlock, safety, liveness, LTL, and CTL verification",
            source_provenance="pure stdlib GPVW LTL-to-GBA + Tarjan SCC shortest lasso + CTL fixed-point engine",
            buildability="BUILDABLE_NOW",
            native_representation="explicit finite-state transition dict, labels dict, JSON temporal formula AST",
            required_inputs=("states", "initial", "transitions", "labels", "formula"),
            output_contract={
                "verdict": "SATISFIED|VIOLATED",
                "reachable_count": "int",
                "deadlock_count": "int",
                "trace_stem": "list[str]",
                "trace_cycle": "list[str]",
            },
            algorithm_or_runtime="pure stdlib BFS/Tarjan-SCC GPVW product for LTL and Kleene fixed-points for CTL",
            parameters={"max_states": 10000, "max_depth": 64},
            memory_model="stateless",
            learning_rule="none",
            composition_inputs=("states", "initial", "transitions", "labels", "formula"),
            composition_outputs=("verdict", "trace_stem", "trace_cycle"),
            evidence_type="exhaustive_check",
            verification_method="independent DFS reachability, ultimate-periodic-word lasso evaluator, and Kosaraju SCC / CTL check",
            confidence_semantics="exact exhaustive proof conditional on declared finite-state model",
            resource_profile="pure Python stdlib; zero external dependencies",
            latency_profile="sub-millisecond to milliseconds on small/medium FSMs",
            known_strengths=("shortest finite/lasso counterexample", "general LTL + CTL AST", "zero optional dependencies"),
            known_failure_modes=("state explosion on large concurrent FSMs", "CTL* mixing unsupported"),
            counterindications=("continuous differential state spaces", "unbounded dynamic memory programs"),
            abstention_conditions=("len(states) > max_states", "bounded depth exceeded", "malformed formula AST", "unknown state/label"),
            benchmark_suite="workflow, treasury, and approval FSMs (dev seeds 0-9)",
            baseline="bounded random-walk sampler",
            competitor="depth-6 BFS safety/deadlock checker",
            lineage=LINEAGE,
            dependency=None,
        ),
        solve=solve,
        verify=verify,
        instance=instance,
        score=score,
        baseline=baseline,
        competitor=competitor,
        subregion=subregion,
        competitor_deployable=True,
    )
]
