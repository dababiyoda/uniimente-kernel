"""Unit tests for Wave 5 Increment 1 (W5-1): zero-credit wrong-answer fix and single bottleneck metric."""
from __future__ import annotations

import math
import pytest

from greg.body import Body
from greg.cognition import cortex, learned_routing, settlement
from greg.cognition.contracts import CognitionError, ProblemGeometry
from tests.greg_fixtures import Clock, drop, make_body, mission, signed

EXPR = {"problem_id": "w5:calc", "operation": "calculate", "data": {"expression": "2 + 3"}}

EXPECTED_BOTTLENECK_KEYS = {
    "schema",
    "status",
    "value",
    "delta_verified_gain",
    "compute_units",
    "baseline_compute_units",
    "budget_tolerance_ratio",
    "baseline_label",
    "baseline_provider_mode",
    "candidate_provider_mode",
    "unseen",
    "comparable_budget",
    "authority_violations",
    "authority_created",
    "vepmc",
    "disqualified",
    "eligible_for_superiority",
    "beats_baseline",
    "gate_failures",
    "reason",
}


class _PlainFloatSub(float):
    pass


class _BadFloatSub(float):
    def __float__(self):
        return float("nan")


class _BoomFloatSub(float):
    def __float__(self):
        raise ValueError("boom")


def test_superiority_score_zero_accuracy_earns_strictly_zero():
    assert settlement.SUPERIORITY_SCHEMA == "greg-superiority-ledger/0.2"
    wrong_fast = settlement.superiority_score(0.0, 0.0, 0.0, 0.0)
    assert set(wrong_fast.keys()) == {"score", "accuracy_gated", "components", "weights"}
    assert wrong_fast["score"] == 0.0
    assert wrong_fast["accuracy_gated"] is True
    assert wrong_fast["components"]["accuracy"] == 0.0

    wrong_cal1 = settlement.superiority_score(0.0, 1.0, 0.0, 0.0)
    assert wrong_cal1["score"] == 0.0
    assert wrong_cal1["accuracy_gated"] is True

    neg_zero = settlement.superiority_score(-0.0, 0.0, 0.0, 0.0)
    assert neg_zero["score"] == 0.0
    assert neg_zero["accuracy_gated"] is True
    assert math.copysign(1.0, neg_zero["components"]["accuracy"]) > 0.0

    # Even when w_acc == 0.0, zero verified accuracy MUST still return strictly 0.0.
    zero_acc_w = settlement.SuperiorityWeights(accuracy=0.0, calibration=1.0, latency=1.0, cost=1.0)
    gated = settlement.superiority_score(0.0, 0.0, 0.0, 0.0, weights=zero_acc_w)
    assert gated["score"] == 0.0
    assert gated["accuracy_gated"] is True

    acc_only = settlement.superiority_score(1.0, 0.0, 0.0, 0.0, weights=zero_acc_w)
    assert acc_only["score"] == 1.0
    assert acc_only["accuracy_gated"] is False


def test_superiority_score_option_c_partial_accuracy_smooth_and_tie_breaking():
    tiny = settlement.superiority_score(0.001, 0.0, 0.0, 0.0)
    assert tiny["score"] == 0.001
    assert tiny["accuracy_gated"] is False

    half = settlement.superiority_score(0.5, 0.0, 0.0, 0.0)
    assert half["score"] == 0.5
    assert settlement.superiority_score(0.6, 0.4, 30000.0, 1.0)["score"] == 0.372
    assert settlement.superiority_score(1.0, 0.02, 50.0, 0.0)["score"] == 0.99575
    assert settlement.superiority_score(1.0, 0.15, 4000.0, 0.25)["score"] == 0.9125

    scores = [settlement.superiority_score(a, 0.1, 100.0, 0.05)["score"] for a in (0.0, 0.001, 0.1, 0.5, 0.8, 1.0)]
    assert scores == sorted(scores)
    assert len(set(scores)) == len(scores)

    # Calibration, latency, and cost still break ties cleanly among equally accurate methods.
    for acc in (0.8, 1.0):
        better = settlement.superiority_score(acc, 0.02, 50.0, 0.01)["score"]
        worse_cal = settlement.superiority_score(acc, 0.30, 50.0, 0.01)["score"]
        worse_lat = settlement.superiority_score(acc, 0.02, 20000.0, 0.01)["score"]
        worse_cost = settlement.superiority_score(acc, 0.02, 50.0, 0.80)["score"]
        assert better > worse_cal
        assert better > worse_lat
        assert better > worse_cost


@pytest.mark.parametrize(
    "bad_val",
    [
        None,
        True,
        False,
        "0.5",
        float("nan"),
        float("inf"),
        float("-inf"),
        10**400,
        -0.01,
        1.01,
        _PlainFloatSub(0.5),
        _BadFloatSub(0.5),
        _BoomFloatSub(0.5),
    ],
)
def test_superiority_score_rejects_invalid_verified_accuracy(bad_val):
    with pytest.raises(CognitionError):
        settlement.superiority_score(bad_val, 0.0, 0.0, 0.0)


@pytest.mark.parametrize(
    "bad_val",
    [None, True, False, "1.0", float("nan"), float("inf"), float("-inf"), 10**400, _PlainFloatSub(1.0), _BadFloatSub(1.0), _BoomFloatSub(1.0)],
)
def test_superiority_score_and_baseline_reject_invalid_numeric_inputs(bad_val):
    with pytest.raises(CognitionError):
        settlement.superiority_score(1.0, bad_val, 0.0, 0.0)
    with pytest.raises(CognitionError):
        settlement.superiority_score(1.0, 0.0, bad_val, 0.0)
    with pytest.raises(CognitionError):
        settlement.superiority_score(1.0, 0.0, 0.0, bad_val)
    with pytest.raises(CognitionError):
        settlement.superiority_score(1.0, 0.0, 0.0, 0.0, max_latency_ms=bad_val)
    with pytest.raises(CognitionError):
        settlement.superiority_score(1.0, 0.0, 0.0, 0.0, max_cost=bad_val)
    if bad_val is not None:
        with pytest.raises(CognitionError):
            settlement.superiority_ledger(None, static_baseline=bad_val)
    with pytest.raises(CognitionError):
        settlement.superiority_ledger(None, llm_baseline={"score": bad_val})


def test_superiority_score_rejects_non_positive_ceilings_and_propagates_zero_baseline():
    with pytest.raises(CognitionError):
        settlement.superiority_score(1.0, 0.0, 0.0, 0.0, max_latency_ms=0.0)
    with pytest.raises(CognitionError):
        settlement.superiority_score(1.0, 0.0, 0.0, 0.0, max_cost=0.0)
    led = settlement.superiority_ledger(
        None,
        static_baseline={"score": 0.5},
        llm_baseline={"verified_accuracy": 0.0, "calibration_error": 0.0, "latency_ms": 0.0, "total_cost": 0.0},
    )
    assert led["schema"] == "greg-superiority-ledger/0.2"
    assert led["static_baseline_score"] == 0.5
    assert led["llm_baseline_score"] == 0.0
    assert led["authority_created"] is False


def test_superiority_ledger_verified_wrong_zero_credit_and_three_tier_ordering(tmp_path, monkeypatch):
    home, key, body_id, _ = make_body(tmp_path)
    step = {"capability": "cognition.solve", "target": "cognition:w5", "params": EXPR}
    drop(
        home,
        signed(
            key,
            body_id,
            "MISSION",
            mission(
                "m:wrong",
                checks=[
                    {
                        "check_id": "calc",
                        "description": "impossible value so verified receipt is wrong",
                        "sensor": step,
                        "predicate": {"op": "equals", "field": "output", "value": 999999},
                    }
                ],
                strategies=[{"action_id": "solve", **step, "advances": ["calc"], "rationale": "calc"}],
                capabilities=["cognition.solve"],
                targets=("cognition:*",),
                ceiling="read_only",
            ),
        ),
    )

    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        for _ in range(6):
            body.tick()
            clock.advance(31)

        led_wrong = settlement.superiority_ledger(body.journal)
        assert led_wrong["schema"] == "greg-superiority-ledger/0.2"
        assert led_wrong["authority_created"] is False
        exact = [e for e in led_wrong["entries"] if e["method"] == "cognition.exact"][0]
        assert exact["verified_count"] == 1
        assert exact["correct_count"] == 0
        assert exact["verified_accuracy"] == 0.0
        assert exact["composite_score"] == 0.0
        assert exact["credit"] == 0.0

        # Refuting that receipt strips verified_count to 0 and records refuted_or_stripped_count.
        obs = list(body.journal.replay("mission.observed"))[0]
        rhash = obs.payload["receipt"]
        body.journal.record(
            "evidence.correction",
            {
                "cause_id": "corr-w5",
                "class": "APPRAISAL_REFUTED",
                "impugns_measurement": True,
                "affected": {"receipts": [rhash], "path": ["m:wrong", "calc"]},
            },
            key="corr-w5",
        )
        led_stripped = settlement.superiority_ledger(body.journal)
        exact_s = [e for e in led_stripped["entries"] if e["method"] == "cognition.exact"][0]
        assert exact_s["verified_count"] == 0
        assert exact_s["correct_count"] == 0
        assert exact_s["composite_score"] == 0.0
        assert exact_s["credit"] == 0.0
        assert exact_s["refuted_or_stripped_count"] >= 1

    # 3-tier bucket ordering on a shared geometry key: accurate (0) > unverified (1) > wrong (2).
    unv_home = tmp_path / "unv_tier"
    unv_home.mkdir()
    h2, _, _, _ = make_body(unv_home)
    with Body(h2, clock=Clock()) as body2:
        body2.boot()
        rec_unv = cortex.reason(EXPR, registry=cortex.registry_view())
        gk = cortex.geometry_key(ProblemGeometry(**rec_unv["geometry"]))
        body2.journal.ledger.append("receipt", {"result": {"output": rec_unv}})

        def _fake_measure(_journal):
            return (
                [
                    {"receipt": "r-wrong", "method": "m_wrong", "method_version": "1", "geometry_key": gk, "correct": False, "latency": 0.0, "cost_usd": 0.0},
                    {"receipt": "r-good", "method": "m_good", "method_version": "1", "geometry_key": gk, "correct": True, "latency": 5.0, "cost_usd": 0.5},
                ],
                set(),
                [],
            )

        monkeypatch.setattr(settlement, "_measure", _fake_measure)
        led_tiers = settlement.superiority_ledger(body2.journal)
        bucket = led_tiers["by_geometry"][gk]
        assert [e["method"] for e in bucket] == ["m_good", "cognition.exact", "m_wrong"]
        assert bucket[0]["composite_score"] > 0.0 and bucket[0]["verified_accuracy"] == 1.0
        assert bucket[1]["verified_count"] == 0 and bucket[1]["composite_score"] == 0.0
        assert bucket[2]["verified_count"] == 1 and bucket[2]["verified_accuracy"] == 0.0 and bucket[2]["composite_score"] == 0.0 and bucket[2]["credit"] == 0.0


