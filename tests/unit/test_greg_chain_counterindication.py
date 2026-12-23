"""A forecast chain stops on a history its forecaster declares out of scope (strong seasonality).

The forecaster both forecast recipes bind, ``solver.forecast.damped_trend_quantiles``, lists "strong seasonality" as a
counterindication and "seasonality is not modelled" as a known failure mode. Before this screen nothing read either
at runtime: in the 2026-11-22 delegated rehearsal (#358, RESULTS.md, task B) a 72-day history with an exact weekly
pattern answered ``ANSWERED`` with an order of 65 per week labelled ``optimality: proven``, where the structure
supports about 48 to 60. The proof covered the optimisation given the forecast, not the forecast.
"""
import math
import random
import statistics
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from cortex.evaluation.composition_lift import run_v2 as R2  # noqa: E402
from greg.cognition.cortex import reason, registry_view  # noqa: E402
from greg.cognition.genomes import forecasting as F  # noqa: E402

WEEKLY = [round(40 + 0.25 * d + (6, -3, 2, -5, 4, -1, 0)[d % 7], 2) for d in range(72)]   # the rehearsal's history
STAFFING = {"block_seconds": 3600, "mean_service_time": 240, "target_wait": 20, "max_wait_probability": 0.2,
            "agent_cost": 30, "shortage_penalty": 300}


def attached(*cids):
    registry = registry_view()
    for cid in cids:
        registry.set_state(cid, "ATTACHED")
    return registry


def allocate(history):
    return reason({"problem_id": "supply:order", "chain": {"recipe": "forecast_then_allocate", "payload": {
        "demand_histories": [{"name": "degreaser", "history": history, "over_cost": 4, "under_cost": 30}],
        "newsvendor": {"capacity": 400, "weeks": 2, "scenarios": 5}}}}, registry=attached(*R2.EVAL_ATTACH))


def staff(history):
    return reason({"problem_id": "desk:staff", "chain": {"recipe": "forecast_then_staff", "payload": {
        "arrival_histories": [{"block": "09:00", "history": history}], "staffing": dict(STAFFING)}}},
        registry=attached("cognition.forecast_quantile", "cognition.queue_erlang"))


def trend_and_noise(n=120, seed=3):
    rnd = random.Random(seed)
    return [round(80 + 0.3 * t + rnd.gauss(0, 4), 2) for t in range(n)]


def five_day(n=90):
    """An exact 5-step cycle: strongly seasonal at a short period no admitted forecaster measured."""
    return [round(40 + 0.25 * d + (6, -3, 2, -5, 4)[d % 5], 2) for d in range(n)]


def test_a_weekly_patterned_history_never_reaches_the_damped_trend_forecaster():
    r = allocate(WEEKLY)
    assert r["state"] == "STAGE_ABSTAINED" and r["answer"] is None, (r["state"], r.get("answer"))
    # since admission v14 a fundamental period of 7 is measured: the request goes to the short-cycle genome, which is
    # withheld until the founder attaches it, so the stage abstains naming it - never the non-seasonal forecaster
    assert "CAPABILITY_DEFICIT" in r["reason"] and "cognition.forecast_short_cycle_quantile" in r["reason"]
    stage, = r["stages"]                                                 # no order, no "proven"
    assert stage["abstention_state"] == "CAPABILITY_DEFICIT" and stage.get("method") != "cognition.forecast_quantile"
    screen, = r["screens"]
    assert screen["input"] == "degreaser" and screen["period"] == 7 and screen["counterindicated"] is True
    assert screen["routed_to"] == "forecast_short_cycle_distribution"


def test_an_unmeasured_short_period_is_still_refused_before_any_forecaster_runs():
    r = allocate(five_day())
    assert r["state"] == "STAGE_ABSTAINED" and r["answer"] is None
    assert "COUNTERINDICATED strong seasonality (period 5" in r["reason"]
    assert "the short-cycle genome periods 7 and 14" in r["reason"]
    assert not any(s["stage"].startswith("forecast") for s in r["stages"])


def test_once_attached_the_short_cycle_genome_answers_the_rehearsal_history():
    registry = attached(*R2.EVAL_ATTACH, "cognition.forecast_short_cycle_quantile")
    r = reason({"problem_id": "supply:order", "chain": {"recipe": "forecast_then_allocate", "payload": {
        "demand_histories": [{"name": "degreaser", "history": WEEKLY, "over_cost": 4, "under_cost": 30}],
        "newsvendor": {"capacity": 400, "weeks": 2, "scenarios": 5}}}}, registry=registry)
    assert r["state"] == "ANSWERED", r.get("reason")
    assert r["stages"][0]["method"] == "cognition.forecast_short_cycle_quantile"
    assert r["stages"][0]["verifier"] == "STRUCTURALLY_VERIFIED"


def test_the_staffing_recipe_reads_the_same_screen():
    r = staff([round(v * 2) for v in five_day()])
    assert r["state"] == "STAGE_ABSTAINED" and "COUNTERINDICATED strong seasonality" in r["reason"]
    assert not r["stages"]


def test_a_history_without_strong_seasonality_is_still_answered():
    history = trend_and_noise()
    r = allocate(history)
    assert r["state"] == "ANSWERED" and r["answer"]["optimality"] == "proven", (r["state"], r.get("reason"))
    screen, = r["screens"]
    assert screen["counterindicated"] is False and screen["strength"] < screen["limit"]
    assert staff([round(v) for v in history])["state"] == "ANSWERED"


