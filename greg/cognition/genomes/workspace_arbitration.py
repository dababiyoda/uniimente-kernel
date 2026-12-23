"""Layer 5 global workspace: arbitration among GREG's admitted forecasting intelligences on a mixed suite.

``meta_workspace_arbitration`` (operation ``workspace_arbitrate_forecast``). The reserved cortex family
``cortex.meta.global_workspace`` had a partial precursor only: cognition.meta_global_workspace broadcasts among the
block specialists of one problem on a declared bus, and no workspace arbitrated among GREG's own intelligences on a
mixed suite. This genome is that arbitration for one geometry where several admitted intelligences compete for the
same request: a univariate forecast distribution, where the damped-trend genome, the seasonal genome and the
short-cycle genome all accept the same input and each is right on a different kind of history.

    specialists   the admitted genomes' own solve and verify functions, unchanged (read-only, in process)
    salience      each specialist forecasts the history with its last h values held back, and again with its last
                  2h held back; its salience is minus its mean scaled pinball loss on what it did not see
                  (a specialist that abstains or raises on a prefix has no salience)
    ignition      the most salient specialist wins the workspace; ties break by the roster order; when the history
                  is too short for any held-back run, no specialist has salience and the roster order decides
    broadcast     the winner answers the full history; its own independent verifier must pass, otherwise the next
                  most salient specialist is tried; the broadcast names the winner and every salience

The workspace adds no forecasting method: it competes the ones GREG already admitted and sends the request to
whichever explains the recent past best. What it is not: a learned router across tasks, or arbitration among
intelligences that do not accept the same request (those are composed, not competed).

Native benchmark: a mixed suite of forecast requests - M4 Weekly admission series at every 13th origin back
(history >= 80 weeks, horizon 13) and the daily Uber 2015 and bank call-centre series at every 2nd origin back
(history >= 60 days, horizon 14) - drawn without filtering on seasonality, so non-seasonal, long-cycle and
short-cycle histories are mixed. Truth: the recorded values after the origin, inside the training split for M4.
Score: the damped-trend genome's negative mean scaled pinball loss. Baseline: always the damped-trend genome (GREG's
default forecaster). Competitor: the static screen router - the seasonal genome when the adjusted seasonal strength
over periods 2-52 is >= 0.9 at a fundamental period 18-52, the short-cycle genome when the short strength is
>= 0.8 at a fundamental period 2-17, otherwise the damped-trend genome.
"""
from __future__ import annotations

from functools import lru_cache

from . import forecasting as F
from . import forecasting_seasonal as FS
from . import forecasting_short_cycle as SC
from .contract import Executable, GenomeError, IntelligenceGenome, answer

ROSTER = ("forecast_quantile", "forecast_seasonal_quantile", "forecast_short_cycle_quantile")
MODULES = {"forecast_quantile": F, "forecast_seasonal_quantile": FS, "forecast_short_cycle_quantile": SC}
HOLDOUTS = 2
LINEAGE = ("INTENT-20261007-POLYINTELLIGENCE-MIND-CONTINUATION", "founder 2026-12-15 'Build the remaining coverage "
           "gaps, all of them'", "greg/cognition/reserved.py RESERVED_WITHOUT_EXECUTOR cortex.meta.global_workspace")


def _executable(family):
    return next(e for e in MODULES[family].INTELLIGENCES if e.genome.family == family)


def _request(data):
    y, horizon, levels = F._series(data)
    return {"history": y, "horizon": horizon, "levels": levels}


def _try(family, request):
    try:
        out = _executable(family).solve(request, {"latency_s": 5.0, "compute": 100000})
    except (GenomeError, ValueError, ZeroDivisionError, KeyError, TypeError):
        return None
    return out if out["status"] == "ANSWER" else None


def salience(family, request):
    """Minus the mean scaled pinball loss on the last h and last 2h values held back; None without an answer."""
    y, h = request["history"], request["horizon"]
    losses = []
    for k in range(1, HOLDOUTS + 1):
        prefix, actual = y[:-k * h], y[len(y) - k * h:len(y) - (k - 1) * h]
        sub = {**request, "history": prefix}
        out = _try(family, sub)
        if out is None:
            return None
        losses.append(-F.score(sub, {"actual": actual}, out["output"])["quality"])
    return -sum(losses) / len(losses)


