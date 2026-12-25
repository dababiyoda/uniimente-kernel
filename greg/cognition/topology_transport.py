"""Simplicial 0D/1D persistent homology (Z_2) and Optimal Transport shift gating.

Lazy-imports ``numpy`` and ``scipy`` so missing optional wheels abstain cleanly
with ``DEPENDENCY_UNAVAILABLE``. Uses exact bitset column reduction over GF(2)
for Vietoris-Rips persistence, verified independently via Union-Find and GF(2)
row-echelon Euler-Poincare rank checks. Uses exact 1D Wasserstein distance and
log-domain Sinkhorn (+ optional HiGHS LP Kantorovich check) for OT gating.
"""
from __future__ import annotations

import itertools
import math
from typing import Any

_MAX_POINTS = 48
_MAX_SIMPLICES = 4000
_MAX_OT_SUPPORT = 32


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


def _abstain(reason: str, detail: str | None = None, *, status: str = "ABSTAIN") -> dict[str, Any]:
    return {
        "output": None,
        "certificate": {
            "reason": reason,
            "detail": detail or reason,
            "authority_created": False,
        },
        "status": status,
        "abstention_state": "UNRESOLVED_ABSTAIN",
        "missing": [detail or reason],
        "authority_created": False,
    }


def _euclid_dist_matrix(pts: list[list[float]]) -> list[list[float]]:
    n = len(pts)
    dim = len(pts[0])
    D = [[0.0] * n for _ in range(n)]
    for i in range(n):
        pi = pts[i]
        for j in range(i + 1, n):
            pj = pts[j]
            d = math.sqrt(sum((pi[k] - pj[k]) ** 2 for k in range(dim)))
            D[i][j] = d
            D[j][i] = d
    return D


