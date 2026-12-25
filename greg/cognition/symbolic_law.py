"""Pareto sparse symbolic regression (SINDy/STLSQ + MDL + dimensional invariance).

Pure read-only computation with zero ``eval``/``exec``/``sympify`` calls and
lazy imports of third-party numerical packages (``numpy``, ``scipy``, optional
``sympy``). All candidate terms are represented by a safe canonical AST/string
grammar and independently evaluated during verification.
"""
from __future__ import annotations

import math
import re
from typing import Any

_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_UNARY_RE = re.compile(r"^(sin|cos|exp|log)\(([A-Za-z_][A-Za-z0-9_]*)\)$")
_FACTOR_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)(?:\^(-?[1-9][0-9]*))?$")
_MAX_SAMPLES = 2000
_MAX_FEATURES = 8
_MAX_PARETO = 12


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


def _norm_unit(unit: dict[str, int] | None) -> dict[str, int]:
    if not unit:
        return {}
    out: dict[str, int] = {}
    for k, v in sorted(unit.items()):
        if not isinstance(k, str) or not k or type(v) is not int:
            raise ValueError(f"invalid unit entry: {k!r}: {v!r}")
        if v != 0:
            out[k] = v
    return out


def _add_units(u1: dict[str, int], u2: dict[str, int], scale: int = 1) -> dict[str, int]:
    merged = dict(u1)
    for k, v in u2.items():
        nv = merged.get(k, 0) + scale * v
        if nv == 0:
            merged.pop(k, None)
        else:
            merged[k] = nv
    return dict(sorted(merged.items()))


def _canonical_monomial(powers: dict[str, int]) -> str:
    parts = []
    for name, exp in sorted(powers.items()):
        if exp == 0:
            continue
        parts.append(name if exp == 1 else f"{name}^{exp}")
    return "*".join(parts)


def parse_term(term: str, feature_names: tuple[str, ...]) -> dict[str, Any] | None:
    """Safely parse a canonical term string into a structured AST dict.

    Returns ``None`` if ``term`` is malformed, non-canonical, or references an
    unknown feature. Never calls ``eval``, ``exec``, or ``sympify``.
    """
    if not isinstance(term, str) or not term or len(term) > 128:
        return None
    um = _UNARY_RE.match(term)
    if um:
        fn, feat = um.group(1), um.group(2)
        if feat not in feature_names:
            return None
        return {"op": "unary", "fn": fn, "feature": feat}
    parts = term.split("*")
    if not parts:
        return None
    powers: dict[str, int] = {}
    for part in parts:
        fm = _FACTOR_RE.match(part)
        if not fm:
            return None
        feat = fm.group(1)
        exp = int(fm.group(2)) if fm.group(2) is not None else 1
        if feat not in feature_names or feat in powers or abs(exp) > 6:
            return None
        powers[feat] = exp
    if not powers or _canonical_monomial(powers) != term:
        return None
    return {"op": "monomial", "powers": dict(sorted(powers.items()))}


def term_unit(ast_node: dict[str, Any], units: dict[str, dict[str, int]]) -> dict[str, int] | None:
    """Compute exact dimensional exponent dict for a parsed term, or None if invalid."""
    if ast_node["op"] == "unary":
        feat_u = _norm_unit(units.get(ast_node["feature"], {}))
        if feat_u != {}:
            return None
        return {}
    acc: dict[str, int] = {}
    for feat, exp in ast_node["powers"].items():
        acc = _add_units(acc, _norm_unit(units.get(feat, {})), scale=exp)
    return acc


def eval_term_python(ast_node: dict[str, Any], row: list[float] | tuple[float, ...], feat_idx: dict[str, int]) -> float | None:
    """Pure-Python safe evaluation of a single parsed term on one observation row."""
    if ast_node["op"] == "unary":
        x = float(row[feat_idx[ast_node["feature"]]])
        fn = ast_node["fn"]
        if fn == "sin":
            val = math.sin(x)
        elif fn == "cos":
            val = math.cos(x)
        elif fn == "exp":
            if abs(x) > 20.0:
                return None
            val = math.exp(x)
        elif fn == "log":
            if x <= 1e-9:
                return None
            val = math.log(x)
        else:
            return None
        return val if math.isfinite(val) else None
    val = 1.0
    for feat, exp in ast_node["powers"].items():
        x = float(row[feat_idx[feat]])
        if exp < 0 and abs(x) <= 1e-9:
            return None
        try:
            factor = x ** exp
        except (OverflowError, ZeroDivisionError, ValueError):
            return None
        if not math.isfinite(factor):
            return None
        val *= factor
        if not math.isfinite(val):
            return None
    return val if math.isfinite(val) else None


