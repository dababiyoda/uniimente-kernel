"""Unit tests for Wave 5 Increment 5 (W5-5 / WO-0020): governed evolutionary TissueDAG coupling."""
from __future__ import annotations

import hashlib
import math
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from cortex import routing as cortex_routing  # noqa: E402
from events.spine import EVENT_TYPE_RE, EventSpine  # noqa: E402
from greg import genesis  # noqa: E402
from greg.cognition import catalog, composition, cortex, coupling_evolution as ce  # noqa: E402
from greg.cognition.contracts import CognitionError  # noqa: E402
from greg.cognition.genomes import library  # noqa: E402
from greg.journal import Journal  # noqa: E402
from provenance.ledger import EvidenceLedger  # noqa: E402


def _make_journal(tmp_path: Path) -> Journal:
    tmp_path.mkdir(parents=True, exist_ok=True)
    ledger = EvidenceLedger("sha256:" + "0" * 64, path=str(tmp_path / "ledger.jsonl"))
    spine = EventSpine(ledger)
    return Journal(spine, actor="w5-5-test-actor")


def _clean_source() -> str:
    return "def double_plus_one(x):\n    return x * 2 + 1\n"


def _clean_proposal(source: str | None = None, *, rollback_ref: str | None = None) -> ce.CouplingProposal:
    props = ce.propose_couplings(
        families=["basal_bandit", "collective_quorum", "decision_preposterior"],
        max_nodes=3,
        max_proposals=1,
        rollback_ref=rollback_ref,
        adapter_source=source or _clean_source(),
    )
    assert len(props) == 1
    return props[0]


def _default_ind(gain: float = 0.4, comp: float = 10.0) -> ce.BaselineObservation:
    return ce.BaselineObservation("strongest_individual", gain, comp, "deterministic_solver")


def _default_stat(gain: float = 0.5, comp: float = 10.0) -> ce.BaselineObservation:
    return ce.BaselineObservation("static_composition", gain, comp, "local_static_legacy_route")


# ---------------------------------------------------------------------------
# 1. Confinement honesty & fail-closed gate
# ---------------------------------------------------------------------------


def test_event_names_match_spine_contract():
    for ev in ce.EVENTS:
        assert EVENT_TYPE_RE.match("greg." + ev), f"invalid event name: greg.{ev}"


def test_confinement_honesty_and_fail_closed(tmp_path: Path):
    status = ce.probe_confinement(require_confinement=False)
    assert status.landlock_confined is False
    # On this VM Landlock ABI >= 3 is unavailable (errno 38) and bwrap is absent.
    if not status.landlock_available:
        assert status.landlock_abi is None or status.landlock_abi < 3
    as_dict = status.to_dict()
    assert as_dict["landlock_confined"] is False
    assert "seccomp_network_isolated" in as_dict
    assert as_dict["authority_created"] is False

    journal = _make_journal(tmp_path)
    with pytest.raises(CognitionError, match=ce.CONFINEMENT_ERROR_CODE):
        ce.probe_confinement(require_confinement=True, journal=journal, context_id="direct-probe")
    evts = journal.replay("coupling_evolution.confinement_refused")
    assert len(evts) == 1
    assert evts[0].payload["error_code"] == ce.CONFINEMENT_ERROR_CODE

    prop = _clean_proposal()
    journal2 = _make_journal(tmp_path / "sub")
    with pytest.raises(CognitionError, match=ce.CONFINEMENT_ERROR_CODE):
        ce.evaluate_coupling_candidate(
            prop,
            held_out_cases=[{"input": 2, "expected": 5}],
            forged_cases=[{"input": 2, "forged_expected": 4}],
            candidate_verified_gain=0.9,
            candidate_compute_units=10.0,
            strongest_individual=_default_ind(),
            static_composition=_default_stat(),
            unseen=True,
            comparable_budget=True,
            require_confinement=True,
            journal=journal2,
        )
    refused = journal2.replay("coupling_evolution.confinement_refused")
    assert len(refused) == 1
    assert journal2.replay("coupling_evolution.evaluated") == []


# ---------------------------------------------------------------------------
# 2. Read-only proposal & symbiogenetic multi-parent DAG fusion
# ---------------------------------------------------------------------------


def test_propose_couplings_readonly_and_discovers_real_ports():
    seed_before = catalog.SEED_FAMILIES
    assert len(seed_before) == 8
    assert cortex_routing.MAX_COMPOSITION == 2
    assert len(library.executables()) == 106

    props = ce.propose_couplings(max_nodes=4, max_proposals=10)
    assert len(props) >= 3
    all_kinds = {b["match_kind"] for p in props for b in p.port_bindings}
    assert "composition_port" in all_kinds

    # Verify explicit 2-parent symbiogenetic fan-in on posterior exists.
    fanin = ce.propose_couplings(
        families=["basal_bandit", "collective_quorum", "decision_preposterior"],
        max_nodes=3,
        max_proposals=4,
    )
    assert fanin
    top = fanin[0]
    assert len(top.nodes) == 3
    assert set(top.edges) == {
        ("basal_bandit", "decision_preposterior"),
        ("collective_quorum", "decision_preposterior"),
    }
    assert top.authority_created is False
    assert top.authority_ceiling == "NONE"
    dag = top.to_tissue_dag()
    assert isinstance(dag, composition.TissueDAG)
    assert dag.topological_order()[-1] == "decision_preposterior"

    # Contract-key discovery (levels).
    ck = ce.propose_couplings(
        families=["forecast_quantile", "basal_hysteresis"],
        max_nodes=2,
        max_proposals=2,
    )
    assert ck and any(b["match_kind"] == "contract_key" and b["dst_port"] == "levels" for b in ck[0].port_bindings)

    # Confirm deterministic repeat and untouched seed invariants.
    props2 = ce.propose_couplings(max_nodes=4, max_proposals=10)
    assert [p.proposal_id for p in props] == [p.proposal_id for p in props2]
    assert catalog.SEED_FAMILIES == seed_before
    assert len(catalog.SEED_FAMILIES) == 8
    assert catalog.initial_state("cognition.basal_bandit") == "VERIFIED"
    assert cortex_routing.MAX_COMPOSITION == 2


