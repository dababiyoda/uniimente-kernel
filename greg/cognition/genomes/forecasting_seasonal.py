"""Layer 3 seasonal forecasting: the predictive distribution for histories the damped-trend forecaster declines.

``forecast_seasonal_quantile`` (operation ``forecast_seasonal_distribution``). The admitted damped-trend forecaster
(``forecasting.py``) declares ``strong seasonality`` a counterindication, and the forecast compositions refuse such a
history before it runs (``greg/cognition/composition.py``, #374). This genome is the capability that refusal named
as missing: classical multiplicative decomposition around the same damped-trend smoother.

    period          the strongest period m in 2..52 with three full cycles in the last 260 values, by seasonal
                    strength F_S (Wang, Smith & Hyndman 2006) adjusted for the m - 1 phase means fitted
    indices         on log values: a centred moving average of length m removes the trend, the mean detrended
                    value at each phase (absolute time index mod m) is its index, centred to mean zero
    adjusted        z_t = y_t / exp(s[t mod m])
    point           damped Holt on z (the admitted genome's grid, selection and smoother), re-seasoned:
                    yhat_{n+k} = zhat_{n+k} * exp(s[(n + k) mod m])
    quantiles       rolling-origin log-ratio errors per horizon of this same procedure (indices recomputed at each
                    origin, period and smoothing parameters fixed), empirical quantiles: no normality assumption

The seasonal-strength measure lives here and the composition screen imports it, so the refusal and the answer
read one definition.

Native benchmark: (series, origin) pairs from the M4 Weekly admission series (the 118 reserved Micro/Industry series
excluded), every 13th origin back from the end of each training split, kept when the history before the origin has
F_S >= 0.9. Truth is the next 13 recorded weeks, always inside the training split: no instance reads a test split.
Score: the damped-trend genome's own negative mean scaled pinball loss. Baseline: repeat the last cycle, with
Gaussian quantiles from the seasonal differences. Competitor: the admitted damped-trend genome, unchanged.
"""
from __future__ import annotations

import math
from functools import lru_cache
from statistics import NormalDist

from . import forecasting as F
from .contract import Executable, GenomeError, IntelligenceGenome, answer, bounded_int, finite

WINDOW = 260                    # the damped-trend genome's fit window: the decomposition reads what Holt fits
MAX_PERIOD = 52
STRONG = 0.9                    # the composition screen's limit and this genome's native geometry
HORIZON = 13
MIN_ORIGIN = 80                 # a benchmark history keeps at least 80 values (three cycles of 26, enough origins)
LEVELS = F.LEVELS
LINEAGE = ("INTENT-20261007-POLYINTELLIGENCE-MIND-CONTINUATION", "founder directive 2026-11-22 items 1 and 4",
           "#374 residual CapabilityDeficit")


# ------------------------------------------------------------------ seasonal strength (one definition)
def _mean(xs):
    return sum(xs) / len(xs)


def _variance(xs):
    mu = _mean(xs)
    return sum((x - mu) ** 2 for x in xs) / len(xs)


def _detrended(y, m, offset=0):
    """(absolute index, value - centred moving average of length m) for every index the average covers."""
    n, half, out = len(y), m // 2, []
    prefix = [0.0]
    for v in y:
        prefix.append(prefix[-1] + v)
    for i in range(half, n - half):
        if m % 2:
            trend = (prefix[i + half + 1] - prefix[i - half]) / m
        else:
            trend = (0.5 * y[i - half] + (prefix[i + half] - prefix[i - half + 1]) + 0.5 * y[i + half]) / m
        out.append((offset + i, y[i] - trend))
    return out


def strength_at(y, m, offset=0) -> float:
    """Adjusted seasonal strength of period ``m``: 1 - Var(remainder)/Var(seasonal + remainder) scaled by
    (k - 1)/(k - m) for the m - 1 phase means fitted to k detrended values; 0.0 when undefined. One pass with
    per-phase sums: the remainder has phase means of zero, so its variance is the within-phase sum of squares / k."""
    sums, counts, total_sq, total, k = [0.0] * m, [0] * m, 0.0, 0.0, 0
    for i, v in _detrended(y, m, offset):
        p = i % m
        sums[p] += v
        counts[p] += 1
        total_sq += v * v
        total += v
        k += 1
    if k <= m:
        return 0.0
    variance = total_sq / k - (total / k) ** 2
    if variance <= 1e-15 * max(1.0, total_sq / k):
        return 0.0
    within = (total_sq - sum(sv * sv / c for sv, c in zip(sums, counts) if c)) / k
    return max(0.0, 1.0 - (within / variance) * (k - 1) / (k - m))


