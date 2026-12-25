"""Parameter-free NCD, two-part MDL, and directed Transfer Entropy.

Pure Python stdlib implementation (``dependency=None``) with optional lazy
``brotli`` compression (explicitly tagged as ``"brotli"`` or ``"zlib"``).
"""
from __future__ import annotations

from collections import Counter
import json
import math
import random
import zlib
from typing import Any

_MAX_BYTES = 256 * 1024
_MAX_SERIES = 4096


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


def _to_bytes(val: Any) -> bytes | None:
    if isinstance(val, (bytes, bytearray)):
        b = bytes(val)
    elif isinstance(val, str):
        b = val.encode("utf-8")
    elif isinstance(val, (list, tuple, dict)):
        b = json.dumps(val, sort_keys=True, separators=(",", ":")).encode("utf-8")
    else:
        return None
    if len(b) == 0 or len(b) > _MAX_BYTES:
        return None
    return b


def _select_compressor(compressor: str) -> tuple[Any, str, str] | dict[str, Any]:
    """Return ``(compress_fn, compressor_used, brotli_status)`` or abstain dict."""
    if compressor not in ("auto", "brotli", "zlib"):
        return _abstain("INVALID_COMPRESSOR", f"unknown compressor: {compressor!r}")
    if compressor in ("auto", "brotli"):
        try:
            import brotli

            return (lambda b: brotli.compress(b, quality=6)), "brotli", "OK"
        except ImportError:
            if compressor == "brotli":
                return _dep_abstain("brotli")
            return (lambda b: zlib.compress(b, level=9)), "zlib", "DEPENDENCY_UNAVAILABLE"
    return (lambda b: zlib.compress(b, level=9)), "zlib", "NOT_REQUESTED"


