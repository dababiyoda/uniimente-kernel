"""Thin IntelligenceGenome wrapper for #22 topology_transport (0D/1D TDA + OT)."""
from __future__ import annotations

import math
import random
from typing import Any

from .contract import Executable, IntelligenceGenome, answer

LINEAGE = (
    "PART_B_22_TOPOLOGY_TRANSPORT",
    "Vietoris-Rips 0D/1D persistent homology via GF(2) boundary reduction",
    "Exact 1D Wasserstein & stabilized log-domain Sinkhorn / HiGHS LP Optimal Transport",
)


def solve(data: dict[str, Any], budget: dict[str, Any]) -> dict[str, Any]:
    from greg.cognition.topology_transport import analyze_topology_transport

    if not isinstance(data, dict):
        return answer(None, {"reason": "INVALID_INPUT", "authority_created": False}, status="ABSTAIN", missing=["data must be dict"])
    res = analyze_topology_transport(data.get("mode"), data.get("spec"))
    return answer(res["output"], res["certificate"], status=res["status"], missing=res["missing"])


def verify(data: dict[str, Any], output: Any, cert: Any) -> dict[str, bool]:
    from greg.cognition.topology_transport import verify_topology_transport_result

    return verify_topology_transport_result(data, output, cert)


def instance(seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    rng = random.Random(22000 + int(seed))
    n = 16
    is_circle = (int(seed) % 2) == 0
    if is_circle:
        pts = [
            [round(math.cos(2.0 * math.pi * i / n) + rng.gauss(0.0, 0.02), 5),
             round(math.sin(2.0 * math.pi * i / n) + rng.gauss(0.0, 0.02), 5)]
            for i in range(n)
        ]
        p_s = [[round(rng.gauss(0.0, 0.2), 5), round(rng.gauss(0.0, 0.2), 5)] for _ in range(8)]
        q_s = [[round(rng.gauss(2.0, 0.2), 5), round(rng.gauss(0.0, 0.2), 5)] for _ in range(8)]
        truth = {"betti_1": 1, "significant_loops": 1, "shift_detected": True}
    else:
        pts = [
            [round(rng.gauss(0.0, 0.3), 5), round(rng.gauss(0.0, 0.3), 5)]
            for _ in range(n)
        ]
        p_s = [[round(rng.gauss(0.0, 0.2), 5), round(rng.gauss(0.0, 0.2), 5)] for _ in range(8)]
        q_s = [[round(rng.gauss(0.05, 0.2), 5), round(rng.gauss(0.0, 0.2), 5)] for _ in range(8)]
        truth = {"betti_1": 0, "significant_loops": 0, "shift_detected": False}
    data = {
        "mode": "both",
        "spec": {
            "points": pts,
            "p_samples": p_s,
            "q_samples": q_s,
            "reg": 0.15,
            "shift_threshold": 0.5,
        },
    }
    return data, truth


def score(data: dict[str, Any], truth: dict[str, Any], output: Any) -> dict[str, Any]:
    if not isinstance(output, dict):
        return {"quality": -1.0, "category": "abstain"}
    hits = 0
    total = 0
    for k in ("significant_loops", "shift_detected"):
        if k in truth and k in output:
            total += 1
            if output[k] == truth[k]:
                hits += 1
    if "betti_1" in truth and "betti_1" in output:
        total += 1
        if output["betti_1"] == truth["betti_1"]:
            hits += 1
    ok = total > 0 and hits == total
    return {"quality": hits / max(total, 1), "category": "correct" if ok else "wrong"}


def baseline(data: dict[str, Any]) -> dict[str, Any] | None:
    spec = data.get("spec") or {}
    ps = spec.get("p_samples") or []
    qs = spec.get("q_samples") or []
    if not ps or not qs:
        return None
    if isinstance(ps[0], (int, float)):
        dist = abs(sum(ps) / len(ps) - sum(qs) / len(qs))
    else:
        d = len(ps[0])
        mp = [sum(r[k] for r in ps) / len(ps) for k in range(d)]
        mq = [sum(r[k] for r in qs) / len(qs) for k in range(d)]
        dist = math.sqrt(sum((a - b) ** 2 for a, b in zip(mp, mq)))
    return {
        "betti_0": 1,
        "betti_1": 0,
        "significant_loops": 0,
        "max_h1_lifetime": 0.0,
        "transport_cost": float(dist),
        "marginal_error": 0.0,
        "shift_detected": bool(dist > float(spec.get("shift_threshold", 0.5))),
    }


def competitor(data: dict[str, Any]) -> dict[str, Any] | None:
    return baseline(data)


def subregion(data: dict[str, Any]) -> str:
    return str(data.get("mode", "unknown"))


INTELLIGENCES = [
    Executable(
        genome=IntelligenceGenome(
            intelligence_id="solver.topology.homology_ot_gate",
            version="1.0.0",
            family="topology_transport",
            layer=3,
            operation="analyze_topology_transport",
            epistemic_class="estimate",
            subgeometry="point-cloud 0D/1D persistent homology and distribution-shift Optimal Transport",
            source_provenance="exact GF(2) Vietoris-Rips persistence + exact 1D Wasserstein + log-domain Sinkhorn / HiGHS LP",
            buildability="BUILDABLE_NOW",
            native_representation="finite point clouds and discrete empirical distributions",
            required_inputs=("mode", "spec"),
            output_contract={
                "betti_0": "int",
                "betti_1": "int",
                "significant_loops": "int",
                "max_h1_lifetime": "float",
                "transport_cost": "float",
                "marginal_error": "float",
                "shift_detected": "bool",
            },
            algorithm_or_runtime="bitset GF(2) boundary column reduction + logsumexp Sinkhorn + scipy.stats.wasserstein_distance",
            parameters={"max_points": 48, "max_simplices": 4000, "reg": 0.1},
            memory_model="stateless",
            learning_rule="none",
            composition_inputs=("mode", "spec"),
            composition_outputs=("betti_0", "betti_1", "transport_cost", "shift_detected"),
            evidence_type="exact_calculation",
            verification_method="independent Union-Find Betti_0, GF(2) row-rank Euler-Poincare Betti_1, d1*d2==0, pure-Python CDF W1, and marginal/cost check",
            confidence_semantics="exact homology of declared Vietoris-Rips complex and verified OT plan marginal/cost error",
            resource_profile="lazy numpy/scipy; pure-Python GF(2) bitset ops",
            latency_profile="milliseconds",
            known_strengths=("detects topological loops missed by centroid stats", "exact marginal & cost verification for OT"),
            known_failure_modes=("simplex explosion above 48 points", "Sinkhorn entropic bias for large reg"),
            counterindications=("large high-dimensional clouds without subsampling", "fewer than 3 points for H1"),
            abstention_conditions=("points > 48 or < 3", "simplex cap exceeded", "Sinkhorn non-convergence (UNKNOWN)"),
            benchmark_suite="noisy circles vs clusters and shifted/unshifted 2D distributions (dev seeds 0-9)",
            baseline="centroid Euclidean distance shift test",
            competitor="centroid distance with trivial Betti_1=0",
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
