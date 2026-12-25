"""Genome wrapper for Scientific Organ #24: spectral_kalman."""
from __future__ import annotations

import math
import random
from typing import Any

from .contract import Executable, IntelligenceGenome, answer

LINEAGE = (
    "INTENT-20261007-POLYINTELLIGENCE-MIND-CONTINUATION",
    "Wave 2 Scientific Organ #24: spectral coherence, Haar wavelets, N-D Kalman & SIR particle filter",
)


def _solve(data: dict[str, Any], budget: dict[str, Any]) -> dict[str, Any]:
    from greg.cognition import spectral_kalman as mod

    if not isinstance(data, dict):
        return answer(None, {"reason": "data must be a dict"}, status="ABSTAIN", missing=["data must be a dict"])
    res = mod.analyze_spectral_latent(data.get("mode"), data.get("spec"))
    return answer(res["output"], res["certificate"], status=res["status"], missing=res["missing"])


def _verify(data: dict[str, Any], output: Any, cert: dict[str, Any]) -> dict[str, bool]:
    from greg.cognition import spectral_kalman as mod

    if not isinstance(data, dict) or not isinstance(output, dict) or not isinstance(cert, dict):
        return {"shape": False}
    mode = data.get("mode")
    spec = data.get("spec")
    if not isinstance(spec, dict) or output.get("mode") != mode:
        return {"mode_match": False}
    if mode == "spectral_coherence":
        return mod.verify_spectral_coherence(spec, output, cert)
    if mode == "haar_wavelet":
        return mod.verify_haar_wavelet(spec, output, cert)
    if mode == "kalman_filter":
        return mod.verify_kalman_filter(spec, output, cert)
    if mode == "particle_filter":
        return mod.verify_particle_filter(spec, output, cert)
    return {"mode_supported": False}


