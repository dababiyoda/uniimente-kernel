"""Thin IntelligenceGenome wrapper for #23 dynamical_queueing (SDE, Erlang-C/Kingman, Lyapunov)."""
from __future__ import annotations

from typing import Any

from .contract import Executable, IntelligenceGenome, answer

LINEAGE = (
    "PART_B_23_DYNAMICAL_QUEUEING",
    "Euler-Maruyama jump-diffusion SDE twin",
    "Erlang-C (M/M/c) & Kingman (1961) G/G/c queueing approximation + Lyapunov SPD stability",
)


def solve(data: dict[str, Any], budget: dict[str, Any]) -> dict[str, Any]:
    from greg.cognition.dynamical_queueing import analyze_dynamical_queueing

    if not isinstance(data, dict):
        return answer(None, {"reason": "INVALID_INPUT", "authority_created": False}, status="ABSTAIN", missing=["data must be dict"])
    res = analyze_dynamical_queueing(data.get("mode"), data.get("spec"))
    return answer(res["output"], res["certificate"], status=res["status"], missing=res["missing"])


def verify(data: dict[str, Any], output: Any, cert: Any) -> dict[str, bool]:
    from greg.cognition.dynamical_queueing import verify_dynamical_queueing_result

    return verify_dynamical_queueing_result(data, output, cert)