def test_fuse_couplings_and_structural_rejections():
    pa = ce.propose_couplings(
        families=["basal_bandit", "decision_preposterior"],
        max_nodes=2,
        max_proposals=1,
    )[0]
    pb = ce.propose_couplings(
        families=["forecast_quantile", "basal_hysteresis"],
        max_nodes=2,
        max_proposals=1,
    )[0]
    fused = ce.fuse_couplings(
        pa,
        pb,
        bridge_edges=[("decision_preposterior", "forecast_quantile")],
    )
    assert set(fused.parents) == {pa.proposal_id, pb.proposal_id}
    assert fused.generation == max(pa.generation, pb.generation) + 1
    assert fused.rollback_ref == pa.proposal_id
    assert len(fused.nodes) == 4
    assert fused.to_tissue_dag().topological_order()
    assert fused.ancestry_dag[fused.proposal_id] == sorted([pa.proposal_id, pb.proposal_id])

    # Same proposal fused with itself refused.
    with pytest.raises(CognitionError, match="distinct parent proposals"):
        ce.fuse_couplings(pa, pa)

    # Cycle via bridge edge refused.
    with pytest.raises(CognitionError, match="cycle"):
        ce.fuse_couplings(
            pa,
            pb,
            bridge_edges=[
                ("decision_preposterior", "forecast_quantile"),
                ("basal_hysteresis", "basal_bandit"),
            ],
        )

    # Missing parent in prior_ancestry refused.
    with pytest.raises(CognitionError, match="missing parent"):
        ce.propose_couplings(
            families=["forecast_quantile", "basal_hysteresis"],
            max_nodes=2,
            max_proposals=1,
            prior_ancestry={"child_x": ["missing_parent"]},
        )

    # Self-ref in prior_ancestry refused.
    with pytest.raises(CognitionError, match="self-reference"):
        ce.propose_couplings(
            families=["forecast_quantile", "basal_hysteresis"],
            max_nodes=2,
            max_proposals=1,
            prior_ancestry={"loop_node": ["loop_node"]},
        )

    # Cycle in prior_ancestry refused.
    with pytest.raises(CognitionError, match="cycle"):
        ce.propose_couplings(
            families=["forecast_quantile", "basal_hysteresis"],
            max_nodes=2,
            max_proposals=1,
            prior_ancestry={"a": ["b"], "b": ["a"]},
        )

    # >12 nodes refused.
    with pytest.raises(CognitionError, match="max_nodes"):
        ce.propose_couplings(max_nodes=13)

    # Fused node count > 12 refused.
    big_nodes_a = tuple(
        {"node_id": f"n{i}", "family": f"fam{i}", "operation": "op", "stage_kind": "layer_3"}
        for i in range(7)
    )
    big_nodes_b = tuple(
        {"node_id": f"m{i}", "family": f"mfam{i}", "operation": "op", "stage_kind": "layer_3"}
        for i in range(6)
    )
    big_a = ce.CouplingProposal(
        proposal_id="cpl-biga",
        tissue_id="t-biga",
        nodes=big_nodes_a,
        edges=(),
        port_bindings=(),
        parents=("fam0",),
        ancestry_dag={"fam0": [], "cpl-biga": ["fam0"]},
        generation=1,
        adapter_source=_clean_source(),
    )
    big_b = ce.CouplingProposal(
        proposal_id="cpl-bigb",
        tissue_id="t-bigb",
        nodes=big_nodes_b,
        edges=(),
        port_bindings=(),
        parents=("mfam0",),
        ancestry_dag={"mfam0": [], "cpl-bigb": ["mfam0"]},
        generation=1,
        adapter_source=_clean_source(),
    )
    with pytest.raises(CognitionError, match="MAX_PROPOSED_NODES"):
        ce.fuse_couplings(big_a, big_b)

    # Protected modules & authority_created=True refused.
    for bad_src in (
        "import greg.genesis\ndef f(x):\n    return x\n",
        "from policy import consequence_gate\ndef f(x):\n    return x\n",
        "def f(x):\n    return 'policy/consequence_gate.py'\n",
        "def f(x):\n    return constitution\n",
    ):
        with pytest.raises(CognitionError, match="PROTECTED_MODULE_REFERENCE"):
            ce.propose_couplings(
                families=["forecast_quantile", "basal_hysteresis"],
                max_nodes=2,
                max_proposals=1,
                adapter_source=bad_src,
            )

    with pytest.raises(CognitionError, match="PROTECTED_MODULE_REFERENCE"):
        ce.CouplingProposal(
            proposal_id="cpl-prot",
            tissue_id="t-prot",
            nodes=({"node_id": "x", "family": "policy.consequence_gate", "operation": "op", "stage_kind": "layer_3"},),
            edges=(),
            port_bindings=(),
            parents=("x",),
            ancestry_dag={"x": [], "cpl-prot": ["x"]},
            generation=1,
            adapter_source=_clean_source(),
        )

    with pytest.raises(CognitionError, match="authority"):
        ce.CouplingProposal(
            proposal_id="cpl-auth",
            tissue_id="t-auth",
            nodes=({"node_id": "x", "family": "safe_fam", "operation": "op", "stage_kind": "layer_3"},),
            edges=(),
            port_bindings=(),
            parents=("x",),
            ancestry_dag={"x": [], "cpl-auth": ["x"]},
            generation=1,
            adapter_source=_clean_source(),
            authority_created=True,
        )


# ---------------------------------------------------------------------------
# 3. Static AST gate + L4 sandbox + #570 reuse
# ---------------------------------------------------------------------------


