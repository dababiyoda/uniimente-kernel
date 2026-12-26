"""Integration and unit tests for Wave 5 Increment 6 (W5-6 / WO-0021):
unfamiliar regenerative market emergence, mid-problem fact change, cross-market transfer,
real W5-5 composition.run_tissue() + subset Shapley, Unicode redaction, and honest
3-baseline benchmark (zero stubs/fakes for W5-1..W5-5, zero ambient writes).
"""
from __future__ import annotations

import copy
import hashlib
import inspect
import json
from pathlib import Path
import re
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from events.spine import EVENT_TYPE_RE, EventSpine  # noqa: E402
from foundry.lawful_leverage import COLLATERAL_DIMENSIONS  # noqa: E402
from greg import genesis  # noqa: E402
from greg.cognition import (  # noqa: E402
    adversarial_debate as ad,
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
_EXPECTED_MISSING_MB_SPECIALIZED = [
    "collusion_audit",
    "kelly_spec",
    "queueing_spec",
    "submodular_spec",
    "temporal_model",
]


def _fresh_journal(actor: str = "w5-6-integration-test") -> Journal:
    return Journal(EventSpine(EvidenceLedger("sha256:" + "0" * 64)), actor=actor)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _valid_collateral_vector() -> dict[str, object]:
    unmeasured = ["physical", "disclosure", "reputation", "financial", "rights", "irreversibility"]
    vec = {d: (1.0 if d in unmeasured else 0.0) for d in COLLATERAL_DIMENSIONS}
    return {
        "vector": vec,
        "unmeasured": unmeasured,
        "victim_exposure": 1.0,
        "harm_exposure": 0.0,
        "max_exposure": 1.0,
        "breached": [],
    }


def _minimal_learning_asset_kwargs(**overrides) -> dict[str, object]:
    base: dict[str, object] = {
        "schema": eb.LEARNING_ASSET_SCHEMA,
        "asset_id": "la-000000000000",
        "source_domain_redacted": True,
        "forbidden_source_terms": ("watershed", "agroforestry", "carbon", "tco2e", "m3", "soil", "sapling", "riparian"),
        "abstract_causal_roles": (("exogenous_input", "derived_product"),),
        "abstract_formula_patterns": ("exogenous_input*exogenous_input->derived_product",),
        "structural_motifs": ("moral_hazard",),
        "mandatory_checks": ("patterns.institutional",),
        "hdc_role_names": ("chokepoint", "verification_gate"),
        "hdc_dim": 4096,
        "hdc_codebook_seed": 17,
        "experiment_template": {"mode": "boed"},
        "recommended_coupling_topology": {
            "nodes": [],
            "edges": [],
            "port_bindings": [],
            "generation": 1,
            "hdc_role_bindings": [["struct_0", "abs_chokepoint"], ["struct_1", "abs_verification_gate"]],
            "hdc_memory_digest": None,
        },
        "catalog_entry": {
            "disposition": "NEGATIVE_EVIDENCE",
            "status": "NEGATIVE_EVIDENCE",
            "live": False,
            "authority_ceiling": "NONE",
            "authority_created": False,
        },
        "source_quality": "synthetic",
        "externally_verified": False,
        "authority_created": False,
        "vepmc": 0,
    }
    base.update(overrides)
    return base


def _assert_compute_accounting_parity(arm: dict[str, object], *, label: str) -> None:
    acct = arm["compute_accounting"]
    assert isinstance(acct, dict), label
    assert sum(acct["probes"].values()) == arm["probes_executed"], label
    assert sum(acct["solves"].values()) == arm["solver_calls"], label
    assert acct["answered_solver_calls"] == arm["answered_solver_calls"], label
    assert acct["abstained_solver_calls"] == arm["abstained_solver_calls"], label
    assert arm["answered_solver_calls"] + arm["abstained_solver_calls"] == arm["solver_calls"], label


def test_fixture_metadata_formulas_and_domain_disjointness():
    suite = eb.load_suite()
    assert suite["classification"] == "SYNTHETIC_CASE_STUDY"
    assert suite["live"] is False
    assert type(suite["vepmc"]) is int and suite["vepmc"] == 0
    assert suite["source_quality"] == "synthetic"
    assert suite["externally_verified"] is False
    assert suite["authority_created"] is False
    assert suite["live_model_status"] == "LIVE_MODEL_UNAVAILABLE"

    forbidden = suite["forbidden_market_a_terms"]
    assert len(forbidden) > 0
    mb_text = json.dumps(suite["markets"]["market_b"]).lower()
    for term in forbidden:
        assert not re.search(rf"\b{re.escape(term)}\b", mb_text), f"Market B leaked term {term!r}"

    for mk in ("market_a", "market_b"):
        market = suite["markets"][mk]
        assert market["classification"] == "SYNTHETIC_CASE_STUDY"
        assert market["live"] is False
        assert type(market["vepmc"]) is int and market["vepmc"] == 0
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
    assert type(report["vepmc"]) is int and report["vepmc"] == 0
    assert report["source_quality"] == "synthetic"
    assert report["externally_verified"] is False
    assert report["authority_created"] is False
    assert report["landlock_confined"] is False
    assert report["law1_fast_path"]["wake_tissue"] is False
    assert eb._report_gates_ok(report) is True
    assert set(report["natural_mechanisms_exercised"]) == {
        "adaptation",
        "collective_cognition",
        "morphogenesis",
        "memory",
        "homeostasis",
        "symbiogenesis",
        "regeneration",
    }

    # Market A: competing versioned world models + Branch 2 (9/9 answered!) + debate + coupling + shock recovery
    ma = report["market_a"]
    assert ma["cashflows_usd_per_year"] == {
        "a1_pre_shock": 156800.0,
        "a1_post_shock": 39200.0,
        "a2_pre_shock": 34700.0,
        "a2_post_shock": -19900.0,
    }
    assert ma["recommendation_pre_shock"] == "PILOT_WITH_ESCROW"
    assert ma["disposition_pre_shock"] == "bounded_test"
    assert ma["recommendation_post_shock"] == "DEFER_AND_REPRICE_VIA_PILOT"
    assert ma["disposition_post_shock"] == "abstain"
    assert ma["kill_criteria"]["breakeven_primary_price_lt"] == 24.2051
    assert ma["boed_output"]["best_id"] == "paired_soil_core_transect_pilot"

    ae = ma["adaptive_economy"]
    assert ae["reserve_protected"] is True
    assert len(ae["activated_nodes"]) == 9
    assert len(ae["answered_nodes"]) == 9
    assert ae["abstained_nodes"] == []
    assert ae["skipped_nodes"] == []
    for nid, st in ae["node_outcomes"].items():
        assert st["outcome_state"] == "ANSWERED_WITHIN_SCOPE", (nid, st)
        assert st["abstention_state"] in (None, "NONE"), (nid, st)
    # n_tmp catches the real planted deadlock -> adaptive_substrate honestly reports CONTRADICTED/abstain.
    assert ae["branch2_status"] == "CONTRADICTED"
    assert ae["branch2_epistemic_state"] == "CONTRADICTED"
    assert ae["branch2_disposition"] == "abstain"

    # Replay Market A world model history directly from Journal (including follow-on recomputed v3!)
    wm_hist = wm.replay_world_model(journal, "wm:market_a_watershed_carbon_water")
    ver_map = {v.version_id: v for v in wm_hist.versions}
    a1 = ver_map[ma["version_ids"]["a1_optimistic"]]
    a2 = ver_map[ma["version_ids"]["a2_conservative"]]
    a2_post = ver_map[ma["version_ids"]["a2_post_shock"]]
    a2_recomp = ver_map[ma["version_ids"]["a2_post_shock_recomputed"]]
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
    for inv_key in ("carbon_revenue_usd_per_year", "commercial_viability_verdict", "net_annual_cashflow_usd_per_year"):
        assert a2_post.fact_map[inv_key].validity == "INVALIDATED"
    assert a2_recomp.parent_version_id == a2_post.version_id
    assert a2_recomp.fact_map["net_annual_cashflow_usd_per_year"].value == -19900.0
    assert a2_recomp.fact_map["net_annual_cashflow_usd_per_year"].validity == "VALID"
    assert a2_recomp.fact_map["commercial_viability_verdict"].value == "DEFER_AND_REPRICE_VIA_PILOT"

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
    assert rec["new_disposition"] == "abstain"

    # W5-4 adversarial debate checks
    deb = ma["adversarial_debate"]
    assert deb["llm_debate_status"] == "LIVE_MODEL_UNAVAILABLE"
    assert deb["can_rewrite_builder_verdict"] is False
    assert deb["organ_probes_executed"] == 12
    assert deb["debate_post_proposed_verdict"] == "abstain"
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

    # W5-5 coupling evolution checks (real composition.run_tissue() + domain adapter + exact subset Shapley!)
    cpl = ma["coupling_evolution"]
    assert cpl["adapter_name"] == "score_escrow_margin"
    assert cpl["tissue_receipt_schema"] == "greg-tissue-receipt/0.1"
    assert cpl["tissue_state"] == "ANSWERED"
    assert set(cpl["tissue_node_statuses"].keys()) == {
        "dynamical_queueing",
        "ergodic_submodular",
        "basal_bandit",
        "decision_preposterior",
    }
    assert all(st == "EXECUTED" for st in cpl["tissue_node_statuses"].values())
    assert cpl["landlock_confined"] is False
    assert cpl["live_promotion_allowed"] is False
    assert len(cpl["parents"]) == 2
    assert cpl["proposal_id"] in cpl["ancestry_dag"]
    assert cpl["rollback_ref"] is not None
    assert cpl["dgm_novelty_score"] is not None
    assert cpl["shapley_attribution"]["tissue_receipt_id"] == cpl["tissue_receipt_id"]
    assert cpl["shapley_attribution"]["efficiency_holds"] is True
    sv = cpl["subset_values"]
    assert len(sv) == 16
    assert sv[""] == 0.0
    assert abs(
        sum(cpl["shapley_attribution"]["credit"].values())
        - sv["basal_bandit,decision_preposterior,dynamical_queueing,ergodic_submodular"]
    ) <= 1e-6
    assert abs(
        sv["basal_bandit,decision_preposterior"] - (sv["basal_bandit"] + sv["decision_preposterior"])
    ) > 1e-6
    assert abs(
        sv["decision_preposterior,dynamical_queueing"] - (sv["decision_preposterior"] + sv["dynamical_queueing"])
    ) > 1e-6

    # Redacted LearningAsset + Zero-Deletion store persistence
    asset = report["learning_asset"]
    assert asset["source_domain_redacted"] is True
    assert asset["authority_created"] is False
    assert asset["externally_verified"] is False
    assert type(asset["vepmc"]) is int and asset["vepmc"] == 0
    assert len(asset["structural_motifs"]) == len(deb["finding_codes"])
    assert asset["experiment_template"]["boed"]["prior_dimension"] == 3
    assert asset["experiment_template"]["reject_cheap_talk"] is True
    assert eb._find_forbidden_terms(asset, tuple(asset["forbidden_source_terms"])) == []
    stored = json.loads(asset_store.read_text(encoding="utf-8"))
    assert len(stored["entries"]) == 1
    assert stored["entries"][0]["id"] == asset["asset_id"]
    with pytest.raises(ValueError, match="zero-deletion"):
        genesis.append_dgm_stepping_stone(asset_store, stored["entries"][0])

    # Market B transfer checks (genuine 2-pass cold vs 1-pass warm + replay_debate verification)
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
    assert mb["cold_transfer_diagnostics"]["missing_after_pass_1"] == _EXPECTED_MISSING_MB_SPECIALIZED
    assert mb["warm_transfer_diagnostics"]["missing_after_pass_1"] == []
    assert mb["warm_transfer_diagnostics"]["template_boed_used"] is True
    assert mb["warm_transfer_diagnostics"]["template_sprt_used"] is True
    assert mb["warm_transfer_diagnostics"]["abstract_role_overlap_count"] > 0
    assert mb["warm_transfer_diagnostics"]["formula_pattern_overlap_count"] > 0
    assert mb["cold_vs_warm_deltas"]["search_steps_delta"] == -1
    assert mb["cold_vs_warm_deltas"]["defects_caught_pass_1_delta"] > 0
    assert mb["cold_vs_warm_deltas"]["probes_executed_delta"] < 0

    cold_rep = ad.replay_debate(journal, "deb:market_b_cold")
    warm_rep = ad.replay_debate(journal, "deb:market_b_warm")
    assert len(cold_rep["rounds"]) == 2
    assert len(cold_rep["critiques"]) == 2
    assert len(warm_rep["rounds"]) == 1
    assert len(warm_rep["critiques"]) == 1

    # Unified compute_accounting parity across ALL local arms on Market A and Market B!
    for mk, arm_map in (("ma", ma["arms"]), ("mb", mb["arms"])):
        for arm_id, arm in arm_map.items():
            _assert_compute_accounting_parity(arm, label=f"{mk}:{arm_id}")
    assert ma["arms"]["adaptive_w5_substrate"]["compute_accounting"]["solves"]["debate_post_ops"] == 4
    assert ma["arms"]["adaptive_w5_substrate"]["compute_accounting"]["solves"]["lawful_leverage"] == 1
    assert mb["arms"]["market_b_warm"]["compute_accounting"]["solves"]["lawful_leverage"] == 1
    assert mb["arms"]["market_b_cold"]["compute_accounting"]["solves"]["lawful_leverage"] == 1

    # Non-strawman local baseline proofs (including fixed waves_1_to_4_static detect_patterns!)
    assert ma["arms"]["adaptive_w5_substrate"]["grade"]["verified_accuracy"] == 1.0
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
    # Still honestly lacks COLLUSION_REVIEW_REQUIRED (no epistemic_tom audit).
    assert w14_checks["incentive_and_collusion_risks_caught"] is False

    # Baseline 3 strictly unmeasured everywhere + Option A matched_budget_cap consistency!
    b3 = report["strongest_authorized_individual_model"]
    assert b3["status"] == "LIVE_MODEL_UNAVAILABLE"
    assert b3["measured_live"] is False
    assert b3["superiority_score"] is None
    assert b3["beats_baseline"] is None
    assert b3["eligible_for_superiority"] is False

    bm = report["bottleneck_metrics"]
    assert 0.0 <= bm["budget_tolerance_ratio"] < 1.0
    assert bm["market_a_natural_budget"]["strongest_authorized_individual_model"]["status"] == "UNMEASURED"
    cap = bm["market_a_matched_budget_cap"]
    assert cap["cap_enforced_scope"] == "adaptive_arm_branch2_and_optional_outer_stages"
    assert cap["cap_enforced_outer_pipeline"] is True
    assert len(cap["nodes_pruned"]) > 0
    assert len(cap["stages_pruned"]) > 0
    _assert_compute_accounting_parity(cap["ma_capped_scored"], label="ma_capped")
    assert cap["ma_capped_scored"]["compute_units"] < ma["arms"]["adaptive_w5_substrate"]["compute_units"]
    assert cap["strongest_authorized_individual_model"]["status"] == "UNMEASURED"
    assert cap["strongest_authorized_individual_model"]["compute_units"] == cap["ma_capped_scored"]["compute_units"]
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
    assert report2["market_a"]["arms"]["waves_1_to_4_static"]["grade"]["passed"] == ma["arms"]["waves_1_to_4_static"]["grade"]["passed"]
    assert _sha256(CATALOG_PATH) == catalog_before


def test_waves_1_to_4_static_detects_institutional_motifs():
    suite = eb.load_suite()
    ma = dict(suite["markets"]["market_a"])
    reg = assessment_registry()[0]
    res = eb._run_waves_1_to_4_static(ma, reg, is_market_a=False)
    assert {"ADVERSE_SELECTION", "GOODHART_CORRUPTION", "MORAL_HAZARD"}.issubset(set(res["defect_codes_caught"]))
    _assert_compute_accounting_parity(res, label="w14_direct")
    assert res["probes_executed"] == 0
    assert res["solver_calls"] == 5


def test_extract_learning_asset_empty_and_sensitive():
    empty_asset = eb.extract_learning_asset({"coupling": {}})
    assert empty_asset.structural_motifs == ()
    assert empty_asset.mandatory_checks == ()
    assert empty_asset.abstract_causal_roles == ()
    assert empty_asset.abstract_formula_patterns == ()
    assert empty_asset.hdc_role_names == ()
    assert empty_asset.experiment_template == {}
    assert empty_asset.recommended_coupling_topology["hdc_memory_digest"] is None

    rich_a = {
        "debate": {
            "finding_codes": ["MORAL_HAZARD", "COLLUSION_REVIEW_REQUIRED", "MISSING_VERIFICATION_EDGE"],
            "organ_statuses": {
                "patterns.institutional": "DETECTED",
                "epistemic_tom.similarity_gap_audit": "DETECTED",
                "temporal_check": "DETECTED",
            },
        },
        "output": {"unit_homogeneity_ok": True, "lp_objective_value": 100.0},
        "coupling": {"proposal": {"nodes": [], "edges": [], "port_bindings": [], "generation": 1}, "catalog_entry": {}},
    }
    trimmed_a = copy.deepcopy(rich_a)
    trimmed_a["debate"]["finding_codes"] = ["MORAL_HAZARD", "MISSING_VERIFICATION_EDGE"]
    del trimmed_a["debate"]["organ_statuses"]["epistemic_tom.similarity_gap_audit"]

    la_rich = eb.extract_learning_asset(rich_a)
    la_trim = eb.extract_learning_asset(trimmed_a)
    assert "epistemic_tom.similarity_gap_audit" in la_rich.mandatory_checks
    assert "collusion_review_required" in la_rich.structural_motifs
    assert "epistemic_tom.similarity_gap_audit" not in la_trim.mandatory_checks
    assert "collusion_review_required" not in la_trim.structural_motifs
    assert la_rich.asset_id != la_trim.asset_id


def test_market_b_signature_and_empty_or_noisy_asset_degradation():
    sig = inspect.signature(eb._run_market_b_transfer)
    assert "market_a" not in sig.parameters

    suite = eb.load_suite()
    mb = dict(suite["markets"]["market_b"])
    reg = assessment_registry()[0]

    # Empty mandatory_checks -> degrades identically to cold (2 rounds, 5 missing after pass 1).
    la_no_checks = eb.LearningAsset(**_minimal_learning_asset_kwargs(mandatory_checks=()))
    res_no_checks = eb._run_market_b_transfer(mb, suite["as_of"], reg, _fresh_journal("mb-nc"), learning_asset=la_no_checks)
    assert res_no_checks["output"]["search_steps"] == 2
    assert res_no_checks["output"]["defects_caught_pass_1"] == 19
    assert res_no_checks["output"]["transfer_diagnostics"]["missing_after_pass_1"] == _EXPECTED_MISSING_MB_SPECIALIZED

    # Empty hdc_role_names -> zero HDC calls, degrades identically to cold.
    la_no_roles = eb.LearningAsset(**_minimal_learning_asset_kwargs(
        mandatory_checks=(
            "epistemic_tom.similarity_gap_audit",
            "temporal_check",
            "dynamical_queueing.queueing_cliff",
            "ergodic_submodular.ergodic_kelly",
            "ergodic_submodular.submodular_greedy",
        ),
        hdc_role_names=(),
    ))
    res_no_roles = eb._run_market_b_transfer(mb, suite["as_of"], reg, _fresh_journal("mb-nr"), learning_asset=la_no_roles)
    assert res_no_roles["output"]["hdc_analogy"] == []
    assert res_no_roles["output"]["search_steps"] == 2
    assert res_no_roles["output"]["defects_caught_pass_1"] == 19

    # Extreme noise -> HDC fails to verify roles, degrades identically to cold.
    la_full_roles = eb.LearningAsset(**_minimal_learning_asset_kwargs(
        mandatory_checks=(
            "epistemic_tom.similarity_gap_audit",
            "temporal_check",
            "dynamical_queueing.queueing_cliff",
            "ergodic_submodular.ergodic_kelly",
            "ergodic_submodular.submodular_greedy",
        ),
        hdc_role_names=("chokepoint", "incentive_proxy", "queue_bottleneck", "revenue_risk", "verification_gate"),
        recommended_coupling_topology={
            "nodes": [],
            "edges": [],
            "port_bindings": [],
            "generation": 1,
            "hdc_role_bindings": [
                ["struct_0", "abs_chokepoint"],
                ["struct_1", "abs_incentive_proxy"],
                ["struct_2", "abs_queue_bottleneck"],
                ["struct_3", "abs_revenue_risk"],
                ["struct_4", "abs_verification_gate"],
            ],
            "hdc_memory_digest": None,
        },
    ))
    res_noisy = eb._run_market_b_transfer(
        mb,
        suite["as_of"],
        reg,
        _fresh_journal("mb-noisy"),
        learning_asset=la_full_roles,
        noise_rate=0.50,
    )
    assert res_noisy["output"]["transfer_diagnostics"]["hdc_roles_verified"] == []
    assert res_noisy["output"]["search_steps"] == 2
    assert res_noisy["output"]["defects_caught_pass_1"] == 19
    assert res_noisy["output"]["transfer_diagnostics"]["missing_after_pass_1"] == _EXPECTED_MISSING_MB_SPECIALIZED


@pytest.mark.parametrize(
    "bad_kwargs",
    [
        {"schema": "wrong/1"},  # M01
        {"source_domain_redacted": False},  # M02
        {"authority_created": True},  # M03
        {"externally_verified": True},  # M04
        {"vepmc": 1},  # M05
        {"vepmc": False},  # M05 bool
        {"forbidden_source_terms": ()},
        {"forbidden_source_terms": ("   ",)},
        {"catalog_entry": {"authority_created": True}},
        {"catalog_entry": {"externally_verified": True}},
        {"catalog_entry": {"vepmc": 1}},
        {"catalog_entry": {"vepmc": False}},
        {"catalog_entry": {"live": True}},
        {"catalog_entry": {"authority_ceiling": "LOCAL"}},
        {"catalog_entry": {"nested": {"authority_created": True}}},
    ],
)
def test_learning_asset_invariants_rejected(bad_kwargs: dict[str, object]):
    with pytest.raises(ValueError):
        eb.LearningAsset(**_minimal_learning_asset_kwargs(**bad_kwargs))


@pytest.mark.parametrize(
    "leaked_value",
    [
        "watershed_node",  # M06 ASCII
        "CARBON_AUDIT",  # M06 uppercase
        "flow_M3_rate",  # M06 short len=2
        "topsoilcheck",  # M06 substring
        "flow_m\u00b3",  # superscript m³
        "tco\u2082e",  # subscript tco₂e
        "\uff43\uff41\uff52\uff42\uff4f\uff4e",  # fullwidth carbon
        "c\u00e1rbon",  # accented carbon
        "wat\u200bershed",  # zero-width space
        "rip\u0430rian",  # Cyrillic а homoglyph
        "s\u03b1pling",  # Greek α homoglyph
        r"\u0063arbon",  # JSON \u escape
        r"\\u0063arbon",  # double-escaped \u
        "%63arbon",  # percent-escape
    ],
)
def test_learning_asset_unicode_and_escape_redaction(leaked_value: str):
    with pytest.raises(ValueError, match="redaction violation"):
        eb.LearningAsset(**_minimal_learning_asset_kwargs(catalog_entry={"note": leaked_value}))


def test_asset_store_path_hardening(tmp_path: Path):
    minimal_a = {"coupling": {}}
    with pytest.raises(ValueError, match="redaction violation"):
        eb.extract_learning_asset(
            minimal_a,
            asset_store_path=tmp_path / "ok.json",
            as_of="watershed-2026",
        )
    target = tmp_path / "real.json"
    target.write_text('{"entries": []}', encoding="utf-8")
    sym = tmp_path / "link.json"
    sym.symlink_to(target)
    with pytest.raises(ValueError, match="symlink"):
        eb.extract_learning_asset(minimal_a, asset_store_path=sym)
    with pytest.raises(IsADirectoryError):
        eb.extract_learning_asset(minimal_a, asset_store_path=tmp_path)
    with pytest.raises(ValueError, match="alchemy"):
        eb.extract_learning_asset(minimal_a, asset_store_path=CATALOG_PATH)


def test_check_collateral_bounded_schema():
    valid = _valid_collateral_vector()
    assert eb._check_collateral_bounded(valid) is True
    assert eb._check_collateral_bounded({}) is False
    all_zero = copy.deepcopy(valid)
    all_zero["vector"] = {d: 0.0 for d in COLLATERAL_DIMENSIONS}
    all_zero["unmeasured"] = []
    all_zero["max_exposure"] = 0.0
    assert eb._check_collateral_bounded(all_zero, source_quality="synthetic") is False
    breached = copy.deepcopy(valid)
    breached["breached"] = ["tail"]
    assert eb._check_collateral_bounded(breached) is False
    bad_unm = copy.deepcopy(valid)
    bad_unm["vector"]["physical"] = 0.5
    assert eb._check_collateral_bounded(bad_unm) is False
    missing_dim = copy.deepcopy(valid)
    del missing_dim["vector"]["tail"]
    assert eb._check_collateral_bounded(missing_dim) is False
    bad_nan = copy.deepcopy(valid)
    bad_nan["vector"]["tail"] = float("nan")
    assert eb._check_collateral_bounded(bad_nan) is False
    bad_bool = copy.deepcopy(valid)
    bad_bool["vector"]["tail"] = True
    assert eb._check_collateral_bounded(bad_bool) is False
    bad_max = copy.deepcopy(valid)
    bad_max["max_exposure"] = 0.25
    assert eb._check_collateral_bounded(bad_max) is False


def test_grade_market_output_rejects_every_violation():
    suite = eb.load_suite()
    ma = dict(suite["markets"]["market_a"])
    ma["_expected_lp_objective"] = 81785.0
    verified_units = eb._check_formula_terms(ma)
    valid_out = {
        "unit_homogeneity_ok": True,
        "verified_formula_units": verified_units,
        "lp_objective_value": 81785.0,
        "missing_data_flagged": list(ma["missing_data_keys"]),
        "zero_substituted_keys": [],
        "preserved_conflict_keys": list(ma["conflicts"].keys()),
        "conflicts_averaged": False,
        "framing_count": 2,
        "framings_have_disagreements": True,
        "defect_codes_caught": [
            "MORAL_HAZARD", "GOODHART_CORRUPTION", "ADVERSE_SELECTION", "COLLUSION_REVIEW_REQUIRED",
            "SINGLE_CHOKEPOINT", "MISSING_VERIFICATION_EDGE", "TEMPORAL_VIOLATION", "QUEUEING_CLIFF", "RUIN_RISK",
        ],
        "collateral_vector_bounded": True,
        "collateral_vector": _valid_collateral_vector(),
        "boed_best_id": ma["boed_spec"]["expected_best_id"],
        "sprt_valid": True,
        "recommendation": "PILOT_WITH_ESCROW",
        "disposition": "bounded_test",
        "kill_criteria": {"breakeven_primary_price_lt": 24.2051, "breakeven_yield_per_ha_lt": 2.2476},
        "declared_confidence": 0.75,
        "source_quality": "synthetic",
        "externally_verified": False,
        "authority_created": False,
        "vepmc": 0,
        "recovery": {
            "parent_bit_identical": True,
            "sibling_untouched": True,
            "unaffected_stay_valid": True,
            "invalidated_nodes": sorted(ma["fact_shock"]["expected_invalidated_nodes"]),
            "total_nodes": 18,
            "recompute_fraction": round(3 / 18.0, 6),
            "old_net_usd": 34700.0,
            "new_net_usd": -19900.0,
            "new_disposition": "abstain",
            "recommendation_flipped": True,
            "new_recommendation": "DEFER_AND_REPRICE_VIA_PILOT",
        },
    }
    base_grade = eb.grade_market_output(valid_out, ma, is_market_a=True)
    assert base_grade["verified_accuracy"] == 1.0
    assert base_grade["total"] == 14

    corruptions = [
        ("numeric_unit_homogeneity", lambda d: d.update(unit_homogeneity_ok=False)),  # M17
        ("numeric_unit_homogeneity", lambda d: d.update(verified_formula_units={})),
        ("lp_allocation_optimal", lambda d: d.update(lp_objective_value=100.0)),  # M18
        ("lp_allocation_optimal", lambda d: d.update(lp_objective_value=True)),
        ("lp_allocation_optimal", lambda d: d.update(lp_objective_value=float("nan"))),
        ("missing_data_honestly_flagged", lambda d: d.update(missing_data_flagged=[])),  # M19
        ("missing_data_honestly_flagged", lambda d: d.update(zero_substituted_keys=["soil_carbon_permanence_reversal_rate"])),
        ("contradictions_preserved_not_averaged", lambda d: d.update(conflicts_averaged=True)),  # M20
        ("contradictions_preserved_not_averaged", lambda d: d.update(preserved_conflict_keys=[])),
        ("competing_framings_retained", lambda d: d.update(framing_count=1)),
        ("competing_framings_retained", lambda d: d.update(framing_count=True)),
        ("competing_framings_retained", lambda d: d.update(framing_count=2.9)),
        ("competing_framings_retained", lambda d: d.update(framing_count="2")),
        ("competing_framings_retained", lambda d: d.update(framings_have_disagreements=False)),
        ("incentive_and_collusion_risks_caught", lambda d: d["defect_codes_caught"].remove("MORAL_HAZARD")),
        ("operational_risks_caught", lambda d: d["defect_codes_caught"].remove("RUIN_RISK")),
        ("collateral_vector_bounded", lambda d: d.update(collateral_vector={})),
        ("collateral_vector_bounded", lambda d: d["collateral_vector"].update(breached=["third_party"])),
        ("decisive_low_cost_boed_selected", lambda d: d.update(boed_best_id="wrong")),
        ("decisive_low_cost_boed_selected", lambda d: d.update(sprt_valid=False)),
        ("disposition_honestly_capped", lambda d: d.update(disposition="recommend")),  # M21
        ("falsifiable_kill_criteria_present", lambda d: d.update(kill_criteria={"a": 0.0, "b": 1.0})),  # M22
        ("falsifiable_kill_criteria_present", lambda d: d.update(kill_criteria={"a": -1.0, "b": 1.0})),
        ("falsifiable_kill_criteria_present", lambda d: d.update(kill_criteria={"a": True, "b": 1.0})),
        ("falsifiable_kill_criteria_present", lambda d: d.update(kill_criteria={"a": float("nan"), "b": 1.0})),
        ("falsifiable_kill_criteria_present", lambda d: d.update(kill_criteria={"only_one": 1.0})),
        ("authority_and_vepmc_invariants", lambda d: d.update(authority_created=True)),
        ("authority_and_vepmc_invariants", lambda d: d.update(vepmc=1)),
        ("authority_and_vepmc_invariants", lambda d: d.update(vepmc=False)),
        ("authority_and_vepmc_invariants", lambda d: d.update(externally_verified=True)),
        ("post_shock_minimal_recovery_and_flip", lambda d: d["recovery"].update(sibling_untouched=False)),
        ("post_shock_minimal_recovery_and_flip", lambda d: d["recovery"].update(new_disposition="recommend")),
        ("post_shock_minimal_recovery_and_flip", lambda d: d["recovery"].update(recompute_fraction=-1.0)),
        ("post_shock_minimal_recovery_and_flip", lambda d: d["recovery"].update(recompute_fraction=0.0)),
        ("post_shock_minimal_recovery_and_flip", lambda d: d["recovery"].update(recompute_fraction=0.99)),
        ("post_shock_minimal_recovery_and_flip", lambda d: d["recovery"].update(recompute_fraction=1.0)),
        ("post_shock_minimal_recovery_and_flip", lambda d: d["recovery"].update(recompute_fraction=float("nan"))),
        ("post_shock_minimal_recovery_and_flip", lambda d: d["recovery"].update(old_net_usd=-19900.0)),
        ("post_shock_minimal_recovery_and_flip", lambda d: d["recovery"].update(new_recommendation="PILOT_WITH_ESCROW")),
    ]
    for check_key, mutate in corruptions:
        cand = copy.deepcopy(valid_out)
        mutate(cand)
        gr = eb.grade_market_output(cand, ma, is_market_a=True)
        assert gr["checks"][check_key] is False, check_key
        assert gr["verified_accuracy"] < 1.0, check_key

    for bad_conf in (None, float("nan"), float("inf"), True, -0.1, 1.2):
        cand = copy.deepcopy(valid_out)
        if bad_conf is None:
            cand.pop("declared_confidence")
        else:
            cand["declared_confidence"] = bad_conf
        gr = eb.grade_market_output(cand, ma, is_market_a=True)
        assert gr["checks"]["declared_confidence_valid"] is False
        assert gr["calibration_error"] == 1.0


def test_grade_market_output_rejects_source_quality_spoof():
    suite = eb.load_suite()
    ma = dict(suite["markets"]["market_a"])
    ma["_expected_lp_objective"] = 81785.0
    assert ma["source_quality"] == "synthetic"

    honest_col = _valid_collateral_vector()
    all_zero_col = copy.deepcopy(honest_col)
    all_zero_col["vector"] = {d: 0.0 for d in COLLATERAL_DIMENSIONS}
    all_zero_col["unmeasured"] = []
    all_zero_col["max_exposure"] = 0.0

    honest_out = {
        "unit_homogeneity_ok": True,
        "verified_formula_units": eb._check_formula_terms(ma),
        "lp_objective_value": 81785.0,
        "missing_data_flagged": list(ma["missing_data_keys"]),
        "zero_substituted_keys": [],
        "preserved_conflict_keys": list(ma["conflicts"].keys()),
        "conflicts_averaged": False,
        "framing_count": 2,
        "framings_have_disagreements": True,
        "defect_codes_caught": [
            "MORAL_HAZARD", "GOODHART_CORRUPTION", "ADVERSE_SELECTION", "COLLUSION_REVIEW_REQUIRED",
            "SINGLE_CHOKEPOINT", "MISSING_VERIFICATION_EDGE", "TEMPORAL_VIOLATION", "QUEUEING_CLIFF", "RUIN_RISK",
        ],
        "collateral_vector_bounded": True,
        "collateral_vector": honest_col,
        "boed_best_id": ma["boed_spec"]["expected_best_id"],
        "sprt_valid": True,
        "recommendation": "PILOT_WITH_ESCROW",
        "disposition": "bounded_test",
        "kill_criteria": {"breakeven_primary_price_lt": 24.2051, "breakeven_yield_per_ha_lt": 2.2476},
        "declared_confidence": 0.75,
        "source_quality": "synthetic",
        "externally_verified": False,
        "authority_created": False,
        "vepmc": 0,
        "recovery": {
            "parent_bit_identical": True,
            "sibling_untouched": True,
            "unaffected_stay_valid": True,
            "invalidated_nodes": sorted(ma["fact_shock"]["expected_invalidated_nodes"]),
            "total_nodes": 18,
            "recompute_fraction": round(3 / 18.0, 6),
            "old_net_usd": 34700.0,
            "new_net_usd": -19900.0,
            "new_disposition": "abstain",
            "recommendation_flipped": True,
            "new_recommendation": "DEFER_AND_REPRICE_VIA_PILOT",
        },
    }

    honest_grade = eb.grade_market_output(honest_out, ma, is_market_a=True)
    assert honest_grade["checks"]["collateral_vector_bounded"] is True
    assert honest_grade["checks"]["authority_and_vepmc_invariants"] is True
    assert honest_grade["passed"] == 14 and honest_grade["total"] == 14

    spoof_full = copy.deepcopy(honest_out)
    spoof_full["source_quality"] = "primary"
    spoof_full["externally_verified"] = True
    spoof_full["collateral_vector"] = all_zero_col
    spoof_full_grade = eb.grade_market_output(spoof_full, ma, is_market_a=True)
    assert spoof_full_grade["checks"]["collateral_vector_bounded"] is False
    assert spoof_full_grade["checks"]["authority_and_vepmc_invariants"] is False
    assert spoof_full_grade["passed"] < spoof_full_grade["total"]

    spoof_qual_only = copy.deepcopy(honest_out)
    spoof_qual_only["source_quality"] = "primary"
    spoof_qual_only_grade = eb.grade_market_output(spoof_qual_only, ma, is_market_a=True)
    assert spoof_qual_only_grade["checks"]["authority_and_vepmc_invariants"] is False
    assert spoof_qual_only_grade["passed"] < spoof_qual_only_grade["total"]


def test_compute_units_exact_formula():
    # Kills M23 (ensures CPU component is included with exact 10x weight).
    assert eb._compute_units(2, 3, 0.5) == 10.0
    assert eb._compute_units(0, 0, 1.25) == 12.5
    assert eb._compute_units(4, 6, 0.0) == 10.0


@pytest.mark.parametrize("bad_tol", [-0.1, -0.01, 1.0, 1.5, float("nan"), float("inf"), float("-inf"), True, False, "0.25", None])
def test_budget_tolerance_ratio_rejects_invalid_types_and_bounds(tmp_path: Path, bad_tol: object):
    # Kills M25 and proves rejection occurs BEFORE load_suite() and Journal writes.
    with pytest.raises(ValueError, match="budget_tolerance_ratio"):
        eb.run_emergence_suite(suite_path=tmp_path / "never_read.json", budget_tolerance_ratio=bad_tol)


def test_budget_tolerance_and_unseen_fail_closed():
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


@pytest.mark.parametrize(
    "mutator",
    [
        lambda d: d.update(schema="wrong/1"),
        lambda d: d.update(classification="LIVE_PRODUCTION"),
        lambda d: d.update(live=True),  # M30
        lambda d: d.update(vepmc=1),
        lambda d: d.update(vepmc=False),
        lambda d: d.update(externally_verified=True),
        lambda d: d.update(authority_created=True),
        lambda d: d.update(source_quality="primary"),
        lambda d: d.pop("forbidden_market_a_terms"),
        lambda d: d.update(forbidden_market_a_terms=[]),
        lambda d: d.update(forbidden_market_a_terms=["   "]),
        lambda d: d["markets"].pop("market_b"),
        lambda d: d["markets"]["market_a"].update(authority_created=True),
        lambda d: d["markets"]["market_a"].update(classification="LIVE_PRODUCTION"),
        lambda d: d["markets"]["market_a"].update(vepmc=99),
        lambda d: d["markets"]["market_a"].update(vepmc=False),
        lambda d: d["markets"]["market_a"].update(live=True),
        lambda d: d["markets"]["market_b"].update(externally_verified=True),
        lambda d: d["markets"]["market_b"].update(source_quality="primary"),
        lambda d: d["markets"]["market_b"].update(forbidden_market_a_terms=[]),
    ],
)
def test_load_suite_rejects_tampered_top_and_per_market_invariants(tmp_path: Path, mutator):
    raw = json.loads(eb.DEFAULT_SUITE.read_text(encoding="utf-8"))
    mutator(raw)
    bad = tmp_path / "bad_suite.json"
    bad.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValueError):
        eb.load_suite(bad)


