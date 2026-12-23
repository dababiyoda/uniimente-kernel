"""Layer 3: an honest interval for the mean of a time-ordered series whose neighbours are related.

Benchmark declaration (2026-12-23, committed before any solver, baseline or competitor was written or run). The full
text is in the wave's n3 declaration; this module holds its executable half: the generator, the exact truth and the
score. The genome itself is not here yet, so ``INTELLIGENCES`` is empty.

One problem is eight series of one kind, each with its own parameters, location, scale and length (100 to 600). A
paired sign test on one interval score per problem rewards the narrower interval whenever both cover: by arithmetic
on the score alone, an interval 1.36 times too narrow beats an honest 90% interval on 79% of one-series problems and
on 32% of eight-series problems. The truth is the process mean in closed form; the unit of the score is the exact
standard deviation of the sample mean, from the process autocovariances.
"""
from __future__ import annotations

import math

from .contract import GenomeError, bounded_int, finite

SB_MAX_SERIES, SB_MAX_VALUES = 20, 10_000       # series per request; values over all of them
SB_LEVEL, SB_RESAMPLES = 0.9, 999               # defaults when the request names none
SB_KINDS = ("independent", "ar1_weak", "ar1_strong", "arma11", "regime_switching", "skewed_innovations")
SB_PER_PROBLEM = 8


def _sb(data):
    """The request, checked: (series, seed, level, resamples)."""
    if not isinstance(data, dict):
        raise GenomeError("data must be a JSON object")
    raw = data.get("time_ordered_series")
    if not isinstance(raw, list) or not 1 <= len(raw) <= SB_MAX_SERIES:
        raise GenomeError(f"time_ordered_series: a list of 1 to {SB_MAX_SERIES} series")
    series = []
    for x in raw:
        if not isinstance(x, list) or not x:
            raise GenomeError("time_ordered_series: every series is a non-empty list of numbers in time order")
        if not set(map(type, x)) <= {int, float} or not all(-1e12 <= v <= 1e12 for v in x):
            raise GenomeError("time_ordered_series: finite numbers within 1e12 required")
        series.append([float(v) for v in x])
    if sum(map(len, series)) > SB_MAX_VALUES:
        raise GenomeError(f"time_ordered_series: at most {SB_MAX_VALUES} values in all")
    return (series, bounded_int(data.get("resample_seed"), low=0, high=2 ** 31 - 1, name="resample_seed"),
            finite(data.get("level", SB_LEVEL), low=0.5, high=0.99, name="level"),
            bounded_int(data.get("resamples", SB_RESAMPLES), low=199, high=4999, name="resamples"))


def _sb_process(kind, n, rng):
    """One series of ``kind`` around zero, with the exact variance of its sample mean and its exact process mean."""
    burn = 300                                   # phi reaches 0.9: what is left of the start is below 1e-13
    if kind == "independent":
        return rng.standard_normal(n).tolist(), 0.0, 1.0 / n
    if kind == "regime_switching":
        up, down = rng.uniform(0.04, 0.2, 2)     # P(0 -> 1), P(1 -> 0)
        high = up / (up + down)                  # stationary share of state 1
        gap, sd0, sd1 = rng.uniform(1.5, 4.0), 1.0, rng.uniform(0.6, 1.6)
        state, out = int(rng.random() < high), []
        for u, e in zip(rng.random(n).tolist(), rng.standard_normal(n).tolist()):
            out.append(gap * state + (sd1 if state else sd0) * e)
            state = int(u < up) if state == 0 else int(u >= down)
        between, stay = high * (1.0 - high) * gap * gap, 1.0 - up - down
        gamma0 = between + (1.0 - high) * sd0 ** 2 + high * sd1 ** 2
        lags = [between * stay ** h for h in range(1, n)]
        return out, gap * high, _sb_mean_variance(gamma0, lags)
    if kind == "arma11":
        while True:
            phi, theta = rng.uniform(-0.5, 0.8), rng.uniform(-0.6, 0.8)
            if abs(phi + theta) >= 0.1:
                break
    else:
        phi = rng.uniform(*{"ar1_weak": (0.2, 0.5), "ar1_strong": (0.7, 0.9), "skewed_innovations": (0.3, 0.7)}[kind])
        theta = 0.0
    if kind == "skewed_innovations" and rng.random() < 0.5:
        e, spread = rng.exponential(1.0, n + burn) - 1.0, 1.0
    elif kind == "skewed_innovations":
        s2 = rng.uniform(0.6, 1.0) ** 2
        e = rng.lognormal(0.0, math.sqrt(s2), n + burn) - math.exp(s2 / 2.0)
        spread = (math.exp(s2) - 1.0) * math.exp(s2)
    else:
        e, spread = rng.standard_normal(n + burn), 1.0
    z = last = 0.0
    out = []
    for v in e.tolist():
        z, last = phi * z + v + theta * last, v
        out.append(z)
    gamma0 = spread * (1.0 + 2.0 * phi * theta + theta * theta) / (1.0 - phi * phi)
    gamma1 = spread * (1.0 + phi * theta) * (phi + theta) / (1.0 - phi * phi)
    return out[burn:], 0.0, _sb_mean_variance(gamma0, [gamma1 * phi ** (h - 1) for h in range(1, n)])


