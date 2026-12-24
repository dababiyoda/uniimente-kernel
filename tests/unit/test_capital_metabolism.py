"""Unit and adversarial tests for WO-0010 capital metabolism and regenerative waterfall."""
from __future__ import annotations

import dataclasses
import hashlib
import json
import os
from collections.abc import Mapping
from decimal import Decimal, Inexact, localcontext

import pytest
import yaml

from capital.metabolism import (
    MetabolicPolicy,
    MetabolicState,
    MetabolismError,
    OrganMetrics,
    SovereignInvariantError,
    _StrictSafeLoader,
    allocate_regenerative,
    archive_and_harvest,
    evaluate_organ,
    load_metabolic_policy,
    load_regenerative_waterfall,
)
from capital.treasury import (
    MAX_EXACT_FLOAT_CENTS_USD,
    POLICY_FILE,
    REGENERATIVE_ACCOUNTS,
    RegenerativeTreasury,
    TreasuryError,
    load_waterfall,
)
from compiler.ucl_compiler import compile_constitution
from events.spine import EventSpine
from greg.journal import Journal
from provenance.ledger import EvidenceLedger, sha256_json

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _make_ledger(tmp_path=None) -> EvidenceLedger:
    constitution = compile_constitution(ROOT)
    if tmp_path is not None:
        return EvidenceLedger(constitution.constitution_hash, path=str(tmp_path / "ledger.jsonl"))
    return EvidenceLedger(constitution.constitution_hash)


def _make_journal(tmp_path=None) -> tuple[Journal, EventSpine, EvidenceLedger]:
    ledger = _make_ledger(tmp_path)
    spine = EventSpine(ledger)
    journal = Journal(spine, actor="test.metabolism")
    return journal, spine, ledger


def _healthy_metrics(**overrides) -> OrganMetrics:
    base = {
        "organ_id": "DALEOBANKS",
        "settled_revenue_usd": Decimal("1500.00"),
        "burn_usd": Decimal("1000.00"),
        "budget_cap_usd": Decimal("2000.00"),
        "runway_months": Decimal("6.5"),
        "current_state": MetabolicState.THRIVING,
        "consecutive_healthy_cycles": 0,
        "consecutive_deficit_cycles": 0,
        "consecutive_redesign_failures": 0,
        "trust_floor_broken": False,
        "open_debts": 0,
        "payment_proven": True,
    }
    base.update(overrides)
    return OrganMetrics(**base)


def _write_policy(tmp_path, data: dict) -> str:
    path = tmp_path / "allocation-policy.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return str(path)


def _base_policy_dict() -> dict:
    with open(POLICY_FILE, "r", encoding="utf-8") as handle:
        return yaml.safe_load(handle)


# ---------------------------------------------------------------------------
# 1. Backward compatibility (11-tier priority_waterfall preserved)
# ---------------------------------------------------------------------------

def test_11_tier_waterfall_preserved_and_coexists_with_7_tier_v2():
    legal = load_waterfall(POLICY_FILE)
    v2 = load_regenerative_waterfall(POLICY_FILE)
    assert len(legal) == 11
    assert legal[0] == "taxes_and_binding_legal_obligations"
    assert legal[5] == "high_return_reinvestment_in_validated_operations"
    assert legal[10] == "family_education_and_long_term_stewardship"
    assert len(v2) == 7

    ledger = _make_ledger()
    treasury = RegenerativeTreasury(ledger)
    alloc = treasury.allocate(600.0, {legal[0]: 300.0, legal[1]: 200.0, legal[10]: 100.0})
    assert alloc == {legal[0]: 300.0, legal[1]: 200.0, legal[10]: 100.0}
    assert treasury.trial_balance() == 0.0


# ---------------------------------------------------------------------------
# 2. Policy loading & fail-closed validation
# ---------------------------------------------------------------------------

def test_policy_v2_partitions_legal_tiers_and_covers_all_regenerative_accounts():
    pol = load_metabolic_policy(POLICY_FILE)
    assert pol.version == "2.0.0"
    assert [t.rank for t in pol.tiers] == [1, 2, 3, 4, 5, 6, 7]

    all_legal: list[int] = []
    for tier in pol.tiers:
        all_legal.extend(tier.maps_to_legal_tiers)
    assert len(all_legal) == 11
    assert set(all_legal) == set(range(1, 12))
    assert {t.regenerative_account for t in pol.tiers} == set(REGENERATIVE_ACCOUNTS)
    assert pol.shared_rd_organs == ("RESEARCH-IN", "RAILSCOUT", "SymbioSoup")
    assert pol.local_model_fallback == ("ollama", "bitnet")
    assert pol.tier_by_name("proven_expansion_and_new_ventures").debt_reduction_legal_tier == 7


@pytest.mark.parametrize("mutator,match", [
    (lambda d: d["regenerative_waterfall_v2"].pop(7), "contiguous integer keys"),
    (lambda d: d["regenerative_waterfall_v2"][4].update({"maps_to_legal_tiers": [6, 1]}), "duplicate legal tier"),
    (lambda d: d["regenerative_waterfall_v2"][4].update({"maps_to_legal_tiers": [12]}), "partition 1..11"),
    (lambda d: d["regenerative_waterfall_v2"][7].update({"regenerative_account": "wider_system_health"}), "REGENERATIVE_ACCOUNTS"),
    (lambda d: d["regenerative_waterfall_v2"][1].update({"fund_bucket": "imaginary_bucket"}), "fund_separation"),
    (lambda d: d["metabolic_homeostasis"].update({"thriving_margin_ratio": "0.95"}), "thriving_margin_ratio"),
    (lambda d: d["metabolic_homeostasis"].update({"reserve_floor_months": "7.0", "reserve_target_months": "6.0"}), "reserve_floor_months"),
    (lambda d: d["metabolic_homeostasis"].update({"recovery_hysteresis_cycles": 0}), "recovery_hysteresis_cycles"),
    (lambda d: d["metabolic_homeostasis"].update({"shared_rd_organs": []}), "must not be empty"),
    (lambda d: d["metabolic_homeostasis"].update({"conserving_burn_ratio": "1.5"}), "conserving_burn_ratio"),
])
def test_malformed_policy_fails_closed(tmp_path, mutator, match):
    data = _base_policy_dict()
    mutator(data)
    bad_path = _write_policy(tmp_path, data)
    with pytest.raises(MetabolismError, match=match):
        load_metabolic_policy(bad_path)


def test_non_mapping_policy_yaml_fails_closed(tmp_path):
    bad = tmp_path / "list.yaml"
    bad.write_text("- not\n- a\n- mapping\n", encoding="utf-8")
    with pytest.raises(MetabolismError, match="mapping"):
        load_metabolic_policy(str(bad))


# ---------------------------------------------------------------------------
# 3. 7-tier regenerative waterfall & exact Decimal conservation
# ---------------------------------------------------------------------------

def test_7_tier_waterfall_full_funding_and_exact_decimal_conservation():
    ledger = _make_ledger()
    obligations = {
        "hard_survival_bills": Decimal("0.10"),
        "legal_tax_and_participant_obligations": Decimal("0.20"),
        "resilience_reserves": Decimal("100.00"),
        "long_horizon_rd_and_shared_organs": Decimal("100.00"),
        "proven_expansion_and_new_ventures": Decimal("50.00"),
        "regenerative_public_good": Decimal("25.00"),
        "founder_distributions": Decimal("25.00"),
    }
    res = allocate_regenerative(
        Decimal("300.30"), obligations, ledger=ledger, payment_proven=True, reserve_months="6",
    )
    assert res.stopped_at is None
    assert res.shortfall_usd == Decimal("0.00")
    assert res.unallocated_usd == Decimal("0.00")
    assert res.held_tiers == {}
    assert sum(res.allocated.values(), Decimal("0.00")) + res.unallocated_usd == Decimal("300.30")
    assert res.allocated["hard_survival_bills"] == Decimal("0.10")
    assert res.allocated["legal_tax_and_participant_obligations"] == Decimal("0.20")
    # Classic float trap (0.1 + 0.2 == 0.30000000000000004) avoided cleanly:
    assert res.allocated["hard_survival_bills"] + res.allocated["legal_tax_and_participant_obligations"] == Decimal("0.30")
    # Exact 3-way split of $100.00 across RESEARCH-IN, RAILSCOUT, SymbioSoup:
    assert res.shared_rd_distribution == {
        "RESEARCH-IN": Decimal("33.33"),
        "RAILSCOUT": Decimal("33.34"),
        "SymbioSoup": Decimal("33.33"),
    }
    assert sum(res.shared_rd_distribution.values(), Decimal("0.00")) == Decimal("100.00")


def test_subcent_surplus_residue_and_float_exponent_weights_conserved():
    res = allocate_regenerative(
        Decimal("100.005"),
        {"long_horizon_rd_and_shared_organs": Decimal("100.00")},
        shared_rd_weights={"RESEARCH-IN": Decimal("1e-24"), "RAILSCOUT": Decimal("1e24"), "SymbioSoup": Decimal(0)},
        reserve_months="6",
    )
    assert res.allocated["long_horizon_rd_and_shared_organs"] == Decimal("100.00")
    assert res.unallocated_usd == Decimal("0.005")
    assert sum(res.allocated.values(), Decimal("0.00")) + res.unallocated_usd == Decimal("100.005")
    assert res.shared_rd_distribution["RAILSCOUT"] == Decimal("100.00")
    assert res.shared_rd_distribution["RESEARCH-IN"] == Decimal("0.00")
    assert res.shared_rd_distribution["SymbioSoup"] == Decimal("0.00")

    tiny = allocate_regenerative(Decimal("0.009"), {"hard_survival_bills": Decimal("0.01")})
    assert tiny.allocated == {}
    assert tiny.unallocated_usd == Decimal("0.009")
    assert tiny.stopped_at == "hard_survival_bills"
    assert tiny.shortfall_usd == Decimal("0.01")