def arbitrate(data):
    request = _request(data)
    saliences = {f: salience(f, request) for f in ROSTER}
    ranked = sorted((f for f in ROSTER if saliences[f] is not None),
                    key=lambda f: (-saliences[f], ROSTER.index(f)))
    if not ranked:                       # too short for any held-back run: no salience, the roster order decides
        ranked = list(ROSTER)
    tried = []
    for family in ranked:
        out = _try(family, request)
        if out is None:
            tried.append({"family": family, "result": "no answer"})
            continue
        checks = _executable(family).verify(request, out["output"], out["certificate"])
        if all(bool(v) for k, v in checks.items() if k != "detail"):
            return out["output"], {"winner": family, "saliences": saliences, "ranked": ranked, "tried": tried,
                                   "winner_certificate": out["certificate"], "holdouts": HOLDOUTS,
                                   "salience_rule": "minus mean scaled pinball loss on the last h and 2h values"}
        tried.append({"family": family, "result": "refuted by its own verifier"})
    raise GenomeError("no specialist produced a verified answer")


def solve(data, budget):
    out, cert = arbitrate(data)
    return answer(out, cert)


# ------------------------------------------------------------------ independent verifier
def verify(data, output, certificate):
    """Replay the arbitration: every specialist's salience recomputed from its own held-back runs, the winner the
    most salient specialist with a verified answer, and the broadcast exactly the winner's verified answer."""
    request = _request(data)
    cert = certificate if isinstance(certificate, dict) else {}
    winner = cert.get("winner")
    if winner not in ROSTER:
        return {"winner_on_roster": False}
    recomputed = {f: salience(f, request) for f in ROSTER}
    reported = cert.get("saliences", {})
    same = all((recomputed[f] is None and reported.get(f) is None) or (
        recomputed[f] is not None and type(reported.get(f)) is float and abs(recomputed[f] - reported[f]) <= 1e-9)
        for f in ROSTER)
    ranked = sorted((f for f in ROSTER if recomputed[f] is not None), key=lambda f: (-recomputed[f], ROSTER.index(f)))
    ranked = ranked or list(ROSTER)
    passed_over = ranked[:ranked.index(winner)] if winner in ranked else None
    passed_ok = passed_over is not None and all(
        any(t.get("family") == f for t in cert.get("tried", [])) for f in passed_over)
    checks = _executable(winner).verify(request, output, cert.get("winner_certificate", {}))
    return {"saliences_recomputed": bool(same), "winner_is_most_salient_verified": bool(passed_ok),
            "broadcast_verified_by_winner": all(bool(v) for k, v in checks.items() if k != "detail")}


# ------------------------------------------------------------------ benchmark
@lru_cache(maxsize=1)
def pool() -> tuple:
    out = []
    for s in F.admission_series():
        o = len(s["train"]) - FS.HORIZON
        while o >= FS.MIN_ORIGIN:
            out.append(("m4", s["id"], o))
            o -= FS.HORIZON
    for sid, y in SC.series().items():
        o = len(y) - SC.HORIZON
        while o >= SC.MIN_ORIGIN:
            out.append(("daily", sid, o))
            o -= SC.ORIGIN_STEP
    return tuple(out)


def _draw(seed):
    items = pool()
    return items[(seed * 7919) % len(items)]


def instance_key(seed) -> str:
    source, sid, origin = _draw(seed)
    return f"{source}:{sid}@{origin}"


@lru_cache(maxsize=None)
def _m4_train(sid):
    return next(s["train"] for s in F.admission_series() if s["id"] == sid)


def instance(seed):
    source, sid, origin = _draw(seed)
    if source == "m4":
        y, h = _m4_train(sid), FS.HORIZON
    else:
        y, h = SC.series()[sid], SC.HORIZON
    return ({"history": y[:origin], "horizon": h, "levels": list(F.LEVELS), "series_id": sid, "origin": origin},
            {"actual": y[origin:origin + h]})


