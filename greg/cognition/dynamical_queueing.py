"""Seeded jump-diffusion SDE twin, M/M/c Erlang-C & Kingman G/G/c, and Lyapunov stability.

Lazy-imports ``numpy`` and ``scipy`` so missing optional wheels abstain cleanly
with ``DEPENDENCY_UNAVAILABLE``. Overloaded queues (``rho >= 1.0``) report
``UNSTABLE_OVERLOADED`` with ``None`` waits instead of ``inf`` or ``NaN``.
"""
from __future__ import annotations

import math
from typing import Any

_MAX_STEPS = 2000
_MAX_PATHS = 512
_MAX_WORK = 200_000
_MAX_DIM = 16


def _dep_abstain(pkg: str, *, reason: str | None = None) -> dict[str, Any]:
    return {
        "output": None,
        "certificate": {
            "reason": "DEPENDENCY_UNAVAILABLE",
            "missing_dependency": pkg,
            "authority_created": False,
        },
        "status": "ABSTAIN",
        "abstention_state": "DEPENDENCY_UNAVAILABLE",
        "missing": [reason or f"DEPENDENCY_UNAVAILABLE: {pkg}"],
        "authority_created": False,
    }


def _abstain(reason: str, detail: str | None = None) -> dict[str, Any]:
    return {
        "output": None,
        "certificate": {
            "reason": reason,
            "detail": detail or reason,
            "authority_created": False,
        },
        "status": "ABSTAIN",
        "abstention_state": "UNRESOLVED_ABSTAIN",
        "missing": [detail or reason],
        "authority_created": False,
    }


def simulate_jump_diffusion(params: dict[str, Any], *, seed: int = 0) -> dict[str, Any]:
    """Simulate a seeded jump-diffusion fat-tail ODE/SDE twin via Euler-Maruyama + Poisson jumps."""
    try:
        import numpy as np
        import scipy  # noqa: F401
    except ImportError as exc:
        return _dep_abstain(exc.name or "scipy")

    if not isinstance(params, dict):
        return _abstain("INVALID_PARAMS", "params must be a dict")
    try:
        x0 = float(params.get("x0", 0.0))
        t_end = float(params.get("t_end", 1.0))
        steps = int(params.get("steps", 100))
        paths = int(params.get("paths", 128))
        drift_type = str(params.get("drift_type", "ou"))
        theta = float(params.get("theta", 1.0))
        mu = float(params.get("mu", 0.0))
        sigma = float(params.get("sigma", 0.2))
        jump_rate = float(params.get("jump_rate", 0.5))
        jump_mean = float(params.get("jump_mean", 0.0))
        jump_std = float(params.get("jump_std", 0.5))
        tail_threshold = float(params.get("tail_threshold", 2.0))
        eff_seed = int(params.get("seed", seed))
    except (TypeError, ValueError):
        return _abstain("INVALID_PARAMS", "non-numeric SDE parameter")

    if steps < 1 or steps > _MAX_STEPS or paths < 8 or paths > _MAX_PATHS or steps * paths > _MAX_WORK:
        return _abstain("WORK_LIMIT", f"steps<= {_MAX_STEPS}, paths in [8, {_MAX_PATHS}], steps*paths<={_MAX_WORK}")
    if t_end <= 0.0 or sigma < 0.0 or jump_rate < 0.0 or jump_std < 0.0:
        return _abstain("INVALID_PARAMS", "t_end must be > 0 and noise/jump scales >= 0")
    if drift_type not in ("ou", "linear", "logistic"):
        return _abstain("INVALID_DRIFT", f"unsupported drift_type: {drift_type!r}")
    if any(not math.isfinite(v) for v in (x0, t_end, theta, mu, sigma, jump_rate, jump_mean, jump_std, tail_threshold)):
        return _abstain("NON_FINITE_INPUT", "SDE parameters must be finite")

    dt = t_end / steps
    sqrt_dt = math.sqrt(dt)
    rng = np.random.default_rng(eff_seed)
    x = np.full(paths, x0, dtype=np.float64)
    max_exc = float(abs(x0))

    for _ in range(steps):
        if drift_type == "ou":
            drift = theta * (mu - x)
        elif drift_type == "linear":
            drift = theta * x + mu
        else:
            drift = theta * x * (1.0 - x / max(abs(mu), 1e-6))
        z = rng.standard_normal(paths)
        nj = rng.poisson(jump_rate * dt, size=paths)
        jumps = np.zeros(paths, dtype=np.float64)
        nz = nj > 0
        if np.any(nz):
            # Compound Poisson jump: sum of N_i Normal(jump_mean, jump_std) = Normal(N_i*m, sqrt(N_i)*s).
            n_vals = nj[nz].astype(np.float64)
            jz = rng.standard_normal(int(np.sum(nz)))
            jumps[nz] = n_vals * jump_mean + np.sqrt(n_vals) * jump_std * jz
        x = x + drift * dt + sigma * sqrt_dt * z + jumps
        if not np.all(np.isfinite(x)) or float(np.max(np.abs(x))) > 1e10:
            return _abstain("TRAJECTORY_EXPLOSION", "SDE simulation diverged beyond finite bound")
        cur_max = float(np.max(np.abs(x)))
        if cur_max > max_exc:
            max_exc = cur_max

    mean_v = float(np.mean(x))
    var_v = float(np.var(x))
    p05, p50, p95, p99 = (float(q) for q in np.quantile(x, [0.05, 0.50, 0.95, 0.99]))
    tail_prob = float(np.mean(x > tail_threshold))

    output = {
        "mean": mean_v,
        "variance": var_v,
        "p05": p05,
        "p50": p50,
        "p95": p95,
        "p99": p99,
        "tail_prob": tail_prob,
        "max_excursion": max_exc,
        "seed": eff_seed,
    }
    certificate = {
        "mode": "sde",
        "drift_type": drift_type,
        "steps": int(steps),
        "paths": int(paths),
        "dt": float(dt),
        "tail_threshold": float(tail_threshold),
        "authority_created": False,
    }
    return {
        "output": output,
        "certificate": certificate,
        "status": "ANSWER",
        "abstention_state": "NONE",
        "missing": [],
        "authority_created": False,
    }