def test_underfunded_tier_stops_and_never_funds_lower_tiers():
    ledger = _make_ledger()
    res = allocate_regenerative(
        Decimal("60.00"),
        {
            "hard_survival_bills": Decimal("100.00"),
            "long_horizon_rd_and_shared_organs": Decimal("50.00"),
            "founder_distributions": Decimal("20.00"),
        },
        ledger=ledger,
    )
    assert res.allocated == {"hard_survival_bills": Decimal("60.00")}
    assert res.unallocated_usd == Decimal("0.00")
    assert res.stopped_at == "hard_survival_bills"
    assert res.shortfall_usd == Decimal("40.00")
    assert res.unfunded_below == ["long_horizon_rd_and_shared_organs", "founder_distributions"]
    stopped = [r.payload for r in ledger.by_type("event") if r.payload.get("type") == "metabolism.waterfall_stopped"]
    assert len(stopped) == 1
    assert stopped[0]["stopped_at"] == "hard_survival_bills"


def test_reserve_floor_breach_funds_protected_1_to_3_and_halts_4_to_7():
    res = allocate_regenerative(
        Decimal("1000.00"),
        {
            "hard_survival_bills": Decimal("100.00"),
            "legal_tax_and_participant_obligations": Decimal("100.00"),
            "resilience_reserves": Decimal("100.00"),
            "long_horizon_rd_and_shared_organs": Decimal("50.00"),
            "proven_expansion_and_new_ventures": Decimal("50.00"),
            "regenerative_public_good": Decimal("50.00"),
            "founder_distributions": Decimal("50.00"),
        },
        reserve_months=Decimal("2.99"),
    )
    assert set(res.allocated.keys()) == {
        "hard_survival_bills",
        "legal_tax_and_participant_obligations",
        "resilience_reserves",
    }
    assert res.unallocated_usd == Decimal("700.00")
    assert res.stopped_at == "long_horizon_rd_and_shared_organs"
    for tier_name in (
        "long_horizon_rd_and_shared_organs",
        "proven_expansion_and_new_ventures",
        "regenerative_public_good",
        "founder_distributions",
    ):
        assert res.held_tiers[tier_name] == "reserve_floor_breached"


def test_trust_floor_broken_holds_tiers_4_to_7_while_paying_protected_tiers():
    res = allocate_regenerative(
        Decimal("500.00"),
        {
            "hard_survival_bills": Decimal("50.00"),
            "legal_tax_and_participant_obligations": Decimal("50.00"),
            "resilience_reserves": Decimal("50.00"),
            "long_horizon_rd_and_shared_organs": Decimal("50.00"),
            "regenerative_public_good": Decimal("25.00"),
            "founder_distributions": Decimal("25.00"),
        },
        trust_floor_broken=True,
    )
    assert sum(res.allocated.values(), Decimal("0.00")) == Decimal("150.00")
    assert res.held_tiers["long_horizon_rd_and_shared_organs"] == "trust_floor_broken"
    assert res.held_tiers["regenerative_public_good"] == "trust_floor_broken"
    assert res.held_tiers["founder_distributions"] == "trust_floor_broken"
    assert res.unallocated_usd == Decimal("350.00")


def test_open_regenerative_debt_blocks_expansion_and_distributions_until_repaid():
    ledger = _make_ledger()
    treasury = RegenerativeTreasury(ledger)
    debt = treasury.record_debt(kind="depleted_capacity", description="burnout debt", severity=0.5)

    reqs = {
        "hard_survival_bills": "100.00",
        "long_horizon_rd_and_shared_organs": "90.00",
        "proven_expansion_and_new_ventures": "100.00",
        "regenerative_public_good": "50.00",
        "founder_distributions": "50.00",
    }
    held_res = treasury.allocate_regenerative("500.00", reqs, reserve_months="6")
    assert held_res.allocated == {
        "hard_survival_bills": Decimal("100.00"),
        "long_horizon_rd_and_shared_organs": Decimal("90.00"),
    }
    assert held_res.stopped_at == "proven_expansion_and_new_ventures"
    assert held_res.held_tiers == {
        "proven_expansion_and_new_ventures": "open_regenerative_debt",
        "regenerative_public_good": "open_regenerative_debt",
        "founder_distributions": "open_regenerative_debt",
    }
    assert treasury.trial_balance() == 0.0

    treasury.repay_debt(debt.debt_id, evidence="capacity restored and buffer audited")
    paid_res = treasury.allocate_regenerative("500.00", reqs, payment_proven=True, reserve_months="6")
    assert paid_res.stopped_at is None
    assert paid_res.allocated["proven_expansion_and_new_ventures"] == Decimal("100.00")
    assert paid_res.allocated["founder_distributions"] == Decimal("50.00")
    assert paid_res.unallocated_usd == Decimal("110.00")
    assert treasury.trial_balance() == 0.0


def test_missing_payment_proof_holds_expansion_and_cascades_downward():
    res = allocate_regenerative(
        Decimal("300.00"),
        {
            "hard_survival_bills": "100.00",
            "proven_expansion_and_new_ventures": "100.00",
            "founder_distributions": "50.00",
        },
        payment_proven=False,
        reserve_months="6",
    )
    assert res.allocated == {"hard_survival_bills": Decimal("100.00")}
    assert res.stopped_at == "proven_expansion_and_new_ventures"
    assert res.held_tiers["proven_expansion_and_new_ventures"] == "payment_proof_missing"
    assert res.held_tiers["founder_distributions"] == "blocked_by_upstream_tier:proven_expansion_and_new_ventures"


@pytest.mark.parametrize("bad_surplus", [
    Decimal("-1.00"),
    Decimal("NaN"),
    Decimal("sNaN"),
    Decimal("Infinity"),
    Decimal("-Infinity"),
    float("nan"),
    float("inf"),
    True,
    False,
    None,
    "1e25",
    " 100.00",
    "abc",
    "9" * 65,
])
def test_invalid_surplus_rejected(bad_surplus):
    with pytest.raises(MetabolismError):
        allocate_regenerative(bad_surplus, {})


@pytest.mark.parametrize("bad_req", [
    Decimal("-0.01"),
    Decimal("10.001"),
    Decimal("1e25"),
    "12.345",
    True,
    float("nan"),
])
def test_invalid_requirement_rejected(bad_req):
    with pytest.raises(MetabolismError):
        allocate_regenerative(Decimal("100.00"), {"hard_survival_bills": bad_req})


def test_max_safe_exponent_boundary_conserves_exact_cents():
    big = Decimal("1e24")
    res = allocate_regenerative(big, {"hard_survival_bills": big})
    assert res.allocated["hard_survival_bills"] == big
    assert res.unallocated_usd == Decimal("0.00")


def test_unknown_tier_and_bad_weights_rejected():
    with pytest.raises(MetabolismError, match="unknown regenerative waterfall tiers"):
        allocate_regenerative(Decimal("100.00"), {"founder_whim": Decimal("10.00")})
    with pytest.raises(MetabolismError, match="not both"):
        allocate_regenerative(Decimal("100.00"), {"hard_survival_bills": "10"}, requirements={"hard_survival_bills": "10"})
    with pytest.raises(MetabolismError, match="unknown shared R&D organs"):
        allocate_regenerative(Decimal("100.00"), {}, shared_rd_weights={"UNKNOWN": 1})
    with pytest.raises(MetabolismError, match="positive"):
        allocate_regenerative(Decimal("100.00"), {}, shared_rd_weights={"RESEARCH-IN": 0, "RAILSCOUT": 0, "SymbioSoup": 0})
    with pytest.raises(MetabolismError, match="store must implement"):
        allocate_regenerative(Decimal("100.00"), {}, ledger=object())


# ---------------------------------------------------------------------------
# 4. Per-organ metabolic state machine, hysteresis & edge cases
# ---------------------------------------------------------------------------

def test_thriving_stays_thriving_with_frontier_and_expansion_allowed():
    d = evaluate_organ(_healthy_metrics())
    assert d.state == MetabolicState.THRIVING
    assert d.model_route == "frontier_allowed"
    assert d.model_tier_cap == "frontier"
    assert d.discretionary_spend_frozen is False
    assert d.allow_expansion is True
    assert d.allow_spawn_child_cell is True
    assert d.spend_cap_usd == Decimal("2000.00")
    assert d.preserve_survival_obligations is True


def test_thriving_to_conserving_and_hysteresis_recovery():
    ledger = _make_ledger()
    down = evaluate_organ(
        _healthy_metrics(settled_revenue_usd=Decimal("900.00"), burn_usd=Decimal("1000.00")),
        ledger=ledger,
    )
    assert down.previous_state == MetabolicState.THRIVING
    assert down.state == MetabolicState.CONSERVING
    assert down.model_route == "local_only"
    assert down.model_tier_cap == "small_local"
    assert down.discretionary_spend_frozen is True
    assert down.allow_expansion is False
    assert down.allow_spawn_child_cell is False
    assert down.spend_cap_usd == Decimal("1000.00")

    # 1 healthy cycle is NOT enough to recover (hysteresis = 2).
    step1 = evaluate_organ(
        _healthy_metrics(current_state=MetabolicState.CONSERVING, consecutive_healthy_cycles=0),
        ledger=ledger,
    )
    assert step1.state == MetabolicState.CONSERVING
    assert step1.next_counters["consecutive_healthy_cycles"] == 1

    # Deficit resets healthy streak.
    reset = evaluate_organ(
        _healthy_metrics(
            current_state=MetabolicState.CONSERVING,
            consecutive_healthy_cycles=1,
            settled_revenue_usd=Decimal("500.00"),
        ),
        ledger=ledger,
    )
    assert reset.state == MetabolicState.CONSERVING
    assert reset.next_counters["consecutive_healthy_cycles"] == 0
    assert reset.next_counters["consecutive_deficit_cycles"] == 1

    # 2 consecutive healthy cycles recover CONSERVING -> THRIVING.
    c1 = evaluate_organ(
        _healthy_metrics(current_state=MetabolicState.CONSERVING, consecutive_healthy_cycles=0),
        ledger=ledger,
    )
    c2 = evaluate_organ(
        _healthy_metrics(
            current_state=c1.state,
            consecutive_healthy_cycles=c1.next_counters["consecutive_healthy_cycles"],
        ),
        ledger=ledger,
    )
    assert c2.state == MetabolicState.THRIVING
    assert c2.next_counters["consecutive_healthy_cycles"] == 0