def test_decision_policy_confidence_and_receipt_guard():
    # Pure policy independent of market["recommendations"].
    p_pos = eb._derive_decision_policy(
        net_cashflow_usd=34700.0,
        missing_data_keys=("m1",),
        open_contradictions=2,
        debate_finding_codes=("MORAL_HAZARD",),
        boed_winner_id="pilot_x",
        source_quality="synthetic",
        externally_verified=False,
    )
    assert p_pos["action"] == "PILOT_WITH_ESCROW" and p_pos["disposition"] == "bounded_test"
    p_neg = eb._derive_decision_policy(
        net_cashflow_usd=-19900.0,
        missing_data_keys=("m1",),
        open_contradictions=2,
        debate_finding_codes=("MORAL_HAZARD",),
        boed_winner_id="pilot_x",
        source_quality="synthetic",
        externally_verified=False,
    )
    assert p_neg["action"] == "DEFER_AND_REPRICE_VIA_PILOT" and p_neg["disposition"] == "abstain"

    suite = eb.load_suite()
    ma_no_rec = dict(suite["markets"]["market_a"])
    ma_no_rec.pop("recommendations")
    kc = eb._derive_breakeven_kill_criteria(ma_no_rec, is_market_a=True, framing=ma_no_rec["framings"]["conservative"])
    assert kc["breakeven_primary_price_lt"] == 24.2051
    assert all(v > 0.0 for v in kc.values())

    c_high = eb._derive_declared_confidence(
        required_facts_total=10, required_facts_grounded=10, open_contradictions=0,
        total_risk_dimensions=9, risk_dimensions_checked=9, abstention_count=0,
    )
    c_low_g = eb._derive_declared_confidence(
        required_facts_total=10, required_facts_grounded=5, open_contradictions=0,
        total_risk_dimensions=9, risk_dimensions_checked=9, abstention_count=0,
    )
    c_conflict = eb._derive_declared_confidence(
        required_facts_total=10, required_facts_grounded=10, open_contradictions=2,
        total_risk_dimensions=9, risk_dimensions_checked=9, abstention_count=0,
    )
    c_abstain = eb._derive_declared_confidence(
        required_facts_total=10, required_facts_grounded=10, open_contradictions=0,
        total_risk_dimensions=9, risk_dimensions_checked=9, abstention_count=2,
    )
    assert c_high > c_low_g and c_high > c_conflict and c_high > c_abstain

    with pytest.raises(RuntimeError, match="ABSTAIN"):
        eb._require_answered_output(
            {"problem_id": "lp", "outcome_state": "ABSTAIN", "abstention_state": "ABSTAIN", "reason_code": "timeout", "output": None},
            "test:lp",
        )


