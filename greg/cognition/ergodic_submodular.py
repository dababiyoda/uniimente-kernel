"""Scientific Organ #25: Ergodic / Fractional-Kelly Sizing, Rockafellar-Uryasev LP CVaR & Submodular CELF.

All third-party numerical packages (``numpy``, ``scipy``) are lazily imported inside functions
so missing optional wheels abstain cleanly with ``DEPENDENCY_UNAVAILABLE``.
No files, network, subprocesses, or external authority are touched.
"""
from __future__ import annotations

import heapq
import math
from typing import Any

_MAX_OUTCOMES = 1000
_MAX_SCENARIOS = 500
_MAX_ASSETS = 64
_MAX_SETS = 200
_MAX_ELEMENTS = 2000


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


# ------------------------------------------------------------------ 1. Ergodic / Fractional-Kelly
def _log_growth(f: float, outcomes: list[float], probs: list[float]) -> float:
    acc = 0.0
    for r, p in zip(outcomes, probs):
        if p > 0.0:
            w = 1.0 + f * r
            if w <= 0.0:
                return float("-inf")
            acc += p * math.log(w)
    return acc


def _log_growth_deriv(f: float, outcomes: list[float], probs: list[float]) -> float:
    acc = 0.0
    for r, p in zip(outcomes, probs):
        if p > 0.0:
            acc += p * r / (1.0 + f * r)
    return acc