def test_conserving_to_hibernating_emits_metabolic_deficit_and_one_step_recovery():
    ledger = _make_ledger()
    hib = evaluate_organ(
        _healthy_metrics(
            current_state=MetabolicState.CONSERVING,
            settled_revenue_usd=Decimal("200.00"),
            burn_usd=Decimal("1000.00"),
            consecutive_deficit_cycles=2,
        ),
        ledger=ledger,
    )
    assert hib.state == MetabolicState.HIBERNATING
    assert hib.spend_cap_usd == Decimal("0.00")
    assert hib.telemetry_only is True
    assert hib.requires_redesign is True
    assert hib.model_route == "none_telemetry_only"
    assert "METABOLIC_DEFICIT" in hib.emitted_events

    deficit_events = [r.payload for r in ledger.by_type("event") if r.payload.get("type") == "metabolism.deficit"]
    assert deficit_events and deficit_events[0]["signal"] == "METABOLIC_DEFICIT"

    # HIBERNATING recovers ONE step only -> CONSERVING (never directly to THRIVING).
    h1 = evaluate_organ(
        _healthy_metrics(current_state=MetabolicState.HIBERNATING, consecutive_healthy_cycles=0),
    )
    h2 = evaluate_organ(
        _healthy_metrics(
            current_state=h1.state,
            consecutive_healthy_cycles=h1.next_counters["consecutive_healthy_cycles"],
        ),
    )
    assert h1.state == MetabolicState.HIBERNATING
    assert h2.state == MetabolicState.CONSERVING


def test_hibernating_to_apoptosis_and_no_auto_resurrection():
    ledger = _make_ledger()
    apo = evaluate_organ(
        _healthy_metrics(
            current_state=MetabolicState.HIBERNATING,
            consecutive_redesign_failures=2,
        ),
        ledger=ledger,
    )
    assert apo.state == MetabolicState.APOPTOSIS
    assert apo.spend_cap_usd == Decimal("0.00")
    assert apo.model_route == "stopped"
    assert apo.recommend_archive_and_harvest is True

    # Even stellar revenue/runway cannot resurrect terminal APOPTOSIS.
    revive = evaluate_organ(
        _healthy_metrics(
            current_state=MetabolicState.APOPTOSIS,
            settled_revenue_usd=Decimal("1000000.00"),
            burn_usd=Decimal("10.00"),
            runway_months=Decimal("120.0"),
            consecutive_healthy_cycles=99,
        ),
        ledger=ledger,
    )
    assert revive.state == MetabolicState.APOPTOSIS
    assert revive.spend_cap_usd == Decimal("0.00")
    assert revive.allow_expansion is False
    assert revive.allow_spawn_child_cell is False


def test_zero_burn_negative_revenue_and_zero_cap_breach():
    zero_burn = evaluate_organ(
        _healthy_metrics(burn_usd=Decimal("0.00"), settled_revenue_usd=Decimal("10.00")),
    )
    assert zero_burn.state == MetabolicState.THRIVING

    # Zero-burn with zero revenue cannot promote out of CONSERVING.
    zero_rev = evaluate_organ(
        _healthy_metrics(
            current_state=MetabolicState.CONSERVING,
            burn_usd=Decimal("0.00"),
            settled_revenue_usd=Decimal("0.00"),
            consecutive_healthy_cycles=5,
        ),
    )
    assert zero_rev.state == MetabolicState.CONSERVING

    # Negative net revenue (chargebacks/refunds) causes deficit pressure.
    neg_rev = evaluate_organ(
        _healthy_metrics(
            current_state=MetabolicState.THRIVING,
            settled_revenue_usd=Decimal("-250.00"),
            burn_usd=Decimal("0.00"),
        ),
    )
    assert neg_rev.state == MetabolicState.CONSERVING

    # Burning > 0 against a $0 budget cap triggers CONSERVING with $0 spend cap.
    cap_breach = evaluate_organ(
        _healthy_metrics(
            current_state=MetabolicState.THRIVING,
            budget_cap_usd=Decimal("0.00"),
            burn_usd=Decimal("5.00"),
            settled_revenue_usd=Decimal("500.00"),
        ),
    )
    assert cap_breach.state == MetabolicState.CONSERVING
    assert cap_breach.spend_cap_usd == Decimal("0.00")


# ---------------------------------------------------------------------------
# 5. Terminal APOPTOSIS seal, archive & mechanism harvest manifest
# ---------------------------------------------------------------------------