def mdl_score_bits(n: int, k_params: int, mse: float) -> float:
    """Two-part MDL score in bits."""
    nats = 0.5 * n * math.log(max(mse, 1e-15)) + k_params * (math.log(max(n, 2)) + 1.0)
    return nats / math.log(2.0)


def _generate_candidates(
    X_rows: list[list[float]],
    feature_names: tuple[str, ...],
    *,
    units: dict[str, dict[str, int]] | None,
    target_unit: dict[str, int] | None,
    max_degree: int,
    include_trig: bool,
    include_exp_log: bool,
    include_ratios: bool,
) -> list[tuple[str, dict[str, Any]]]:
    """Generate canonical candidate terms, optionally enforcing exact unit homogeneity."""
    candidates: list[tuple[str, dict[str, Any]]] = []
    seen: set[str] = set()
    feat_idx = {name: i for i, name in enumerate(feature_names)}
    p = len(feature_names)

    def _maybe_add(term_str: str, ast_node: dict[str, Any]) -> None:
        if term_str in seen:
            return
        if units is not None and target_unit is not None:
            tu = term_unit(ast_node, units)
            if tu is None or tu != target_unit:
                return
        # Check finite evaluation across all rows (also prevents log(<=0), div-by-0, exp overflow).
        for row in X_rows:
            v = eval_term_python(ast_node, row, feat_idx)
            if v is None or abs(v) > 1e12:
                return
        seen.add(term_str)
        candidates.append((term_str, ast_node))

    # Non-negative integer monomials up to max_degree (combinations with replacement).
    def _build_mono(start: int, remaining: int, powers: dict[str, int]) -> None:
        if powers:
            t_str = _canonical_monomial(powers)
            _maybe_add(t_str, {"op": "monomial", "powers": dict(sorted(powers.items()))})
        if remaining == 0:
            return
        for idx in range(start, p):
            name = feature_names[idx]
            powers[name] = powers.get(name, 0) + 1
            _build_mono(idx, remaining - 1, powers)
            if powers[name] == 1:
                del powers[name]
            else:
                powers[name] -= 1

    _build_mono(0, max_degree, {})

    # Optional simple ratios x_i / x_j and x_i / x_j^2 for dimensional discovery.
    if include_ratios or (units is not None and target_unit is not None and any(v < 0 for v in target_unit.values())):
        for i in range(p):
            for j in range(p):
                if i == j:
                    continue
                if all(abs(row[j]) > 1e-6 for row in X_rows):
                    pw1 = dict(sorted({feature_names[i]: 1, feature_names[j]: -1}.items()))
                    _maybe_add(_canonical_monomial(pw1), {"op": "monomial", "powers": pw1})
                    if max_degree >= 2:
                        pw2 = dict(sorted({feature_names[i]: 1, feature_names[j]: -2}.items()))
                        _maybe_add(_canonical_monomial(pw2), {"op": "monomial", "powers": pw2})

    if include_trig:
        for name in feature_names:
            _maybe_add(f"sin({name})", {"op": "unary", "fn": "sin", "feature": name})
            _maybe_add(f"cos({name})", {"op": "unary", "fn": "cos", "feature": name})

    if include_exp_log:
        for name in feature_names:
            _maybe_add(f"exp({name})", {"op": "unary", "fn": "exp", "feature": name})
            _maybe_add(f"log({name})", {"op": "unary", "fn": "log", "feature": name})

    return candidates