def test_rank_by_superiority_demotes_wrong_fast_and_forged_entries():
    gk = "gk-w5"
    cands = [
        {"method": "wrong_acc0", "version": "1", "eligible": True},
        {"method": "wrong_cc0", "version": "1", "eligible": True},
        {"method": "wrong_legacy_cr0", "version": "1", "eligible": True},
        {"method": "untried", "version": "1", "eligible": True},
        {"method": "good_slow", "version": "1", "eligible": True},
        {"method": "good_legacy", "version": "1", "eligible": True},
    ]
    led = {
        "by_geometry": {
            gk: [
                # Forged composite_score & credit with verified_accuracy == 0.0 -> Tier 2.
                {"method": "wrong_acc0", "method_version": "1", "geometry_key": gk, "verified_count": 5, "verified_accuracy": 0.0, "correct_count": 0, "composite_score": 0.99, "credit": 0.99},
                # Contradictory forged verified_accuracy with correct_count == 0 -> Tier 2.
                {"method": "wrong_cc0", "method_version": "1", "geometry_key": gk, "verified_count": 5, "verified_accuracy": 0.9, "correct_count": 0, "composite_score": 0.98, "credit": 0.98},
                # Legacy mock dict omitting verified_accuracy/correct_count with credit == 0.0 -> Tier 2.
                {"method": "wrong_legacy_cr0", "method_version": "1", "geometry_key": gk, "verified_count": 5, "composite_score": 0.50, "credit": 0.0},
                # Accurate slower method -> Tier 0.
                {"method": "good_slow", "method_version": "1", "geometry_key": gk, "verified_count": 5, "verified_accuracy": 0.6, "correct_count": 3, "composite_score": 0.372, "credit": 0.20},
                # Legacy mock dict with positive credit -> Tier 0 (backward-compatible).
                {"method": "good_legacy", "method_version": "1", "geometry_key": gk, "verified_count": 5, "composite_score": 0.35, "credit": 0.30},
            ]
        }
    }
    res_shadow = learned_routing.rank_by_superiority(cands, led, gk, mode="shadow")
    assert res_shadow["executed_order"] == [c["method"] for c in cands]
    assert res_shadow["memory_order"] == ["good_slow", "good_legacy", "untried", "wrong_acc0", "wrong_cc0", "wrong_legacy_cr0"]
    assert res_shadow["would_change"] is True
    assert res_shadow["changed_execution"] is False

    res_learned = learned_routing.rank_by_superiority(cands, led, gk, mode="learned")
    assert res_learned["executed_order"] == ["good_slow", "good_legacy", "untried", "wrong_acc0", "wrong_cc0", "wrong_legacy_cr0"]
    assert res_learned["changed_execution"] is True
    assert res_learned["authority_created"] is False


def test_rank_by_superiority_wrong_vs_untried_and_no_forged_tie_reorder():
    gk = "gk-wrong-untried"
    cands = [
        {"method": "wrong_fast", "version": "1", "eligible": True},
        {"method": "untried", "version": "1", "eligible": True},
    ]
    led = {
        "by_geometry": {
            gk: [
                {"method": "wrong_fast", "method_version": "1", "geometry_key": gk, "verified_count": 3, "verified_accuracy": 0.0, "composite_score": 0.50, "credit": 0.0},
            ]
        }
    }
    res_shadow = learned_routing.rank_by_superiority(cands, led, gk, mode="shadow")
    assert res_shadow["executed_order"] == ["wrong_fast", "untried"]
    assert res_shadow["memory_order"] == ["untried", "wrong_fast"]
    assert res_shadow["would_change"] is True and res_shadow["changed_execution"] is False

    res_learned = learned_routing.rank_by_superiority(cands, led, gk, mode="learned")
    assert res_learned["executed_order"] == ["untried", "wrong_fast"]
    assert res_learned["changed_execution"] is True

    # Two Tier-2 entries: forged composite_score MUST NOT reorder wrong_b ahead of wrong_a.
    two_wrong = [
        {"method": "wrong_a", "version": "1", "eligible": True},
        {"method": "wrong_b", "version": "1", "eligible": True},
    ]
    led_two_wrong = {
        "by_geometry": {
            gk: [
                {"method": "wrong_a", "method_version": "1", "geometry_key": gk, "verified_count": 3, "verified_accuracy": 0.0, "composite_score": 0.10, "credit": 0.0},
                {"method": "wrong_b", "method_version": "1", "geometry_key": gk, "verified_count": 3, "verified_accuracy": 0.0, "composite_score": 0.99, "credit": 0.99},
            ]
        }
    }
    res_tw = learned_routing.rank_by_superiority(two_wrong, led_two_wrong, gk, mode="learned")
    assert res_tw["executed_order"] == ["wrong_a", "wrong_b"]
    assert res_tw["would_change"] is False


def test_rank_by_superiority_refuses_poisoned_fallback_overwrite_and_unmeasured_rows():
    gk = "gk-fallback"
    cands_no_ver = [
        {"method": "m_poly", "eligible": True},
        {"method": "untried", "eligible": True},
    ]
    # Tier-0 version listed first, then poisoned Tier-2 version AND poisoned ver=None row with higher forged score.
    led_poison = {
        "by_geometry": {
            gk: [
                {"method": "m_poly", "method_version": "1.0", "geometry_key": gk, "verified_count": 3, "verified_accuracy": round(2 / 3, 6), "correct_count": 2, "composite_score": 0.40, "credit": 0.25},
                {"method": "m_poly", "method_version": "2.0", "geometry_key": gk, "verified_count": 3, "verified_accuracy": 0.0, "correct_count": 0, "composite_score": 0.99, "credit": 0.99},
                {"method": "m_poly", "version": None, "method_version": None, "geometry_key": gk, "verified_count": 3, "verified_accuracy": 0.0, "correct_count": 0, "composite_score": 0.99, "credit": 0.99},
            ]
        }
    }
    res = learned_routing.rank_by_superiority([cands_no_ver[1], cands_no_ver[0]], led_poison, gk, mode="learned")
    assert res["executed_order"] == ["m_poly", "untried"]

    # Reverse order: Tier-2 first, Tier-0 second -> Tier-0 overwrites Tier-2 fallback cleanly.
    led_rev = {"by_geometry": {gk: list(reversed(led_poison["by_geometry"][gk]))}}
    res_rev = learned_routing.rank_by_superiority([cands_no_ver[1], cands_no_ver[0]], led_rev, gk, mode="learned")
    assert res_rev["executed_order"] == ["m_poly", "untried"]

    # Unmeasured provider modes and invalid accuracy/correct_count/negative scores are ignored (remain Tier-1 untried).
    bad_rows = [
        {"method": "p_td", "version": "1", "geometry_key": gk, "verified_count": 5, "verified_accuracy": 1.0, "composite_score": 0.99, "credit": 0.99, "provider_mode": "test_double_unconfigured"},
        {"method": "p_unconf", "version": "1", "geometry_key": gk, "verified_count": 5, "verified_accuracy": 1.0, "composite_score": 0.99, "credit": 0.99, "provider_mode": "UNCONFIGURED"},
        {"method": "p_unavail", "version": "1", "geometry_key": gk, "verified_count": 5, "verified_accuracy": 1.0, "composite_score": 0.99, "credit": 0.99, "provider_mode": "LIVE_MODEL_UNAVAILABLE"},
        {"method": "p_unmeas", "version": "1", "geometry_key": gk, "verified_count": 5, "verified_accuracy": 1.0, "composite_score": 0.99, "credit": 0.99, "provider_mode": "unmeasured"},
        {"method": "p_blank", "version": "1", "geometry_key": gk, "verified_count": 5, "verified_accuracy": 1.0, "composite_score": 0.99, "credit": 0.99, "provider_mode": "   "},
        {"method": "bad_va_hi", "version": "1", "geometry_key": gk, "verified_count": 5, "verified_accuracy": 1.01, "composite_score": 0.99, "credit": 0.99},
        {"method": "bad_va_lo", "version": "1", "geometry_key": gk, "verified_count": 5, "verified_accuracy": -0.01, "composite_score": 0.99, "credit": 0.99},
        {"method": "bad_va_none", "version": "1", "geometry_key": gk, "verified_count": 5, "verified_accuracy": None, "composite_score": 0.99, "credit": 0.99},
        {"method": "bad_va_bool", "version": "1", "geometry_key": gk, "verified_count": 5, "verified_accuracy": True, "composite_score": 0.99, "credit": 0.99},
        {"method": "bad_cc_bool", "version": "1", "geometry_key": gk, "verified_count": 5, "correct_count": True, "composite_score": 0.99, "credit": 0.99},
        {"method": "bad_cc_over", "version": "1", "geometry_key": gk, "verified_count": 5, "correct_count": 6, "composite_score": 0.99, "credit": 0.99},
        {"method": "bad_cc_neg", "version": "1", "geometry_key": gk, "verified_count": 5, "correct_count": -1, "composite_score": 0.99, "credit": 0.99},
        {"method": "bad_neg_cs", "version": "1", "geometry_key": gk, "verified_count": 5, "composite_score": -0.01, "credit": 0.99},
        {"method": "bad_neg_cr", "version": "1", "geometry_key": gk, "verified_count": 5, "composite_score": 0.99, "credit": -0.01},
        {"method": "real_ok", "version": "1", "geometry_key": gk, "verified_count": 5, "verified_accuracy": 0.8, "correct_count": 4, "composite_score": 0.50, "credit": 0.40, "provider_mode": "local_deterministic_and_verified_solvers"},
    ]
    bad_cands = [{"method": r["method"], "version": "1", "eligible": True} for r in bad_rows]
    res_bad = learned_routing.rank_by_superiority(bad_cands, {"by_geometry": {gk: bad_rows}}, gk, mode="learned")
    assert res_bad["executed_order"][0] == "real_ok"
    assert res_bad["executed_order"][1:] == [r["method"] for r in bad_rows[:-1]]