def _sb_mean_variance(gamma0, lags):
    """Var(mean of n) = (gamma_0 + 2 sum_h (1 - h/n) gamma_h) / n, exactly."""
    n = len(lags) + 1
    return (gamma0 + 2.0 * math.fsum((1.0 - h / n) * g for h, g in enumerate(lags, 1))) / n


def sb_instance(seed):
    import numpy as np
    rng = np.random.default_rng((16_300_000, seed))
    kind = SB_KINDS[seed % len(SB_KINDS)]
    series, means, units = [], [], []
    for _ in range(SB_PER_PROBLEM):
        n = int(round(math.exp(rng.uniform(math.log(100.0), math.log(600.0)))))
        z, centre, variance = _sb_process(kind, n, rng)
        location, scale = rng.uniform(5.0, 100.0), math.exp(rng.uniform(math.log(0.5), math.log(20.0)))
        series.append([float(f"{location + scale * v:.7g}") for v in z])
        means.append(location + scale * centre)
        units.append(scale * math.sqrt(variance))
    data = {"time_ordered_series": series, "level": SB_LEVEL, "resamples": SB_RESAMPLES,
            "resample_seed": int(rng.integers(2 ** 31))}
    return data, {"means": means, "units": units, "kind": kind}


def _sb_loss(low, high, mean, alpha):
    """Gneiting and Raftery's interval score of [low, high] for the true ``mean``."""
    return (high - low) + (2.0 / alpha) * (max(0.0, low - mean) + max(0.0, mean - high))


def sb_score(data, truth, output):
    """Minus the mean interval score over the series, each in units of the true standard deviation of its sample mean.
    A series without an interval is scored as the range of its values, which is what the reader is left with."""
    series, _, level, _ = _sb(data)
    alpha = 1.0 - level
    rows = output.get("series") if isinstance(output, dict) else None
    formed = isinstance(rows, list) and len(rows) == len(series) and all(isinstance(r, dict) for r in rows)
    losses, missed, answered = [], False, 0
    for j, x in enumerate(series):
        low, high = min(x), max(x)
        if formed and rows[j].get("withheld") is None:
            low, high = rows[j].get("lower"), rows[j].get("upper")
            if not all(type(v) in (int, float) and math.isfinite(v) for v in (low, high)) or low > high:
                formed = False
                low, high = min(x), max(x)
            else:
                answered += 1
                missed |= max(low - truth["means"][j], truth["means"][j] - high) > high - low
        losses.append(_sb_loss(low, high, truth["means"][j], alpha) / truth["units"][j])
    quality = -math.fsum(losses) / len(losses)
    if output is None:
        return {"quality": quality, "category": "abstain"}
    if not formed:
        return {"quality": sb_score(data, truth, None)["quality"] - 1.0, "category": "wrong"}
    return {"quality": quality, "category": "wrong" if missed else "correct" if answered else "abstain"}


INTELLIGENCES: list = []