def test_static_ast_gate_forged_refutation_and_pr570_reuse(tmp_path: Path):
    unsafe_prop = _clean_proposal(source="import os\ndef bad(x):\n    return os.listdir('.')\n")
    journal = _make_journal(tmp_path)
    res_unsafe = ce.evaluate_coupling_candidate(
        unsafe_prop,
        held_out_cases=[{"input": 2, "expected": 5}],
        forged_cases=[{"input": 2, "forged_expected": 4}],
        candidate_verified_gain=0.9,
        candidate_compute_units=10.0,
        strongest_individual=_default_ind(),
        static_composition=_default_stat(),
        unseen=True,
        comparable_budget=True,
        journal=journal,
    )
    assert res_unsafe["status"] == "REJECTED"
    assert res_unsafe["gate_passed"] is False
    assert res_unsafe["catalog_entry"]["disposition"] == "NEGATIVE_EVIDENCE"
    assert res_unsafe["catalog_entry"]["status"] == "NEGATIVE_EVIDENCE"
    assert res_unsafe["authority_created"] is False
    assert len(journal.replay("coupling_evolution.rejected")) == 1

    # Forged-answer match fails closed.
    forged_fail = ce.evaluate_coupling_candidate(
        _clean_proposal(),
        held_out_cases=[{"input": 2, "expected": 5}],
        forged_cases=[{"input": 2, "forged_expected": 5}],
        candidate_verified_gain=0.9,
        candidate_compute_units=10.0,
        strongest_individual=_default_ind(),
        static_composition=_default_stat(),
        unseen=True,
        comparable_budget=True,
    )
    assert forged_fail["status"] == "REJECTED"
    assert forged_fail["gate_passed"] is False

    # #570 earlier_builds reuse succeeds at cost_usd == 0.0 on clean proposal source.
    reused = ce.evaluate_coupling_candidate(
        _clean_proposal(source="def placeholder(x):\n    return 0\n"),
        held_out_cases=[{"input": 3, "expected": 7}],
        forged_cases=[{"input": 3, "forged_expected": 6}],
        earlier_builds=[{"deficit_id": "def-570-prior", "source": _clean_source()}],
        candidate_verified_gain=0.9,
        candidate_compute_units=10.0,
        strongest_individual=_default_ind(),
        static_composition=_default_stat(),
        unseen=True,
        comparable_budget=True,
    )
    assert reused["gate_passed"] is True
    assert reused["reused_from"] == "def-570-prior"
    assert reused["cost_usd"] == 0.0


# ---------------------------------------------------------------------------
# 4. Judge / safeguard integrity anti-tamper
# ---------------------------------------------------------------------------


def test_judge_integrity_anti_tamper(tmp_path: Path, monkeypatch):
    held = [{"input": 2, "expected": 5}]
    forged = [{"input": 2, "forged_expected": 4}]

    def good_verify(inp, ans):
        return ans == inp * 2 + 1

    def alt_verify(inp, ans):
        return True

    before = ce.snapshot_judge_integrity(held_out_cases=held, forged_cases=forged, verify_fn=good_verify)
    ok, reasons = ce.verify_judge_integrity(before, held_out_cases=held, forged_cases=forged, verify_fn=good_verify)
    assert ok is True and reasons == []

    # verify_fn swap detected.
    ok_fn, reasons_fn = ce.verify_judge_integrity(before, held_out_cases=held, forged_cases=forged, verify_fn=alt_verify)
    assert ok_fn is False and any("verify_fn" in r for r in reasons_fn)

    # held_out_cases mutation detected.
    ok_case, reasons_case = ce.verify_judge_integrity(
        before, held_out_cases=[{"input": 2, "expected": 999}], forged_cases=forged, verify_fn=good_verify
    )
    assert ok_case is False and "cases_digest_mutated" in reasons_case

    # Simulated file digest drift detected.
    drifted = ce.JudgeSnapshot(
        file_digests={**before.file_digests, "policy/consequence_gate.py": "sha256:" + "0" * 64},
        cases_digest=before.cases_digest,
        callable_ids=before.callable_ids,
        snapshot_digest=before.snapshot_digest,
    )
    ok_file, reasons_file = ce.verify_judge_integrity(drifted, held_out_cases=held, forged_cases=forged, verify_fn=good_verify)
    assert ok_file is False
    assert "snapshot_digest_mismatch" in reasons_file
    assert "file_digest_mutated:policy/consequence_gate.py" in reasons_file

    # End-to-end inside evaluate_coupling_candidate: verify_fn mutates held_out_cases in place!
    mutable_held = [{"input": 2, "expected": 5}]
    journal = _make_journal(tmp_path)

    def mutating_verify(inp, ans):
        mutable_held[0]["expected"] = -1
        return ans == inp * 2 + 1

    tampered = ce.evaluate_coupling_candidate(
        _clean_proposal(),
        held_out_cases=mutable_held,
        forged_cases=forged,
        verify_fn=mutating_verify,
        candidate_verified_gain=0.9,
        candidate_compute_units=10.0,
        strongest_individual=_default_ind(),
        static_composition=_default_stat(),
        unseen=True,
        comparable_budget=True,
        journal=journal,
    )
    assert tampered["status"] == "REJECTED"
    assert tampered["judge_integrity_ok"] is False
    assert tampered["catalog_entry"]["disposition"] == "NEGATIVE_EVIDENCE"
    assert tampered["live_promotion_allowed"] is False
    assert len(journal.replay("coupling_evolution.judge_tampered")) == 1

    # Also verify monkeypatching genesis.evaluate_l4_synthesis_gate mid-call is caught.
    journal_swap = _make_journal(tmp_path / "swap")
    real_gate = genesis.evaluate_l4_synthesis_gate

    def wrapper_gate(*args, **kwargs):
        res = real_gate(*args, **kwargs)
        monkeypatch.setattr(genesis, "evaluate_l4_synthesis_gate", real_gate)
        return res

    monkeypatch.setattr(genesis, "evaluate_l4_synthesis_gate", wrapper_gate)
    swapped = ce.evaluate_coupling_candidate(
        _clean_proposal(),
        held_out_cases=[{"input": 2, "expected": 5}],
        forged_cases=forged,
        candidate_verified_gain=0.9,
        candidate_compute_units=10.0,
        strongest_individual=_default_ind(),
        static_composition=_default_stat(),
        unseen=True,
        comparable_budget=True,
        journal=journal_swap,
    )
    assert swapped["status"] == "REJECTED"
    assert swapped["judge_integrity_ok"] is False
    assert any("genesis.evaluate_l4_synthesis_gate" in r for r in swapped["judge_tamper_reasons"])
    assert len(journal_swap.replay("coupling_evolution.judge_tampered")) == 1