def test_archive_and_harvest_proposes_without_sealing_and_preserves_negative_evidence(tmp_path):
    ledger = _make_ledger(tmp_path)
    ledger.append("event", {"type": "organ.last_run", "note": "negative result preserved"})

    manifest = archive_and_harvest(
        "OLD-CELL",
        ledger=ledger,
        reason="two failed redesign cycles",
        open_obligations=[{"id": "inv-1", "amount_usd": "42.00"}],
        harvest_mechanisms=[{"name": "fast_cache", "commit": "abc1234"}],
        surviving_mechanisms=[{"name": "fast_cache", "commit": "abc1234"}, {"name": "retry_policy"}],
        negative_results=[{"experiment": "exp-9", "outcome": "refuted"}],
        source_commits=["deadbeef"],
        archived_at="2026-12-24T17:00:00Z",
    )
    # No component ends an organ: without a founder decision this is a proposal and attests nothing.
    assert manifest.final_state == "APOPTOSIS_PROPOSED"
    assert manifest.chain_verified is True
    assert manifest.negative_evidence_preserved is False
    assert manifest.zero_deletion_attested is False
    assert manifest.ledger_seal_hash is None
    assert manifest.ledger_head_before_seal is None
    assert len(manifest.harvest_mechanisms) == 2
    assert manifest.harvest_mechanisms == manifest.surviving_mechanisms
    assert manifest.harvest_mechanisms is not manifest.surviving_mechanisms
    assert manifest.harvest_mechanisms[0] is not manifest.surviving_mechanisms[0]
    assert manifest.negative_results == ({"experiment": "exp-9", "outcome": "refuted"},)

    assert ledger.by_type("seal") == []
    # Prior record was NEVER deleted:
    assert any(r.payload.get("type") == "organ.last_run" for r in ledger.by_type("event"))
    ok, _ = ledger.verify_chain()
    assert ok is True

    # Verify manifest appears on ledger and independently recompute SHA-256 over canonical unsigned body.
    events = [r.payload for r in ledger.by_type("event") if r.payload.get("type") == "metabolism.archive_proposed"]
    assert len(events) == 1
    recorded_body = {
        k: v for k, v in events[0].items()
        if k not in ("type", "manifest_id", "manifest_sha256", "proposed_by")
    }
    expected_sha = hashlib.sha256(
        json.dumps(recorded_body, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    assert events[0]["manifest_sha256"] == expected_sha
    assert manifest.manifest_sha256 == expected_sha


def test_archive_and_harvest_fails_closed_on_tampered_chain(tmp_path):
    ledger = _make_ledger(tmp_path)
    ledger.append("event", {"type": "organ.note", "msg": "original"})
    ledger_path = tmp_path / "ledger.jsonl"
    raw = ledger_path.read_text(encoding="utf-8")
    ledger_path.write_text(raw.replace("original", "tampered"), encoding="utf-8")

    with pytest.raises(MetabolismError, match="chain verification failed"):
        archive_and_harvest("TAMPERED-CELL", ledger=ledger, reason="audit test")


def test_archive_and_harvest_via_treasury_helper(tmp_path):
    ledger = _make_ledger(tmp_path)
    treasury = RegenerativeTreasury(ledger)
    manifest = treasury.archive_and_harvest_organ(
        "RETIRED-CELL",
        reason="sunset",
        harvest_mechanisms=["mech-a"],
        negative_results=["neg-b"],
    )
    assert manifest.chain_verified is True
    assert manifest.ledger_seal_hash is None
    assert manifest.negative_results == ("neg-b",)


# ---------------------------------------------------------------------------
# 6. Single-store dual compatibility: Journal + EventSpine + EvidenceLedger
# ---------------------------------------------------------------------------

def test_journal_and_eventspine_coexist_with_treasury_and_idempotency(tmp_path):
    journal, spine, ledger = _make_journal(tmp_path)
    treasury = RegenerativeTreasury(ledger)

    # Treasury raw event records coexist cleanly with EventSpine._fold().
    treasury.allocate(100.0, {treasury.waterfall[0]: 100.0})
    assert treasury.trial_balance() == 0.0

    # Identical retry on Journal with same evaluated_at is idempotent.
    m = _healthy_metrics(current_state=MetabolicState.CONSERVING, consecutive_deficit_cycles=2, settled_revenue_usd=Decimal("100.00"))
    d1 = evaluate_organ(m, ledger=journal, evaluated_at="2026-12-24T17:00:00Z")
    d2 = evaluate_organ(m, ledger=journal, evaluated_at="2026-12-24T17:00:00Z")
    assert d1.state == d2.state == MetabolicState.HIBERNATING
    assert len(journal.replay("metabolism.state_changed")) == 1
    assert len(journal.replay("metabolism.deficit")) == 1

    # Waterfall allocation and harvest manifest also work through Journal directly.
    alloc = allocate_regenerative(
        Decimal("100.00"),
        {"long_horizon_rd_and_shared_organs": Decimal("100.00")},
        ledger=journal,
        reserve_months="6",
        evaluated_at="2026-12-24T17:01:00Z",
    )
    assert sum(alloc.shared_rd_distribution.values(), Decimal("0.00")) == Decimal("100.00")
    assert len(journal.replay("metabolism.waterfall_allocated")) == 1

    manifest = archive_and_harvest(
        "DALEOBANKS",
        ledger=journal,
        reason="journal seal test",
        negative_results=[{"id": "neg-1"}],
        archived_at="2026-12-24T17:02:00Z",
    )
    assert manifest.chain_verified is True
    assert len(ledger.by_type("seal")) == 0
    assert len(journal.replay("metabolism.archive_proposed")) == 1
    # EventSpine replay still clean & ledger hash chain intact.
    assert len(spine.replay("greg.metabolism.")) == 4
    ok, _ = ledger.verify_chain()
    assert ok is True
    # No sidecar SQLite or second ledger created in tmp_path (only ledger.jsonl + POSIX lock).
    assert sorted(p.name for p in tmp_path.iterdir()) == ["ledger.jsonl", "ledger.jsonl.lock"]


# ---------------------------------------------------------------------------
# 7. Sovereign invariant & Founder STOP
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("flag", ["bypass_gate", "ignore_stop", "override_refusal"])
def test_sovereign_invariant_refused_in_all_entrypoints_with_durable_event(tmp_path, flag):
    journal, _spine, _ledger = _make_journal(tmp_path)

    with pytest.raises(SovereignInvariantError, match=flag):
        evaluate_organ(
            _healthy_metrics(current_state=MetabolicState.HIBERNATING, **{flag: True}),
            ledger=journal,
            evaluated_at=f"2026-12-24T17:10:00Z-{flag}",
        )
    with pytest.raises(SovereignInvariantError, match=flag):
        allocate_regenerative(
            Decimal("100.00"),
            {"hard_survival_bills": Decimal("100.00")},
            ledger=journal,
            evaluated_at=f"2026-12-24T17:11:00Z-{flag}",
            **{flag: True},
        )
    with pytest.raises(SovereignInvariantError, match=flag):
        archive_and_harvest(
            "OLD-CELL",
            ledger=journal,
            reason="override attempt",
            archived_at=f"2026-12-24T17:12:00Z-{flag}",
            **{flag: True},
        )

    refusals = journal.replay("metabolism.refusal")
    assert len(refusals) == 3
    assert all(ev.payload["sovereign_invariant"] == "refused" for ev in refusals)
    assert all(flag in ev.payload["violations"] for ev in refusals)


def test_truthy_non_bool_sovereign_flag_also_refused():
    with pytest.raises(SovereignInvariantError):
        evaluate_organ(_healthy_metrics(bypass_gate="true"))


def test_founder_stop_honored_without_converting_pause_to_apoptosis():
    ledger = _make_ledger()
    dec = evaluate_organ(
        _healthy_metrics(current_state=MetabolicState.THRIVING, founder_stop_active=True),
        ledger=ledger,
    )
    assert dec.state == MetabolicState.THRIVING
    assert dec.spend_cap_usd == Decimal("0.00")
    assert dec.discretionary_spend_frozen is True
    assert dec.allow_expansion is False
    assert dec.allow_spawn_child_cell is False
    assert dec.model_route == "stopped"
    assert dec.model_tier_cap == "none"
    assert "FOUNDER_STOP_HONORED" in dec.emitted_events

    alloc = allocate_regenerative(
        Decimal("500.00"),
        {"hard_survival_bills": Decimal("100.00"), "founder_distributions": Decimal("50.00")},
        ledger=ledger,
        founder_stop_active=True,
    )
    assert alloc.allocated == {}
    assert alloc.unallocated_usd == Decimal("500.00")
    assert alloc.held_tiers == {
        "hard_survival_bills": "founder_stop_active",
        "founder_distributions": "founder_stop_active",
    }

    stop_events = [r.payload for r in ledger.by_type("event") if r.payload.get("type") == "metabolism.stop_honored"]
    assert len(stop_events) == 2


def test_treasury_evaluate_organ_delegates_with_shared_ledger():
    ledger = _make_ledger()
    treasury = RegenerativeTreasury(ledger)
    dec = treasury.evaluate_organ(
        _healthy_metrics(settled_revenue_usd=Decimal("100.00"), burn_usd=Decimal("500.00")),
    )
    assert dec.state == MetabolicState.CONSERVING
    # A new organ starts in CONSERVING, so nothing changed; the cycle itself is on the shared ledger.
    assert any(r.payload.get("type") == "metabolism.evaluated" for r in ledger.by_type("event"))


def test_to_dict_outputs_are_strictly_json_serializable():
    res = allocate_regenerative(Decimal("100.00"), {"long_horizon_rd_and_shared_organs": Decimal("100.00")})
    dec = evaluate_organ(_healthy_metrics())
    json.dumps(res.to_dict(), allow_nan=False)
    json.dumps(dec.to_dict(), allow_nan=False)


# ---------------------------------------------------------------------------
# 8. Consolidated fix-cycle regression tests (Wave 1 Review & Challenger hits)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("bad_amount", [
    MAX_EXACT_FLOAT_CENTS_USD,
    Decimal("100000000000000.01"),
    Decimal("1000000000000000.01"),
    Decimal("9007199254740993.01"),
    Decimal("10000000000000000.01"),
])
def test_treasury_post_to_books_rejects_inexact_float_amounts_atomically(bad_amount):
    ledger = _make_ledger()
    treasury = RegenerativeTreasury(ledger)
    before = len(ledger.by_type("event"))
    with pytest.raises(MetabolismError, match="precision loss|exact float"):
        treasury.allocate_regenerative(
            bad_amount,
            {"hard_survival_bills": bad_amount},
            post_to_books=True,
        )
    assert len(ledger.by_type("event")) == before
    assert treasury._postings == []
    assert treasury._balances == {}


def test_treasury_post_to_books_rejects_mixed_magnitude_and_cumulative_overflow():
    ledger = _make_ledger()
    treasury = RegenerativeTreasury(ledger)
    before = len(ledger.by_type("event"))
    with pytest.raises(MetabolismError):
        treasury.allocate_regenerative(
            Decimal("1e20") + Decimal("0.02"),
            {
                "hard_survival_bills": Decimal("1e20"),
                "legal_tax_and_participant_obligations": Decimal("0.01"),
                "resilience_reserves": Decimal("0.01"),
            },
            post_to_books=True,
        )
    assert len(ledger.by_type("event")) == before
    assert treasury._postings == []

    # Cumulative balance crossing exact float64 cent boundary must also fail closed before emitting.
    treasury.allocate_regenerative(
        Decimal("30000000000000.00"),
        {"hard_survival_bills": Decimal("30000000000000.00")},
        post_to_books=True,
    )
    mid = len(ledger.by_type("event"))
    with pytest.raises(MetabolismError, match="cumulative balance"):
        treasury.allocate_regenerative(
            Decimal("70000000000000.00"),
            {"hard_survival_bills": Decimal("70000000000000.00")},
            post_to_books=True,
        )
    assert len(ledger.by_type("event")) == mid
    assert treasury.trial_balance() == 0.0


def test_treasury_exact_decimal_mirror_keeps_10m_plus_penny_and_1000_pennies_balanced():
    ledger = _make_ledger()
    treasury = RegenerativeTreasury(ledger)
    treasury.allocate_regenerative(
        Decimal("10000000.01"),
        {"hard_survival_bills": Decimal("10000000.00"), "resilience_reserves": Decimal("0.01")},
        post_to_books=True,
    )
    assert treasury.trial_balance() == 0.0
    assert treasury.balance("hard_survival_bills") == 10000000.0
    assert treasury.balance("resilience_reserves") == 0.01
    assert treasury.balance("surplus") == -10000000.01

    ledger2 = _make_ledger()
    treasury2 = RegenerativeTreasury(ledger2)
    for _ in range(1000):
        treasury2.allocate_regenerative(
            Decimal("0.01"),
            {"hard_survival_bills": Decimal("0.01")},
            post_to_books=True,
        )
    assert treasury2.balance("hard_survival_bills") == 10.0
    assert treasury2.balance("surplus") == -10.0
    assert treasury2.trial_balance() == 0.0

    # post_to_books=False continues supporting exact Decimal up to 1e24 with zero postings.
    big = Decimal("1e24")
    res = treasury2.allocate_regenerative(big, {"hard_survival_bills": big}, post_to_books=False)
    assert res.allocated["hard_survival_bills"] == big
    assert res.postings == ()


def test_treasury_journal_post_to_books_is_atomic_and_preserves_sovereign_refusal(tmp_path):
    journal, _spine, _ledger = _make_journal(tmp_path)
    treasury = RegenerativeTreasury(journal)

    with pytest.raises(TreasuryError, match="append"):
        treasury.allocate_regenerative(
            Decimal("100.00"),
            {"hard_survival_bills": Decimal("50.00")},
            post_to_books=True,
        )
    assert len(journal.replay("metabolism.waterfall_allocated")) == 0

    with pytest.raises(SovereignInvariantError, match="bypass_gate"):
        treasury.allocate_regenerative(
            Decimal("100.00"),
            {"hard_survival_bills": Decimal("50.00")},
            post_to_books=True,
            bypass_gate=True,
        )
    assert len(journal.replay("metabolism.refusal")) == 1
    assert len(journal.replay("metabolism.waterfall_allocated")) == 0


