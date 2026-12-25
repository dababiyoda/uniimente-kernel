"""Master end-to-end integration test for GREG Polyintelligence Cortex (unified-v1, 22 cases)."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import tempfile

import pytest

from events.spine import EventSpine
from greg import metrics
from greg.cognition import cells, epistemic_tom, unified_benchmark
from greg.cognition.genomes import active_inference as ai_v1
from greg.journal import Journal
from provenance.ledger import EvidenceLedger

ROOT = Path(__file__).resolve().parents[2]
UNIFIED_PATH = ROOT / "examples" / "cognition" / "unified-v1.json"

SCIENTIFIC_ORGANS = (
    "cognition.symbolic_law",
    "cognition.temporal_check",
    "cognition.info_theory",
    "cognition.topology_transport",
    "cognition.dynamical_queueing",
    "cognition.spectral_kalman",
    "cognition.ergodic_submodular",
    "cognition.program_analysis",
    "cognition.social_choice_shapley",
    "cognition.experimental_stopping",
)
ALIEN_SUBSTRATES = (
    "cognition.hyperdimensional",
    "cognition.fast_weights",
    "cognition.difflogic",
    "cognition.meta_active_inference_v2",
    "cognition.wasm_metabolism",
)


@pytest.fixture(scope="module")
def unified_report() -> dict:
    return unified_benchmark.assess_unified(suite=UNIFIED_PATH)


def test_unified_suite_has_exactly_22_cases():
    raw = json.loads(UNIFIED_PATH.read_text(encoding="utf-8"))
    assert raw["schema"] == "unified-benchmark/1"
    assert len(raw["cases"]) == 22
    assert len({c["id"] for c in raw["cases"]}) == 22


def test_all_22_cases_pass_with_verified_proofs_and_all_33_family_surfaces(unified_report: dict):
    assert unified_report["correct"] == 22
    assert unified_report["total"] == 22
    methods_blob = " | ".join(c["method"] for c in unified_report["cases"])

    for case in unified_report["cases"]:
        assert case["correct"] is True, case
        assert case["proof_verified"] is True, case
        assert case["authority_created"] is False, case
        assert case["vepmc"] == 0, case

    for organ in SCIENTIFIC_ORGANS:
        assert organ in methods_blob, f"missing scientific organ {organ}"
    for alien in ALIEN_SUBSTRATES:
        assert alien in methods_blob, f"missing alien substrate {alien}"

    by_id = {c["id"]: c for c in unified_report["cases"]}
    # Specific decisive checks called out in Part B / Section 7.
    assert by_id["u03:z3-policy-unsat"]["detail"]["output_summary"]["solver_status"] == "UNSAT"
    assert by_id["u04:flow-patterns-railbreak"]["detail"]["flow_total_cost"] == 38
    assert by_id["u04:flow-patterns-railbreak"]["detail"]["chokepoint"] is True
    assert by_id["u05:causal-intervention"]["detail"]["confounded_state"] == "UNIDENTIFIED"
    assert by_id["u07:research-in-l2-quorum"]["detail"]["quorum_reached"] is True
    assert by_id["u08:l1-efference-halt-algedonic"]["detail"]["latch_code"] == "EFFERENCE_UNREADABLE_LATCH"
    assert by_id["u08:l1-efference-halt-algedonic"]["detail"]["retry_allowed"] is False
    assert by_id["u09:pumpstation-daleobanks-east-orbit"]["detail"]["leak_blocked"] is True
    assert by_id["u09:pumpstation-daleobanks-east-orbit"]["detail"]["delta_p"] > 0.50
    assert by_id["u09:pumpstation-daleobanks-east-orbit"]["detail"]["invariant_verified"] is True
    assert by_id["u10:lawful-leverage-collateral"]["detail"]["victim_review_status"] == "HUMAN_REVIEW_REQUIRED"
    assert by_id["u11:adversarial-translation-reversal"]["detail"]["traps_caught"] == 5
    assert by_id["u12:l4-capability-deficit-genesis"]["detail"]["attach_stage"] == "CANARY"
    assert by_id["u12:l4-capability-deficit-genesis"]["detail"]["authority_ceiling"] == "NONE"
    assert by_id["u18:alien-hdc-10k-noise30"]["detail"]["dim"] == 10000
    assert by_id["u18:alien-hdc-10k-noise30"]["detail"]["query_hamming_ratio"] == pytest.approx(0.30, abs=1e-6)
    assert by_id["u19:alien-fast-weights-rls"]["detail"]["rollback_triggered"] is True
    assert by_id["u19:alien-fast-weights-rls"]["detail"]["slot_count"] >= 1
    assert by_id["u20:alien-difflogic-uint64"]["detail"]["exact_equivalence"] is True
    assert by_id["u20:alien-difflogic-uint64"]["detail"]["zero_float_ops"] is True
    assert by_id["u21:alien-active-inference-v2-duel"]["detail"]["promote_v2_h3"] is True
    assert by_id["u21:alien-active-inference-v2-duel"]["detail"]["v1_preserved"] is True
    assert by_id["u22:alien-wasm-metabolism-symbio"]["detail"]["fuel_used"] <= by_id["u22:alien-wasm-metabolism-symbio"]["detail"]["fuel_budget"]
    assert by_id["u22:alien-wasm-metabolism-symbio"]["detail"]["cubff_parity_verified"] is False
    assert by_id["u22:alien-wasm-metabolism-symbio"]["detail"]["seed_count"] == 64


def test_cortex_beats_all_three_baselines_honestly(unified_report: dict):
    arms = unified_report["arms"]
    pc = arms["polyintelligence_cortex"]["superiority"]["score"]
    for baseline in ("always_single_llm", "static_non_learning_routing", "always_run_full_portfolio"):
        assert unified_report["beats_baselines"][baseline] is True, (baseline, pc, arms[baseline]["superiority"]["score"])
        assert pc > arms[baseline]["superiority"]["score"]

    # Honest disclosure on unconfigured single-LLM socket baseline.
    llm = arms["always_single_llm"]
    assert llm["provider_mode"] == "test_double_unconfigured"
    assert llm["measured_live"] is False
    assert unified_report["authority_created_any"] is False
    assert unified_report["vepmc"] == 0


def test_active_inference_v1_preserved_untouched():
    assert len(ai_v1.INTELLIGENCES) == 1
    assert ai_v1.INTELLIGENCES[0].genome.operation == "active_infer_diagnose"


def test_deterministic_event_journal_replay_and_zero_leak():
    raw = json.loads(UNIFIED_PATH.read_text(encoding="utf-8"))
    c7 = next(c for c in raw["cases"] if c["id"] == "u07:research-in-l2-quorum")
    c9 = next(c for c in raw["cases"] if c["id"] == "u09:pumpstation-daleobanks-east-orbit")

    def _run_once(tmpdir: Path):
        journal = Journal(EventSpine(EvidenceLedger("sha256:" + "0" * 64)), actor="spiffe://uniimente.internal/greg/replay-test")
        syn = cells.run_research_in_synthesis(
            journal,
            scope="research-in:replay",
            problem_id="replay:u07",
            hypotheses=c7["hypotheses"],
            votes=c7["votes"],
            num_classes=2,
            observer_rows=c7["observer_rows"],
            quorum=0.80,
            minimum_independent=2,
            refuted_hypotheses=c7["refuted_hypotheses"],
            evaporation_factor=0.6,
        )
        sidecar = epistemic_tom.SealedPrivateStore(tmpdir / "east.json")
        store = epistemic_tom.EastEpistemicStore(journal=journal, sidecar=sidecar)
        store.record_partner_belief(c9["scope"], c9["partner_belief"], monotonic_rev=1)
        store.record_common_knowledge(c9["scope"], c9["common_knowledge"], monotonic_rev=1)
        store.record_private_state(c9["scope"], {"reserve": c9["private_secret"]}, monotonic_rev=1)
        ver = store.verify_replay(c9["scope"])
        journal_blob = json.dumps([e.payload for e in journal.replay()])
        assert c9["private_secret"] not in journal_blob
        assert ver["verified"] is True
        assert metrics.vepmc(journal)["VEPMC"] == 0
        return syn["evidence_refs"], syn["output"]["winner"], ver["checked_revisions"]

    t1 = Path(tempfile.mkdtemp(prefix="greg-rep1-"))
    t2 = Path(tempfile.mkdtemp(prefix="greg-rep2-"))
    try:
        r1 = _run_once(t1)
        r2 = _run_once(t2)
        assert r1 == r2
    finally:
        shutil.rmtree(t1, ignore_errors=True)
        shutil.rmtree(t2, ignore_errors=True)
