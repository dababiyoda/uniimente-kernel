"""Thin IntelligenceGenome wrapper for #21 info_theory (NCD, MDL, Transfer Entropy)."""
from __future__ import annotations

import math
import random
from typing import Any

from .contract import Executable, IntelligenceGenome, answer

LINEAGE = (
    "PART_B_21_INFO_THEORY",
    "Cilibrasi & Vitanyi (2005) Normalized Compression Distance",
    "Schreiber (2000) Transfer Entropy with seeded permutation significance test",
)


def solve(data: dict[str, Any], budget: dict[str, Any]) -> dict[str, Any]:
    from greg.cognition.info_theory import analyze_info

    if not isinstance(data, dict):
        return answer(None, {"reason": "INVALID_INPUT", "authority_created": False}, status="ABSTAIN", missing=["data must be dict"])
    res = analyze_info(data)
    return answer(res["output"], res["certificate"], status=res["status"], missing=res["missing"])


def verify(data: dict[str, Any], output: Any, cert: Any) -> dict[str, bool]:
    from greg.cognition.info_theory import verify_info_result

    return verify_info_result(data, output, cert)


def instance(seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    rng = random.Random(21000 + int(seed))
    kind = int(seed) % 3
    if kind in (0, 1):
        # Nonlinear lead-lag coupled series where linear correlation is near zero.
        n = 160
        x = [rng.uniform(-1.0, 1.0) for _ in range(n)]
        y = [0.0] * n
        y[0] = rng.uniform(-1.0, 1.0)
        for t in range(n - 1):
            # Symmetric quadratic coupling: corr(x_t, y_{t+1}) ≈ 0, TE_{X->Y} >> 0.
            y[t + 1] = round((x[t] * x[t] - 0.33) * 2.5 + 0.1 * y[t] + rng.gauss(0.0, 0.05), 6)
        x = [round(v, 6) for v in x]
        if kind == 1:
            # Flip direction: Y drives X.
            data = {"mode": "transfer_entropy", "x": y, "y": x, "lag": 1, "k_hist": 1, "bins": 4, "permutations": 60, "seed": int(seed)}
            truth = {"direction": "Y->X", "kind": "nonlinear_lag_yx"}
        else:
            data = {"mode": "transfer_entropy", "x": x, "y": y, "lag": 1, "k_hist": 1, "bins": 4, "permutations": 60, "seed": int(seed)}
            truth = {"direction": "X->Y", "kind": "nonlinear_lag_xy"}
    else:
        base = "alpha-beta-gamma-delta-" * 20
        similar = "alpha-beta-gamma-delta-" * 18 + "epsilon-" * 2
        data = {"mode": "ncd", "x": base, "y": similar, "compressor": "auto"}
        truth = {"max_ncd": 0.5, "kind": "similar_strings"}
    return data, truth


def score(data: dict[str, Any], truth: dict[str, Any], output: Any) -> dict[str, Any]:
    if not isinstance(output, dict):
        return {"quality": -1.0, "category": "abstain"}
    if data.get("mode") == "transfer_entropy":
        ok = output.get("direction") == truth.get("direction")
        return {"quality": 1.0 if ok else -1.0, "category": "correct" if ok else "wrong"}
    if data.get("mode") == "ncd":
        ok = float(output.get("ncd", 2.0)) <= float(truth.get("max_ncd", 0.5))
        return {"quality": 1.0 - float(output.get("ncd", 1.0)), "category": "correct" if ok else "wrong"}
    return {"quality": 0.5, "category": "correct"}


def baseline(data: dict[str, Any]) -> dict[str, Any] | None:
    if data.get("mode") != "transfer_entropy":
        return {"ncd": 0.5}
    x, y = data["x"], data["y"]
    xs, ys = x[:-1], y[1:]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    num = sum((a - mx) * (b - my) for a, b in zip(xs, ys))
    den = math.sqrt(sum((a - mx) ** 2 for a in xs) * sum((b - my) ** 2 for b in ys)) or 1e-12
    r_xy = abs(num / den)
    xs2, ys2 = y[:-1], x[1:]
    mx2, my2 = sum(xs2) / len(xs2), sum(ys2) / len(ys2)
    num2 = sum((a - mx2) * (b - my2) for a, b in zip(xs2, ys2))
    den2 = math.sqrt(sum((a - mx2) ** 2 for a in xs2) * sum((b - my2) ** 2 for b in ys2)) or 1e-12
    r_yx = abs(num2 / den2)
    direction = "X->Y" if r_xy > r_yx + 0.15 else ("Y->X" if r_yx > r_xy + 0.15 else "UNRESOLVED")
    return {"te_xy": r_xy, "te_yx": r_yx, "net_flow": r_xy - r_yx, "p_value_xy": 1.0, "direction": direction}


def competitor(data: dict[str, Any]) -> dict[str, Any] | None:
    # Linear Granger-style lag-1 residual R^2 reduction.
    if data.get("mode") != "transfer_entropy":
        return {"ncd": 0.5}

    def _r2_gain(src: list[float], tgt: list[float]) -> float:
        n = len(tgt) - 1
        y1 = tgt[1:]
        y0 = tgt[:-1]
        x0 = src[:-1]
        my = sum(y1) / n
        mx0 = sum(y0) / n
        den = sum((a - mx0) ** 2 for a in y0) or 1e-12
        b = sum((a - mx0) * (c - my) for a, c in zip(y0, y1)) / den
        a0 = my - b * mx0
        res_red = [c - (a0 + b * a) for a, c in zip(y0, y1)]
        sse_red = sum(r * r for r in res_red)
        m_x = sum(x0) / n
        den_x = sum((v - m_x) ** 2 for v in x0) or 1e-12
        gx = sum((v - m_x) * r for v, r in zip(x0, res_red)) / den_x
        sse_full = sum((r - gx * (v - m_x)) ** 2 for v, r in zip(x0, res_red))
        return max(0.0, (sse_red - sse_full) / max(sse_red, 1e-12))

    g_xy = _r2_gain(data["x"], data["y"])
    g_yx = _r2_gain(data["y"], data["x"])
    direction = "X->Y" if g_xy > g_yx + 0.05 else ("Y->X" if g_yx > g_xy + 0.05 else "UNRESOLVED")
    return {"te_xy": g_xy, "te_yx": g_yx, "net_flow": g_xy - g_yx, "p_value_xy": 1.0, "direction": direction}


def subregion(data: dict[str, Any]) -> str:
    return str(data.get("mode", "unknown"))


INTELLIGENCES = [
    Executable(
        genome=IntelligenceGenome(
            intelligence_id="solver.info.ncd_mdl_transfer_entropy",
            version="1.0.0",
            family="info_theory",
            layer=3,
            operation="analyze_info_theory",
            epistemic_class="estimate",
            subgeometry="parameter-free compression distance, two-part MDL, and nonlinear directed lead-lag flow",
            source_provenance="pure stdlib NCD (optional lazy brotli with zlib fallback tag), exact MDL, discrete TE + permutation test",
            buildability="BUILDABLE_NOW",
            native_representation="bytes/strings for NCD/MDL or paired numeric series for Transfer Entropy",
            required_inputs=("mode", "x", "y"),
            output_contract={
                "ncd|mdl|transfer_entropy": "mode-specific exact compact JSON dict",
            },
            algorithm_or_runtime="pure stdlib zlib (or optional brotli) compressor + empirical quantile-binned conditional mutual info",
            parameters={"bins": 4, "lag": 1, "k_hist": 1, "permutations": 100},
            memory_model="stateless",
            learning_rule="none",
            composition_inputs=("mode", "x", "y"),
            composition_outputs=("ncd", "total_mdl_bits", "direction", "net_flow"),
            evidence_type="statistical_estimate",
            verification_method="independent compressor replay for NCD/MDL and independent histogram/permutation tally for TE",
            confidence_semantics="finite-sample statistical estimate with seeded permutation p-value",
            resource_profile="pure Python stdlib; optional lazy brotli",
            latency_profile="milliseconds",
            known_strengths=("detects nonlinear lead-lag coupling missed by Pearson/linear Granger", "parameter-free NCD"),
            known_failure_modes=("quantile binning loses fine structure on tiny samples", "unobserved common drivers can confound TE"),
            counterindications=("TE series shorter than 16 points", "continuous high-dimensional state spaces without reduction"),
            abstention_conditions=("empty bytes", "len(x) < 16 or mismatched lengths for TE", "missing brotli when explicitly requested"),
            benchmark_suite="nonlinear lead-lag coupled series and structured string pairs (dev seeds 0-9)",
            baseline="Pearson lag-1 correlation magnitude",
            competitor="linear Granger-style residual R^2 gain",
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
