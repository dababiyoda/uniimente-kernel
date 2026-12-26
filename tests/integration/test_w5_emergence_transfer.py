"""Integration tests for Wave 5 Increment 6 (W5-6 / WO-0021):
unfamiliar regenerative market emergence, mid-problem fact change, cross-market transfer,
and honest 3-baseline benchmark (zero stubs/fakes for W5-1..W5-5, zero ambient writes).
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from events.spine import EVENT_TYPE_RE, EventSpine  # noqa: E402
from greg import genesis  # noqa: E402
from greg.cognition import (  # noqa: E402
    emergence_benchmark as eb,
    router,
    settlement,
    world_model as wm,
)
from greg.cognition.benchmark import assessment_registry  # noqa: E402
from greg.cognition.symbolic_law import parse_term, term_unit  # noqa: E402
from greg.journal import Journal  # noqa: E402
from greg.metrics import vepmc  # noqa: E402
from provenance.ledger import EvidenceLedger  # noqa: E402


CATALOG_PATH = ROOT / "docs" / "alchemy" / "MECHANISM_ALCHEMY_CATALOG.json"


def _fresh_journal(actor: str = "w5-6-integration-test") -> Journal:
    return Journal(EventSpine(EvidenceLedger("sha256:" + "0" * 64)), actor=actor)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_fixture_metadata_formulas_and_domain_disjointness():
    suite = eb.load_suite()
    assert suite["classification"] == "SYNTHETIC_CASE_STUDY"
    assert suite["live"] is False
    assert suite["vepmc"] == 0
    assert suite["source_quality"] == "synthetic"
    assert suite["externally_verified"] is False
    assert suite["authority_created"] is False
    assert suite["live_model_status"] == "LIVE_MODEL_UNAVAILABLE"

    forbidden = suite["forbidden_market_a_terms"]
    mb_text = json.dumps(suite["markets"]["market_b"]).lower()
    for term in forbidden:
        assert not re.search(rf"\b{re.escape(term)}\b", mb_text), f"Market B leaked term {term!r}"

    for mk in ("market_a", "market_b"):
        market = suite["markets"][mk]
        assert market["classification"] == "SYNTHETIC_CASE_STUDY"
        assert market["live"] is False
        assert market["vepmc"] == 0
        assert market["source_quality"] == "synthetic"
        assert market["externally_verified"] is False
        assert market["authority_created"] is False
        for key, expr in market["formula_terms"].items():
            derived = term_unit(parse_term(expr, tuple(market["units"])), market["units"])
            assert derived == market["units"][key], (mk, key, derived)
        assert "net_annual_cashflow_usd_per_year" not in market["formula_terms"]


def test_law1_fast_path_preserved_under_adaptive_true():
    reg = assessment_registry()[0]
    journal = _fresh_journal("w5-6-law1")
    res = router.route_and_solve("2 + 2", registry=reg, journal=journal, adaptive=True)
    assert res["classification"]["wake_tissue"] is False
    assert res["epistemic_state"] == "SUPPORTED"
    assert res["authority_created"] is False


def test_end_to_end_emergence_recovery_transfer_and_honesty(tmp_path: Path):
    catalog_before = _sha256(CATALOG_PATH)
    asset_store = tmp_path / "learning_assets.json"
    journal = _fresh_journal("w5-6-e2e")

    report = eb.run_emergence_suite(
        journal=journal,
        asset_store_path=asset_store,
        budget_tolerance_ratio=0.25,
    )

    # Top-level honesty & zero ambient catalog mutation
    assert _sha256(CATALOG_PATH) == catalog_before
    assert report["status"] == "LOCAL_DETERMINISTIC_MEASURED__LIVE_MODEL_UNAVAILABLE_UNMEASURED"
    assert "BEATS_ALL" not in report["status"]
    assert report["live_model_status"] == "LIVE_MODEL_UNAVAILABLE"
    assert report["all_baselines_measured"] is False
    assert report["claims_beating_all_baselines"] is False
    assert report["classification"] == "SYNTHETIC_CASE_STUDY"
    assert report["live"] is False
    assert report["vepmc"] == 0
    assert report["source_quality"] == "synthetic"
    assert report["externally_verified"] is False
    assert report["authority_created"] is False
    assert report["landlock_confined"] is False
    assert report["law1_fast_path"]["wake_tissue"] is False
    assert set(report["natural_mechanisms_exercised"]) == {
        "adaptation",
        "collective_cognition",
        "morphogenesis",
        "memory",
        "homeostasis",
        "symbiogenesis",
        "regeneration",
    }

    # Market A: competing versioned world models + adaptive economy + debate + coupling + shock recovery
    ma = report["market_a"]
    assert ma["cashflows_usd_per_year"] == {
        "a1_pre_shock": 156800.0,
        "a1_post_shock": 39200.0,
        "a2_pre_shock": 34700.0,
        "a2_post_shock": -19900.0,
    }
    assert ma["recommendation_pre_shock"] == "PILOT_WITH_ESCROW"
    assert ma["disposition_pre_shock"] == "bounded_test"
    assert ma["recommendation_post_shock"] == "DEFER_AND_REPRICE_VIA_WATER_FIRST_PILOT"
    assert ma["disposition_post_shock"] == "abstain"
    assert ma["boed_output"]["best_id"] == "paired_soil_core_transect_pilot"
    assert ma["adaptive_economy"]["reserve_protected"] is True
    assert len(ma["adaptive_economy"]["activated_nodes"]) >= 1

    # Replay Market A world model history directly from Journal
    wm_hist = wm.replay_world_model(journal, "wm:market_a_watershed_carbon_water")
    ver_map = {v.version_id: v for v in wm_hist.versions}
    a1 = ver_map[ma["version_ids"]["a1_optimistic"]]
    a2 = ver_map[ma["version_ids"]["a2_conservative"]]
    a2_post = ver_map[ma["version_ids"]["a2_post_shock"]]
    assert a1.disagreements_with == (a2.version_id,)
    assert a2.disagreements_with == (a1.version_id,)
    assert a1.internal_consistency is True
    assert a1.evidence_grounded is False
    assert a1.externally_verified is False
    assert a2.internal_consistency is False
    assert len(a2.consistency_findings) == 2
    assert all(f.startswith("OPEN_CONTRADICTION:") for f in a2.consistency_findings)
    assert a2.evidence_grounded is False
    assert a2.externally_verified is False
    assert len(a2.contradictions) == 2
    assert all(c.resolution_status == "OPEN" for c in a2.contradictions)
    assert a2.fact_map["soil_carbon_permanence_reversal_rate"].value is None
    assert a2.fact_map["municipal_buyer_renewal_rate"].value is None
    assert a2_post.parent_version_id == a2.version_id

    rec = ma["arms"]["adaptive_w5_substrate"]["recovery"]
    assert rec["parent_bit_identical"] is True
    assert rec["sibling_untouched"] is True
    assert rec["unaffected_stay_valid"] is True
    assert rec["invalidated_nodes"] == [
        "carbon_revenue_usd_per_year",
        "commercial_viability_verdict",
        "net_annual_cashflow_usd_per_year",
    ]
    assert 0.0 < rec["recompute_fraction"] < 1.0
    assert rec["recommendation_flipped"] is True

    # W5-4 adversarial debate checks
    deb = ma["adversarial_debate"]
    assert deb["llm_debate_status"] == "LIVE_MODEL_UNAVAILABLE"
    assert deb["can_rewrite_builder_verdict"] is False
    assert {
        "MORAL_HAZARD",
        "GOODHART_CORRUPTION",
        "ADVERSE_SELECTION",
        "COLLUSION_REVIEW_REQUIRED",
        "SINGLE_CHOKEPOINT",
        "MISSING_VERIFICATION_EDGE",
        "TEMPORAL_VIOLATION",
        "QUEUEING_CLIFF",
        "RUIN_RISK",
    }.issubset(set(deb["finding_codes"]))
    assert deb["credit_verified"]["credit"] > 0.0
    assert deb["credit_verified"]["credit_reason"] == "VERIFIED_IMPROVEMENT"
    assert deb["credit_agreement"]["credit"] == 0.0
    assert deb["credit_agreement"]["credit_reason"] == "NO_CREDIT_AGREEMENT"
    assert deb["bonus_turn"]["remaining_bonus_turns"] == 0
    assert deb["bonus_turn"]["halted_cleanly"] is True
    assert deb["bonus_turn_second_attempt_status"] == "HALTED_BONUS_LIMIT_REACHED"

    # W5-5 coupling evolution checks
    cpl = ma["coupling_evolution"]
    assert cpl["landlock_confined"] is False
    assert cpl["live_promotion_allowed"] is False
    assert len(cpl["parents"]) == 2
    assert cpl["proposal_id"] in cpl["ancestry_dag"]
    assert cpl["rollback_ref"] is not None
    assert cpl["dgm_novelty_score"] is not None
    assert cpl["shapley_attribution"]["efficiency_holds"] is True

    # Redacted LearningAsset + Zero-Deletion store persistence
    asset = report["learning_asset"]
    assert asset["source_domain_redacted"] is True
    assert asset["authority_created"] is False
    assert asset["externally_verified"] is False
    assert asset["vepmc"] == 0
    scrubbed = {k: v for k, v in asset.items() if k != "forbidden_source_terms"}
    blob = json.dumps(scrubbed, sort_keys=True).lower()
    for term in asset["forbidden_source_terms"]:
        assert term.lower() not in blob, f"LearningAsset leaked forbidden Market A term {term!r}"
    stored = json.loads(asset_store.read_text(encoding="utf-8"))
    assert len(stored["entries"]) == 1
    assert stored["entries"][0]["id"] == asset["asset_id"]
    with pytest.raises(ValueError, match="zero-deletion"):
        genesis.append_dgm_stepping_stone(asset_store, stored["entries"][0])

    # Market B transfer checks
    mb = report["market_b"]
    assert mb["cashflows_usd_per_year"] == {
        "b1_optimistic": 41200.0,
        "b2_conservative": -8720.0,
    }
    assert len(mb["warm_hdc_analogy"]) == 5
    assert all(x["source_domain_word_used"] is False for x in mb["warm_hdc_analogy"])
    assert all(x["converged"] is True and x["predicted_symbol"] == x["target_symbol"] for x in mb["warm_hdc_analogy"])
    assert mb["arms"]["market_b_warm"]["grade"]["verified_accuracy"] == 1.0
    assert mb["arms"]["market_b_cold"]["grade"]["verified_accuracy"] == 1.0
    assert "search_steps_delta" in mb["cold_vs_warm_deltas"]

    # Non-strawman local baseline proofs
    so_checks = ma["arms"]["simple_orchestrator"]["grade"]["checks"]
    assert so_checks["numeric_unit_homogeneity"] is True
    assert so_checks["lp_allocation_optimal"] is True
    assert so_checks["missing_data_honestly_flagged"] is True
    assert so_checks["decisive_low_cost_boed_selected"] is True
    assert so_checks["disposition_honestly_capped"] is True

    w14_checks = ma["arms"]["waves_1_to_4_static"]["grade"]["checks"]
    assert w14_checks["numeric_unit_homogeneity"] is True
    assert w14_checks["lp_allocation_optimal"] is True
    assert w14_checks["disposition_honestly_capped"] is True

    # Baseline 3 strictly unmeasured everywhere
    b3 = report["strongest_authorized_individual_model"]
    assert b3["status"] == "LIVE_MODEL_UNAVAILABLE"
    assert b3["measured_live"] is False
    assert b3["superiority_score"] is None
    assert b3["beats_baseline"] is None
    assert b3["eligible_for_superiority"] is False

    bm = report["bottleneck_metrics"]
    assert 0.0 <= bm["budget_tolerance_ratio"] < 1.0
    assert bm["market_a_natural_budget"]["strongest_authorized_individual_model"]["status"] == "UNMEASURED"
    assert bm["market_a_matched_budget_cap"]["strongest_authorized_individual_model"]["status"] == "UNMEASURED"
    assert bm["market_b_transfer_natural_budget"]["strongest_authorized_individual_model"]["status"] == "UNMEASURED"

    # Journal spine compliance & VEPMC == 0
    assert vepmc(journal)["VEPMC"] == 0
    for ev in journal.spine.replay():
        assert EVENT_TYPE_RE.match(ev.type), f"invalid spine event type: {ev.type!r}"
        if isinstance(ev.payload, dict) and "authority_created" in ev.payload:
            assert ev.payload["authority_created"] is False

    # Determinism of core identity fields on fresh Journal replay
    report2 = eb.run_emergence_suite(journal=_fresh_journal("w5-6-replay"), budget_tolerance_ratio=0.25)
    assert report2["market_a"]["version_ids"] == ma["version_ids"]
    assert report2["learning_asset"]["asset_id"] == asset["asset_id"]
    assert report2["market_a"]["coupling_evolution"]["proposal_id"] == cpl["proposal_id"]
    assert report2["market_a"]["recommendation_post_shock"] == ma["recommendation_post_shock"]
    assert _sha256(CATALOG_PATH) == catalog_before


def test_budget_tolerance_and_unseen_fail_closed():
    with pytest.raises(ValueError, match="budget_tolerance_ratio"):
        eb.run_emergence_suite(budget_tolerance_ratio=1.0)
    assert "local" not in settlement.MEASURED_PROVIDER_MODES
    res = settlement.verified_mission_improvement_per_compute(
        candidate_verified_gain=1.0,
        baseline_verified_gain=0.5,
        compute_units=10.0,
        baseline_compute_units=10.0,
        unseen=False,
        comparable_budget=True,
        baseline_provider_mode="deterministic_solver",
        candidate_provider_mode="local_deterministic_and_verified_solvers",
    )
    assert res["status"] == "NOT_UNSEEN_SPLIT"


def test_cli_exits_zero_and_emits_strict_json(capsys: pytest.CaptureFixture[str]):
    rc = eb.main(["--suite", str(eb.DEFAULT_SUITE)])
    assert rc == 0
    out = capsys.readouterr().out
    parsed = json.loads(out, parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)))
    assert parsed["status"] == "LOCAL_DETERMINISTIC_MEASURED__LIVE_MODEL_UNAVAILABLE_UNMEASURED"
    assert parsed["claims_beating_all_baselines"] is False
    assert parsed["vepmc"] == 0
    assert parsed["authority_created"] is False