def queueing_cliff(
    arrival_rate: float,
    service_rate: float,
    servers: int,
    *,
    ca: float = 1.0,
    cs: float = 1.0,
) -> dict[str, Any]:
    """Solve exact M/M/c Erlang-C and Kingman G/G/c approximation with overloaded cliff guard."""
    try:
        import numpy as np  # noqa: F401
        from scipy.special import logsumexp
    except ImportError as exc:
        return _dep_abstain(exc.name or "scipy")

    if (
        type(arrival_rate) not in (int, float)
        or type(service_rate) not in (int, float)
        or type(servers) is not int
        or type(ca) not in (int, float)
        or type(cs) not in (int, float)
    ):
        return _abstain("INVALID_PARAMS", "queueing parameters have invalid types")
    lam = float(arrival_rate)
    mu = float(service_rate)
    c = servers
    ca_f = float(ca)
    cs_f = float(cs)
    if any(not math.isfinite(v) for v in (lam, mu, ca_f, cs_f)):
        return _abstain("NON_FINITE_INPUT", "queueing parameters must be finite")
    if lam < 0.0 or mu <= 0.0 or c < 1 or c > 500 or ca_f < 0.0 or cs_f < 0.0:
        return _abstain("INVALID_PARAMS", "require lam>=0, mu>0, 1<=servers<=500, ca>=0, cs>=0")

    rho = lam / (c * mu)
    if rho >= 1.0:
        return {
            "output": {
                "stability": "UNSTABLE_OVERLOADED",
                "rho": float(rho),
                "erlang_c_prob_wait": 1.0,
                "erlang_c_wq": None,
                "kingman_wq": None,
                "cliff_warning": True,
            },
            "certificate": {
                "mode": "queueing",
                "approximation": "kingman_ggc",
                "servers": int(c),
                "arrival_rate": lam,
                "service_rate": mu,
                "ca": ca_f,
                "cs": cs_f,
                "erlang_c_lq": None,
                "note": "rho >= 1.0: infinite steady-state queue; waits reported as None instead of inf/NaN",
                "authority_created": False,
            },
            "status": "ANSWER",
            "abstention_state": "NONE",
            "missing": [],
            "authority_created": False,
        }

    if lam == 0.0:
        p_wait = 0.0
        erlang_wq = 0.0
        erlang_lq = 0.0
        kingman_wq = 0.0
    else:
        a = lam / mu
        log_a = math.log(a)
        log_terms = [k * log_a - math.lgamma(k + 1) for k in range(c)]
        log_tail = c * log_a - math.lgamma(c + 1) - math.log(1.0 - rho)
        log_denom = float(logsumexp(log_terms + [log_tail]))
        p_wait = math.exp(log_tail - log_denom)
        erlang_wq = p_wait / (c * mu - lam)
        erlang_lq = lam * erlang_wq
        kingman_wq = (rho / (1.0 - rho)) * (0.5 * (ca_f * ca_f + cs_f * cs_f)) * (1.0 / (c * mu))

    if not all(math.isfinite(v) and abs(v) <= 1e12 for v in (rho, p_wait, erlang_wq, kingman_wq)):
        return _abstain("OVERFLOW", "queueing metrics exceeded finite range")

    cliff_warning = bool(rho >= 0.85)
    output = {
        "stability": "WARNING_CLIFF" if cliff_warning else "STABLE",
        "rho": float(rho),
        "erlang_c_prob_wait": float(p_wait),
        "erlang_c_wq": float(erlang_wq),
        "kingman_wq": float(kingman_wq),
        "cliff_warning": cliff_warning,
    }
    certificate = {
        "mode": "queueing",
        "approximation": "kingman_ggc",
        "servers": int(c),
        "arrival_rate": lam,
        "service_rate": mu,
        "ca": ca_f,
        "cs": cs_f,
        "erlang_c_lq": float(erlang_lq),
        "authority_created": False,
    }
    return {
        "output": output,
        "certificate": certificate,
        "status": "ANSWER",
        "abstention_state": "NONE",
        "missing": [],
        "authority_created": False,
    }