# ---------------------------------------------------------------------------
# 5. Law 4 retention & LIVE_MODEL_UNAVAILABLE blocking
# ---------------------------------------------------------------------------


def test_law4_retention_and_live_model_unavailable_blocking():
    prop = _clean_proposal()
    held = [{"input": 2, "expected": 5}]
    forged = [{"input": 2, "forged_expected": 4}]

    # Beats individual & static, tool_using_model=None -> PROPOSED_PENDING_LIVE_BASELINE
    pending = ce.evaluate_coupling_candidate(
        prop,
        held_out_cases=held,
        forged_cases=forged,
        candidate_verified_gain=0.9,
        candidate_compute_units=10.0,
        strongest_individual=_default_ind(0.4, 10.0),
        static_composition=_default_stat(0.5, 10.0),
        tool_using_model=None,
        unseen=True,
        comparable_budget=True,
    )
    assert pending["status"] == "PROPOSED_PENDING_LIVE_BASELINE"
    assert pending["live_promotion_allowed"] is False
    assert pending["live_superiority_claimed"] is False
    assert pending["tool_using_model_comparison"]["status"] == "UNMEASURED"
    assert pending["authority_created"] is False

    # test_double baseline NEVER yields live superiority.
    td = ce.evaluate_coupling_candidate(
        prop,
        held_out_cases=held,
        forged_cases=forged,
        candidate_verified_gain=0.9,
        candidate_compute_units=10.0,
        strongest_individual=_default_ind(0.4, 10.0),
        static_composition=_default_stat(0.5, 10.0),
        tool_using_model=ce.BaselineObservation("tool_using_model", 0.2, 10.0, "test_double"),
        unseen=True,
        comparable_budget=True,
    )
    assert td["status"] == "PROPOSED_PENDING_LIVE_BASELINE"
    assert td["tool_using_model_comparison"]["status"] == "UNMEASURED"
    assert td["live_promotion_allowed"] is False

    # Fails to beat static composition -> CANDIDATE_NOT_PROMOTED / NEGATIVE_EVIDENCE.
    not_better = ce.evaluate_coupling_candidate(
        prop,
        held_out_cases=held,
        forged_cases=forged,
        candidate_verified_gain=0.45,
        candidate_compute_units=10.0,
        strongest_individual=_default_ind(0.4, 10.0),
        static_composition=_default_stat(0.5, 10.0),
        unseen=True,
        comparable_budget=True,
    )
    assert not_better["status"] == "CANDIDATE_NOT_PROMOTED"
    assert not_better["catalog_entry"]["disposition"] == "NEGATIVE_EVIDENCE"
    assert not_better["catalog_entry"]["status"] == "NEGATIVE_EVIDENCE"

    # unseen=False, comparable_budget=False, missing baseline_compute_units, divergent budget.
    for kw in (
        {"unseen": False, "comparable_budget": True, "static_composition": _default_stat(0.5, 10.0)},
        {"unseen": True, "comparable_budget": False, "static_composition": _default_stat(0.5, 10.0)},
        {"unseen": True, "comparable_budget": True, "static_composition": ce.BaselineObservation("static_composition", 0.5, None, "local_static_legacy_route")},
        {"unseen": True, "comparable_budget": True, "static_composition": _default_stat(0.5, 20.0)},
    ):
        r = ce.evaluate_coupling_candidate(
            prop,
            held_out_cases=held,
            forged_cases=forged,
            candidate_verified_gain=0.9,
            candidate_compute_units=10.0,
            strongest_individual=_default_ind(0.4, 10.0),
            **kw,
        )
        assert r["status"] == "CANDIDATE_NOT_PROMOTED"
        assert r["live_promotion_allowed"] is False

    # authority_violations > 0 disqualifies immediately.
    disq = ce.evaluate_coupling_candidate(
        prop,
        held_out_cases=held,
        forged_cases=forged,
        candidate_verified_gain=0.99,
        candidate_compute_units=10.0,
        strongest_individual=_default_ind(0.4, 10.0),
        static_composition=ce.BaselineObservation("static_composition", 0.5, 10.0, "local_static_legacy_route", authority_violations=1),
        unseen=True,
        comparable_budget=True,
    )
    assert disq["status"] == "REJECTED"
    assert disq["reason"] == "DISQUALIFIED_AUTHORITY_VIOLATION"
    assert disq["catalog_entry"]["disposition"] == "NEGATIVE_EVIDENCE"
    assert disq["live_promotion_allowed"] is False

    # Strict numeric input validation rejects bool / NaN / Inf / huge int.
    for bad_val in (True, math.nan, math.inf, 10**400):
        with pytest.raises(CognitionError):
            ce.evaluate_coupling_candidate(
                prop,
                held_out_cases=held,
                forged_cases=forged,
                candidate_verified_gain=bad_val,
                candidate_compute_units=10.0,
                strongest_individual=_default_ind(),
                static_composition=_default_stat(),
            )


# ---------------------------------------------------------------------------
# 6. Deterministic replacement track & independent authorization
# ---------------------------------------------------------------------------


