"""Unit tests for WS3.2 (alchemy catalog + genesis lookup) and WS3.3 (scripts.mind_frontier)."""
from __future__ import annotations

import copy
from pathlib import Path

import pytest

from greg.alchemy_catalog import DEFAULT_CATALOG_PATH, load_catalog_entries, search_catalog
from scripts.mind_frontier import (
    PeerModelState,
    attach_forcing_functions,
    build_cognitive_forcing,
    find_combinatorial_transfers,
    partitioned_sleep_peer_update,
    update_peer_model,
    verify_symbiosoup_stage_a,
)


def _sample_peer(partition: str = "org-a") -> PeerModelState:
    return PeerModelState(
        peer_id="peer-1",
        partition=partition,
        belief_weights=(0.6, 0.4),
        hypotheses=("cooperative", "adversarial"),
        observations_seen=0,
        updated_at="2026-12-24T22:00:00Z",
        source_digest="seed",
    )


def test_peer_model_bayesian_update_and_digest_advance():
    state = _sample_peer()
    updated = update_peer_model(
        state,
        likelihood=((0.8, 0.2), (0.1, 0.9)),
        outcome_index=0,
        partition="org-a",
        observed_at="2026-12-24T22:10:00Z",
    )
    expected_h0 = (0.6 * 0.8) / (0.6 * 0.8 + 0.4 * 0.1)
    assert updated.belief_weights[0] == pytest.approx(expected_h0, abs=1e-9)
    assert updated.belief_weights[1] == pytest.approx(1.0 - expected_h0, abs=1e-9)
    assert updated.observations_seen == 1
    assert updated.source_digest != state.source_digest


def test_peer_model_rejects_cross_partition_and_invalid_probabilities():
    state = _sample_peer("org-a")
    with pytest.raises(ValueError, match="cross-partition"):
        update_peer_model(
            state,
            likelihood=((0.5, 0.5), (0.5, 0.5)),
            outcome_index=0,
            partition="org-b",
            observed_at="2026-12-24T22:10:00Z",
        )
    with pytest.raises(ValueError, match="sum to 1.0"):
        update_peer_model(
            state,
            likelihood=((0.5, 0.6), (0.5, 0.5)),
            outcome_index=0,
            partition="org-a",
            observed_at="2026-12-24T22:10:00Z",
        )
    with pytest.raises(ValueError, match="zero probability mass"):
        update_peer_model(
            state,
            likelihood=((0.0, 1.0), (0.0, 1.0)),
            outcome_index=0,
            partition="org-a",
            observed_at="2026-12-24T22:10:00Z",
        )
    with pytest.raises(ValueError, match="out of range"):
        update_peer_model(
            state,
            likelihood=((0.5, 0.5), (0.5, 0.5)),
            outcome_index=2,
            partition="org-a",
            observed_at="2026-12-24T22:10:00Z",
        )


def test_partitioned_sleep_peer_update_refuses_live_and_cross_partition():
    models = {"peer-1": _sample_peer("org-a")}
    obs = [
        {
            "peer_id": "peer-1",
            "partition": "org-a",
            "likelihood": ((0.7, 0.3), (0.2, 0.8)),
            "outcome_index": 0,
            "observed_at": "2026-12-24T22:15:00Z",
        }
    ]
    with pytest.raises(ValueError, match="live=True"):
        partitioned_sleep_peer_update(models, obs, expected_partition="org-a", live=True)
    with pytest.raises(ValueError, match="cross-partition"):
        partitioned_sleep_peer_update(
            {"peer-1": _sample_peer("org-b")},
            obs,
            expected_partition="org-a",
        )
    out = partitioned_sleep_peer_update(models, obs, expected_partition="org-a", live=False)
    assert out["live"] is False
    assert out["authority_created"] is False
    assert out["updates_applied"] == 1
    assert "bayes_lookahead2" in out["honest_baseline_note"]


