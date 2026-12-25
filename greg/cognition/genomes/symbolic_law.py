"""Thin IntelligenceGenome wrapper for #19 symbolic_law (SINDy/STLSQ + MDL + units)."""
from __future__ import annotations

import math
import random
from typing import Any

from .contract import Executable, IntelligenceGenome, answer

LINEAGE = (
    "PART_B_19_SYMBOLIC_LAW",
    "Brunton, Proctor, Kutz (2016) SINDy STLSQ sparse regression",
    "Two-part Minimum Description Length (Rissanen 1978) & Buckingham Pi dimensional homogeneity",
)


def _format_solve(res: dict[str, Any]) -> dict[str, Any]:
    return answer(res["output"], res["certificate"], status=res["status"], missing=res["missing"])


def solve(data: dict[str, Any], budget: dict[str, Any]) -> dict[str, Any]:
    from greg.cognition.symbolic_law import fit_symbolic_law

    if not isinstance(data, dict):
        return answer(None, {"reason": "INVALID_INPUT", "authority_created": False}, status="ABSTAIN", missing=["data must be dict"])
    res = fit_symbolic_law(
        data.get("X"),
        data.get("y"),
        feature_names=data.get("feature_names"),
        units=data.get("units"),
        target_unit=data.get("target_unit"),
        max_degree=int(data.get("max_degree", 3)),
        thresholds=tuple(data.get("thresholds", (1e-3, 1e-2, 5e-2, 1e-1, 2e-1))),
        include_trig=bool(data.get("include_trig", False)),
        include_exp_log=bool(data.get("include_exp_log", False)),
        include_ratios=bool(data.get("include_ratios", False)),
        use_sympy=bool(data.get("use_sympy", False)),
        require_sympy=bool(data.get("require_sympy", False)),
        seed=int(data.get("seed", 0)),
    )
    return _format_solve(res)


def verify(data: dict[str, Any], output: Any, cert: Any) -> dict[str, bool]:
    from greg.cognition.symbolic_law import verify_symbolic_law

    return verify_symbolic_law(data, output, cert)