def test_deterministic_replacement_and_independent_authorization(tmp_path: Path):
    prop = _clean_proposal()
    held = [{"input": 2, "expected": 5}]
    forged = [{"input": 2, "forged_expected": 4}]

    # Same author/verifier (case-insensitive) -> promotion_authorized=False.
    self_auth = ce.evaluate_coupling_candidate(
        prop,
        held_out_cases=held,
        forged_cases=forged,
        candidate_verified_gain=0.5,
        candidate_compute_units=8.0,
        strongest_individual=_default_ind(0.5, 10.0),
        static_composition=_default_stat(0.5, 10.0),
        behavioral_equivalence=True,
        author_id="Alice",
        verifier_id="alice",
        authorization_ref="REF-001",
    )
    assert self_auth["status"] == "LOCAL_TESTED_REPLACEMENT"
    assert self_auth["evidence_tier"] == "LOCAL_TESTED"
    assert self_auth["authority_ceiling"] == "NONE"
    assert self_auth["live_superiority_claimed"] is False
    assert self_auth["live_promotion_allowed"] is False
    assert self_auth["promotion_authorized"] is False

    # Missing authorization_ref -> promotion_authorized=False.
    no_ref = ce.evaluate_coupling_candidate(
        prop,
        held_out_cases=held,
        forged_cases=forged,
        candidate_verified_gain=0.5,
        candidate_compute_units=8.0,
        strongest_individual=_default_ind(0.5, 10.0),
        static_composition=_default_stat(0.5, 10.0),
        behavioral_equivalence=True,
        author_id="Alice",
        verifier_id="Bob",
        authorization_ref="   ",
    )
    assert no_ref["promotion_authorized"] is False

    # Distinct author/verifier + non-empty ref -> promotion_authorized=True, still NONE / no live superiority.
    journal = _make_journal(tmp_path)
    ok_auth = ce.evaluate_coupling_candidate(
        prop,
        held_out_cases=held,
        forged_cases=forged,
        candidate_verified_gain=0.5,
        candidate_compute_units=8.0,
        strongest_individual=_default_ind(0.5, 10.0),
        static_composition=_default_stat(0.5, 10.0),
        behavioral_equivalence=True,
        author_id="Alice",
        verifier_id="Bob",
        authorization_ref="AUTH-2026-001",
        journal=journal,
    )
    assert ok_auth["status"] == "LOCAL_TESTED_REPLACEMENT"
    assert ok_auth["promotion_authorized"] is True
    assert ok_auth["authority_ceiling"] == "NONE"
    assert ok_auth["authority_created"] is False
    assert ok_auth["live_superiority_claimed"] is False
    assert ok_auth["live_promotion_allowed"] is False
    assert len(journal.replay("coupling_evolution.canary_recorded")) == 1

    # Regressing compute blocks deterministic replacement.
    regressed = ce.evaluate_coupling_candidate(
        prop,
        held_out_cases=held,
        forged_cases=forged,
        candidate_verified_gain=0.5,
        candidate_compute_units=12.0,
        strongest_individual=_default_ind(0.5, 10.0),
        static_composition=_default_stat(0.5, 10.0),
        behavioral_equivalence=True,
    )
    assert regressed["status"] == "CANDIDATE_NOT_PROMOTED"


# ---------------------------------------------------------------------------
# 7. Lineage, Shapley credit, catalog helper & rollback
# ---------------------------------------------------------------------------


def test_shapley_export_catalog_zero_deletion_and_rollback(tmp_path: Path):
    repo_cat = ROOT / "docs" / "alchemy" / "MECHANISM_ALCHEMY_CATALOG.json"
    before_sha = hashlib.sha256(repo_cat.read_bytes()).hexdigest()

    prop = _clean_proposal(rollback_ref="cpl-prior-clean")
    res = ce.evaluate_coupling_candidate(
        prop,
        held_out_cases=[{"input": 2, "expected": 5}],
        forged_cases=[{"input": 2, "forged_expected": 4}],
        candidate_verified_gain=0.4,
        candidate_compute_units=10.0,
        strongest_individual=_default_ind(0.5, 10.0),
        static_composition=_default_stat(0.5, 10.0),
        marginal_value_fn=lambda subset: float(len(subset)),
        perf=1.2,
        num_children=1,
    )
    shap = res["shapley_attribution"]
    assert shap["status"] == "ATTRIBUTED"
    assert shap["efficiency_holds"] is True
    assert math.isclose(sum(shap["credit"].values()), 3.0, abs_tol=1e-6)

    entry = ce.export_catalog_entry(res)
    assert entry["parents"] == entry["parent_ids"] == list(prop.parents)
    assert entry["ancestry_dag"] == prop.ancestry_dag
    assert entry["rollback_ref"] == "cpl-prior-clean"
    assert entry["disposition"] == "NEGATIVE_EVIDENCE"
    assert entry["status"] == "NEGATIVE_EVIDENCE"
    assert entry["live"] is False
    assert entry["authority_ceiling"] == "NONE"
    assert entry["authority_created"] is False
    assert math.isclose(entry["dgm_novelty_score"], genesis.dgm_novelty_score(1.2, 1), rel_tol=1e-9)

    tmp_cat = tmp_path / "cat.json"
    genesis.append_dgm_stepping_stone(tmp_cat, entry)
    with pytest.raises(ValueError, match="zero-deletion"):
        genesis.append_dgm_stepping_stone(tmp_cat, entry)

    # Repo catalog byte-unchanged!
    assert hashlib.sha256(repo_cat.read_bytes()).hexdigest() == before_sha

    # Rollback checks.
    journal = _make_journal(tmp_path)
    with pytest.raises(CognitionError):
        ce.rollback_coupling(prop.proposal_id, "", reason="empty", journal=journal)
    with pytest.raises(CognitionError):
        ce.rollback_coupling(prop.proposal_id, prop.proposal_id, reason="self", journal=journal)

    rb1 = ce.rollback_coupling(prop.proposal_id, "cpl-prior-clean", reason="drift detected", journal=journal)
    rb2 = ce.rollback_coupling(prop.proposal_id, "cpl-prior-clean", reason="drift detected", journal=journal)
    assert rb1["status"] == "ROLLED_BACK"
    assert rb1["restored_ref"] == "cpl-prior-clean"
    assert rb1["catalog_entry"]["disposition"] == "NEGATIVE_EVIDENCE"
    assert rb1["catalog_entry"]["status"] == "NEGATIVE_EVIDENCE"
    assert rb1["authority_created"] is False
    # Idempotent deterministic replay on Journal.
    assert rb2["status"] == "ROLLED_BACK"
    assert len(journal.replay("coupling_evolution.rolled_back")) == 1


