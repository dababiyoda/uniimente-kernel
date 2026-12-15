"""Layer 3 forecasting intelligence: a robust, level-shift-aware predictive distribution for noisy positive series.

Why it exists. P6 F9 (draft PR #383) found on its development data that each CI job's median of its last 20
durations predicted the job's next durations better than ``forecast_quantile`` (damped-trend Holt with rolling-origin
error quantiles, ``forecasting.py``). Durations, latencies and similar operational series are positive, heavy-tailed
(retries and stragglers make occasional large spikes) and shift level when the thing measured changes (a new runner, a
bigger test suite). A squared-error smoother chases the spikes and its rolling-origin errors mix regimes. This genome
is the robust option, built as its own family with the same input and output contract as ``forecast_distribution``
(history, horizon, levels -> point, levels, quantiles), so a composition that takes that contract can take this one.
It does not use, read or reproduce F9's frozen CI data (``cortex/evaluation/data/ci_jobs_*``).

``forecast_robust_median`` (operation ``forecast_distribution_robust``). All arithmetic is on z = log y (positive
series; multiplicative noise becomes additive and every forecast stays positive):

1. level-shift detection, online, left to right: with the current segment starting at s, at each t the last
   ``RF_K`` values are compared with the reference window (the segment's values before them, at most ``RF_WINDOW``);
   a shift is declared when the recent median differs from the reference median by more than ``RF_TAU`` robust
   standard deviations (1.4826 MAD of the reference, floored at ``RF_SIGMA_FLOOR``) and at least ``RF_RUN`` of the
   recent values lie beyond half that distance on the same side; it starts at the first recent value beyond half the
   distance on that side. A lone spike moves neither the recent median nor the run count, so it is not a shift;
2. level: the median of the current segment's last ``RF_WINDOW`` values (the rolling-window median F9 found strong,
   with the window cut at the detected shift instead of fixed);
3. trend, only when the data insist: a Mann-Kendall test on that window (at least ``RF_MIN_TREND`` values); when
   |Z| exceeds ``RF_TREND_Z`` (two-sided 1%), the Theil-Sen slope and intercept replace the median and the slope is
   damped by ``RF_PHI`` per step ahead;
4. noise: residuals of the last ``RF_RESID`` observations, each against its own segment's level (the current
   segment's against its trend line when one is fitted), pooled across segments: in log space a multiplicative noise
   law does not depend on the level, so short post-shift segments borrow the older segments' tails;
5. future shifts: the observed jumps between consecutive segment levels and the shift rate rho = (shifts + 0.5) /
   (n + 1); at horizon h a shift has happened with probability pi_h = 1 - (1 - rho)^h, so the predictive distribution
   of z at h is the mixture (1 - pi_h) [level_h + residual] + pi_h [level_h + residual + jump] (no jump component
   when no shift was seen);
6. quantiles: the weighted empirical quantile of that mixture (midpoint-interpolated), exponentiated. The point path
   is exp(level_h).

Native geometry (declared in ``greg/cognition/worlds.py``; synthetic, a *simulated world*): positive series of 80-260
observations with a 13-step continuation; log-space Student-t noise and positive spikes. Four regimes by seed mod 4:
level shifts (heavy tails, spikes, random level shifts), spiky stationary (no shifts, heavier tails, more spikes),
trend with shifts (a drifting log level, Holt's home ground), light AR (Gaussian AR(1) noise, rare shifts, no spikes).
Truth: the generator's realised continuation. Score: the same negative mean scaled pinball loss as
``forecast_quantile`` (its ``score``), so the two are judged on one scale.

Arms (declared before any development run):
* baseline: naive last value with Gaussian random-walk quantiles (``forecasting.naive_gaussian``, the forecasting
  family's declared baseline);
* competitor: ``forecast_quantile`` itself (``forecasting.solve``: damped Holt, grid-selected, rolling-origin
  empirical log-ratio error quantiles), the genome F9 found weaker on CI durations. It is a mature, admitted
  (DEFAULT_FOR_GEOMETRY on M4 Weekly) method on the same contract.

Verification (independent recomputation, the verifier's own code): the segments are re-detected with the verifier's
own scan; the level, trend test, slope, residual pool, jump set and shift rate are recomputed; every published quantile
and the point path are recomputed with the verifier's own weighted quantile; quantiles must be monotone in level and
positive; the certificate's declared segments, level and slope must match.

Disclosure (directive requirement 4): the constants, the regimes, the generator, the baseline and the competitor were
written before any development run. Changes made after seeing development results are recorded in
``notes["disclosures"]``.

Everything is read-only computation: no files, network, subprocesses or environment access; no output creates
authority. Development seeds 0-9 only.
"""
from __future__ import annotations

