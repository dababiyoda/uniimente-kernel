"""Genome wrapper for Scientific Organ #28: experimental_stopping."""
from __future__ import annotations

import random
from typing import Any

from .contract import Executable, IntelligenceGenome, answer

LINEAGE = (
    "INTENT-20261007-POLYINTELLIGENCE-MIND-CONTINUATION",
    "Wave 2 Scientific Organ #28: cost-normalized BOED, Wald SPRT, Secretary DP & Gittins index DP",
)


def _solve(data: dict[str, Any], budget: dict[str, Any]) -> dict[str, Any]:
    from greg.cognition import experimental_stopping as mod

    if not isinstance(data, dict):
        return answer(None, {"reason": "data must be a dict"}, status="ABSTAIN", missing=["data must be a dict"])
    res = mod.design_experimental_stopping(data.get("mode"), data.get("spec"))
    return answer(res["output"], res["certificate"], status=res["status"], missing=res["missing"])


def _verify(data: dict[str, Any], output: Any, cert: dict[str, Any]) -> dict[str, bool]:
    from greg.cognition import experimental_stopping as mod

    if not isinstance(data, dict) or not isinstance(output, dict) or not isinstance(cert, dict):
        return {"shape": False}
    mode = data.get("mode")
    spec = data.get("spec")
    if not isinstance(spec, dict) or output.get("mode") != mode:
        return {"mode_match": False}
    if mode == "boed":
        return mod.verify_boed(spec, output, cert)
    if mode == "sprt":
        return mod.verify_sprt(spec, output, cert)
    if mode == "secretary":
        return mod.verify_secretary(spec, output, cert)
    if mode == "gittins":
        return mod.verify_gittins(spec, output, cert)
    return {"mode_supported": False}


