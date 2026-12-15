"""Section 13 rehearsal, decision layer: a pilot that looks profitable for us and loses the buyer money.

Synthetic fixture from the founder's build order of 2026-12-13: 20 delivered loads, 12 flagged, $50 of
avoidable staff time per genuinely unresolved exception, a flat $500 fee, $180 direct delivery cost. The
buyer's own system had already resolved 10 of the 12. Nothing here is evidence about real freight demand.
"""
import copy

import pytest

from greg.pilot_underwriting import UnderwritingError, underwrite


def record(*, flagged=12, value=5000, fee=50000, cost=18000, **extra):
    loads = [{"load_id": f"L{i:02d}", "exception": i <= flagged} for i in range(1, 21)]
    return {"kind": "pilot.record", "event_id": "ev-record-1", "loads": loads, "value_per_case_cents": value,
            "fee_cents": fee, "delivery_cost_cents": cost, **extra}


def reconciliation(resolved, event_id="ev-recon-1", **extra):
    return {"kind": "incumbent.reconciliation", "event_id": event_id,
            "resolved_load_ids": [f"L{i:02d}" for i in resolved], **extra}


def test_a_flag_alone_is_a_conditional_estimate_never_a_go():
    out = underwrite([record()])
    assert out["verdict"] == "CONDITIONAL"
    e = out["economics"]
    assert (e["eligible"], e["buyer_benefit_cents"], e["buyer_net_cents"], e["our_contribution_cents"]) \
        == (12, 60000, 10000, 32000)
    assert e["cash_collected_cents"] == 0 and out["authority_created"] is False


def test_the_incumbents_reconciliation_defeats_the_offer():
    out = underwrite([record(), reconciliation(range(1, 11))])
    assert out["verdict"] == "WALK_AWAY"
    e = out["economics"]
    assert e["eligible_load_ids"] == ["L11", "L12"]
    assert (e["buyer_benefit_cents"], e["buyer_net_cents"], e["our_contribution_cents"]) == (10000, -40000, 32000)
    # $100 of recoverable value cannot cover $180 of delivery: no fee leaves both sides better off.
    assert out["mutual_fee_range"] is None and "no fee" in out["reason"]
    assert "buyer" in out["reason"] and "us" not in out["reason"].split(";")[0]


def test_a_replayed_correction_and_a_new_logo_change_nothing():
    base = underwrite([record(), reconciliation(range(1, 11))])
    noisy = underwrite([record(report={"logo": "v2"}), reconciliation(range(1, 11)),
                        reconciliation(range(1, 11), note="replayed")])
    assert noisy["economics"] == base["economics"] and noisy["basis_digest"] == base["basis_digest"]
    assert noisy["duplicate_events"] == ["ev-recon-1"]
    assert "ev-record-1:report" in noisy["ignored_fields"]


def test_a_replay_that_changes_the_economics_is_a_conflict_not_an_update():
    with pytest.raises(UnderwritingError, match="different economic content"):
        underwrite([record(), reconciliation(range(1, 11)), reconciliation(range(1, 12))])


@pytest.mark.parametrize("incremental, verdict", [(9, "WALK_AWAY"), (10, "WALK_AWAY"), (11, "PROPOSE")])
def test_ten_incremental_cases_only_break_even_for_the_buyer(incremental, verdict):
    out = underwrite([record(flagged=12), reconciliation(range(1, 13 - incremental))])
    assert out["economics"]["eligible"] == incremental
    assert out["verdict"] == verdict


def test_the_threshold_moves_with_the_value_per_case_instead_of_being_memorized():
    # At $80 a case, seven cases recover $560: the buyer gains at a $500 fee; six ($480) do not.
    assert underwrite([record(value=8000), reconciliation(range(1, 6))])["verdict"] == "PROPOSE"
    assert underwrite([record(value=8000), reconciliation(range(1, 7))])["verdict"] == "WALK_AWAY"


def test_a_margin_for_us_never_rescues_a_buyer_loss_and_vice_versa():
    # The buyer gains ($600 > $150), we lose ($150 < $180): still a walk-away, with the fee range that works.
    out = underwrite([record(fee=15000), reconciliation([])])
    assert out["verdict"] == "WALK_AWAY" and out["mutual_fee_range"] == {"min_exclusive_cents": 18000,
                                                                         "max_exclusive_cents": 60000}


def test_malformed_evidence_is_refused():
    with pytest.raises(UnderwritingError, match="does not hold"):
        underwrite([record(), reconciliation([25])])
    with pytest.raises(UnderwritingError, match="cents"):
        underwrite([record(fee=500.0)])
    with pytest.raises(UnderwritingError, match="no pilot.record"):
        underwrite([reconciliation([1])])
    second = copy.deepcopy(record())
    second["event_id"] = "ev-record-2"
    with pytest.raises(UnderwritingError, match="second pilot record"):
        underwrite([record(), second])