def test_real_m4_chains_the_composition_suite_uses_still_answer():
    item = R2.f5(0)                                 # three M4 Weekly series; their strongest periods stay below the limit
    r = reason({"problem_id": item["item_id"], "chain": {"payload": item["payload"]}},
               registry=attached(*R2.EVAL_ATTACH))
    assert r["state"] == "ANSWERED"
    assert [s["counterindicated"] for s in r["screens"]] == [False, False, False]


def test_the_strength_measure():
    from greg.cognition.composition import SEASONAL_LIMIT, seasonality
    assert seasonality(WEEKLY)[0] == 7 and seasonality(WEEKLY)[1] == pytest.approx(1.0)
    assert seasonality(trend_and_noise())[1] < SEASONAL_LIMIT
    # pure noise over few cycles: without the phase-mean adjustment a period with three cycles read about 0.4-0.8
    rnd = random.Random(11)
    assert seasonality([rnd.gauss(100, 5) for _ in range(80)])[1] < 0.5
    # a seasonal shape the forecaster's damped trend cannot follow, on a different period
    assert seasonality([100 + 20 * math.sin(2 * math.pi * t / 12) for t in range(96)])[0] == 12
    for bad in (None, "x", [1, 2, float("nan")], [True] * 90, [5.0] * 5):
        assert seasonality(bad) is None
    assert seasonality([5.0] * 90)[1] == 0.0                                 # a constant series has no seasonality


def test_the_limit_is_where_repeating_the_last_cycle_beats_the_forecaster_on_m4_weekly():
    """The calibration the code comment cites, recomputed on the forecaster's admission series only (the reserved
    Micro/Industry series stay out): its point forecast against repeating the last cycle over the 13-week test horizon,
    scaled by the in-sample mean absolute difference."""
    from greg.cognition.composition import SEASONAL_LIMIT, SEASONAL_WINDOW, seasonality
    flagged, other = [], []
    for s in F.admission_series():
        y, test = s["train"][-SEASONAL_WINDOW:], s["test"]
        period, strength = seasonality(y)
        point = F.distribution({"history": y, "horizon": len(test), "levels": [0.5]})[0]["point"]
        repeat = [y[-period + (i % period)] for i in range(len(test))]
        scale = statistics.fmean(abs(b - a) for a, b in zip(s["train"], s["train"][1:])) or 1.0

        def err(p):
            return statistics.fmean(abs(a - b) for a, b in zip(p, test)) / scale
        (flagged if strength >= SEASONAL_LIMIT else other).append(err(point) > err(repeat))
    assert (len(flagged), sum(flagged)) == (16, 12)
    assert (len(other), sum(other)) == (225, 51)


# ---------------------------------------------------------------- the seasonal genome answers what the screen refused
def half_year(n=180, seed=4):
    """A 26-step cycle on a slow trend with noise: a measured period (18-52) for the admitted seasonal genome."""
    rnd = random.Random(seed)
    return [round(200 + 0.2 * t + 40 * math.sin(2 * math.pi * t / 26) + rnd.gauss(0, 2), 2) for t in range(n)]


def test_a_measured_seasonal_history_names_the_withheld_seasonal_genome():
    r = allocate(half_year())                     # the seasonal family is registered but not attached
    assert r["state"] == "STAGE_ABSTAINED" and r["answer"] is None
    assert "CAPABILITY_DEFICIT" in r["reason"] and "cognition.forecast_seasonal_quantile" in r["reason"]
    screen, = r["screens"]
    # noise lifts the multiple 52 a hair above 26; routing reads the fundamental, and the genome gets the period its own
    # admitted rule detects, exactly as it was admitted
    assert screen["period"] in (26, 52) and screen["fundamental_period"] == 26
    assert screen["routed_to"] == "forecast_seasonal_distribution"
    assert r["stages"][0]["abstention_state"] == "CAPABILITY_DEFICIT"


def test_once_attached_the_seasonal_genome_answers_both_recipes():
    history = half_year()
    registry = attached(*R2.EVAL_ATTACH, "cognition.forecast_seasonal_quantile")
    r = reason({"problem_id": "supply:order", "chain": {"recipe": "forecast_then_allocate", "payload": {
        "demand_histories": [{"name": "degreaser", "history": history, "over_cost": 4, "under_cost": 30}],
        "newsvendor": {"capacity": 400, "weeks": 2, "scenarios": 5}}}}, registry=registry)
    assert r["state"] == "ANSWERED", r.get("reason")
    assert r["stages"][0]["method"] == "cognition.forecast_seasonal_quantile"
    assert r["stages"][0]["verifier"] == "STRUCTURALLY_VERIFIED"
    s = reason({"problem_id": "desk:staff", "chain": {"recipe": "forecast_then_staff", "payload": {
        "arrival_histories": [{"block": "09:00", "history": history}], "staffing": dict(STAFFING)}}},
        registry=attached("cognition.forecast_quantile", "cognition.queue_erlang", "cognition.forecast_seasonal_quantile"))
    assert s["state"] == "ANSWERED" and s["stages"][0]["method"] == "cognition.forecast_seasonal_quantile"


def test_a_short_cycle_misread_as_its_multiple_routes_by_its_fundamental():
    from greg.cognition.composition import fundamental_period, seasonality
    rounded = [round(v * 2) for v in WEEKLY]      # whole counts: rounding lifts 21 a hair above 7
    assert seasonality(rounded)[0] == 21
    assert fundamental_period(rounded, *seasonality(rounded)) == 7
    r = staff(rounded)
    assert r["state"] == "STAGE_ABSTAINED" and "cognition.forecast_short_cycle_quantile" in r["reason"]
    screen, = r["screens"]
    assert screen["period"] == 21 and screen["fundamental_period"] == 7
    assert screen["routed_to"] == "forecast_short_cycle_distribution"