def instance(seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    kind = int(seed) % 3
    if kind == 0:
        rho_target = 0.55 + 0.08 * (int(seed) % 5)
        c = 3
        mu = 2.0
        lam = round(rho_target * c * mu, 4)
        data = {"mode": "queueing", "spec": {"arrival_rate": lam, "service_rate": mu, "servers": c, "ca": 1.2, "cs": 0.9}}
        truth = {"rho": lam / (c * mu), "cliff_warning": (lam / (c * mu)) >= 0.85, "mode": "queueing"}
    elif kind == 1:
        is_stable = (int(seed) % 2) == 1
        A = [[-1.5, 0.4], [-0.2, -0.8]] if is_stable else [[0.5, 0.2], [0.0, -1.0]]
        data = {"mode": "stability", "spec": {"A": A, "system_mode": "continuous"}}
        truth = {"stability": "ASYMPTOTICALLY_STABLE" if is_stable else "UNSTABLE", "mode": "stability"}
    else:
        data = {
            "mode": "sde",
            "spec": {
                "x0": 0.0,
                "t_end": 1.0,
                "steps": 60,
                "paths": 64,
                "drift_type": "ou",
                "theta": 1.5,
                "mu": 0.0,
                "sigma": 0.25,
                "jump_rate": 0.8,
                "jump_mean": 0.1,
                "jump_std": 0.6,
                "tail_threshold": 1.5,
                "seed": int(seed),
            },
        }
        truth = {"mode": "sde", "seed": int(seed)}
    return data, truth


def score(data: dict[str, Any], truth: dict[str, Any], output: Any) -> dict[str, Any]:
    if not isinstance(output, dict):
        return {"quality": -1.0, "category": "abstain"}
    mode = data.get("mode")
    if mode == "queueing":
        ok = abs(float(output.get("rho", -1.0)) - float(truth["rho"])) <= 1e-6 and output.get("cliff_warning") == truth["cliff_warning"]
        return {"quality": 1.0 if ok else -1.0, "category": "correct" if ok else "wrong"}
    if mode == "stability":
        ok = output.get("stability") == truth["stability"]
        return {"quality": 1.0 if ok else -1.0, "category": "correct" if ok else "wrong"}
    if mode == "sde":
        ok = output.get("seed") == truth["seed"] and output.get("p05", 1.0) <= output.get("p50", 0.0) <= output.get("p99", -1.0)
        return {"quality": 1.0 if ok else -1.0, "category": "correct" if ok else "wrong"}
    return {"quality": 0.0, "category": "abstain"}


def baseline(data: dict[str, Any]) -> dict[str, Any] | None:
    mode = data.get("mode")
    spec = data.get("spec") or {}
    if mode == "queueing":
        lam, mu, c = float(spec["arrival_rate"]), float(spec["service_rate"]), int(spec["servers"])
        rho = lam / (c * mu)
        if rho >= 1.0:
            return {"stability": "UNSTABLE_OVERLOADED", "rho": rho, "erlang_c_prob_wait": 1.0, "erlang_c_wq": None, "kingman_wq": None, "cliff_warning": True}
        wq_mm1 = rho / ((1.0 - rho) * c * mu)
        return {"stability": "STABLE", "rho": rho, "erlang_c_prob_wait": rho, "erlang_c_wq": wq_mm1, "kingman_wq": wq_mm1, "cliff_warning": False}
    if mode == "stability":
        return {"stability": "ASYMPTOTICALLY_STABLE", "spectral_metric": -1.0, "lyapunov_min_eig": None, "lyapunov_residual": None, "spd_certified": False}
    return {"mean": float(spec.get("mu", 0.0)), "variance": 0.0, "p05": 0.0, "p50": 0.0, "p95": 0.0, "p99": 0.0, "tail_prob": 0.0, "max_excursion": 0.0, "seed": int(spec.get("seed", 0))}


def competitor(data: dict[str, Any]) -> dict[str, Any] | None:
    return baseline(data)


def subregion(data: dict[str, Any]) -> str:
    return str(data.get("mode", "unknown"))


INTELLIGENCES = [
    Executable(
        genome=IntelligenceGenome(
            intelligence_id="solver.dynamical.sde_kingman_stability",
            version="1.0.0",
            family="dynamical_queueing",
            layer=3,
            operation="analyze_dynamical_queueing",
            epistemic_class="prediction",
            subgeometry="jump-diffusion fat-tail SDE simulation, G/G/c queueing cliffs, and local Lyapunov stability",
            source_provenance="seeded Euler-Maruyama Poisson jump-diffusion, log-space Erlang-C + Kingman G/G/c, SciPy Lyapunov solver",
            buildability="BUILDABLE_NOW",
            native_representation="SDE parameter dict, (arrival, service, servers, ca, cs) tuple, or Jacobian matrix A",
            required_inputs=("mode", "spec"),
            output_contract={
                "sde|queueing|stability": "mode-specific compact numeric/verdict JSON dict",
            },
            algorithm_or_runtime="lazy numpy/scipy seeded SDE simulation, logsumexp Erlang-C, Kingman formula, continuous/discrete Lyapunov",
            parameters={"max_steps": 2000, "max_paths": 512, "max_dim": 16, "cliff_rho": 0.85},
            memory_model="stateless",
            learning_rule="none",
            composition_inputs=("mode", "spec"),
            composition_outputs=("stability", "rho", "kingman_wq", "p99", "tail_prob", "spd_certified"),
            evidence_type="simulation",
            verification_method="independent seeded replay (SDE), direct recursive Erlang-C/Kingman recomputation, Cholesky SPD + Lyapunov residual",
            confidence_semantics="simulation quantiles and analytical/approximate queueing metrics; WORLD_UNVERIFIED",
            resource_profile="lazy numpy/scipy; bounded <= 200k SDE steps*paths and dim <= 16",
            latency_profile="milliseconds",
            known_strengths=("no inf/NaN on rho >= 1.0 cliff", "fat-tail jump simulation", "Cholesky-verified Lyapunov certificate"),
            known_failure_modes=("Kingman is an approximation outside heavy traffic", "Euler-Maruyama discretization error for large dt"),
            counterindications=("non-Markovian multi-class queueing networks with blocking", "matrix dim > 16"),
            abstention_conditions=("steps*paths > 200000", "dim > 16 or non-square A", "SDE trajectory explosion"),
            benchmark_suite="queueing cliffs, stable/unstable Jacobians, and OU+jump SDEs (dev seeds 0-9)",
            baseline="deterministic ODE / M/M/1 mean-only heuristic",
            competitor="M/M/c without variance/jump factors",
            lineage=LINEAGE,
            dependency="scipy",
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