@pytest.mark.parametrize("bad_val", [float("nan"), float("inf"), float("-inf")])
def test_treasury_legacy_post_and_allocate_reject_non_finite_without_mutation(bad_val):
    ledger = _make_ledger()
    treasury = RegenerativeTreasury(ledger)
    with pytest.raises(TreasuryError, match="finite"):
        treasury.post(debit="a", credit="b", amount_usd=bad_val, memo="boom")
    assert treasury._postings == []
    assert treasury._balances == {}

    with pytest.raises(TreasuryError, match="finite"):
        treasury.allocate(bad_val, {treasury.waterfall[0]: 10.0})
    assert treasury._postings == []
    assert treasury._balances == {}

    with pytest.raises(TreasuryError, match="finite"):
        treasury.allocate(100.0, {treasury.waterfall[0]: 50.0, treasury.waterfall[1]: bad_val})
    assert treasury._postings == []
    assert treasury._balances == {}


def test_archive_and_harvest_detects_mid_open_disk_tamper_on_ledger_and_journal(tmp_path):
    # Direct already-open EvidenceLedger with <= 1024 resident records.
    d1 = tmp_path / "direct"
    d1.mkdir()
    p1 = d1 / "ledger.jsonl"
    led = EvidenceLedger(compile_constitution(ROOT).constitution_hash, path=str(p1))
    for i in range(3):
        led.append("event", {"type": "test.seed", "i": i})
    orig = p1.read_bytes().splitlines(keepends=True)
    new_line1 = orig[1].replace(b'"i": 0', b'"i": 9')
    assert new_line1 != orig[1]
    p1.write_bytes(orig[0] + new_line1 + b"".join(orig[2:]))
    with pytest.raises(MetabolismError, match="on-disk payload hash mismatch at seq 1"):
        archive_and_harvest("ORG", ledger=led, reason="mid_open_direct")
    assert len(led.by_type("seal")) == 0
    assert not any(r.payload.get("type") == "metabolism.apoptosis_sealed" for r in led.by_type("event"))
    led.close()

    # Already-open Journal(EventSpine(EvidenceLedger)) with tampered seq=1.
    d2 = tmp_path / "journal"
    d2.mkdir()
    journal, _spine, jled = _make_journal(d2)
    for i in range(3):
        jled.append("event", {"type": "test.seed", "i": i})
    p2 = d2 / "ledger.jsonl"
    orig2 = p2.read_bytes().splitlines(keepends=True)
    new_jline1 = orig2[1].replace(b'"i": 0', b'"i": 9')
    assert new_jline1 != orig2[1]
    p2.write_bytes(orig2[0] + new_jline1 + b"".join(orig2[2:]))
    with pytest.raises(MetabolismError, match="on-disk payload hash mismatch at seq 1"):
        archive_and_harvest("ORG", ledger=journal, reason="mid_open_journal")
    assert len(jled.by_type("seal")) == 0
    assert len(journal.replay("metabolism.apoptosis_sealed")) == 0
    jled.close()


def test_archive_and_harvest_bare_sink_attestation_dict_rejection_and_deepcopy():
    class _BareSink:
        def __init__(self):
            self.rows = []

        def append(self, rtype, payload):
            self.rows.append((rtype, payload))

    class _NullSealSink(_BareSink):
        def verify_chain(self):
            return True, "ok"

        def seal(self, *, sealed_by, reason):
            return type("Rec", (), {"hash": None, "payload": {"head": "h"}})()

    m_bare = archive_and_harvest("CELL", ledger=_BareSink(), reason="bare sink")
    assert m_bare.chain_verified is None
    assert m_bare.ledger_seal_hash is None
    assert m_bare.zero_deletion_attested is False
    assert m_bare.negative_evidence_preserved is False

    m_null = archive_and_harvest("CELL", ledger=_NullSealSink(), reason="null seal")
    assert m_null.chain_verified is True
    assert m_null.ledger_seal_hash is None
    assert m_null.zero_deletion_attested is False
    assert m_null.negative_evidence_preserved is False

    # Reject dict/str/bytes for sequence fields.
    led = _make_ledger()
    for field_name in ("open_obligations", "harvest_mechanisms", "surviving_mechanisms", "negative_results", "source_commits"):
        for bad_seq in ({"a": "b"}, "str", b"bytes"):
            with pytest.raises(MetabolismError, match="sequence"):
                archive_and_harvest("CELL", ledger=led, reason="bad seq", **{field_name: bad_seq})

    # Verify tuple immutability, non-aliasing, and deep-copied to_dict().
    m = archive_and_harvest(
        "CELL",
        ledger=led,
        reason="immutability",
        harvest_mechanisms=[{"id": "m1", "nested": {"k": 1}}],
    )
    assert isinstance(m.harvest_mechanisms, tuple)
    assert m.harvest_mechanisms is not m.surviving_mechanisms
    assert m.harvest_mechanisms[0] is not m.surviving_mechanisms[0]
    with pytest.raises(AttributeError):
        m.harvest_mechanisms.append({"id": "EVIL"})
    d = m.to_dict()
    d["harvest_mechanisms"][0]["nested"]["k"] = 999
    assert m.harvest_mechanisms[0]["nested"]["k"] == 1
    assert m.surviving_mechanisms[0]["nested"]["k"] == 1


def test_profitable_organ_near_cap_stays_thriving_and_overrun_never_hibernates():
    # 58x profitable at 85% and 100% of approved budget cap stays THRIVING across 10 cycles.
    for burn in (Decimal("850.00"), Decimal("1000.00")):
        state = MetabolicState.THRIVING
        counters = {"consecutive_healthy_cycles": 0, "consecutive_deficit_cycles": 0, "consecutive_redesign_failures": 0}
        for _ in range(10):
            dec = evaluate_organ(
                OrganMetrics(
                    organ_id="CASH-COW",
                    settled_revenue_usd=Decimal("50000.00"),
                    burn_usd=burn,
                    budget_cap_usd=Decimal("1000.00"),
                    runway_months=Decimal("12.0"),
                    current_state=state,
                    payment_proven=True,
                    **counters,
                )
            )
            assert dec.state == MetabolicState.THRIVING
            assert dec.reason == "thriving_near_budget_cap"
            assert dec.next_counters["consecutive_deficit_cycles"] == 0
            assert dec.allow_expansion is True
            state, counters = dec.state, dec.next_counters

    # Profitable hard budget overrun forces CONSERVING without counting toward HIBERNATING.
    state = MetabolicState.THRIVING
    counters = {"consecutive_healthy_cycles": 0, "consecutive_deficit_cycles": 0, "consecutive_redesign_failures": 0}
    for _ in range(10):
        dec = evaluate_organ(
            OrganMetrics(
                organ_id="OVER-CAP",
                settled_revenue_usd=Decimal("50000.00"),
                burn_usd=Decimal("1200.00"),
                budget_cap_usd=Decimal("1000.00"),
                runway_months=Decimal("12.0"),
                current_state=state,
                payment_proven=True,
                **counters,
            )
        )
        assert dec.state == MetabolicState.CONSERVING
        assert dec.reason == "budget_cap_exceeded"
        assert dec.spend_cap_usd == Decimal("1000.00")
        assert dec.discretionary_spend_frozen is True
        assert dec.allow_expansion is False
        assert dec.recommended_models == ("ollama", "bitnet")
        assert dec.next_counters["consecutive_deficit_cycles"] == 0
        state, counters = dec.state, dec.next_counters


def test_marginal_band_idle_zero_burn_ext_spend_and_hibernating_reset():
    ledger = _make_ledger()
    marginal = evaluate_organ(
        _healthy_metrics(
            settled_revenue_usd=Decimal("1000.00"),
            burn_usd=Decimal("1000.00"),
            external_spend_requested_usd=Decimal("50.00"),
        ),
        ledger=ledger,
    )
    assert marginal.state == MetabolicState.CONSERVING
    assert marginal.reason == "insufficient_margin"
    assert marginal.allow_expansion is False
    assert marginal.external_spend_ceiling_usd == Decimal("0.00")
    assert marginal.external_spend_denied is True
    changed = [r.payload for r in ledger.by_type("event") if r.payload.get("type") == "metabolism.state_changed"]
    assert changed[0]["settled_revenue_usd"] == "1000.00"
    assert changed[0]["burn_usd"] == "1000.00"
    assert changed[0]["runway_months"] == "6.5"

    idle = evaluate_organ(
        _healthy_metrics(
            settled_revenue_usd=Decimal("0.00"),
            burn_usd=Decimal("0.00"),
            external_spend_requested_usd=Decimal("25.00"),
        )
    )
    assert idle.state == MetabolicState.THRIVING
    assert idle.reason == "idle_zero_burn"
    assert idle.allow_expansion is False
    assert idle.allow_spawn_child_cell is False
    assert idle.external_spend_ceiling_usd == Decimal("25.00")
    assert idle.external_spend_denied is False

    # CONSERVING with zero burn keeps budget_cap when there is no deficit pressure.
    conserving_zero_burn = evaluate_organ(
        _healthy_metrics(
            current_state=MetabolicState.CONSERVING,
            burn_usd=Decimal("0.00"),
            settled_revenue_usd=Decimal("100.00"),
            budget_cap_usd=Decimal("1000.00"),
            runway_months=Decimal("4.0"),
        )
    )
    assert conserving_zero_burn.state == MetabolicState.CONSERVING
    assert conserving_zero_burn.spend_cap_usd == Decimal("1000.00")
    assert conserving_zero_burn.discretionary_spend_frozen is True

    # HIBERNATING resets consecutive_deficit_cycles on non-deficit cycle.
    hib_reset = evaluate_organ(
        _healthy_metrics(
            current_state=MetabolicState.HIBERNATING,
            consecutive_deficit_cycles=3,
            consecutive_healthy_cycles=0,
        )
    )
    assert hib_reset.state == MetabolicState.HIBERNATING
    assert hib_reset.next_counters["consecutive_healthy_cycles"] == 1
    assert hib_reset.next_counters["consecutive_deficit_cycles"] == 0