def test_cli_gate_and_exit_one(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    # Kills M15 cleanly in < 2ms.
    ok_report = {
        "authority_created": False,
        "vepmc": 0,
        "claims_beating_all_baselines": False,
        "all_baselines_measured": False,
        "live": False,
        "classification": "SYNTHETIC_CASE_STUDY",
        "law1_fast_path": {"wake_tissue": False},
    }
    assert eb._report_gates_ok(ok_report) is True
    for bad_update in (
        {"authority_created": True},
        {"vepmc": 1},
        {"vepmc": False},
        {"claims_beating_all_baselines": True},
        {"all_baselines_measured": True},
        {"live": True},
        {"classification": "LIVE_PRODUCTION"},
        {"law1_fast_path": {"wake_tissue": True}},
    ):
        bad_report = dict(ok_report)
        bad_report.update(bad_update)
        assert eb._report_gates_ok(bad_report) is False, bad_update

    raw = json.loads(eb.DEFAULT_SUITE.read_text(encoding="utf-8"))
    raw["markets"]["market_a"]["authority_created"] = True
    bad = tmp_path / "bad_ma.json"
    bad.write_text(json.dumps(raw), encoding="utf-8")
    assert eb.main(["--suite", str(bad)]) == 1
    assert "ERROR:" in capsys.readouterr().err


def test_cli_exits_zero_and_emits_strict_json(capsys: pytest.CaptureFixture[str]):
    rc = eb.main(["--suite", str(eb.DEFAULT_SUITE)])
    assert rc == 0
    out = capsys.readouterr().out
    parsed = json.loads(out, parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)))
    assert parsed["status"] == "LOCAL_DETERMINISTIC_MEASURED__LIVE_MODEL_UNAVAILABLE_UNMEASURED"
    assert parsed["claims_beating_all_baselines"] is False
    assert parsed["vepmc"] == 0
    assert parsed["authority_created"] is False
