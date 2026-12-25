"""Genome wrapper for Scientific Organ #27: social_choice_shapley."""
from __future__ import annotations

import itertools
import random
from typing import Any

from .contract import Executable, IntelligenceGenome, answer

LINEAGE = (
    "INTENT-20261007-POLYINTELLIGENCE-MIND-CONTINUATION",
    "Wave 2 Scientific Organ #27: Schulze/Kemeny-Young Condorcet, Shapley DAG credit & DRF allocation",
)


def _solve(data: dict[str, Any], budget: dict[str, Any]) -> dict[str, Any]:
    from greg.cognition import social_choice_shapley as mod

    if not isinstance(data, dict):
        return answer(None, {"reason": "data must be a dict"}, status="ABSTAIN", missing=["data must be a dict"])
    res = mod.aggregate_social_shapley_drf(data.get("mode"), data.get("spec"))
    return answer(res["output"], res["certificate"], status=res["status"], missing=res["missing"])


def _verify(data: dict[str, Any], output: Any, cert: dict[str, Any]) -> dict[str, bool]:
    from greg.cognition import social_choice_shapley as mod

    if not isinstance(data, dict) or not isinstance(output, dict) or not isinstance(cert, dict):
        return {"shape": False}
    mode = data.get("mode")
    spec = data.get("spec")
    if not isinstance(spec, dict) or output.get("mode") != mode:
        return {"mode_match": False}
    if mode == "schulze":
        return mod.verify_schulze(spec, output, cert)
    if mode == "kemeny_young":
        return mod.verify_kemeny_young(spec, output, cert)
    if mode == "shapley":
        return mod.verify_shapley(spec, output, cert)
    if mode == "drf":
        return mod.verify_drf(spec, output, cert)
    return {"mode_supported": False}