def _instance(seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    rng = random.Random(seed + 2400)
    kind = seed % 4
    if kind == 0:
        # Lagged noisy sinusoid pair -> spectral coherence & phase-lag.
        n = 64
        fs = 16.0
        freq = 2.0
        lag_samples = 2
        x = [math.sin(2.0 * math.pi * freq * t / fs) + rng.gauss(0.0, 0.1) for t in range(n)]
        y = [math.sin(2.0 * math.pi * freq * (t - lag_samples) / fs) + rng.gauss(0.0, 0.1) for t in range(n)]
        return (
            {"mode": "spectral_coherence", "spec": {"x": x, "y": y, "fs": fs, "nperseg": 32}},
            {"expected_freq_hz": freq, "expected_lag_samples": float(lag_samples)},
        )
    if kind == 1:
        # Piecewise step signal -> exact orthogonal Haar wavelet.
        n = 32
        sig = [3.0 if i < n // 2 else -1.0 for i in range(n)]
        sig = [v + (0.25 if i % 4 == 0 else 0.0) + rng.uniform(-0.1, 0.1) for i, v in enumerate(sig)]
        return (
            {"mode": "haar_wavelet", "spec": {"x": sig}},
            {"total_energy": sum(v * v for v in sig)},
        )
    if kind == 2:
        # 2-D constant-velocity Kalman tracking.
        dt = 0.5
        F = [[1.0, dt], [0.0, 1.0]]
        H = [[1.0, 0.0]]
        Q = [[0.02, 0.0], [0.0, 0.02]]
        R = [[0.25]]
        x0 = [0.0, 1.0]
        P0 = [[1.0, 0.0], [0.0, 1.0]]
        pos, vel = 0.0, 1.0
        obs = []
        for _ in range(20):
            pos = pos + dt * vel + rng.gauss(0.0, 0.1)
            vel = vel + rng.gauss(0.0, 0.05)
            obs.append([pos + rng.gauss(0.0, 0.5)])
        return (
            {
                "mode": "kalman_filter",
                "spec": {"F": F, "H": H, "Q": Q, "R": R, "observations": obs, "x0": x0, "P0": P0},
            },
            {"final_pos": pos, "final_vel": vel},
        )
    # Nonlinear state-space SIR particle filter.
    x = 0.2
    obs = []
    for _ in range(18):
        x = 0.9 * x + math.sin(x) + rng.gauss(0.0, 0.2)
        obs.append(x + rng.gauss(0.0, 0.5))
    return (
        {
            "mode": "particle_filter",
            "spec": {
                "observations": obs,
                "n_particles": 128,
                "process_std": 0.2,
                "obs_std": 0.5,
                "seed": seed,
                "transition": "nonlinear_sin",
            },
        },
        {"final_state": x},
    )


def _baseline(data: dict[str, Any]) -> Any:
    mode = data.get("mode")
    spec = data.get("spec") or {}
    if mode == "spectral_coherence":
        return {"mode": mode, "peak_freq_hz": 0.0, "peak_coherence": 0.0, "phase_lag_samples": 0.0}
    if mode == "haar_wavelet":
        x = spec.get("x") or [0.0]
        return {"mode": mode, "total_energy": float(sum(v * v for v in x)), "parseval_error": 1.0}
    if mode == "kalman_filter":
        obs = spec.get("observations") or [[0.0]]
        return {"mode": mode, "final_state": [float(obs[-1][0]), 0.0]}
    obs = spec.get("observations") or [0.0]
    return {"mode": mode, "final_mean": float(obs[-1])}


def _competitor(data: dict[str, Any]) -> Any:
    mode = data.get("mode")
    spec = data.get("spec") or {}
    if mode == "spectral_coherence":
        x, y = spec.get("x") or [], spec.get("y") or []
        best_lag, best_c = 0, -1e18
        for lag in range(-4, 5):
            s = sum(x[i] * y[i + lag] for i in range(max(0, -lag), min(len(x), len(y) - lag)))
            if s > best_c:
                best_c, best_lag = s, lag
        return {"mode": mode, "phase_lag_samples": float(best_lag), "peak_freq_hz": 1.0, "peak_coherence": 0.5}
    if mode == "haar_wavelet":
        return _baseline(data)
    if mode == "kalman_filter":
        obs = spec.get("observations") or [[0.0]]
        est = float(obs[0][0])
        for z in obs[1:]:
            est = 0.5 * est + 0.5 * float(z[0])
        return {"mode": mode, "final_state": [est, 0.0]}
    obs = spec.get("observations") or [0.0]
    est = float(obs[0])
    for z in obs[1:]:
        est = 0.5 * est + 0.5 * float(z)
    return {"mode": mode, "final_mean": est}


def _score(data: dict[str, Any], truth: dict[str, Any], output: Any) -> dict[str, Any]:
    if not isinstance(output, dict):
        return {"quality": -1.0, "category": "abstain"}
    mode = data.get("mode")
    if mode == "spectral_coherence":
        err = abs(float(output.get("peak_freq_hz", 99.0)) - truth["expected_freq_hz"]) + abs(
            float(output.get("phase_lag_samples", 99.0)) - truth["expected_lag_samples"]
        )
        ok = err <= 1.0
        return {"quality": float(-err), "category": "correct" if ok else "wrong"}
    if mode == "haar_wavelet":
        err = abs(float(output.get("total_energy", 0.0)) - truth["total_energy"]) + float(
            output.get("parseval_error", 1.0)
        )
        return {"quality": float(-err), "category": "correct" if err <= 1e-6 else "wrong"}
    if mode == "kalman_filter":
        st = output.get("final_state") or [0.0, 0.0]
        err = abs(float(st[0]) - truth["final_pos"])
        return {"quality": float(-err), "category": "correct" if err <= 2.5 else "wrong"}
    err = abs(float(output.get("final_mean", 0.0)) - truth["final_state"])
    return {"quality": float(-err), "category": "correct" if err <= 2.5 else "wrong"}


GENOME = IntelligenceGenome(
    intelligence_id="solver.spectral.fft_haar_particle",
    version="1.0.0",
    family="spectral_kalman",
    layer=3,
    operation="analyze_spectral_latent",
    epistemic_class="prediction",
    subgeometry="spectral_coherence_wavelet_kalman_particle_latent_tracking",
    source_provenance="Welch cross-spectral coherence, orthogonal Haar wavelets, Joseph-form Kalman, SIR particle filter",
    buildability="BUILDABLE_NOW",
    native_representation="time_series_or_linear_gaussian_or_nonlinear_state_space_json",
    required_inputs=("mode", "spec"),
    output_contract={
        "mode": "spectral_coherence|haar_wavelet|kalman_filter|particle_filter",
        "metrics": "mode-specific finite spectral, Parseval, Kalman NIS, or SIR quantile metrics",
    },
    algorithm_or_runtime="scipy.signal coherence/csd + rfft; exact Haar; Joseph-form N-D Kalman; seeded SIR PF",
    parameters={"max_len": 4096, "max_kalman_dim": 8, "max_particles": 1024},
    memory_model="stateless_bounded_arrays",
    learning_rule="none_online_bayesian_filtering",
    composition_inputs=("time_series", "state_space_model"),
    composition_outputs=("spectral_metrics", "latent_state_estimate"),
    evidence_type="simulation",
    verification_method="independent pure-Python DFT, inverse Haar, Cholesky Joseph Kalman replay, and seeded SIR replay",
    confidence_semantics="simulated posterior bands and spectral estimates conditional on declared model",
    resource_profile="bounded CPU < 200ms, RAM < 64MB",
    latency_profile="1-150ms",
    known_strengths=(
        "detects lagged periodic coupling across noisy signals",
        "exact energy-conserving multi-scale Haar decomposition",
        "Joseph-form PSD stability and nonlinear SIR state tracking",
    ),
    known_failure_modes=(
        "non-stationary frequency drift degrades Welch stationarity",
        "particle weight degeneracy under extreme observation outliers",
    ),
    counterindications=("non-power-of-2 length for Haar", "non-PSD noise covariances for Kalman"),
    abstention_conditions=("missing scipy/numpy", "length out of bounds", "singular innovation covariance S"),
    benchmark_suite="unified-v1/spectral_kalman",
    baseline="unlagged raw observation or constant zero-coherence fallback",
    competitor="lagged cross-correlation or exponential moving average filter",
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