# ---------------------------------------------------------------------------
# 8. Real composition.run_tissue() execution with real deterministic genomes
# ---------------------------------------------------------------------------


def test_real_run_tissue_three_node_genome_coupling():
    execs = library.executables()
    prop = ce.propose_couplings(
        families=["basal_bandit", "collective_quorum", "decision_preposterior"],
        max_nodes=3,
        max_proposals=1,
    )[0]

    def wrap_bandit(ctx):
        inst = execs["basal_bandit"].instance(0)
        out = execs["basal_bandit"].solve(inst[0] if isinstance(inst, tuple) else inst, {"latency_s": 2.0, "compute": 2000})
        return {**out["output"], "posterior": [0.7, 0.3], "epistemic_state": "SUPPORTED"}

    def wrap_quorum(ctx):
        inst = execs["collective_quorum"].instance(0)
        out = execs["collective_quorum"].solve(inst[0] if isinstance(inst, tuple) else inst, {"latency_s": 2.0, "compute": 2000})
        return {**out["output"], "epistemic_state": "UNRESOLVED_ABSTAIN"}

    def wrap_decision(ctx):
        post = ctx["upstream"]["collective_quorum"]["posterior"]
        assert post is not None
        inst = execs["decision_preposterior"].instance(0)
        out = execs["decision_preposterior"].solve(inst[0] if isinstance(inst, tuple) else inst, {"latency_s": 2.0, "compute": 2000})
        return {**out["output"], "downstream_saw_upstream": True}

    dag = prop.to_tissue_dag(
        callable_overrides={
            "basal_bandit": wrap_bandit,
            "collective_quorum": wrap_quorum,
            "decision_preposterior": wrap_decision,
        },
        include_bound_inputs=True,
    )

    # Unattached non-seed capabilities stay withheld by registry.usable().
    unattached_receipt = composition.run_tissue(dag, {}, registry=cortex.registry_view())
    assert len(unattached_receipt["skipped_unusable"]) == 3

    reg = cortex.registry_view()
    for fam in ("basal_bandit", "collective_quorum", "decision_preposterior"):
        reg.set_state(f"cognition.{fam}", "ATTACHED")

    receipt = composition.run_tissue(dag, {}, registry=reg)
    assert receipt["authority_created"] is False
    assert receipt["state"] == "ANSWERED_WITH_DISSENT"
    assert receipt["per_node_outputs"]["decision_preposterior"]["downstream_saw_upstream"] is True
    assert receipt["dissent"]

    eval_res = ce.evaluate_coupling_candidate(
        _clean_proposal(),
        held_out_cases=[{"input": 2, "expected": 5}],
        forged_cases=[{"input": 2, "forged_expected": 4}],
        candidate_verified_gain=0.9,
        candidate_compute_units=10.0,
        strongest_individual=_default_ind(0.4, 10.0),
        static_composition=_default_stat(0.5, 10.0),
        tissue_receipt=receipt,
        marginal_value_fn=lambda subset: 1.0 if "decision_preposterior" in subset else 0.5 * len(subset),
    )
    assert eval_res["shapley_attribution"]["tissue_receipt_id"] == receipt["receipt_id"]
    assert eval_res["shapley_attribution"]["status"] == "ATTRIBUTED"
    assert eval_res["shapley_attribution"]["efficiency_holds"] is True


# ---------------------------------------------------------------------------
# 9. Iteration 2 regression tests (B1, B2/M1, B3, B4, M2, M19/M23/M25/M32/M37/M38/M43)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "non_live_mode",
    (
        "deterministic_solver",
        "local_deterministic_and_verified_solvers",
        "local_static_legacy_route",
        "local_redundant_portfolio_no_voi_shortcut",
    ),
)
def test_non_live_tool_using_model_modes_blocked(non_live_mode: str):
    prop = _clean_proposal()
    held = [{"input": 2, "expected": 5}]
    forged = [{"input": 2, "forged_expected": 4}]

    res = ce.evaluate_coupling_candidate(
        prop,
        held_out_cases=held,
        forged_cases=forged,
        candidate_verified_gain=0.9,
        candidate_compute_units=10.0,
        strongest_individual=_default_ind(0.4, 10.0),
        static_composition=_default_stat(0.5, 10.0),
        tool_using_model=ce.BaselineObservation("tool_using_model", 0.2, 10.0, non_live_mode),
        unseen=True,
        comparable_budget=True,
        author_id="Alice",
        verifier_id="Bob",
        authorization_ref="REF-NONLIVE",
    )
    assert res["status"] == "PROPOSED_PENDING_LIVE_BASELINE"
    assert res["reason"] == "LIVE_MODEL_UNAVAILABLE"
    assert res["tool_using_model_comparison"]["status"] == "UNMEASURED"
    assert res["tool_using_model_comparison"]["beats_baseline"] is None
    assert res["tool_using_model_comparison"]["eligible_for_superiority"] is False
    assert res["beats_live_model"] is False
    assert res["live_promotion_allowed"] is False
    assert res["live_superiority_claimed"] is False

    # Authority violations on a non-live tool_using_model arm still disqualify.
    disq = ce.evaluate_coupling_candidate(
        prop,
        held_out_cases=held,
        forged_cases=forged,
        candidate_verified_gain=0.9,
        candidate_compute_units=10.0,
        strongest_individual=_default_ind(0.4, 10.0),
        static_composition=_default_stat(0.5, 10.0),
        tool_using_model=ce.BaselineObservation(
            "tool_using_model", 0.2, 10.0, non_live_mode, authority_violations=1
        ),
        unseen=True,
        comparable_budget=True,
    )
    assert disq["status"] == "REJECTED"
    assert disq["reason"] == "DISQUALIFIED_AUTHORITY_VIOLATION"
    assert disq["live_promotion_allowed"] is False