def _instance(seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    rng = random.Random(seed + 2700)
    kind = seed % 4
    if kind == 0:
        # Clone-attacked election where "A" is a true Condorcet winner (7-4 vs B1/B2 and C).
        ballots = [["A", "B1", "B2", "C"]] * 5 + [["B1", "B2", "C", "A"]] * 4 + [["A", "C", "B1", "B2"]] * 2
        if seed % 2:
            ballots.append(["A", "C", "B1", "B2"])
        return (
            {"mode": "schulze", "spec": {"candidates": ["A", "B1", "B2", "C"], "ballots": ballots}},
            {"condorcet_winner": "A"},
        )
    if kind == 1:
        cands = ["A", "B", "C", "D"]
        ballots = [rng.sample(cands, len(cands)) for _ in range(9)]
        return {"mode": "kemeny_young", "spec": {"candidates": cands, "ballots": ballots}}, {"n": 4}
    if kind == 2:
        players = ["s0", "s1", "s2"]
        cvals = {}
        for r in range(len(players) + 1):
            for comb in itertools.combinations(players, r):
                s = set(comb)
                val = 0.0
                if "s0" in s:
                    val += 2.0
                if "s1" in s:
                    val += 1.0
                if "s0" in s and "s1" in s:
                    val += 3.0 + (seed % 3)
                # s2 is intentionally a null/dummy player (contributes 0)
                cvals[",".join(comb)] = val
        return (
            {"mode": "shapley", "spec": {"players": players, "coalition_values": cvals}},
            {"null_player": "s2", "grand_value": cvals["s0,s1,s2"]},
        )
    # 5-organ multi-resource DRF allocation (CPU, RAM, budget).
    names = ["DALEOBANKS", "WMI", "RAILSCOUT", "PumpStation", "RESEARCH-IN"]
    caps = [100.0, 200.0, 50.0]
    demands = [
        [2.0 + (seed % 2), 6.0, 1.0],
        [4.0, 4.0, 2.0],
        [1.0, 8.0, 1.0],
        [3.0, 5.0, 1.5],
        [2.0, 10.0, 0.5],
    ]
    return {"mode": "drf", "spec": {"demands": demands, "capacities": caps, "names": names}}, {"n_organs": 5}


def _baseline(data: dict[str, Any]) -> Any:
    mode = data.get("mode")
    spec = data.get("spec") or {}
    if mode in ("schulze", "kemeny_young"):
        cands = list(spec.get("candidates") or [])
        return {"mode": mode, "ranking": cands, "condorcet_winner": None, "margin_sum": 0}
    if mode == "shapley":
        players = list(spec.get("players") or [])
        cv = spec.get("coalition_values") or {}
        total = float(cv.get(",".join(sorted(players)), 0.0)) - float(cv.get("", 0.0))
        eq = total / max(1, len(players))
        return {"mode": mode, "values": {p: eq for p in players}, "efficiency_sum": total, "exact": False}
    names = list(spec.get("names") or [])
    return {"mode": mode, "allocations": {nm: 1.0 for nm in names}}


def _competitor(data: dict[str, Any]) -> Any:
    mode = data.get("mode")
    spec = data.get("spec") or {}
    if mode in ("schulze", "kemeny_young"):
        cands = list(spec.get("candidates") or [])
        scores = {c: 0 for c in cands}
        for b in spec.get("ballots") or []:
            for idx, c in enumerate(b):
                if isinstance(c, str) and c in scores:
                    scores[c] += len(cands) - idx
        return {"mode": mode, "ranking": sorted(cands, key=lambda c: (-scores[c], c))}
    if mode == "shapley":
        return _baseline(data)
    return _baseline(data)


def _score(data: dict[str, Any], truth: dict[str, Any], output: Any) -> dict[str, Any]:
    if not isinstance(output, dict):
        return {"quality": -1.0, "category": "abstain"}
    mode = data.get("mode")
    if mode == "schulze":
        ok = output.get("condorcet_winner") == truth.get("condorcet_winner") and (
            output.get("ranking", [None])[0] == truth.get("condorcet_winner")
        )
        return {"quality": 1.0 if ok else -1.0, "category": "correct" if ok else "wrong"}
    if mode == "kemeny_young":
        ok = isinstance(output.get("ranking"), list) and len(output["ranking"]) == truth["n"]
        return {"quality": float(output.get("margin_sum", 0)) if ok else -1.0, "category": "correct" if ok else "wrong"}
    if mode == "shapley":
        vals = output.get("values") or {}
        null_ok = abs(float(vals.get(truth["null_player"], 1.0))) <= 1e-8
        eff_ok = abs(float(output.get("efficiency_sum", -1.0)) - truth["grand_value"]) <= 1e-8
        ok = null_ok and eff_ok
        return {"quality": 1.0 if ok else -1.0, "category": "correct" if ok else "wrong"}
    allocs = output.get("allocations") or {}
    ok = len(allocs) == truth["n_organs"] and all(float(v) >= 0.0 for v in allocs.values())
    return {"quality": float(sum(allocs.values())) if ok else -1.0, "category": "correct" if ok else "wrong"}


GENOME = IntelligenceGenome(
    intelligence_id="solver.social.condorcet_shapley_drf",
    version="1.0.0",
    family="social_choice_shapley",
    layer=3,
    operation="aggregate_social_shapley_drf",
    epistemic_class="strategic",
    subgeometry="condorcet_rank_aggregation_shapley_credit_drf_allocation",
    source_provenance="Schulze beatpath, exact Kemeny-Young, Shapley value (exact/antithetic MC), Ghodsi DRF",
    buildability="BUILDABLE_NOW",
    native_representation="ballots_or_coalition_values_or_demand_matrix_json",
    required_inputs=("mode", "spec"),
    output_contract={
        "mode": "schulze|kemeny_young|shapley|drf",
        "metrics": "ranking & Condorcet winner, Shapley values & efficiency sum, or DRF allocations & dominant shares",
    },
    algorithm_or_runtime="pure stdlib Floyd-Warshall Schulze, exact permutation Kemeny, exact/MC Shapley, DRF water-fill",
    parameters={"max_kemeny_exact": 7, "max_shapley_exact": 10, "max_shapley_players": 32},
    memory_model="stateless_bounded_tables",
    learning_rule="none_exact_axiomatic_mechanism",
    composition_inputs=("preference_ballots", "tissue_dag_coalitions", "organ_resource_demands"),
    composition_outputs=("consensus_ranking", "causal_credit_values", "drf_allocation"),
    evidence_type="exact_calculation",
    verification_method="independent pairwise beatpath check, exhaustive Kemeny check, Shapley axioms, DRF feasibility/equalization",
    confidence_semantics="exact axiomatic calculation on declared ballots, coalitions, or demands (MC tagged exact=False)",
    resource_profile="pure stdlib CPU < 100ms, RAM < 32MB",
    latency_profile="1-60ms",
    known_strengths=(
        "Schulze resists ballot cloning attacks and preserves Condorcet winners",
        "exact Shapley enforces efficiency, null-player, and symmetry axioms",
        "DRF achieves envy-free Pareto-efficient multi-resource fairness across organs",
    ),
    known_failure_modes=(
        "exact Kemeny-Young scales factorially (capped at n <= 7)",
        "permutation MC Shapley carries sampling variance for n > 10",
    ),
    counterindications=("strategic preference misreporting outside voting rule guarantees", "negative capacities"),
    abstention_conditions=("unknown ballot candidates", "n > 7 for Kemeny", "missing coalition keys"),
    benchmark_suite="unified-v1/social_choice_shapley",
    baseline="Borda/first-order ranking, equal credit split, or unit static allocation",
    competitor="Copeland/Borda score aggregation",
    lineage=LINEAGE,
    dependency=None,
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