def _try_sympy_canonical(terms: list[str], coeffs: list[float], intercept: float, feature_names: tuple[str, ...]) -> tuple[str | None, str]:
    """Construct a SymPy expression explicitly via constructors (never sympify)."""
    try:
        import sympy as sp
    except ImportError:
        return None, "DEPENDENCY_UNAVAILABLE"

    symbols = {name: sp.Symbol(name, real=True) for name in feature_names}
    expr = sp.Float(round(intercept, 10)) if abs(intercept) > 1e-12 else sp.Integer(0)
    for t_str, c in zip(terms, coeffs):
        ast_node = parse_term(t_str, feature_names)
        if ast_node is None:
            continue
        if ast_node["op"] == "unary":
            fn = ast_node["fn"]
            sym = symbols[ast_node["feature"]]
            t_expr = {"sin": sp.sin, "cos": sp.cos, "exp": sp.exp, "log": sp.log}[fn](sym)
        else:
            t_expr = sp.Integer(1)
            for name, exp in ast_node["powers"].items():
                t_expr = t_expr * (symbols[name] ** exp)
        expr = expr + sp.Float(round(c, 10)) * t_expr
    return str(sp.simplify(expr)), "OK"


def _canonical_expr_str(terms: list[str], coeffs: list[float], intercept: float) -> str:
    parts = []
    for t_str, c in zip(terms, coeffs):
        parts.append(f"{c:.6g}*{t_str}")
    if abs(intercept) > 1e-12 or not parts:
        parts.append(f"{intercept:.6g}")
    return " + ".join(parts).replace("+ -", "- ")


def _validate_inputs(
    X: Any,
    y: Any,
    feature_names: Any,
    units: Any,
    target_unit: Any,
    max_degree: int,
) -> tuple[list[list[float]], list[float], tuple[str, ...], dict[str, dict[str, int]] | None, dict[str, int] | None] | str:
    if not isinstance(feature_names, (list, tuple)) or not 1 <= len(feature_names) <= _MAX_FEATURES:
        return "feature_names must contain 1..8 valid identifiers"
    fnames = tuple(feature_names)
    if len(set(fnames)) != len(fnames) or any(not isinstance(n, str) or not _IDENT_RE.match(n) for n in fnames):
        return "feature_names must be unique valid identifiers"
    if not isinstance(X, (list, tuple)) or not isinstance(y, (list, tuple)):
        return "X and y must be sequences"
    n = len(X)
    if n < 8 or n > _MAX_SAMPLES or len(y) != n:
        return f"sample count must be in [8, {_MAX_SAMPLES}] and match y"
    if type(max_degree) is not int or not 1 <= max_degree <= 4:
        return "max_degree must be an integer in [1, 4]"

    p = len(fnames)
    X_rows: list[list[float]] = []
    for row in X:
        if not isinstance(row, (list, tuple)) or len(row) != p:
            return "each X row must match len(feature_names)"
        vals: list[float] = []
        for v in row:
            if type(v) not in (int, float) or not math.isfinite(v) or abs(v) > 1e9:
                return "non-finite or out-of-range X value"
            vals.append(float(v))
        X_rows.append(vals)

    y_vals: list[float] = []
    for v in y:
        if type(v) not in (int, float) or not math.isfinite(v) or abs(v) > 1e9:
            return "non-finite or out-of-range y value"
        y_vals.append(float(v))

    if (units is None) != (target_unit is None):
        return "units and target_unit must both be supplied or both omitted"
    norm_units: dict[str, dict[str, int]] | None = None
    norm_target: dict[str, int] | None = None
    if units is not None and target_unit is not None:
        if not isinstance(units, dict) or not isinstance(target_unit, dict):
            return "units and target_unit must be dicts"
        try:
            norm_units = {name: _norm_unit(units[name]) for name in fnames}
            norm_target = _norm_unit(target_unit)
        except (KeyError, ValueError) as exc:
            return f"invalid units: {exc}"
    return X_rows, y_vals, fnames, norm_units, norm_target