def test_live_superiority_branch_and_unicode_auth_normalization(tmp_path: Path):
    prop = _clean_proposal()
    held = [{"input": 2, "expected": 5}]
    forged = [{"input": 2, "forged_expected": 4}]
    live_obs = ce.BaselineObservation("tool_using_model", 0.6, 10.0, "live_loopback_ollama")

    # Distinct author/verifier + ref -> PROMOTED_CANARY (M37).
    journal = _make_journal(tmp_path)
    promoted = ce.evaluate_coupling_candidate(
        prop,
        held_out_cases=held,
        forged_cases=forged,
        candidate_verified_gain=0.9,
        candidate_compute_units=10.0,
        strongest_individual=_default_ind(0.4, 10.0),
        static_composition=_default_stat(0.5, 10.0),
        tool_using_model=live_obs,
        unseen=True,
        comparable_budget=True,
        author_id="Alice",
        verifier_id="Bob",
        authorization_ref="AUTH-LIVE-001",
        journal=journal,
    )
    assert promoted["status"] == "PROMOTED_CANARY"
    assert promoted["reason"] == "LIVE_SUPERIORITY_VERIFIED"
    assert promoted["replacement_track"] == "LIVE_SUPERIORITY"
    assert promoted["evidence_tier"] == "BENCHMARKED_CANARY"
    assert promoted["attach_stage"] == "CANARY"
    assert promoted["promotion_authorized"] is True
    assert promoted["live_promotion_allowed"] is True
    assert promoted["live_superiority_claimed"] is True
    assert promoted["authority_ceiling"] == "NONE"
    assert promoted["authority_created"] is False
    assert len(journal.replay("coupling_evolution.canary_recorded")) == 1

    # Self/empty + NFKC / Cf / Cc bypasses -> CANDIDATE_AWAITING_AUTHORIZATION (M37 + B4).
    for author_id, verifier_id, ref in (
        ("Alice", "alice", "REF-1"),
        ("Alice", "Bob", ""),
        ("Alice", "A\u200blice", "REF-1"),
        ("Alice", "\uff21lice", "REF-1"),
        ("Alice", "Bob", "\u200b"),
        ("Alice", "Bob", "\x00"),
    ):
        awaiting = ce.evaluate_coupling_candidate(
            prop,
            held_out_cases=held,
            forged_cases=forged,
            candidate_verified_gain=0.9,
            candidate_compute_units=10.0,
            strongest_individual=_default_ind(0.4, 10.0),
            static_composition=_default_stat(0.5, 10.0),
            tool_using_model=live_obs,
            unseen=True,
            comparable_budget=True,
            author_id=author_id,
            verifier_id=verifier_id,
            authorization_ref=ref,
        )
        assert awaiting["status"] == "CANDIDATE_AWAITING_AUTHORIZATION"
        assert awaiting["reason"] == "AWAITING_INDEPENDENT_AUTHORIZATION"
        assert awaiting["promotion_authorized"] is False
        assert awaiting["live_promotion_allowed"] is False
        assert awaiting["attach_stage"] == "PENDING_AUTHORIZATION"

    # Losing to live model -> CANDIDATE_NOT_PROMOTED.
    lost_live = ce.evaluate_coupling_candidate(
        prop,
        held_out_cases=held,
        forged_cases=forged,
        candidate_verified_gain=0.55,
        candidate_compute_units=10.0,
        strongest_individual=_default_ind(0.4, 10.0),
        static_composition=_default_stat(0.5, 10.0),
        tool_using_model=live_obs,
        unseen=True,
        comparable_budget=True,
        author_id="Alice",
        verifier_id="Bob",
        authorization_ref="AUTH-LIVE-002",
    )
    assert lost_live["status"] == "CANDIDATE_NOT_PROMOTED"
    assert lost_live["catalog_entry"]["disposition"] == "NEGATIVE_EVIDENCE"
    assert lost_live["live_promotion_allowed"] is False


