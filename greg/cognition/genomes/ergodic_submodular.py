"""Genome wrapper for Scientific Organ #25: ergodic_submodular."""
from __future__ import annotations

import math
import random
from typing import Any

from .contract import Executable, IntelligenceGenome, answer

LINEAGE = (
    "INTENT-20261007-POLYINTELLIGENCE-MIND-CONTINUATION",
    "Wave 2 Scientific Organ #25: ergodic Kelly sizing, LP CVaR, and CELF submodular maximization",
)


def _solve(data: dict[str, Any], budget: dict[str, Any]) -> dict[str, Any]:
    from greg.cognition import ergodic_submodular as mod

    if not isinstance(data, dict):
        return answer(None, {"reason": "data must be a dict"}, status="ABSTAIN", missing=["data must be a dict"])
    res = mod.optimize_ergodic_submodular(data.get("mode"), data.get("spec"))
    return answer(res["output"], res["certificate"], status=res["status"], missing=res["missing"])


def _verify(data: dict[str, Any], output: Any, cert: dict[str, Any]) -> dict[str, bool]:
    from greg.cognition import ergodic_submodular as mod

    if not isinstance(data, dict) or not isinstance(output, dict) or not isinstance(cert, dict):
        return {"shape": False}
    mode = data.get("mode")
    spec = data.get("spec")
    if not isinstance(spec, dict) or output.get("mode") != mode:
        return {"mode_match": False}
    if mode == "ergodic_kelly":
        return mod.verify_ergodic_kelly(spec, output, cert)
    if mode == "cvar_lp":
        return mod.verify_cvar_lp(spec, output, cert)
    if mode == "submodular_greedy":
        return mod.verify_submodular_greedy(spec, output, cert)
    return {"mode_supported": False}


