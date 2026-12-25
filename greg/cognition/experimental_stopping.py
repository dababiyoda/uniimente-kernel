"""Scientific Organ #28: Cost-Normalized BOED, Wald SPRT, Secretary DP & Gittins Index DP.

Third-party numerical packages (``numpy``, ``scipy``) are imported lazily inside functions
so missing optional wheels abstain cleanly with ``DEPENDENCY_UNAVAILABLE``.
No files, network, subprocesses, or external authority are touched.
"""
from __future__ import annotations

import math
from typing import Any

_MAX_HYPOTHESES = 32
_MAX_OUTCOMES = 32
_MAX_EXPERIMENTS = 64
_MAX_OBS = 5000
_MAX_SECRETARY_N = 200
_MAX_GITTINS_ARMS = 16
_MAX_GITTINS_HORIZON = 40


def _dep_abstain(pkg: str, *, reason: str | None = None) -> dict[str, Any]:
    msg = reason or f"DEPENDENCY_UNAVAILABLE: {pkg}"
    return {
        "output": None,
        "certificate": {
            "reason": "DEPENDENCY_UNAVAILABLE",
            "missing_dependency": pkg,
            "authority_created": False,
        },
        "status": "ABSTAIN",
        "abstention_state": "DEPENDENCY_UNAVAILABLE",
        "missing": [msg],
        "authority_created": False,
    }


def _abstain(reason: str, *, state: str = "UNRESOLVED_ABSTAIN") -> dict[str, Any]:
    return {
        "output": None,
        "certificate": {"reason": reason, "authority_created": False},
        "status": "ABSTAIN",
        "abstention_state": state,
        "missing": [reason],
        "authority_created": False,
    }


def _is_finite_num(v: Any) -> bool:
    return type(v) in (int, float) and math.isfinite(v) and -1e12 <= float(v) <= 1e12


# ------------------------------------------------------------------ 1. Cost-normalized BOED (EIG / cost)
def _entropy_bits(probs: list[float]) -> float:
    h = 0.0
    for p in probs:
        if p > 0.0:
            h -= p * math.log2(p)
    return h