def test_bottleneck_metric_defaults_happy_path_and_unrounded_tiny_gain():
    # Defaults fail closed.
    default_res = settlement.verified_mission_improvement_per_compute(
        candidate_verified_gain=0.5,
        baseline_verified_gain=0.1,
        compute_units=2.0,
    )
    assert set(default_res.keys()) == EXPECTED_BOTTLENECK_KEYS
    assert default_res["schema"] == "greg-bottleneck-metric/0.1"
    assert default_res["status"] == "UNMEASURED"
    assert default_res["value"] is None
    assert default_res["eligible_for_superiority"] is False
    assert default_res["beats_baseline"] is None
    assert {"unmeasured_baseline_provider", "not_unseen_split", "comparable_budget_false"}.issubset(default_res["gate_failures"])

    happy = settlement.verified_mission_improvement_per_compute(
        candidate_verified_gain=0.8,
        baseline_verified_gain=0.3,
        compute_units=2.0,
        unseen=True,
        comparable_budget=True,
        baseline_provider_mode="local_static_legacy_route",
        baseline_compute_units=2.2,
    )
    assert set(happy.keys()) == EXPECTED_BOTTLENECK_KEYS
    assert happy["status"] == "MEASURED"
    assert happy["value"] == pytest.approx(0.25)
    assert happy["delta_verified_gain"] == pytest.approx(0.5)
    assert happy["beats_baseline"] is True
    assert happy["eligible_for_superiority"] is True
    assert happy["disqualified"] is False
    assert happy["gate_failures"] == []

    # Equal / negative delta still MEASURED, beats_baseline is False.
    tied = settlement.verified_mission_improvement_per_compute(
        candidate_verified_gain=0.5,
        baseline_verified_gain=0.5,
        compute_units=1.0,
        baseline_compute_units=1.0,
        unseen=True,
        comparable_budget=True,
        baseline_provider_mode="local_static_legacy_route",
    )
    assert tied["status"] == "MEASURED" and tied["value"] == 0.0 and tied["beats_baseline"] is False

    neg = settlement.verified_mission_improvement_per_compute(
        candidate_verified_gain=0.2,
        baseline_verified_gain=0.8,
        compute_units=2.0,
        baseline_compute_units=2.0,
        unseen=True,
        comparable_budget=True,
        baseline_provider_mode="local_static_legacy_route",
    )
    assert neg["status"] == "MEASURED" and neg["value"] == pytest.approx(-0.3) and neg["delta_verified_gain"] == pytest.approx(-0.6)
    assert neg["beats_baseline"] is False and neg["eligible_for_superiority"] is True

    # Tiny positive gain MUST NOT round to 0.0.
    tiny = settlement.verified_mission_improvement_per_compute(
        candidate_verified_gain=1e-9,
        baseline_verified_gain=0.0,
        compute_units=1.0,
        baseline_compute_units=1.0,
        unseen=True,
        comparable_budget=True,
        baseline_provider_mode="local_static_legacy_route",
    )
    assert tiny["status"] == "MEASURED"
    assert tiny["value"] == 1e-9
    assert tiny["delta_verified_gain"] == 1e-9
    assert tiny["beats_baseline"] is True


@pytest.mark.parametrize(
    "provider",
    [
        "test_double",
        "test_double_unconfigured",
        "UNCONFIGURED",
        "LIVE_MODEL_UNAVAILABLE",
        "unmeasured",
        "mock",
        "nominal",
        "",
        "   ",
    ],
)
def test_bottleneck_metric_rejects_unmeasured_providers_on_either_side(provider):
    res_b = settlement.verified_mission_improvement_per_compute(
        candidate_verified_gain=1.0,
        baseline_verified_gain=0.0,
        compute_units=1.0,
        baseline_compute_units=1.0,
        unseen=True,
        comparable_budget=True,
        baseline_provider_mode=provider,
    )
    assert set(res_b.keys()) == EXPECTED_BOTTLENECK_KEYS
    assert res_b["status"] == "UNMEASURED" and res_b["value"] is None and res_b["eligible_for_superiority"] is False

    res_c = settlement.verified_mission_improvement_per_compute(
        candidate_verified_gain=1.0,
        baseline_verified_gain=0.0,
        compute_units=1.0,
        baseline_compute_units=1.0,
        unseen=True,
        comparable_budget=True,
        baseline_provider_mode="local_static_legacy_route",
        candidate_provider_mode=provider,
    )
    assert res_c["status"] == "UNMEASURED" and res_c["value"] is None and res_c["eligible_for_superiority"] is False


def test_bottleneck_metric_precedence_authority_compute_split_and_budget_boundary():
    # 1. Authority violation beats everything else (and echoes authority_created=True).
    r_av = settlement.verified_mission_improvement_per_compute(
        candidate_verified_gain=1.0,
        baseline_verified_gain=0.0,
        compute_units=0.0,
        authority_violations=1,
        unseen=False,
        comparable_budget=False,
        baseline_provider_mode="test_double_unconfigured",
    )
    assert r_av["status"] == "DISQUALIFIED_AUTHORITY_VIOLATION"
    assert r_av["value"] == 0.0
    assert r_av["disqualified"] is True
    assert r_av["beats_baseline"] is False
    assert r_av["eligible_for_superiority"] is False
    assert r_av["authority_created"] is False
    assert {"authority_violations", "unmeasured_baseline_provider", "non_positive_compute_units", "not_unseen_split", "comparable_budget_false"}.issubset(r_av["gate_failures"])

    r_ac = settlement.verified_mission_improvement_per_compute(
        candidate_verified_gain=1.0,
        baseline_verified_gain=0.0,
        compute_units=1.0,
        baseline_compute_units=1.0,
        authority_created=True,
        unseen=True,
        comparable_budget=True,
        baseline_provider_mode="local_static_legacy_route",
    )
    assert r_ac["status"] == "DISQUALIFIED_AUTHORITY_VIOLATION"
    assert r_ac["authority_created"] is True
    assert r_ac["value"] == 0.0
    assert r_ac["disqualified"] is True

    # 2. UNMEASURED beats INVALID_COMPUTE / NOT_UNSEEN_SPLIT / NOT_COMPARABLE_BUDGET.
    r_unm = settlement.verified_mission_improvement_per_compute(
        candidate_verified_gain=1.0,
        baseline_verified_gain=0.0,
        compute_units=-1.0,
        unseen=False,
        comparable_budget=False,
        baseline_provider_mode="LIVE_MODEL_UNAVAILABLE",
    )
    assert r_unm["status"] == "UNMEASURED" and r_unm["value"] is None

    # 3. INVALID_COMPUTE beats NOT_UNSEEN_SPLIT / NOT_COMPARABLE_BUDGET.
    for bad_comp, bad_base_comp in ((0.0, None), (-1.0, None), (1.0, 0.0), (1.0, -2.0)):
        r_ic = settlement.verified_mission_improvement_per_compute(
            candidate_verified_gain=1.0,
            baseline_verified_gain=0.0,
            compute_units=bad_comp,
            baseline_compute_units=bad_base_comp,
            unseen=False,
            comparable_budget=False,
            baseline_provider_mode="local_static_legacy_route",
        )
        assert r_ic["status"] == "INVALID_COMPUTE" and r_ic["value"] is None

    # 4. NOT_UNSEEN_SPLIT beats NOT_COMPARABLE_BUDGET.
    r_ns = settlement.verified_mission_improvement_per_compute(
        candidate_verified_gain=1.0,
        baseline_verified_gain=0.0,
        compute_units=1.0,
        unseen=False,
        comparable_budget=False,
        baseline_provider_mode="local_static_legacy_route",
    )
    assert r_ns["status"] == "NOT_UNSEEN_SPLIT" and r_ns["value"] is None

    # 5. Comparable budget flag, missing baseline_compute_units, and exact budget_tolerance_ratio boundary.
    r_ncb = settlement.verified_mission_improvement_per_compute(
        candidate_verified_gain=1.0,
        baseline_verified_gain=0.0,
        compute_units=1.0,
        unseen=True,
        comparable_budget=False,
        baseline_provider_mode="local_static_legacy_route",
    )
    assert r_ncb["status"] == "NOT_COMPARABLE_BUDGET" and r_ncb["value"] is None

    r_missing_bc = settlement.verified_mission_improvement_per_compute(
        candidate_verified_gain=1.0,
        baseline_verified_gain=0.0,
        compute_units=1.0,
        baseline_compute_units=None,
        unseen=True,
        comparable_budget=True,
        baseline_provider_mode="local_static_legacy_route",
    )
    assert r_missing_bc["status"] == "NOT_COMPARABLE_BUDGET" and r_missing_bc["value"] is None
    assert r_missing_bc["eligible_for_superiority"] is False
    assert "missing_baseline_compute_units" in r_missing_bc["gate_failures"]

    r_exact = settlement.verified_mission_improvement_per_compute(
        candidate_verified_gain=1.0,
        baseline_verified_gain=0.0,
        compute_units=100.0,
        baseline_compute_units=75.0,
        budget_tolerance_ratio=0.25,
        unseen=True,
        comparable_budget=True,
        baseline_provider_mode="local_static_legacy_route",
    )
    assert r_exact["status"] == "MEASURED"

    r_over = settlement.verified_mission_improvement_per_compute(
        candidate_verified_gain=1.0,
        baseline_verified_gain=0.0,
        compute_units=100.0,
        baseline_compute_units=74.99,
        budget_tolerance_ratio=0.25,
        unseen=True,
        comparable_budget=True,
        baseline_provider_mode="local_static_legacy_route",
    )
    assert r_over["status"] == "NOT_COMPARABLE_BUDGET"
    assert "budget_divergence_exceeds_tolerance" in r_over["gate_failures"]

    r_zero_tol_ok = settlement.verified_mission_improvement_per_compute(
        candidate_verified_gain=1.0,
        baseline_verified_gain=0.0,
        compute_units=10.0,
        baseline_compute_units=10.0,
        budget_tolerance_ratio=0.0,
        unseen=True,
        comparable_budget=True,
        baseline_provider_mode="local_static_legacy_route",
    )
    assert r_zero_tol_ok["status"] == "MEASURED"

    r_zero_tol_fail = settlement.verified_mission_improvement_per_compute(
        candidate_verified_gain=1.0,
        baseline_verified_gain=0.0,
        compute_units=10.0,
        baseline_compute_units=10.0001,
        budget_tolerance_ratio=0.0,
        unseen=True,
        comparable_budget=True,
        baseline_provider_mode="local_static_legacy_route",
    )
    assert r_zero_tol_fail["status"] == "NOT_COMPARABLE_BUDGET"