import math
import random

from .contract import Executable, GenomeError, IntelligenceGenome, answer, bounded_int, finite

LINEAGE = ("INTENT-20261007-POLYINTELLIGENCE-MIND-CONTINUATION", "INTENT-20261007-VERIFIED-POLYINTELLIGENCE-LIFT",
           "docs/collaboration/MIND-COVERAGE-2026-10-21.md item L3.fc.time_series (one forecasting genome; no robust "
           "option for heavy-tailed, level-shifting series)",
           "P6 F9 development finding (draft PR #383): a rolling median of the last 20 durations beat forecast_quantile "
           "on CI job durations",
           "v11 coverage-gap wave, lane B (uniimente-kernel issue #96 claim 7743142928)")

LEVELS = (0.05, 0.1, 0.25, 0.5, 0.75, 0.9, 0.95)
RF_MIN_HISTORY, RF_MAX_HISTORY = 24, 3000
RF_K = 6                 # length of the recent block a shift is tested on
RF_RUN = 5               # recent values that must lie beyond half the threshold on the shift's side
RF_TAU = 3.0             # shift threshold in robust standard deviations (1.4826 MAD)
RF_SIGMA_FLOOR = 1e-3    # floor of the robust standard deviation in log units
RF_WINDOW = 60           # most recent observations of a segment used for its level
RF_RESID = 120           # residual memory pooled across segments
RF_MIN_TREND = 12        # values needed before a trend is tested
RF_TREND_Z = 2.5758      # two-sided 1% Mann-Kendall threshold
RF_PHI = 0.9             # damping of a fitted slope per step ahead
_DEV = "seeds 0-9 dev, held-out seeds fixed by the admission freeze"
RF_REGIMES = ("level_shifts", "spiky_stationary", "trend_shifts", "light_ar")


# ------------------------------------------------------------------ input
def _series(data):
    if not isinstance(data, dict):
        raise GenomeError("data must be a JSON object")
    h = data.get("history")
    if not isinstance(h, list) or not RF_MIN_HISTORY <= len(h) <= RF_MAX_HISTORY:
        raise GenomeError(f"history of {RF_MIN_HISTORY}-{RF_MAX_HISTORY} positive values required")
    values = [finite(v, low=1e-9, high=1e12, name="history value") for v in h]
    horizon = bounded_int(data.get("horizon", 13), low=1, high=26, name="horizon")
    levels = data.get("levels", list(LEVELS))
    if not isinstance(levels, list) or not 1 <= len(levels) <= 41:
        raise GenomeError("1-41 quantile levels required")
    levels = sorted({finite(q, low=1e-6, high=1 - 1e-6, name="level") for q in levels})
    if len({f"{q:g}" for q in levels}) != len(levels):
        raise GenomeError("quantile levels must stay distinct at six significant digits")
    return values, horizon, levels