def check_stability(A: list[list[float]], *, system_mode: str = "continuous") -> dict[str, Any]:
    """Check continuous or discrete linear Jacobian stability via eigenvalues and Lyapunov SPD matrix."""
    try:
        import numpy as np
        from scipy.linalg import solve_continuous_lyapunov, solve_discrete_lyapunov
    except ImportError as exc:
        return _dep_abstain(exc.name or "scipy")

    if system_mode not in ("continuous", "discrete"):
        return _abstain("INVALID_SYSTEM_MODE", "system_mode must be 'continuous' or 'discrete'")
    if not isinstance(A, (list, tuple)) or not 1 <= len(A) <= _MAX_DIM:
        return _abstain("INVALID_MATRIX", f"A must be square matrix with dim in [1, {_MAX_DIM}]")
    dim = len(A)
    for row in A:
        if not isinstance(row, (list, tuple)) or len(row) != dim:
            return _abstain("INVALID_MATRIX", "A must be square")
        for v in row:
            if type(v) not in (int, float) or not math.isfinite(v) or abs(v) > 1e9:
                return _abstain("NON_FINITE_INPUT", "matrix entries must be finite in [-1e9, 1e9]")

    mat = np.asarray(A, dtype=np.float64)
    eigs = np.linalg.eigvals(mat)
    eye = np.eye(dim, dtype=np.float64)

    if system_mode == "continuous":
        spectral_metric = float(np.max(np.real(eigs)))
        is_stable = spectral_metric < -1e-12
        is_marginal = abs(spectral_metric) <= 1e-12
    else:
        spectral_metric = float(np.max(np.abs(eigs)))
        is_stable = spectral_metric < 1.0 - 1e-12
        is_marginal = abs(spectral_metric - 1.0) <= 1e-12

    lyap_P: list[list[float]] | None = None
    lyap_min_eig: float | None = None
    lyap_res: float | None = None
    spd_certified = False

    if is_stable:
        if system_mode == "continuous":
            # Solve A^T P + P A = -I
            P = solve_continuous_lyapunov(mat.T, -eye)
            P = 0.5 * (P + P.T)
            res_mat = mat.T @ P + P @ mat + eye
        else:
            # Solve A^T P A - P = -I  <=>  A^T P A - P + I = 0
            P = solve_discrete_lyapunov(mat.T, eye)
            P = 0.5 * (P + P.T)
            res_mat = mat.T @ P @ mat - P + eye
        if np.all(np.isfinite(P)) and np.all(np.isfinite(res_mat)):
            lyap_min_eig = float(np.min(np.linalg.eigvalsh(P)))
            lyap_res = float(np.linalg.norm(res_mat, ord="fro"))
            spd_certified = bool(lyap_min_eig > 0.0 and lyap_res <= 1e-6)
            lyap_P = [[float(v) for v in row] for row in P.tolist()]

    verdict = "ASYMPTOTICALLY_STABLE" if is_stable else ("MARGINAL" if is_marginal else "UNSTABLE")
    output = {
        "stability": verdict,
        "spectral_metric": spectral_metric,
        "lyapunov_min_eig": lyap_min_eig,
        "lyapunov_residual": lyap_res,
        "spd_certified": spd_certified,
    }
    certificate = {
        "mode": "stability",
        "system_mode": system_mode,
        "dim": int(dim),
        "lyapunov_P": lyap_P,
        "eigenvalues_real": [float(np.real(e)) for e in eigs],
        "eigenvalues_imag": [float(np.imag(e)) for e in eigs],
        "authority_created": False,
    }
    return {
        "output": output,
        "certificate": certificate,
        "status": "ANSWER",
        "abstention_state": "NONE",
        "missing": [],
        "authority_created": False,
    }