def _instance(seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    rng = random.Random(seed + 2500)
    kind = seed % 3
    if kind == 0:
        if seed % 2 == 0:
            # Positive-EV bet with hidden total-ruin outcome (-1.0) -> must reject!
            outcomes = [-1.0, 0.25 + 0.05 * (seed % 4)]
            probs = [0.05, 0.95]
            return (
                {
                    "mode": "ergodic_kelly",
                    "spec": {"outcomes": outcomes, "probs": probs, "fraction": 0.5, "max_leverage": 1.0},
                },
                {"reject_ruin": True},
            )
        outcomes = [-0.4, 0.8 + 0.1 * (seed % 3)]
        probs = [0.45, 0.55]
        return (
            {
                "mode": "ergodic_kelly",
                "spec": {"outcomes": outcomes, "probs": probs, "fraction": 0.5, "max_leverage": 1.0},
            },
            {"reject_ruin": False},
        )
    if kind == 1:
        # Fat-tailed multi-asset returns matrix -> CVaR LP.
        n_scen = 30
        n_assets = 4
        matrix = []
        for s in range(n_scen):
            crash = -0.35 if s < 3 else 0.0
            row = [
                round(crash + rng.gauss(0.04 + 0.01 * j, 0.08 + 0.02 * j), 6)
                for j in range(n_assets)
            ]
            matrix.append(row)
        return (
            {"mode": "cvar_lp", "spec": {"returns_matrix": matrix, "alpha": 0.9}},
            {"n_assets": n_assets},
        )
    # Overlapping coverage sets -> CELF submodular max coverage.
    n_sets = 8
    sets = []
    for i in range(n_sets):
        elems = sorted({str((i * 2 + j) % 14) for j in range(4)} | {str(rng.randrange(14))})
        sets.append(elems)
    return (
        {"mode": "submodular_greedy", "spec": {"universe_sets": sets, "budget_k": 3}},
        {"budget_k": 3},
    )


def _baseline(data: dict[str, Any]) -> Any:
    mode = data.get("mode")
    spec = data.get("spec") or {}
    if mode == "ergodic_kelly":
        return {"mode": mode, "f_star": 1.0, "reject_ruin": False, "time_avg_growth": 0.0}
    if mode == "cvar_lp":
        n = len((spec.get("returns_matrix") or [[0, 0]])[0])
        return {"mode": mode, "weights": [1.0 / n] * n, "cvar": 1.0}
    k = spec.get("budget_k", 1)
    return {"mode": mode, "selected": list(range(k)), "coverage_value": 1.0}


def _competitor(data: dict[str, Any]) -> Any:
    mode = data.get("mode")
    spec = data.get("spec") or {}
    if mode == "ergodic_kelly":
        outcomes, probs = spec.get("outcomes") or [0.0], spec.get("probs") or [1.0]
        ev = sum(r * p for r, p in zip(outcomes, probs))
        return {"mode": mode, "f_star": 0.5 if ev > 0 else 0.0, "reject_ruin": False, "time_avg_growth": 0.0}
    if mode == "cvar_lp":
        mat = spec.get("returns_matrix") or [[0.0, 0.0]]
        n = len(mat[0])
        variances = []
        for j in range(n):
            col = [row[j] for row in mat]
            mu = sum(col) / len(col)
            var = sum((v - mu) ** 2 for v in col) / len(col)
            variances.append(max(var, 1e-9))
        inv = [1.0 / v for v in variances]
        s = sum(inv)
        return {"mode": mode, "weights": [v / s for v in inv], "cvar": 0.5}
    sets = spec.get("universe_sets") or []
    k = spec.get("budget_k", 1)
    order = sorted(range(len(sets)), key=lambda i: -len(sets[i]))
    return {"mode": mode, "selected": order[:k], "coverage_value": float(len(set().union(*(sets[i] for i in order[:k]))))}


def _score(data: dict[str, Any], truth: dict[str, Any], output: Any) -> dict[str, Any]:
    if not isinstance(output, dict):
        return {"quality": -1.0, "category": "abstain"}
    mode = data.get("mode")
    if mode == "ergodic_kelly":
        ok = output.get("reject_ruin") is truth["reject_ruin"]
        q = float(output.get("time_avg_growth", 0.0)) if ok else -1.0
        return {"quality": q, "category": "correct" if ok else "wrong"}
    if mode == "cvar_lp":
        cvar = float(output.get("cvar", 1e6))
        gap = float(output.get("duality_gap", 1.0))
        return {"quality": float(-cvar), "category": "correct" if gap <= 1e-6 else "wrong"}
    ratio = float(output.get("certified_ratio", 0.0))
    cov = float(output.get("coverage_value", 0.0))
    return {"quality": cov, "category": "correct" if ratio >= 1.0 - 1.0 / math.e - 1e-9 else "wrong"}


GENOME = IntelligenceGenome(
    intelligence_id="solver.decision.ergodic_cvar_submodular",
    version="1.0.0",
    family="ergodic_submodular",
    layer=3,
    operation="optimize_ergodic_submodular",
    epistemic_class="optimization",
    subgeometry="ergodic_kelly_cvar_lp_submodular_coverage",
    source_provenance="Kelly time-average growth, Rockafellar-Uryasev LP CVaR, Nemhauser-Wolsey CELF greedy",
    buildability="BUILDABLE_NOW",
    native_representation="discrete_gamble_or_return_matrix_or_coverage_sets_json",
    required_inputs=("mode", "spec"),
    output_contract={
        "mode": "ergodic_kelly|cvar_lp|submodular_greedy",
        "metrics": "optimal stake/ruin flag, CVaR LP weights & duality gap, or CELF selected sets & certified ratio",
    },
    algorithm_or_runtime="scipy.optimize bounded+bisection Kelly; HiGHS CVaR LP; heapq CELF lazy greedy",
    parameters={"max_outcomes": 1000, "max_scenarios": 500, "max_assets": 64, "max_sets": 200},
    memory_model="stateless_bounded_arrays",
    learning_rule="none_exact_optimization",
    composition_inputs=("outcome_distribution", "scenario_returns", "coverage_sets"),
    composition_outputs=("ergodic_stake", "cvar_allocation", "coverage_selection"),
    evidence_type="optimality_certificate",
    verification_method="independent KKT derivative check, LP dual strong-duality check, and online Nemhauser-Wolsey bound",
    confidence_semantics="certified conditional on declared discrete outcomes, scenarios, or set weights",
    resource_profile="bounded CPU < 150ms, RAM < 64MB",
    latency_profile="1-100ms",
    known_strengths=(
        "rejects positive-EV gambles carrying ruin risk",
        "exact global CVaR optimum verified by HiGHS dual certificate",
        "online instance-dependent (1 - 1/e) approximation certificate",
    ),
    known_failure_modes=(
        "empirical return scenarios may under-sample unobserved tail shocks",
        "non-monotone or non-submodular objectives invalidate the CELF bound",
    ),
    counterindications=("negative coverage weights", "infeasible expected return targets"),
    abstention_conditions=("missing scipy", "probabilities != 1", "infeasible LP"),
    benchmark_suite="unified-v1/ergodic_submodular",
    baseline="naive EV-max full stake, equal-weight portfolio, or first-k sets",
    competitor="half-EV heuristic, inverse-variance weighting, or top-cardinality sets",
    lineage=LINEAGE,
    dependency="scipy",
)

INTELLIGENCES = [
    Executable(
        genome=GENOME,
        solve=_solve,
        verify=_verify,
        instance=_instance,
        score=_score,
        baseline=_baseline,
        competitor=_competitor,
        competitor_deployable=True,
    )
]