def _median(xs):
    v = sorted(xs)
    n = len(v)
    return v[n // 2] if n % 2 else 0.5 * (v[n // 2 - 1] + v[n // 2])


def _sig(v):
    return float(f"{v:.12g}")


# ------------------------------------------------------------------ mechanism
def _segments(z):
    """Online robust level-shift scan -> list of segment start indices (the first is 0)."""
    starts, s, t = [0], 0, 2 * RF_K - 1
    while t < len(z):
        ref = z[max(s, t - RF_K - RF_WINDOW + 1):t - RF_K + 1]
        if len(ref) >= RF_K:
            recent = z[t - RF_K + 1:t + 1]
            mid = _median(ref)
            sigma = max(1.4826 * _median([abs(v - mid) for v in ref]), RF_SIGMA_FLOOR)
            diff = _median(recent) - mid
            side = 1.0 if diff > 0 else -1.0
            run = sum(1 for v in recent if side * (v - mid) > 0.5 * RF_TAU * sigma)
            if abs(diff) > RF_TAU * sigma and run >= RF_RUN:
                # localise: the shift starts at the block's first value beyond half the threshold on its side
                s = next(i for i in range(t - RF_K + 1, t + 1) if side * (z[i] - mid) > 0.5 * RF_TAU * sigma)
                starts.append(s)
                t = s + 2 * RF_K - 1
                continue
        t += 1
    return starts


def _mann_kendall_z(w):
    n = len(w)
    s = 0
    for i in range(n - 1):
        for j in range(i + 1, n):
            d = w[j] - w[i]
            s += (d > 0) - (d < 0)
    var = n * (n - 1) * (2 * n + 5) / 18.0
    return 0.0 if s == 0 else (s - (1 if s > 0 else -1)) / math.sqrt(var)


def _theil_sen(w):
    slopes = [(w[j] - w[i]) / (j - i) for i in range(len(w) - 1) for j in range(i + 1, len(w))]
    slope = _median(slopes)
    intercept = _median([v - slope * i for i, v in enumerate(w)])
    return slope, intercept


def _weighted_quantile(pairs, q):
    """pairs: [(value, weight)] with weights summing to 1. Midpoint-interpolated weighted empirical quantile."""
    pairs = sorted(pairs)
    acc, mids = 0.0, []
    for v, w in pairs:
        mids.append(acc + w / 2.0)
        acc += w
    if q <= mids[0]:
        return pairs[0][0]
    if q >= mids[-1]:
        return pairs[-1][0]
    lo, hi = 0, len(mids) - 1
    while hi - lo > 1:
        m = (lo + hi) // 2
        if mids[m] <= q:
            lo = m
        else:
            hi = m
    span = mids[hi] - mids[lo]
    frac = 0.0 if span <= 0 else (q - mids[lo]) / span
    return pairs[lo][0] + (pairs[hi][0] - pairs[lo][0]) * frac


def model(y):
    """The fitted robust model of a history: segments, levels, trend, residual pool, jumps and shift rate."""
    z = [math.log(v) for v in y]
    n = len(z)
    starts = _segments(z)
    bounds = list(zip(starts, starts[1:] + [n]))
    medians = [_median(z[max(a, b - RF_WINDOW):b]) for a, b in bounds]
    a, b = bounds[-1]
    w = z[max(a, b - RF_WINDOW):b]
    mk = _mann_kendall_z(w) if len(w) >= RF_MIN_TREND else 0.0
    if abs(mk) > RF_TREND_Z:
        slope, intercept = _theil_sen(w)
        level = intercept + slope * (len(w) - 1)
    else:
        slope, intercept, level = 0.0, medians[-1], medians[-1]
    first = max(a, b - RF_WINDOW)
    resid = []
    for i in range(max(0, n - RF_RESID), n):
        j = max(k for k, s in enumerate(starts) if s <= i)
        if j == len(starts) - 1 and slope != 0.0 and i >= first:
            resid.append(z[i] - (intercept + slope * (i - first)))
        else:
            resid.append(z[i] - medians[j])
    jumps = [medians[j + 1] - medians[j] for j in range(len(medians) - 1)]
    rate = (len(jumps) + 0.5) / (n + 1)
    return {"starts": starts, "medians": medians, "level": level, "slope": slope, "trend_z": mk,
            "residuals": resid, "jumps": jumps, "rate": rate}


def distribution(data):
    y, horizon, levels = _series(data)
    m = model(y)
    need = max(1.0 / min(q, 1 - q) for q in levels)
    if len(m["residuals"]) < need:
        return None, m, levels
    point, paths, damp = [], {f"{q:g}": [] for q in levels}, 0.0
    nr, nj = len(m["residuals"]), len(m["jumps"])
    for h in range(1, horizon + 1):
        damp += RF_PHI ** h
        lev = m["level"] + m["slope"] * damp
        pi = 1.0 - (1.0 - m["rate"]) ** h if nj else 0.0
        pairs = [(r, (1.0 - pi) / nr) for r in m["residuals"]]
        if nj:
            pairs += [(r + j, pi / (nr * nj)) for r in m["residuals"] for j in m["jumps"]]
        point.append(_sig(math.exp(lev)))
        for q in levels:
            paths[f"{q:g}"].append(_sig(max(math.exp(lev + _weighted_quantile(pairs, q)), 1e-9)))
    return {"point": point, "levels": levels, "quantiles": paths}, m, levels


def solve(data, budget=None):
    out, m, levels = distribution(data)
    certificate = {"log_space": True, "segment_starts": m["starts"],
                   "segment_levels": [_sig(v) for v in m["medians"]], "level": _sig(m["level"]),
                   "slope": _sig(m["slope"]), "trend_z": _sig(m["trend_z"]), "shift_rate": _sig(m["rate"]),
                   "residuals_pooled": len(m["residuals"]), "jumps_seen": len(m["jumps"]),
                   "parameters": {"k": RF_K, "run": RF_RUN, "tau": RF_TAU, "sigma_floor": RF_SIGMA_FLOOR,
                                  "window": RF_WINDOW, "residual_memory": RF_RESID, "min_trend": RF_MIN_TREND,
                                  "trend_z": RF_TREND_Z, "phi": RF_PHI}}
    if out is None:
        return answer(None, certificate, status="ABSTAIN",
                      missing=[f"{len(m['residuals'])} pooled residuals cannot support the most extreme requested "
                               "level without extrapolation"])
    return answer(out, certificate)


# ------------------------------------------------------------------ independent verifier
def _v_median(values):
    ordered = sorted(values)
    half = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[half]
    return (ordered[half - 1] + ordered[half]) / 2


def _v_scan(z):
    """The verifier's own shift scan (a for-loop with an explicit resume index)."""
    cuts, start, resume = [0], 0, 2 * RF_K - 1
    for t in range(len(z)):
        if t < resume:
            continue
        lo = max(start, t - RF_K - RF_WINDOW + 1)
        reference = z[lo:t - RF_K + 1]
        if len(reference) < RF_K:
            continue
        block = z[t - RF_K + 1:t + 1]
        centre = _v_median(reference)
        spread = max(1.4826 * _v_median([abs(v - centre) for v in reference]), RF_SIGMA_FLOOR)
        move = _v_median(block) - centre
        sign = 1 if move > 0 else -1
        beyond = len([v for v in block if sign * (v - centre) > RF_TAU * spread / 2])
        if abs(move) > RF_TAU * spread and beyond >= RF_RUN:
            start = min(i for i in range(t - RF_K + 1, t + 1) if sign * (z[i] - centre) > RF_TAU * spread / 2)
            cuts.append(start)
            resume = start + 2 * RF_K - 1
    return cuts


def _v_quantile(values, weights, q):
    order = sorted(range(len(values)), key=lambda i: (values[i], weights[i]))
    xs = [values[i] for i in order]
    centres, running = [], 0.0
    for i in order:
        centres.append(running + weights[i] * 0.5)
        running += weights[i]
    if q <= centres[0]:
        return xs[0]
    for i in range(1, len(xs)):
        if q < centres[i]:
            gap = centres[i] - centres[i - 1]
            return xs[i - 1] + (xs[i] - xs[i - 1]) * ((q - centres[i - 1]) / gap if gap > 0 else 0.0)
    return xs[-1]


def verify(data, output, certificate):
    """Re-detect the segments and recompute level, trend, residual pool, jumps and every published value."""
    y, horizon, levels = _series(data)
    out = output if isinstance(output, dict) else {}
    cert = certificate if isinstance(certificate, dict) else {}
    keys = [f"{q:g}" for q in levels]
    quantiles, point = out.get("quantiles"), out.get("point")
    if (not isinstance(quantiles, dict) or set(quantiles) != set(keys) or not isinstance(point, list)
            or len(point) != horizon or not all(isinstance(quantiles[k], list) and len(quantiles[k]) == horizon
                                                for k in keys)
            or not all(type(v) in (int, float) and math.isfinite(v) for v in point + [v for k in keys
                                                                                      for v in quantiles[k]])):
        return {"shape": False}
    z = [math.log(v) for v in y]
    n = len(z)
    cuts = _v_scan(z)
    ends = cuts[1:] + [n]
    levels_seg = [_v_median(z[max(a, e - RF_WINDOW):e]) for a, e in zip(cuts, ends)]
    window = z[max(cuts[-1], n - RF_WINDOW):n]
    first = max(cuts[-1], n - RF_WINDOW)
    s = 0
    for i, a in enumerate(window):
        for b in window[i + 1:]:
            s += 1 if b > a else (-1 if b < a else 0)
    m = len(window)
    zstat = 0.0 if s == 0 or m < RF_MIN_TREND else (s - math.copysign(1, s)) / math.sqrt(m * (m - 1) * (2 * m + 5) / 18)
    if abs(zstat) > RF_TREND_Z:
        slope = _v_median([(window[j] - window[i]) / (j - i) for i in range(m) for j in range(i + 1, m)])
        intercept = _v_median([v - slope * i for i, v in enumerate(window)])
        level = intercept + slope * (m - 1)
    else:
        slope, intercept, level = 0.0, levels_seg[-1], levels_seg[-1]
    resid = []
    for i in range(max(0, n - RF_RESID), n):
        seg = sum(1 for c in cuts if c <= i) - 1
        trended = seg == len(cuts) - 1 and slope != 0.0 and i >= first
        resid.append(z[i] - (intercept + slope * (i - first)) if trended else z[i] - levels_seg[seg])
    jumps = [b - a for a, b in zip(levels_seg, levels_seg[1:])]
    rate = (len(jumps) + 0.5) / (n + 1)

    def close(a, b):
        return math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-9)
    checks = {"shape": True, "levels_as_requested": out.get("levels") == levels,
              "segments_redetected": cert.get("segment_starts") == cuts,
              "level_and_slope_recomputed": (type(cert.get("level")) in (int, float)
                                             and type(cert.get("slope")) in (int, float)
                                             and close(cert["level"], level) and close(cert["slope"], slope)),
              "quantiles_monotone_in_level": all(quantiles[a][h] <= quantiles[b][h] * (1 + 1e-12)
                                                 for a, b in zip(keys, keys[1:]) for h in range(horizon)),
              "positive_and_finite": all(v > 0 for k in keys for v in quantiles[k]) and all(v > 0 for v in point)}
    nr, nj = len(resid), len(jumps)
    expected_point, expected = [], {k: [] for k in keys}
    acc = 0.0
    for h in range(1, horizon + 1):
        acc += RF_PHI ** h
        lev = level + slope * acc
        pi = 1.0 - (1.0 - rate) ** h if nj else 0.0
        values = list(resid) + [r + j for r in resid for j in jumps]
        weights = [(1.0 - pi) / nr] * nr + ([pi / (nr * nj)] * (nr * nj) if nj else [])
        expected_point.append(math.exp(lev))
        for q, k in zip(levels, keys):
            expected[k].append(max(math.exp(lev + _v_quantile(values, weights, q)), 1e-9))
    checks["point_recomputed"] = all(close(a, b) for a, b in zip(expected_point, point))
    checks["quantiles_recomputed"] = all(close(a, b) for k in keys for a, b in zip(expected[k], quantiles[k]))
    return checks