def _build_vr_filtration(
    pts: list[list[float]],
    max_edge_len: float | None,
    max_simplices: int,
) -> tuple[list[tuple[float, int, tuple[int, ...]]], float, float] | str:
    n = len(pts)
    D = _euclid_dist_matrix(pts)
    max_d = max((D[i][j] for i in range(n) for j in range(i + 1, n)), default=0.0)
    cap_r = float(max_edge_len) if max_edge_len is not None else max_d * 1.000001
    if not math.isfinite(cap_r) or cap_r < 0.0:
        return "max_edge_len must be finite and non-negative"

    simplices: list[tuple[float, int, tuple[int, ...]]] = [(0.0, 0, (i,)) for i in range(n)]
    edges: list[tuple[float, int, tuple[int, ...]]] = []
    adj: list[set[int]] = [set() for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            d = D[i][j]
            if d <= cap_r + 1e-12:
                edges.append((d, 1, (i, j)))
                adj[i].add(j)
                adj[j].add(i)
                if len(simplices) + len(edges) > max_simplices:
                    return f"simplex count exceeded max_simplices={max_simplices}"
    simplices.extend(edges)
    tri_count = 0
    for i in range(n):
        ni = sorted(v for v in adj[i] if v > i)
        for idx_j, j in enumerate(ni):
            for k in ni[idx_j + 1 :]:
                if k in adj[j]:
                    r = max(D[i][j], D[i][k], D[j][k])
                    simplices.append((r, 2, (i, j, k)))
                    tri_count += 1
                    if len(simplices) > max_simplices:
                        return f"simplex count exceeded max_simplices={max_simplices}"
    simplices.sort(key=lambda item: (item[0], item[1], item[2]))
    return simplices, cap_r, max_d


def _reduce_persistence_z2(
    simplices: list[tuple[float, int, tuple[int, ...]]],
    max_edge_len: float,
    persistence_threshold: float,
) -> tuple[list[list[float | None]], list[list[float | None]], int, float]:
    """Exact GF(2) column reduction using Python integer bitsets."""
    idx_map = {s[2]: i for i, s in enumerate(simplices)}
    pivots: dict[int, int] = {}
    paired_cols: set[int] = set()
    paired_lows: set[int] = set()
    h0_pairs: list[list[float | None]] = []
    h1_pairs: list[list[float | None]] = []

    for col_idx, (r, dim, verts) in enumerate(simplices):
        if dim == 0:
            col = 0
        elif dim == 1:
            col = (1 << idx_map[(verts[0],)]) | (1 << idx_map[(verts[1],)])
        else:
            f0 = idx_map[(verts[1], verts[2])]
            f1 = idx_map[(verts[0], verts[2])]
            f2 = idx_map[(verts[0], verts[1])]
            col = (1 << f0) | (1 << f1) | (1 << f2)

        while col:
            low = col.bit_length() - 1
            if low in pivots:
                col ^= pivots[low]
            else:
                pivots[low] = col
                paired_cols.add(col_idx)
                paired_lows.add(low)
                birth_r, birth_dim, _ = simplices[low]
                if birth_dim == 0:
                    h0_pairs.append([float(birth_r), float(r)])
                elif birth_dim == 1:
                    if r - birth_r > 1e-12:
                        h1_pairs.append([float(birth_r), float(r)])
                break

    for i, (r, dim, _) in enumerate(simplices):
        if i not in paired_cols and i not in paired_lows:
            if dim == 0:
                h0_pairs.append([float(r), None])
            elif dim == 1:
                h1_pairs.append([float(r), None])

    sig_loops = 0
    max_life = 0.0
    for b, d in h1_pairs:
        life = (max_edge_len - float(b)) if d is None else (float(d) - float(b))
        if life > max_life:
            max_life = life
        if life > persistence_threshold:
            sig_loops += 1
    return h0_pairs, h1_pairs, sig_loops, max_life


def _betti_at_radius(
    simplices: list[tuple[float, int, tuple[int, ...]]],
    eval_radius: float,
) -> tuple[int, int]:
    """Compute exact (Betti_0, Betti_1) of subcomplex with radius <= eval_radius."""
    sub = [s for s in simplices if s[0] <= eval_radius + 1e-12]
    idx_map = {s[2]: i for i, s in enumerate(sub)}
    pivots: dict[int, int] = {}
    paired_d1 = 0
    paired_d2 = 0
    n_v = sum(1 for s in sub if s[1] == 0)
    n_e = sum(1 for s in sub if s[1] == 1)
    for _, dim, verts in sub:
        if dim == 0:
            continue
        if dim == 1:
            col = (1 << idx_map[(verts[0],)]) | (1 << idx_map[(verts[1],)])
        else:
            col = (
                (1 << idx_map[(verts[1], verts[2])])
                | (1 << idx_map[(verts[0], verts[2])])
                | (1 << idx_map[(verts[0], verts[1])])
            )
        while col:
            low = col.bit_length() - 1
            if low in pivots:
                col ^= pivots[low]
            else:
                pivots[low] = col
                if dim == 1:
                    paired_d1 += 1
                else:
                    paired_d2 += 1
                break
    betti_0 = n_v - paired_d1
    betti_1 = (n_e - paired_d1) - paired_d2
    return betti_0, betti_1


def persistent_homology_01(
    points: list[list[float]],
    *,
    max_edge_len: float | None = None,
    eval_radius: float | None = None,
    max_points: int = _MAX_POINTS,
    max_simplices: int = _MAX_SIMPLICES,
    persistence_threshold: float | None = None,
) -> dict[str, Any]:
    """Compute exact 0D and 1D Vietoris-Rips persistent homology over Z_2."""
    try:
        import numpy as np  # noqa: F401
        import scipy  # noqa: F401
    except ImportError as exc:
        return _dep_abstain(exc.name or "scipy")

    if not isinstance(points, (list, tuple)) or len(points) < 3 or len(points) > max_points:
        return _abstain("INVALID_POINTS", f"points must contain 3..{max_points} coordinate vectors")
    dim = len(points[0]) if isinstance(points[0], (list, tuple)) else 0
    if dim < 1 or dim > 16:
        return _abstain("INVALID_DIMENSION", "point dimension must be in [1, 16]")
    pts: list[list[float]] = []
    for row in points:
        if not isinstance(row, (list, tuple)) or len(row) != dim:
            return _abstain("INVALID_POINTS", "all points must share identical dimension")
        vals = []
        for v in row:
            if type(v) not in (int, float) or not math.isfinite(v) or abs(v) > 1e9:
                return _abstain("NON_FINITE_INPUT", "coordinates must be finite numbers in [-1e9, 1e9]")
            vals.append(float(v))
        pts.append(vals)

    built = _build_vr_filtration(pts, max_edge_len, max_simplices)
    if isinstance(built, str):
        return _abstain("SIMPLEX_LIMIT", built)
    simplices, cap_r, max_d = built
    p_thresh = float(persistence_threshold) if persistence_threshold is not None else 0.15 * max(max_d, 1e-9)
    if not math.isfinite(p_thresh) or p_thresh < 0.0:
        return _abstain("INVALID_THRESHOLD", "persistence_threshold must be non-negative finite")

    h0_pairs, h1_pairs, sig_loops, max_life = _reduce_persistence_z2(simplices, cap_r, p_thresh)

    if eval_radius is not None:
        r_eval = float(eval_radius)
    elif max_edge_len is not None:
        r_eval = float(max_edge_len)
    elif sig_loops > 0:
        # Evaluate right inside the longest persistent H_1 loop so Betti_1 reflects the loop.
        best_pair = max(
            h1_pairs,
            key=lambda pair: ((cap_r - float(pair[0])) if pair[1] is None else (float(pair[1]) - float(pair[0]))),
        )
        b_best = float(best_pair[0])
        d_best = cap_r if best_pair[1] is None else float(best_pair[1])
        r_eval = 0.5 * (b_best + d_best)
    else:
        r_eval = cap_r

    betti_0, betti_1 = _betti_at_radius(simplices, r_eval)
    output = {
        "betti_0": int(betti_0),
        "betti_1": int(betti_1),
        "significant_loops": int(sig_loops),
        "max_h1_lifetime": float(max_life),
    }
    certificate = {
        "mode": "homology",
        "n_points": int(len(pts)),
        "max_edge_len": float(cap_r),
        "eval_radius": float(r_eval),
        "persistence_threshold": float(p_thresh),
        "simplex_count": int(len(simplices)),
        "h0_count": int(len(h0_pairs)),
        "h1_pairs": h1_pairs[:200],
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


def optimal_transport_shift(
    p_samples: Any,
    q_samples: Any,
    *,
    weights_p: list[float] | None = None,
    weights_q: list[float] | None = None,
    cost_matrix: list[list[float]] | None = None,
    reg: float = 0.1,
    max_iter: int = 200,
    shift_threshold: float = 0.5,
    exact_lp: bool = False,
) -> dict[str, Any]:
    """Compute 1D exact Wasserstein-1 or N-D log-domain Sinkhorn (+ optional HiGHS LP) OT shift."""
    try:
        import numpy as np
        from scipy.optimize import linprog
        from scipy.special import logsumexp
        from scipy.stats import wasserstein_distance
    except ImportError as exc:
        return _dep_abstain(exc.name or "scipy")

    if not isinstance(p_samples, (list, tuple)) or not isinstance(q_samples, (list, tuple)) or not p_samples or not q_samples:
        return _abstain("INVALID_SAMPLES", "p_samples and q_samples must be non-empty lists")
    if len(p_samples) > 1000 or len(q_samples) > 1000:
        return _abstain("SAMPLE_LIMIT", "OT samples exceed 1000")
    if type(shift_threshold) not in (int, float) or not math.isfinite(shift_threshold) or shift_threshold < 0.0:
        return _abstain("INVALID_THRESHOLD", "shift_threshold must be non-negative finite")

    def _norm_w(w: list[float] | None, length: int) -> Any:
        if w is None:
            return np.full(length, 1.0 / length, dtype=np.float64)
        if not isinstance(w, (list, tuple)) or len(w) != length:
            return "weight length mismatch"
        arr = np.asarray(w, dtype=np.float64)
        if not np.all(np.isfinite(arr)) or np.any(arr < 0.0) or float(np.sum(arr)) <= 0.0:
            return "weights must be finite, non-negative, and sum > 0"
        return arr / float(np.sum(arr))

    wp = _norm_w(weights_p, len(p_samples))
    wq = _norm_w(weights_q, len(q_samples))
    if isinstance(wp, str) or isinstance(wq, str):
        return _abstain("INVALID_WEIGHTS", wp if isinstance(wp, str) else wq)

    is_1d = cost_matrix is None and all(type(v) in (int, float) for v in p_samples) and all(type(v) in (int, float) for v in q_samples)
    if is_1d:
        p_arr = np.asarray(p_samples, dtype=np.float64)
        q_arr = np.asarray(q_samples, dtype=np.float64)
        if not np.all(np.isfinite(p_arr)) or not np.all(np.isfinite(q_arr)):
            return _abstain("NON_FINITE_INPUT", "1D samples contain NaN or Inf")
        w1 = float(wasserstein_distance(p_arr, q_arr, u_weights=wp, v_weights=wq))
        output = {
            "transport_cost": w1,
            "marginal_error": 0.0,
            "shift_detected": bool(w1 > float(shift_threshold)),
        }
        certificate = {
            "mode": "ot",
            "ot_method": "wasserstein_1d_exact",
            "shift_threshold": float(shift_threshold),
            "n_p": int(len(p_samples)),
            "n_q": int(len(q_samples)),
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

    # N-D or explicit cost matrix via stabilized log-domain Sinkhorn.
    if len(p_samples) > _MAX_OT_SUPPORT or len(q_samples) > _MAX_OT_SUPPORT:
        return _abstain("SUPPORT_LIMIT", f"N-D OT support exceeds {_MAX_OT_SUPPORT}")
    if cost_matrix is not None:
        C = np.asarray(cost_matrix, dtype=np.float64)
        if C.shape != (len(p_samples), len(q_samples)) or not np.all(np.isfinite(C)) or np.any(C < 0.0):
            return _abstain("INVALID_COST_MATRIX", "cost_matrix shape/values invalid")
    else:
        if any(not isinstance(r, (list, tuple)) for r in p_samples) or any(not isinstance(r, (list, tuple)) for r in q_samples):
            return _abstain("INVALID_SAMPLES", "N-D samples must be lists of equal-length vectors")
        p_arr = np.asarray(p_samples, dtype=np.float64)
        q_arr = np.asarray(q_samples, dtype=np.float64)
        if p_arr.ndim != 2 or q_arr.ndim != 2 or p_arr.shape[1] != q_arr.shape[1]:
            return _abstain("INVALID_DIMENSION", "p_samples and q_samples dimensions mismatch")
        if not np.all(np.isfinite(p_arr)) or not np.all(np.isfinite(q_arr)):
            return _abstain("NON_FINITE_INPUT", "N-D samples contain NaN or Inf")
        diff = p_arr[:, None, :] - q_arr[None, :, :]
        C = np.sqrt(np.sum(diff * diff, axis=-1))

    if type(reg) not in (int, float) or not math.isfinite(reg) or reg <= 0.0:
        return _abstain("INVALID_REG", "Sinkhorn regularization reg must be positive finite")

    # Drop zero-weight atoms to keep log(a) finite.
    nz_p = wp > 0.0
    nz_q = wq > 0.0
    a = wp[nz_p]
    b = wq[nz_q]
    C_sub = C[np.ix_(nz_p, nz_q)]
    log_a = np.log(a)
    log_b = np.log(b)
    log_K = -C_sub / float(reg)
    u = np.zeros_like(log_a)
    v = np.zeros_like(log_b)
    err = float("inf")
    iters = 0
    for it in range(1, max(10, min(int(max_iter), 2000)) + 1):
        iters = it
        u = log_a - logsumexp(log_K + v[None, :], axis=1)
        v = log_b - logsumexp(log_K + u[:, None], axis=0)
        log_P = log_K + u[:, None] + v[None, :]
        P_sub = np.exp(log_P)
        err_r = float(np.max(np.abs(np.sum(P_sub, axis=1) - a)))
        err_c = float(np.max(np.abs(np.sum(P_sub, axis=0) - b)))
        err = max(err_r, err_c)
        if err <= 1e-7:
            break
    if not math.isfinite(err) or err > 1e-4:
        return _abstain("SINKHORN_NONCONVERGENCE", f"Sinkhorn marginal error={err:.3e}", status="UNKNOWN")

    P_full = np.zeros_like(C)
    P_full[np.ix_(nz_p, nz_q)] = P_sub
    sinkhorn_cost = float(np.sum(P_full * C))

    exact_lp_cost: float | None = None
    n_p, n_q = C.shape
    if exact_lp or (n_p * n_q <= 400):
        c_vec = C.reshape(-1)
        A_eq = np.zeros((n_p + n_q, n_p * n_q), dtype=np.float64)
        for i in range(n_p):
            A_eq[i, i * n_q : (i + 1) * n_q] = 1.0
        for j in range(n_q):
            A_eq[n_p + j, j :: n_q] = 1.0
        b_eq = np.concatenate([wp, wq])
        res = linprog(c_vec, A_eq=A_eq, b_eq=b_eq, bounds=(0.0, None), method="highs")
        if res.success:
            exact_lp_cost = float(res.fun)

    output = {
        "transport_cost": sinkhorn_cost,
        "marginal_error": float(err),
        "shift_detected": bool(sinkhorn_cost > float(shift_threshold)),
    }
    certificate = {
        "mode": "ot",
        "ot_method": "sinkhorn_log_domain",
        "reg": float(reg),
        "iterations": int(iters),
        "shift_threshold": float(shift_threshold),
        "exact_lp_cost": exact_lp_cost,
        "transport_plan": [[float(x) for x in row] for row in P_full.tolist()],
        "cost_matrix": [[float(x) for x in row] for row in C.tolist()],
        "weights_p": [float(x) for x in wp.tolist()],
        "weights_q": [float(x) for x in wq.tolist()],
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


def analyze_topology_transport(mode: str, spec: dict[str, Any]) -> dict[str, Any]:
    """Dispatch TDA homology, Optimal Transport shift, or combined ``both`` mode."""
    if not isinstance(spec, dict):
        return _abstain("INVALID_SPEC", "spec must be a dict")
    if mode == "homology":
        return persistent_homology_01(
            spec.get("points"),
            max_edge_len=spec.get("max_edge_len"),
            eval_radius=spec.get("eval_radius"),
            max_points=int(spec.get("max_points", _MAX_POINTS)),
            max_simplices=int(spec.get("max_simplices", _MAX_SIMPLICES)),
            persistence_threshold=spec.get("persistence_threshold"),
        )
    if mode == "ot":
        return optimal_transport_shift(
            spec.get("p_samples"),
            spec.get("q_samples"),
            weights_p=spec.get("weights_p"),
            weights_q=spec.get("weights_q"),
            cost_matrix=spec.get("cost_matrix"),
            reg=spec.get("reg", 0.1),
            max_iter=int(spec.get("max_iter", 200)),
            shift_threshold=spec.get("shift_threshold", 0.5),
            exact_lp=bool(spec.get("exact_lp", False)),
        )
    if mode == "both":
        h_res = persistent_homology_01(
            spec.get("points"),
            max_edge_len=spec.get("max_edge_len"),
            eval_radius=spec.get("eval_radius"),
            max_points=int(spec.get("max_points", _MAX_POINTS)),
            max_simplices=int(spec.get("max_simplices", _MAX_SIMPLICES)),
            persistence_threshold=spec.get("persistence_threshold"),
        )
        if h_res["status"] != "ANSWER":
            return h_res
        ot_res = optimal_transport_shift(
            spec.get("p_samples"),
            spec.get("q_samples"),
            weights_p=spec.get("weights_p"),
            weights_q=spec.get("weights_q"),
            cost_matrix=spec.get("cost_matrix"),
            reg=spec.get("reg", 0.1),
            max_iter=int(spec.get("max_iter", 200)),
            shift_threshold=spec.get("shift_threshold", 0.5),
            exact_lp=bool(spec.get("exact_lp", False)),
        )
        if ot_res["status"] != "ANSWER":
            return ot_res
        merged_out = dict(h_res["output"])
        merged_out.update(ot_res["output"])
        return {
            "output": merged_out,
            "certificate": {
                "mode": "both",
                "homology": h_res["certificate"],
                "ot": ot_res["certificate"],
                "authority_created": False,
            },
            "status": "ANSWER",
            "abstention_state": "NONE",
            "missing": [],
            "authority_created": False,
        }
    return _abstain("INVALID_MODE", f"unsupported mode: {mode!r}")


# ------------------------------------------------------------------ independent verifier
def _gf2_rank_rows(rows: list[int]) -> int:
    """Independent GF(2) row-echelon rank (distinct from solver's column reduction)."""
    basis: dict[int, int] = {}
    for r in rows:
        x = r
        while x:
            msb = x.bit_length() - 1
            if msb in basis:
                x ^= basis[msb]
            else:
                basis[msb] = x
                break
    return len(basis)


def _union_find_components(n: int, edges: list[tuple[int, int]]) -> int:
    parent = list(range(n))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    comps = n
    for u, v in edges:
        ru, rv = find(u), find(v)
        if ru != rv:
            parent[ru] = rv
            comps -= 1
    return comps


def _wasserstein_1d_pure_python(
    p: list[float], q: list[float], wp: list[float], wq: list[float]
) -> float:
    """Exact pure-Python 1D Wasserstein-1 distance via sorted CDF integral."""
    events: list[tuple[float, float, float]] = []
    for x, w in zip(p, wp):
        events.append((float(x), float(w), 0.0))
    for y, w in zip(q, wq):
        events.append((float(y), 0.0, float(w)))
    events.sort(key=lambda t: t[0])
    fp = 0.0
    fq = 0.0
    area = 0.0
    prev_x = events[0][0]
    for x, dp, dq in events:
        if x > prev_x:
            area += abs(fp - fq) * (x - prev_x)
        fp += dp
        fq += dq
        prev_x = x
    return area


def _verify_homology(spec: dict[str, Any], out: dict[str, Any], cert: dict[str, Any]) -> dict[str, bool]:
    pts = spec.get("points")
    if not isinstance(pts, (list, tuple)) or len(pts) < 3:
        return {"homology_inputs_valid": False}
    if any(type(out[k]) is not int for k in ("betti_0", "betti_1", "significant_loops")):
        return {"homology_well_formed": False}
    if type(out["max_h1_lifetime"]) not in (int, float) or not math.isfinite(out["max_h1_lifetime"]):
        return {"homology_well_formed": False}
    raw_r_eval = cert.get("eval_radius")
    raw_cap_r = cert.get("max_edge_len")
    raw_p_thresh = cert.get("persistence_threshold")
    if any(type(v) not in (int, float) or not math.isfinite(float(v)) for v in (raw_r_eval, raw_cap_r, raw_p_thresh)):
        return {"homology_params_well_formed": False}
    r_eval = float(raw_r_eval)
    cap_r = float(raw_cap_r)
    p_thresh = float(raw_p_thresh)
    n = len(pts)
    D = _euclid_dist_matrix([[float(v) for v in row] for row in pts])

    # Build subcomplex at r_eval independently and verify Betti_0, d1*d2==0, and Betti_1.
    edges_eval: list[tuple[int, int]] = []
    edge_idx: dict[tuple[int, int], int] = {}
    for i in range(n):
        for j in range(i + 1, n):
            if D[i][j] <= r_eval + 1e-12:
                edge_idx[(i, j)] = len(edges_eval)
                edges_eval.append((i, j))
    tris_eval: list[tuple[int, int, int]] = []
    for i, j, k in itertools.combinations(range(n), 3):
        if max(D[i][j], D[i][k], D[j][k]) <= r_eval + 1e-12:
            tris_eval.append((i, j, k))

    # Check boundary-of-boundary d1(d2(t)) == 0 mod 2 for every triangle.
    chain_ok = True
    d2_cols: list[int] = []
    for i, j, k in tris_eval:
        v_parity: dict[int, int] = {}
        col = 0
        for a, b in ((i, j), (i, k), (j, k)):
            col |= 1 << edge_idx[(a, b)]
            v_parity[a] = v_parity.get(a, 0) ^ 1
            v_parity[b] = v_parity.get(b, 0) ^ 1
        if any(v != 0 for v in v_parity.values()):
            chain_ok = False
        d2_cols.append(col)

    uf_b0 = _union_find_components(n, edges_eval)
    rank_d2 = _gf2_rank_rows(d2_cols)
    exp_b1 = len(edges_eval) - n + uf_b0 - rank_d2

    # Independently recompute persistence pairs to verify significant_loops and max_h1_lifetime.
    built = _build_vr_filtration(
        [[float(v) for v in row] for row in pts],
        spec.get("max_edge_len"),
        int(spec.get("max_simplices", _MAX_SIMPLICES)),
    )
    if isinstance(built, str):
        return {"homology_filtration_valid": False}
    simplices, exp_cap, exp_max_d = built
    exp_pth = float(spec["persistence_threshold"]) if spec.get("persistence_threshold") is not None else 0.15 * max(exp_max_d, 1e-9)
    _, exp_h1_pairs, exp_sig, exp_life = _reduce_persistence_z2(simplices, exp_cap, exp_pth)
    if spec.get("eval_radius") is not None:
        exp_r_eval = float(spec["eval_radius"])
    elif spec.get("max_edge_len") is not None:
        exp_r_eval = float(spec["max_edge_len"])
    elif exp_sig > 0:
        best_pair = max(
            exp_h1_pairs,
            key=lambda pair: ((exp_cap - float(pair[0])) if pair[1] is None else (float(pair[1]) - float(pair[0]))),
        )
        b_best = float(best_pair[0])
        d_best = exp_cap if best_pair[1] is None else float(best_pair[1])
        exp_r_eval = 0.5 * (b_best + d_best)
    else:
        exp_r_eval = exp_cap

    # Ensure cap, threshold, and eval_radius used in cert strictly match spec/canonical default.
    params_ok = (
        abs(cap_r - exp_cap) <= 1e-7
        and abs(p_thresh - exp_pth) <= 1e-7
        and abs(r_eval - exp_r_eval) <= 1e-7
    )
    return {
        "chain_complex_d1_d2_zero": bool(chain_ok),
        "betti_0_union_find": bool(out["betti_0"] == uf_b0),
        "betti_1_euler_rank": bool(out["betti_1"] == exp_b1),
        "persistence_verified": bool(
            params_ok
            and out["significant_loops"] == exp_sig
            and abs(float(out["max_h1_lifetime"]) - exp_life) <= 1e-7
            and len(cert.get("h1_pairs", [])) == min(len(exp_h1_pairs), 200)
        ),
    }


def _verify_ot(spec: dict[str, Any], out: dict[str, Any], cert: dict[str, Any]) -> dict[str, bool]:
    if type(out["transport_cost"]) not in (int, float) or not math.isfinite(out["transport_cost"]):
        return {"ot_well_formed": False}
    if type(out["marginal_error"]) not in (int, float) or not math.isfinite(out["marginal_error"]):
        return {"ot_well_formed": False}
    if type(out["shift_detected"]) is not bool:
        return {"ot_well_formed": False}
    thresh = float(spec.get("shift_threshold", 0.5))
    shift_ok = out["shift_detected"] == (float(out["transport_cost"]) > thresh)
    method = cert.get("ot_method")
    if method == "wasserstein_1d_exact":
        p = [float(x) for x in spec["p_samples"]]
        q = [float(x) for x in spec["q_samples"]]
        raw_wp = spec.get("weights_p")
        raw_wq = spec.get("weights_q")
        wp = [float(x) for x in raw_wp] if raw_wp is not None else [1.0 / len(p)] * len(p)
        wq = [float(x) for x in raw_wq] if raw_wq is not None else [1.0 / len(q)] * len(q)
        sp, sq = sum(wp), sum(wq)
        wp = [x / sp for x in wp]
        wq = [x / sq for x in wq]
        exp_w1 = _wasserstein_1d_pure_python(p, q, wp, wq)
        return {
            "ot_1d_cdf_integral": abs(float(out["transport_cost"]) - exp_w1) <= 1e-7 * max(1.0, abs(exp_w1)),
            "ot_marginal_error": abs(float(out["marginal_error"])) <= 1e-12,
            "ot_shift_flag": bool(shift_ok),
        }
    if method == "sinkhorn_log_domain":
        P = cert.get("transport_plan")
        C = cert.get("cost_matrix")
        wp = cert.get("weights_p")
        wq = cert.get("weights_q")
        if not (isinstance(P, list) and isinstance(C, list) and isinstance(wp, list) and isinstance(wq, list)):
            return {"ot_certificate_present": False}
        ps = spec.get("p_samples")
        qs = spec.get("q_samples")
        if not isinstance(ps, (list, tuple)) or not isinstance(qs, (list, tuple)) or not ps or not qs:
            return {"ot_spec_samples_valid": False}
        n_p, n_q = len(ps), len(qs)
        if len(wp) != n_p or len(wq) != n_q or len(P) != n_p or len(C) != n_p:
            return {"ot_plan_shape": False}
        if any(not isinstance(P[i], list) or len(P[i]) != n_q for i in range(n_p)):
            return {"ot_plan_shape": False}
        if any(not isinstance(C[i], list) or len(C[i]) != n_q for i in range(n_p)):
            return {"ot_plan_shape": False}

        def _spec_norm_weights(raw_w: Any, expected_len: int) -> list[float] | None:
            if raw_w is None:
                return [1.0 / expected_len] * expected_len
            if not isinstance(raw_w, (list, tuple)) or len(raw_w) != expected_len:
                return None
            vals: list[float] = []
            for item in raw_w:
                if type(item) not in (int, float) or not math.isfinite(float(item)) or float(item) < 0.0:
                    return None
                vals.append(float(item))
            total = sum(vals)
            if total <= 0.0:
                return None
            return [v / total for v in vals]

        exp_wp = _spec_norm_weights(spec.get("weights_p"), n_p)
        exp_wq = _spec_norm_weights(spec.get("weights_q"), n_q)
        if exp_wp is None or exp_wq is None:
            return {"ot_spec_weights_valid": False}
        weights_src_ok = (
            all(type(wp[i]) in (int, float) and abs(float(wp[i]) - exp_wp[i]) <= 1e-7 for i in range(n_p))
            and all(type(wq[j]) in (int, float) and abs(float(wq[j]) - exp_wq[j]) <= 1e-7 for j in range(n_q))
        )

        nonneg = True
        cost_acc = 0.0
        max_err = 0.0
        col_sums = [0.0] * n_q
        for i in range(n_p):
            row_sum = 0.0
            for j in range(n_q):
                if type(P[i][j]) not in (int, float) or type(C[i][j]) not in (int, float):
                    nonneg = False
                    continue
                pij = float(P[i][j])
                cij = float(C[i][j])
                if pij < -1e-12 or not math.isfinite(pij) or not math.isfinite(cij) or cij < -1e-12:
                    nonneg = False
                row_sum += pij
                col_sums[j] += pij
                cost_acc += pij * cij
            max_err = max(max_err, abs(row_sum - exp_wp[i]))
        for j in range(n_q):
            max_err = max(max_err, abs(col_sums[j] - exp_wq[j]))

        # Strictly bind cost_matrix to spec (either explicit spec["cost_matrix"] or recomputed distances).
        cost_src_ok = True
        spec_c = spec.get("cost_matrix")
        if spec_c is not None:
            if not isinstance(spec_c, (list, tuple)) or len(spec_c) != n_p:
                cost_src_ok = False
            else:
                for i in range(n_p):
                    if not isinstance(spec_c[i], (list, tuple)) or len(spec_c[i]) != n_q:
                        cost_src_ok = False
                        break
                    for j in range(n_q):
                        scij = spec_c[i][j]
                        if (type(scij) not in (int, float) or not math.isfinite(float(scij))
                                or type(C[i][j]) not in (int, float) or abs(float(scij) - float(C[i][j])) > 1e-7):
                            cost_src_ok = False
                            break
                    if not cost_src_ok:
                        break
        else:
            for i in range(n_p):
                for j in range(n_q):
                    d = math.sqrt(sum((float(ps[i][k]) - float(qs[j][k])) ** 2 for k in range(len(ps[i]))))
                    if type(C[i][j]) not in (int, float) or abs(d - float(C[i][j])) > 1e-7:
                        cost_src_ok = False
        return {
            "ot_plan_nonneg_and_marginals": bool(
                weights_src_ok and nonneg and max_err <= 1e-4 and abs(max_err - float(out["marginal_error"])) <= 1e-7
            ),
            "ot_cost_recomputed": bool(
                cost_src_ok and abs(cost_acc - float(out["transport_cost"])) <= 1e-7 * max(1.0, abs(cost_acc))
            ),
            "ot_shift_flag": bool(shift_ok),
        }
    return {"ot_method_valid": False}


def verify_topology_transport_result(data: dict[str, Any], output: Any, cert: Any) -> dict[str, bool]:
    """Independent verifier for TDA homology and Optimal Transport shift gating."""
    try:
        if not isinstance(data, dict) or not isinstance(output, dict) or not isinstance(cert, dict):
            return {"well_formed": False}
        mode = data.get("mode")
        spec = data.get("spec")
        if not isinstance(spec, dict):
            return {"spec_valid": False}
        if mode == "homology":
            if set(output) != {"betti_0", "betti_1", "significant_loops", "max_h1_lifetime"}:
                return {"well_formed": False}
            return _verify_homology(spec, output, cert)
        if mode == "ot":
            if set(output) != {"transport_cost", "marginal_error", "shift_detected"}:
                return {"well_formed": False}
            return _verify_ot(spec, output, cert)
        if mode == "both":
            expected = {"betti_0", "betti_1", "significant_loops", "max_h1_lifetime", "transport_cost", "marginal_error", "shift_detected"}
            if set(output) != expected:
                return {"well_formed": False}
            res = {}
            for k, v in _verify_homology(spec, output, cert.get("homology") or {}).items():
                res[f"h:{k}"] = bool(v)
            for k, v in _verify_ot(spec, output, cert.get("ot") or {}).items():
                res[f"ot:{k}"] = bool(v)
            return res
        return {"mode_valid": False}
    except Exception:
        return {"well_formed": False}