def ergodic_kelly_size(
    outcomes: list[float],
    probs: list[float],
    *,
    fraction: float = 0.5,
    max_leverage: float = 1.0,
    ruin_floor: float = -0.999,
) -> dict[str, Any]:
    """Compute time-average ergodic / fractional-Kelly stake, rejecting ruin-exposed bets."""
    try:
        from scipy import optimize as sp_opt
    except ImportError as exc:
        return _dep_abstain(exc.name or "scipy")

    if (
        not isinstance(outcomes, (list, tuple))
        or not isinstance(probs, (list, tuple))
        or len(outcomes) != len(probs)
        or not (2 <= len(outcomes) <= _MAX_OUTCOMES)
        or any(not _is_finite_num(v) for v in outcomes)
        or any(not _is_finite_num(p) or float(p) < 0.0 for p in probs)
    ):
        return _abstain("outcomes and probs must be equal-length finite lists in [2, 1000]")
    if (
        not _is_finite_num(fraction) or not (0.0 < float(fraction) <= 1.0)
        or not _is_finite_num(max_leverage) or float(max_leverage) <= 0.0
        or not _is_finite_num(ruin_floor) or not (-1.0 < float(ruin_floor) < 0.0)
    ):
        return _abstain("invalid fraction, max_leverage, or ruin_floor")

    ov = [float(v) for v in outcomes]
    pv = [float(p) for p in probs]
    p_sum = sum(pv)
    if abs(p_sum - 1.0) > 1e-6:
        return _abstain(f"probabilities must sum to 1.0 (got {p_sum})")

    frac_f = float(fraction)
    max_lev = float(max_leverage)
    floor_f = float(ruin_floor)
    ensemble_ev = sum(p * r for r, p in zip(ov, pv))
    pos_outcomes = [r for r, p in zip(ov, pv) if p > 0.0]
    min_r = min(pos_outcomes)
    reject_ruin = bool(min_r <= -1.0)

    if reject_ruin:
        f_star = 0.0
        g_star = 0.0
        f_rec = 0.0
        g_rec = 0.0
        f_cap = 0.0
        full_growth: float | None = None
    else:
        f_cap = max_lev if min_r >= 0.0 else min(max_lev, floor_f / min_r)
        if f_cap <= 0.0 or ensemble_ev <= 0.0:
            f_star = 0.0
            g_star = 0.0
        elif _log_growth_deriv(f_cap, ov, pv) >= 0.0:
            f_star = f_cap
            g_star = _log_growth(f_star, ov, pv)
        else:
            res = sp_opt.minimize_scalar(
                lambda f: -_log_growth(f, ov, pv),
                bounds=(0.0, f_cap),
                method="bounded",
                options={"xatol": 1e-12},
            )
            f_star = float(res.x)
            # Bisection polish on strictly decreasing g'(f) for crisp KKT accuracy.
            lo, hi = 0.0, f_cap
            for _ in range(80):
                mid = 0.5 * (lo + hi)
                if _log_growth_deriv(mid, ov, pv) > 0.0:
                    lo = mid
                else:
                    hi = mid
            f_bisect = 0.5 * (lo + hi)
            g_opt = _log_growth(f_star, ov, pv)
            g_bis = _log_growth(f_bisect, ov, pv)
            if g_bis >= g_opt:
                f_star = f_bisect
                g_star = g_bis
            else:
                g_star = g_opt
            if g_star <= 0.0:
                f_star = 0.0
                g_star = 0.0
        f_rec = frac_f * f_star
        g_rec = _log_growth(f_rec, ov, pv)
        full_growth = _log_growth(max_lev, ov, pv) if 1.0 + max_lev * min_r > 0.0 else None

    output = {
        "mode": "ergodic_kelly",
        "f_star": float(f_star),
        "f_recommended": float(f_rec),
        "time_avg_growth": float(g_star),
        "recommended_growth": float(g_rec),
        "ensemble_ev": float(ensemble_ev),
        "reject_ruin": reject_ruin,
    }
    certificate = {
        "mode": "ergodic_kelly",
        "fraction": frac_f,
        "max_leverage": max_lev,
        "ruin_floor": floor_f,
        "min_outcome": float(min_r),
        "f_cap": float(f_cap),
        "full_leverage_growth": float(full_growth) if full_growth is not None and math.isfinite(full_growth) else None,
        "kkt_deriv": float(_log_growth_deriv(f_star, ov, pv)) if not reject_ruin else None,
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


def verify_ergodic_kelly(spec: dict[str, Any], output: dict[str, Any], cert: dict[str, Any]) -> dict[str, bool]:
    req = {
        "mode", "f_star", "f_recommended", "time_avg_growth",
        "recommended_growth", "ensemble_ev", "reject_ruin",
    }
    if not isinstance(output, dict) or set(output) != req or output.get("mode") != "ergodic_kelly":
        return {"shape": False}
    if type(output["reject_ruin"]) is not bool or any(
        not _is_finite_num(output[k]) for k in req - {"mode", "reject_ruin"}
    ):
        return {"types": False}
    outcomes = spec.get("outcomes")
    probs = spec.get("probs")
    frac = spec.get("fraction", 0.5)
    max_lev = spec.get("max_leverage", 1.0)
    ruin_floor = spec.get("ruin_floor", -0.999)
    if (
        not isinstance(outcomes, list) or not isinstance(probs, list) or len(outcomes) != len(probs)
        or not (2 <= len(outcomes) <= _MAX_OUTCOMES)
        or any(not _is_finite_num(v) for v in outcomes)
        or any(not _is_finite_num(p) or float(p) < 0.0 for p in probs)
        or not _is_finite_num(frac) or not _is_finite_num(max_lev) or not _is_finite_num(ruin_floor)
    ):
        return {"inputs": False}
    ov = [float(v) for v in outcomes]
    pv = [float(p) for p in probs]
    if abs(sum(pv) - 1.0) > 1e-6:
        return {"probs_sum": False}

    ev_re = sum(p * r for r, p in zip(ov, pv))
    min_r = min(r for r, p in zip(ov, pv) if p > 0.0)
    ruin_re = bool(min_r <= -1.0)
    f_star = float(output["f_star"])
    f_rec = float(output["f_recommended"])
    g_star = float(output["time_avg_growth"])
    g_rec = float(output["recommended_growth"])

    if ruin_re:
        return {
            "ev_match": math.isclose(float(output["ensemble_ev"]), ev_re, rel_tol=1e-6, abs_tol=1e-9),
            "ruin_flag": output["reject_ruin"] is True,
            "zero_stake_on_ruin": f_star == 0.0 and f_rec == 0.0 and g_star == 0.0 and g_rec == 0.0,
        }

    f_cap = float(max_lev) if min_r >= 0.0 else min(float(max_lev), float(ruin_floor) / min_r)
    if not (0.0 <= f_star <= f_cap + 1e-9) or 1.0 + f_star * min_r <= 0.0:
        return {"ruin_safety": False}

    gp = _log_growth_deriv(f_star, ov, pv)
    if f_star <= 1e-10:
        kkt_ok = gp <= 1e-7
    elif abs(f_star - f_cap) <= 1e-9:
        kkt_ok = gp >= -1e-7
    else:
        kkt_ok = abs(gp) <= 1e-6

    return {
        "ev_match": math.isclose(float(output["ensemble_ev"]), ev_re, rel_tol=1e-6, abs_tol=1e-9),
        "ruin_flag": output["reject_ruin"] is False,
        "kkt_optimal": kkt_ok,
        "f_recommended_match": math.isclose(f_rec, float(frac) * f_star, rel_tol=1e-6, abs_tol=1e-9),
        "growth_match": math.isclose(g_star, _log_growth(f_star, ov, pv), rel_tol=1e-6, abs_tol=1e-9),
        "recommended_growth_match": math.isclose(g_rec, _log_growth(f_rec, ov, pv), rel_tol=1e-6, abs_tol=1e-9),
    }


# ------------------------------------------------------------------ 2. Rockafellar-Uryasev LP CVaR via HiGHS
def cvar_lp_optimize(
    returns_matrix: list[list[float]],
    *,
    alpha: float = 0.95,
    min_expected_return: float | None = None,
) -> dict[str, Any]:
    """Solve exact Rockafellar-Uryasev CVaR minimization LP via SciPy HiGHS with dual certificate."""
    try:
        import numpy as np
        from scipy.optimize import linprog
    except ImportError as exc:
        return _dep_abstain(exc.name or "scipy")

    if not isinstance(returns_matrix, (list, tuple)) or not (2 <= len(returns_matrix) <= _MAX_SCENARIOS):
        return _abstain("returns_matrix must have 2..500 scenarios")
    if not _is_finite_num(alpha) or not (0.0 < float(alpha) < 1.0):
        return _abstain("alpha must be in (0, 1)")
    if min_expected_return is not None and not _is_finite_num(min_expected_return):
        return _abstain("min_expected_return must be finite or None")

    n_assets: int | None = None
    rows: list[list[float]] = []
    for r in returns_matrix:
        if not isinstance(r, (list, tuple)) or not (2 <= len(r) <= _MAX_ASSETS):
            return _abstain("each scenario row must have 2..64 finite returns")
        if n_assets is None:
            n_assets = len(r)
        elif len(r) != n_assets:
            return _abstain("returns_matrix rows must have equal length")
        if any(not _is_finite_num(v) for v in r):
            return _abstain("non-finite return value")
        rows.append([float(v) for v in r])

    assert n_assets is not None
    R = np.asarray(rows, dtype=np.float64)
    S, N = R.shape
    alpha_f = float(alpha)
    tail_coeff = 1.0 / ((1.0 - alpha_f) * S)
    mean_ret = np.mean(R, axis=0)

    # Variables: [w_0..w_{N-1}, zeta, u_0..u_{S-1}]
    n_vars = N + 1 + S
    c = np.zeros(n_vars, dtype=np.float64)
    c[N] = 1.0
    c[N + 1 :] = tail_coeff

    n_ub = S + (1 if min_expected_return is not None else 0)
    A_ub = np.zeros((n_ub, n_vars), dtype=np.float64)
    b_ub = np.zeros(n_ub, dtype=np.float64)
    # -w^T r_s - zeta - u_s <= 0
    A_ub[:S, :N] = -R
    A_ub[:S, N] = -1.0
    A_ub[:S, N + 1 :] = -np.eye(S, dtype=np.float64)
    if min_expected_return is not None:
        A_ub[S, :N] = -mean_ret
        b_ub[S] = -float(min_expected_return)

    A_eq = np.zeros((1, n_vars), dtype=np.float64)
    A_eq[0, :N] = 1.0
    b_eq = np.array([1.0], dtype=np.float64)

    # No upper bounds needed (sum w == 1, w >= 0 implies w <= 1), keeping dual certificate clean.
    bounds = [(0.0, None)] * N + [(None, None)] + [(0.0, None)] * S
    res = linprog(c, A_ub=A_ub, b_ub=b_ub, A_eq=A_eq, b_eq=b_eq, bounds=bounds, method="highs")
    if not res.success or res.x is None:
        return _abstain(f"CVaR LP failed or infeasible: {res.message}")

    x = res.x
    w = [float(max(0.0, v)) for v in x[:N]]
    w_sum = sum(w)
    if w_sum <= 0.0:
        return _abstain("degenerate zero portfolio weights")
    zeta = float(x[N])
    u = np.maximum(0.0, -R @ np.asarray(w) - zeta)
    cvar_val = float(zeta + tail_coeff * np.sum(u))
    exp_ret = float(np.dot(mean_ret, np.asarray(w)))

    y_ub = np.asarray(res.ineqlin.marginals, dtype=np.float64) if res.ineqlin is not None else np.zeros(n_ub)
    y_eq = np.asarray(res.eqlin.marginals, dtype=np.float64) if res.eqlin is not None else np.zeros(1)
    dual_obj = float(np.dot(b_ub, y_ub) + np.dot(b_eq, y_eq))
    duality_gap = abs(cvar_val - dual_obj)

    output = {
        "mode": "cvar_lp",
        "weights": w,
        "var_zeta": zeta,
        "cvar": cvar_val,
        "expected_return": exp_ret,
        "duality_gap": float(duality_gap),
    }
    certificate = {
        "mode": "cvar_lp",
        "alpha": alpha_f,
        "min_expected_return": float(min_expected_return) if min_expected_return is not None else None,
        "dual_ineq": [float(v) for v in y_ub],
        "dual_eq": [float(v) for v in y_eq],
        "dual_objective": dual_obj,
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


def verify_cvar_lp(spec: dict[str, Any], output: dict[str, Any], cert: dict[str, Any]) -> dict[str, bool]:
    req = {"mode", "weights", "var_zeta", "cvar", "expected_return", "duality_gap"}
    if not isinstance(output, dict) or set(output) != req or output.get("mode") != "cvar_lp":
        return {"shape": False}
    returns_matrix = spec.get("returns_matrix")
    alpha = spec.get("alpha", 0.95)
    min_ret = spec.get("min_expected_return")
    if (
        not isinstance(returns_matrix, list) or not (2 <= len(returns_matrix) <= _MAX_SCENARIOS)
        or not _is_finite_num(alpha) or not (0.0 < float(alpha) < 1.0)
        or (min_ret is not None and not _is_finite_num(min_ret))
    ):
        return {"inputs": False}
    S = len(returns_matrix)
    N = len(returns_matrix[0]) if isinstance(returns_matrix[0], list) else 0
    if not (2 <= N <= _MAX_ASSETS) or any(
        not isinstance(row, list) or len(row) != N or any(not _is_finite_num(v) for v in row)
        for row in returns_matrix
    ):
        return {"matrix_shape": False}

    w = output.get("weights")
    if (
        not isinstance(w, list) or len(w) != N or any(not _is_finite_num(v) for v in w)
        or any(not _is_finite_num(output[k]) for k in ("var_zeta", "cvar", "expected_return", "duality_gap"))
    ):
        return {"types": False}
    wf = [float(v) for v in w]
    zeta = float(output["var_zeta"])
    tail_coeff = 1.0 / ((1.0 - float(alpha)) * S)

    # Pure-Python primal feasibility and CVaR recomputation.
    nonneg = all(v >= -1e-9 for v in wf)
    simplex = abs(sum(wf) - 1.0) <= 1e-6
    losses = [-sum(wf[j] * float(returns_matrix[s][j]) for j in range(N)) for s in range(S)]
    cvar_re = zeta + tail_coeff * sum(max(0.0, loss - zeta) for loss in losses)
    mean_r = [sum(float(returns_matrix[s][j]) for s in range(S)) / S for j in range(N)]
    exp_ret_re = sum(wf[j] * mean_r[j] for j in range(N))
    ret_ok = True if min_ret is None else (exp_ret_re >= float(min_ret) - 1e-6)

    # Pure-Python dual feasibility and strong duality check.
    y_ub = cert.get("dual_ineq")
    y_eq = cert.get("dual_eq")
    expected_nub = S + (1 if min_ret is not None else 0)
    if (
        not isinstance(y_ub, list) or len(y_ub) != expected_nub
        or not isinstance(y_eq, list) or len(y_eq) != 1
        or any(not _is_finite_num(v) for v in y_ub) or not _is_finite_num(y_eq[0])
    ):
        return {"dual_shape": False}
    yub = [float(v) for v in y_ub]
    yeq = float(y_eq[0])
    dual_sign_ok = all(v <= 1e-7 for v in yub)
    # Dual constraint for w_j >= 0: sum_s (-R[s,j])*yub[s] + (-mean_r[j]*yub[S] if min_ret) + yeq <= 0
    dual_w_ok = True
    for j in range(N):
        lhs = sum(-float(returns_matrix[s][j]) * yub[s] for s in range(S)) + yeq
        if min_ret is not None:
            lhs += -mean_r[j] * yub[S]
        if lhs > 1e-6:
            dual_w_ok = False
            break
    # Dual constraint for free zeta: sum_s (-1)*yub[s] == 1
    dual_zeta_ok = abs(-sum(yub[:S]) - 1.0) <= 1e-6
    # Dual constraint for u_s >= 0: -yub[s] <= tail_coeff
    dual_u_ok = all(-yub[s] <= tail_coeff + 1e-7 for s in range(S))
    dual_obj = yeq + (-float(min_ret) * yub[S] if min_ret is not None else 0.0)
    gap_re = abs(cvar_re - dual_obj)

    return {
        "primal_feasible": nonneg and simplex and ret_ok,
        "cvar_match": math.isclose(float(output["cvar"]), cvar_re, rel_tol=1e-6, abs_tol=1e-8),
        "expected_return_match": math.isclose(float(output["expected_return"]), exp_ret_re, rel_tol=1e-6, abs_tol=1e-8),
        "dual_feasible": dual_sign_ok and dual_w_ok and dual_zeta_ok and dual_u_ok,
        "strong_duality": gap_re <= 1e-6,
        "duality_gap_match": math.isclose(float(output["duality_gap"]), gap_re, rel_tol=1e-5, abs_tol=1e-8),
    }


# ------------------------------------------------------------------ 3. CELF lazy-greedy submodular maximization
def _parse_coverage(
    universe_sets: Any,
    weights: Any,
) -> tuple[list[frozenset[str]], dict[str, float]] | None:
    if not isinstance(universe_sets, (list, tuple)) or not (1 <= len(universe_sets) <= _MAX_SETS):
        return None
    sets_out: list[frozenset[str]] = []
    all_elems: set[str] = set()
    for raw in universe_sets:
        if not isinstance(raw, (list, tuple)):
            return None
        s: set[str] = set()
        for e in raw:
            if not isinstance(e, (str, int)):
                return None
            key = str(e)
            s.add(key)
            all_elems.add(key)
        sets_out.append(frozenset(s))
    if not all_elems or len(all_elems) > _MAX_ELEMENTS:
        return None
    if weights is None:
        w_map = {e: 1.0 for e in all_elems}
    elif isinstance(weights, dict):
        w_map = {}
        for e in all_elems:
            wv = weights.get(e, 1.0)
            if not _is_finite_num(wv) or float(wv) < 0.0:
                return None
            w_map[e] = float(wv)
    else:
        return None
    return sets_out, w_map


def submodular_lazy_greedy(
    universe_sets: list[list[Any]],
    budget_k: int,
    *,
    weights: dict[str, float] | None = None,
) -> dict[str, Any]:
    """CELF lazy-greedy monotone submodular weighted max-coverage with online (1-1/e) certificate."""
    parsed = _parse_coverage(universe_sets, weights)
    if parsed is None:
        return _abstain("invalid universe_sets or weights")
    sets, w_map = parsed
    m = len(sets)
    if type(budget_k) is not int or not (1 <= budget_k <= m):
        return _abstain(f"budget_k must be an integer in [1, {m}]")

    total_w = sum(w_map.values())
    if total_w <= 0.0:
        return _abstain("total universe weight must be positive")

    # Initialize max-heap for CELF: (-gain, index, last_step)
    heap: list[tuple[float, int, int]] = []
    for i, s in enumerate(sets):
        g = sum(w_map[e] for e in s)
        heapq.heappush(heap, (-g, i, -1))

    selected: list[int] = []
    selected_set: set[int] = set()
    covered: set[str] = set()
    cov_val = 0.0
    upper_candidates: list[float] = [total_w]

    # Step 0 online upper bound before any selection.
    gains0 = sorted((sum(w_map[e] for e in s) for s in sets), reverse=True)
    upper_candidates.append(sum(gains0[:budget_k]))

    for step in range(budget_k):
        while True:
            neg_g, idx, last_step = heapq.heappop(heap)
            if idx in selected_set:
                continue
            if last_step == step:
                gain = -neg_g
                selected.append(idx)
                selected_set.add(idx)
                covered |= sets[idx]
                cov_val += gain
                break
            fresh_gain = sum(w_map[e] for e in sets[idx] if e not in covered)
            heapq.heappush(heap, (-fresh_gain, idx, step))
        rem_gains = sorted(
            (sum(w_map[e] for e in sets[j] if e not in covered) for j in range(m) if j not in selected_set),
            reverse=True,
        )
        upper_candidates.append(cov_val + sum(rem_gains[:budget_k]))

    online_ub = min(upper_candidates)
    certified_ratio = 1.0 if online_ub <= 0.0 else min(1.0, cov_val / online_ub)

    output = {
        "mode": "submodular_greedy",
        "selected": selected,
        "coverage_value": float(cov_val),
        "online_upper_bound": float(online_ub),
        "certified_ratio": float(certified_ratio),
    }
    certificate = {
        "mode": "submodular_greedy",
        "budget_k": budget_k,
        "n_sets": m,
        "total_weight": float(total_w),
        "step_upper_bounds": [float(v) for v in upper_candidates],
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


def verify_submodular_greedy(spec: dict[str, Any], output: dict[str, Any], cert: dict[str, Any]) -> dict[str, bool]:
    req = {"mode", "selected", "coverage_value", "online_upper_bound", "certified_ratio"}
    if not isinstance(output, dict) or set(output) != req or output.get("mode") != "submodular_greedy":
        return {"shape": False}
    parsed = _parse_coverage(spec.get("universe_sets"), spec.get("weights"))
    k = spec.get("budget_k")
    if parsed is None or type(k) is not int:
        return {"inputs": False}
    sets, w_map = parsed
    m = len(sets)
    if not (1 <= k <= m):
        return {"budget": False}
    sel = output.get("selected")
    if (
        not isinstance(sel, list)
        or len(sel) != k
        or any(type(i) is not int or not (0 <= i < m) for i in sel)
        or len(set(sel)) != k
        or any(not _is_finite_num(output[key]) for key in ("coverage_value", "online_upper_bound", "certified_ratio"))
    ):
        return {"selection_valid": False}

    # Independently recompute coverage and Nemhauser-Wolsey online upper bound.
    total_w = sum(w_map.values())
    covered: set[str] = set()
    ub_cands = [total_w]
    gains0 = sorted((sum(w_map[e] for e in s) for s in sets), reverse=True)
    ub_cands.append(sum(gains0[:k]))
    chosen_so_far: set[int] = set()
    greedy_order_ok = True
    for idx in sel:
        best_gain = -1.0
        best_idx = -1
        for j in range(m):
            if j in chosen_so_far:
                continue
            g = sum(w_map[e] for e in sets[j] if e not in covered)
            if g > best_gain + 1e-12:
                best_gain = g
                best_idx = j
        if idx != best_idx:
            greedy_order_ok = False
        chosen_so_far.add(idx)
        covered |= sets[idx]
        cur_val = sum(w_map[e] for e in covered)
        rem = sorted(
            (sum(w_map[e] for e in sets[j] if e not in covered) for j in range(m) if j not in chosen_so_far),
            reverse=True,
        )
        ub_cands.append(cur_val + sum(rem[:k]))

    cov_re = sum(w_map[e] for e in covered)
    ub_re = min(ub_cands)
    ratio_re = 1.0 if ub_re <= 0.0 else min(1.0, cov_re / ub_re)
    return {
        "greedy_step_optimal": greedy_order_ok,
        "coverage_match": math.isclose(float(output["coverage_value"]), cov_re, rel_tol=1e-7, abs_tol=1e-9),
        "upper_bound_match": math.isclose(float(output["online_upper_bound"]), ub_re, rel_tol=1e-7, abs_tol=1e-9),
        "ratio_match": math.isclose(float(output["certified_ratio"]), ratio_re, rel_tol=1e-7, abs_tol=1e-9),
        "ratio_ge_bound": ratio_re >= (1.0 - 1.0 / math.e) - 1e-9,
    }


def optimize_ergodic_submodular(mode: str, spec: dict[str, Any]) -> dict[str, Any]:
    """Dispatch helper for #25 ergodic Kelly, LP CVaR, and submodular CELF maximization."""
    if not isinstance(spec, dict):
        return _abstain("spec must be a dict")
    if mode == "ergodic_kelly":
        return ergodic_kelly_size(
            spec.get("outcomes"),
            spec.get("probs"),
            fraction=spec.get("fraction", 0.5),
            max_leverage=spec.get("max_leverage", 1.0),
            ruin_floor=spec.get("ruin_floor", -0.999),
        )
    if mode == "cvar_lp":
        return cvar_lp_optimize(
            spec.get("returns_matrix"),
            alpha=spec.get("alpha", 0.95),
            min_expected_return=spec.get("min_expected_return"),
        )
    if mode == "submodular_greedy":
        return submodular_lazy_greedy(
            spec.get("universe_sets"),
            spec.get("budget_k"),
            weights=spec.get("weights"),
        )
    return _abstain(f"unsupported ergodic_submodular mode: {mode!r}")
