"""Layer 3 short-cycle seasonal forecasting: the predictive distribution for strongly seasonal histories of period < 18.

``forecast_short_cycle_quantile`` (operation ``forecast_short_cycle_distribution``). The seasonal genome
(``forecasting_seasonal.py``, admitted DEFAULT_FOR_GEOMETRY in run 2026-12-15-v11) was measured only on M4 Weekly
histories whose periods were 35-52, so the forecast compositions route a counterindicated history to it only when its
fundamental period lies in 18-52, and refuse short cycles (a weekly cycle in daily data) for want of evidence. This
genome is the short-cycle specialisation of the same method, measured on short-cycle data:

    period      the strongest period in 2..17 by the seasonal genome's adjusted strength F_S (one definition,
                imported), then folded to its fundamental cycle: the shortest divisor d of m whose strength is within
                0.01 of m's (rounding and noise lift an exact 7-day cycle onto 14)
    model       the seasonal genome's decomposition and damped-trend smoother with that period declared
                (multiplicative log indices, damped Holt on the adjusted series, rolling-origin empirical quantiles)

What differs from the seasonal genome is the period search: a shorter scan (cheaper) and harmonic folding (the
seasonal genome picks the shortest period within 1e-9 of the best, which a noisy doubled cycle defeats).

Native benchmark: (series, origin) pairs from two public half-hourly demand records already in the repository
(cortex/evaluation/data: NYC Uber pickups 2015, 181 days, and a bank call centre, 164 days), as daily totals and
per-half-hour-block daily series, every second origin back from 14 days before the end, kept when the history
before the origin has at least 60 days and short-period strength F_S >= 0.8. Truth: the next 14 recorded days.
Score: the damped-trend genome's negative mean scaled pinball loss. Baseline: repeat the last cycle (the seasonal
genome's Gaussian seasonal naive). Competitor: the admitted seasonal genome, unchanged (it scans 2-52).
Exposure: these records were held out in the P6 composition-lift runs v3 and v5 (a different question: staffing
plans, not forecast distributions); they were read during this genome's calibration.
"""
from __future__ import annotations

import gzip
import json
from functools import lru_cache
from pathlib import Path

from . import forecasting as F
from . import forecasting_seasonal as FS
from .contract import Executable, GenomeError, IntelligenceGenome, answer

MAX_SHORT = 17
STRONG_SHORT = 0.8
HARMONIC_TOLERANCE = 0.01
HORIZON = 14
MIN_ORIGIN = 60
ORIGIN_STEP = 2
ROOT = Path(__file__).resolve().parents[3]
UBER = ROOT / "cortex/evaluation/data/uber_nyc_2015_halfhour.json.gz"
BANK = ROOT / "cortex/evaluation/data/bank_calls_halfhour.json.gz"
LINEAGE = ("INTENT-20261007-POLYINTELLIGENCE-MIND-CONTINUATION", "founder 2026-12-15 'Build the remaining coverage "
           "gaps, all of them'", "#391 routing refuses counterindicated histories with fundamental period < 18")