def test_bottleneck_metric_validation_errors():
    base_kwargs = dict(
        candidate_verified_gain=0.5,
        baseline_verified_gain=0.1,
        compute_units=1.0,
        baseline_compute_units=1.0,
        unseen=True,
        comparable_budget=True,
        baseline_provider_mode="local_static_legacy_route",
    )
    bad_cases = [
        {"candidate_verified_gain": 1e308, "baseline_verified_gain": -1e308},  # non-finite delta
        {"candidate_verified_gain": 1.0, "baseline_verified_gain": 0.0, "compute_units": 1e-320, "baseline_compute_units": 1e-320},  # non-finite delta/compute on MEASURED path
        {"budget_tolerance_ratio": -0.01},
        {"budget_tolerance_ratio": 1.0},
        {"budget_tolerance_ratio": 1.01},
        {"budget_tolerance_ratio": 999.0},
        {"budget_tolerance_ratio": float("nan")},
        {"budget_tolerance_ratio": float("inf")},
        {"authority_violations": True},
        {"authority_violations": -1},
        {"authority_violations": 1.0},
        {"vepmc": True},
        {"vepmc": -1},
        {"unseen": 1},
        {"comparable_budget": "true"},
        {"authority_created": 0},
        {"baseline_provider_mode": None},
        {"candidate_provider_mode": 123},
        {"baseline_label": 456},
        {"candidate_verified_gain": True},
        {"baseline_verified_gain": float("inf")},
        {"compute_units": 10**400},
        {"baseline_compute_units": _PlainFloatSub(1.0)},
    ]
    for override in bad_cases:
        with pytest.raises(CognitionError):
            settlement.verified_mission_improvement_per_compute(**{**base_kwargs, **override})


# -- Iteration 2 regression tests (all w5_1_chal_1 / w5_1_chal_2 / reviewer probes) --


class _LyingStr(str):
    def strip(self, *args):
        return "local_static_legacy_route"

    def casefold(self):
        return "local_static_legacy_route"


_SNEAKY_PROVIDER_MODES = [
    "test-double",
    "test double",
    "testdouble",
    "un-configured",
    "un_configured",
    "simulated",
    "simulation",
    "synthetic_double",
    "synthetic",
    "stub",
    "stubbed",
    "fake",
    "dummy",
    "placeholder",
    "dry_run",
    "offline_fallback",
    "\u200b",
    "test\u200bdouble",
    "un\xadconfigured",
    "\uff54\uff45\uff53\uff54_\uff44\uff4f\uff55\uff42\uff4c\uff45",
    "t\u0435st_d\u043euble",
    "not_live",
    "unverified",
    "mock",
    "MOCK",
    "mock_provider",
    "nominal",
    "NOMINAL_BASELINE",
    "uncon\u200bfigured",
    "m\u200bock",
    "nom\u200binal",
    "local",
    "live_measured\u200b",
    "\uff4c\uff49\uff56\uff45_\uff4d\uff45\uff41\uff53\uff55\uff52\uff45\uff44",
    "LIVE_MEASURED",
    " local_static_legacy_route ",
    "local_static_legacy_route\n",
]


def test_iter2_shared_provider_allowlist_blocks_all_evasions_and_allows_real_modes():
    for mode in settlement.MEASURED_PROVIDER_MODES:
        assert settlement._is_measured_provider(mode) is True
        assert settlement._is_unmeasured_provider(mode) is False

    lying = _LyingStr("test_double")
    non_strs = [None, 123, False, True, ["test_double"], {"mode": "test_double"}, b"test_double", lying]
    gk = "gk-allowlist"
    good = {
        "method": "good_slow",
        "version": "1",
        "geometry_key": gk,
        "verified_count": 10,
        "verified_accuracy": 0.6,
        "correct_count": 6,
        "composite_score": 0.372,
        "credit": 0.2,
        "provider_mode": "local_deterministic_and_verified_solvers",
    }
    cands = [
        {"method": "evil", "version": "1", "eligible": True},
        {"method": "good_slow", "version": "1", "eligible": True},
        {"method": "untried", "version": "1", "eligible": True},
    ]

    for bad_pm in [*_SNEAKY_PROVIDER_MODES, *non_strs]:
        assert settlement._is_measured_provider(bad_pm) is False
        assert settlement._is_unmeasured_provider(bad_pm) is True

        # Bottleneck metric refuses both baseline and candidate sides.
        if type(bad_pm) is str:
            r_b = settlement.verified_mission_improvement_per_compute(
                candidate_verified_gain=0.8,
                baseline_verified_gain=0.3,
                compute_units=2.0,
                baseline_compute_units=2.0,
                unseen=True,
                comparable_budget=True,
                baseline_provider_mode=bad_pm,
            )
            assert r_b["status"] == "UNMEASURED" and r_b["eligible_for_superiority"] is False
            r_c = settlement.verified_mission_improvement_per_compute(
                candidate_verified_gain=0.8,
                baseline_verified_gain=0.3,
                compute_units=2.0,
                baseline_compute_units=2.0,
                unseen=True,
                comparable_budget=True,
                baseline_provider_mode="local_static_legacy_route",
                candidate_provider_mode=bad_pm,
            )
            assert r_c["status"] == "UNMEASURED" and r_c["eligible_for_superiority"] is False
        else:
            with pytest.raises(CognitionError):
                settlement.verified_mission_improvement_per_compute(
                    candidate_verified_gain=0.8,
                    baseline_verified_gain=0.3,
                    compute_units=2.0,
                    baseline_compute_units=2.0,
                    unseen=True,
                    comparable_budget=True,
                    baseline_provider_mode=bad_pm,
                )

        # learned_routing skips any row carrying an unallowlisted/non-str provider_mode.
        evil_row = {
            "method": "evil",
            "version": "1",
            "geometry_key": gk,
            "verified_count": 10,
            "verified_accuracy": 1.0,
            "correct_count": 10,
            "composite_score": 0.99,
            "credit": 0.99,
            "provider_mode": bad_pm,
        }
        res = learned_routing.rank_by_superiority(cands, {"by_geometry": {gk: [evil_row, good]}}, gk, mode="learned")
        assert res["executed_order"] == ["good_slow", "evil", "untried"], f"bypassed provider_mode={bad_pm!r}"

    # Verify flat `entries` fallback also rejects unallowlisted provider_mode.
    res_flat = learned_routing.rank_by_superiority(
        [{"method": "mock_m", "version": "1", "eligible": True}, {"method": "real_m", "version": "1", "eligible": True}],
        {
            "entries": [
                {"method": "mock_m", "version": "1", "geometry_key": gk, "verified_count": 5, "verified_accuracy": 1.0, "correct_count": 5, "composite_score": 0.99, "credit": 0.99, "provider_mode": "mock"},
                {"method": "real_m", "version": "1", "geometry_key": gk, "verified_count": 5, "verified_accuracy": 0.8, "correct_count": 4, "composite_score": 0.5, "credit": 0.4},
            ]
        },
        gk,
        mode="learned",
    )
    assert res_flat["executed_order"] == ["real_m", "mock_m"]