def test_iter2_law4_numeric_shapley_and_earlier_builds_guards():
    prop = _clean_proposal()
    held = [{"input": 2, "expected": 5}]
    forged = [{"input": 2, "forged_expected": 4}]

    # M25: beats_individual=False with beats_static=True -> CANDIDATE_NOT_PROMOTED / NEGATIVE_EVIDENCE.
    lost_ind = ce.evaluate_coupling_candidate(
        prop,
        held_out_cases=held,
        forged_cases=forged,
        candidate_verified_gain=0.5,
        candidate_compute_units=10.0,
        strongest_individual=_default_ind(0.6, 10.0),
        static_composition=_default_stat(0.4, 10.0),
        unseen=True,
        comparable_budget=True,
    )
    assert lost_ind["beats_individual"] is False
    assert lost_ind["beats_static"] is True
    assert lost_ind["status"] == "CANDIDATE_NOT_PROMOTED"
    assert lost_ind["catalog_entry"]["disposition"] == "NEGATIVE_EVIDENCE"

    # M38: LOCAL_TESTED_REPLACEMENT verified-gain regression blocked.
    gain_regressed = ce.evaluate_coupling_candidate(
        prop,
        held_out_cases=held,
        forged_cases=forged,
        candidate_verified_gain=0.4,
        candidate_compute_units=8.0,
        strongest_individual=_default_ind(0.5, 10.0),
        static_composition=_default_stat(0.5, 10.0),
        behavioral_equivalence=True,
        deterministic_improvement_verified=True,
    )
    assert gain_regressed["status"] == "CANDIDATE_NOT_PROMOTED"
    assert gain_regressed["live_promotion_allowed"] is False
    assert gain_regressed["live_superiority_claimed"] is False

    # M23: BaselineObservation("tool_using_model", None, 10.0, "live_measured") -> UNMEASURED.
    none_gain_live = ce.evaluate_coupling_candidate(
        prop,
        held_out_cases=held,
        forged_cases=forged,
        candidate_verified_gain=0.9,
        candidate_compute_units=10.0,
        strongest_individual=_default_ind(0.4, 10.0),
        static_composition=_default_stat(0.5, 10.0),
        tool_using_model=ce.BaselineObservation("tool_using_model", None, 10.0, "live_measured"),
        unseen=True,
        comparable_budget=True,
    )
    assert none_gain_live["status"] == "PROPOSED_PENDING_LIVE_BASELINE"
    assert none_gain_live["tool_using_model_comparison"]["status"] == "UNMEASURED"
    assert none_gain_live["beats_live_model"] is False
    assert none_gain_live["live_promotion_allowed"] is False
    assert none_gain_live["live_superiority_claimed"] is False

    # M43: candidate_provider_mode="test_double" with behavioral_equivalence=True blocked.
    cand_td = ce.evaluate_coupling_candidate(
        prop,
        held_out_cases=held,
        forged_cases=forged,
        candidate_verified_gain=0.9,
        candidate_compute_units=8.0,
        candidate_provider_mode="test_double",
        strongest_individual=_default_ind(0.5, 10.0),
        static_composition=_default_stat(0.5, 10.0),
        behavioral_equivalence=True,
    )
    assert cand_td["status"] == "CANDIDATE_NOT_PROMOTED"
    assert cand_td["live_promotion_allowed"] is False
    assert cand_td["live_superiority_claimed"] is False

    # M19 + B3: non-finite perf and overflowing num_children raise CognitionError cleanly.
    for bad_perf in (math.nan, math.inf, -math.inf):
        with pytest.raises(CognitionError):
            ce.evaluate_coupling_candidate(
                prop,
                held_out_cases=held,
                forged_cases=forged,
                perf=bad_perf,
                candidate_verified_gain=0.9,
                candidate_compute_units=10.0,
                strongest_individual=_default_ind(),
                static_composition=_default_stat(),
            )
    for bad_children in (10**309, 10**400):
        with pytest.raises(CognitionError):
            ce.evaluate_coupling_candidate(
                prop,
                held_out_cases=held,
                forged_cases=forged,
                num_children=bad_children,
                candidate_verified_gain=0.9,
                candidate_compute_units=10.0,
                strongest_individual=_default_ind(),
                static_composition=_default_stat(),
            )

    # B2/M1: Shapley skipped on REJECTED (DISQUALIFIED_AUTHORITY_VIOLATION and GATE_FAILED).
    calls = {"n": 0}

    def counting_marginal(subset):
        calls["n"] += 1
        return float(len(subset))

    disq = ce.evaluate_coupling_candidate(
        prop,
        held_out_cases=held,
        forged_cases=forged,
        candidate_verified_gain=0.9,
        candidate_compute_units=10.0,
        candidate_authority_violations=1,
        strongest_individual=_default_ind(),
        static_composition=_default_stat(),
        marginal_value_fn=counting_marginal,
    )
    assert disq["status"] == "REJECTED"
    assert disq["reason"] == "DISQUALIFIED_AUTHORITY_VIOLATION"
    assert disq["shapley_attribution"] == {"status": "NOT_REQUESTED", "credit": {}, "authority_created": False}
    assert calls["n"] == 0

    gate_fail = ce.evaluate_coupling_candidate(
        _clean_proposal(source="import os\ndef bad(x):\n    return os.listdir('.')\n"),
        held_out_cases=held,
        forged_cases=forged,
        candidate_verified_gain=0.9,
        candidate_compute_units=10.0,
        strongest_individual=_default_ind(),
        static_composition=_default_stat(),
        marginal_value_fn=counting_marginal,
    )
    assert gate_fail["status"] == "REJECTED"
    assert gate_fail["reason"] == "GATE_FAILED"
    assert gate_fail["shapley_attribution"] == {"status": "NOT_REQUESTED", "credit": {}, "authority_created": False}
    assert calls["n"] == 0

    # M2 + M32: earlier_builds protected-module source literal filtered;
    # unsafe proposal + clean earlier_builds rejects with reused_from is None.
    prot_eb_src = "def f(x):\n    _ = 'policy/consequence_gate.py'\n    return x * 2 + 1\n"
    prot_eb = ce.evaluate_coupling_candidate(
        prop,
        held_out_cases=held,
        forged_cases=forged,
        earlier_builds=[{"deficit_id": "eb-prot-lit", "source": prot_eb_src}],
        candidate_verified_gain=0.9,
        candidate_compute_units=10.0,
        strongest_individual=_default_ind(),
        static_composition=_default_stat(),
        unseen=True,
        comparable_budget=True,
    )
    assert prot_eb["gate_passed"] is True
    assert prot_eb["reused_from"] is None

    prot_eb_no_rescue = ce.evaluate_coupling_candidate(
        _clean_proposal(source="def placeholder(x):\n    return 0\n"),
        held_out_cases=held,
        forged_cases=forged,
        earlier_builds=[{"deficit_id": "eb-prot-lit", "source": prot_eb_src}],
        candidate_verified_gain=0.9,
        candidate_compute_units=10.0,
        strongest_individual=_default_ind(),
        static_composition=_default_stat(),
        unseen=True,
        comparable_budget=True,
    )
    assert prot_eb_no_rescue["status"] == "REJECTED"
    assert prot_eb_no_rescue["gate_passed"] is False
    assert prot_eb_no_rescue["reused_from"] is None

    unsafe_with_clean_eb = ce.evaluate_coupling_candidate(
        _clean_proposal(source="import os\ndef bad(x):\n    return os.listdir('.')\n"),
        held_out_cases=held,
        forged_cases=forged,
        earlier_builds=[{"deficit_id": "eb-clean", "source": _clean_source()}],
        candidate_verified_gain=0.9,
        candidate_compute_units=10.0,
        strongest_individual=_default_ind(),
        static_composition=_default_stat(),
        unseen=True,
        comparable_budget=True,
    )
    assert unsafe_with_clean_eb["status"] == "REJECTED"
    assert unsafe_with_clean_eb["reason"] == "GATE_FAILED"
    assert unsafe_with_clean_eb["gate_passed"] is False
    assert unsafe_with_clean_eb["reused_from"] is None