def boed_next_experiment(prior: list[float], experiments: list[dict[str, Any]]) -> dict[str, Any]:
    """Select experiment maximizing Expected Information Gain (bits) per unit cost."""
    try:
        import numpy as np
        from scipy.special import xlogy
    except ImportError as exc:
        return _dep_abstain(exc.name or "scipy")

    if (
        not isinstance(prior, (list, tuple))
        or not (2 <= len(prior) <= _MAX_HYPOTHESES)
        or any(not _is_finite_num(p) or float(p) < 0.0 for p in prior)
    ):
        return _abstain("prior must have 2..32 non-negative probabilities")
    p_arr = np.asarray([float(p) for p in prior], dtype=np.float64)
    if abs(float(np.sum(p_arr)) - 1.0) > 1e-6:
        return _abstain("prior must sum to 1.0")

    if not isinstance(experiments, (list, tuple)) or not (1 <= len(experiments) <= _MAX_EXPERIMENTS):
        return _abstain("experiments must be a non-empty list (<= 64)")

    inv_ln2 = 1.0 / math.log(2.0)
    h_prior = float(-np.sum(xlogy(p_arr, p_arr)) * inv_ln2)
    h_len = len(prior)
    ranked: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for exp in experiments:
        if not isinstance(exp, dict):
            return _abstain("each experiment must be a dict")
        exp_id = exp.get("id")
        cost = exp.get("cost")
        lik = exp.get("likelihoods")
        if (
            not isinstance(exp_id, str) or not exp_id or exp_id in seen_ids
            or not _is_finite_num(cost) or float(cost) <= 0.0
            or not isinstance(lik, (list, tuple)) or len(lik) != h_len
        ):
            return _abstain("invalid experiment id, non-positive cost, or likelihood row count mismatch")
        seen_ids.add(exp_id)
        n_o: int | None = None
        rows: list[list[float]] = []
        for row in lik:
            if not isinstance(row, (list, tuple)) or not (2 <= len(row) <= _MAX_OUTCOMES):
                return _abstain("each likelihood row must have 2..32 outcomes")
            if n_o is None:
                n_o = len(row)
            elif len(row) != n_o:
                return _abstain("likelihood rows must be rectangular")
            if any(not _is_finite_num(v) or float(v) < 0.0 for v in row):
                return _abstain("likelihood entries must be non-negative finite numbers")
            rf = [float(v) for v in row]
            if abs(sum(rf) - 1.0) > 1e-6:
                return _abstain(f"likelihood row for {exp_id!r} must sum to 1.0")
            rows.append(rf)
        L = np.asarray(rows, dtype=np.float64)  # (H, O)
        p_o = p_arr @ L  # (O,)
        cond_h = 0.0
        for o_idx in range(L.shape[1]):
            po = float(p_o[o_idx])
            if po > 1e-15:
                post = (p_arr * L[:, o_idx]) / po
                cond_h += po * float(-np.sum(xlogy(post, post)) * inv_ln2)
        eig = max(0.0, h_prior - cond_h)
        cost_f = float(cost)
        ranked.append({
            "id": exp_id,
            "cost": cost_f,
            "eig_bits": float(eig),
            "eig_per_cost": float(eig / cost_f),
        })

    ranked.sort(key=lambda d: (-d["eig_per_cost"], -d["eig_bits"], d["id"]))
    best = ranked[0]
    output = {
        "mode": "boed",
        "best_id": best["id"],
        "eig_bits": best["eig_bits"],
        "eig_per_cost": best["eig_per_cost"],
        "prior_entropy_bits": h_prior,
    }
    certificate = {
        "mode": "boed",
        "ranked": ranked,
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


def verify_boed(spec: dict[str, Any], output: dict[str, Any], cert: dict[str, Any]) -> dict[str, bool]:
    req = {"mode", "best_id", "eig_bits", "eig_per_cost", "prior_entropy_bits"}
    if not isinstance(output, dict) or set(output) != req or output.get("mode") != "boed":
        return {"shape": False}
    if not isinstance(output["best_id"], str) or any(
        not _is_finite_num(output[k]) for k in ("eig_bits", "eig_per_cost", "prior_entropy_bits")
    ):
        return {"types": False}
    prior = spec.get("prior")
    experiments = spec.get("experiments")
    if (
        not isinstance(prior, list) or not isinstance(experiments, list)
        or not (2 <= len(prior) <= _MAX_HYPOTHESES) or not experiments
        or any(not _is_finite_num(p) or float(p) < 0.0 for p in prior)
    ):
        return {"inputs": False}
    pf = [float(p) for p in prior]
    if abs(sum(pf) - 1.0) > 1e-6:
        return {"prior_sum": False}

    # Independent pure-Python Bayes rule recomputation.
    h_prior = _entropy_bits(pf)
    scored: list[tuple[float, float, str]] = []
    for exp in experiments:
        if not isinstance(exp, dict):
            return {"exp_shape": False}
        eid = exp.get("id")
        cost = exp.get("cost")
        lik = exp.get("likelihoods")
        if not isinstance(eid, str) or not _is_finite_num(cost) or float(cost) <= 0.0 or not isinstance(lik, list) or len(lik) != len(pf):
            return {"exp_valid": False}
        n_o = len(lik[0]) if lik and isinstance(lik[0], list) else 0
        if n_o < 2:
            return {"lik_shape": False}
        cond_h = 0.0
        for o in range(n_o):
            po = sum(pf[h] * float(lik[h][o]) for h in range(len(pf)))
            if po > 1e-15:
                post = [(pf[h] * float(lik[h][o])) / po for h in range(len(pf))]
                cond_h += po * _entropy_bits(post)
        eig = max(0.0, h_prior - cond_h)
        scored.append((eig / float(cost), eig, eid))
    scored.sort(key=lambda t: (-t[0], -t[1], t[2]))
    best_epc, best_eig, best_id = scored[0]
    return {
        "best_id_exact": output["best_id"] == best_id,
        "eig_exact": math.isclose(float(output["eig_bits"]), best_eig, rel_tol=1e-6, abs_tol=1e-8),
        "eig_per_cost_exact": math.isclose(float(output["eig_per_cost"]), best_epc, rel_tol=1e-6, abs_tol=1e-8),
        "prior_entropy_exact": math.isclose(float(output["prior_entropy_bits"]), h_prior, rel_tol=1e-6, abs_tol=1e-8),
    }


# ------------------------------------------------------------------ 2. Wald SPRT (Bernoulli & Gaussian)
def wald_sprt(
    observations: list[float],
    p0: float,
    p1: float,
    *,
    alpha: float = 0.05,
    beta: float = 0.05,
    sigma: float | None = None,
) -> dict[str, Any]:
    """Exact Wald Sequential Probability Ratio Test for Bernoulli or known-variance Gaussian."""
    try:
        import numpy as np
        from scipy.special import logsumexp
    except ImportError as exc:
        return _dep_abstain(exc.name or "scipy")
    _ = (np, logsumexp)  # Verified available for scipy-backed statistical organ contract.

    if not isinstance(observations, (list, tuple)) or not (1 <= len(observations) <= _MAX_OBS):
        return _abstain("observations must be a list of length 1..5000")
    if (
        not _is_finite_num(alpha) or not _is_finite_num(beta)
        or not (0.0 < float(alpha) < 1.0) or not (0.0 < float(beta) < 1.0)
        or float(alpha) + float(beta) >= 1.0
    ):
        return _abstain("alpha, beta must be in (0, 1) with alpha + beta < 1")
    if not _is_finite_num(p0) or not _is_finite_num(p1) or float(p0) == float(p1):
        return _abstain("p0 and p1 must be distinct finite numbers")

    p0_f, p1_f = float(p0), float(p1)
    upper = math.log((1.0 - float(beta)) / float(alpha))
    lower = math.log(float(beta) / (1.0 - float(alpha)))

    if sigma is None:
        if not (0.0 < p0_f < 1.0) or not (0.0 < p1_f < 1.0):
            return _abstain("Bernoulli SPRT requires p0, p1 in (0, 1)")
        log_r1 = math.log(p1_f / p0_f)
        log_r0 = math.log((1.0 - p1_f) / (1.0 - p0_f))
        llr = 0.0
        decision = "CONTINUE"
        stop_index = -1
        for idx, x in enumerate(observations):
            if x not in (0, 1, 0.0, 1.0) or type(x) is bool:
                return _abstain("Bernoulli observations must be 0 or 1")
            llr += log_r1 if float(x) == 1.0 else log_r0
            if llr >= upper:
                decision = "ACCEPT_H1"
                stop_index = idx
                break
            if llr <= lower:
                decision = "ACCEPT_H0"
                stop_index = idx
                break
        model = "bernoulli"
    else:
        if not _is_finite_num(sigma) or float(sigma) <= 0.0:
            return _abstain("Gaussian SPRT requires sigma > 0")
        sig2 = float(sigma) ** 2
        delta = p1_f - p0_f
        mid = 0.5 * (p0_f + p1_f)
        llr = 0.0
        decision = "CONTINUE"
        stop_index = -1
        for idx, x in enumerate(observations):
            if not _is_finite_num(x):
                return _abstain("non-finite Gaussian observation")
            llr += (delta / sig2) * (float(x) - mid)
            if llr >= upper:
                decision = "ACCEPT_H1"
                stop_index = idx
                break
            if llr <= lower:
                decision = "ACCEPT_H0"
                stop_index = idx
                break
        model = "gaussian"

    output = {
        "mode": "sprt",
        "decision": decision,
        "stop_index": int(stop_index),
        "llr": float(llr),
        "upper_bound": float(upper),
        "lower_bound": float(lower),
    }
    certificate = {
        "mode": "sprt",
        "model": model,
        "alpha": float(alpha),
        "beta": float(beta),
        "p0": p0_f,
        "p1": p1_f,
        "sigma": float(sigma) if sigma is not None else None,
        "n_observations": len(observations),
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


def verify_sprt(spec: dict[str, Any], output: dict[str, Any], cert: dict[str, Any]) -> dict[str, bool]:
    req = {"mode", "decision", "stop_index", "llr", "upper_bound", "lower_bound"}
    if not isinstance(output, dict) or set(output) != req or output.get("mode") != "sprt":
        return {"shape": False}
    if (
        output["decision"] not in ("ACCEPT_H1", "ACCEPT_H0", "CONTINUE")
        or type(output["stop_index"]) is not int
        or any(not _is_finite_num(output[k]) for k in ("llr", "upper_bound", "lower_bound"))
    ):
        return {"types": False}
    obs = spec.get("observations")
    p0, p1 = spec.get("p0"), spec.get("p1")
    alpha = spec.get("alpha", 0.05)
    beta = spec.get("beta", 0.05)
    sigma = spec.get("sigma")
    if not isinstance(obs, list) or not obs or not _is_finite_num(p0) or not _is_finite_num(p1):
        return {"inputs": False}
    upper_re = math.log((1.0 - float(beta)) / float(alpha))
    lower_re = math.log(float(beta) / (1.0 - float(alpha)))
    llr = 0.0
    dec_re = "CONTINUE"
    idx_re = -1
    for i, x in enumerate(obs):
        if sigma is None:
            if x not in (0, 1, 0.0, 1.0) or type(x) is bool:
                return {"obs_binary": False}
            llr += math.log(float(p1) / float(p0)) if float(x) == 1.0 else math.log((1.0 - float(p1)) / (1.0 - float(p0)))
        else:
            llr += ((float(p1) - float(p0)) / (float(sigma) ** 2)) * (float(x) - 0.5 * (float(p0) + float(p1)))
        if llr >= upper_re:
            dec_re = "ACCEPT_H1"
            idx_re = i
            break
        if llr <= lower_re:
            dec_re = "ACCEPT_H0"
            idx_re = i
            break
    return {
        "decision_exact": output["decision"] == dec_re,
        "stop_index_exact": output["stop_index"] == idx_re,
        "llr_exact": math.isclose(float(output["llr"]), llr, rel_tol=1e-6, abs_tol=1e-8),
        "upper_bound_exact": math.isclose(float(output["upper_bound"]), upper_re, rel_tol=1e-6, abs_tol=1e-8),
        "lower_bound_exact": math.isclose(float(output["lower_bound"]), lower_re, rel_tol=1e-6, abs_tol=1e-8),
    }


# ------------------------------------------------------------------ 3. Secretary DP & Gittins index DP
def _secretary_dp(n: int) -> tuple[int, float]:
    """Exact finite-n Secretary DP returning (0-based threshold_r, optimal win_prob)."""
    if n == 1:
        return 0, 1.0
    # V[k] = optimal win prob starting at 1-indexed position k (1 <= k <= n).
    V = [0.0] * (n + 2)
    V[n] = 1.0 / n
    threshold_1based = n
    for k in range(n - 1, 0, -1):
        accept_prob = k / n
        cont_prob = V[k + 1]
        if accept_prob >= cont_prob:
            V[k] = ((k - 1) / k) * cont_prob + (1.0 / k) * accept_prob
            threshold_1based = k
        else:
            V[k] = cont_prob
    return threshold_1based - 1, float(V[1])


def secretary_stop(values: list[float]) -> dict[str, Any]:
    """Apply exact finite-n Secretary optimal stopping DP threshold to an arrival stream."""
    if (
        not isinstance(values, (list, tuple))
        or not (1 <= len(values) <= _MAX_SECRETARY_N)
        or any(not _is_finite_num(v) for v in values)
    ):
        return _abstain("values must be 1..200 finite numbers")
    vf = [float(v) for v in values]
    n = len(vf)
    threshold_r, win_prob = _secretary_dp(n)
    best_seen = max(vf[:threshold_r]) if threshold_r > 0 else float("-inf")
    picked_index = n - 1
    for i in range(threshold_r, n):
        if vf[i] > best_seen:
            picked_index = i
            break
    picked_value = vf[picked_index]
    output = {
        "mode": "secretary",
        "n": n,
        "threshold_r": int(threshold_r),
        "picked_index": int(picked_index),
        "picked_value": float(picked_value),
        "win_prob": float(win_prob),
    }
    certificate = {
        "mode": "secretary",
        "n": n,
        "threshold_r": int(threshold_r),
        "best_seen_in_sample": None if threshold_r == 0 else float(best_seen),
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


def verify_secretary(spec: dict[str, Any], output: dict[str, Any], cert: dict[str, Any]) -> dict[str, bool]:
    req = {"mode", "n", "threshold_r", "picked_index", "picked_value", "win_prob"}
    if not isinstance(output, dict) or set(output) != req or output.get("mode") != "secretary":
        return {"shape": False}
    values = spec.get("values")
    if (
        not isinstance(values, list) or not (1 <= len(values) <= _MAX_SECRETARY_N)
        or any(not _is_finite_num(v) for v in values)
        or any(type(output[k]) is not int for k in ("n", "threshold_r", "picked_index"))
        or any(not _is_finite_num(output[k]) for k in ("picked_value", "win_prob"))
    ):
        return {"types": False}
    vf = [float(v) for v in values]
    n = len(vf)
    # Independent DP check.
    v_next = 1.0 / n
    r_1based = n
    for k in range(n - 1, 0, -1):
        if k / n >= v_next:
            v_cur = ((k - 1) / k) * v_next + (1.0 / k) * (k / n)
            r_1based = k
        else:
            v_cur = v_next
        v_next = v_cur
    r_re = r_1based - 1 if n > 1 else 0
    win_re = 1.0 if n == 1 else v_next
    best_seen = max(vf[:r_re]) if r_re > 0 else float("-inf")
    pick_re = n - 1
    for i in range(r_re, n):
        if vf[i] > best_seen:
            pick_re = i
            break
    return {
        "n_exact": output["n"] == n,
        "threshold_exact": output["threshold_r"] == r_re,
        "picked_index_exact": output["picked_index"] == pick_re,
        "picked_value_exact": math.isclose(float(output["picked_value"]), vf[pick_re], rel_tol=1e-7, abs_tol=1e-9),
        "win_prob_exact": math.isclose(float(output["win_prob"]), win_re, rel_tol=1e-7, abs_tol=1e-9),
    }


def _gittins_gap(a0: float, b0: float, gamma: float, horizon: int, lam: float) -> float:
    """Return continue_value(0,0; lam) - lam/(1-gamma) via finite-horizon backward DP."""
    inv_1mg = 1.0 / (1.0 - gamma)
    retire = lam * inv_1mg
    w_next = [max((a0 + s) / (a0 + b0 + horizon), lam) * inv_1mg for s in range(horizon + 1)]
    for t in range(horizon - 1, 0, -1):
        w_cur = [0.0] * (t + 1)
        denom = a0 + b0 + t
        for s in range(t + 1):
            p = (a0 + s) / denom
            cont = p * (1.0 + gamma * w_next[s + 1]) + (1.0 - p) * (gamma * w_next[s])
            w_cur[s] = cont if cont >= retire else retire
        w_next = w_cur
    p0 = a0 / (a0 + b0)
    cont0 = p0 * (1.0 + gamma * w_next[1]) + (1.0 - p0) * (gamma * w_next[0])
    return cont0 - retire


def gittins_index_bernoulli(
    arms: list[list[float]],
    *,
    gamma: float = 0.9,
    horizon: int = 20,
) -> dict[str, Any]:
    """Compute discounted Bernoulli Gittins indices via retirement-value DP & bisection."""
    try:
        import numpy as np
        from scipy.optimize import brentq
    except ImportError as exc:
        return _dep_abstain(exc.name or "scipy")
    _ = np

    if not isinstance(arms, (list, tuple)) or not (1 <= len(arms) <= _MAX_GITTINS_ARMS):
        return _abstain("arms must be 1..16 [alpha, beta] pairs")
    if not _is_finite_num(gamma) or not (0.0 < float(gamma) < 1.0):
        return _abstain("gamma must be in (0, 1)")
    if type(horizon) is not int or not (2 <= horizon <= _MAX_GITTINS_HORIZON):
        return _abstain("horizon must be an integer in [2, 40]")

    parsed: list[tuple[float, float]] = []
    for arm in arms:
        if not isinstance(arm, (list, tuple)) or len(arm) != 2:
            return _abstain("each arm must be [alpha, beta]")
        a, b = arm
        if not _is_finite_num(a) or not _is_finite_num(b) or float(a) <= 0.0 or float(b) <= 0.0:
            return _abstain("arm Beta parameters must be strictly positive")
        parsed.append((float(a), float(b)))

    gamma_f = float(gamma)
    indices: list[float] = []
    residuals: list[float] = []
    for a0, b0 in parsed:
        lo = a0 / (a0 + b0)
        hi = 1.0
        g_lo = _gittins_gap(a0, b0, gamma_f, horizon, lo)
        g_hi = _gittins_gap(a0, b0, gamma_f, horizon, hi)
        if g_lo <= 0.0:
            idx = lo
        elif g_hi >= 0.0:
            idx = hi
        else:
            idx = float(brentq(lambda lam: _gittins_gap(a0, b0, gamma_f, horizon, lam), lo, hi, xtol=1e-11))
        indices.append(idx)
        residuals.append(abs(_gittins_gap(a0, b0, gamma_f, horizon, idx)))

    best_arm = max(range(len(indices)), key=lambda i: (indices[i], -i))
    output = {
        "mode": "gittins",
        "best_arm": int(best_arm),
        "indices": indices,
        "best_index_value": float(indices[best_arm]),
        "bellman_residual": float(residuals[best_arm]),
    }
    certificate = {
        "mode": "gittins",
        "gamma": gamma_f,
        "horizon": horizon,
        "residuals": residuals,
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


def verify_gittins(spec: dict[str, Any], output: dict[str, Any], cert: dict[str, Any]) -> dict[str, bool]:
    req = {"mode", "best_arm", "indices", "best_index_value", "bellman_residual"}
    if not isinstance(output, dict) or set(output) != req or output.get("mode") != "gittins":
        return {"shape": False}
    arms = spec.get("arms")
    gamma = spec.get("gamma", 0.9)
    horizon = spec.get("horizon", 20)
    if (
        not isinstance(arms, list) or not (1 <= len(arms) <= _MAX_GITTINS_ARMS)
        or not _is_finite_num(gamma) or not (0.0 < float(gamma) < 1.0)
        or type(horizon) is not int or not (2 <= horizon <= _MAX_GITTINS_HORIZON)
        or type(output["best_arm"]) is not int
        or not isinstance(output["indices"], list) or len(output["indices"]) != len(arms)
        or any(not _is_finite_num(v) or not (0.0 <= float(v) <= 1.0) for v in output["indices"])
        or not _is_finite_num(output["best_index_value"])
        or not _is_finite_num(output["bellman_residual"])
    ):
        return {"types": False}

    # Independent pure-Python Bellman fixed-point residual check on every arm.
    resids: list[float] = []
    for arm, idx_val in zip(arms, output["indices"]):
        if not isinstance(arm, list) or len(arm) != 2 or not _is_finite_num(arm[0]) or not _is_finite_num(arm[1]):
            return {"arms_valid": False}
        resids.append(abs(_gittins_gap(float(arm[0]), float(arm[1]), float(gamma), horizon, float(idx_val))))
    best_arm_re = max(range(len(arms)), key=lambda i: (float(output["indices"][i]), -i))
    return {
        "bellman_fixed_point": all(r <= 1e-6 for r in resids),
        "best_arm_exact": output["best_arm"] == best_arm_re,
        "best_index_exact": math.isclose(
            float(output["best_index_value"]), float(output["indices"][best_arm_re]), rel_tol=1e-7, abs_tol=1e-9
        ),
        "residual_exact": math.isclose(
            float(output["bellman_residual"]), resids[best_arm_re], rel_tol=1e-5, abs_tol=1e-12
        ),
    }


def optimal_stopping(spec: dict[str, Any]) -> dict[str, Any]:
    """Dispatch Secretary DP or Gittins index DP."""
    if not isinstance(spec, dict):
        return _abstain("spec must be a dict")
    sub = spec.get("submode")
    if sub == "secretary":
        return secretary_stop(spec.get("values"))
    if sub == "gittins":
        return gittins_index_bernoulli(
            spec.get("arms"),
            gamma=spec.get("gamma", 0.9),
            horizon=spec.get("horizon", 20),
        )
    return _abstain(f"unsupported optimal_stopping submode: {sub!r}")


def design_experimental_stopping(mode: str, spec: dict[str, Any]) -> dict[str, Any]:
    """Dispatch helper for #28 BOED, Wald SPRT, Secretary DP, and Gittins DP."""
    if not isinstance(spec, dict):
        return _abstain("spec must be a dict")
    if mode == "boed":
        return boed_next_experiment(spec.get("prior"), spec.get("experiments"))
    if mode == "sprt":
        return wald_sprt(
            spec.get("observations"),
            spec.get("p0"),
            spec.get("p1"),
            alpha=spec.get("alpha", 0.05),
            beta=spec.get("beta", 0.05),
            sigma=spec.get("sigma"),
        )
    if mode == "secretary":
        return secretary_stop(spec.get("values"))
    if mode == "gittins":
        return gittins_index_bernoulli(
            spec.get("arms"),
            gamma=spec.get("gamma", 0.9),
            horizon=spec.get("horizon", 20),
        )
    if mode == "optimal_stopping":
        return optimal_stopping(spec)
    return _abstain(f"unsupported experimental_stopping mode: {mode!r}")