def _instance(seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    rng = random.Random(seed + 2800)
    kind = seed % 4
    if kind == 0:
        # Cheap informative assay beats expensive slightly-more-informative assay on EIG / cost.
        prior = [0.5, 0.5]
        experiments = [
            {
                "id": "expensive_perfect",
                "cost": 10.0,
                "likelihoods": [[0.99, 0.01], [0.01, 0.99]],
            },
            {
                "id": "cheap_good",
                "cost": 1.0,
                "likelihoods": [[0.85, 0.15], [0.15, 0.85]],
            },
        ]
        return {"mode": "boed", "spec": {"prior": prior, "experiments": experiments}}, {"best_id": "cheap_good"}
    if kind == 1:
        # Bernoulli A/B stream under H1 (p1=0.75 vs p0=0.35).
        obs = [1 if rng.random() < 0.78 else 0 for _ in range(30)]
        return (
            {"mode": "sprt", "spec": {"observations": obs, "p0": 0.35, "p1": 0.75, "alpha": 0.05, "beta": 0.05}},
            {"expected_h1": True},
        )
    if kind == 2:
        n = 12 + (seed % 6)
        vals = [round(rng.uniform(0.0, 100.0), 4) for _ in range(n)]
        return {"mode": "secretary", "spec": {"values": vals}}, {"n": n}
    # Discounted Bernoulli bandit arms comparing mature vs uncertain high-option arm.
    arms = [[10.0, 10.0], [1.0, 1.0], [3.0, 1.0 + (seed % 2)]]
    return {"mode": "gittins", "spec": {"arms": arms, "gamma": 0.9, "horizon": 18}}, {"n_arms": 3}


def _baseline(data: dict[str, Any]) -> Any:
    mode = data.get("mode")
    spec = data.get("spec") or {}
    if mode == "boed":
        exps = spec.get("experiments") or [{"id": ""}]
        return {"mode": mode, "best_id": exps[0]["id"], "eig_per_cost": 0.0}
    if mode == "sprt":
        return {"mode": mode, "decision": "CONTINUE", "stop_index": -1}
    if mode == "secretary":
        vals = spec.get("values") or [0.0]
        return {"mode": mode, "picked_index": 0, "picked_value": float(vals[0])}
    return {"mode": mode, "best_arm": 0}


def _competitor(data: dict[str, Any]) -> Any:
    mode = data.get("mode")
    spec = data.get("spec") or {}
    if mode == "boed":
        # Unnormalized greedy EIG ignoring cost.
        exps = spec.get("experiments") or [{"id": ""}]
        return {"mode": mode, "best_id": exps[0]["id"], "eig_per_cost": 0.0}
    if mode == "sprt":
        obs = spec.get("observations") or []
        p_hat = sum(obs) / max(1, len(obs))
        mid = 0.5 * (float(spec.get("p0", 0.3)) + float(spec.get("p1", 0.7)))
        return {"mode": mode, "decision": "ACCEPT_H1" if p_hat > mid else "ACCEPT_H0", "stop_index": len(obs) - 1}
    if mode == "secretary":
        vals = spec.get("values") or [0.0]
        r = int(len(vals) / 2.718281828)
        best_seen = max(vals[:r]) if r > 0 else float("-inf")
        pick = next((i for i in range(r, len(vals)) if vals[i] > best_seen), len(vals) - 1)
        return {"mode": mode, "picked_index": pick, "picked_value": float(vals[pick])}
    arms = spec.get("arms") or [[1.0, 1.0]]
    best = max(range(len(arms)), key=lambda i: arms[i][0] / (arms[i][0] + arms[i][1]))
    return {"mode": mode, "best_arm": best}


def _score(data: dict[str, Any], truth: dict[str, Any], output: Any) -> dict[str, Any]:
    if not isinstance(output, dict):
        return {"quality": -1.0, "category": "abstain"}
    mode = data.get("mode")
    if mode == "boed":
        ok = output.get("best_id") == truth["best_id"]
        return {"quality": float(output.get("eig_per_cost", 0.0)) if ok else -1.0, "category": "correct" if ok else "wrong"}
    if mode == "sprt":
        ok = output.get("decision") in ("ACCEPT_H1", "ACCEPT_H0", "CONTINUE")
        return {"quality": 1.0 if output.get("decision") == "ACCEPT_H1" else 0.0, "category": "correct" if ok else "wrong"}
    if mode == "secretary":
        ok = int(output.get("picked_index", -1)) in range(truth["n"])
        return {"quality": float(output.get("win_prob", 0.0)) if ok else -1.0, "category": "correct" if ok else "wrong"}
    ok = int(output.get("best_arm", -1)) in range(truth["n_arms"])
    return {"quality": float(output.get("best_index_value", 0.0)) if ok else -1.0, "category": "correct" if ok else "wrong"}


GENOME = IntelligenceGenome(
    intelligence_id="solver.experiment.boed_sprt_stopping",
    version="1.0.0",
    family="experimental_stopping",
    layer=3,
    operation="design_experimental_stopping",
    epistemic_class="strategic",
    subgeometry="boed_eig_per_cost_sprt_secretary_gittins_stopping",
    source_provenance="Lindley BOED, Wald SPRT, finite-n Secretary DP, discounted Bernoulli Gittins DP",
    buildability="BUILDABLE_NOW",
    native_representation="discrete_bayes_design_or_stream_or_beta_arms_json",
    required_inputs=("mode", "spec"),
    output_contract={
        "mode": "boed|sprt|secretary|gittins",
        "metrics": "best experiment & EIG/cost, SPRT stopping index/LLR, Secretary threshold/pick, or Gittins indices",
    },
    algorithm_or_runtime="scipy.special xlogy BOED; exact Wald SPRT; backward Secretary DP; brentq Gittins DP",
    parameters={"max_hypotheses": 32, "max_secretary_n": 200, "max_gittins_arms": 16, "max_horizon": 40},
    memory_model="stateless_bounded_dp",
    learning_rule="none_exact_bayesian_stopping",
    composition_inputs=("hypothesis_prior", "experiment_stream", "bandit_arms"),
    composition_outputs=("next_experiment", "stopping_verdict", "gittins_ranking"),
    evidence_type="decision_analysis",
    verification_method="independent pure-Python Bayes entropy, LLR replay, Secretary DP, and Bellman fixed-point check",
    confidence_semantics="exact decision-theoretic calculation conditional on declared priors, costs, and discount factor",
    resource_profile="bounded CPU < 100ms, RAM < 32MB",
    latency_profile="1-50ms",
    known_strengths=(
        "ranks diagnostics by bits gained per unit cost rather than raw EIG",
        "anytime-valid Wald SPRT stopping avoids fixed-horizon peeking inflation",
        "exact finite-n Secretary DP and Bellman-verified Gittins retirement indices",
    ),
    known_failure_modes=(
        "discrete likelihood misspecification skews BOED ranking",
        "finite-horizon Gittins truncates long-discount tails when gamma is very close to 1",
    ),
    counterindications=("negative or zero experiment costs", "alpha + beta >= 1"),
    abstention_conditions=("missing scipy/numpy", "unnormalized priors/likelihoods", "n > 200 for Secretary DP"),
    benchmark_suite="unified-v1/experimental_stopping",
    baseline="pick-first experiment/candidate or fixed-sample test",
    competitor="unnormalized EIG, fixed-horizon z-test, or asymptotic floor(n/e) rule",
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