# ------------------------------------------------------------------ arms, world and score
def naive_baseline(data):
    from . import forecasting
    return forecasting.naive_gaussian(data)


def holt_competitor(data):
    """``forecast_quantile`` itself, unchanged, on the same request."""
    from . import forecasting
    out = forecasting.solve(data, None)
    return out["output"] if out["status"] == "ANSWER" else None


def score(data, truth, output):
    """``forecast_quantile``'s score (negative mean scaled pinball loss), so both families share one scale."""
    from . import forecasting
    return forecasting.score(data, truth, output)


def _student_t(r, nu):
    return r.gauss(0.0, 1.0) / math.sqrt(r.gammavariate(nu / 2.0, 2.0) / nu)


def instance(seed):
    """A seeded synthetic positive series (module docstring). Truth: the realised 13-step continuation."""
    r = random.Random(f"genome:forecast_robust_median:{seed}")
    regime = RF_REGIMES[seed % 4]
    n, horizon = r.randint(80, 260), 13
    level = math.log(r.uniform(20.0, 2000.0))
    shift_p = {"level_shifts": r.uniform(0.005, 0.02), "spiky_stationary": 0.0,
               "trend_shifts": r.uniform(0.003, 0.01), "light_ar": 0.004}[regime]
    nu, scale = {"level_shifts": (3.0, 0.12), "spiky_stationary": (2.5, 0.12), "trend_shifts": (4.0, 0.08),
                 "light_ar": (None, 0.1)}[regime]
    spike_p = {"level_shifts": 0.03, "spiky_stationary": 0.06, "trend_shifts": 0.02, "light_ar": 0.0}[regime]
    drift = r.choice((-1, 1)) * r.uniform(0.003, 0.012) if regime == "trend_shifts" else 0.0
    forced = r.randint(n // 3, n - 20) if regime == "level_shifts" else None
    ar, z = 0.0, []
    for t in range(n + horizon):
        if t == forced or (t > 0 and r.random() < shift_p):
            jump = r.gauss(0.0, 0.5)
            level += jump if abs(jump) >= 0.2 else math.copysign(0.2, jump)
        level += drift
        if nu is None:
            ar = 0.6 * ar + r.gauss(0.0, scale)
            noise = ar
        else:
            noise = scale * _student_t(r, nu)
        spike = math.log(r.uniform(2.0, 6.0)) if r.random() < spike_p else 0.0
        z.append(level + noise + spike)
    y = [round(math.exp(v), 6) or 1e-6 for v in z]
    data = {"history": y[:n], "horizon": horizon, "levels": list(LEVELS)}
    return data, {"actual": y[n:], "regime": regime}


def subregion(data):
    """From the data alone: tail weight of the log changes (excess kurtosis above 3 is heavy) and whether a level
    shift is visible (the robust scan finds a segment)."""
    z = [math.log(v) for v in data["history"]]
    d = [b - a for a, b in zip(z, z[1:])]
    mu = sum(d) / len(d)
    var = sum((x - mu) ** 2 for x in d) / len(d) or 1e-12
    kurt = sum((x - mu) ** 4 for x in d) / len(d) / var ** 2 - 3.0
    return f"{'heavy' if kurt > 3 else 'light'}_tails/{'shifted' if len(_segments(z)) > 1 else 'one_level'}"


INTELLIGENCES = [
    Executable(
        genome=IntelligenceGenome(
            intelligence_id="solver.forecast.robust_median_shift", version="1.0.0", family="forecast_robust_median",
            layer=3, operation="forecast_distribution_robust", epistemic_class="prediction",
            subgeometry="univariate positive time series with heavy-tailed (spiky) multiplicative noise and level "
                        "shifts, horizon 1-26",
            source_provenance="rolling-window median forecasting (P6 F9 development finding, PR #383); robust "
                              "change-point detection with MAD scale (Hampel 1974; Rousseeuw and Croux 1993); "
                              "Mann (1945) and Kendall (1975) trend test; Theil (1950) and Sen (1968) slope; "
                              "Gardner and McKenzie (1985) damping; empirical predictive quantiles",
            buildability="BUILDABLE_NOW",
            native_representation="ordered history of positive values",
            required_inputs=("history", "horizon", "levels"),
            output_contract={"point": "[h]", "levels": "[q]", "quantiles": "{q: [h]}"},
            algorithm_or_runtime="log space: online MAD-scaled level-shift scan -> rolling median of the current "
                                 "segment (Theil-Sen trend only if Mann-Kendall rejects at 1%) -> residuals pooled "
                                 "across segments -> mixture with observed jumps at the empirical shift rate -> "
                                 "weighted empirical quantiles",
            parameters={"k": RF_K, "run": RF_RUN, "tau": RF_TAU, "sigma_floor": RF_SIGMA_FLOOR, "window": RF_WINDOW,
                        "residual_memory": RF_RESID, "min_trend": RF_MIN_TREND, "trend_z": RF_TREND_Z,
                        "phi": RF_PHI, "min_history": RF_MIN_HISTORY},
            memory_model="stateless (refits on every call)",
            learning_rule="none across calls; segments, level, trend and noise re-estimated per call",
            composition_inputs=("history",), composition_outputs=("quantiles", "point"),
            evidence_type="forecast_distribution",
            verification_method="independent re-detection of the segments and recomputation of level, trend, "
                                "residual pool, jumps, point path and every quantile; monotonicity and positivity",
            confidence_semantics="empirical predictive quantiles from the series' own residuals and observed level "
                                 "shifts; calibration is measured by pinball loss, never asserted",
            resource_profile="pure Python; O(n x window log window) scan, O(window^2) trend test, O(horizon x "
                             "residuals x jumps log) quantiles",
            latency_profile="milliseconds to tens of milliseconds",
            known_strengths=("a spike moves neither the level nor the detector",
                             "after a detected shift the level uses only post-shift values",
                             "post-shift tails borrow pre-shift residuals (log-space noise is level-free)",
                             "works from 24 observations"),
            known_failure_modes=(
                "a sustained trend below the 1% Mann-Kendall threshold is forecast flat",
                "a gradual ramp is cut into several shifts or missed",
                "a shift in the last RF_K - 1 observations is not yet detected; the level lags it",
                "additive noise near zero is distorted by the log transform",
                "seasonality is not modelled",
                "measured only on a simulated world"),
            counterindications=("non-positive series", "strong seasonality", "smooth trends (use forecast_quantile)",
                                "fewer than 24 observations"),
            abstention_conditions=("fewer pooled residuals than 1 / min(q, 1 - q) for a requested level (ABSTAIN)",
                                   "malformed request (refused with a GenomeError)"),
            benchmark_suite="simulated world (synthetic): positive series of 80-260 observations with a 13-step "
                            "continuation; log-space Student-t noise and positive spikes; regimes by seed mod 4: "
                            "level shifts, spiky stationary, trend with shifts, light AR; scored by "
                            "forecast_quantile's negative mean scaled pinball loss; " + _DEV,
            baseline="naive last value with Gaussian random-walk quantiles (forecasting.naive_gaussian)",
            competitor="forecast_quantile: damped Holt with rolling-origin empirical log-ratio error quantiles",
            lineage=LINEAGE),
        solve=solve, verify=verify, instance=instance, score=score, baseline=naive_baseline,
        competitor=holt_competitor, subregion=subregion, tolerance=1e-9,
        notes={"contract": "same input and output contract as forecast_distribution; its own family and operation",
               "f9_data": "never reads cortex/evaluation/data/ci_jobs_* (F9's frozen evaluation)",
               "score": "forecast_quantile.score, unchanged",
               "disclosures": "after the first development run (seeds 0-9) a unit test showed the detector placing a "
                              "shift one observation early (the first block that fires holds one pre-shift value); "
                              "the shift now starts at the block's first value beyond half the threshold on the "
                              "shift's side, in the solver and the verifier. No constant, regime, generator, "
                              "baseline or competitor changed. Development results before the fix: 9-1 against the "
                              "baseline, 7-3 against forecast_quantile (mean quality -0.4047 against -0.4268); "
                              "after it, the same counts (9-1, 7-3) and mean quality -0.3966"}),
]