def fit_symbolic_law(
    X: list[list[float]],
    y: list[float],
    *,
    feature_names: list[str] | tuple[str, ...],
    units: dict[str, dict[str, int]] | None = None,
    target_unit: dict[str, int] | None = None,
    max_degree: int = 3,
    thresholds: tuple[float, ...] = (1e-3, 1e-2, 5e-2, 1e-1, 2e-1),
    include_trig: bool = False,
    include_exp_log: bool = False,
    include_ratios: bool = False,
    use_sympy: bool = False,
    require_sympy: bool = False,
    seed: int = 0,
) -> dict[str, Any]:
    """Fit a Pareto frontier of sparse closed-form symbolic laws via STLSQ + MDL."""
    try:
        import numpy as np
        import scipy  # noqa: F401
    except ImportError as exc:
        missing_pkg = exc.name or "scipy"
        return _dep_abstain(missing_pkg)

    if require_sympy:
        try:
            import sympy  # noqa: F401
        except ImportError:
            return _dep_abstain("sympy")

    checked = _validate_inputs(X, y, feature_names, units, target_unit, max_degree)
    if isinstance(checked, str):
        return _abstain("INVALID_INPUT", checked)
    X_rows, y_vals, fnames, norm_units, norm_target = checked
    n = len(X_rows)

    X_arr = np.asarray(X_rows, dtype=np.float64)
    y_arr = np.asarray(y_vals, dtype=np.float64)
    if not np.all(np.isfinite(X_arr)) or not np.all(np.isfinite(y_arr)):
        return _abstain("NON_FINITE_INPUT", "input arrays contain NaN or Inf")
    if int(np.linalg.matrix_rank(X_arr)) < X_arr.shape[1]:
        return _abstain("COLLINEAR_FEATURES", "raw feature matrix is rank-deficient")

    candidates = _generate_candidates(
        X_rows,
        fnames,
        units=norm_units,
        target_unit=norm_target,
        max_degree=max_degree,
        include_trig=include_trig,
        include_exp_log=include_exp_log,
        include_ratios=include_ratios,
    )
    if not candidates:
        return _abstain("NO_VALID_TERMS", "zero dimensionally valid finite candidate terms")

    feat_idx = {name: i for i, name in enumerate(fnames)}
    Phi = np.empty((n, len(candidates)), dtype=np.float64)
    for j, (_, ast_node) in enumerate(candidates):
        col = [eval_term_python(ast_node, row, feat_idx) for row in X_rows]
        Phi[:, j] = np.asarray(col, dtype=np.float64)

    col_norms = np.linalg.norm(Phi, axis=0)
    keep = col_norms > 1e-12
    candidates = [c for c, k in zip(candidates, keep) if k]
    Phi = Phi[:, keep]
    col_norms = col_norms[keep]
    if not candidates:
        return _abstain("COLLINEAR_LIBRARY", "candidate library has zero-norm columns only")

    fit_intercept = norm_target is None or norm_target == {}
    y_norm = float(np.linalg.norm(y_arr))
    y_scale = y_norm if y_norm > 1e-12 else 1.0
    y_scaled = y_arr / y_scale
    Phi_scaled = Phi / col_norms

    # Candidate active subsets collected via STLSQ + greedy backward pruning + forward top-corr.
    subsets: set[tuple[int, ...]] = set()
    m = len(candidates)

    def _solve_subset(active: tuple[int, ...]) -> tuple[list[float], float, float, float] | None:
        if active:
            cols = [Phi[:, i] for i in active]
            if fit_intercept:
                cols.append(np.ones(n, dtype=np.float64))
            A = np.column_stack(cols)
        elif fit_intercept:
            A = np.ones((n, 1), dtype=np.float64)
        else:
            return None
        beta, _, _, _ = np.linalg.lstsq(A, y_arr, rcond=1e-10)
        if not np.all(np.isfinite(beta)):
            return None
        coeffs_raw = beta[: len(active)]
        intercept_val = float(beta[-1]) if fit_intercept else 0.0
        # Drop numerically zero terms by canonical support filter only if non-empty.
        pred = A @ beta
        mse_val = float(np.mean((y_arr - pred) ** 2))
        if not math.isfinite(mse_val) or mse_val > 1e12 or abs(intercept_val) > 1e12:
            return None
        if any(abs(float(c)) > 1e12 for c in coeffs_raw):
            return None
        k_params = len(active) + (1 if abs(intercept_val) > 1e-12 else 0)
        mdl_val = mdl_score_bits(n, k_params, mse_val)
        return [float(c) for c in coeffs_raw], intercept_val, mse_val, mdl_val

    for raw_lam in thresholds:
        lam = float(raw_lam)
        active_mask = np.ones(m, dtype=bool)
        for _ in range(15):
            idx = np.flatnonzero(active_mask)
            if len(idx) == 0:
                break
            cols = [Phi_scaled[:, i] for i in idx]
            if fit_intercept:
                cols.append(np.ones(n, dtype=np.float64))
            A_s = np.column_stack(cols)
            beta_s, _, _, _ = np.linalg.lstsq(A_s, y_scaled, rcond=1e-10)
            if not np.all(np.isfinite(beta_s)):
                break
            term_b = beta_s[: len(idx)]
            new_keep = np.abs(term_b) >= lam
            if not np.any(new_keep):
                best_j = int(np.argmax(np.abs(term_b)))
                new_keep[best_j] = True
            new_mask = np.zeros(m, dtype=bool)
            new_mask[idx[new_keep]] = True
            if np.array_equal(new_mask, active_mask):
                break
            active_mask = new_mask
        chosen = tuple(int(i) for i in np.flatnonzero(active_mask))
        if chosen and len(chosen) <= _MAX_PARETO:
            subsets.add(chosen)

    # Also run orthogonal matching pursuit (OMP) up to min(6, m) terms for clean sparse recovery.
    omp_active: list[int] = []
    residual = y_arr - (float(np.mean(y_arr)) if fit_intercept else 0.0)
    max_omp = min(6, m, max(1, n - 2))
    for _ in range(max_omp):
        res_norm = float(np.linalg.norm(residual))
        if res_norm <= 1e-12:
            break
        scores = np.abs(Phi_scaled.T @ residual)
        for prev in omp_active:
            scores[prev] = -1.0
        best_idx = int(np.argmax(scores))
        if scores[best_idx] <= 0.0:
            break
        omp_active.append(best_idx)
        sub = tuple(sorted(omp_active))
        subsets.add(sub)
        fit = _solve_subset(sub)
        if fit is None:
            break
        c_list, b0, _, _ = fit
        pred = sum(c * Phi[:, idx] for c, idx in zip(c_list, sub)) + b0
        residual = y_arr - pred

    # Greedy backward pruning from the smallest full-fit subset found if dense.
    for sub in list(subsets):
        if 2 <= len(sub) <= 8:
            cur = list(sub)
            while len(cur) > 1:
                fit = _solve_subset(tuple(cur))
                if fit is None:
                    break
                c_list = fit[0]
                scaled_mag = [abs(c) * float(col_norms[i]) for c, i in zip(c_list, cur)]
                drop_pos = int(np.argmin(scaled_mag))
                cur.pop(drop_pos)
                subsets.add(tuple(cur))

    evaluated: list[dict[str, Any]] = []
    seen_terms_key: set[tuple[str, ...]] = set()
    for sub in sorted(subsets):
        fit = _solve_subset(sub)
        if fit is None:
            continue
        c_raw, b0, _, _ = fit
        # Strip exact-zero coefficients so output stays clean & non-redundant.
        kept = [(sub[k], c_raw[k]) for k in range(len(sub)) if abs(c_raw[k]) > 1e-12]
        if not kept:
            continue
        kept.sort(key=lambda pair: candidates[pair[0]][0])
        sub_clean = tuple(k[0] for k in kept)
        terms_clean = [candidates[i][0] for i in sub_clean]
        t_key = tuple(terms_clean)
        if t_key in seen_terms_key:
            continue
        seen_terms_key.add(t_key)
        refit = _solve_subset(sub_clean)
        if refit is None:
            continue
        c_fin, b0_fin, mse_fin, mdl_fin = refit
        # Guard against zero-after-refit dropping silently.
        if any(abs(c) <= 1e-12 for c in c_fin):
            continue
        if abs(b0_fin) <= 1e-12:
            b0_fin = 0.0
        # Recompute canonical mse/mdl cleanly with Python precision.
        pred_py = [b0_fin] * n
        for t_str, c in zip(terms_clean, c_fin):
            ast_node = parse_term(t_str, fnames)
            if ast_node is None:
                continue
            for r_i, row in enumerate(X_rows):
                val = eval_term_python(ast_node, row, feat_idx)
                pred_py[r_i] += c * float(val)
        mse_py = sum((y_vals[i] - pred_py[i]) ** 2 for i in range(n)) / n
        if not math.isfinite(mse_py) or mse_py > 1e12:
            continue
        k_eff = len(terms_clean) + (1 if abs(b0_fin) > 1e-12 else 0)
        mdl_py = mdl_score_bits(n, k_eff, mse_py)
        evaluated.append({
            "terms": terms_clean,
            "coefficients": [float(c) for c in c_fin],
            "intercept": float(b0_fin),
            "k_terms": len(terms_clean),
            "mse": float(mse_py),
            "mdl_bits": float(mdl_py),
        })

    if not evaluated:
        return _abstain("FIT_FAILED", "no finite non-degenerate sparse symbolic model converged")

    # Best model per term count k_terms -> keep strictly decreasing MSE frontier.
    by_k: dict[int, dict[str, Any]] = {}
    for entry in evaluated:
        k = entry["k_terms"]
        if k not in by_k or entry["mse"] < by_k[k]["mse"]:
            by_k[k] = entry

    frontier: list[dict[str, Any]] = []
    best_mse = float("inf")
    for k in sorted(by_k):
        cand = by_k[k]
        if cand["mse"] < best_mse - 1e-12 or not frontier:
            frontier.append(cand)
            best_mse = min(best_mse, cand["mse"])
        if len(frontier) >= _MAX_PARETO:
            break

    winner = min(frontier, key=lambda e: (e["mdl_bits"], e["k_terms"], e["mse"]))
    canonical_str = _canonical_expr_str(winner["terms"], winner["coefficients"], winner["intercept"])
    sympy_str: str | None = None
    sympy_status = "NOT_REQUESTED"
    if use_sympy or require_sympy:
        sympy_str, sympy_status = _try_sympy_canonical(
            winner["terms"], winner["coefficients"], winner["intercept"], fnames
        )

    output = {
        "terms": list(winner["terms"]),
        "coefficients": [float(c) for c in winner["coefficients"]],
        "intercept": float(winner["intercept"]),
        "mse": float(winner["mse"]),
        "mdl_bits": float(winner["mdl_bits"]),
        "pareto_count": int(len(frontier)),
    }
    certificate = {
        "feature_names": list(fnames),
        "n_samples": int(n),
        "candidate_count": int(len(candidates)),
        "fit_intercept": bool(fit_intercept),
        "units_checked": bool(norm_units is not None and norm_target is not None),
        "target_unit": norm_target,
        "canonical_expression": canonical_str,
        "sympy_canonical": sympy_str,
        "sympy_status": sympy_status,
        "term_asts": {t: parse_term(t, fnames) for t in winner["terms"]},
        "pareto_frontier": [
            {
                "terms": list(e["terms"]),
                "coefficients": [float(c) for c in e["coefficients"]],
                "intercept": float(e["intercept"]),
                "k_terms": int(e["k_terms"]),
                "mse": float(e["mse"]),
                "mdl_bits": float(e["mdl_bits"]),
            }
            for e in frontier
        ],
        "seed": int(seed),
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


def verify_symbolic_law(data: dict[str, Any], output: Any, cert: Any) -> dict[str, bool]:
    """Independent pure-Python verifier for symbolic regression outputs."""
    try:
        if not isinstance(data, dict) or not isinstance(output, dict) or not isinstance(cert, dict):
            return {"well_formed": False}
        expected_keys = {"terms", "coefficients", "intercept", "mse", "mdl_bits", "pareto_count"}
        if set(output) != expected_keys:
            return {"well_formed": False}
        checked = _validate_inputs(
            data.get("X"),
            data.get("y"),
            data.get("feature_names"),
            data.get("units"),
            data.get("target_unit"),
            int(data.get("max_degree", 3)),
        )
        if isinstance(checked, str):
            return {"inputs_valid": False}
        X_rows, y_vals, fnames, norm_units, norm_target = checked
        n = len(X_rows)
        feat_idx = {name: i for i, name in enumerate(fnames)}

        terms = output["terms"]
        coeffs = output["coefficients"]
        intercept = output["intercept"]
        mse = output["mse"]
        mdl_bits = output["mdl_bits"]
        pareto_count = output["pareto_count"]

        if (
            not isinstance(terms, list)
            or not isinstance(coeffs, list)
            or not terms
            or len(terms) != len(coeffs)
            or type(pareto_count) is not int
            or type(intercept) not in (int, float)
            or type(mse) not in (int, float)
            or type(mdl_bits) not in (int, float)
            or not math.isfinite(intercept)
            or not math.isfinite(mse)
            or not math.isfinite(mdl_bits)
            or mse < 0.0
            or any(type(c) not in (int, float) or not math.isfinite(c) for c in coeffs)
            or any(not isinstance(t, str) for t in terms)
        ):
            return {"well_formed": False}

        def _check_model(m_terms: list[str], m_coeffs: list[float], m_b0: float, m_mse: float, m_mdl: float) -> tuple[bool, bool, bool]:
            if len(m_terms) != len(m_coeffs) or not m_terms or len(set(m_terms)) != len(m_terms):
                return False, False, False
            if norm_target is not None and norm_target != {} and abs(m_b0) > 1e-12:
                return False, False, False
            asts = []
            units_ok = True
            for t_str in m_terms:
                ast_node = parse_term(t_str, fnames)
                if ast_node is None:
                    return False, False, False
                if norm_units is not None and norm_target is not None:
                    if term_unit(ast_node, norm_units) != norm_target:
                        units_ok = False
                asts.append(ast_node)
            preds = [float(m_b0)] * n
            for ast_node, c in zip(asts, m_coeffs):
                for i, row in enumerate(X_rows):
                    val = eval_term_python(ast_node, row, feat_idx)
                    if val is None:
                        return False, units_ok, False
                    preds[i] += float(c) * val
            rec_mse = sum((y_vals[i] - preds[i]) ** 2 for i in range(n)) / n
            mse_ok = abs(rec_mse - float(m_mse)) <= 1e-7 * max(1.0, abs(rec_mse))
            k_eff = len(m_terms) + (1 if abs(float(m_b0)) > 1e-12 else 0)
            rec_mdl = mdl_score_bits(n, k_eff, rec_mse)
            mdl_ok = abs(rec_mdl - float(m_mdl)) <= 1e-6 * max(1.0, abs(rec_mdl))
            return mse_ok, units_ok, mdl_ok

        mse_ok, units_ok, mdl_ok = _check_model(terms, coeffs, intercept, mse, mdl_bits)
        frontier = cert.get("pareto_frontier")
        frontier_ok = isinstance(frontier, list) and 1 <= len(frontier) <= _MAX_PARETO and len(frontier) == pareto_count
        winner_in_frontier = False
        if frontier_ok:
            prev_k = -1
            prev_mse = float("inf")
            for entry in frontier:
                if not isinstance(entry, dict):
                    frontier_ok = False
                    break
                f_terms = entry.get("terms")
                f_coeffs = entry.get("coefficients")
                f_b0 = entry.get("intercept")
                f_k = entry.get("k_terms")
                f_mse = entry.get("mse")
                f_mdl = entry.get("mdl_bits")
                if (
                    not isinstance(f_terms, list)
                    or not isinstance(f_coeffs, list)
                    or type(f_k) is not int
                    or f_k != len(f_terms)
                    or type(f_b0) not in (int, float)
                    or type(f_mse) not in (int, float)
                    or type(f_mdl) not in (int, float)
                ):
                    frontier_ok = False
                    break
                e_mse, e_units, e_mdl = _check_model(f_terms, f_coeffs, f_b0, f_mse, f_mdl)
                if not (e_mse and e_units and e_mdl):
                    frontier_ok = False
                    break
                if f_k <= prev_k or f_mse > prev_mse + 1e-12:
                    frontier_ok = False
                    break
                prev_k, prev_mse = f_k, f_mse
                if (
                    f_terms == terms
                    and len(f_coeffs) == len(coeffs)
                    and all(abs(a - b) <= 1e-9 for a, b in zip(f_coeffs, coeffs))
                    and abs(f_b0 - intercept) <= 1e-9
                    and abs(f_mse - mse) <= 1e-9
                    and abs(f_mdl - mdl_bits) <= 1e-9
                ):
                    winner_in_frontier = True

        terms_sorted = terms == sorted(terms)
        return {
            "terms_canonical_and_sorted": bool(terms_sorted and len(set(terms)) == len(terms)),
            "mse_recomputed": bool(mse_ok),
            "dimensional_units_valid": bool(units_ok),
            "mdl_recomputed": bool(mdl_ok),
            "pareto_frontier_valid": bool(frontier_ok and winner_in_frontier),
        }
    except Exception:
        return {"well_formed": False}