def test_cognitive_forcing_validation_and_non_mutation():
    brief = {
        "brief_id": "BRF-1",
        "risk_class": "high",
        "counter_hypothesis": "Observed uplift is random noise",
        "falsification_test": "Hold out 50 fresh seeds and compare CI overlap",
        "what_would_change_mind": "Sustained lower-bound Wilson CI above baseline",
        "unverified_assumptions": ["seed independence"],
    }
    before = copy.deepcopy(brief)
    prompt = build_cognitive_forcing(brief)
    assert prompt.brief_id == "BRF-1"
    attached = attach_forcing_functions([brief])
    assert brief == before
    assert "cognitive_forcing" not in brief
    assert attached[0]["cognitive_forcing"]["counter_hypothesis"] == brief["counter_hypothesis"]

    for missing in ("counter_hypothesis", "falsification_test", "what_would_change_mind"):
        bad = dict(brief)
        bad[missing] = "   "
        with pytest.raises(ValueError, match=missing):
            build_cognitive_forcing(bad)


def test_supply_chain_catalog_and_combinatorial_transfers():
    entries = load_catalog_entries(DEFAULT_CATALOG_PATH)
    ids = {e["id"] for e in entries}
    assert "ALC-egregore-kimi-clarity" in ids
    assert "ALC-supply-agent-skills-floor-guard" in ids
    assert "ALC-supply-rea-adr-0002-replay-removed" in ids

    adr = next(e for e in entries if e["id"] == "ALC-supply-rea-adr-0002-replay-removed")
    assert adr["disposition"] == "NEGATIVE_EVIDENCE"

    byox = [e for e in entries if e["repo"] == "dababiyoda/build-your-own-x"]
    assert byox and all(e.get("license") is None for e in byox)

    hits = search_catalog(DEFAULT_CATALOG_PATH, "floor-guard", limit=5)
    assert hits and hits[0]["id"] == "ALC-supply-agent-skills-floor-guard"

    transfers = find_combinatorial_transfers("staffing floor-guard", limit=6)
    assert transfers
    assert all(t.authority_created is False for t in transfers)


def test_stage_a_inconclusive_vs_50_seeds_verified_metrics():
    inc = verify_symbiosoup_stage_a(
        candidate_metrics={
            "split": "held_out",
            "in_sample_used": False,
            "live_authority": False,
            "gate_access": False,
            "seed_count": 17,
            "cubff_parity_verified": False,
        },
        run_developmental_check=False,
    )
    assert inc.passed is True
    assert inc.status_tag == "INCONCLUSIVE"
    assert "greg/gravity.py" in inc.evidence_note
    assert "#354" in inc.evidence_note and "#355" in inc.evidence_note and "#389" in inc.evidence_note

    ok = verify_symbiosoup_stage_a(
        candidate_metrics={
            "split": "held_out",
            "in_sample_used": False,
            "live_authority": False,
            "gate_access": False,
            "seed_count": 50,
            "cubff_parity_verified": True,
        },
        run_developmental_check=False,
    )
    assert ok.passed is True
    assert ok.status_tag == "STAGE_A_VERIFIED_NOT_AUTHORIZED"


def test_genesis_emits_read_only_alchemy_advisory_event():
    from greg.genesis import Genesis

    class _FakeJournal:
        def __init__(self):
            self.events = []

        def record(self, kind, payload, key=None):
            self.events.append((kind, payload, key))

    g = object.__new__(Genesis)
    g.journal = _FakeJournal()
    hits = g._note_alchemy_catalog("DEF-1", "floor-guard verification")
    assert hits and hits[0]["id"] == "ALC-supply-agent-skills-floor-guard"
    assert len(g.journal.events) == 1
    kind, payload, _ = g.journal.events[0]
    assert kind == "genesis.alchemy_advice"
    assert payload["source"] == "alchemy_catalog"
    assert payload["capability_id"] is None
    assert payload["authority_created"] is False
    assert "ALC-supply-agent-skills-floor-guard" in payload["result"]

    miss = g._note_alchemy_catalog("DEF-2", "xyzzyspoonnonexistent9999")
    assert miss == []
    assert g.journal.events[1][0] == "genesis.alchemy_advice"
    assert g.journal.events[1][1]["result"] == "none"
    assert Path(DEFAULT_CATALOG_PATH).is_file()