def seasonality(history) -> tuple[int, float] | None:
    """The strongest seasonal period of the last ``WINDOW`` values of ``history`` and its strength, or None when the
    history is not a list of finite numbers or too short for one period of three cycles."""
    if not isinstance(history, list) or not all(isinstance(v, (int, float)) and not isinstance(v, bool)
                                                and math.isfinite(v) for v in history):
        return None
    y = [float(v) for v in history[-WINDOW:]]
    periods = range(2, min(MAX_PERIOD, len(y) // 3) + 1)
    if not periods:
        return None
    scores = [(m, strength_at(y, m)) for m in periods]
    best = max(v for _, v in scores)
    # the shortest period within rounding of the best: an exact cycle of 7 is also one of 14 and 21
    return next((m, v) for m, v in scores if v >= best - 1e-9)


# ------------------------------------------------------------------ model
def _indices(y, m):
    """Centred log seasonal indices by absolute phase (t mod m), from the last WINDOW values of ``y``."""
    start = max(0, len(y) - WINDOW)
    logs = [math.log(v) for v in y[start:]]
    phases: dict = {}
    for i, v in _detrended(logs, m, offset=start):
        phases.setdefault(i % m, []).append(v)
    if len(phases) != m:
        raise GenomeError("fewer than one full cycle of detrended values")
    raw = [_mean(phases[p]) for p in range(m)]
    centre = _mean(raw)
    return [v - centre for v in raw]


def _point(y, m, params, horizon):
    s = _indices(y, m)
    z = [v / math.exp(s[t % m]) for t, v in enumerate(y)]
    path = F._holt_point(z, params, horizon)
    n = len(y)
    return [max(path[k] * math.exp(s[(n + k) % m]), 1e-9) for k in range(horizon)], s, z


def first_origin(n, m, horizon):
    """The first rolling origin: the damped-trend genome's (104 origins, never before 40 values), later when a
    prefix would hold fewer than three full cycles of the period."""
    return max(F.MIN_HISTORY - 20, 3 * m, n - F.ORIGINS - horizon)


def _series(data):
    y, horizon, levels = F._series(data)
    period = data.get("period")
    if period is not None:
        period = bounded_int(period, low=2, high=MAX_PERIOD, name="period")
        if 3 * period > min(len(y), WINDOW):
            raise GenomeError("a declared period needs three full cycles in the fit window")
    return y, horizon, levels, period


def distribution(data):
    y, horizon, levels, declared = _series(data)
    if declared is None:
        found = seasonality(y)
        if found is None:
            raise GenomeError("no period with three full cycles in the fit window")
        m, strength = found
    else:
        m, strength = declared, strength_at([float(v) for v in y[-WINDOW:]], declared)
    s = _indices(y, m)
    z = [v / math.exp(s[t % m]) for t, v in enumerate(y)]
    params = F.fit(z)

    def point_fn(prefix, p, h, config=F.DEFAULT_CONFIG):
        return _point(prefix, m, p, h)[0]
    point = point_fn(y, params, horizon)
    first = first_origin(len(y), m, horizon)
    errors = [[] for _ in range(horizon)]
    for o in range(first, len(y) - horizon + 1):
        path = point_fn(y[:o], params, horizon)
        for h in range(horizon):
            errors[h].append(math.log(y[o + h] / path[h]))
    origins = len(errors[0])
    if origins < 8:
        raise GenomeError("too few rolling origins for an empirical error distribution")
    quantiles = {f"{q:g}": [F._sig(point[h] * math.exp(F._empirical_quantile(sorted(errors[h]), q)))
                            for h in range(horizon)] for q in levels}
    out = {"point": [F._sig(v) for v in point], "levels": levels, "quantiles": quantiles}
    cert = {"period": m, "period_declared": declared is not None, "seasonal_strength": round(strength, 6),
            "log_indices": [F._sig(v) for v in s], "alpha": params[0], "beta": params[1], "phi": params[2],
            "fit_window": F.FIT_WINDOW, "rolling_origins": origins, "beta_set": list(F.DEFAULT_CONFIG["beta_set"]),
            "phi_set": list(F.DEFAULT_CONFIG["phi_set"]),
            "error_model": "empirical log_ratio quantiles per horizon of the seasonal procedure",
            "selection": "period by adjusted seasonal strength; Holt grid minimum of in-sample one-step squared "
                         "error on the seasonally adjusted series"}
    return out, cert


def solve(data, budget):
    out, cert = distribution(data)
    return answer(out, cert)


# ------------------------------------------------------------------ independent verifier
def _v_indices(y, m):
    """The verifier's own decomposition: explicit window sums, no prefix sums, phases counted by hand."""
    start = max(0, len(y) - WINDOW)
    logs = [math.log(v) for v in y[start:]]
    half, sums, counts = m // 2, [0.0] * m, [0] * m
    for i in range(half, len(logs) - half):
        if m % 2:
            trend = sum(logs[i - half:i + half + 1]) / m
        else:
            trend = (0.5 * logs[i - half] + sum(logs[i - half + 1:i + half]) + 0.5 * logs[i + half]) / m
        p = (start + i) % m
        sums[p] += logs[i] - trend
        counts[p] += 1
    if 0 in counts:
        return None
    raw = [a / b for a, b in zip(sums, counts)]
    c = sum(raw) / m
    return [v - c for v in raw]


def _v_point(y, m, p, horizon):
    s = _v_indices(y, m)
    if s is None:
        return None
    z = [v / math.exp(s[t % m]) for t, v in enumerate(y)]
    path = F._verify_point(z, p, F.FIT_WINDOW, horizon)
    return [max(path[k] * math.exp(s[(len(y) + k) % m]), 1e-9) for k in range(horizon)], s, z


def verify(data, output, certificate):
    try:
        y, horizon, levels, declared = _series(data)
    except GenomeError:
        return {"input_valid": False}
    cert = certificate if isinstance(certificate, dict) else {}
    out = output if isinstance(output, dict) else {}
    keys = [f"{q:g}" for q in levels]
    quantiles, point = out.get("quantiles"), out.get("point")
    if (not isinstance(quantiles, dict) or set(quantiles) != set(keys) or not isinstance(point, list)
            or len(point) != horizon or not all(isinstance(quantiles[k], list) and len(quantiles[k]) == horizon
                                                for k in keys)
            or not all(type(v) in (int, float) and math.isfinite(v)
                       for v in point + [v for k in keys for v in quantiles[k]])):
        return {"shape": False}
    m = cert.get("period")
    p = tuple(cert.get(k) for k in ("alpha", "beta", "phi"))
    if type(m) is not int or not 2 <= m <= MAX_PERIOD or not all(type(v) in (int, float) for v in p):
        return {"shape": True, "declared_configuration": False}
    window = [float(v) for v in y[-WINDOW:]]
    checks = {"shape": True, "levels_as_requested": out.get("levels") == levels,
              "quantiles_monotone_in_level": all(quantiles[a][h] <= quantiles[b][h] + 1e-9
                                                 for a, b in zip(keys, keys[1:]) for h in range(horizon)),
              "positive_and_finite": all(v > 0 for k in keys for v in quantiles[k])}
    if declared is not None:
        checks["period_is_the_declared_one"] = m == declared
    else:
        # the verifier's own scan: every candidate period's strength from its own decomposition of the raw window
        def v_strength(mm):
            half, phases, vals = mm // 2, {}, []
            for i in range(half, len(window) - half):
                w = window[i - half:i + half + 1]
                trend = sum(w) / mm if mm % 2 else (0.5 * w[0] + sum(w[1:-1]) + 0.5 * w[-1]) / mm
                phases.setdefault(i % mm, []).append(window[i] - trend)
                vals.append((i % mm, window[i] - trend))
            idx = {q: sum(v) / len(v) for q, v in phases.items()}
            c = sum(idx.values()) / len(idx)
            tot = _variance([v for _, v in vals])
            k = len(vals)
            if tot <= 0 or k <= mm:
                return 0.0
            return max(0.0, 1 - _variance([v - (idx[q] - c) for q, v in vals]) / tot * (k - 1) / (k - mm))
        scores = {mm: v_strength(mm) for mm in range(2, min(MAX_PERIOD, len(window) // 3) + 1)}
        best = max(scores.values())
        checks["period_is_the_strongest"] = (scores.get(m, -1.0) >= best - 1e-8
                                             and all(mm >= m for mm, v in scores.items() if v >= best - 1e-10))
    recomputed = _v_point(y, m, p, horizon)
    if recomputed is None:
        checks["indices_recomputed"] = False
        return checks
    path, s, z = recomputed
    checks["indices_recomputed"] = (isinstance(cert.get("log_indices"), list) and len(cert["log_indices"]) == m
                                    and all(math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-9)
                                            for a, b in zip(s, cert["log_indices"])))
    grid = [(a / 10, b, f) for a in range(1, 10) for b in F.DEFAULT_CONFIG["beta_set"]
            for f in F.DEFAULT_CONFIG["phi_set"]]
    zw = z[-F.FIT_WINDOW:]
    sse = {g: F._verify_sse(zw, g) for g in grid}
    checks["parameters_are_the_grid_selection"] = p in sse and sse[p] <= min(sse.values()) * (1 + 1e-9) + \
        1e-12 * max(zw) ** 2
    tol = 1e-9 * max(y)
    checks["point_recomputed"] = all(math.isclose(a, b, rel_tol=1e-6, abs_tol=tol) for a, b in zip(path, point))
    n = len(y)
    first = max(F.MIN_HISTORY - 20, 3 * m, n - F.ORIGINS - horizon)    # the verifier's own statement of the rule
    errors = [[] for _ in range(horizon)]
    for o in range(first, n - horizon + 1):
        r = _v_point(y[:o], m, p, horizon)
        if r is None:
            checks["quantiles_recomputed"] = False
            return checks
        for h in range(horizon):
            errors[h].append(math.log(y[o + h] / r[0][h]))
    checks["rolling_origins_as_declared"] = cert.get("rolling_origins") == len(errors[0])
    expected = {k: [path[h] * math.exp(F._verify_quantile(errors[h], q)) for h in range(horizon)]
                for q, k in zip(levels, keys)}
    checks["quantiles_recomputed"] = all(math.isclose(a, b, rel_tol=1e-6, abs_tol=tol)
                                         for k in keys for a, b in zip(expected[k], quantiles[k]))
    return checks


# ------------------------------------------------------------------ benchmark
@lru_cache(maxsize=1)
def pool() -> tuple:
    """Every (series id, origin): origins every 13th value back from the end of each admission series' training
    split, history before the origin at least MIN_ORIGIN long and seasonal at F_S >= STRONG."""
    out = []
    for s in F.admission_series():
        y = s["train"]
        o = len(y) - HORIZON
        while o >= MIN_ORIGIN:
            found = seasonality(y[:o])
            if found is not None and found[1] >= STRONG:
                out.append((s["id"], o))
            o -= HORIZON
    return tuple(out)


def _draw(seed):
    items = pool()
    return items[(seed * 7919) % len(items)]


def instance_key(seed) -> str:
    sid, origin = _draw(seed)
    return f"{sid}@{origin}"


@lru_cache(maxsize=None)
def _train(sid):
    return next(s["train"] for s in F.admission_series() if s["id"] == sid)


def instance(seed):
    sid, origin = _draw(seed)
    y = _train(sid)
    return ({"history": y[:origin], "horizon": HORIZON, "levels": list(LEVELS), "series_id": sid, "origin": origin},
            {"actual": y[origin:origin + HORIZON]})


def score(data, truth, output):
    return F.score(data, truth, output)


def seasonal_naive(data):
    """Baseline: repeat the last cycle; Gaussian quantiles from the seasonal differences, widening per cycle."""
    y, horizon, levels, declared = _series(data)
    m = declared or (seasonality(y) or (None,))[0]
    if m is None:
        return None
    w = y[-WINDOW:]
    diffs = [b - a for a, b in zip(w[:-m], w[m:])]
    sd = math.sqrt(sum(d * d for d in diffs) / len(diffs))
    z = {q: NormalDist().inv_cdf(q) for q in levels}
    point = [y[len(y) - m + (k % m)] for k in range(horizon)]
    return {"point": point, "levels": levels,
            "quantiles": {f"{q:g}": [max(point[k] + z[q] * sd * math.sqrt(k // m + 1), 1e-9) for k in range(horizon)]
                          for q in levels}}


def damped_trend(data):
    """Competitor: the admitted damped-trend genome on the same history, unchanged."""
    y, horizon, levels, _ = _series(data)
    return F._distribution({"history": y, "horizon": horizon, "levels": levels}, "holt")[0]


def subregion(data) -> str:
    found = seasonality(data["history"])
    m = found[0] if found else 0
    return "short_period(<=8)" if m <= 8 else "quarter_period(9-17)" if m <= 17 else \
        "half_year(18-34)" if m <= 34 else "year_period(35-52)"


INTELLIGENCES = [
    Executable(
        genome=IntelligenceGenome(
            intelligence_id="solver.forecast.seasonal_damped_quantiles", version="1.0.0",
            family="forecast_seasonal_quantile", layer=3, operation="forecast_seasonal_distribution",
            epistemic_class="prediction", subgeometry="univariate positive time series with strong seasonality "
                                                     "(adjusted F_S >= 0.9, period 2-52), horizon 1-26",
            source_provenance="classical multiplicative decomposition (centred moving average, phase means); "
                              "seasonal strength after Wang, Smith & Hyndman (2006), adjusted for fitted phase means; "
                              "damped Holt (Gardner & McKenzie 1985) as in solver.forecast.damped_trend_quantiles",
            buildability="BUILDABLE_NOW", native_representation="ordered history of positive values",
            required_inputs=("history", "horizon", "levels"),
            output_contract={"point": "[h]", "levels": "[q]", "quantiles": "{q: [h]}"},
            algorithm_or_runtime="period by adjusted seasonal strength; log seasonal indices; damped Holt on the "
                                 "adjusted series; re-seasoned; empirical log-ratio error quantiles per horizon",
            parameters={"window": WINDOW, "max_period": MAX_PERIOD, "holt_grid": "the damped-trend genome's",
                        "rolling_origins": F.ORIGINS, "first_origin": "max(40, 3 x period, n - 104 - horizon)"},
            memory_model="stateless (refits on every call)",
            learning_rule="period, indices and smoothing re-selected per call",
            composition_inputs=("history",), composition_outputs=("quantiles", "point"),
            evidence_type="forecast_distribution",
            verification_method="independent period scan, decomposition and damped-trend recursion; every point and "
                                "quantile recomputed; grid selection checked",
            confidence_semantics="empirical predictive quantiles from this procedure's own past errors; calibration "
                                 "is measured by pinball loss, never asserted",
            resource_profile="pure Python; one Holt grid fit and about 104 decompositions of <= 260 points",
            latency_profile="tens to hundreds of milliseconds",
            known_strengths=("repeating patterns the damped-trend genome cannot follow",
                             "calibrated to the series' own error history"),
            known_failure_modes=("a seasonal pattern that changes shape within the fit window",
                                 "multiple seasonal periods (only the strongest is modelled)",
                                 "structural breaks after the history"),
            counterindications=("non-positive series", "fewer than 60 observations", "no repeating pattern"),
            abstention_conditions=("no period with three full cycles in the fit window", "too few rolling origins"),
            benchmark_suite="M4 Weekly admission series, (series, origin) pairs with F_S >= 0.9 before the origin, "
                            "truth inside the training split; dev seeds 0-9",
            baseline="repeat the last cycle with Gaussian seasonal-difference quantiles",
            competitor="solver.forecast.damped_trend_quantiles (the admitted damped-trend genome), unchanged",
            lineage=LINEAGE),
        solve=solve, verify=verify, instance=instance, instance_key=instance_key, score=score,
        baseline=seasonal_naive, competitor=damped_trend, subregion=subregion, tolerance=1e-9),
]
