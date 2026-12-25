"""Unit tests for Wave 3 Slice B (Layers 3, 4 & 5 — Features #28, #29, #30)."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import stat
from urllib.parse import quote

import pytest

from events.spine import EventSpine
from foundry import lawful_leverage as LL
from greg import brief_forms, genesis, lightcone, sleep_compute
from greg.cognition import epistemic_tom, evolution_sandbox, orbit
from greg.cognition.protection import VICTIM_DIMENSIONS, victim_exposure
from greg.journal import Journal, fact_id
from provenance.ledger import EvidenceLedger
from tests.unit.test_lawful_leverage import problem as leverage_problem

FIXED_NOW = datetime(2026, 12, 25, 12, 0, 0, tzinfo=timezone.utc)


def _make_journal(tmp_path: Path, name: str = "ledger.jsonl") -> Journal:
    ledger = EvidenceLedger("sha256:" + "0" * 64, path=str(tmp_path / name))
    spine = EventSpine(ledger)
    return Journal(spine, actor="test-worker")


# ------------------------------------------------------------------ 1. EAST 3-Partition & 2A-Sealed-Tripwire
def test_east_store_partitions_0600_sidecar_and_replay_verification(tmp_path: Path):
    journal = _make_journal(tmp_path)
    sidecar_path = tmp_path / "sealed" / "east_private.json"
    sidecar = epistemic_tom.SealedPrivateStore(sidecar_path)
    store = epistemic_tom.EastEpistemicStore(journal=journal, sidecar=sidecar)

    secret_phrase = "RESERVE-FLOOR-ALPHA-91827"
    p_rec = store.record_partner_belief(
        "neg-1",
        {"partner_expects_delay_days": 5, "trust_band": "medium"},
        monotonic_rev=1,
    )
    c_rec = store.record_common_knowledge(
        "neg-1",
        {"deadline_iso": "2027-01-15T00:00:00Z", "shared_terms": ["escrow"]},
        monotonic_rev=1,
    )
    priv_rec = store.record_private_state(
        "neg-1",
        {"walkaway_note": secret_phrase, "reserve_usd": 48291},
        monotonic_rev=1,
        salt_hex="a1b2c3d4e5f60718a1b2c3d4e5f60718",
    )
    assert p_rec["authority_created"] is False
    assert c_rec["authority_created"] is False
    assert priv_rec["authority_created"] is False

    # Sidecar permissions must be exact 0o600.
    mode = stat.S_IMODE(os.lstat(sidecar_path).st_mode)
    assert mode == 0o600

    # Journal keys must carry monotonic_rev and east.private_commitment payload strictly 3 fields.
    pb_events = journal.replay("east.partner_belief")
    ck_events = journal.replay("east.common_knowledge")
    pc_events = journal.replay("east.private_commitment")
    assert len(pb_events) == 1 and pb_events[0].event_id == fact_id("east.partner_belief", ["neg-1", "partner_belief", 1])
    assert len(ck_events) == 1 and ck_events[0].event_id == fact_id("east.common_knowledge", ["neg-1", "common_knowledge", 1])
    assert len(pc_events) == 1 and pc_events[0].event_id == fact_id("east.private_commitment", ["neg-1", "private_commitment", 1])
    assert set(pc_events[0].payload.keys()) == {"salted_sha256_commitment", "monotonic_rev", "schema_version"}

    # Zero plaintext secret anywhere in Journal.
    all_journal_text = json.dumps([e.payload for e in journal.replay()])
    assert secret_phrase not in all_journal_text
    assert "48291" not in all_journal_text

    # Deterministic replay commitment verification passes.
    rep = store.verify_replay("neg-1")
    assert rep["verified"] is True
    assert rep["checked_revisions"] == 1
    assert rep["authority_created"] is False

    # Revision 2 updates without key collision.
    store.record_private_state(
        "neg-1",
        {"walkaway_note": "SECOND-SECRET-77123"},
        monotonic_rev=2,
    )
    assert store.verify_replay("neg-1")["checked_revisions"] == 2

    # Attempting to write private secret into partner_belief_state or common_knowledge_state is blocked.
    with pytest.raises(epistemic_tom.CanaryLeakError) as exc_info:
        store.record_partner_belief("neg-1", {"oops": secret_phrase}, monotonic_rev=2)
    assert secret_phrase not in str(exc_info.value)

    with pytest.raises(epistemic_tom.CanaryLeakError):
        store.record_common_knowledge("neg-1", {"oops": f"ref={quote(secret_phrase, safe='')}"}, monotonic_rev=2)

    # Tampering sidecar breaks replay commitment verification.
    doc = json.loads(sidecar_path.read_text(encoding="utf-8"))
    doc["records"]["neg-1\x001"]["private_state"]["walkaway_note"] = "TAMPERED-VALUE"
    sidecar_path.write_text(json.dumps(doc), encoding="utf-8")
    os.chmod(sidecar_path, 0o600)
    with pytest.raises(epistemic_tom.PrivateCommitmentMismatchError):
        store.verify_replay("neg-1")


def test_sidecar_refuses_symlink_and_unsafe_permissions(tmp_path: Path):
    real_file = tmp_path / "real.json"
    real_file.write_text('{"schema_version":"east-private-sidecar/1","records":{}}', encoding="utf-8")
    os.chmod(real_file, 0o644)

    unsafe_store = epistemic_tom.SealedPrivateStore(real_file)
    with pytest.raises(epistemic_tom.SidecarSecurityError, match="unsafe permissions"):
        unsafe_store.put("s1", 1, {"secret": "VAL-9999"})

    os.chmod(real_file, 0o600)
    link_path = tmp_path / "link.json"
    link_path.symlink_to(real_file)
    link_store = epistemic_tom.SealedPrivateStore(link_path)
    with pytest.raises(epistemic_tom.SidecarSecurityError, match="symlink"):
        link_store.put("s1", 1, {"secret": "VAL-9999"})

    # Symlinked parent directory is also refused.
    real_dir = tmp_path / "real_dir"
    real_dir.mkdir(mode=0o700)
    link_dir = tmp_path / "link_dir"
    link_dir.symlink_to(real_dir)
    with pytest.raises(epistemic_tom.SidecarSecurityError, match="symlink"):
        epistemic_tom.SealedPrivateStore(link_dir / "sidecar.json").put("s1", 1, {"secret": "VAL-9999"})


def test_ac_canary_blocks_raw_url_json_escaped_and_key_leaks():
    secret = "a/b<c&d=CANARY98765"
    clean = {"status": "ok", "note": "public summary only", "count": 3}
    assert epistemic_tom.assert_no_private_leak(clean, [secret]) is clean

    url_enc = quote(quote(secret, safe=""), safe="").replace("%2F", "%2f")
    json_esc = secret.replace("/", r"\/").replace("<", r"\u003c").replace("&", r"\u0026")
    for payload in (
        {"msg": f"leaked {secret}"},
        {"msg": f"https://example.test/?q={url_enc}"},
        {"msg": json_esc},
        {secret: "value"},
        ["nested", ("tuple", secret.encode("utf-8"))],
    ):
        with pytest.raises(epistemic_tom.CanaryLeakError) as exc_info:
            epistemic_tom.assert_no_private_leak(payload, [secret], context="test-surface")
        assert secret not in str(exc_info.value)
        assert exc_info.value.hit_count >= 1


def test_bayesian_similarity_gap_collusion_audit():
    flagged = epistemic_tom.similarity_gap_audit(0.85, 0.20)
    assert flagged["delta_p"] == pytest.approx(0.65)
    assert flagged["collusion_review_required"] is True
    assert flagged["finding"] == "COLLUSION_REVIEW_REQUIRED"
    assert flagged["authority_created"] is False

    # Exact threshold 0.50 is NOT strictly greater than 0.50.
    border = epistemic_tom.similarity_gap_audit(0.75, 0.25)
    assert border["collusion_review_required"] is False

    counts = epistemic_tom.collusion_audit_from_counts(
        self_c_peer_c=19,
        self_c_peer_d=1,
        self_d_peer_c=1,
        self_d_peer_d=19,
    )
    assert counts["delta_p"] > 0.50
    assert counts["collusion_review_required"] is True
    assert counts["authority_created"] is False


# ------------------------------------------------------------------ 2. ORBIT 3-Audience Surface Adapter
@pytest.mark.parametrize("organ", orbit.ORBIT_ORGANS)
def test_orbit_three_audience_calibration_locks_invariant_core(organ: str):
    core = orbit.InvariantCore(
        objective="publish verified operational note",
        factual_truth="HOLD: two independent checks pending",
        uncertainty="2 unverified assumptions remain",
        legality="human legal review required before external release",
        consequence_gate_limits="Kernel Consequence Gate required; authority_created=False",
        claims_text="Check A passed on 2026-12-25.",
        not_evidenced=("external demand elasticity", "partner SLA amendment"),
    )
    triad = orbit.render_orbit_triad(
        organ=organ,
        core=core,
        action_note_by_audience={"primary": "verify check B", "adjacent": "hold release until B"},
        proof_ref="receipt:abc123",
        private_secrets=["PRIVATE-RESERVE-88210"],
    )
    assert triad["invariant_verified"] is True
    assert triad["authority_created"] is False
    assert triad["executes"] is False
    blocks = {
        aud: brief_forms.facts_of(triad["surfaces"][aud]["rendered_text"])
        for aud in orbit.AUDIENCES
    }
    assert len(set(blocks.values())) == 1
    assert triad["surfaces"]["primary"]["sequence"] != triad["surfaces"]["observing"]["sequence"]
    assert all(triad["surfaces"][a]["authority_created"] is False for a in orbit.AUDIENCES)


def test_orbit_blocks_canary_leak_and_checks_restatement(tmp_path: Path):
    sidecar = epistemic_tom.SealedPrivateStore(tmp_path / "priv.json")
    sidecar.put("scope-orbit", 1, {"floor_price": "FLOOR-SECRET-55321"})
    core = orbit.InvariantCore(
        objective="review draft",
        factual_truth="BOUNDED_TEST: synthetic dry-run only",
        uncertainty="1 gap",
        legality="review required",
        consequence_gate_limits="Gate mandatory",
        claims_text="Revenue is unknown.",
    )
    with pytest.raises(epistemic_tom.CanaryLeakError):
        orbit.render_orbit(
            organ="DALEOBANKS",
            audience="observing",
            core=core,
            action_note="do not mention FLOOR-SECRET-55321",
            sidecar=sidecar,
            scope="scope-orbit",
        )

    # Restatement check flags unsupported/missing claim receipts honestly.
    bad_receipts = {
        "c1": {
            "method": "cognition.evidence",
            "output": {"claim": "Unmatched claim sentence."},
            "abstention_state": "NONE",
        }
    }
    rendered = orbit.render_orbit(
        organ="PumpStation",
        audience="primary",
        core=core,
        evidence_receipts=bad_receipts,
    )
    assert rendered["restatement_checked"] is True
    assert rendered["truth_preserved"] is False
    assert rendered["restatement_findings"]


# ------------------------------------------------------------------ 3. Lawful Leverage CollateralVector
def test_lawful_leverage_preserves_base_candidate_id_and_collateral_vector():
    assert LL.VARIANT_SUFFIXES == (":staged", ":on_trigger", ":consented")
    assert LL.base_candidate_id("proof.verifiable_receipts:staged:consented") == "proof.verifiable_receipts"
    assert LL.base_candidate_id("foo:bar:on_trigger") == "foo:bar"

    # Unmeasured/None dimensions MUST map to worst-case 1.0 matching protection.victim_exposure().
    cv = LL.CollateralVector.from_mapping({"third_party": 0.1, "privacy": None, "physical": 0.2})
    assert cv.third_party == 0.1
    assert cv.privacy == 1.0
    assert cv.financial == 1.0
    assert "privacy" in cv.unmeasured
    assert "financial" in cv.unmeasured
    assert cv.victim_exposure() == victim_exposure(cv.victim_dict()) == 1.0

    # Measured zero victim dimensions yield 0.0 exposure.
    zero_victim = {d: 0.0 for d in VICTIM_DIMENSIONS}
    zero_harm = {d: 0.0 for d in LL.HARM}
    cv_zero = LL.CollateralVector.from_candidate(zero_harm, zero_victim)
    assert cv_zero.victim_exposure() == 0.0
    assert cv_zero.max_exposure() == 0.0

    # Union: participant_burden additive capped at 1, independent otherwise.
    a = LL.CollateralVector.from_mapping({d: 0.6 if d == "participant_burden" else 0.5 for d in LL.COLLATERAL_DIMENSIONS})
    b = LL.CollateralVector.from_mapping({d: 0.6 if d == "participant_burden" else 0.5 for d in LL.COLLATERAL_DIMENSIONS})
    u = a.union(b)
    assert u.participant_burden == 1.0
    assert u.third_party == pytest.approx(0.75)

    # Mission-callable entrypoint preserves authority_created=False and refuses ceiling loosening.
    prob = leverage_problem()
    mission_out = LL.compile_for_mission(
        prob,
        mission_id="mission-lev-1",
        default_consequences=zero_victim,
        collateral_ceilings={"third_party": 0.15},
    )
    assert mission_out["authority_created"] is False
    assert mission_out["executes"] is False
    assert mission_out["selected_base_id"] == LL.base_candidate_id(mission_out["selected"])
    assert set(VICTIM_DIMENSIONS) <= set(mission_out["collateral_dimensions"])
    assert len(mission_out["collateral_review_order"]) == len(mission_out["report"]["candidates"])

    with pytest.raises(LL.LeverageRefused, match="loosen"):
        LL.compile_for_mission(prob, mission_id="m2", collateral_ceilings={"privacy": 0.9})

    with pytest.raises(epistemic_tom.CanaryLeakError):
        LL.compile_for_mission(prob, mission_id="leak-secret-1234", private_secrets=["leak-secret-1234"])


# ------------------------------------------------------------------ 4. LightConeRadius & Monotonicity
def test_lightcone_radius_and_monotonic_containment():
    cone = lightcone.LightCone(
        capabilities=frozenset({"read.*"}),
        targets=("workspace:m1/*",),
        max_consequence_class="internal_write",
        budget_usd=10.0,
        horizon="2027-06-01T00:00:00Z",
        data_classes=frozenset({"internal"}),
    )
    with pytest.raises(lightcone.ScopeError):
        lightcone.LightCone(
            capabilities=frozenset({"pay.*"}),
            targets=("workspace:m1/*",),
            max_consequence_class="financial",
            budget_usd=10.0,
            horizon="2027-06-01T00:00:00Z",
        )
    child, deform = cone.deform(objective_weights={"accuracy": 1.0, "cost": 0.5}, budget_usd=5.0)
    assert not cone.contains(child)
    assert deform["monotonic_containment"] is True
    assert deform["authority_created"] is False
    with pytest.raises(lightcone.ScopeError):
        cone.deform(budget_usd=25.0)

    r = lightcone.compute_light_cone_radius(
        "RAILSCOUT",
        verified_planning_horizon=14.0,
        dependency_depth=3.0,
        zero_intervention_reliability=0.75,
        evidence_count=8,
    )
    assert r.radius == pytest.approx(31.5)
    assert r.authority_created is False

    r_rec = lightcone.radius_from_receipts(
        "PumpStation",
        [
            {"verified": True, "human_intervention": False, "planning_horizon": 10, "dependency_depth": 2},
            {"verified": True, "human_intervention": True, "planning_horizon": 20, "dependency_depth": 4},
        ],
    )
    assert r_rec.zero_intervention_reliability == pytest.approx(0.5)
    assert r_rec.radius == pytest.approx(40.0)
    assert lightcone.radius_from_receipts("PumpStation", []).radius == 0.0

    with pytest.raises(lightcone.ScopeError):
        lightcone.LightConeRadius("X", 1.0, 1.0, 1.0, authority_created=True)


# ------------------------------------------------------------------ 5. Genesis L4 Synthesis Gate, #570, #26 & DGM
def test_genesis_stress_dgm_and_l4_synthesis_gate(tmp_path: Path):
    # Wave 1 hardening remains intact at L2573 / L2915.
    gen_text = Path(genesis.__file__).read_text(encoding="utf-8")
    assert gen_text.count('.get("provenance") or {}).get("source_sha256")') >= 2

    # Stress escalation.
    assert genesis.escalate_stress_to_deficit(
        source_cell="cell-1", mission_id="m1", function="f1", residuals=[0.2, 0.3], tau_stress=0.5
    ) is None
    deficit = genesis.escalate_stress_to_deficit(
        source_cell="cell-1", mission_id="m1", function="f1", residuals=[0.4, 0.3], tau_stress=0.5,
        failure_signature="drift_spike",
    )
    assert deficit is not None
    assert deficit.authority_ceiling == "NONE"
    assert deficit.authority_created is False

    # DGM novelty formula: sigmoid(perf) / (1 + num_children).
    expected_novelty = (1.0 / (1.0 + math.exp(-1.5))) / (1.0 + 3)
    assert genesis.dgm_novelty_score(1.5, 3) == pytest.approx(expected_novelty)
    assert genesis.dgm_novelty_score(-2.0, 0) == pytest.approx(math.exp(-2.0) / (1.0 + math.exp(-2.0)))

    # Catalog-compatible dict & zero-deletion append on tmp_path only.
    stone = genesis.build_dgm_stepping_stone(
        entry_id="dgm-test-1",
        title="Test stepping stone",
        source_sha256="sha256:" + "a" * 64,
        perf=1.0,
        num_children=1,
        parent_ids=("p1",),
    )
    assert stone["attach_stage"] == "CANARY"
    assert stone["authority_ceiling"] == "NONE"
    assert stone["authority_created"] is False
    tmp_cat = tmp_path / "catalog.json"
    genesis.append_dgm_stepping_stone(tmp_cat, stone)
    with pytest.raises(ValueError, match="zero-deletion"):
        genesis.append_dgm_stepping_stone(tmp_cat, stone)

    # #26 program_analysis blocks unsafe AST.
    unsafe_res = genesis.evaluate_l4_synthesis_gate(
        source="import os\ndef f(x):\n    return os.listdir('.')\n",
        candidate_fn=lambda x: x,
        held_out_cases=[{"input": 1, "expected": 1}],
    )
    assert unsafe_res["passed"] is False
    assert unsafe_res["attach_stage"] == "REJECTED"
    assert "program_analysis_gate_failed" in unsafe_res["reasons"]

    # Clean candidate passes held-out + forged-answer refutation and attaches strictly at CANARY.
    clean_src = "def double_plus_one(x):\n    return x * 2 + 1\n"
    clean_res = genesis.evaluate_l4_synthesis_gate(
        source=clean_src,
        candidate_fn=lambda x: x * 2 + 1,
        held_out_cases=[{"input": 2, "expected": 5}, {"input": 5, "expected": 11}],
        forged_cases=[{"input": 2, "forged_expected": 4}],
        verify_fn=lambda inp, ans: ans == inp * 2 + 1,
        perf=2.0,
        num_children=0,
        deficit_id=deficit.deficit_id,
    )
    assert clean_res["passed"] is True
    assert clean_res["attach_stage"] == "CANARY"
    assert clean_res["evidence_tier"] == "LOCAL_TESTED"
    assert clean_res["authority_ceiling"] == "NONE"
    assert clean_res["authority_created"] is False
    assert clean_res["sandbox_targets"] == tuple(sorted(evolution_sandbox.TARGETS))

    # Forged-answer match fails.
    forged_fail = genesis.evaluate_l4_synthesis_gate(
        source=clean_src,
        candidate_fn=lambda x: 4,
        held_out_cases=[],
        forged_cases=[{"input": 2, "forged_expected": 4}],
    )
    assert forged_fail["passed"] is False

    # #570 rejected build reused FIRST at $0.00 cost.
    reused_res = genesis.evaluate_l4_synthesis_gate(
        source="import os\ndef bad(x):\n    return 0\n",
        candidate_fn=lambda x: 0,
        earlier_builds=[{"deficit_id": "def-old-570", "source": clean_src, "fn": lambda x: x * 2 + 1}],
        held_out_cases=[{"input": 3, "expected": 7}],
        forged_cases=[{"input": 3, "forged_expected": 6}],
    )
    assert reused_res["passed"] is True
    assert reused_res["reused_from"] == "def-old-570"
    assert reused_res["cost_usd"] == 0.0
    assert reused_res["attach_stage"] == "CANARY"


# ------------------------------------------------------------------ 6. SECI Boolean Compiler & PCE
def test_seci_boolean_compiler_monotonically_tightening_and_pce():
    rejections = [
        {"event_id": "e1", "signed": True, "verdict": "reject", "tags": ["missing_source", "rare_tag"], "action": "hold"},
        # Duplicate event_id must NOT count twice!
        {"event_id": "e1", "signed": True, "verdict": "reject", "tags": ["rare_tag"], "action": "block"},
        # Unsigned record must be ignored!
        {"event_id": "e2", "signed": False, "verdict": "reject", "tags": ["rare_tag"], "action": "block"},
        {"event_id": "e3", "signed": True, "verdict": "approve", "tags": ["rare_tag"]},
        {"event_id": "e4", "signed": True, "verdict": "reject", "tags": ["missing_source"], "action": "block"},
        {"event_id": "e5", "signed": True, "verdict": "reject", "tags": ["weak_claim"], "action": "downgrade"},
        {"event_id": "e6", "signed": True, "verdict": "reject", "tags": ["weak_claim"], "action": "downgrade"},
    ]
    gates = brief_forms.compile_seci_gates(rejections)
    by_tag = {g.tag: g for g in gates}
    assert set(by_tag) == {"missing_source", "weak_claim"}
    assert by_tag["missing_source"].action == "block"  # escalated hold -> block
    assert by_tag["weak_claim"].action == "downgrade"

    # Non-tightening action refused.
    with pytest.raises(ValueError, match="non-tightening"):
        brief_forms.compile_seci_gates([
            {"event_id": "x1", "signed": True, "verdict": "reject", "tags": ["t"], "action": "approve"},
        ])

    # Pre-flight tightens monotonically, never relaxes ConsequenceGate.
    downgraded = brief_forms.apply_seci_preflight({"tags": ["weak_claim"]}, gates, baseline_disposition="recommend")
    assert downgraded["final_disposition"] == "bounded_test"
    assert downgraded["tightened"] is True
    assert downgraded["relaxed"] is False
    assert downgraded["authority_created"] is False

    blocked = brief_forms.apply_seci_preflight({"tags": ["missing_source"]}, gates, baseline_disposition="recommend")
    assert blocked["final_disposition"] == "abstain"

    cg_preserved = brief_forms.apply_seci_preflight(
        {"tags": [], "consequence_gate_blocked": True},
        gates,
        baseline_disposition="recommend",
    )
    assert cg_preserved["final_disposition"] == "abstain"
    assert cg_preserved["consequence_gate_preserved"] is True

    assert brief_forms.compute_pce(30.0, 120.0) == pytest.approx(0.25)
    with pytest.raises(ValueError):
        brief_forms.compute_pce(130.0, 120.0)
    vel = brief_forms.doctrine_update_velocity(
        [{"update_id": "u1", "signed": True}, {"update_id": "u1", "signed": True}, {"update_id": "u2", "signed": True}, {"update_id": "u3", "signed": False}],
        window_days=14.0,
    )
    assert vel["update_count"] == 2
    assert vel["updates_per_week"] == pytest.approx(1.0)
    assert vel["authority_created"] is False


# ------------------------------------------------------------------ 7. Sleep Compute Wave 3 Consolidation
def test_sleep_compute_tri_factor_system3_malt_dspy_and_rollback(tmp_path: Path):
    # Tri-factor retrieval exact 0.995^dt recency.
    mems = [
        {"id": "old", "timestamp": 0.0, "importance": 0.5, "embedding": [1.0, 0.0]},
        {"id": "new", "timestamp": 90.0, "importance": 0.5, "embedding": [1.0, 0.0]},
    ]
    got = sleep_compute.tri_factor_retrieve(mems, [1.0, 0.0], now_ts=100.0)
    assert got[0]["id"] == "new"
    assert got[0]["recency"] == pytest.approx(0.995 ** 10.0)
    assert got[1]["recency"] == pytest.approx(0.995 ** 100.0)

    # System 3* sporadic audit catches bad digest and forged mutation.
    good_receipt = {
        "receipt_id": "r1",
        "inputs": {"a": 1},
        "inputs_digest": sleep_compute.sha256_json({"a": 1}),
        "verified": True,
        "authority_created": False,
    }
    audit_ok = sleep_compute.system3_star_audit([good_receipt], seed=7, sample_size=1)
    assert audit_ok["audit_passed"] is True
    assert audit_ok["mutation_caught_count"] == 1

    bad_audit = sleep_compute.system3_star_audit(
        [{**good_receipt, "inputs": {"a": 999}}], seed=7, sample_size=1
    )
    assert bad_audit["audit_passed"] is False

    # MALT credit backprop across Generate -> Translate -> Solve -> Verify -> Refine DAG.
    dag = [
        {"node_id": "n1", "stage": "Generate", "parents": []},
        {"node_id": "n2", "stage": "Translate", "parents": ["n1"]},
        {"node_id": "n3", "stage": "Solve", "parents": ["n2"]},
        {"node_id": "n4", "stage": "Verify", "parents": ["n3"]},
        {"node_id": "n5", "stage": "Refine", "parents": ["n4"]},
    ]
    malt = sleep_compute.malt_credit_backprop(dag, outcome_reward=-1.0, gamma=0.9, blame_node_id="n2")
    assert malt["nodes"]["n2"]["blame_flag"] is True
    assert malt["nodes"]["n2"]["credit"] == pytest.approx(-1.0)
    assert malt["nodes"]["n1"]["credit"] == pytest.approx(-0.9)
    assert malt["authority_created"] is False

    # DSPy-lite prompt promotion & auto-rollback on grading.drift_detected or audit failure.
    rev_v1 = {"id": "p-v1", "instructions": "base"}
    rev_v2 = {"id": "p-v2", "instructions": "improved", "held_out_frozen": True}
    # Tie rejected.
    assert sleep_compute.compile_prompt_revision(
        current_revision=rev_v1,
        candidate_revision=rev_v2,
        frozen_held_out_score_current=0.80,
        frozen_held_out_score_candidate=0.80,
        violation_rate_current=0.05,
        violation_rate_candidate=0.05,
    )["promoted"] is False
    # Higher violation rejected.
    assert sleep_compute.compile_prompt_revision(
        current_revision=rev_v1,
        candidate_revision=rev_v2,
        frozen_held_out_score_current=0.80,
        frozen_held_out_score_candidate=0.90,
        violation_rate_current=0.05,
        violation_rate_candidate=0.06,
    )["promoted"] is False
    # Strict improvement with non-increasing violation promotes and records prior_clean_revision.
    prom = sleep_compute.compile_prompt_revision(
        current_revision=rev_v1,
        candidate_revision=rev_v2,
        frozen_held_out_score_current=0.80,
        frozen_held_out_score_candidate=0.88,
        violation_rate_current=0.05,
        violation_rate_candidate=0.04,
    )
    assert prom["promoted"] is True
    active = prom["active_revision"]
    assert active["prior_clean_revision"]["id"] == "p-v1"

    # System 3* audit failure triggers automatic rollback.
    rb_audit = sleep_compute.compile_prompt_revision(
        current_revision=active,
        candidate_revision={"id": "p-v3", "held_out_frozen": True},
        frozen_held_out_score_current=0.88,
        frozen_held_out_score_candidate=0.95,
        violation_rate_current=0.04,
        violation_rate_candidate=0.0,
        audit_failed=True,
    )
    assert rb_audit["rolled_back"] is True
    assert rb_audit["active_revision"]["id"] == "p-v1"

    # grading.drift_detected in Journal triggers automatic rollback.
    journal = _make_journal(tmp_path)
    journal.record("grading.drift_detected", {"reason": "synthetic drift test"}, key="drift-1")
    rb_drift = sleep_compute.compile_prompt_revision(
        current_revision=active,
        candidate_revision={"id": "p-v3", "held_out_frozen": True},
        frozen_held_out_score_current=0.88,
        frozen_held_out_score_candidate=0.95,
        violation_rate_current=0.04,
        violation_rate_candidate=0.0,
        journal=journal,
    )
    assert rb_drift["rolled_back"] is True
    assert rb_drift["reason"] == "grading.drift_detected"
    assert rb_drift["active_revision"]["id"] == "p-v1"

    # Full run_sleep_cycle integration with optional symbiosoup_hook slot.
    res = sleep_compute.run_sleep_cycle(
        journal=journal,
        queue_briefs=False,
        now=FIXED_NOW,
        live=False,
        memory_pool=mems,
        memory_query_embedding=[1.0, 0.0],
        audit_receipts=[good_receipt],
        malt_dag=dag,
        malt_reward=1.0,
        friction_events=[{"signature": "drift_spike"}, {"signature": "drift_spike"}],
        open_deficits=[{"deficit_id": "d1", "function": "autonomy", "failure_signature": "drift"}],
        symbiosoup_hook=lambda **kw: {"status": "stubbed", "live": kw["live"], "authority_created": False},
    )
    assert res.live is False
    assert res.authority_created is False
    assert res.consolidation["symbiosoup"]["status"] == "stubbed"
    assert res.consolidation["friction_deficit_mining"]["top_friction"][0]["count"] == 2


def test_iter2_epistemic_tom_key_redaction_escapes_and_symlink_ancestors(tmp_path: Path):
    secret = "MYCANARYTOKEN99"
    # Escaped and partial-percent-encoded secret dict keys MUST NOT echo verbatim in exception message/locations.
    escaped_key = "".join(f"\\u{ord(ch):04x}" for ch in secret)
    partial_pct_key = "MYCANARY%54OKEN99"
    for bad_payload, forbidden_sub in (
        ({escaped_key: secret}, escaped_key[:48]),
        ({partial_pct_key: secret}, partial_pct_key),
    ):
        with pytest.raises(epistemic_tom.CanaryLeakError) as exc_info:
            epistemic_tom.assert_no_private_leak(bad_payload, [secret], context="iter2-key-probe")
        assert secret not in str(exc_info.value)
        assert forbidden_sub not in str(exc_info.value)
        assert all(forbidden_sub not in loc for loc in exc_info.value.locations)

    # URL-of-JSON escape, double/quad backslash \u, \UXXXXXXXX, and \xXX must all be caught.
    for variant in (
        "%5Cu004d%5Cu0059CANARYTOKEN99",
        r"\\u004d\\u0059\\u0043\\u0041\\u004e\\u0041\\u0052\\u0059\\u0054\\u004f\\u004b\\u0045\\u004e\\u0039\\u0039",
        r"\\\\u004d\\\\u0059CANARYTOKEN99",
        r"\U0000004d\U00000059\U00000043\U00000041\U0000004e\U00000041\U00000052\U00000059\U00000054\U0000004f\U0000004b\U00000045\U0000004e\U00000039\U00000039",
        r"\x4d\x59\x43\x41\x4e\x41\x52\x59\x54\x4f\x4b\x45\x4e\x39\x39",
    ):
        with pytest.raises(epistemic_tom.CanaryLeakError) as exc_var:
            epistemic_tom.assert_no_private_leak({"v": variant}, [secret], context="iter2-esc")
        assert secret not in str(exc_var.value)

    # Symlinked grandparent directory and dangling symlink immediate parent both raise SidecarSecurityError.
    real_gp = tmp_path / "real_gp"
    real_gp.mkdir(mode=0o700)
    gp_sym = tmp_path / "gp_sym"
    gp_sym.symlink_to(real_gp)
    with pytest.raises(epistemic_tom.SidecarSecurityError, match="symlink"):
        epistemic_tom.SealedPrivateStore(gp_sym / "sub" / "sidecar.json").put("s1", 1, {"k": "SECRET-12345"})

    dangling = tmp_path / "dangling_parent"
    dangling.symlink_to(tmp_path / "does_not_exist_target")
    with pytest.raises(epistemic_tom.SidecarSecurityError, match="symlink"):
        epistemic_tom.SealedPrivateStore(dangling / "sidecar.json").put("s1", 1, {"k": "SECRET-12345"})


def test_iter2_genesis_l4_nonempty_binding_and_rejected_stone():
    clean_src = "def f(x):\n    return x + 1\n"
    held = [{"input": 2, "expected": 3}]
    forged = [{"input": 2, "forged_expected": 99}]

    # 1. Empty held_out_cases fails closed with REJECTED stepping stone.
    empty_held = genesis.evaluate_l4_synthesis_gate(
        source=clean_src,
        held_out_cases=[],
        forged_cases=forged,
    )
    assert empty_held["passed"] is False
    assert empty_held["attach_stage"] == "REJECTED"
    assert empty_held["evidence_tier"] == "REJECTED"
    assert empty_held["stepping_stone"]["attach_stage"] == "REJECTED"
    assert empty_held["stepping_stone"]["evidence_tier"] == "REJECTED"
    assert empty_held["stepping_stone"]["disposition"] == "REJECTED_NEGATIVE_RESULT"

    # 2. Empty forged_cases fails closed with REJECTED stepping stone.
    empty_forged = genesis.evaluate_l4_synthesis_gate(
        source=clean_src,
        held_out_cases=held,
        forged_cases=[],
    )
    assert empty_forged["passed"] is False
    assert empty_forged["attach_stage"] == "REJECTED"
    assert empty_forged["stepping_stone"]["attach_stage"] == "REJECTED"
    assert empty_forged["stepping_stone"]["evidence_tier"] == "REJECTED"

    # 3. Decoupled eval lambda rejected on BOTH main path and #570 earlier_builds path.
    eval_fn = lambda x: eval("x + 1")
    main_decoupled = genesis.evaluate_l4_synthesis_gate(
        source=clean_src,
        candidate_fn=eval_fn,
        held_out_cases=held,
        forged_cases=forged,
    )
    assert main_decoupled["passed"] is False
    assert main_decoupled["attach_stage"] == "REJECTED"
    assert main_decoupled["stepping_stone"]["attach_stage"] == "REJECTED"
    assert any("caller_fn_forbidden_name:eval" in r for r in main_decoupled["reasons"])

    closure_eval = (lambda g: lambda x: g("x + 1"))(eval)
    closure_decoupled = genesis.evaluate_l4_synthesis_gate(
        source=clean_src,
        candidate_fn=closure_eval,
        held_out_cases=held,
        forged_cases=forged,
    )
    assert closure_decoupled["passed"] is False

    # Benign source returning 0 cannot pass using decoupled lambda x: x + 1.
    wrong_src = "def f(x):\n    return 0\n"
    mismatch_res = genesis.evaluate_l4_synthesis_gate(
        source=wrong_src,
        candidate_fn=lambda x: x + 1,
        held_out_cases=held,
        forged_cases=forged,
    )
    assert mismatch_res["passed"] is False

    # #570 earlier_builds skips decoupled eval prior AND wrong-source prior.
    prior_skip = genesis.evaluate_l4_synthesis_gate(
        source="import os\ndef bad(x):\n    return 0\n",
        candidate_fn=None,
        earlier_builds=[
            {"deficit_id": "decoupled-eval", "source": clean_src, "fn": eval_fn},
            {"deficit_id": "decoupled-wrong-src", "source": wrong_src, "fn": lambda x: x + 1},
        ],
        held_out_cases=held,
        forged_cases=forged,
    )
    assert prior_skip["passed"] is False
    assert prior_skip["reused_from"] is None

    # Clean source executes directly via pure-AST binding even with candidate_fn=None.
    clean_direct = genesis.evaluate_l4_synthesis_gate(
        source=clean_src,
        candidate_fn=None,
        held_out_cases=held,
        forged_cases=forged,
    )
    assert clean_direct["passed"] is True
    assert clean_direct["bound_to_source"] is True
    assert clean_direct["attach_stage"] == "CANARY"
    assert clean_direct["stepping_stone"]["attach_stage"] == "CANARY"
    assert clean_direct["stepping_stone"]["evidence_tier"] == "LOCAL_TESTED"


def test_iter3_genesis_ast_dos_guards():
    import time
    from greg.cognition import program_analysis

    blocked_cases = [
        ("pow_1001", "def f(x):\n    return pow(10, 1001)\n"),
        ("pow_huge", "def f(x):\n    return pow(10, 10000000)\n"),
        ("pow_kw_huge", "def f(x):\n    return pow(base=10, exp=1001)\n"),
        ("pow_mod_huge_exp", "def f(x):\n    return pow(2, 10**1000, 97)\n"),
        ("pow_chained", "def f(x):\n    return (10 ** 1000) ** 1000\n"),
        ("pow_augassign", "def f(x):\n    a = 10\n    a **= 1001\n    return a\n"),
        ("lshift_chained", "def f(x):\n    a = 1 << 1024\n    for _ in range(20):\n        a = a << 1024\n    return a\n"),
        ("lshift_augassign", "def f(x):\n    a = 1\n    a <<= 1025\n    return a\n"),
        ("int_mult_squaring", "def f(x):\n    a = 10 ** 500\n    for _ in range(10):\n        a = a * a\n    return a\n"),
        ("factorial_1001", "import math\ndef f(x):\n    return math.factorial(1001)\n"),
        ("factorial_huge", "import math\ndef f(x):\n    return math.factorial(1000000)\n"),
        ("comb_huge", "import math\ndef f(x):\n    return math.comb(1000000, 500000)\n"),
        ("perm_huge", "import math\ndef f(x):\n    return math.perm(1000000, 50)\n"),
        ("math_prod_huge", "import math\ndef f(x):\n    return math.prod(range(1, 5000))\n"),
        ("str_replace_blowup", 'def f(x):\n    s = "a" * 1000\n    for _ in range(12):\n        s = s.replace("a", "aa")\n    return len(s)\n'),
        ("str_mult_huge", 'def f(x):\n    return "a" * 100001\n'),
        ("str_mult_rev", 'def f(x):\n    return 100001 * "a"\n'),
        ("list_mult_huge", "def f(x):\n    return [0] * 100001\n"),
        ("tuple_mult_huge", "def f(x):\n    return (0,) * 100001\n"),
        ("bytes_huge", "def f(x):\n    return bytes(100001)\n"),
        ("str_doubling_loop", 'def f(x):\n    s = "a" * 100\n    for _ in range(20):\n        s = s + s\n    return len(s)\n'),
        ("str_doubling_aug", 'def f(x):\n    s = "a" * 100\n    for _ in range(20):\n        s += s\n    return len(s)\n'),
        ("str_join_blowup", 'def f(x):\n    return ("a" * 1000).join(["x"] * 200)\n'),
        ("list_extend_blowup", "def f(x):\n    a = [1]\n    for _ in range(20):\n        a.extend(a)\n    return len(a)\n"),
        ("fstring_doubling", 'def f(x):\n    s = "a" * 100\n    for _ in range(20):\n        s = f"{s}{s}"\n    return len(s)\n'),
        ("range_huge_sum", "def f(x):\n    return sum(range(100000000))\n"),
        ("range_huge_list", "def f(x):\n    return list(range(100001))\n"),
        ("range_huge_tuple", "def f(x):\n    return tuple(range(100001))\n"),
        ("range_huge_set", "def f(x):\n    return set(range(100001))\n"),
        ("itertools_repeat_huge", "import itertools\ndef f(x):\n    return list(itertools.repeat(1, 100001))\n"),
        ("itertools_repeat_inf", "import itertools\ndef f(x):\n    return sum(itertools.repeat(1))\n"),
        ("itertools_count_list", "import itertools\ndef f(x):\n    return list(itertools.count())\n"),
        ("deque_repeat_inf", "import collections, itertools\ndef f(x):\n    return collections.deque(itertools.repeat(1))\n"),
        ("set_union_inf", "import itertools\ndef f(x):\n    return set().union(itertools.repeat(1))\n"),
        ("frozenset_diff_inf", "import itertools\ndef f(x):\n    return frozenset().difference(itertools.repeat(1))\n"),
        ("redos_nested", 'import re\ndef f(x):\n    return re.match("(a+)+b", "a" * 40 + "c")\n'),
        ("redos_branch", 'import re\ndef f(x):\n    return re.match("(a|aa)+b", "a" * 40 + "c")\n'),
        ("redos_backref", 'import re\ndef f(x):\n    return re.match(r"(a+)\\1+b", "a" * 40 + "c")\n'),
        ("redos_compiled", 'import re\ndef f(x):\n    p = re.compile("(a+)+b")\n    return p.match("a" * 40 + "c")\n'),
        ("redos_consec", 'import re\ndef f(x):\n    return re.match("a*a*a*b", "a" * 40 + "c")\n'),
        ("redos_big_input", 'import re\ndef f(x):\n    return re.match("a+", "a" * 10001)\n'),
    ]
    for name, src in blocked_cases:
        fn, _, err = genesis._compile_audited_source(src, program_analysis)
        assert err is None, (name, err)
        t0 = time.perf_counter()
        with pytest.raises(ValueError):
            fn(1)
        assert time.perf_counter() - t0 < 0.1, name

    # Safe modular pow, small factorial, and safe compiled/uncompiled regexes remain operational.
    mod_fn, _, err = genesis._compile_audited_source("def f(x):\n    return pow(2, 10**9, 97)\n", program_analysis)
    assert err is None and mod_fn(1) == 61

    fac_fn, _, err = genesis._compile_audited_source("import math\ndef f(x):\n    return math.factorial(10)\n", program_analysis)
    assert err is None and fac_fn(1) == 3628800

    re_fn, _, err = genesis._compile_audited_source(
        'import re\ndef f(x):\n    p = re.compile(r"^\\d{4}-\\d{2}-\\d{2}$")\n    return bool(p.match(x)) and bool(re.match(p, x))\n',
        program_analysis,
    )
    assert err is None and re_fn("2026-12-25") is True and re_fn("bad") is False

    # Gate integration: pow_huge fails closed as REJECTED rather than hanging.
    gate_res = genesis.evaluate_l4_synthesis_gate(
        source="def f(x):\n    return pow(10, 10000000)\n",
        held_out_cases=[{"input": 1, "expected": 1}],
        forged_cases=[{"input": 1, "forged_expected": 0}],
    )
    assert gate_res["passed"] is False
    assert gate_res["attach_stage"] == "REJECTED"
    assert any("ValueError" in r for r in gate_res["reasons"])


def test_iter4_genesis_subprocess_isolation_and_subpattern_guard():
    import time
    from greg.cognition import program_analysis

    # 1. SUBPATTERN consec_unbounded propagation blocks ReDoS immediately even via direct AST compile.
    for name, src in (
        ("subpattern_plus", 'import re\ndef f(x):\n    return bool(re.match("(a+)(a+)(a+)(a+)(a+)(a+)b", "a" * 80 + "c"))\n'),
        ("subpattern_star", 'import re\ndef f(x):\n    return bool(re.match("(a*)(a*)(a*)(a*)(a*)(a*)b", "a" * 80 + "c"))\n'),
    ):
        fn, _, err = genesis._compile_audited_source(src, program_analysis)
        assert err is None, (name, err)
        t0 = time.perf_counter()
        with pytest.raises(ValueError, match="consecutive unbounded"):
            fn(1)
        assert time.perf_counter() - t0 < 0.1, name

    # 2. PA failure must NOT execute held_out_cases / forged_cases (fail closed immediately).
    pa_fail_os = genesis.evaluate_l4_synthesis_gate(
        source="import os\ndef f(x):\n    return os.listdir('.')\n",
        held_out_cases=[{"input": 1, "expected": 1}],
        forged_cases=[{"input": 1, "forged_expected": 0}],
    )
    assert pa_fail_os["passed"] is False
    assert pa_fail_os["bound_to_source"] is False
    assert pa_fail_os["attach_stage"] == "REJECTED"
    assert pa_fail_os["evidence_tier"] == "REJECTED"
    assert pa_fail_os["reasons"] == ["program_analysis_gate_failed", "disallowed_import:os"]

    pa_fail_mod = genesis.evaluate_l4_synthesis_gate(
        source='def f(x):\n    return "%100000000s%100000000s" % ("a", "b")\n',
        held_out_cases=[{"input": 1, "expected": 1}],
        forged_cases=[{"input": 1, "forged_expected": 0}],
    )
    assert pa_fail_mod["passed"] is False
    assert pa_fail_mod["bound_to_source"] is False
    assert pa_fail_mod["reasons"] == ["program_analysis_gate_failed"]

    # 3. Hermetic subprocess isolation bounds every cw3_4 B2 hang/OOM class cleanly in < 2.5s.
    isolated_dos_cases = [
        ("str_mod_printf_tuple", 'def f(x):\n    return "%100000000s%100000000s" % ("a", "b")\n'),
        ("in_itertools_repeat", 'import itertools\ndef f(x):\n    return 1 in itertools.repeat(2)\n'),
        ("list_mul_in_comp", 'def f(x):\n    return len([[0] * 100000 for _ in range(1000)])\n'),
        ("struct_pack_huge", 'import struct\ndef f(x):\n    return len(struct.pack("1000000000s", b"a"))\n'),
        ("array_mult_1e8", 'import array\ndef f(x):\n    return len(array.array("d", [1.0]) * 100000000)\n'),
        ("module_assign_repeat", 'import itertools\nX = 1 in itertools.repeat(2)\ndef f(x):\n    return x\n'),
    ]
    for name, src in isolated_dos_cases:
        t0 = time.perf_counter()
        res = genesis.evaluate_l4_synthesis_gate(
            source=src,
            held_out_cases=[{"input": 1, "expected": 1}],
            forged_cases=[{"input": 1, "forged_expected": 0}],
        )
        dt = time.perf_counter() - t0
        assert dt < 2.5, (name, dt)
        assert res["passed"] is False, (name, res)
        assert res["attach_stage"] == "REJECTED", (name, res)
        assert res["evidence_tier"] == "REJECTED", (name, res)
        assert res["authority_created"] is False, (name, res)

    # 4. Tagged JSON round-trip preserves tuples/bytes/sets across subprocess boundary.
    tuple_ok = genesis.evaluate_l4_synthesis_gate(
        source="def f(p):\n    return (p[1], p[0])\n",
        held_out_cases=[{"input": (1, 2), "expected": (2, 1)}],
        forged_cases=[{"input": (1, 2), "forged_expected": [2, 1]}],
    )
    assert tuple_ok["passed"] is True
    assert tuple_ok["bound_to_source"] is True
    assert tuple_ok["attach_stage"] == "CANARY"
    assert tuple_ok["authority_created"] is False