def test_payment_proven_gates_evaluate_organ_and_defaults_fail_closed():
    dec = evaluate_organ(_healthy_metrics(payment_proven=False))
    assert dec.state == MetabolicState.THRIVING
    assert dec.allow_expansion is False
    assert dec.allow_spawn_child_cell is False

    res = allocate_regenerative(
        Decimal("1000.00"),
        {"proven_expansion_and_new_ventures": Decimal("100.00"), "founder_distributions": Decimal("50.00")},
        reserve_months="6",
    )
    assert res.allocated == {}
    assert res.stopped_at == "proven_expansion_and_new_ventures"
    assert res.held_tiers["proven_expansion_and_new_ventures"] == "payment_proof_missing"
    assert res.held_tiers["founder_distributions"] == "blocked_by_upstream_tier:proven_expansion_and_new_ventures"

    ledger = _make_ledger()
    treasury = RegenerativeTreasury(ledger)
    tres = treasury.allocate_regenerative(
        Decimal("1000.00"),
        {"proven_expansion_and_new_ventures": Decimal("100.00")},
        post_to_books=True,
    )
    assert tres.stopped_at == "proven_expansion_and_new_ventures"
    assert tres.held_tiers["proven_expansion_and_new_ventures"] == "payment_proof_missing"
    assert tres.postings == ()

    # Shortfall stop populates held_tiers symmetrically for downstream tiers.
    sf = allocate_regenerative(
        Decimal("50.00"),
        {
            "hard_survival_bills": Decimal("100.00"),
            "long_horizon_rd_and_shared_organs": Decimal("20.00"),
            "proven_expansion_and_new_ventures": Decimal("20.00"),
        },
        reserve_months=Decimal("1.0"),
    )
    assert sf.unfunded_below == ["long_horizon_rd_and_shared_organs", "proven_expansion_and_new_ventures"]
    assert sf.held_tiers["long_horizon_rd_and_shared_organs"] == "reserve_floor_breached"
    assert sf.held_tiers["proven_expansion_and_new_ventures"] == "reserve_floor_breached"


def test_journal_omitted_evaluated_at_preserves_every_distinct_event(tmp_path):
    journal, _spine, _ledger = _make_journal(tmp_path)

    allocate_regenerative(Decimal("100.00"), {"hard_survival_bills": Decimal("100.00")}, ledger=journal)
    allocate_regenerative(Decimal("100.00"), {"hard_survival_bills": Decimal("100.00")}, ledger=journal)
    assert len(journal.replay("metabolism.waterfall_allocated")) == 2

    m = _healthy_metrics(current_state=MetabolicState.CONSERVING, consecutive_deficit_cycles=2, settled_revenue_usd=Decimal("100.00"))
    evaluate_organ(m, ledger=journal)
    # The ledger now holds HIBERNATING, which a claim cannot undo: two healthy cycles earn the way back.
    for _ in range(2):
        back = evaluate_organ(_healthy_metrics(current_state=None), ledger=journal)
    assert back.state == MetabolicState.CONSERVING
    evaluate_organ(m, ledger=journal)
    drops = [e.payload for e in journal.replay("metabolism.state_changed") if e.payload["state"] == "HIBERNATING"]
    assert len(drops) == 2 and drops[0] == drops[1]
    assert len(journal.replay("metabolism.deficit")) == 2

    for _ in range(2):
        with pytest.raises(SovereignInvariantError):
            allocate_regenerative(Decimal("10.00"), {}, ledger=journal, bypass_gate=True)
    assert len(journal.replay("metabolism.refusal")) == 2


def test_decimal_context_isolation_prec2_inexact_and_27_digit_ratios():
    with localcontext() as ctx:
        ctx.prec = 2
        ctx.traps[Inexact] = True

        # 1249.99 < 1000.00 * 1.25 (1250.00) must NOT falsely recover under caller prec=2.
        d = evaluate_organ(
            _healthy_metrics(
                settled_revenue_usd=Decimal("1249.99"),
                burn_usd=Decimal("1000.00"),
                current_state=MetabolicState.CONSERVING,
                consecutive_healthy_cycles=1,
            )
        )
        assert d.state == MetabolicState.CONSERVING

        # Sub-cent quantization must NOT raise decimal.Inexact when caller traps Inexact.
        res = allocate_regenerative(Decimal("100.005"), {"hard_survival_bills": Decimal("100.00")})
        assert res.allocated["hard_survival_bills"] == Decimal("100.00")
        assert res.unallocated_usd == Decimal("0.005")

    # 27-digit exact ratio boundaries (default prec=28 used to round wrong both ways).
    d1 = evaluate_organ(
        _healthy_metrics(
            burn_usd=Decimal("1000000000000000000000000.01"),
            settled_revenue_usd=Decimal("1250000000000000000000000.012"),
            budget_cap_usd=Decimal("2000000000000000000000000.00"),
            current_state=MetabolicState.CONSERVING,
            consecutive_healthy_cycles=1,
        )
    )
    assert d1.state == MetabolicState.CONSERVING

    d2 = evaluate_organ(
        _healthy_metrics(
            burn_usd=Decimal("1000000000000000000000000.03"),
            settled_revenue_usd=Decimal("1250000000000000000000000.0375"),
            budget_cap_usd=Decimal("2000000000000000000000000.00"),
            current_state=MetabolicState.CONSERVING,
            consecutive_healthy_cycles=1,
        )
    )
    assert d2.state == MetabolicState.THRIVING

    d3 = evaluate_organ(
        _healthy_metrics(
            budget_cap_usd=Decimal("2000000000000000000000000.01"),
            burn_usd=Decimal("1700000000000000000000000.008"),
            settled_revenue_usd=Decimal("5000000000000000000000000.00"),
        )
    )
    assert d3.reason == "thriving_healthy"

    d4 = evaluate_organ(
        _healthy_metrics(
            budget_cap_usd=Decimal("2000000000000000000000000.03"),
            burn_usd=Decimal("1700000000000000000000000.0255"),
            settled_revenue_usd=Decimal("5000000000000000000000000.00"),
        )
    )
    assert d4.reason == "thriving_near_budget_cap"


def test_yaml_duplicate_keys_mixed_keys_semantic_invariants_and_renamed_rd(tmp_path):
    with open(POLICY_FILE, encoding="utf-8") as handle:
        base_text = handle.read()

    # Duplicate YAML mapping key & bool/int collision rejected.
    dup_flag = base_text.replace("    protected: true\n", "    protected: true\n    protected: false\n", 1)
    p_dup = tmp_path / "dup.yaml"
    p_dup.write_text(dup_flag, encoding="utf-8")
    with pytest.raises(MetabolismError, match="duplicate YAML"):
        load_metabolic_policy(str(p_dup))

    # Insert a colliding `true:` alongside `1:` inside regenerative_waterfall_v2 (both orders).
    col_text = base_text.replace("  1:\n    name: hard_survival_bills\n", "  true:\n    name: hijack\n  1:\n    name: hard_survival_bills\n", 1)
    p_col = tmp_path / "col.yaml"
    p_col.write_text(col_text, encoding="utf-8")
    with pytest.raises(MetabolismError, match="colliding int/bool"):
        load_metabolic_policy(str(p_col))

    col_text2 = base_text.replace("  2:\n", "  true:\n    name: hijack\n  2:\n", 1)
    p_col2 = tmp_path / "col2.yaml"
    p_col2.write_text(col_text2, encoding="utf-8")
    with pytest.raises(MetabolismError, match="colliding bool/int"):
        load_metabolic_policy(str(p_col2))

    # Mixed-type keys raise MetabolismError (never TypeError).
    bad_rank = _base_policy_dict()
    bad_rank["regenerative_waterfall_v2"]["bad"] = bad_rank["regenerative_waterfall_v2"].pop(7)
    with pytest.raises(MetabolismError, match="contiguous integer keys"):
        load_metabolic_policy(_write_policy(tmp_path, bad_rank))
    with pytest.raises(MetabolismError, match="keys must be strings"):
        allocate_regenerative(Decimal("10.00"), {1: Decimal("1.00"), "x": Decimal("1.00")})
    with pytest.raises(MetabolismError, match="keys must be strings"):
        allocate_regenerative(Decimal("10.00"), {}, shared_rd_weights={1: 1, "x": 1})

    # Semantic invariants enforced on YAML load and handcrafted MetabolicPolicy.
    for mutator in (
        lambda d: d.pop("priority_waterfall"),
        lambda d: d["regenerative_waterfall_v2"][1].update({"protected": False}),
        lambda d: d["regenerative_waterfall_v2"][1].update({"halted_below_reserve_floor": True}),
        lambda d: d["regenerative_waterfall_v2"][7].update({"blocked_by_debt": False}),
        lambda d: d["regenerative_waterfall_v2"][4].update({"shared_organs": ["RESEARCH-IN"]}),
    ):
        data = _base_policy_dict()
        mutator(data)
        with pytest.raises(MetabolismError):
            load_metabolic_policy(_write_policy(tmp_path, data))

    pol = load_metabolic_policy(POLICY_FILE)
    with pytest.raises(MetabolismError):
        MetabolicPolicy(
            version=pol.version,
            tiers=pol.tiers,
            thriving_margin_ratio=pol.thriving_margin_ratio,
            conserving_burn_ratio=pol.conserving_burn_ratio,
            recovery_hysteresis_cycles=pol.recovery_hysteresis_cycles,
            hibernation_kill_window_cycles=pol.hibernation_kill_window_cycles,
            apoptosis_redesign_window_cycles=0,
            reserve_floor_months=pol.reserve_floor_months,
            reserve_target_months=pol.reserve_target_months,
            shared_rd_organs=pol.shared_rd_organs,
            local_model_fallback=pol.local_model_fallback,
            sovereign_invariant=pol.sovereign_invariant,
        )

    # Renaming tier 4 still distributes funds to RESEARCH-IN, RAILSCOUT, SymbioSoup.
    renamed = _base_policy_dict()
    renamed["regenerative_waterfall_v2"][4]["name"] = "renamed_rd_pool"
    renamed_path = _write_policy(tmp_path, renamed)
    r_res = allocate_regenerative(
        Decimal("100.00"),
        {"renamed_rd_pool": Decimal("100.00")},
        policy_path=renamed_path,
        reserve_months="6",
    )
    assert r_res.shared_rd_distribution == {
        "RESEARCH-IN": Decimal("33.33"),
        "RAILSCOUT": Decimal("33.34"),
        "SymbioSoup": Decimal("33.33"),
    }