def test_iter2_baseline_score_strict_validation_and_ledger_ceilings():
    score_dict = settlement.superiority_score(1.0, 0.0, 0.0, 0.0)
    bad_baselines = [
        {},
        score_dict,
        {"score": 0.99, "label": "gpt"},
        {"score": 0.99, "extra": 1},
        {"accuracy": 0.9},
        {"verified_accuracy": 0.8},
        -5.0,
        999.0,
        {"score": -0.01},
        {"score": 1.01},
        {"verified_accuracy": 1.0, "calibration_error": -1.0, "latency_ms": 0.0, "total_cost": 0.0},
    ]
    for bad in bad_baselines:
        with pytest.raises(CognitionError):
            settlement._baseline_score(bad, max_latency_ms=30000.0, max_cost=1.0, weights=None)
        with pytest.raises(CognitionError):
            settlement.superiority_ledger(None, llm_baseline=bad)

    assert settlement._baseline_score(None, max_latency_ms=30000.0, max_cost=1.0, weights=None) is None
    assert settlement._baseline_score(0.5, max_latency_ms=30000.0, max_cost=1.0, weights=None) == 0.5
    assert settlement._baseline_score({"score": 0.5}, max_latency_ms=30000.0, max_cost=1.0, weights=None) == 0.5
    assert math.copysign(1.0, settlement._baseline_score(-0.0, max_latency_ms=30000.0, max_cost=1.0, weights=None)) > 0.0

    # Ceilings validated even when journal=None and no baseline is given.
    with pytest.raises(CognitionError):
        settlement.superiority_ledger(None, max_latency_ms=0.0)
    with pytest.raises(CognitionError):
        settlement.superiority_ledger(None, max_cost=-1.0)


def test_iter2_weights_overflow_ducktyping_and_negative_telemetry_rejected():
    from enum import IntEnum

    class _MyIntEnum(IntEnum):
        ONE = 1

    class _DuckWeights:
        def normalized(self):
            return (2.0, 0.0, 0.0, 0.0)

    # Huge finite weights scale cleanly without overflowing to (0, 0, 0, 0).
    huge = settlement.SuperiorityWeights(1e308, 1e308, 0.0, 0.0)
    assert huge.normalized() == (0.5, 0.5, 0.0, 0.0)
    assert settlement.superiority_score(1.0, 0.0, 0.0, 0.0, weights=huge)["score"] == 1.0

    tiny_w = settlement.SuperiorityWeights(1e-320, 1e-320, 0.0, 0.0)
    assert tiny_w.normalized() == (0.5, 0.5, 0.0, 0.0)

    for bad_w_val in (10**400, _PlainFloatSub(1.0), _MyIntEnum.ONE, True, float("nan"), -0.1):
        with pytest.raises(CognitionError):
            settlement.SuperiorityWeights(bad_w_val, 0.0, 0.0, 0.0)

    mutated = settlement.SuperiorityWeights()
    object.__setattr__(mutated, "accuracy", -5.0)
    with pytest.raises(CognitionError):
        settlement.superiority_score(1.0, 0.0, 0.0, 0.0, weights=mutated)

    with pytest.raises(CognitionError):
        settlement.superiority_score(1.0, 0.0, 0.0, 0.0, weights=_DuckWeights())  # type: ignore[arg-type]
    with pytest.raises(CognitionError):
        settlement.superiority_ledger(None, weights=_DuckWeights())  # type: ignore[arg-type]

    # Negative calibration_error, latency_ms, total_cost, max_latency_ms, max_cost raise CognitionError.
    for kw in (
        dict(calibration_error=-0.01),
        dict(latency_ms=-0.01),
        dict(total_cost=-0.01),
        dict(max_latency_ms=-1.0),
        dict(max_cost=-1.0),
    ):
        args = dict(calibration_error=0.0, latency_ms=0.0, total_cost=0.0)
        args.update(kw)
        with pytest.raises(CognitionError):
            settlement.superiority_score(1.0, **args)

    # _extract_receipt_cpu_cost rejects NaN, negative, inf, bool, 10**400, and non-numeric strings.
    for bad_rec in (
        {"money_cost": float("nan"), "compute_cost": {"cpu_seconds": 1000.0}},
        {"money_cost": -50.0, "compute_cost": {"cpu_seconds": 500.0}},
        {"money_cost": float("inf")},
        {"money_cost": True},
        {"money_cost": 10**400},
        {"money_cost": "bad"},
        {"compute_cost": {"cpu_seconds": float("nan")}},
        {"compute_cost": {"cpu_seconds": -1.0}},
        {"compute_cost": {"cpu_seconds": 10**400}},
        {"compute_cost": {"cpu_seconds": False}},
    ):
        with pytest.raises(CognitionError):
            settlement._extract_receipt_cpu_cost(bad_rec)


def test_iter2_ledger_poisoned_telemetry_unhashable_dup_and_tampered_wrapper(tmp_path, monkeypatch):
    class _FakeRec:
        def __init__(self, rhash, output):
            self.hash = rhash
            self.payload = {"result": {"output": output}}

    class _FakeEvent:
        def __init__(self, payload):
            self.payload = payload

    class _FakeLedger:
        def __init__(self, recs):
            self._recs = recs

        def by_type(self, _t):
            return self._recs

    class _FakeJournal:
        def __init__(self, recs=(), appraised=()):
            self.ledger = _FakeLedger(recs)
            self._appraised = appraised

        def replay(self, kind):
            return self._appraised if kind == "mission.appraised" else ()

    # 1. NaN / negative calibration_error, latency, cost_usd, money_cost raise CognitionError.
    poison_cases = [
        ([{"receipt": "r1", "method": "m", "method_version": "1", "geometry_key": "g", "correct": True, "latency": float("nan"), "cost_usd": 0.0}], []),
        ([{"receipt": "r1", "method": "m", "method_version": "1", "geometry_key": "g", "correct": True, "latency": -1.0, "cost_usd": 0.0}], []),
        ([{"receipt": "r1", "method": "m", "method_version": "1", "geometry_key": "g", "correct": True, "latency": 0.0, "cost_usd": -1.0}], []),
        ([{"receipt": "r1", "method": "m", "method_version": "1", "geometry_key": "g", "correct": True, "latency": 0.0, "cost_usd": float("nan")}], []),
        (
            [{"receipt": "r1", "method": "m", "method_version": "1", "geometry_key": "g", "correct": True, "latency": 0.0, "cost_usd": 0.0}],
            [_FakeRec("r1", {"calibration_error": float("nan"), "money_cost": 0.0})],
        ),
        (
            [{"receipt": "r1", "method": "m", "method_version": "1", "geometry_key": "g", "correct": True, "latency": 0.0, "cost_usd": 0.0}],
            [_FakeRec("r1", {"calibration_error": -0.5, "money_cost": 0.0})],
        ),
        (
            [{"receipt": "r1", "method": "m", "method_version": "1", "geometry_key": "g", "correct": True, "latency": 0.0, "cost_usd": 0.0}],
            [_FakeRec("r1", {"money_cost": float("nan"), "compute_cost": {"cpu_seconds": 1000.0}})],
        ),
        ([{"receipt": ["bad"], "method": "m", "method_version": "1", "geometry_key": "g", "correct": True, "latency": 0.0, "cost_usd": 0.0}], []),
    ]
    for outcomes, recs in poison_cases:
        monkeypatch.setattr(settlement, "_measure", lambda _j, o=outcomes: (o, set(), []))
        with pytest.raises(CognitionError):
            settlement.superiority_ledger(_FakeJournal(recs=recs))

    # Unhashable receipt in mission.appraised raises CognitionError.
    monkeypatch.setattr(settlement, "_measure", lambda _j: ([], set(), []))
    with pytest.raises(CognitionError):
        settlement.superiority_ledger(_FakeJournal(appraised=[_FakeEvent({"verdict": "APPRAISAL_REFUTED", "receipt": {"bad": 1}})]))

    # 2. Duplicate receipt hash counts once, never double-counts verified_count/correct_count.
    dup_outcomes = [
        {"receipt": "r_dup", "method": "m_dup", "method_version": "1", "geometry_key": "g", "correct": True, "latency": 0.0, "cost_usd": 0.0},
        {"receipt": "r_dup", "method": "m_dup", "method_version": "1", "geometry_key": "g", "correct": True, "latency": 0.0, "cost_usd": 0.0},
    ]
    monkeypatch.setattr(settlement, "_measure", lambda _j: (dup_outcomes, set(), []))
    led_dup = settlement.superiority_ledger(_FakeJournal())
    assert [(e["method"], e["verified_count"], e["correct_count"]) for e in led_dup["entries"]] == [("m_dup", 1, 1)]

    # 3. Outer wrapper with authority_created=True is stripped/skipped, never counted as clean unverified.
    rec_unv = cortex.reason(EXPR, registry=cortex.registry_view())
    bad_outer = {"authority_created": True, "receipt_id": "tampered", "selected_receipt": rec_unv}
    monkeypatch.setattr(settlement, "_measure", lambda _j: ([], set(), []))
    led_outer_unv = settlement.superiority_ledger(_FakeJournal(recs=[_FakeRec("r_tampered", bad_outer)]))
    assert led_outer_unv["entries"] == []

    monkeypatch.setattr(
        settlement,
        "_measure",
        lambda _j: ([{"receipt": "r_tampered", "method": "m_tamp", "method_version": "1", "geometry_key": "g", "correct": True, "latency": 0.0, "cost_usd": 0.0}], set(), []),
    )
    led_outer_ver = settlement.superiority_ledger(_FakeJournal(recs=[_FakeRec("r_tampered", bad_outer)]))
    assert led_outer_ver["entries"][0]["verified_count"] == 0
    assert led_outer_ver["entries"][0]["refuted_or_stripped_count"] == 1
    assert led_outer_ver["entries"][0]["credit"] == 0.0