def analyze_dynamical_queueing(mode: str, spec: dict[str, Any]) -> dict[str, Any]:
    """Dispatch ``sde``, ``queueing``, or ``stability`` analysis."""
    if not isinstance(spec, dict):
        return _abstain("INVALID_SPEC", "spec must be a dict")
    if mode == "sde":
        return simulate_jump_diffusion(spec, seed=int(spec.get("seed", 0)))
    if mode == "queueing":
        return queueing_cliff(
            spec.get("arrival_rate"),
            spec.get("service_rate"),
            spec.get("servers"),
            ca=spec.get("ca", 1.0),
            cs=spec.get("cs", 1.0),
        )
    if mode == "stability":
        return check_stability(spec.get("A"), system_mode=str(spec.get("system_mode", "continuous")))
    return _abstain("INVALID_MODE", f"unsupported mode: {mode!r}")


# ------------------------------------------------------------------ independent verifier
def _verify_sde(spec: dict[str, Any], out: dict[str, Any]) -> dict[str, bool]:
    expected = {"mean", "variance", "p05", "p50", "p95", "p99", "tail_prob", "max_excursion", "seed"}
    if set(out) != expected:
        return {"sde_well_formed": False}
    if type(out["seed"]) is not int:
        return {"sde_well_formed": False}
    num_keys = expected - {"seed"}
    if any(type(out[k]) not in (int, float) or not math.isfinite(out[k]) for k in num_keys):
        return {"sde_well_formed": False}
    # Independent seeded replay (check seed matches spec too!).
    if out["seed"] != int(spec.get("seed", 0)):
        return {"sde_seed_bound": False}
    try:
        import numpy as np
    except ImportError:
        return {"dependency_available": False}

    x0 = float(spec.get("x0", 0.0))
    t_end = float(spec.get("t_end", 1.0))
    steps = int(spec.get("steps", 100))
    paths = int(spec.get("paths", 128))
    drift_type = str(spec.get("drift_type", "ou"))
    theta = float(spec.get("theta", 1.0))
    mu = float(spec.get("mu", 0.0))
    sigma = float(spec.get("sigma", 0.2))
    jump_rate = float(spec.get("jump_rate", 0.5))
    jump_mean = float(spec.get("jump_mean", 0.0))
    jump_std = float(spec.get("jump_std", 0.5))
    tail_threshold = float(spec.get("tail_threshold", 2.0))
    if steps < 1 or steps > _MAX_STEPS or paths < 8 or paths > _MAX_PATHS or steps * paths > _MAX_WORK:
        return {"sde_spec_valid": False}
    dt = t_end / steps
    sq = math.sqrt(dt)
    rng = np.random.default_rng(out["seed"])
    x = np.full(paths, x0, dtype=np.float64)
    exc = float(abs(x0))
    for _ in range(steps):
        if drift_type == "ou":
            d = theta * (mu - x)
        elif drift_type == "linear":
            d = theta * x + mu
        elif drift_type == "logistic":
            d = theta * x * (1.0 - x / max(abs(mu), 1e-6))
        else:
            return {"sde_spec_valid": False}
        z = rng.standard_normal(paths)
        nj = rng.poisson(jump_rate * dt, size=paths)
        jmp = np.zeros(paths, dtype=np.float64)
        nz = nj > 0
        if np.any(nz):
            nv = nj[nz].astype(np.float64)
            jmp[nz] = nv * jump_mean + np.sqrt(nv) * jump_std * rng.standard_normal(int(np.sum(nz)))
        x = x + d * dt + sigma * sq * z + jmp
        exc = max(exc, float(np.max(np.abs(x))))

    xs = sorted(float(v) for v in x.tolist())
    ref_mean = sum(xs) / paths
    ref_var = sum((v - ref_mean) ** 2 for v in xs) / paths
    ref_qs = {
        k: float(q)
        for k, q in zip(("p05", "p50", "p95", "p99"), np.quantile(x, [0.05, 0.50, 0.95, 0.99]))
    }
    ref = {
        "mean": ref_mean,
        "variance": ref_var,
        "tail_prob": sum(1 for v in xs if v > tail_threshold) / paths,
        "max_excursion": exc,
        **ref_qs,
    }
    moments_ok = all(abs(float(out[k]) - float(ref[k])) <= 1e-7 * max(1.0, abs(float(ref[k]))) for k in num_keys)
    quant_order = out["p05"] <= out["p50"] <= out["p95"] <= out["p99"]
    var_ok = out["variance"] >= 0.0 and 0.0 <= out["tail_prob"] <= 1.0 and out["max_excursion"] >= 0.0
    return {
        "sde_replay_match": bool(moments_ok),
        "sde_invariants": bool(quant_order and var_ok and math.isfinite(out["mean"])),
    }


