"""Unit tests for Wave 2 Slice A Feature #15: Proof-of-Superiority settlement & Shapley hook."""
from __future__ import annotations

import math
import sys
import types
import pytest

from greg.body import Body
from greg.cognition import cortex, learned_routing, settlement
from greg.cognition.contracts import ProblemGeometry
from tests.greg_fixtures import Clock, drop, make_body, mission, signed

EXPR = {"problem_id": "s:calc", "operation": "calculate", "data": {"expression": "2 + 3"}}


def test_superiority_score_rewards_lower_cost_latency_and_calibration_error():
    fast_cheap = settlement.superiority_score(1.0, 0.02, 50.0, 0.0)
    slow_llm = settlement.superiority_score(1.0, 0.15, 4000.0, 0.25)
    assert 0.0 <= slow_llm["score"] < fast_cheap["score"] <= 1.0

    # Zero accuracy lowers score sharply relative to accurate baseline.
    wrong = settlement.superiority_score(0.0, 0.0, 1.0, 0.0)
    assert wrong["score"] < fast_cheap["score"]


def test_superiority_ledger_unverified_zero_credit_and_refutation_strips_credit(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    value = cortex.reason(EXPR, registry=cortex.registry_view())["output"]
    step = {"capability": "cognition.solve", "target": "cognition:s", "params": EXPR}
    drop(home, signed(key, body_id, "MISSION", mission(
        "m:calc",
        checks=[{"check_id": "calc", "description": "exact calc", "sensor": step,
                 "predicate": {"op": "equals", "field": "output", "value": value}}],
        strategies=[{"action_id": "solve", **step, "advances": ["calc"], "rationale": "calc"}],
        capabilities=["cognition.solve"], targets=("cognition:*",), ceiling="read_only")))

    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        for _ in range(6):
            body.tick()
            clock.advance(31)

        gk = cortex.geometry_key(ProblemGeometry(epistemic_class="arithmetic"))
        static_base = {"verified_accuracy": 0.8, "calibration_error": 0.1, "latency_ms": 1000.0, "total_cost": 0.05}
        llm_base = {"verified_accuracy": 0.9, "calibration_error": 0.15, "latency_ms": 3000.0, "total_cost": 0.20}

        led = settlement.superiority_ledger(
            body.journal, static_baseline=static_base, llm_baseline=llm_base,
        )
        assert led["authority_created"] is False
        exact_entries = [e for e in led["entries"] if e["method"] == "cognition.exact"]
        assert exact_entries
        entry = exact_entries[0]
        assert entry["verified_count"] == 1
        assert entry["correct_count"] == 1
        assert entry["credit"] > 0.0
        assert entry["beats_static"] is True
        assert entry["beats_llm"] is True
        assert entry["delta_vs_static"] > 0.0
        assert entry["delta_vs_llm"] > 0.0

        # Emit an APPRAISAL_REFUTED correction against that receipt -> credit MUST be stripped on replay!
        obs = list(body.journal.replay("mission.observed"))[0]
        rhash = obs.payload["receipt"]
        body.journal.record("evidence.correction", {
            "cause_id": "corr-1",
            "class": "APPRAISAL_REFUTED",
            "impugns_measurement": True,
            "affected": {"receipts": [rhash], "path": ["m:calc", "calc"]},
        }, key="corr-1")
        led_after = settlement.superiority_ledger(
            body.journal, static_baseline=static_base, llm_baseline=llm_base,
        )
        entry_after = [e for e in led_after["entries"] if e["method"] == "cognition.exact"][0]
        assert entry_after["verified_count"] == 0
        assert entry_after["correct_count"] == 0
        assert entry_after["credit"] == 0.0
        assert entry_after["refuted_or_stripped_count"] >= 1
        # Verify replay is deterministic.
        assert settlement.superiority_ledger(body.journal, static_baseline=static_base, llm_baseline=llm_base) == led_after

    # Also test unverified receipt in a fresh body -> strictly 0.0 credit!
    unv_dir = tmp_path / "unv"
    unv_dir.mkdir()
    home2, key2, body_id2, _ = make_body(unv_dir)
    with Body(home2, clock=Clock()) as body2:
        body2.boot()
        rec = cortex.reason(EXPR, registry=cortex.registry_view())
        body2.journal.ledger.append("receipt", {"result": {"output": rec}})
        led_unv = settlement.superiority_ledger(body2.journal)
        exact_unv = [e for e in led_unv["entries"] if e["method"] == "cognition.exact"]
        assert exact_unv
        assert exact_unv[0]["unverified_count"] == 1
        assert exact_unv[0]["verified_count"] == 0
        assert exact_unv[0]["credit"] == 0.0
        assert exact_unv[0]["composite_score"] == 0.0


def test_rank_by_superiority_never_bypasses_eligibility():
    gk = "gk-test"
    cands = [
        {"method": "m_inelig", "version": "1", "eligible": False},
        {"method": "m_slow", "version": "1", "eligible": True},
        {"method": "m_fast", "version": "1", "eligible": True},
    ]
    led = {
        "by_geometry": {
            gk: [
                {"method": "m_inelig", "method_version": "1", "geometry_key": gk, "verified_count": 5, "composite_score": 0.99, "credit": 0.99},
                {"method": "m_fast", "method_version": "1", "geometry_key": gk, "verified_count": 5, "composite_score": 0.95, "credit": 0.95},
                {"method": "m_slow", "method_version": "1", "geometry_key": gk, "verified_count": 5, "composite_score": 0.70, "credit": 0.70},
            ]
        }
    }
    shadow = learned_routing.rank_by_superiority(cands, led, gk, mode="shadow")
    assert shadow["executed_order"] == ["m_slow", "m_fast"]
    assert shadow["memory_order"] == ["m_fast", "m_slow"]
    assert shadow["would_change"] is True and shadow["changed_execution"] is False
    assert shadow["candidates"][-1]["method"] == "m_inelig"

    learned = learned_routing.rank_by_superiority(cands, led, gk, mode="learned")
    assert learned["executed_order"] == ["m_fast", "m_slow"]
    assert learned["changed_execution"] is True
    assert learned["candidates"][-1]["method"] == "m_inelig"
    assert learned["authority_created"] is False


def test_attribute_tissue_credit_unavailable_without_shapley_and_efficiency_with_shapley(monkeypatch):
    # 1. Absent social_choice_shapley -> explicit UNAVAILABLE, NEVER uniform split!
    monkeypatch.setitem(sys.modules, "greg.cognition.social_choice_shapley", None)
    unavail = settlement.attribute_tissue_credit(
        {"receipt_id": "sha256:t1"},
        lambda s: float(len(s)),
        method_ids=["a", "b", "c"],
    )
    assert unavail["status"] == "UNAVAILABLE"
    assert unavail["credit"] == {}
    assert unavail["authority_created"] is False

    # 2. With exact Shapley implementation -> efficiency axiom holds!
    fake = types.ModuleType("greg.cognition.social_choice_shapley")

    def _exact_shapley(players, value_fn):
        n = len(players)
        vals = {}
        for p in players:
            others = [x for x in players if x != p]
            total = 0.0
            for mask in range(1 << len(others)):
                s = frozenset(others[i] for i in range(len(others)) if mask & (1 << i))
                w = math.factorial(len(s)) * math.factorial(n - len(s) - 1) / math.factorial(n)
                total += w * (value_fn(s | {p}) - value_fn(s))
            vals[p] = total
        return vals

    fake.shapley_values = _exact_shapley
    monkeypatch.setitem(sys.modules, "greg.cognition.social_choice_shapley", fake)

    def _coalition_value(s):
        v = 0.0
        if "a" in s:
            v += 2.0
        if "b" in s:
            v += 1.0
        if "a" in s and "b" in s:
            v += 3.0  # synergy
        return v

    res = settlement.attribute_tissue_credit(
        {"receipt_id": "sha256:t2"},
        _coalition_value,
        method_ids=["a", "b", "c"],
    )
    assert res["status"] == "ATTRIBUTED"
    assert res["efficiency_holds"] is True
    assert res["credit"]["a"] == pytest.approx(3.5)
    assert res["credit"]["b"] == pytest.approx(2.5)
    assert res["credit"]["c"] == pytest.approx(0.0)
    assert sum(res["credit"].values()) == pytest.approx(_coalition_value(frozenset({"a", "b", "c"})) - _coalition_value(frozenset()))
    assert res["authority_created"] is False


def test_attribute_tissue_credit_with_live_social_choice_shapley():
    def _coalition_value(s):
        return (2.0 if "a" in s else 0.0) + (1.0 if "b" in s else 0.0) + (3.0 if ("a" in s and "b" in s) else 0.0)

    res = settlement.attribute_tissue_credit(
        {"receipt_id": "sha256:live"},
        _coalition_value,
        method_ids=["a", "b", "c"],
        seed=0,
        n_permutations=256,
    )
    assert res["status"] == "ATTRIBUTED"
    assert res["efficiency_holds"] is True
    assert res["credit"]["a"] == pytest.approx(3.5)
    assert res["credit"]["b"] == pytest.approx(2.5)
    assert res["credit"]["c"] == pytest.approx(0.0)
    assert res["authority_created"] is False


def test_w2_iter2_version_mismatch_never_inherits_credit():
    gk = "gk-ver"
    cands = [
        {"method": "m_v2", "version": "2.0", "eligible": True},
        {"method": "m_other", "version": "1.0", "eligible": True},
    ]
    led = {
        "by_geometry": {
            gk: [
                {"method": "m_v2", "method_version": "1.0", "geometry_key": gk, "verified_count": 5, "composite_score": 0.98, "credit": 0.98},
                {"method": "m_other", "method_version": "1.0", "geometry_key": gk, "verified_count": 5, "composite_score": 0.80, "credit": 0.80},
            ]
        }
    }
    res = learned_routing.rank_by_superiority(cands, led, gk, mode="learned")
    assert res["executed_order"] == ["m_other", "m_v2"]

    # Candidate omitting version (None) still uses fallback match.
    cands_unver = [
        {"method": "m_other", "version": "1.0", "eligible": True},
        {"method": "m_v2", "eligible": True},
    ]
    res_unver = learned_routing.rank_by_superiority(cands_unver, led, gk, mode="learned")
    assert res_unver["executed_order"] == ["m_v2", "m_other"]


def test_w2_iter2_attribute_tissue_credit_handles_shapley_abstain():
    r_overflow = settlement.attribute_tissue_credit(
        {"receipt_id": "sha256:ov"},
        lambda s: 1e15 if "a" in s else 0.0,
        method_ids=["a", "b"],
    )
    assert r_overflow["status"] == "ABSTAIN"
    assert r_overflow["credit"] == {}
    assert r_overflow["authority_created"] is False

    r_nan = settlement.attribute_tissue_credit(
        {"receipt_id": "sha256:nan"},
        lambda s: float("nan") if "a" in s else 0.0,
        method_ids=["a", "b"],
    )
    assert r_nan["status"] == "ABSTAIN"
    assert r_nan["credit"] == {}
    assert r_nan["authority_created"] is False

    r_perm = settlement.attribute_tissue_credit(
        {"receipt_id": "sha256:p1"},
        lambda s: float(len(s)),
        method_ids=["a", "b"],
        n_permutations=1,
    )
    assert r_perm["status"] == "ABSTAIN"
    assert r_perm["credit"] == {}
    assert r_perm["authority_created"] is False


def test_w2_iter3_settlement_cognition_error_and_learned_routing_hygiene():
    from greg.cognition.contracts import CognitionError

    with pytest.raises(CognitionError, match="method_ids"):
        settlement.attribute_tissue_credit({"receipt_id": "sha256:e"}, lambda s: 0.0, method_ids=[])
    with pytest.raises(CognitionError, match="callable"):
        settlement.attribute_tissue_credit({"receipt_id": "sha256:e"}, "not-callable", method_ids=["a"])
    with pytest.raises(CognitionError, match="positive sum"):
        settlement.SuperiorityWeights(accuracy=0.0, calibration=0.0, latency=0.0, cost=0.0)

    gk = "gk-iter3"
    cands = [
        {"method": "m_other", "version": "1.0", "eligible": True},
        {"method": "m_bool", "version": "1.0", "eligible": True},
        {"method": "m_mv", "version": "1.0", "eligible": True},
    ]
    led = {
        "by_geometry": {
            gk: [
                {"method": "m_bool", "version": "1.0", "geometry_key": gk, "verified_count": True, "composite_score": 0.99, "credit": 0.99},
                {"method": "m_mv", "version": None, "method_version": "1.0", "geometry_key": gk, "verified_count": 3, "composite_score": 0.95, "credit": 0.95},
                {"method": "m_other", "version": "1.0", "geometry_key": gk, "verified_count": 3, "composite_score": 0.80, "credit": 0.80},
            ]
        }
    }
    res = learned_routing.rank_by_superiority(cands, led, gk, mode="learned")
    assert res["executed_order"] == ["m_mv", "m_other", "m_bool"]


def test_w2_iter4_learned_routing_rejects_nonfinite_and_bool():
    gk = "gk-iter4"
    cands = [
        {"method": "m_other", "version": "1.0", "eligible": True},
        {"method": "m_nan_vc", "version": "1.0", "eligible": True},
        {"method": "m_inf_vc", "version": "1.0", "eligible": True},
        {"method": "m_bool_cs", "version": "1.0", "eligible": True},
        {"method": "m_nan_cs", "version": "1.0", "eligible": True},
        {"method": "m_inf_cr", "version": "1.0", "eligible": True},
    ]
    led = {
        "by_geometry": {
            gk: [
                {"method": "m_nan_vc", "version": "1.0", "geometry_key": gk, "verified_count": float("nan"), "composite_score": 0.99, "credit": 0.99},
                {"method": "m_inf_vc", "version": "1.0", "geometry_key": gk, "verified_count": float("inf"), "composite_score": 0.99, "credit": 0.99},
                {"method": "m_bool_cs", "version": "1.0", "geometry_key": gk, "verified_count": 5, "composite_score": True, "credit": 0.99},
                {"method": "m_nan_cs", "version": "1.0", "geometry_key": gk, "verified_count": 5, "composite_score": float("nan"), "credit": 0.99},
                {"method": "m_inf_cr", "version": "1.0", "geometry_key": gk, "verified_count": 5, "composite_score": 0.99, "credit": float("inf")},
                {"method": "m_other", "version": "1.0", "geometry_key": gk, "verified_count": 3, "composite_score": 0.50, "credit": 0.50},
            ]
        }
    }
    res_shadow = learned_routing.rank_by_superiority(cands, led, gk, mode="shadow")
    assert res_shadow["memory_order"][0] == "m_other"
    res_learned = learned_routing.rank_by_superiority(cands, led, gk, mode="learned")
    assert res_learned["executed_order"][0] == "m_other"
    assert res_learned["authority_created"] is False


def test_w2_iter5_learned_routing_int_and_overflow_guards():
    class MyFloat(float):
        pass

    gk = "gk-iter5"
    cands = [
        {"method": "m_other", "version": "1.0", "eligible": True},
        {"method": "m_frac", "version": "1.0", "eligible": True},
        {"method": "m_tiny", "version": "1.0", "eligible": True},
        {"method": "m_f1", "version": "1.0", "eligible": True},
        {"method": "m_myf", "version": "1.0", "eligible": True},
        {"method": "m_huge_cs", "version": "1.0", "eligible": True},
        {"method": "m_huge_cr", "version": "1.0", "eligible": True},
    ]
    led = {
        "by_geometry": {
            gk: [
                "not-a-mapping",
                123,
                None,
                {"method": "m_frac", "version": "1.0", "geometry_key": gk, "verified_count": 0.5, "composite_score": 0.99, "credit": 0.99},
                {"method": "m_tiny", "version": "1.0", "geometry_key": gk, "verified_count": 1e-308, "composite_score": 0.99, "credit": 0.99},
                {"method": "m_f1", "version": "1.0", "geometry_key": gk, "verified_count": 1.0, "composite_score": 0.99, "credit": 0.99},
                {"method": "m_myf", "version": "1.0", "geometry_key": gk, "verified_count": MyFloat(5.0), "composite_score": 0.99, "credit": 0.99},
                {"method": "m_huge_cs", "version": "1.0", "geometry_key": gk, "verified_count": 5, "composite_score": 10**400, "credit": 0.99},
                {"method": "m_huge_cr", "version": "1.0", "geometry_key": gk, "verified_count": 5, "composite_score": 0.99, "credit": 10**400},
                {"method": "m_other", "version": "1.0", "geometry_key": gk, "verified_count": 3, "composite_score": 0.50, "credit": 0.50},
            ]
        }
    }
    res = learned_routing.rank_by_superiority(cands, led, gk, mode="learned")
    assert res["executed_order"][0] == "m_other"
    assert res["authority_created"] is False

    # Huge exact int verified_count never overflows to float, and flat `entries` skips non-Mapping items.
    led_entries = {
        "entries": [
            "bad-row",
            {"method": "m_other", "version": "1.0", "geometry_key": gk, "verified_count": 10**400, "composite_score": 0.80, "credit": 0.80},
        ]
    }
    res_e = learned_routing.rank_by_superiority([{"method": "m_base", "version": "1.0", "eligible": True}, {"method": "m_other", "version": "1.0", "eligible": True}], led_entries, gk, mode="learned")
    assert res_e["executed_order"] == ["m_other", "m_base"]


def test_w2_iter6_learned_routing_subclass_and_container_guards():
    class BadFloat(float):
        def __float__(self):
            return float("nan")

    class BoomFloat(float):
        def __float__(self):
            raise ValueError("boom")

    gk = "gk-iter6"
    cands = [
        {"method": "m_other", "version": "1.0", "eligible": True},
        {"method": "m_bad", "version": "1.0", "eligible": True},
        {"method": "m_boom", "version": "1.0", "eligible": True},
    ]
    led_sub = {
        "by_geometry": {
            gk: [
                {"method": "m_bad", "version": "1.0", "geometry_key": gk, "verified_count": 5, "composite_score": BadFloat(0.99), "credit": 0.99},
                {"method": "m_boom", "version": "1.0", "geometry_key": gk, "verified_count": 5, "composite_score": BoomFloat(0.99), "credit": 0.99},
                {"method": ["unhashable"], "version": "1.0", "geometry_key": gk, "verified_count": 5, "composite_score": 0.99, "credit": 0.99},
                {"method": "m_other", "version": ["unhashable"], "geometry_key": gk, "verified_count": 5, "composite_score": 0.99, "credit": 0.99},
            ]
        }
    }
    res_sub = learned_routing.rank_by_superiority(cands, led_sub, gk, mode="learned")
    assert res_sub["executed_order"] == ["m_other", "m_bad", "m_boom"]
    assert res_sub["authority_created"] is False

    for bad_led in (
        "bogus",
        {"by_geometry": "not-a-mapping"},
        {"by_geometry": {gk: 123}},
        {"entries": 456},
    ):
        res_bad = learned_routing.rank_by_superiority(cands, bad_led, gk, mode="learned")
        assert res_bad["executed_order"] == ["m_other", "m_bad", "m_boom"]
        assert res_bad["authority_created"] is False

    unhash_cands = [
        {"method": ["bad"], "version": "1.0", "eligible": True},
        {"method": "m_other", "version": ["bad"], "eligible": True},
    ]
    res_uh = learned_routing.rank_by_superiority(unhash_cands, {"by_geometry": {gk: []}}, gk, mode="learned")
    assert res_uh["executed_order"] == [["bad"], "m_other"]
    assert res_uh["authority_created"] is False