def test_unicode_digits_subclasses_and_sovereign_prevalidation_order(tmp_path):
    # Non-ASCII Unicode digits rejected.
    for bad_digits in ("١٠٠", "१००", "１００", "٠"):
        with pytest.raises(MetabolismError, match="decimal string"):
            allocate_regenerative(bad_digits, {})

    # Float / Decimal subclasses rejected.
    class _EvilFloat(float):
        def __str__(self):
            return "0.01"

    class _EvilDecimal(Decimal):
        def is_finite(self):
            return True

    with pytest.raises(MetabolismError):
        allocate_regenerative(_EvilFloat(999.99), {})
    with pytest.raises(MetabolismError):
        allocate_regenerative(_EvilDecimal("NaN"), {})

    # Falsy non-bool sovereign flags rejected with MetabolismError.
    class _FalsyObj:
        def __bool__(self):
            return False

    for bad_flag in (0, "", [], _FalsyObj()):
        with pytest.raises(MetabolismError, match="non-bool falsy"):
            allocate_regenerative(Decimal("10.00"), {}, bypass_gate=bad_flag)

    # Truthy sovereign flags log refusal BEFORE input validation fails.
    journal, _spine, _ledger = _make_journal(tmp_path)
    with pytest.raises(SovereignInvariantError):
        evaluate_organ(
            _healthy_metrics(organ_id="", current_state="DEAD", bypass_gate=True),
            ledger=journal,
        )
    with pytest.raises(SovereignInvariantError):
        archive_and_harvest(" ", ledger=journal, reason="", bypass_gate=True)
    refusals = journal.replay("metabolism.refusal")
    assert len(refusals) == 2
    assert all(ev.payload["organ_id"] == "<invalid>" for ev in refusals)


# ---------------------------------------------------------------------------
# 9. Wave 2 -> Cycle #3 surgical hardening regression tests
# ---------------------------------------------------------------------------

def test_treasury_allocate_regenerative_toctou_and_post_to_books_bool_guard():
    class _FlippingMapping(Mapping):
        def __init__(self, first: dict, second: dict):
            self._first = first
            self._second = second
            self.reads = 0

        def _current(self) -> dict:
            return self._first if self.reads == 0 else self._second

        def __getitem__(self, key):
            return self._current()[key]

        def __iter__(self):
            return iter(self._first)

        def __len__(self):
            return len(self._first)

        def get(self, key, default=None):
            val = self._current().get(key, default)
            self.reads += 1
            return val

        def items(self):
            cur = self._current()
            self.reads += 1
            return list(cur.items())

    # (a) Flipping obligations mapping cannot bypass MAX_EXACT_FLOAT_CENTS_USD or invent +$0.99.
    ledger = _make_ledger()
    treasury = RegenerativeTreasury(ledger)
    flip_ob = _FlippingMapping(
        {"hard_survival_bills": Decimal("1.00")},
        {"hard_survival_bills": Decimal("9007199254740993.01")},
    )
    res = treasury.allocate_regenerative(Decimal("9007199254740993.01"), flip_ob, post_to_books=True)
    assert flip_ob.reads == 1
    assert res.allocated == {"hard_survival_bills": Decimal("1.00")}
    assert res.postings[0].amount_usd == 1.0
    assert treasury.balance("hard_survival_bills") == 1.0
    assert treasury._decimal_balances["hard_survival_bills"] == Decimal("1.00")
    assert treasury.trial_balance() == 0.0

    # (b) Flipping obligations that exposes an inexact amount on its single snapshot fails closed.
    ledger2 = _make_ledger()
    treasury2 = RegenerativeTreasury(ledger2)
    bad_first = _FlippingMapping(
        {"hard_survival_bills": Decimal("9007199254740993.01")},
        {"hard_survival_bills": Decimal("1.00")},
    )
    with pytest.raises(MetabolismError, match="precision loss|exact float"):
        treasury2.allocate_regenerative(Decimal("9007199254740993.01"), bad_first, post_to_books=True)
    assert bad_first.reads == 1
    assert treasury2._postings == []
    assert not any(
        r.payload.get("type") in ("metabolism.waterfall_allocated", "treasury.posted")
        for r in ledger2.by_type("event")
    )

    # (c) Flipping shared_rd_weights mapping is also snapshotted strictly once.
    ledger3 = _make_ledger()
    treasury3 = RegenerativeTreasury(ledger3)
    flip_w = _FlippingMapping(
        {"RESEARCH-IN": Decimal(1), "RAILSCOUT": Decimal(0), "SymbioSoup": Decimal(0)},
        {"RESEARCH-IN": Decimal(0), "RAILSCOUT": Decimal(0), "SymbioSoup": Decimal(1)},
    )
    res_w = treasury3.allocate_regenerative(
        Decimal("100.00"),
        {"long_horizon_rd_and_shared_organs": Decimal("100.00")},
        shared_rd_weights=flip_w,
        reserve_months="6",
        post_to_books=True,
    )
    assert flip_w.reads == 1
    assert res_w.shared_rd_distribution == {
        "RESEARCH-IN": Decimal("100.00"),
        "RAILSCOUT": Decimal("0.00"),
        "SymbioSoup": Decimal("0.00"),
    }
    alloc_events = [
        r.payload for r in ledger3.by_type("event")
        if r.payload.get("type") == "metabolism.waterfall_allocated"
    ]
    assert alloc_events[0]["shared_rd_distribution"] == {
        "RESEARCH-IN": "100.00",
        "RAILSCOUT": "0.00",
        "SymbioSoup": "0.00",
    }

    # (d) Non-bool post_to_books raises TreasuryError; sovereign check still wins first.
    for bad_flag in ("yes", 1, 0, None):
        with pytest.raises(TreasuryError, match="post_to_books must be a bool"):
            treasury3.allocate_regenerative(Decimal("10.00"), {}, post_to_books=bad_flag)
    with pytest.raises(SovereignInvariantError, match="bypass_gate"):
        treasury3.allocate_regenerative(Decimal("10.00"), {}, post_to_books="yes", bypass_gate=True)
    assert any(r.payload.get("type") == "metabolism.refusal" for r in ledger3.by_type("event"))


def test_legacy_allocate_decimal_atomicity_and_precision_guards():
    ledger = _make_ledger()
    treasury = RegenerativeTreasury(ledger)
    tier0, tier1 = treasury.waterfall[0], treasury.waterfall[1]

    # Decimal allocate succeeds atomically with JSON-serialized floats in ledger events.
    alloc = treasury.allocate(Decimal("100.00"), {tier0: Decimal("50.00")})
    assert alloc == {tier0: 50.0}
    assert type(alloc[tier0]) is float
    assert treasury.trial_balance() == 0.0
    ev = [r.payload for r in ledger.by_type("event") if r.payload.get("type") == "treasury.allocated"][-1]
    assert ev["surplus_usd"] == 100.0 and type(ev["surplus_usd"]) is float
    assert ev["allocation"] == {tier0: 50.0} and type(ev["allocation"][tier0]) is float
    assert ev["unallocated_usd"] == 50.0 and type(ev["unallocated_usd"]) is float

    # Bad second tier leaves books and ledger completely untouched.
    ledger2 = _make_ledger()
    treasury2 = RegenerativeTreasury(ledger2)
    events_before = len(ledger2.by_type("event"))
    for bad_second in (
        Decimal("10000000000000000.01"),
        Decimal("sNaN"),
        10**18 + 1,
        float("nan"),
    ):
        with pytest.raises(TreasuryError):
            treasury2.allocate(100.0, {tier0: 50.0, tier1: bad_second})
        assert treasury2._postings == []
        assert treasury2._balances == {}
        assert treasury2._decimal_balances == {}
        assert len(ledger2.by_type("event")) == events_before

    # allocate(1e100, {t0: 1.0, t1: 1e100}) refuses to invent $1.00 in float64 books.
    with pytest.raises(TreasuryError, match="precision loss"):
        treasury2.allocate(1e100, {tier0: 1.0, tier1: 1e100})
    assert treasury2._postings == []
    assert treasury2._balances == {}
    assert len(ledger2.by_type("event")) == events_before

    # Non-callable append attribute fails cleanly with TreasuryError.
    class _BadAppend:
        append = 42

    bad_t = RegenerativeTreasury(_BadAppend())
    with pytest.raises(TreasuryError, match="append"):
        bad_t.allocate(10.0, {tier0: 5.0})
    with pytest.raises(TreasuryError, match="append"):
        bad_t.post(debit="a", credit="b", amount_usd=5.0, memo="m")