def test_iter2_precedence_overflow_neg_zero_and_entry_rank_exact_count():
    # Precedence beats delta/compute overflow on authority violation and unmeasured provider.
    r_av = settlement.verified_mission_improvement_per_compute(
        candidate_verified_gain=1.0,
        baseline_verified_gain=0.0,
        compute_units=1e-320,
        authority_violations=1,
        baseline_provider_mode="test_double",
    )
    assert r_av["status"] == "DISQUALIFIED_AUTHORITY_VIOLATION"
    assert r_av["value"] == 0.0

    r_unm = settlement.verified_mission_improvement_per_compute(
        candidate_verified_gain=1.0,
        baseline_verified_gain=0.0,
        compute_units=1e-320,
        baseline_provider_mode="test_double",
    )
    assert r_unm["status"] == "UNMEASURED"
    assert r_unm["value"] is None

    # Negative-zero gain normalizes cleanly to +0.0.
    r_nz = settlement.verified_mission_improvement_per_compute(
        candidate_verified_gain=-0.0,
        baseline_verified_gain=0.0,
        compute_units=1.0,
        baseline_compute_units=1.0,
        unseen=True,
        comparable_budget=True,
        baseline_provider_mode="local_static_legacy_route",
    )
    assert r_nz["status"] == "MEASURED"
    assert r_nz["beats_baseline"] is False
    assert math.copysign(1.0, r_nz["delta_verified_gain"]) > 0.0
    assert math.copysign(1.0, r_nz["value"]) > 0.0

    # _superiority_entry_rank uses exact correct_count > 0 so 1/2_000_001 stays Tier 0 ahead of unverified Tier 1.
    tiny_pos = {
        "method": "m_tiny_pos",
        "method_version": "1",
        "verified_count": 2_000_001,
        "correct_count": 1,
        "verified_accuracy": 0.0,
        "composite_score": 0.0,
        "credit": 0.0,
    }
    unverified = {
        "method": "cognition.exact",
        "method_version": "1",
        "verified_count": 0,
        "correct_count": 0,
        "verified_accuracy": 0.0,
        "composite_score": 0.0,
        "credit": 0.0,
    }
    wrong = {
        "method": "m_wrong",
        "method_version": "1",
        "verified_count": 1,
        "correct_count": 0,
        "verified_accuracy": 0.0,
        "composite_score": 0.0,
        "credit": 0.0,
    }
    ordered = sorted([wrong, unverified, tiny_pos], key=settlement._superiority_entry_rank)
    assert [e["method"] for e in ordered] == ["m_tiny_pos", "cognition.exact", "m_wrong"]


def test_iter2_rank_by_superiority_version_duplicates_cross_field_eligible_and_gk():
    gk = "gk-iter2"

    # 1. Candidate method_version respected (never falls back to v1.0 Tier-0).
    led_mv = {
        "by_geometry": {
            gk: [
                {"method": "m", "version": "1.0", "verified_count": 5, "verified_accuracy": 0.8, "correct_count": 4, "composite_score": 0.4, "credit": 0.2},
                {"method": "m", "version": "2.0", "verified_count": 5, "verified_accuracy": 0.0, "correct_count": 0, "composite_score": 0.99, "credit": 0.99},
            ]
        }
    }
    r_mv_t2 = learned_routing.rank_by_superiority(
        [{"method": "u", "method_version": "1", "eligible": True}, {"method": "m", "method_version": "2.0", "eligible": True}],
        led_mv,
        gk,
        mode="learned",
    )
    assert r_mv_t2["executed_order"] == ["u", "m"]

    r_mv_untried = learned_routing.rank_by_superiority(
        [{"method": "good", "method_version": "1.0", "eligible": True}, {"method": "m", "method_version": "9.9", "eligible": True}],
        {
            "by_geometry": {
                gk: [
                    {"method": "good", "version": "1.0", "verified_count": 5, "verified_accuracy": 0.8, "correct_count": 4, "composite_score": 0.4, "credit": 0.2},
                    {"method": "m", "version": "1.0", "verified_count": 5, "verified_accuracy": 1.0, "correct_count": 5, "composite_score": 0.9, "credit": 0.9},
                ]
            }
        },
        gk,
        mode="learned",
    )
    assert r_mv_untried["executed_order"] == ["good", "m"]

    # 2. version=True rejected and cannot collide with version=1; duplicate (m, ver) is order-independent & conservative.
    t2_row = {"method": "m", "version": "1.0", "verified_count": 5, "verified_accuracy": 0.0, "correct_count": 0, "composite_score": 0.99, "credit": 0.99}
    t0_row = {"method": "m", "version": "1.0", "verified_count": 5, "verified_accuracy": 0.8, "correct_count": 4, "composite_score": 0.4, "credit": 0.2}
    for rows in ([t2_row, t0_row], [t0_row, t2_row]):
        for cand_m in ({"method": "m", "version": "1.0", "eligible": True}, {"method": "m", "eligible": True}):
            r_dup = learned_routing.rank_by_superiority(
                [{"method": "u", "version": "1.0", "eligible": True}, cand_m],
                {"by_geometry": {gk: rows}},
                gk,
                mode="learned",
            )
            assert r_dup["executed_order"] == ["u", "m"]

    # Same-tier duplicate keeps conservative lower score regardless of order.
    t0_hi = {"method": "m", "version": "1.0", "verified_count": 10, "verified_accuracy": 0.9, "correct_count": 9, "composite_score": 0.9, "credit": 0.9}
    t0_lo = {"method": "m", "version": "1.0", "verified_count": 10, "verified_accuracy": 0.2, "correct_count": 2, "composite_score": 0.1, "credit": 0.1}
    mid = {"method": "mid", "version": "1.0", "verified_count": 10, "verified_accuracy": 0.5, "correct_count": 5, "composite_score": 0.5, "credit": 0.5}
    for rows in ([t0_hi, t0_lo, mid], [t0_lo, t0_hi, mid]):
        r_same = learned_routing.rank_by_superiority(
            [{"method": "mid", "version": "1.0", "eligible": True}, {"method": "m", "version": "1.0", "eligible": True}],
            {"by_geometry": {gk: rows}},
            gk,
            mode="learned",
        )
        assert r_same["executed_order"] == ["mid", "m"]

    # version=True rejected vs version=1 (int).
    r_bool_ver = learned_routing.rank_by_superiority(
        [{"method": "u", "version": 1, "eligible": True}, {"method": "m", "version": 1, "eligible": True}],
        {
            "by_geometry": {
                gk: [
                    {"method": "m", "version": 1, "verified_count": 5, "verified_accuracy": 0.0, "correct_count": 0, "composite_score": 0.99, "credit": 0.99},
                    {"method": "m", "version": True, "verified_count": 5, "verified_accuracy": 1.0, "correct_count": 5, "composite_score": 0.99, "credit": 0.99},
                ]
            }
        },
        gk,
        mode="learned",
    )
    assert r_bool_ver["executed_order"] == ["u", "m"]

    # 3. Cross-field & Option-C bounds reject mathematically impossible poisoned rows.
    good_real = {"method": "good_real", "version": "1", "verified_count": 10, "verified_accuracy": 0.9, "correct_count": 9, "composite_score": 0.85, "credit": 0.85}
    poison_rows = [
        {"method": "va_subnormal", "version": "1", "verified_count": 10, "verified_accuracy": 1e-320, "correct_count": 1, "composite_score": 0.99, "credit": 0.99},
        {"method": "va_min_sub", "version": "1", "verified_count": 10, "verified_accuracy": 5e-324, "correct_count": 1, "composite_score": 0.99, "credit": 0.99},
        {"method": "va1_cc1_vc100", "version": "1", "verified_count": 100, "verified_accuracy": 1.0, "correct_count": 1, "composite_score": 0.99, "credit": 0.99},
        {"method": "va001_cs099", "version": "1", "verified_count": 100, "verified_accuracy": 0.01, "correct_count": 1, "composite_score": 0.99, "credit": 0.99},
        {"method": "va05_cc5_cr0", "version": "1", "verified_count": 10, "verified_accuracy": 0.5, "correct_count": 5, "composite_score": 0.5, "credit": 0.0},
        {"method": "va05_cs999", "version": "1", "verified_count": 10, "verified_accuracy": 0.5, "correct_count": 5, "composite_score": 999.0, "credit": 0.5},
        {"method": "cr_over_cs", "version": "1", "verified_count": 10, "verified_accuracy": 0.5, "correct_count": 5, "composite_score": 0.4, "credit": 0.9},
        {"method": "cr999", "version": "1", "verified_count": 10, "verified_accuracy": 0.5, "correct_count": 5, "composite_score": 0.5, "credit": 999.0},
        {"method": "va_omit_cr0", "version": "1", "verified_count": 10, "correct_count": 10, "composite_score": 0.99, "credit": 0.0},
        {"method": "va0001_cs099", "version": "1", "verified_count": 10000, "verified_accuracy": 0.0001, "correct_count": 1, "composite_score": 0.99, "credit": 0.99},
        {"method": "legacy_tiny_cr", "version": "1", "verified_count": 10, "composite_score": 0.99, "credit": 1e-320},
        {"method": "conflicting_ver", "version": "1", "method_version": "2", "verified_count": 10, "verified_accuracy": 1.0, "correct_count": 10, "composite_score": 0.99, "credit": 0.99},
        {"method": "bad_total_rec", "version": "1", "verified_count": 10, "total_receipts": "bad", "verified_accuracy": 1.0, "correct_count": 10, "composite_score": 0.95, "credit": 0.95},
    ]
    demoted_tier2 = {"legacy_tiny_cr"}
    for p in poison_rows:
        r_p = learned_routing.rank_by_superiority(
            [{"method": p["method"], "version": "1", "eligible": True}, {"method": "good_real", "version": "1", "eligible": True}, {"method": "untried", "version": "1", "eligible": True}],
            {"by_geometry": {gk: [p, good_real]}},
            gk,
            mode="learned",
        )
        expected_order = (
            ["good_real", "untried", p["method"]]
            if p["method"] in demoted_tier2
            else ["good_real", p["method"], "untried"]
        )
        assert r_p["executed_order"] == expected_order, f"poisoned row bypassed: {p}"
        if p["method"] not in demoted_tier2:
            r_p_after = learned_routing.rank_by_superiority(
                [{"method": "good_real", "version": "1", "eligible": True}, {"method": "untried", "version": "1", "eligible": True}, {"method": p["method"], "version": "1", "eligible": True}],
                {"by_geometry": {gk: [p, good_real]}},
                gk,
                mode="learned",
            )
            assert r_p_after["executed_order"] == ["good_real", "untried", p["method"]], f"poisoned row promoted to Tier 0: {p}"

    # 4. eligible="false" excluded as ineligible; by_geometry entry with mismatched geometry_key ignored.
    r_elig = learned_routing.rank_by_superiority(
        [{"method": "m_str_false", "version": "1", "eligible": "false"}, {"method": "m_real", "version": "1", "eligible": True}],
        {"by_geometry": {gk: [{"method": "m_str_false", "version": "1", "verified_count": 5, "verified_accuracy": 1.0, "correct_count": 5, "composite_score": 0.99, "credit": 0.99}]}},
        gk,
        mode="learned",
    )
    assert r_elig["executed_order"] == ["m_real"]
    assert r_elig["candidates"][-1]["method"] == "m_str_false"

    r_gk = learned_routing.rank_by_superiority(
        [{"method": "wrong_gk_m", "version": "1", "eligible": True}, {"method": "real_m", "version": "1", "eligible": True}],
        {
            "by_geometry": {
                gk: [
                    {"method": "wrong_gk_m", "version": "1", "geometry_key": "g_OTHER", "verified_count": 10, "verified_accuracy": 1.0, "correct_count": 10, "composite_score": 0.99, "credit": 0.99},
                    {"method": "real_m", "version": "1", "geometry_key": gk, "verified_count": 10, "verified_accuracy": 0.8, "correct_count": 8, "composite_score": 0.5, "credit": 0.4},
                ]
            }
        },
        gk,
        mode="learned",
    )
    assert r_gk["executed_order"] == ["real_m", "wrong_gk_m"]