def score(data, truth, output):
    return F.score(data, truth, output)


def damped_trend_only(data):
    out = _try("forecast_quantile", _request(data))
    return out["output"] if out else None


def static_router(data):
    """Competitor: the screen rule as a router (seasonal strength thresholds and measured period ranges)."""
    request = _request(data)
    y = request["history"]
    found = FS.seasonality(y)
    family = "forecast_quantile"
    if found is not None and found[1] >= FS.STRONG:
        window = [float(v) for v in y[-FS.WINDOW:]]
        m = found[0]
        m = next((d for d in range(2, m) if m % d == 0 and 3 * d <= len(window)
                  and FS.strength_at(window, d) >= found[1] - 0.01), m)
        if 18 <= m <= 52:
            family = "forecast_seasonal_quantile"
    if family == "forecast_quantile":
        short = SC.short_seasonality(y)
        if short is not None and short[1] >= SC.STRONG_SHORT:
            family = "forecast_short_cycle_quantile"
    out = _try(family, request) or _try("forecast_quantile", request)
    return out["output"] if out else None


def subregion(data) -> str:
    return "daily" if data["horizon"] == SC.HORIZON else "weekly"


INTELLIGENCES = [
    Executable(
        genome=IntelligenceGenome(
            intelligence_id="meta.workspace.forecast_arbitration", version="1.0.0",
            family="meta_workspace_arbitration", layer=5, operation="workspace_arbitrate_forecast",
            epistemic_class="prediction",
            subgeometry="one univariate forecast request competed among GREG's admitted forecasting genomes "
                        "(damped trend, seasonal, short cycle); mixed weekly and daily histories",
            source_provenance="global workspace theory (Baars 1988) as an arbitration mechanism: specialists "
                              "compete by salience, the winner is broadcast; salience by held-back predictive loss "
                              "(prequential model selection, Dawid 1984)",
            buildability="BUILDABLE_NOW", native_representation="a forecast request (history, horizon, levels)",
            required_inputs=("history", "horizon", "levels"),
            output_contract={"point": "[h]", "levels": "[q]", "quantiles": "{q: [h]}"},
            algorithm_or_runtime="each specialist forecasts the history minus its last h and 2h values; the "
                                 "lowest held-back loss wins; the winner's verified answer is broadcast",
            parameters={"roster": list(ROSTER), "holdouts": HOLDOUTS},
            memory_model="stateless", learning_rule="none (salience recomputed per request)",
            composition_inputs=("forecast request",), composition_outputs=("winner's distribution", "saliences"),
            evidence_type="forecast_distribution",
            verification_method="arbitration replayed: every salience recomputed, winner checked as the most "
                                "salient verified specialist, broadcast checked by the winner's own verifier",
            confidence_semantics="the winner's own semantics; the workspace adds a record of why it won",
            resource_profile="about nine specialist runs per request", latency_profile="tenths of a second",
            known_strengths=("histories whose kind the screens misread (mid-strength or changing seasonality)",
                             "no thresholds to tune"),
            known_failure_modes=("a recent past unrepresentative of the horizon misleads the salience",
                                 "costs every specialist's runs"),
            counterindications=("histories too short for two held-back horizons", "requests outside the roster's "
                                                                                 "shared contract"),
            abstention_conditions=("no specialist produces a verified answer",),
            benchmark_suite="mixed M4 Weekly (every 13th origin) and daily Uber/bank (every 2nd origin) requests, "
                            "unfiltered by seasonality; dev seeds 0-9",
            baseline="always the damped-trend genome (GREG's default forecaster)",
            competitor="static screen router (seasonal strength thresholds and measured period ranges)",
            lineage=LINEAGE),
        solve=solve, verify=verify, instance=instance, instance_key=instance_key, score=score,
        baseline=damped_trend_only, competitor=static_router, subregion=subregion, tolerance=1e-9),
]