def normalized_compression_distance(x: Any, y: Any, *, compressor: str = "auto") -> dict[str, Any]:
    """Compute parameter-free Normalized Compression Distance ``NCD(x, y)``."""
    bx = _to_bytes(x)
    by = _to_bytes(y)
    if bx is None or by is None:
        return _abstain("INVALID_INPUT", "x and y must be non-empty byte/str/JSON payloads <= 256 KiB")
    sel = _select_compressor(compressor)
    if isinstance(sel, dict):
        return sel
    comp_fn, comp_used, brotli_status = sel
    c_x = len(comp_fn(bx))
    c_y = len(comp_fn(by))
    c_xy = len(comp_fn(bx + by))
    c_yx = len(comp_fn(by + bx))
    denom = max(c_x, c_y, 1)
    ncd = (c_xy - min(c_x, c_y)) / denom
    ncd_yx = (c_yx - min(c_x, c_y)) / denom
    ncd_sym = 0.5 * (ncd + ncd_yx)
    output = {
        "ncd": float(ncd),
        "c_x": int(c_x),
        "c_y": int(c_y),
        "c_xy": int(c_xy),
        "compressor": comp_used,
    }
    certificate = {
        "mode": "ncd",
        "compressor_requested": compressor,
        "compressor_used": comp_used,
        "brotli_status": brotli_status,
        "c_yx": int(c_yx),
        "ncd_yx": float(ncd_yx),
        "ncd_symmetric": float(ncd_sym),
        "len_x_bytes": int(len(bx)),
        "len_y_bytes": int(len(by)),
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


def two_part_mdl(
    model_bits: float | int,
    residuals_bytes_or_bits: Any,
    *,
    compressor: str = "auto",
    raw_bits: float | int | None = None,
) -> dict[str, Any]:
    """Compute exact two-part MDL description length ``L(H) + L(D|H)`` in bits."""
    if type(model_bits) not in (int, float) or not math.isfinite(model_bits) or model_bits < 0.0:
        return _abstain("INVALID_INPUT", "model_bits must be a non-negative finite number")
    comp_used = "none"
    brotli_status = "NOT_REQUESTED"
    if type(residuals_bytes_or_bits) in (int, float):
        if not math.isfinite(residuals_bytes_or_bits) or residuals_bytes_or_bits < 0.0:
            return _abstain("INVALID_INPUT", "residual bits must be a non-negative finite number")
        res_bits = float(residuals_bytes_or_bits)
        inferred_raw = float(raw_bits) if raw_bits is not None else res_bits
    else:
        br = _to_bytes(residuals_bytes_or_bits)
        if br is None:
            return _abstain("INVALID_INPUT", "residuals must be non-negative numeric bits or non-empty bytes/str")
        sel = _select_compressor(compressor)
        if isinstance(sel, dict):
            return sel
        comp_fn, comp_used, brotli_status = sel
        res_bits = float(len(comp_fn(br)) * 8)
        inferred_raw = float(raw_bits) if raw_bits is not None else float(len(br) * 8)
    if not math.isfinite(inferred_raw) or inferred_raw < 0.0:
        return _abstain("INVALID_INPUT", "raw_bits must be a non-negative finite number")
    total = float(model_bits) + res_bits
    ratio = (inferred_raw / total) if total > 0.0 else 1.0
    if not math.isfinite(total) or not math.isfinite(ratio) or total > 1e12 or ratio > 1e12:
        return _abstain("OVERFLOW", "MDL values exceed finite range")
    output = {
        "model_bits": float(model_bits),
        "residual_bits": float(res_bits),
        "total_mdl_bits": float(total),
        "compression_ratio": float(ratio),
    }
    certificate = {
        "mode": "mdl",
        "compressor_used": comp_used,
        "brotli_status": brotli_status,
        "raw_bits": float(inferred_raw),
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


def _quantile_bin(seq: list[float], bins: int) -> list[int]:
    n = len(seq)
    s = sorted(seq)
    if s[0] == s[-1]:
        return [0] * n
    # Cutpoints strictly placed at empirical quantiles.
    cuts = [s[(k * n) // bins] for k in range(1, bins)]
    out: list[int] = []
    for v in seq:
        b = 0
        for c in cuts:
            if v > c:
                b += 1
        out.append(b)
    return out


def _compute_te(src: list[int], tgt: list[int], *, lag: int, k_hist: int) -> float:
    """Compute discrete Transfer Entropy ``TE_{src->tgt}`` in bits."""
    n = len(tgt)
    start = max(k_hist - 1, lag - 1)
    total = n - 1 - start
    if total <= 0:
        return 0.0
    c_xyz: Counter[tuple] = Counter()
    c_yz: Counter[tuple] = Counter()
    c_xz: Counter[tuple] = Counter()
    c_z: Counter[tuple] = Counter()
    for t in range(start, n - 1):
        y_next = tgt[t + 1]
        y_hist = tuple(tgt[t - j] for j in range(k_hist))
        x_lag = src[t + 1 - lag]
        c_xyz[(y_next, y_hist, x_lag)] += 1
        c_yz[(y_next, y_hist)] += 1
        c_xz[(y_hist, x_lag)] += 1
        c_z[y_hist] += 1
    te = 0.0
    for (y_next, y_hist, x_lag), cnt in c_xyz.items():
        p_xyz = cnt / total
        num = cnt * c_z[y_hist]
        den = c_yz[(y_next, y_hist)] * c_xz[(y_hist, x_lag)]
        if num > 0 and den > 0:
            te += p_xyz * math.log2(num / den)
    return max(0.0, te)


def transfer_entropy(
    x: list[float],
    y: list[float],
    *,
    lag: int = 1,
    k_hist: int = 1,
    bins: int = 4,
    permutations: int = 100,
    seed: int = 0,
) -> dict[str, Any]:
    """Compute directed Transfer Entropy ``TE_{X->Y}``, reverse ``TE_{Y->X}``, and permutation p-value."""
    if not isinstance(x, (list, tuple)) or not isinstance(y, (list, tuple)):
        return _abstain("INVALID_INPUT", "x and y must be numeric sequences")
    if len(x) != len(y) or len(x) < 16 or len(x) > _MAX_SERIES:
        return _abstain("INVALID_LENGTH", f"x and y must share length in [16, {_MAX_SERIES}]")
    if type(lag) is not int or lag < 1 or lag > 16:
        return _abstain("INVALID_LAG", "lag must be an integer in [1, 16]")
    if type(k_hist) is not int or k_hist < 1 or k_hist > 4:
        return _abstain("INVALID_K_HIST", "k_hist must be an integer in [1, 4]")
    if type(bins) is not int or bins < 2 or bins > 16:
        return _abstain("INVALID_BINS", "bins must be an integer in [2, 16]")
    if type(permutations) is not int or permutations < 10 or permutations > 500:
        return _abstain("INVALID_PERMUTATIONS", "permutations must be an integer in [10, 500]")
    if len(x) <= max(lag, k_hist) + 4:
        return _abstain("INSUFFICIENT_SAMPLES", "series too short for requested lag/k_hist")
    try:
        xf = [float(v) for v in x]
        yf = [float(v) for v in y]
    except (TypeError, ValueError):
        return _abstain("INVALID_INPUT", "series entries must be finite numbers")
    if any(not math.isfinite(v) for v in xf) or any(not math.isfinite(v) for v in yf):
        return _abstain("NON_FINITE_INPUT", "series contains NaN or Inf")

    xb = _quantile_bin(xf, bins)
    yb = _quantile_bin(yf, bins)
    te_xy = _compute_te(xb, yb, lag=lag, k_hist=k_hist)
    te_yx = _compute_te(yb, xb, lag=lag, k_hist=k_hist)
    net_flow = te_xy - te_yx

    rng_xy = random.Random(int(seed))
    exceed_xy = 0
    xb_work = list(xb)
    for _ in range(permutations):
        rng_xy.shuffle(xb_work)
        if _compute_te(xb_work, yb, lag=lag, k_hist=k_hist) >= te_xy - 1e-12:
            exceed_xy += 1
    p_xy = (1 + exceed_xy) / (permutations + 1)

    rng_yx = random.Random(int(seed) + 10007)
    exceed_yx = 0
    yb_work = list(yb)
    for _ in range(permutations):
        rng_yx.shuffle(yb_work)
        if _compute_te(yb_work, xb, lag=lag, k_hist=k_hist) >= te_yx - 1e-12:
            exceed_yx += 1
    p_yx = (1 + exceed_yx) / (permutations + 1)

    if p_xy <= 0.05 and te_xy > te_yx + 1e-6:
        direction = "X->Y"
    elif p_yx <= 0.05 and te_yx > te_xy + 1e-6:
        direction = "Y->X"
    else:
        direction = "UNRESOLVED"

    output = {
        "te_xy": float(te_xy),
        "te_yx": float(te_yx),
        "net_flow": float(net_flow),
        "p_value_xy": float(p_xy),
        "direction": direction,
    }
    certificate = {
        "mode": "transfer_entropy",
        "n_samples": int(len(xf)),
        "lag": int(lag),
        "k_hist": int(k_hist),
        "bins": int(bins),
        "permutations": int(permutations),
        "seed": int(seed),
        "p_value_yx": float(p_yx),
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


def analyze_info(data: dict[str, Any]) -> dict[str, Any]:
    """Dispatch info-theory analysis for modes ``ncd``, ``mdl``, ``transfer_entropy``, or ``all``."""
    if not isinstance(data, dict):
        return _abstain("INVALID_INPUT", "data must be a dict")
    mode = data.get("mode")
    if mode == "ncd":
        return normalized_compression_distance(
            data.get("x"), data.get("y"), compressor=str(data.get("compressor", "auto"))
        )
    if mode == "mdl":
        return two_part_mdl(
            data.get("x"),
            data.get("y"),
            compressor=str(data.get("compressor", "auto")),
            raw_bits=data.get("raw_bits"),
        )
    if mode == "transfer_entropy":
        return transfer_entropy(
            data.get("x"),
            data.get("y"),
            lag=data.get("lag", 1),
            k_hist=data.get("k_hist", 1),
            bins=data.get("bins", 4),
            permutations=data.get("permutations", 100),
            seed=data.get("seed", 0),
        )
    if mode == "all":
        ncd_res = normalized_compression_distance(
            data.get("x"), data.get("y"), compressor=str(data.get("compressor", "auto"))
        )
        if ncd_res["status"] != "ANSWER":
            return ncd_res
        te_res = transfer_entropy(
            data.get("x"),
            data.get("y"),
            lag=data.get("lag", 1),
            k_hist=data.get("k_hist", 1),
            bins=data.get("bins", 4),
            permutations=data.get("permutations", 100),
            seed=data.get("seed", 0),
        )
        if te_res["status"] != "ANSWER":
            return te_res
        return {
            "output": {"ncd": ncd_res["output"], "transfer_entropy": te_res["output"]},
            "certificate": {
                "mode": "all",
                "ncd": ncd_res["certificate"],
                "transfer_entropy": te_res["certificate"],
                "authority_created": False,
            },
            "status": "ANSWER",
            "abstention_state": "NONE",
            "missing": [],
            "authority_created": False,
        }
    return _abstain("INVALID_MODE", f"unsupported mode: {mode!r}")


# ------------------------------------------------------------------ independent verifier
def _verify_ncd(data: dict[str, Any], out: Any, cert: dict[str, Any]) -> dict[str, bool]:
    if not isinstance(out, dict) or set(out) != {"ncd", "c_x", "c_y", "c_xy", "compressor"}:
        return {"ncd_well_formed": False}
    comp = out["compressor"]
    if comp not in ("brotli", "zlib"):
        return {"ncd_compressor_valid": False}
    req_comp = str(data.get("compressor", "auto"))
    if req_comp in ("brotli", "zlib") and comp != req_comp:
        return {"ncd_compressor_matches": False}
    bx = _to_bytes(data.get("x"))
    by = _to_bytes(data.get("y"))
    if bx is None or by is None:
        return {"ncd_inputs_valid": False}
    if comp == "brotli":
        try:
            import brotli

            c_x = len(brotli.compress(bx, quality=6))
            c_y = len(brotli.compress(by, quality=6))
            c_xy = len(brotli.compress(bx + by, quality=6))
        except ImportError:
            return {"ncd_dependency_available": False}
    else:
        c_x = len(zlib.compress(bx, level=9))
        c_y = len(zlib.compress(by, level=9))
        c_xy = len(zlib.compress(bx + by, level=9))
    denom = max(c_x, c_y, 1)
    exp_ncd = (c_xy - min(c_x, c_y)) / denom
    return {
        "ncd_lengths_recomputed": (
            type(out["c_x"]) is int
            and type(out["c_y"]) is int
            and type(out["c_xy"]) is int
            and out["c_x"] == c_x
            and out["c_y"] == c_y
            and out["c_xy"] == c_xy
        ),
        "ncd_value_recomputed": (
            type(out["ncd"]) in (int, float)
            and math.isfinite(out["ncd"])
            and abs(float(out["ncd"]) - exp_ncd) <= 1e-9
        ),
    }


def _verify_mdl(data: dict[str, Any], out: Any, cert: dict[str, Any]) -> dict[str, bool]:
    if not isinstance(out, dict) or set(out) != {"model_bits", "residual_bits", "total_mdl_bits", "compression_ratio"}:
        return {"mdl_well_formed": False}
    mb = data.get("x")
    rb_in = data.get("y")
    if type(mb) not in (int, float) or not math.isfinite(mb) or mb < 0.0:
        return {"mdl_inputs_valid": False}
    if type(rb_in) in (int, float):
        rb = float(rb_in)
        raw_b = float(data.get("raw_bits", rb))
    else:
        br = _to_bytes(rb_in)
        if br is None:
            return {"mdl_inputs_valid": False}
        comp_used = cert.get("compressor_used", "zlib")
        if comp_used == "brotli":
            try:
                import brotli

                rb = float(len(brotli.compress(br, quality=6)) * 8)
            except ImportError:
                return {"mdl_dependency_available": False}
        else:
            rb = float(len(zlib.compress(br, level=9)) * 8)
        raw_b = float(data.get("raw_bits", len(br) * 8))
    tot = float(mb) + rb
    ratio = (raw_b / tot) if tot > 0.0 else 1.0
    return {
        "mdl_recomputed": (
            all(type(out[k]) in (int, float) and math.isfinite(out[k]) for k in out)
            and abs(float(out["model_bits"]) - float(mb)) <= 1e-9
            and abs(float(out["residual_bits"]) - rb) <= 1e-9
            and abs(float(out["total_mdl_bits"]) - tot) <= 1e-9
            and abs(float(out["compression_ratio"]) - ratio) <= 1e-9
        )
    }


def _independent_te_tally(src: list[int], tgt: list[int], lag: int, k_hist: int) -> float:
    """Independent joint empirical histogram TE recomputation."""
    n = len(tgt)
    start = max(k_hist - 1, lag - 1)
    rows = [(tgt[t + 1], tuple(tgt[t - j] for j in range(k_hist)), src[t + 1 - lag]) for t in range(start, n - 1)]
    m = len(rows)
    if m == 0:
        return 0.0
    p_xyz: dict[tuple, float] = {}
    p_yz: dict[tuple, float] = {}
    p_xz: dict[tuple, float] = {}
    p_z: dict[tuple, float] = {}
    inv = 1.0 / m
    for y1, yh, xl in rows:
        p_xyz[(y1, yh, xl)] = p_xyz.get((y1, yh, xl), 0.0) + inv
        p_yz[(y1, yh)] = p_yz.get((y1, yh), 0.0) + inv
        p_xz[(yh, xl)] = p_xz.get((yh, xl), 0.0) + inv
        p_z[yh] = p_z.get(yh, 0.0) + inv
    acc = 0.0
    for (y1, yh, xl), p in p_xyz.items():
        cond_full = p / p_xz[(yh, xl)]
        cond_red = p_yz[(y1, yh)] / p_z[yh]
        acc += p * math.log2(cond_full / cond_red)
    return max(0.0, acc)


def _verify_te(data: dict[str, Any], out: Any, cert: dict[str, Any]) -> dict[str, bool]:
    if not isinstance(out, dict) or set(out) != {"te_xy", "te_yx", "net_flow", "p_value_xy", "direction"}:
        return {"te_well_formed": False}
    lag = int(data.get("lag", 1))
    k_hist = int(data.get("k_hist", 1))
    bins = int(data.get("bins", 4))
    perms = int(data.get("permutations", 100))
    seed = int(data.get("seed", 0))
    x, y = data.get("x"), data.get("y")
    if not isinstance(x, (list, tuple)) or not isinstance(y, (list, tuple)) or len(x) != len(y) or len(x) < 16:
        return {"te_inputs_valid": False}
    xb = _quantile_bin([float(v) for v in x], bins)
    yb = _quantile_bin([float(v) for v in y], bins)
    te_xy = _independent_te_tally(xb, yb, lag, k_hist)
    te_yx = _independent_te_tally(yb, xb, lag, k_hist)
    net = te_xy - te_yx
    rng_xy = random.Random(seed)
    xb_w = list(xb)
    ex_xy = 0
    for _ in range(perms):
        rng_xy.shuffle(xb_w)
        if _independent_te_tally(xb_w, yb, lag, k_hist) >= te_xy - 1e-12:
            ex_xy += 1
    p_xy = (1 + ex_xy) / (perms + 1)

    rng_yx = random.Random(seed + 10007)
    yb_w = list(yb)
    ex_yx = 0
    for _ in range(perms):
        rng_yx.shuffle(yb_w)
        if _independent_te_tally(yb_w, xb, lag, k_hist) >= te_yx - 1e-12:
            ex_yx += 1
    p_yx = (1 + ex_yx) / (perms + 1)

    exp_dir = "X->Y" if (p_xy <= 0.05 and te_xy > te_yx + 1e-6) else (
        "Y->X" if (p_yx <= 0.05 and te_yx > te_xy + 1e-6) else "UNRESOLVED"
    )
    nums_ok = all(type(out[k]) in (int, float) and math.isfinite(out[k]) for k in ("te_xy", "te_yx", "net_flow", "p_value_xy"))
    if not nums_ok:
        return {"te_well_formed": False}
    return {
        "te_values_recomputed": (
            abs(float(out["te_xy"]) - te_xy) <= 1e-9
            and abs(float(out["te_yx"]) - te_yx) <= 1e-9
            and abs(float(out["net_flow"]) - net) <= 1e-9
        ),
        "te_pvalue_recomputed": abs(float(out["p_value_xy"]) - p_xy) <= 1e-9,
        "te_direction_valid": out["direction"] == exp_dir,
    }


def verify_info_result(data: dict[str, Any], output: Any, cert: Any) -> dict[str, bool]:
    """Independent verifier dispatching by info-theory mode."""
    try:
        if not isinstance(data, dict) or not isinstance(output, dict) or not isinstance(cert, dict):
            return {"well_formed": False}
        mode = data.get("mode")
        if mode == "ncd":
            return _verify_ncd(data, output, cert)
        if mode == "mdl":
            return _verify_mdl(data, output, cert)
        if mode == "transfer_entropy":
            return _verify_te(data, output, cert)
        if mode == "all":
            if set(output) != {"ncd", "transfer_entropy"}:
                return {"all_well_formed": False}
            res = {}
            for k, v in _verify_ncd(data, output["ncd"], cert.get("ncd") or {}).items():
                res[f"ncd:{k}"] = bool(v)
            for k, v in _verify_te(data, output["transfer_entropy"], cert.get("transfer_entropy") or {}).items():
                res[f"te:{k}"] = bool(v)
            return res
        return {"mode_valid": False}
    except Exception:
        return {"well_formed": False}