def _verify_queueing(spec: dict[str, Any], out: dict[str, Any]) -> dict[str, bool]:
    expected = {"stability", "rho", "erlang_c_prob_wait", "erlang_c_wq", "kingman_wq", "cliff_warning"}
    if set(out) != expected:
        return {"queueing_well_formed": False}
    if type(out["cliff_warning"]) is not bool or type(out["rho"]) not in (int, float) or type(out["erlang_c_prob_wait"]) not in (int, float):
        return {"queueing_well_formed": False}
    lam = float(spec["arrival_rate"])
    mu = float(spec["service_rate"])
    c = int(spec["servers"])
    ca = float(spec.get("ca", 1.0))
    cs = float(spec.get("cs", 1.0))
    exp_rho = lam / (c * mu)
    if abs(float(out["rho"]) - exp_rho) > 1e-9:
        return {"queueing_rho_recomputed": False}
    if exp_rho >= 1.0:
        return {
            "queueing_overloaded_safe": bool(
                out["stability"] == "UNSTABLE_OVERLOADED"
                and out["erlang_c_prob_wait"] == 1.0
                and out["erlang_c_wq"] is None
                and out["kingman_wq"] is None
                and out["cliff_warning"] is True
            )
        }
    if out["erlang_c_wq"] is None or out["kingman_wq"] is None:
        return {"queueing_finite_waits": False}
    if lam == 0.0:
        exp_pw, exp_ewq, exp_kwq = 0.0, 0.0, 0.0
    else:
        # Independent direct recursive ratio Erlang-C (distinct from log-space lgamma!).
        a = lam / mu
        term = 1.0
        prefix = 1.0
        for k in range(1, c):
            term *= a / k
            prefix += term
        last = term * (a / c) / (1.0 - exp_rho)
        exp_pw = last / (prefix + last)
        exp_ewq = exp_pw / (c * mu - lam)
        exp_kwq = (exp_rho / (1.0 - exp_rho)) * (0.5 * (ca * ca + cs * cs)) / (c * mu)
    exp_warn = exp_rho >= 0.85
    exp_stab = "WARNING_CLIFF" if exp_warn else "STABLE"
    return {
        "queueing_rho_recomputed": True,
        "queueing_erlang_c_recomputed": bool(
            abs(float(out["erlang_c_prob_wait"]) - exp_pw) <= 1e-7
            and abs(float(out["erlang_c_wq"]) - exp_ewq) <= 1e-7 * max(1.0, abs(exp_ewq))
        ),
        "queueing_kingman_recomputed": bool(abs(float(out["kingman_wq"]) - exp_kwq) <= 1e-7 * max(1.0, abs(exp_kwq))),
        "queueing_stability_label": bool(out["stability"] == exp_stab and out["cliff_warning"] == exp_warn),
    }