def instance(seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    rng = random.Random(19000 + int(seed))
    n = 48
    kind = int(seed) % 3
    if kind == 0:
        # Kinetic energy y = 0.5 * m * v^2 with distractor feature t.
        X, y = [], []
        for _ in range(n):
            m = rng.uniform(0.5, 4.0)
            v = rng.uniform(0.5, 3.5)
            t = rng.uniform(0.5, 3.0)
            noise = rng.gauss(0.0, 0.005)
            X.append([round(m, 5), round(v, 5), round(t, 5)])
            y.append(round(0.5 * m * v * v + noise, 6))
        data = {
            "X": X,
            "y": y,
            "feature_names": ["m", "v", "t"],
            "units": {"m": {"kg": 1}, "v": {"m": 1, "s": -1}, "t": {"s": 1}},
            "target_unit": {"kg": 1, "m": 2, "s": -2},
            "max_degree": 3,
            "seed": int(seed),
        }
        truth = {"terms": ["m*v^2"], "coefficients": [0.5], "intercept": 0.0, "kind": "kinetic_energy"}
    elif kind == 1:
        X, y = [], []
        for _ in range(n):
            x = rng.uniform(-3.0, 3.0)
            z = rng.uniform(-2.0, 2.0)
            noise = rng.gauss(0.0, 0.01)
            X.append([round(x, 5), round(z, 5)])
            y.append(round(1.5 * math.sin(x) - 0.7 * x + noise, 6))
        data = {
            "X": X,
            "y": y,
            "feature_names": ["x", "z"],
            "max_degree": 2,
            "include_trig": True,
            "seed": int(seed),
        }
        truth = {"terms": ["sin(x)", "x"], "coefficients": [1.5, -0.7], "intercept": 0.0, "kind": "trig_linear"}
    else:
        X, y = [], []
        for _ in range(n):
            x = rng.uniform(-2.0, 2.0)
            z = rng.uniform(-2.0, 2.0)
            noise = rng.gauss(0.0, 0.01)
            X.append([round(x, 5), round(z, 5)])
            y.append(round(0.8 * (x ** 3) - 1.2 * x * z + 0.5 + noise, 6))
        data = {
            "X": X,
            "y": y,
            "feature_names": ["x", "z"],
            "max_degree": 3,
            "seed": int(seed),
        }
        truth = {"terms": ["x*z", "x^3"], "coefficients": [-1.2, 0.8], "intercept": 0.5, "kind": "sparse_cubic"}
    return data, truth


def score(data: dict[str, Any], truth: dict[str, Any], output: Any) -> dict[str, Any]:
    if not isinstance(output, dict) or "mse" not in output or "terms" not in output:
        return {"quality": -10.0, "category": "abstain"}
    mse = max(float(output["mse"]), 1e-12)
    rmse = math.sqrt(mse)
    pred_set = set(output["terms"])
    true_set = set(truth["terms"])
    tp = len(pred_set & true_set)
    f1 = (2.0 * tp / (len(pred_set) + len(true_set))) if (pred_set or true_set) else 0.0
    quality = -math.log10(max(rmse, 1e-6)) + 2.0 * f1
    cat = "correct" if (rmse < 0.1 and f1 >= 0.99) else "wrong"
    return {"quality": float(quality), "category": cat}


def baseline(data: dict[str, Any]) -> dict[str, Any] | None:
    try:
        import numpy as np
    except ImportError:
        return None
    X = np.asarray(data["X"], dtype=np.float64)
    y = np.asarray(data["y"], dtype=np.float64)
    A = np.column_stack([X, np.ones(len(X))])
    beta, _, _, _ = np.linalg.lstsq(A, y, rcond=None)
    pred = A @ beta
    mse = float(np.mean((y - pred) ** 2))
    return {
        "terms": list(data["feature_names"]),
        "coefficients": [float(c) for c in beta[:-1]],
        "intercept": float(beta[-1]),
        "mse": mse,
    }


def competitor(data: dict[str, Any]) -> dict[str, Any] | None:
    try:
        import numpy as np
    except ImportError:
        return None
    X = np.asarray(data["X"], dtype=np.float64)
    y = np.asarray(data["y"], dtype=np.float64)
    fnames = list(data["feature_names"])
    cols = []
    terms = []
    for i in range(X.shape[1]):
        cols.append(X[:, i])
        terms.append(fnames[i])
    for i in range(X.shape[1]):
        for j in range(i, X.shape[1]):
            cols.append(X[:, i] * X[:, j])
            terms.append(f"{fnames[i]}^2" if i == j else f"{fnames[i]}*{fnames[j]}")
    A = np.column_stack(cols + [np.ones(len(X))])
    beta, _, _, _ = np.linalg.lstsq(A, y, rcond=None)
    pred = A @ beta
    mse = float(np.mean((y - pred) ** 2))
    return {
        "terms": terms,
        "coefficients": [float(c) for c in beta[:-1]],
        "intercept": float(beta[-1]),
        "mse": mse,
    }


def subregion(data: dict[str, Any]) -> str:
    if data.get("units") is not None:
        return "dimensional_physics"
    if data.get("include_trig"):
        return "trig_sparse"
    return "polynomial_sparse"


INTELLIGENCES = [
    Executable(
        genome=IntelligenceGenome(
            intelligence_id="solver.discovery.symbolic_law_sindy",
            version="1.0.0",
            family="symbolic_law",
            layer=3,
            operation="induce_symbolic_law",
            epistemic_class="estimate",
            subgeometry="sparse closed-form physical/scientific law discovery from tabular telemetry",
            source_provenance="SINDy STLSQ + OMP + two-part MDL Pareto frontier + exact dimensional-unit invariance",
            buildability="BUILDABLE_NOW",
            native_representation="matrix X, target vector y, feature names, optional unit exponents",
            required_inputs=("X", "y", "feature_names"),
            output_contract={
                "terms": "list[str]",
                "coefficients": "list[float]",
                "intercept": "float",
                "mse": "float",
                "mdl_bits": "float",
                "pareto_count": "int",
            },
            algorithm_or_runtime="STLSQ + OMP + backward pruning on normalized safe basis library -> MDL Pareto frontier",
            parameters={"max_degree": 3, "thresholds": [1e-3, 1e-2, 5e-2, 1e-1, 2e-1]},
            memory_model="stateless",
            learning_rule="none across calls",
            composition_inputs=("X", "y", "feature_names"),
            composition_outputs=("terms", "coefficients", "intercept", "mse"),
            evidence_type="statistical_estimate",
            verification_method="independent pure-Python term parser/evaluator recomputing MSE, units, MDL, and Pareto frontier",
            confidence_semantics="empirical fit residual and MDL complexity score; WORLD_UNVERIFIED",
            resource_profile="lazy numpy/scipy; optional lazy sympy; pure-Python AST evaluation",
            latency_profile="milliseconds",
            known_strengths=("exact dimensional-unit filtering", "sparse closed-form law recovery", "zero eval/sympify"),
            known_failure_modes=("unmodeled nonlinearities outside library", "high noise obscures weak terms", "collinear raw features abstain"),
            counterindications=("purely categorical data", "n < 8 or features > 8", "high-dimensional unstructured embeddings"),
            abstention_conditions=("n < 8 or > 2000", "features > 8", "non-finite inputs", "rank-deficient raw X", "zero unit-valid terms"),
            benchmark_suite="simulated physical/trig/cubic sparse laws (dev seeds 0-9)",
            baseline="ordinary least squares linear regression on raw features",
            competitor="degree-2 polynomial ordinary least squares",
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