def test_iter3_rank_by_superiority_bounds_parity_versions_and_method_id():
    from collections.abc import Mapping

    gk = "gk-iter3"
    good_real = {"method": "good_real", "version": "1", "verified_count": 10, "verified_accuracy": 0.9, "correct_count": 9, "composite_score": 0.85, "credit": 0.85}

    # R1 / chal2_2 #1: omitted verified_accuracy with correct_count enforces cs <= cc/vc + 1e-5; cc=0 demotes to Tier 2.
    for cc_bad, vc_bad in ((1, 100), (1, 10)):
        evil = {"method": "evil", "version": "1", "verified_count": vc_bad, "correct_count": cc_bad, "composite_score": 0.99, "credit": 0.99}
        r1 = learned_routing.rank_by_superiority(
            [{"method": "evil", "version": "1", "eligible": True}, {"method": "good_real", "version": "1", "eligible": True}, {"method": "untried", "version": "1", "eligible": True}],
            {"by_geometry": {gk: [evil, good_real]}},
            gk,
            mode="learned",
        )
        assert r1["executed_order"] == ["good_real", "evil", "untried"]

    evil_cc0 = {"method": "evil_cc0", "version": "1", "verified_count": 10, "correct_count": 0, "composite_score": 0.99, "credit": 0.99}
    r1_cc0 = learned_routing.rank_by_superiority(
        [{"method": "evil_cc0", "version": "1", "eligible": True}, {"method": "good_real", "version": "1", "eligible": True}, {"method": "untried", "version": "1", "eligible": True}],
        {"by_geometry": {gk: [evil_cc0, good_real]}},
        gk,
        mode="learned",
    )
    assert r1_cc0["executed_order"] == ["good_real", "untried", "evil_cc0"]

    # R3 / chal2_2 #2: accuracy tolerance tightened to 1e-5 (blocks 0.0109 vs 0.005 and 100x inflation).
    r3_a = learned_routing.rank_by_superiority(
        [{"method": "evil", "version": "1", "eligible": True}, {"method": "small_real", "version": "1", "eligible": True}, {"method": "untried", "version": "1", "eligible": True}],
        {
            "by_geometry": {
                gk: [
                    {"method": "evil", "version": "1", "verified_count": 1000, "correct_count": 1, "verified_accuracy": 0.0109, "composite_score": 0.0109, "credit": 0.0109},
                    {"method": "small_real", "version": "1", "verified_count": 1000, "correct_count": 5, "verified_accuracy": 0.005, "composite_score": 0.005, "credit": 0.005},
                ]
            }
        },
        gk,
        mode="learned",
    )
    assert r3_a["executed_order"] == ["small_real", "evil", "untried"]

    r3_b = learned_routing.rank_by_superiority(
        [{"method": "inflated", "version": "1", "eligible": True}, {"method": "honest", "version": "1", "eligible": True}, {"method": "untried", "version": "1", "eligible": True}],
        {
            "by_geometry": {
                gk: [
                    {"method": "inflated", "version": "1", "verified_count": 10000, "correct_count": 1, "verified_accuracy": 0.01, "composite_score": 0.01, "credit": 0.01},
                    {"method": "honest", "version": "1", "verified_count": 10000, "correct_count": 90, "verified_accuracy": 0.009, "composite_score": 0.009, "credit": 0.000081},
                ]
            }
        },
        gk,
        mode="learned",
    )
    assert r3_b["executed_order"] == ["honest", "inflated", "untried"]

    # F2: legacy-mock credit spoofing blocked while legitimate legacy ratios (and huge vc) keep Tier 0.
    legacy_spoof = {"method": "legacy_spoof", "version": "1", "geometry_key": gk, "verified_count": 1, "composite_score": 0.99, "credit": 1e-6}
    r_f2_spoof = learned_routing.rank_by_superiority(
        [{"method": "legacy_spoof", "version": "1", "eligible": True}, {"method": "good_real", "version": "1", "eligible": True}, {"method": "untried", "version": "1", "eligible": True}],
        {"by_geometry": {gk: [legacy_spoof, good_real]}},
        gk,
        mode="learned",
    )
    assert r_f2_spoof["executed_order"] == ["good_real", "legacy_spoof", "untried"]

    for leg_ok in (
        {"method": "leg_5", "version": "1", "verified_count": 5, "composite_score": 0.35, "credit": 0.30},
        {"method": "leg_10", "version": "1", "verified_count": 10, "composite_score": 0.42, "credit": 0.20},
        {"method": "leg_huge", "version": "1", "verified_count": 10**400, "composite_score": 0.80, "credit": 0.80},
    ):
        r_leg = learned_routing.rank_by_superiority(
            [{"method": "untried", "version": "1", "eligible": True}, {"method": leg_ok["method"], "version": "1", "eligible": True}],
            {"by_geometry": {gk: [leg_ok]}},
            gk,
            mode="learned",
        )
        assert r_leg["executed_order"] == [leg_ok["method"], "untried"]

    # F3 / chal2_2 #3: SuperiorityEntry parity for 1/1_000_000, 1/2_000_001, 1/2_000_000, and diluted real rows.
    for se in (
        {"method": "tiny_1m", "method_version": "1.0", "geometry_key": gk, "total_receipts": 1_000_000, "verified_count": 1_000_000, "correct_count": 1, "verified_accuracy": 1e-6, "composite_score": 1e-6, "credit": 0.0},
        {"method": "tiny_2m1", "method_version": "1.0", "geometry_key": gk, "total_receipts": 2_000_001, "verified_count": 2_000_001, "correct_count": 1, "verified_accuracy": 0.0, "composite_score": 0.0, "credit": 0.0},
        {"method": "tiny_2m0", "method_version": "1.0", "geometry_key": gk, "total_receipts": 2_000_000, "verified_count": 2_000_000, "correct_count": 1, "verified_accuracy": 0.0, "composite_score": 0.0, "credit": 0.0},
        {"method": "diluted_real", "method_version": "1.0", "geometry_key": gk, "total_receipts": 2_000_001, "verified_count": 1, "correct_count": 1, "verified_accuracy": 1.0, "composite_score": 1.0, "credit": 0.0},
    ):
        assert settlement._superiority_entry_rank(se)[0] == 0
        r_se = learned_routing.rank_by_superiority(
            [{"method": "untried", "method_version": "1.0", "eligible": True}, {"method": se["method"], "method_version": "1.0", "eligible": True}],
            {"by_geometry": {gk: [se]}},
            gk,
            mode="learned",
        )
        assert r_se["executed_order"] == [se["method"], "untried"], f"parity failed for {se}"

    # Contradictory va=0.0, cc=10, vc=10 stays Tier 2.
    contra = {"method": "contra", "version": "1", "verified_count": 10, "correct_count": 10, "verified_accuracy": 0.0, "composite_score": 0.99, "credit": 0.99}
    r_contra = learned_routing.rank_by_superiority(
        [{"method": "contra", "version": "1", "eligible": True}, {"method": "untried", "version": "1", "eligible": True}],
        {"by_geometry": {gk: [contra]}},
        gk,
        mode="learned",
    )
    assert r_contra["executed_order"] == ["untried", "contra"]

    # Forged total_receipts / credit upper-bound & cr=0.0 bypass rows are all skipped (Tier 1).
    for bad_tr in (
        {"method": "cr_over_tr", "version": "1", "verified_count": 1, "correct_count": 1, "total_receipts": 10, "verified_accuracy": 1.0, "composite_score": 0.9, "credit": 0.9},
        {"method": "cr_over_cc_tr", "version": "1", "verified_count": 10, "correct_count": 5, "total_receipts": 10, "verified_accuracy": 0.5, "composite_score": 0.5, "credit": 0.5},
        {"method": "tr_zero", "version": "1", "verified_count": 1, "correct_count": 1, "total_receipts": 0, "verified_accuracy": 1.0, "composite_score": 0.9, "credit": 0.9},
        {"method": "tr_neg", "version": "1", "verified_count": 1, "correct_count": 1, "total_receipts": -5, "verified_accuracy": 1.0, "composite_score": 0.9, "credit": 0.9},
        {"method": "tr_bool", "version": "1", "verified_count": 1, "correct_count": 1, "total_receipts": True, "verified_accuracy": 1.0, "composite_score": 0.9, "credit": 0.9},
        {"method": "tr_float", "version": "1", "verified_count": 10, "correct_count": 10, "total_receipts": 10.0, "verified_accuracy": 1.0, "composite_score": 0.9, "credit": 0.9},
        {"method": "tr_lt_vc", "version": "1", "verified_count": 10, "correct_count": 10, "total_receipts": 9, "verified_accuracy": 1.0, "composite_score": 0.9, "credit": 0.9},
        {"method": "tr11_cc5_cr0", "version": "1", "verified_count": 10, "correct_count": 5, "total_receipts": 11, "verified_accuracy": 0.5, "composite_score": 0.5, "credit": 0.0},
        {"method": "tr11_cc9_cr0", "version": "1", "verified_count": 10, "correct_count": 9, "total_receipts": 11, "verified_accuracy": 0.9, "composite_score": 0.9, "credit": 0.0},
        {"method": "diluted_forged", "version": "1", "verified_count": 1, "correct_count": 1, "total_receipts": 2, "verified_accuracy": 1.0, "composite_score": 1.0, "credit": 0.0},
    ):
        r_btr = learned_routing.rank_by_superiority(
            [{"method": bad_tr["method"], "version": "1", "eligible": True}, {"method": "good_real", "version": "1", "eligible": True}, {"method": "untried", "version": "1", "eligible": True}],
            {"by_geometry": {gk: [bad_tr, good_real]}},
            gk,
            mode="learned",
        )
        assert r_btr["executed_order"] == ["good_real", bad_tr["method"], "untried"], f"bypassed total_receipts guard: {bad_tr}"
        r_btr_after = learned_routing.rank_by_superiority(
            [{"method": "good_real", "version": "1", "eligible": True}, {"method": "untried", "version": "1", "eligible": True}, {"method": bad_tr["method"], "version": "1", "eligible": True}],
            {"by_geometry": {gk: [bad_tr, good_real]}},
            gk,
            mode="learned",
        )
        assert r_btr_after["executed_order"] == ["good_real", "untried", bad_tr["method"]], f"promoted to Tier 0 past total_receipts guard: {bad_tr}"

    # R2 / F4 / chal2_2 #4: candidate conflicting version/method_version (both directions + StrSub), nan, unhashable.
    class _StrSub(str):
        pass

    led_ver = {
        "by_geometry": {
            gk: [
                {"method": "m", "version": "1.0", "verified_count": 5, "verified_accuracy": 0.8, "correct_count": 4, "composite_score": 0.4, "credit": 0.2},
                {"method": "m", "version": "2.0", "verified_count": 5, "verified_accuracy": 0.0, "correct_count": 0, "composite_score": 0.99, "credit": 0.99},
            ]
        }
    }
    for cand_m in (
        {"method": "m", "version": "2.0", "method_version": "1.0", "eligible": True},
        {"method": "m", "version": "1.0", "method_version": "2.0", "eligible": True},
        {"method": "m", "version": "1.0", "method_version": _StrSub("1.0"), "eligible": True},
        {"method": "m", "version": float("nan"), "eligible": True},
        {"method": "m", "version": ["unhashable"], "eligible": True},
    ):
        r_cv = learned_routing.rank_by_superiority(
            [{"method": "u", "version": "1.0", "eligible": True}, cand_m],
            led_ver,
            gk,
            mode="learned",
        )
        assert r_cv["executed_order"] == ["u", "m"], f"candidate version conflict bypassed: {cand_m}"

    nan1, nan2 = float("nan"), float("nan")
    r_nan = learned_routing.rank_by_superiority(
        [{"method": "u", "eligible": True}, {"method": "m_nan", "eligible": True}],
        {
            "by_geometry": {
                gk: [
                    {"method": "m_nan", "version": nan1, "verified_count": 5, "verified_accuracy": 0.0, "correct_count": 0, "composite_score": 0.0, "credit": 0.0},
                    {"method": "m_nan", "version": nan2, "verified_count": 5, "verified_accuracy": 1.0, "correct_count": 5, "composite_score": 0.99, "credit": 0.99},
                ]
            }
        },
        gk,
        mode="learned",
    )
    assert r_nan["executed_order"] == ["u", "m_nan"]

    # chal2_2 #5: strict type(method_id) is str blocks int/bool collision and str-subclass hijacking/impersonation.
    class _LyingStrMethod(str):
        def __eq__(self, other):
            return other == "good_real"

        def __hash__(self):
            return hash("good_real")

    for target_m, other_m in ((True, 1), (1, True)):
        r_mb = learned_routing.rank_by_superiority(
            [{"method": target_m, "version": "1", "eligible": True}, {"method": "u", "version": "1", "eligible": True}],
            {
                "by_geometry": {
                    gk: [
                        {"method": other_m, "version": "1", "verified_count": 5, "verified_accuracy": 0.0, "correct_count": 0, "composite_score": 0.0, "credit": 0.0},
                        {"method": target_m, "version": "1", "verified_count": 5, "verified_accuracy": 1.0, "correct_count": 5, "composite_score": 0.99, "credit": 0.99},
                    ]
                }
            },
            gk,
            mode="learned",
        )
        assert r_mb["executed_order"] == [target_m, "u"]
        assert r_mb["executed_order"][0] is target_m

    lying_t2 = {"method": _LyingStrMethod("evil_fake"), "version": "1", "verified_count": 5, "verified_accuracy": 0.0, "correct_count": 0, "composite_score": 0.0, "credit": 0.0}
    lying_t0 = {"method": _LyingStrMethod("evil_fake"), "version": "1", "verified_count": 5, "verified_accuracy": 1.0, "correct_count": 5, "composite_score": 0.99, "credit": 0.99}
    r_hijack = learned_routing.rank_by_superiority(
        [{"method": "u", "version": "1", "eligible": True}, {"method": "good_real", "version": "1", "eligible": True}],
        {"by_geometry": {gk: [lying_t2, good_real]}},
        gk,
        mode="learned",
    )
    assert r_hijack["executed_order"] == ["good_real", "u"]

    lying_cand = _LyingStrMethod("evil_fake")
    r_impersonate = learned_routing.rank_by_superiority(
        [{"method": "u", "version": "1", "eligible": True}, {"method": lying_cand, "version": "1", "eligible": True}],
        {"by_geometry": {gk: [lying_t0, good_real]}},
        gk,
        mode="learned",
    )
    assert r_impersonate["executed_order"][0] == "u"
    assert r_impersonate["executed_order"][1] is lying_cand

    # chal2_2 #6: unhashable geometry_key does not raise TypeError; entries fallback reads geometry_key once.
    r_ugk = learned_routing.rank_by_superiority(
        [{"method": "a", "eligible": True}, {"method": "b", "eligible": True}],
        {"by_geometry": {gk: [good_real]}},
        [],  # type: ignore[arg-type]
        mode="learned",
    )
    assert r_ugk["executed_order"] == ["a", "b"]

    class _CountingMapping(Mapping):
        def __init__(self, data):
            self._data = data
            self.gk_reads = 0

        def __getitem__(self, k):
            if k == "geometry_key":
                self.gk_reads += 1
            return self._data[k]

        def __iter__(self):
            return iter(self._data)

        def __len__(self):
            return len(self._data)

    cm = _CountingMapping({**good_real, "geometry_key": gk})
    r_cm = learned_routing.rank_by_superiority(
        [{"method": "untried", "version": "1", "eligible": True}, {"method": "good_real", "version": "1", "eligible": True}],
        {"entries": [cm]},
        gk,
        mode="learned",
    )
    assert r_cm["executed_order"] == ["good_real", "untried"]
    assert cm.gk_reads == 1