def short_seasonality(history) -> tuple[int, float, int] | None:
    """(strongest period in 2..17, its strength, its fundamental cycle) of the last WINDOW values, or None."""
    if not isinstance(history, list) or not all(type(v) in (int, float) for v in history):
        return None
    y = [float(v) for v in history[-FS.WINDOW:]]
    periods = range(2, min(MAX_SHORT, len(y) // 3) + 1)
    if not periods:
        return None
    scores = {m: FS.strength_at(y, m) for m in periods}
    best = max(scores.values())
    m = next(p for p in periods if scores[p] >= best - 1e-9)
    fundamental = next((d for d in range(2, m) if m % d == 0 and scores[d] >= scores[m] - HARMONIC_TOLERANCE), m)
    return m, scores[m], fundamental


def distribution(data):
    y, horizon, levels, declared = FS._series(data)
    if declared is not None and declared > MAX_SHORT:
        raise GenomeError(f"a declared period above {MAX_SHORT} belongs to the seasonal genome")
    found = short_seasonality(y)
    if declared is None and found is None:
        raise GenomeError("no short period with three full cycles in the fit window")
    period = declared if declared is not None else found[2]
    out, cert = FS.distribution({"history": y, "horizon": horizon, "levels": levels, "period": period})
    cert = {**cert, "period_declared": declared is not None, "scan": [2, MAX_SHORT],
            "strongest_period": found[0] if found else None,
            "strongest_strength": round(found[1], 6) if found else None,
            "harmonic_tolerance": HARMONIC_TOLERANCE,
            "selection": "short period by adjusted seasonal strength, folded to its fundamental cycle; " + cert[
                "selection"].split("; ", 1)[1]}
    return out, cert


def solve(data, budget):
    out, cert = distribution(data)
    return answer(out, cert)


def verify(data, output, certificate):
    """The seasonal genome's independent verifier on the period this genome used (every index, point and quantile
    recomputed), plus this genome's own period rule re-derived from strengths computed by the verifier's scan."""
    try:
        y, horizon, levels, declared = FS._series(data)
    except GenomeError:
        return {"input_valid": False}
    cert = certificate if isinstance(certificate, dict) else {}
    m = cert.get("period")
    if type(m) is not int or not 2 <= m <= MAX_SHORT:
        return {"shape": True, "period_in_short_range": False}
    checks = FS.verify({"history": y, "horizon": horizon, "levels": levels, "period": m}, output,
                       {**cert, "period_declared": True})
    if declared is not None:
        checks["period_is_the_declared_one"] = m == declared
        return checks
    window = [float(v) for v in y[-FS.WINDOW:]]

    def v_strength(mm):                       # the verifier's own decomposition (no shared helper)
        half, phases, vals = mm // 2, {}, []
        for i in range(half, len(window) - half):
            w = window[i - half:i + half + 1]
            trend = sum(w) / mm if mm % 2 else (0.5 * w[0] + sum(w[1:-1]) + 0.5 * w[-1]) / mm
            phases.setdefault(i % mm, []).append(window[i] - trend)
            vals.append((i % mm, window[i] - trend))
        idx = {q: sum(v) / len(v) for q, v in phases.items()}
        c = sum(idx.values()) / len(idx)
        mean = sum(v for _, v in vals) / len(vals)
        tot = sum((v - mean) ** 2 for _, v in vals) / len(vals)
        rem = [v - (idx[q] - c) for q, v in vals]
        rmean = sum(rem) / len(rem)
        k = len(vals)
        if tot <= 0 or k <= mm:
            return 0.0
        return max(0.0, 1 - (sum((r - rmean) ** 2 for r in rem) / k) / tot * (k - 1) / (k - mm))
    scores = {mm: v_strength(mm) for mm in range(2, min(MAX_SHORT, len(window) // 3) + 1)}
    best = max(scores.values())
    strongest = min(mm for mm, v in scores.items() if v >= best - 1e-8)
    divisors = [d for d in range(2, strongest) if strongest % d == 0
                and scores[d] >= scores[strongest] - HARMONIC_TOLERANCE - 1e-8]
    checks["period_is_the_folded_strongest_short_period"] = m == (divisors[0] if divisors else strongest)
    return checks


# ------------------------------------------------------------------ benchmark
@lru_cache(maxsize=1)
def series() -> dict:
    """Positive daily series: per Uber area daily totals and per half-hour block; bank daily total and per block."""
    with gzip.open(UBER, "rt", encoding="utf-8") as fh:
        uber = json.load(fh)
    with gzip.open(BANK, "rt", encoding="utf-8") as fh:
        bank = json.load(fh)
    out = {}
    for area, days in sorted(uber["counts"].items()):
        out[f"uber:{area}:day"] = [sum(v or 0 for v in d) for d in days]
        for b in range(len(days[0])):
            out[f"uber:{area}:b{b:02d}"] = [d[b] for d in days]
    out["bank:day"] = [sum(d["blocks"]) for d in bank["days"]]
    for b in range(len(bank["days"][0]["blocks"])):
        out[f"bank:b{b:02d}"] = [d["blocks"][b] for d in bank["days"]]
    return {k: v for k, v in out.items() if all(type(x) in (int, float) and x > 0 for x in v)}


@lru_cache(maxsize=1)
def pool() -> tuple:
    out = []
    for sid, y in series().items():
        o = len(y) - HORIZON
        while o >= MIN_ORIGIN:
            found = short_seasonality(y[:o])
            if found is not None and found[1] >= STRONG_SHORT:
                out.append((sid, o))
            o -= ORIGIN_STEP
    return tuple(out)


def _draw(seed):
    items = pool()
    return items[(seed * 7919) % len(items)]


def instance_key(seed) -> str:
    sid, origin = _draw(seed)
    return f"{sid}@{origin}"


def instance(seed):
    sid, origin = _draw(seed)
    y = series()[sid]
    return ({"history": y[:origin], "horizon": HORIZON, "levels": list(F.LEVELS), "series_id": sid,
             "origin": origin}, {"actual": y[origin:origin + HORIZON]})


def score(data, truth, output):
    return F.score(data, truth, output)


def seasonal_naive(data):
    found = short_seasonality(data["history"])
    if found is None:
        return None
    return FS.seasonal_naive({**{k: data[k] for k in ("history", "horizon", "levels")}, "period": found[2]})


def seasonal_genome(data):
    """Competitor: the admitted seasonal genome on the same history, unchanged (it scans periods 2-52)."""
    return FS.distribution({k: data[k] for k in ("history", "horizon", "levels")})[0]


def subregion(data) -> str:
    found = short_seasonality(data["history"])
    strong = "strength>=0.9" if found and found[1] >= FS.STRONG else "strength_0.8-0.9"
    return f"period_{found[2] if found else 0}_{strong}"


INTELLIGENCES = [
    Executable(
        genome=IntelligenceGenome(
            intelligence_id="solver.forecast.short_cycle_quantiles", version="1.0.0",
            family="forecast_short_cycle_quantile", layer=3, operation="forecast_short_cycle_distribution",
            epistemic_class="prediction",
            subgeometry="univariate positive daily-scale series with a strong short cycle (adjusted F_S >= 0.8, "
                        "fundamental period 2-17), horizon 1-26",
            source_provenance="the seasonal genome's classical multiplicative decomposition and damped Holt; the "
                              "period scan restricted to 2-17 and folded to the fundamental cycle",
            buildability="BUILDABLE_NOW", native_representation="ordered history of positive values",
            required_inputs=("history", "horizon", "levels"),
            output_contract={"point": "[h]", "levels": "[q]", "quantiles": "{q: [h]}"},
            algorithm_or_runtime="short period scan by adjusted seasonal strength, harmonic folding, then the "
                                 "seasonal genome's decomposition, damped Holt and empirical quantiles",
            parameters={"max_period": MAX_SHORT, "harmonic_tolerance": HARMONIC_TOLERANCE,
                        "model": "forecasting_seasonal.distribution with the period declared"},
            memory_model="stateless (refits on every call)",
            learning_rule="period, indices and smoothing re-selected per call",
            composition_inputs=("history",), composition_outputs=("quantiles", "point"),
            evidence_type="forecast_distribution",
            verification_method="the seasonal genome's independent verifier on the period used, plus the folded "
                                "short-period rule re-derived from the verifier's own strength scan",
            confidence_semantics="empirical predictive quantiles from this procedure's own past errors; "
                                 "calibration is measured by pinball loss, never asserted",
            resource_profile="pure Python; one Holt grid fit and about 104 decompositions",
            latency_profile="tens of milliseconds",
            known_strengths=("weekly cycles in daily demand", "a doubled cycle read as its fundamental"),
            known_failure_modes=("holidays and one-off closures inside the history",
                                 "a second, longer seasonal cycle (only the short one is modelled)"),
            counterindications=("non-positive series", "fewer than 60 observations", "cycles longer than 17"),
            abstention_conditions=("no short period with three full cycles in the fit window",
                                   "too few rolling origins"),
            benchmark_suite="NYC Uber 2015 and bank call-centre daily series (totals and half-hour blocks), every "
                            "second origin with F_S >= 0.8 before it, horizon 14; dev seeds 0-9",
            baseline="repeat the last cycle with Gaussian seasonal-difference quantiles",
            competitor="solver.forecast.seasonal_damped_quantiles (the admitted seasonal genome), unchanged",
            lineage=LINEAGE),
        solve=solve, verify=verify, instance=instance, instance_key=instance_key, score=score,
        baseline=seasonal_naive, competitor=seasonal_genome, subregion=subregion, tolerance=1e-9),
]