def test_legacy_post_rejects_inexact_decimal_int_snan_and_subclasses_without_mutation():
    class _EvilFloat(float):
        def __str__(self):
            return "0.01"

    class _EvilDecimal(Decimal):
        def is_finite(self):
            return True

    ledger = _make_ledger()
    treasury = RegenerativeTreasury(ledger)
    events_before = len(ledger.by_type("event"))
    for bad_amount in (
        Decimal("10000000000000000.01"),
        Decimal("9007199254740993.01"),
        10**18 + 1,
        Decimal("sNaN"),
        _EvilFloat(999.99),
        _EvilDecimal("1.00"),
    ):
        with pytest.raises(TreasuryError):
            treasury.post(debit="a", credit="b", amount_usd=bad_amount, memo="bad")
        assert treasury._postings == []
        assert treasury._balances == {}
        assert treasury._decimal_balances == {}
        assert len(ledger.by_type("event")) == events_before


def test_trial_balance_overflow_and_high_precision_imbalance_detection():
    # Two 1e308 postings overflow float64 balances to ±inf, yet exact trial balance is 0.0 (not NaN).
    t1 = RegenerativeTreasury(_make_ledger())
    t1.post(debit="a", credit="b", amount_usd=1e308, memo="m1")
    t1.post(debit="a", credit="b", amount_usd=1e308, memo="m2")
    assert t1.trial_balance() == 0.0

    # 1e100 + 1.00 posting preserves exact Decimal balance and balanced trial_balance.
    t2 = RegenerativeTreasury(_make_ledger())
    t2.post(debit="a", credit="z", amount_usd=1.00, memo="small")
    t2.post(debit="a", credit="b", amount_usd=1e100, memo="huge")
    assert t2._decimal_balances["a"] == Decimal("1" + "0" * 99 + "1.0")
    assert t2.trial_balance() == 0.0

    # Real imbalance of -1.00 masked by prec=64 against 1e100 (and -0.01 against 1e65) is detected.
    t2._decimal_balances["a"] = Decimal("1E+100")
    assert t2.trial_balance() == -1.0

    t3 = RegenerativeTreasury(_make_ledger())
    t3._balances = {"a": 1e65, "b": -1e65, "z": -0.01}
    t3._decimal_balances = {"a": Decimal("1E+65"), "b": Decimal("-1E+65"), "z": Decimal("-0.01")}
    assert t3.trial_balance() == -0.01


@pytest.mark.parametrize("bad_yaml,match", [
    ("1: a\n1.0: b\n", "colliding YAML"),
    ("5: a\n5.0: b\n", "colliding YAML"),
    ("0: a\n-0.0: b\n", "colliding YAML"),
    ("true: a\n1.0: b\n", "colliding YAML"),
    ("false: a\n0.0: b\n", "colliding YAML"),
    ("1: a\n!!float 1: b\n", "colliding YAML"),
    (".nan: a\n.nan: b\n", "NaN YAML"),
    ("a: &a\n  x: 1\nc:\n  <<: *a\n", "merge keys"),
    ("a: &a\n  x: 1\nb: &b\n  x: 2\nc:\n  <<: *a\n  <<: *b\n", "merge keys"),
    ("a: &a\n  x: 1\nb: &b\n  y: 2\nc:\n  <<: [*a, *b]\n", "merge keys"),
])
def test_strict_safe_loader_rejects_numeric_collisions_nan_and_merge_keys(bad_yaml, match):
    with pytest.raises(MetabolismError, match=match):
        yaml.load(bad_yaml, Loader=_StrictSafeLoader)


def test_strict_safe_loader_blocks_tier5_float_key_policy_bypass(tmp_path):
    with open(POLICY_FILE, encoding="utf-8") as handle:
        base_text = handle.read()
    evil = base_text.replace(
        "  6:\n",
        "  5.0:\n"
        "    name: proven_expansion_and_new_ventures\n"
        "    maps_to_legal_tiers: [7, 8, 9]\n"
        "    fund_bucket: acquisition_capital\n"
        "    regenerative_account: productive_capital\n"
        "    protected: false\n"
        "    blocked_by_debt: false\n"
        "    requires_clean_trust_floor: false\n"
        "    requires_payment_proof: false\n"
        "    halted_below_reserve_floor: false\n"
        "    debt_reduction_legal_tier: 7\n"
        "  6:\n",
        1,
    )
    evil_path = tmp_path / "evil_float_tier5.yaml"
    evil_path.write_text(evil, encoding="utf-8")
    with pytest.raises(MetabolismError, match="colliding YAML"):
        load_metabolic_policy(str(evil_path))


def test_archive_and_harvest_detects_hv1_same_length_ts_utc_overwrite_on_open_ledger(tmp_path):
    ch = compile_constitution(ROOT).constitution_hash
    p = tmp_path / "v1ts.jsonl"
    gp = {"kind": "genesis", "constitution_hash": ch}
    gh = sha256_json({"seq": 0, "payload": gp, "prev_hash": "sha256:" + "0" * 64})
    r0 = {
        "seq": 0,
        "ts_utc": "2026-01-01T00:00:00Z",
        "record_type": "genesis",
        "payload": gp,
        "prev_hash": "sha256:" + "0" * 64,
        "hash": gh,
        "corrects": None,
        "hash_version": 1,
    }
    b1 = {"seq": 1, "record_type": "event", "payload": {"type": "test.v1", "k": "v"}, "prev_hash": gh, "corrects": None}
    r1 = {**b1, "ts_utc": "2026-01-01T00:00:01Z", "hash": sha256_json(b1), "hash_version": 1}
    b2 = {"seq": 2, "record_type": "event", "payload": {"type": "test.v2", "k": "w"}, "prev_hash": r1["hash"], "corrects": r1["hash"]}
    r2 = {**b2, "ts_utc": "2026-01-01T00:00:02Z", "hash": sha256_json(b2), "hash_version": 1}
    p.write_text("\n".join(json.dumps(x) for x in (r0, r1, r2)) + "\n", encoding="utf-8")

    led = EvidenceLedger(ch, path=str(p))
    try:
        orig = p.read_bytes().splitlines(keepends=True)
        new1 = orig[1].replace(b"2026-01-01T00:00:01Z", b"1999-01-01T00:00:01Z")
        assert len(new1) == len(orig[1])
        p.write_bytes(orig[0] + new1 + orig[2])

        with pytest.raises(MetabolismError, match="on-disk record differs from open ledger at seq 1"):
            archive_and_harvest("ORG", ledger=led, reason="v1_ts_same_len_flip")
        assert len(led.by_type("seal")) == 0
        assert not any(r.payload.get("type") == "metabolism.apoptosis_sealed" for r in led.by_type("event"))
    finally:
        led.close()


def test_metabolic_policy_rejects_non_decimal_ratios_and_protected_tier_hold_flags():
    bp = load_metabolic_policy(POLICY_FILE)

    class _DecimalSub(Decimal):
        pass

    for field_name, bad_val in (
        ("thriving_margin_ratio", "1.25"),
        ("thriving_margin_ratio", 1.25),
        ("thriving_margin_ratio", _DecimalSub("1.25")),
        ("conserving_burn_ratio", "0.85"),
        ("conserving_burn_ratio", 0.85),
        ("reserve_floor_months", "3.0"),
        ("reserve_target_months", "6.0"),
    ):
        with pytest.raises(MetabolismError, match="must be a Decimal"):
            dataclasses.replace(bp, **{field_name: bad_val})

    for hold_flag in (
        "blocked_by_debt",
        "requires_clean_trust_floor",
        "requires_payment_proof",
        "halted_below_reserve_floor",
    ):
        bad_tier1 = dataclasses.replace(bp.tiers[0], **{hold_flag: True})
        with pytest.raises(MetabolismError, match=hold_flag):
            dataclasses.replace(bp, tiers=(bad_tier1,) + bp.tiers[1:])

    # Marking a higher tier protected=True also forbids hold flags on it.
    bad_tier4_trust = dataclasses.replace(bp.tiers[3], protected=True, halted_below_reserve_floor=False)
    with pytest.raises(MetabolismError, match="requires_clean_trust_floor"):
        dataclasses.replace(bp, tiers=bp.tiers[:3] + (bad_tier4_trust,) + bp.tiers[4:])
    bad_tier4_reserve = dataclasses.replace(
        bp.tiers[3],
        protected=True,
        requires_clean_trust_floor=False,
        halted_below_reserve_floor=True,
    )
    with pytest.raises(MetabolismError, match="halted_below_reserve_floor"):
        dataclasses.replace(bp, tiers=bp.tiers[:3] + (bad_tier4_reserve,) + bp.tiers[4:])

    # Non-int rank or non-str name fails cleanly with MetabolismError.
    with pytest.raises(MetabolismError, match="rank must be an int"):
        dataclasses.replace(bp, tiers=(dataclasses.replace(bp.tiers[0], rank=True),) + bp.tiers[1:])
    with pytest.raises(MetabolismError, match="name must be a non-blank string"):
        dataclasses.replace(bp, tiers=(dataclasses.replace(bp.tiers[0], name=123),) + bp.tiers[1:])


def test_sovereign_refusal_survives_hostile_str_and_archive_none_ledger(tmp_path):
    class _EvilStr:
        def __str__(self):
            raise RuntimeError("boom in __str__")

    journal, _spine, _ledger = _make_journal(tmp_path)
    with pytest.raises(SovereignInvariantError, match="bypass_gate"):
        evaluate_organ(
            _healthy_metrics(organ_id=_EvilStr(), current_state=_EvilStr(), bypass_gate=True),
            ledger=journal,
        )
    refusals = journal.replay("metabolism.refusal")
    assert len(refusals) == 1
    assert refusals[0].payload["organ_id"] == "<unstringifiable:_EvilStr>"
    assert refusals[0].payload["state"] == "<unstringifiable:_EvilStr>"

    with pytest.raises(SovereignInvariantError, match="bypass_gate"):
        archive_and_harvest("ORG", ledger=None, reason="override attempt", bypass_gate=True)
    with pytest.raises(MetabolismError, match="requires a durable ledger"):
        archive_and_harvest("ORG", ledger=None, reason="missing ledger", bypass_gate=False)