def _verify_stability(spec: dict[str, Any], out: dict[str, Any], cert: dict[str, Any]) -> dict[str, bool]:
    expected = {"stability", "spectral_metric", "lyapunov_min_eig", "lyapunov_residual", "spd_certified"}
    if set(out) != expected:
        return {"stability_well_formed": False}
    if type(out["spd_certified"]) is not bool or type(out["spectral_metric"]) not in (int, float) or not math.isfinite(out["spectral_metric"]):
        return {"stability_well_formed": False}
    import numpy as np

    mat = np.asarray(spec["A"], dtype=np.float64)
    sys_mode = str(spec.get("system_mode", "continuous"))
    eigs = np.linalg.eigvals(mat)
    if sys_mode == "continuous":
        exp_spec = float(np.max(np.real(eigs)))
        is_stable = exp_spec < -1e-12
        is_marginal = abs(exp_spec) <= 1e-12
    else:
        exp_spec = float(np.max(np.abs(eigs)))
        is_stable = exp_spec < 1.0 - 1e-12
        is_marginal = abs(exp_spec - 1.0) <= 1e-12
    exp_verdict = "ASYMPTOTICALLY_STABLE" if is_stable else ("MARGINAL" if is_marginal else "UNSTABLE")
    spec_ok = abs(float(out["spectral_metric"]) - exp_spec) <= 1e-7 * max(1.0, abs(exp_spec))
    verdict_ok = out["stability"] == exp_verdict

    if not is_stable:
        return {
            "spectral_metric_recomputed": bool(spec_ok),
            "stability_verdict": bool(verdict_ok),
            "lyapunov_absent_when_unstable": bool(
                out["lyapunov_min_eig"] is None and out["lyapunov_residual"] is None and out["spd_certified"] is False
            ),
        }

    P_raw = cert.get("lyapunov_P")
    if not isinstance(P_raw, list) or out["lyapunov_min_eig"] is None or out["lyapunov_residual"] is None:
        return {"lyapunov_present": False}
    P = np.asarray(P_raw, dtype=np.float64)
    dim = mat.shape[0]
    if P.shape != (dim, dim) or not np.all(np.isfinite(P)):
        return {"lyapunov_shape": False}
    sym_err = float(np.linalg.norm(P - P.T, ord="fro"))
    eye = np.eye(dim, dtype=np.float64)
    res_mat = (mat.T @ P + P @ mat + eye) if sys_mode == "continuous" else (mat.T @ P @ mat - P + eye)
    rec_res = float(np.linalg.norm(res_mat, ord="fro"))
    # Independent SPD check via Cholesky decomposition (distinct from solver's eigvalsh).
    try:
        np.linalg.cholesky(0.5 * (P + P.T))
        chol_ok = True
    except np.linalg.LinAlgError:
        chol_ok = False
    rec_min_eig = float(np.min(np.linalg.eigvalsh(0.5 * (P + P.T))))
    exp_spd = bool(chol_ok and rec_min_eig > 0.0 and rec_res <= 1e-6)
    return {
        "spectral_metric_recomputed": bool(spec_ok),
        "stability_verdict": bool(verdict_ok),
        "lyapunov_symmetric_and_residual": bool(
            sym_err <= 1e-7 and abs(float(out["lyapunov_residual"]) - rec_res) <= 1e-7 * max(1.0, rec_res)
        ),
        "lyapunov_spd_cholesky": bool(
            chol_ok == out["spd_certified"]
            and out["spd_certified"] == exp_spd
            and abs(float(out["lyapunov_min_eig"]) - rec_min_eig) <= 1e-7 * max(1.0, abs(rec_min_eig))
        ),
    }


def verify_dynamical_queueing_result(data: dict[str, Any], output: Any, cert: Any) -> dict[str, bool]:
    """Independent verifier for SDE twin, queueing cliff, and Lyapunov stability."""
    try:
        if not isinstance(data, dict) or not isinstance(output, dict) or not isinstance(cert, dict):
            return {"well_formed": False}
        mode = data.get("mode")
        spec = data.get("spec")
        if not isinstance(spec, dict):
            return {"spec_valid": False}
        if mode == "sde":
            return _verify_sde(spec, output)
        if mode == "queueing":
            return _verify_queueing(spec, output)
        if mode == "stability":
            return _verify_stability(spec, output, cert)
        return {"mode_valid": False}
    except Exception:
        return {"well_formed": False}
