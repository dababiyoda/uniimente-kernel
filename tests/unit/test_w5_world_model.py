"""Unit tests for W5-2: competing versioned world models on EventJournal."""
from __future__ import annotations

from dataclasses import FrozenInstanceError
import subprocess
import sys

import pytest

from events.spine import Event, EventError, EventSpine
from greg.cognition.contracts import digest
from greg.cognition.epistemic_tom import CanaryLeakError
from greg.cognition.world_model import (
    CONTRADICTION_EVENT_KIND,
    INVALIDATED_EVENT_KIND,
    SYNTHETIC_SOURCE_PREFIX,
    TRUTH_NOTE,
    VERSION_EVENT_KIND,
    CausalCycleError,
    CausalEdge,
    ContradictionKind,
    ContradictionPosition,
    ContradictionRecord,
    ContradictionSeverity,
    FactStatus,
    InvalidationRecord,
    MissingDataError,
    NodeValidity,
    ProvenanceRef,
    ResolutionStatus,
    SourceQuality,
    UncertaintyInterval,
    UnitMismatchError,
    WorldFact,
    WorldModelError,
    WorldModelIntegrityError,
    apply_fact_change,
    compare_versions,
    downstream_closure,
    get_version,
    make_contradiction,
    make_fact,
    normalize_unit,
    record_version,
    replay_world_model,
    require_grounded_values,
    resolve_contradiction,
    validate_dag,
    verify_provenance_against_sources,
)
from greg.journal import Journal, PRINCIPAL, SOURCE, fact_id
from provenance.ledger import EvidenceLedger


def _make_journal(actor: str = "spiffe://uniimente.internal/greg/w5-2-test") -> Journal:
    return Journal(EventSpine(EvidenceLedger("sha256:" + "0" * 64)), actor=actor)


def _syn_ref(name: str = "regen_case", quote: str = "fixture parameter") -> ProvenanceRef:
    return ProvenanceRef(
        source_ref=f"{SYNTHETIC_SOURCE_PREFIX}:{name}",
        quote=quote,
        source_quality=SourceQuality.SYNTHETIC.value,
    )


def _primary_ref(
    source_ref: str = "doc:audit-2026",
    quote: str = "verified reading",
    *,
    externally_verified: bool = False,
    verification_ref: str | None = None,
    expires_at: str | None = None,
    source_digest: str | None = None,
    span_start: int | None = None,
    span_end: int | None = None,
) -> ProvenanceRef:
    return ProvenanceRef(
        source_ref=source_ref,
        quote=quote,
        source_quality=SourceQuality.PRIMARY.value,
        externally_verified=externally_verified,
        verification_ref=verification_ref,
        expires_at=expires_at,
        source_digest=source_digest,
        span_start=span_start,
        span_end=span_end,
    )


def _pricing_model_facts(ref: ProvenanceRef) -> tuple[list[WorldFact], list[CausalEdge]]:
    price = make_fact(
        "price",
        unit={"USD": 1, "tCO2e": -1},
        status=FactStatus.SUPPORTED.value,
        value=45.0,
        provenance=(ref,),
    )
    volume = make_fact(
        "volume",
        unit={"tCO2e": 1},
        status=FactStatus.SUPPORTED.value,
        value=100.0,
        provenance=(ref,),
    )
    revenue = make_fact(
        "revenue",
        unit={"USD": 1},
        status=FactStatus.SUPPORTED.value,
        value=4500.0,
        formula_term="price*volume",
        provenance=(ref,),
    )
    edges = [
        CausalEdge(source="price", target="revenue", mechanism="unit price multiplies volume", sign="positive"),
        CausalEdge(source="volume", target="revenue", mechanism="delivered tonnage multiplies price", sign="positive"),
    ]
    return [price, volume, revenue], edges


def _two_position_contradiction(
    fact_key: str = "price",
    *,
    severity: str = ContradictionSeverity.MATERIAL.value,
    kind: str = ContradictionKind.VALUE_CONFLICT.value,
) -> ContradictionRecord:
    ref_a = _primary_ref("doc:broker-a", "quoted 40 USD/tCO2e")
    ref_b = _primary_ref("doc:broker-b", "quoted 65 USD/tCO2e")
    return make_contradiction(
        fact_keys=(fact_key,),
        kind=kind,
        description="brokers report conflicting spot prices",
        positions=(
            ContradictionPosition(label="broker_a", value=40.0, unit={"USD": 1, "tCO2e": -1}, provenance=(ref_a,)),
            ContradictionPosition(label="broker_b", value=65.0, unit={"USD": 1, "tCO2e": -1}, provenance=(ref_b,)),
        ),
        severity=severity,
    )


# ---------------------------------------------------------------------------
# 1. Journal contract, idempotency, conflict refusal, spoofing & crash healing
# ---------------------------------------------------------------------------


def test_journal_event_types_idempotency_and_authority_false() -> None:
    journal = _make_journal()
    ref = _primary_ref()
    facts, edges = _pricing_model_facts(ref)
    ctr = _two_position_contradiction("price")

    v0 = record_version(
        journal,
        "wm-alpha",
        framing_id="base-case",
        facts=facts,
        causal_edges=edges,
        contradictions=(ctr,),
        sensitivity="restricted",
    )
    v0_dup = record_version(
        journal,
        "wm-alpha",
        framing_id="base-case",
        facts=facts,
        causal_edges=edges,
        contradictions=(ctr,),
        sensitivity="restricted",
    )
    assert v0_dup.version_id == v0.version_id
    assert v0_dup.event_id == v0.event_id
    assert v0.authority_created is False
    assert v0.truth_note == TRUTH_NOTE

    new_price = make_fact(
        "price",
        unit={"USD": 1, "tCO2e": -1},
        status=FactStatus.SUPPORTED.value,
        value=52.0,
        provenance=(ref,),
    )
    res1 = apply_fact_change(
        journal,
        "wm-alpha",
        "price",
        new_price,
        parent_version_id=v0.version_id,
        reason="updated spot quote",
    )
    count_after_change = len(journal.replay("world_model."))

    # Idempotent retry against explicit parent produces identical event IDs and zero new events.
    res_retry = apply_fact_change(
        journal,
        "wm-alpha",
        "price",
        new_price,
        parent_version_id=v0.version_id,
        reason="updated spot quote",
    )
    assert res_retry["version_event_id"] == res1["version_event_id"]
    assert res_retry["invalidated_event_id"] == res1["invalidated_event_id"]
    assert res_retry["contradiction_event_ids"] == res1["contradiction_event_ids"]
    assert len(journal.replay("world_model.")) == count_after_change

    events = journal.replay("world_model.")
    types = {e.type for e in events}
    assert types == {
        f"greg.{VERSION_EVENT_KIND}",
        f"greg.{CONTRADICTION_EVENT_KIND}",
        f"greg.{INVALIDATED_EVENT_KIND}",
    }
    assert all(e.payload["authority_created"] is False for e in events)
    # Restricted sensitivity inherited from parent rather than downgraded to internal.
    assert all(e.sensitivity == "restricted" for e in events)


def test_explicit_version_id_conflict_refused() -> None:
    journal = _make_journal()
    ref = _primary_ref()
    facts_a, edges_a = _pricing_model_facts(ref)
    record_version(journal, "wm-conflict", framing_id="f1", facts=facts_a, causal_edges=edges_a, version_id="v-fixed")

    facts_b = [
        make_fact("price", unit={"USD": 1, "tCO2e": -1}, status="SUPPORTED", value=99.0, provenance=(ref,)),
        facts_a[1],
        facts_a[2],
    ]
    with pytest.raises(EventError):
        record_version(journal, "wm-conflict", framing_id="f1", facts=facts_b, causal_edges=edges_a, version_id="v-fixed")


def test_spoofed_event_ignored_and_tampered_digest_rejected() -> None:
    journal = _make_journal()
    ref = _primary_ref()
    facts, edges = _pricing_model_facts(ref)
    v0 = record_version(journal, "wm-sec", framing_id="f1", facts=facts, causal_edges=edges)

    # Record spoofed version directly using wrong idempotency key.
    spoof_payload = {
        "schema_version": "world-model/1",
        "world_model_id": "wm-sec",
        "version_id": "v-spoof",
        "authority_created": False,
    }
    journal.record(VERSION_EVENT_KIND, spoof_payload, key=["wrong", "key"])
    # Also spoof a contradiction and an invalidation event.
    journal.record(
        CONTRADICTION_EVENT_KIND,
        {"world_model_id": "wm-sec", "version_id": v0.version_id, "contradiction_id": "ctr-spoof"},
        key=["wrong", "ctr", "key"],
    )
    journal.record(
        INVALIDATED_EVENT_KIND,
        {"world_model_id": "wm-sec", "version_id": v0.version_id, "changed_fact_key": "price"},
        key=["wrong", "inv", "key"],
    )

    hist = replay_world_model(journal, "wm-sec")
    assert hist.ignored_spoofed_events == 3
    assert [v.version_id for v in hist.versions] == [v0.version_id]

    # Tampered version_digest on matching fact_id must raise WorldModelIntegrityError.
    tamper_journal = _make_journal()
    base_ev = journal.spine.latest(v0.event_id)
    assert base_ev is not None
    tampered_payload = dict(base_ev.payload)
    tampered_payload["version_digest"] = "sha256:" + "a" * 64
    tamper_journal.spine.emit(
        Event(
            type=f"greg.{VERSION_EVENT_KIND}",
            source=SOURCE,
            actor=tamper_journal.actor,
            legal_principal=PRINCIPAL,
            event_id=fact_id(VERSION_EVENT_KIND, ["wm-sec", v0.version_id]),
            payload=tampered_payload,
        )
    )
    with pytest.raises(WorldModelIntegrityError, match="version_digest mismatch"):
        replay_world_model(tamper_journal, "wm-sec")

    # Tampered contradiction body with matching valid version event must raise WorldModelIntegrityError.
    ctr = _two_position_contradiction("price")
    ctr_journal = _make_journal()
    cv = record_version(ctr_journal, "wm-ctr-tamper", framing_id="f1", facts=facts, causal_edges=edges, contradictions=(ctr,))
    c_ev_id = fact_id(CONTRADICTION_EVENT_KIND, ["wm-ctr-tamper", cv.version_id, ctr.contradiction_id])
    c_ev = ctr_journal.spine.latest(c_ev_id)
    assert c_ev is not None
    bad_ctr_payload = dict(c_ev.payload)
    bad_ctr_payload["description"] = "tampered description"
    ctr_tamper_journal = _make_journal()
    v_ev = ctr_journal.spine.latest(cv.event_id)
    assert v_ev is not None
    ctr_tamper_journal.spine.emit(Event(
        type=v_ev.type, source=SOURCE, actor=ctr_tamper_journal.actor, legal_principal=PRINCIPAL,
        event_id=v_ev.event_id, payload=dict(v_ev.payload),
    ))
    ctr_tamper_journal.spine.emit(Event(
        type=c_ev.type, source=SOURCE, actor=ctr_tamper_journal.actor, legal_principal=PRINCIPAL,
        event_id=c_ev.event_id, payload=bad_ctr_payload,
    ))
    with pytest.raises(WorldModelIntegrityError, match="contradictions_digest mismatch"):
        replay_world_model(ctr_tamper_journal, "wm-ctr-tamper")

    # authority_created=True on journal payload must raise WorldModelIntegrityError.
    auth_journal = _make_journal()
    bad_auth = {k: v for k, v in base_ev.payload.items() if k != "version_digest"}
    bad_auth["authority_created"] = True
    bad_auth["version_digest"] = digest(bad_auth)
    auth_journal.spine.emit(Event(
        type=f"greg.{VERSION_EVENT_KIND}", source=SOURCE, actor=auth_journal.actor, legal_principal=PRINCIPAL,
        event_id=fact_id(VERSION_EVENT_KIND, ["wm-sec", v0.version_id]), payload=bad_auth,
    ))
    with pytest.raises(WorldModelIntegrityError, match="authority_created"):
        replay_world_model(auth_journal, "wm-sec")


def test_multi_model_isolation_and_mid_write_crash_healing() -> None:
    journal = _make_journal()
    ref = _primary_ref()
    facts, edges = _pricing_model_facts(ref)
    ctr = _two_position_contradiction("price")

    va = record_version(journal, "wm-one", framing_id="f1", facts=facts, causal_edges=edges)
    vb = record_version(journal, "wm-two", framing_id="f1", facts=facts, causal_edges=edges)
    assert [v.version_id for v in replay_world_model(journal, "wm-one").versions] == [va.version_id]
    assert [v.version_id for v in replay_world_model(journal, "wm-two").versions] == [vb.version_id]

    # Simulate crash after writing world_model.version (missing world_model.contradiction).
    staging = _make_journal()
    vc = record_version(staging, "wm-crash", framing_id="f1", facts=facts, causal_edges=edges, contradictions=(ctr,))
    crash_journal = _make_journal()
    ver_ev = staging.spine.latest(vc.event_id)
    assert ver_ev is not None
    crash_journal.spine.emit(Event(
        type=ver_ev.type, source=SOURCE, actor=crash_journal.actor, legal_principal=PRINCIPAL,
        event_id=ver_ev.event_id, payload=dict(ver_ev.payload),
    ))
    partial = replay_world_model(crash_journal, "wm-crash")
    assert partial.incomplete_versions == (vc.version_id,)
    assert partial.by_id[vc.version_id].contradictions == ()

    # Re-running record_version heals the missing companion contradiction event idempotently.
    healed = record_version(crash_journal, "wm-crash", framing_id="f1", facts=facts, causal_edges=edges, contradictions=(ctr,))
    assert healed.version_id == vc.version_id
    complete = replay_world_model(crash_journal, "wm-crash")
    assert complete.incomplete_versions == ()
    assert len(complete.by_id[vc.version_id].contradictions) == 1

    # Simulate crash after writing forked world_model.version (missing world_model.invalidated)
    # on a contradiction-free root so missing_ctrs does NOT mask missing world_model.invalidated (M18).
    clean_staging = _make_journal()
    v_clean = record_version(clean_staging, "wm-inv-crash", framing_id="f1", facts=facts, causal_edges=edges)
    new_price_clean = make_fact("price", unit={"USD": 1, "tCO2e": -1}, status="SUPPORTED", value=61.0, provenance=(ref,))
    fork_clean = apply_fact_change(clean_staging, "wm-inv-crash", "price", new_price_clean, parent_version_id=v_clean.version_id)
    inv_crash_journal = _make_journal()
    for ev_id_copy in (v_clean.event_id, fork_clean["version_event_id"]):
        ev_copy = clean_staging.spine.latest(ev_id_copy)
        assert ev_copy is not None
        inv_crash_journal.spine.emit(Event(
            type=ev_copy.type, source=SOURCE, actor=inv_crash_journal.actor, legal_principal=PRINCIPAL,
            event_id=ev_copy.event_id, payload=dict(ev_copy.payload), causal_parent=ev_copy.causal_parent,
        ))
    partial_clean = replay_world_model(inv_crash_journal, "wm-inv-crash")
    assert partial_clean.by_id[fork_clean["version"].version_id].contradictions == ()
    assert partial_clean.incomplete_versions == (fork_clean["version"].version_id,)

    # Forking off an incomplete parent (missing invalidation event) must fail closed.
    with pytest.raises(WorldModelIntegrityError, match="incomplete parent"):
        apply_fact_change(
            inv_crash_journal, "wm-inv-crash", "volume",
            make_fact("volume", unit={"tCO2e": 1}, status="SUPPORTED", value=120.0, provenance=(ref,)),
            parent_version_id=fork_clean["version"].version_id,
        )

    apply_fact_change(inv_crash_journal, "wm-inv-crash", "price", new_price_clean, parent_version_id=v_clean.version_id)
    healed_clean = replay_world_model(inv_crash_journal, "wm-inv-crash")
    assert healed_clean.incomplete_versions == ()
    assert len(healed_clean.invalidations_by_version[fork_clean["version"].version_id]) == 1

    # Also verify forking off a missing-contradiction incomplete parent fails closed (cannot drop open ctr).
    new_price = make_fact("price", unit={"USD": 1, "tCO2e": -1}, status="SUPPORTED", value=60.0, provenance=(ref,))
    ctr_drop_journal = _make_journal()
    ctr_drop_journal.spine.emit(Event(
        type=ver_ev.type, source=SOURCE, actor=ctr_drop_journal.actor, legal_principal=PRINCIPAL,
        event_id=ver_ev.event_id, payload=dict(ver_ev.payload),
    ))
    with pytest.raises(WorldModelIntegrityError, match="incomplete parent"):
        apply_fact_change(ctr_drop_journal, "wm-crash", "price", new_price, parent_version_id=vc.version_id)

    # Healing forked version whose parent vc is complete succeeds.
    fork_res = apply_fact_change(staging, "wm-crash", "price", new_price, parent_version_id=vc.version_id)
    fork_ver_ev = staging.spine.latest(fork_res["version_event_id"])
    assert fork_ver_ev is not None
    crash_journal.spine.emit(Event(
        type=fork_ver_ev.type, source=SOURCE, actor=crash_journal.actor, legal_principal=PRINCIPAL,
        event_id=fork_ver_ev.event_id, payload=dict(fork_ver_ev.payload),
        causal_parent=fork_ver_ev.causal_parent,
    ))
    partial_fork = replay_world_model(crash_journal, "wm-crash")
    assert fork_res["version"].version_id in partial_fork.incomplete_versions

    apply_fact_change(crash_journal, "wm-crash", "price", new_price, parent_version_id=vc.version_id)
    healed_fork = replay_world_model(crash_journal, "wm-crash")
    assert healed_fork.incomplete_versions == ()
    assert len(healed_fork.invalidations_by_version[fork_res["version"].version_id]) == 1


# ---------------------------------------------------------------------------
# 2. Immutability & replay determinism across a fresh spine
# ---------------------------------------------------------------------------


def test_immutability_and_deterministic_replay_across_fresh_spine() -> None:
    journal = _make_journal()
    ref = _primary_ref()
    facts, edges = _pricing_model_facts(ref)
    ctr = _two_position_contradiction("price")
    v0 = record_version(journal, "wm-det", framing_id="f0", facts=facts, causal_edges=edges, contradictions=(ctr,))
    before_parent = v0.to_dict()

    with pytest.raises(FrozenInstanceError):
        v0.framing_id = "mutated"  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        v0.facts[0].value = 123  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        ref.quote = "mutated"  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        edges[0].mechanism = "mutated"  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        ctr.severity = "minor"  # type: ignore[misc]
    with pytest.raises(TypeError):
        v0.fact_map["price"] = v0.facts[0]  # type: ignore[index]

    new_price = make_fact("price", unit={"USD": 1, "tCO2e": -1}, status="SUPPORTED", value=55.0, provenance=(ref,))
    apply_fact_change(journal, "wm-det", "price", new_price, parent_version_id=v0.version_id)
    assert get_version(journal, "wm-det", v0.version_id).to_dict() == before_parent  # type: ignore[union-attr]

    # Replay raw serialized events onto a brand-new spine/journal.
    fresh = _make_journal("spiffe://uniimente.internal/greg/w5-2-replay")
    for ev in journal.replay("world_model."):
        fresh.spine.emit(
            Event(
                type=ev.type, source=ev.source, actor=ev.actor, legal_principal=ev.legal_principal,
                event_id=ev.event_id, payload=dict(ev.payload), causal_parent=ev.causal_parent,
                sensitivity=ev.sensitivity,
            )
        )
    h1 = replay_world_model(journal, "wm-det")
    h2 = replay_world_model(fresh, "wm-det")
    assert [v.to_dict() for v in h1.versions] == [v.to_dict() for v in h2.versions]
    assert h1.roots == h2.roots
    assert h1.heads == h2.heads
    assert dict(h1.children) == dict(h2.children)
    assert h1.incomplete_versions == ()
    assert h2.incomplete_versions == ()
    assert all(isinstance(r, InvalidationRecord) for recs in h2.invalidations_by_version.values() for r in recs)


# ---------------------------------------------------------------------------
# 3. Anti-fabrication & numeric/bool/NaN/Inf/span validation
# ---------------------------------------------------------------------------


def test_anti_fabrication_and_numeric_edge_cases() -> None:
    ref = _primary_ref()

    for status in ("SUPPORTED", "CONTESTED", "CONTRADICTED"):
        with pytest.raises(WorldModelError, match="ProvenanceRef"):
            make_fact("x", unit={}, status=status, value=10.0, provenance=())
        with pytest.raises(WorldModelError, match="requires value or uncertainty_interval"):
            make_fact("x", unit={}, status=status, value=None, uncertainty_interval=None, provenance=(ref,))

    # MISSING_DATA rejects silent zero-filling or intervals.
    for bad_val in (0, 0.0, 1.0, "unknown", False):
        with pytest.raises(WorldModelError, match="MISSING_DATA"):
            make_fact("x", unit={}, status="MISSING_DATA", value=bad_val)
    with pytest.raises(WorldModelError, match="MISSING_DATA"):
        make_fact("x", unit={}, status="MISSING_DATA", uncertainty_interval=UncertaintyInterval(0, 1))

    # UNRESOLVED_ABSTAIN without provenance allowed if empty, rejected if carrying value/interval.
    empty_abstain = make_fact("u", unit={}, status="UNRESOLVED_ABSTAIN")
    assert empty_abstain.value is None and empty_abstain.uncertainty_interval is None
    with pytest.raises(WorldModelError, match="UNRESOLVED_ABSTAIN"):
        make_fact("u", unit={}, status="UNRESOLVED_ABSTAIN", value=5.0)

    # Evidenced zero and range-only facts are legitimate.
    zero_fact = make_fact("z", unit={"USD": 1}, status="SUPPORTED", value=0.0, provenance=(ref,))
    assert zero_fact.value == 0.0
    int_zero = make_fact("zi", unit={"USD": 1}, status="SUPPORTED", value=0, provenance=(ref,))
    assert int_zero.value == 0
    range_fact = make_fact(
        "r",
        unit={"USD": 1},
        status="SUPPORTED",
        value=None,
        uncertainty_interval=UncertaintyInterval(30, 80, confidence=0.9, method="expert_range"),
        provenance=(ref,),
    )
    assert range_fact.value is None and range_fact.uncertainty_interval is not None

    # Caller cannot directly forge INVALIDATED validity.
    with pytest.raises(WorldModelError, match="INVALIDATED"):
        WorldFact(fact_key="x", unit=(), status="MISSING_DATA", validity=NodeValidity.INVALIDATED.value)

    # require_grounded_values checks MISSING_DATA, UNRESOLVED_ABSTAIN, and INVALIDATED without substituting 0.
    j = _make_journal()
    miss = make_fact("m", unit={}, status="MISSING_DATA", required=True)
    v = record_version(j, "wm-miss", framing_id="f1", facts=[zero_fact, range_fact, miss, empty_abstain])
    check = require_grounded_values(v, strict=False)
    assert check["ok"] is False
    assert check["missing"] == {"m": "MISSING_DATA", "u": "UNRESOLVED_ABSTAIN"}
    assert check["grounded"] == ("r", "z")
    with pytest.raises(MissingDataError):
        require_grounded_values(v, strict=True)

    # NaN / Inf / bool-as-int / reversed bounds / out-of-range / bad span rejected.
    for bad_num in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(WorldModelError):
            make_fact("bad", unit={}, status="SUPPORTED", value=bad_num, provenance=(ref,))
        with pytest.raises(WorldModelError):
            UncertaintyInterval(bad_num, 1.0)
    with pytest.raises(WorldModelError):
        UncertaintyInterval(True, 2.0)  # type: ignore[arg-type]
    with pytest.raises(WorldModelError):
        UncertaintyInterval(10.0, 5.0)
    with pytest.raises(WorldModelError):
        UncertaintyInterval(1.0, 2.0, confidence=0.0)
    with pytest.raises(WorldModelError):
        UncertaintyInterval(1.0, 2.0, confidence=1.5)
    with pytest.raises(WorldModelError):
        make_fact("oob", unit={}, status="SUPPORTED", value=9.0, uncertainty_interval=UncertaintyInterval(1, 5), provenance=(ref,))
    with pytest.raises(WorldModelError):
        ProvenanceRef(source_ref="doc:x", quote="abc", span_start=True, span_end=3)  # type: ignore[arg-type]
    with pytest.raises(WorldModelError):
        ProvenanceRef(source_ref="doc:x", quote="abc", span_start=0, span_end=4)
    with pytest.raises(WorldModelError):
        ProvenanceRef(source_ref="doc:x", quote="abc", span_start=0)
    with pytest.raises(WorldModelError):
        make_fact("flag", unit={"USD": 1}, status="SUPPORTED", value=False, provenance=(ref,))
    with pytest.raises(WorldModelError):
        make_fact("label", unit={}, status="SUPPORTED", value="ok", uncertainty_interval=UncertaintyInterval(0, 1), provenance=(ref,))
    with pytest.raises(WorldModelError):
        normalize_unit({"USD": True})  # type: ignore[dict-item]
    with pytest.raises(WorldModelError):
        normalize_unit(None)  # type: ignore[arg-type]
    assert normalize_unit({"USD": 1, "year": 0}) == {"USD": 1}


# ---------------------------------------------------------------------------
# 4. Internal consistency vs evidence_grounded vs externally_verified & as_of
# ---------------------------------------------------------------------------


def test_consistency_vs_grounded_vs_externally_verified_and_expiry() -> None:
    j = _make_journal()

    # Bi-directional SYNTHETIC_CASE_STUDY <-> source_quality="synthetic".
    with pytest.raises(WorldModelError):
        ProvenanceRef(source_ref=f"{SYNTHETIC_SOURCE_PREFIX}:x", quote="q", source_quality="primary")
    with pytest.raises(WorldModelError):
        ProvenanceRef(source_ref="real:doc", quote="q", source_quality="synthetic")
    with pytest.raises(WorldModelError):
        ProvenanceRef(source_ref=f"{SYNTHETIC_SOURCE_PREFIX}:x", quote="q", source_quality="synthetic", externally_verified=True, verification_ref="v1")

    # externally_verified=True requires primary + verification_ref.
    with pytest.raises(WorldModelError):
        ProvenanceRef(source_ref="doc:1", quote="q", source_quality="primary", externally_verified=True)
    with pytest.raises(WorldModelError):
        ProvenanceRef(source_ref="doc:1", quote="q", source_quality="secondary", externally_verified=True, verification_ref="audit-1")

    syn_facts, syn_edges = _pricing_model_facts(_syn_ref())
    v_syn = record_version(j, "wm-truth", framing_id="synthetic", facts=syn_facts, causal_edges=syn_edges)
    assert v_syn.internal_consistency is True
    assert v_syn.has_synthetic_provenance is True
    assert v_syn.evidence_grounded is False
    assert v_syn.externally_verified is False
    assert v_syn.model_status == "SUPPORTED"

    prim_facts, prim_edges = _pricing_model_facts(_primary_ref("doc:audit", "quoted", externally_verified=False))
    v_prim = record_version(j, "wm-truth", framing_id="primary", facts=prim_facts, causal_edges=prim_edges)
    assert v_prim.internal_consistency is True
    assert v_prim.evidence_grounded is True
    assert v_prim.externally_verified is False

    ver_ref = _primary_ref(
        "doc:audit-ext",
        "audited quote",
        externally_verified=True,
        verification_ref="audit-ticket-77",
        expires_at="2027-01-01T00:00:00Z",
    )
    ver_facts, ver_edges = _pricing_model_facts(ver_ref)
    v_fresh = record_version(
        j, "wm-truth", framing_id="ext-fresh", facts=ver_facts, causal_edges=ver_edges, as_of="2026-12-25T00:00:00Z"
    )
    assert v_fresh.internal_consistency is True
    assert v_fresh.evidence_grounded is True
    assert v_fresh.externally_verified is True

    v_expired = record_version(
        j, "wm-truth", framing_id="ext-expired", facts=ver_facts, causal_edges=ver_edges, as_of="2027-06-01T00:00:00Z"
    )
    assert v_expired.internal_consistency is True
    assert v_expired.evidence_grounded is False
    assert v_expired.externally_verified is False

    # Open contradiction blocks externally_verified even when all facts carry primary verification.
    v_open_ctr = record_version(
        j,
        "wm-truth",
        framing_id="ext-ctr",
        facts=ver_facts,
        causal_edges=ver_edges,
        contradictions=(_two_position_contradiction("price", severity="minor"),),
        as_of="2026-12-25T00:00:00Z",
    )
    assert v_open_ctr.internal_consistency is True
    assert v_open_ctr.externally_verified is False
    assert v_open_ctr.model_status == "CONTESTED"


# ---------------------------------------------------------------------------
# 5. Dimensional units via symbolic_law.parse_term and term_unit
# ---------------------------------------------------------------------------


def test_dimensional_units_strict_and_non_strict() -> None:
    j = _make_journal()
    ref = _primary_ref()

    # Valid formula: alphabetically sorted "price*volume".
    facts, edges = _pricing_model_facts(ref)
    v_ok = record_version(j, "wm-units", framing_id="ok", facts=facts, causal_edges=edges)
    assert v_ok.internal_consistency is True
    assert v_ok.consistency_findings == ()

    # Unsorted "volume*price" fails strict_units=True, records FORMULA_INVALID with strict_units=False.
    bad_order = [
        facts[0],
        facts[1],
        make_fact("revenue", unit={"USD": 1}, status="SUPPORTED", value=4500.0, formula_term="volume*price", provenance=(ref,)),
    ]
    with pytest.raises(UnitMismatchError, match="FORMULA_INVALID"):
        record_version(j, "wm-units", framing_id="bad-order", facts=bad_order, causal_edges=edges, strict_units=True)
    v_order = record_version(j, "wm-units", framing_id="bad-order", facts=bad_order, causal_edges=edges, strict_units=False)
    assert v_order.internal_consistency is False
    assert any(f.startswith("FORMULA_INVALID:revenue:") for f in v_order.consistency_findings)

    # Wrong target unit {"hectare": 1} triggers UNIT_MISMATCH.
    bad_target = [
        facts[0],
        facts[1],
        make_fact("revenue", unit={"hectare": 1}, status="SUPPORTED", value=4500.0, formula_term="price*volume", provenance=(ref,)),
    ]
    with pytest.raises(UnitMismatchError, match="UNIT_MISMATCH"):
        record_version(j, "wm-units", framing_id="bad-unit", facts=bad_target, causal_edges=edges, strict_units=True)
    v_unit = record_version(j, "wm-units", framing_id="bad-unit", facts=bad_target, causal_edges=edges, strict_units=False)
    assert v_unit.internal_consistency is False
    assert any(f.startswith("UNIT_MISMATCH:revenue:") for f in v_unit.consistency_findings)

    # Unary log(price) on dimensioned price triggers UNIT_INVALID_UNARY.
    bad_unary = [
        facts[0],
        make_fact("log_price", unit={}, status="SUPPORTED", value=3.8, formula_term="log(price)", provenance=(ref,)),
    ]
    unary_edges = [CausalEdge(source="price", target="log_price", mechanism="log transform")]
    with pytest.raises(UnitMismatchError, match="UNIT_INVALID_UNARY"):
        record_version(j, "wm-units", framing_id="bad-unary", facts=bad_unary, causal_edges=unary_edges, strict_units=True)
    v_unary = record_version(j, "wm-units", framing_id="bad-unary", facts=bad_unary, causal_edges=unary_edges, strict_units=False)
    assert v_unary.internal_consistency is False
    assert any(f.startswith("UNIT_INVALID_UNARY:log_price:") for f in v_unary.consistency_findings)


# ---------------------------------------------------------------------------
# 6. DAG validation, 300-node chain, diamond invalidation, healing & forks
# ---------------------------------------------------------------------------


def test_dag_validation_cycles_duplicates_and_300_node_chain() -> None:
    with pytest.raises(CausalCycleError):
        CausalEdge(source="A", target="A", mechanism="self")
    with pytest.raises(CausalCycleError):
        validate_dag(["A", "B"], [CausalEdge("A", "B", "m1"), CausalEdge("B", "A", "m2")])
    with pytest.raises(CausalCycleError):
        validate_dag(["A", "B", "C"], [CausalEdge("A", "B", "m"), CausalEdge("B", "C", "m"), CausalEdge("C", "A", "m")])
    with pytest.raises(CausalCycleError):
        validate_dag(
            ["O", "X", "Y", "Z"],
            [CausalEdge("X", "Y", "m"), CausalEdge("Y", "Z", "m"), CausalEdge("Z", "X", "m")],
        )
    with pytest.raises(WorldModelError, match="dangling"):
        validate_dag(["A"], [CausalEdge("A", "MISSING", "m")])
    with pytest.raises(WorldModelError, match="duplicate"):
        validate_dag(["A", "B"], [CausalEdge("A", "B", "same"), CausalEdge("A", "B", "same")])

    # 300-node iterative chain runs without RecursionError.
    nodes = [f"n_{i:03d}" for i in range(300)]
    edges = [CausalEdge(nodes[i], nodes[i + 1], "chain") for i in range(299)]
    order = validate_dag(nodes, edges)
    assert list(order) == nodes
    closure = downstream_closure(edges, "n_000")
    assert len(closure) == 299
    assert "n_000" not in closure


def test_diamond_invalidation_chained_healing_noop_and_ambiguous_parent() -> None:
    j = _make_journal()
    ref = _primary_ref()

    def _f(k: str, val: float) -> WorldFact:
        return make_fact(k, unit={"USD": 1}, status="SUPPORTED", value=val, provenance=(ref,))

    # Upstream R -> A, Diamond A -> B, A -> C, B -> D, C -> D, unrelated U -> V.
    facts = [_f(k, float(i + 1)) for i, k in enumerate(("R", "A", "B", "C", "D", "U", "V"))]
    edges = [
        CausalEdge("R", "A", "m"),
        CausalEdge("A", "B", "m"),
        CausalEdge("A", "C", "m"),
        CausalEdge("B", "D", "m"),
        CausalEdge("C", "D", "m"),
        CausalEdge("U", "V", "m"),
    ]
    v0 = record_version(j, "wm-dag", framing_id="base", facts=facts, causal_edges=edges)

    # Unknown fact_key refused without allow_new_fact=True.
    with pytest.raises(WorldModelError, match="allow_new_fact"):
        apply_fact_change(j, "wm-dag", "NEW_NODE", _f("NEW_NODE", 1.0))

    # No-op change returns changed=False, version_forked=False.
    noop = apply_fact_change(j, "wm-dag", "A", _f("A", 2.0))
    assert noop["changed"] is False and noop["version_forked"] is False
    assert noop["version"].version_id == v0.version_id

    # Update A -> invalidates B, C, D only; R, U, V unaffected.
    r1 = apply_fact_change(j, "wm-dag", "A", _f("A", 20.0), reason="shock A")
    v1 = r1["version"]
    assert r1["newly_invalidated_nodes"] == ("B", "C", "D")
    assert r1["invalidated_nodes"] == ("B", "C", "D")
    assert r1["unaffected_nodes"] == ("R", "U", "V")
    assert v1.fact_map["A"].validity == NodeValidity.UPDATED.value
    assert v1.fact_map["R"].validity == NodeValidity.VALID.value

    # Update unrelated U -> invalidates V while preserving B, C, D as INVALIDATED!
    r2 = apply_fact_change(j, "wm-dag", "U", _f("U", 60.0), reason="shock U")
    v2 = r2["version"]
    assert r2["newly_invalidated_nodes"] == ("V",)
    assert r2["invalidated_nodes"] == ("B", "C", "D", "V")
    assert v2.fact_map["B"].validity == NodeValidity.INVALIDATED.value
    assert v2.fact_map["V"].validity == NodeValidity.INVALIDATED.value

    # Recompute B with its original value 3.0 -> still heals B while keeping C, D, V invalidated.
    r3 = apply_fact_change(j, "wm-dag", "B", _f("B", 3.0), reason="recomputed B")
    v3 = r3["version"]
    assert r3["changed"] is True
    assert v3.fact_map["B"].validity == NodeValidity.UPDATED.value
    # Note: B -> D keeps D invalidated along with C and V.
    assert v3.invalidated_nodes == ("C", "D", "V")

    # Unit change refused unless allow_unit_change=True, which emits UNIT_MISMATCH contradiction.
    with pytest.raises(UnitMismatchError):
        apply_fact_change(
            j, "wm-dag", "A",
            make_fact("A", unit={"EUR": 1}, status="SUPPORTED", value=20.0, provenance=(ref,)),
        )
    r_unit = apply_fact_change(
        j, "wm-dag", "A",
        make_fact("A", unit={"EUR": 1}, status="SUPPORTED", value=20.0, provenance=(ref,)),
        allow_unit_change=True,
    )
    assert r_unit["version"].internal_consistency is False
    assert any(c.kind == ContradictionKind.UNIT_MISMATCH.value for c in r_unit["version"].contradictions)
    assert set(("B", "C", "D")).issubset(set(r_unit["newly_invalidated_nodes"]))

    # Fork sibling off v0 -> multiple heads -> ambiguous parent_version_id=None fails closed.
    r_sib = apply_fact_change(j, "wm-dag", "R", _f("R", 99.0), parent_version_id=v0.version_id, framing_id="alt")
    assert r_sib["version"].parent_version_id == v0.version_id
    with pytest.raises(WorldModelError, match="ambiguous parent version"):
        apply_fact_change(j, "wm-dag", "U", _f("U", 100.0))

    # Allowing new fact works explicitly.
    r_new = apply_fact_change(
        j, "wm-dag", "NEW_NODE", _f("NEW_NODE", 7.0), parent_version_id=r_sib["version"].version_id, allow_new_fact=True
    )
    assert "NEW_NODE" in r_new["version"].fact_map


def test_allow_unit_change_with_downstream_formula_term_invalidates_cleanly() -> None:
    j = _make_journal()
    ref = _primary_ref()
    facts, edges = _pricing_model_facts(ref)
    v0 = record_version(j, "wm-funit", framing_id="base", facts=facts, causal_edges=edges)
    new_price = make_fact("price", unit={"EUR": 1, "tCO2e": -1}, status="SUPPORTED", value=42.0, provenance=(ref,))
    res = apply_fact_change(j, "wm-funit", "price", new_price, parent_version_id=v0.version_id, allow_unit_change=True)
    assert res["newly_invalidated_nodes"] == ("revenue",)
    assert res["version"].fact_map["revenue"].validity == NodeValidity.INVALIDATED.value
    assert res["version"].internal_consistency is False
    assert any(c.kind == ContradictionKind.UNIT_MISMATCH.value for c in res["version"].contradictions)


# ---------------------------------------------------------------------------
# 7. Contradictions & competing framings
# ---------------------------------------------------------------------------


def test_contradictions_preserved_resolved_and_competing_framings_compared() -> None:
    j = _make_journal()
    ref_a = _primary_ref("doc:a", "40 USD")
    ref_b = _primary_ref("doc:b", "65 USD")

    # Single-position contradiction rejected.
    with pytest.raises(WorldModelError, match="2.."):
        make_contradiction(
            fact_keys=("price",),
            kind="VALUE_CONFLICT",
            description="only one view",
            positions=(ContradictionPosition(label="only", value=40.0, unit={"USD": 1}, provenance=(ref_a,)),),
        )

    facts_a, edges_a = _pricing_model_facts(ref_a)
    ctr = _two_position_contradiction("price")
    v_a = record_version(
        j,
        "wm-compete",
        framing_id="conservative",
        facts=facts_a,
        causal_edges=edges_a,
        assumptions=("slow demand growth",),
        contradictions=(ctr,),
    )
    assert v_a.internal_consistency is False
    assert v_a.model_status == "CONTRADICTED"
    assert [p.value for p in v_a.contradictions[0].positions] == [40.0, 65.0]  # never averaged

    # Contradiction persists across forks unless explicitly resolved.
    r_still = apply_fact_change(
        j,
        "wm-compete",
        "volume",
        make_fact("volume", unit={"tCO2e": 1}, status="SUPPORTED", value=120.0, provenance=(ref_a,)),
        parent_version_id=v_a.version_id,
    )
    assert len(r_still["version"].contradictions) == 1
    assert r_still["version"].contradictions[0].resolution_status == ResolutionStatus.OPEN.value

    # Resolving requires non-empty resolution_note and resolution_evidence_refs for RESOLVED_BY_EVIDENCE.
    with pytest.raises(WorldModelError):
        resolve_contradiction(ctr, resolution_status="RESOLVED_BY_EVIDENCE", resolution_note="settled")
    with pytest.raises(WorldModelError):
        resolve_contradiction(ctr, resolution_status="SUPERSEDED", resolution_note="   ")

    ctr_resolved = resolve_contradiction(
        ctr,
        resolution_status="RESOLVED_BY_EVIDENCE",
        resolution_note="verified against executed settlement invoice",
        resolution_evidence_refs=("inv:2026-0991",),
    )
    assert ctr.resolution_status == "OPEN"  # original untouched

    r_res = apply_fact_change(
        j,
        "wm-compete",
        "price",
        make_fact("price", unit={"USD": 1, "tCO2e": -1}, status="SUPPORTED", value=50.0, provenance=(ref_b,)),
        parent_version_id=v_a.version_id,
        resolved_contradictions=(ctr_resolved,),
    )
    assert r_res["version"].contradictions[0].resolution_status == "RESOLVED_BY_EVIDENCE"
    assert r_res["version"].internal_consistency is True

    # Competing framing referencing peer version_id.
    facts_b = [
        make_fact("price", unit={"EUR": 1, "tCO2e": -1}, status="SUPPORTED", value=60.0, provenance=(ref_b,)),
        make_fact("volume", unit={"tCO2e": 1}, status="SUPPORTED", value=150.0, provenance=(ref_b,)),
        make_fact("revenue", unit={"EUR": 1}, status="SUPPORTED", value=9000.0, formula_term="price*volume", provenance=(ref_b,)),
    ]
    v_b = record_version(
        j,
        "wm-compete",
        framing_id="expansion",
        facts=facts_b,
        causal_edges=edges_a,
        assumptions=("rapid policy adoption",),
        disagreements_with=(v_a.version_id,),
    )
    with pytest.raises(WorldModelError, match="itself"):
        record_version(
            j, "wm-compete", framing_id="self-ref", facts=facts_b, causal_edges=edges_a,
            version_id="v-self", disagreements_with=("v-self",),
        )

    hist = replay_world_model(j, "wm-compete")
    assert v_b.version_id in hist.heads
    assert len(hist.heads) >= 2

    diff = compare_versions(v_a, v_b)
    assert diff["authority_created"] is False
    assert diff["value_divergences"]["price"]["a_value"] == 45.0
    assert diff["value_divergences"]["price"]["b_value"] == 60.0
    assert "price" in diff["unit_mismatches"]
    assert "revenue" in diff["unit_mismatches"]
    assert diff["assumption_diffs"]["only_in_a"] == ("slow demand growth",)
    assert diff["assumption_diffs"]["only_in_b"] == ("rapid policy adoption",)


# ---------------------------------------------------------------------------
# 8. Provenance source verification, canary leak guard & pure-stdlib imports
# ---------------------------------------------------------------------------


def test_verify_provenance_canary_leak_and_pure_stdlib_imports() -> None:
    text = "Settlement clearing price €50/tCO₂ confirmed in Q4."
    start = text.index("€50/tCO₂")
    end = start + len("€50/tCO₂")
    ref = _primary_ref(
        "doc:q4",
        "€50/tCO₂",
        source_digest=digest(text),
        span_start=start,
        span_end=end,
    )
    fact = make_fact("price", unit={"EUR": 1, "tCO2e": -1}, status="SUPPORTED", value=50.0, provenance=(ref,))
    assert verify_provenance_against_sources(fact, {"doc:q4": text})["ok"] is True

    bad_digest = verify_provenance_against_sources(fact, {"doc:q4": text + " extra"})
    assert bad_digest["ok"] is False
    assert bad_digest["checks"][0]["error"] == "DIGEST_MISMATCH"

    ref_no_dig = _primary_ref("doc:q4", "€50/tCO₂", span_start=start, span_end=end)
    fact_no_dig = make_fact("price", unit={"EUR": 1, "tCO2e": -1}, status="SUPPORTED", value=50.0, provenance=(ref_no_dig,))
    bad_span = verify_provenance_against_sources(fact_no_dig, {"doc:q4": "shifted " + text})
    assert bad_span["ok"] is False
    assert bad_span["checks"][0]["error"] == "SPAN_QUOTE_MISMATCH"

    # Canary tripwire blocks emission completely when private_secrets appears.
    secret = "CANARY_RESERVE_FLOOR_42917"
    j = _make_journal()
    leaky_fact = make_fact(
        "price", unit={"USD": 1}, status="SUPPORTED", value=50.0, provenance=(ref,), notes=f"floor={secret}"
    )
    with pytest.raises(CanaryLeakError):
        record_version(j, "wm-canary", framing_id="f1", facts=[leaky_fact], private_secrets=(secret,))
    assert j.replay("world_model.") == []

    # Pure-stdlib top-level import check (heavy optional packages must not be imported).
    probe = subprocess.check_output(
        [
            sys.executable,
            "-c",
            (
                "import sys, greg.cognition.world_model; "
                "heavy = [m for m in ('numpy','scipy','sympy','z3','ortools') if m in sys.modules]; "
                "print(','.join(heavy))"
            ),
        ],
        text=True,
    ).strip()
    assert probe == "", f"unexpected heavy imports loaded: {probe}"


# ---------------------------------------------------------------------------
# 9. Iter 2 Hardening: canary generator, contradiction immutability,
#    full replay validation, truth/vacuity invariants, anti-laundering & diffs
# ---------------------------------------------------------------------------


def _re_sign_version(payload: dict[str, object]) -> dict[str, object]:
    body = {k: v for k, v in payload.items() if k != "version_digest"}
    out = dict(body)
    out["version_digest"] = digest(body)
    return out


def _emit_raw(journal: Journal, event_type: str, event_id: str, payload: dict[str, object], *, causal_parent: str | None = None) -> None:
    journal.spine.emit(
        Event(
            type=f"greg.{event_type}",
            source=SOURCE,
            actor=journal.actor,
            legal_principal=PRINCIPAL,
            event_id=event_id,
            payload=payload,
            causal_parent=causal_parent,
        )
    )


def test_generator_private_secrets_and_non_str_entries_blocked() -> None:
    secret = "CANARY_GEN_SECRET_88211"
    ref = _primary_ref()
    facts, edges = _pricing_model_facts(ref)

    ctr_secret = make_contradiction(
        fact_keys=("price",),
        kind="VALUE_CONFLICT",
        description=f"dispute leaks {secret}",
        positions=(
            ContradictionPosition(label="a", value=40.0, unit={"USD": 1, "tCO2e": -1}, provenance=(ref,)),
            ContradictionPosition(label="b", value=65.0, unit={"USD": 1, "tCO2e": -1}, provenance=(ref,)),
        ),
    )

    j1 = _make_journal()
    with pytest.raises(CanaryLeakError):
        record_version(
            j1, "wm-gen-ctr", framing_id="f1", facts=facts, causal_edges=edges,
            contradictions=(ctr_secret,), private_secrets=(s for s in [secret]),
        )
    assert j1.replay("world_model.") == []

    # Generator secret in apply_fact_change reason (also kills M19_drop_inv_preview_canary).
    j2 = _make_journal()
    v0 = record_version(j2, "wm-gen-rsn", framing_id="f1", facts=facts, causal_edges=edges)
    before = len(j2.replay("world_model."))
    new_price = make_fact("price", unit={"USD": 1, "tCO2e": -1}, status="SUPPORTED", value=52.0, provenance=(ref,))
    with pytest.raises(CanaryLeakError):
        apply_fact_change(
            j2, "wm-gen-rsn", "price", new_price,
            parent_version_id=v0.version_id, reason=f"secret={secret}",
            private_secrets=(s for s in [secret]),
        )
    assert len(j2.replay("world_model.")) == before

    # Generator secret in apply_fact_change contradictions.
    with pytest.raises(CanaryLeakError):
        apply_fact_change(
            j2, "wm-gen-rsn", "price", new_price,
            parent_version_id=v0.version_id, contradictions=(ctr_secret,),
            private_secrets=(s for s in [secret]),
        )
    assert len(j2.replay("world_model.")) == before

    class _StrSub(str):
        pass

    for bad_secrets in (secret, b"sec", bytearray(b"sec"), 123, [123], [b"sec"], [_StrSub("sec")]):
        with pytest.raises(WorldModelError):
            record_version(j1, "wm-bad-sec", framing_id="f1", facts=facts, private_secrets=bad_secrets)  # type: ignore[arg-type]


def test_resolved_contradictions_immutability_and_unit_ctr_collision() -> None:
    j = _make_journal()
    ref = _primary_ref()
    facts, edges = _pricing_model_facts(ref)
    ctr = _two_position_contradiction("price", severity="critical")
    v0 = record_version(j, "wm-imm-ctr", framing_id="f1", facts=facts, causal_edges=edges, contradictions=(ctr,))
    new_price = make_fact("price", unit={"USD": 1, "tCO2e": -1}, status="SUPPORTED", value=50.0, provenance=(ref,))

    # Tampering each immutable field on resolved_contradictions must fail closed.
    bad_variants = [
        ContradictionRecord(
            contradiction_id=ctr.contradiction_id, fact_keys=("volume",), kind=ctr.kind,
            description=ctr.description, positions=ctr.positions, severity=ctr.severity,
            resolution_status="SUPERSEDED", resolution_note="tampered keys",
        ),
        ContradictionRecord(
            contradiction_id=ctr.contradiction_id, fact_keys=ctr.fact_keys, kind="ASSUMPTION_CONFLICT",
            description=ctr.description, positions=ctr.positions, severity=ctr.severity,
            resolution_status="SUPERSEDED", resolution_note="tampered kind",
        ),
        ContradictionRecord(
            contradiction_id=ctr.contradiction_id, fact_keys=ctr.fact_keys, kind=ctr.kind,
            description="rewritten harmless conflict", positions=ctr.positions, severity=ctr.severity,
            resolution_status="SUPERSEDED", resolution_note="tampered desc",
        ),
        ContradictionRecord(
            contradiction_id=ctr.contradiction_id, fact_keys=ctr.fact_keys, kind=ctr.kind,
            description=ctr.description,
            positions=(
                ContradictionPosition(label="broker_a", value=40, unit={"USD": 1, "tCO2e": -1}, provenance=(ctr.positions[0].provenance[0],)),
                ctr.positions[1],
            ),
            severity=ctr.severity,
            resolution_status="SUPERSEDED", resolution_note="int-vs-float value tamper",
        ),
        ContradictionRecord(
            contradiction_id=ctr.contradiction_id, fact_keys=ctr.fact_keys, kind=ctr.kind,
            description=ctr.description, positions=ctr.positions, severity="minor",
            resolution_status="SUPERSEDED", resolution_note="tampered severity",
        ),
    ]
    for bad_rc in bad_variants:
        with pytest.raises(WorldModelError, match="immutable parent fields"):
            apply_fact_change(
                j, "wm-imm-ctr", "price", new_price,
                parent_version_id=v0.version_id, resolved_contradictions=(bad_rc,),
            )

    # Duplicate and unknown resolved_contradictions refused.
    good_rc = resolve_contradiction(
        ctr, resolution_status="RESOLVED_BY_EVIDENCE",
        resolution_note="invoice settled", resolution_evidence_refs=("inv:1",),
    )
    with pytest.raises(WorldModelError, match="duplicate resolved"):
        apply_fact_change(
            j, "wm-imm-ctr", "price", new_price,
            parent_version_id=v0.version_id, resolved_contradictions=(good_rc, good_rc),
        )
    unknown_rc = make_contradiction(
        fact_keys=("price",), kind="VALUE_CONFLICT", description="unknown",
        positions=ctr.positions, resolution_status="SUPERSEDED", resolution_note="n/a",
    )
    with pytest.raises(WorldModelError, match="unknown contradiction_id"):
        apply_fact_change(
            j, "wm-imm-ctr", "price", new_price,
            parent_version_id=v0.version_id, resolved_contradictions=(unknown_rc,),
        )

    # Valid resolution succeeds; re-resolving an already-resolved parent contradiction fails closed.
    r1 = apply_fact_change(
        j, "wm-imm-ctr", "price", new_price,
        parent_version_id=v0.version_id, resolved_contradictions=(good_rc,),
    )
    re_res = resolve_contradiction(good_rc, resolution_status="SUPERSEDED", resolution_note="overwrite history")
    with pytest.raises(WorldModelError, match="already resolved"):
        apply_fact_change(
            j, "wm-imm-ctr", "volume",
            make_fact("volume", unit={"tCO2e": 1}, status="SUPPORTED", value=110.0, provenance=(ref,)),
            parent_version_id=r1["version"].version_id, resolved_contradictions=(re_res,),
        )

    # Auto-generated unit_ctr collision with caller-supplied contradiction raises WorldModelError.
    j_u = _make_journal()
    vu = record_version(j_u, "wm-unit-col", framing_id="f1", facts=facts, causal_edges=edges)
    old_price = vu.fact_map["price"]
    eur_price = make_fact("price", unit={"EUR": 1, "tCO2e": -1}, status="SUPPORTED", value=42.0, provenance=(ref,))
    predicted_unit_ctr = make_contradiction(
        fact_keys=("price",),
        kind="UNIT_MISMATCH",
        description='unit changed for price: {"USD":1,"tCO2e":-1} -> {"EUR":1,"tCO2e":-1}',
        positions=(
            ContradictionPosition(
                label=f"parent:{vu.version_id}", value=old_price.value, unit=old_price.unit,
                uncertainty_interval=old_price.uncertainty_interval, provenance=old_price.provenance,
                source_version_id=vu.version_id,
            ),
            ContradictionPosition(
                label="updated_fact", value=eur_price.value, unit=eur_price.unit,
                uncertainty_interval=eur_price.uncertainty_interval, provenance=eur_price.provenance,
            ),
        ),
        severity="material",
    )
    colliding = ContradictionRecord(
        contradiction_id=predicted_unit_ctr.contradiction_id,
        fact_keys=("price",), kind="ASSUMPTION_CONFLICT", description="caller collision",
        positions=ctr.positions, severity="minor",
    )
    with pytest.raises(WorldModelError, match="collides"):
        apply_fact_change(
            j_u, "wm-unit-col", "price", eur_price,
            parent_version_id=vu.version_id, allow_unit_change=True, contradictions=(colliding,),
        )


def test_replay_recomputes_metrics_bounds_keys_order_invalidations_and_cycles() -> None:
    ref_syn = _syn_ref()
    syn_facts, syn_edges = _pricing_model_facts(ref_syn)
    j_syn = _make_journal()
    v_syn = record_version(j_syn, "wm-rep", framing_id="f1", facts=syn_facts, causal_edges=syn_edges)
    base_ev = j_syn.spine.latest(v_syn.event_id)
    assert base_ev is not None
    base_p = dict(base_ev.payload)

    def _expect_replay_err(payload: dict[str, object], match: str) -> None:
        jt = _make_journal()
        _emit_raw(jt, VERSION_EVENT_KIND, fact_id(VERSION_EVENT_KIND, ["wm-rep", str(payload["version_id"])]), _re_sign_version(payload))
        with pytest.raises(WorldModelIntegrityError, match=match):
            replay_world_model(jt, "wm-rep")

    # Forged externally_verified / has_synthetic_provenance / evidence_grounded / model_status / truth_note.
    _expect_replay_err({**base_p, "has_synthetic_provenance": False, "evidence_grounded": True, "externally_verified": True}, "mismatch")
    _expect_replay_err({**base_p, "model_status": "CONTESTED"}, "mismatch")
    _expect_replay_err({**base_p, "truth_note": "PROVEN EMPIRICAL TRUTH"}, "truth_note")
    _expect_replay_err({**base_p, "extra_field": 1}, "key mismatch")

    # Extra key on nested fact.
    bad_fact = dict(base_p["facts"][0])
    bad_fact["extra"] = True
    _expect_replay_err({**base_p, "facts": [bad_fact, *base_p["facts"][1:]]}, "key mismatch")

    # Unsorted facts / edges / disagreements / invalidated_nodes mismatch.
    _expect_replay_err({**base_p, "facts": list(reversed(base_p["facts"]))}, "sorted")
    _expect_replay_err({**base_p, "causal_edges": list(reversed(base_p["causal_edges"]))}, "sorted")
    _expect_replay_err({**base_p, "disagreements_with": ["v-b", "v-a"]}, "sorted")
    _expect_replay_err({**base_p, "contradiction_ids": ["ctr-b", "ctr-a"]}, "sorted")
    _expect_replay_err({**base_p, "invalidated_nodes": ["revenue"]}, "invalidated_nodes mismatch")
    _expect_replay_err({**base_p, "changed_fact_key": "price"}, "root version")
    _expect_replay_err({**base_p, "newly_invalidated_nodes": ["revenue"]}, "newly_invalidated_nodes")
    _expect_replay_err({**base_p, "parent_version_id": base_p["version_id"]}, "own parent")

    # MAX_* caps on replay.
    _expect_replay_err({**base_p, "assumptions": [f"a{i}" for i in range(65)]}, "MAX_ASSUMPTIONS")
    _expect_replay_err({**base_p, "disagreements_with": [f"d-{i:03d}" for i in range(65)]}, "MAX_DISAGREEMENTS")
    _expect_replay_err({**base_p, "contradiction_ids": [f"ctr-{i:03d}" for i in range(257)]}, "MAX_CONTRADICTIONS")
    extra_facts = []
    for i in range(257):
        fk = f"f_{i:03d}"
        extra_facts.append(make_fact(fk, unit={}, status="MISSING_DATA").to_dict())
    _expect_replay_err({**base_p, "facts": extra_facts, "causal_edges": []}, "MAX_FACTS")

    # UNIT_MISMATCH forged internal_consistency=True rejected on replay.
    bad_u_facts = [
        base_p["facts"][0],
        base_p["facts"][1],
        {**base_p["facts"][2], "unit": {"hectare": 1}},
    ]
    _expect_replay_err({**base_p, "facts": bad_u_facts, "internal_consistency": True, "consistency_findings": [], "model_status": "SUPPORTED"}, "mismatch")

    # truth_note enforced even when missing_ctrs is non-empty.
    ctr1 = _two_position_contradiction("price")
    ctr2 = make_contradiction(
        fact_keys=("volume",), kind="VALUE_CONFLICT", description="vol conflict",
        positions=(
            ContradictionPosition(label="v1", value=90.0, unit={"tCO2e": 1}, provenance=(_primary_ref(),)),
            ContradictionPosition(label="v2", value=110.0, unit={"tCO2e": 1}, provenance=(_primary_ref(),)),
        ),
    )
    j_c = _make_journal()
    vc = record_version(j_c, "wm-ctr-chk", framing_id="f1", facts=syn_facts, causal_edges=syn_edges, contradictions=(ctr1, ctr2))
    vc_ev = j_c.spine.latest(vc.event_id)
    assert vc_ev is not None
    j_tn = _make_journal()
    _emit_raw(j_tn, VERSION_EVENT_KIND, vc_ev.event_id, _re_sign_version({**vc_ev.payload, "truth_note": "fake note"}))
    with pytest.raises(WorldModelIntegrityError, match="truth_note"):
        replay_world_model(j_tn, "wm-ctr-chk")

    # 1-of-2 crash still validates present contradiction's schema & authority_created=False.
    c1_ev = j_c.spine.latest(fact_id(CONTRADICTION_EVENT_KIND, ["wm-ctr-chk", vc.version_id, ctr1.contradiction_id]))
    assert c1_ev is not None
    j_1of2_ok = _make_journal()
    _emit_raw(j_1of2_ok, VERSION_EVENT_KIND, vc_ev.event_id, dict(vc_ev.payload))
    _emit_raw(j_1of2_ok, CONTRADICTION_EVENT_KIND, c1_ev.event_id, dict(c1_ev.payload))
    h_1of2 = replay_world_model(j_1of2_ok, "wm-ctr-chk")
    assert h_1of2.incomplete_versions == (vc.version_id,)
    j_1of2_bad = _make_journal()
    _emit_raw(j_1of2_bad, VERSION_EVENT_KIND, vc_ev.event_id, dict(vc_ev.payload))
    _emit_raw(j_1of2_bad, CONTRADICTION_EVENT_KIND, c1_ev.event_id, {**c1_ev.payload, "extra": 1})
    with pytest.raises(WorldModelIntegrityError, match="key mismatch"):
        replay_world_model(j_1of2_bad, "wm-ctr-chk")
    j_1of2_auth = _make_journal()
    _emit_raw(j_1of2_auth, VERSION_EVENT_KIND, vc_ev.event_id, dict(vc_ev.payload))
    _emit_raw(j_1of2_auth, CONTRADICTION_EVENT_KIND, c1_ev.event_id, {**c1_ev.payload, "authority_created": True})
    with pytest.raises(WorldModelIntegrityError, match="authority_created"):
        replay_world_model(j_1of2_auth, "wm-ctr-chk")

    # Unexpected extra contradiction event (kills M09) and unknown fact_keys (kills M23).
    j_extra_ctr = _make_journal()
    _emit_raw(j_extra_ctr, VERSION_EVENT_KIND, base_ev.event_id, dict(base_ev.payload))
    extra_cp = {"schema_version": "world-model/1", "world_model_id": "wm-rep", "version_id": v_syn.version_id, **ctr1.to_dict(), "authority_created": False}
    _emit_raw(j_extra_ctr, CONTRADICTION_EVENT_KIND, fact_id(CONTRADICTION_EVENT_KIND, ["wm-rep", v_syn.version_id, ctr1.contradiction_id]), extra_cp)
    with pytest.raises(WorldModelIntegrityError, match="unexpected contradiction"):
        replay_world_model(j_extra_ctr, "wm-rep")

    bad_fk_ctr = make_contradiction(
        fact_keys=("nonexistent",), kind="VALUE_CONFLICT", description="bad fk",
        positions=ctr1.positions,
    )
    j_bad_fk = _make_journal()
    bad_fk_p = _re_sign_version({
        **base_p,
        "contradiction_ids": [bad_fk_ctr.contradiction_id],
        "contradictions_digest": digest([bad_fk_ctr.to_dict()]),
    })
    _emit_raw(j_bad_fk, VERSION_EVENT_KIND, base_ev.event_id, bad_fk_p)
    _emit_raw(
        j_bad_fk, CONTRADICTION_EVENT_KIND,
        fact_id(CONTRADICTION_EVENT_KIND, ["wm-rep", v_syn.version_id, bad_fk_ctr.contradiction_id]),
        {"schema_version": "world-model/1", "world_model_id": "wm-rep", "version_id": v_syn.version_id, **bad_fk_ctr.to_dict(), "authority_created": False},
    )
    with pytest.raises(WorldModelIntegrityError, match="unknown fact key"):
        replay_world_model(j_bad_fk, "wm-rep")

    # Orphan contradiction (kills M07) and orphan invalidation (kills M08).
    j_orph = _make_journal()
    _emit_raw(
        j_orph, CONTRADICTION_EVENT_KIND,
        fact_id(CONTRADICTION_EVENT_KIND, ["wm-orph", "v-orph-c", ctr1.contradiction_id]),
        {"schema_version": "world-model/1", "world_model_id": "wm-orph", "version_id": "v-orph-c", **ctr1.to_dict(), "authority_created": False},
    )
    _emit_raw(
        j_orph, INVALIDATED_EVENT_KIND,
        fact_id(INVALIDATED_EVENT_KIND, ["wm-orph", "v-orph-i", "price"]),
        {
            "schema_version": "world-model/1", "world_model_id": "wm-orph", "version_id": "v-orph-i",
            "parent_version_id": "v-p", "changed_fact_key": "price",
            "old_fact_digest": None, "new_fact_digest": "sha256:" + "0" * 64,
            "newly_invalidated_nodes": [], "invalidated_nodes": [], "unaffected_nodes": [],
            "reason": "orphan", "authority_created": False,
        },
    )
    assert replay_world_model(j_orph, "wm-orph").incomplete_versions == ("v-orph-c", "v-orph-i")

    # Companion world_model.invalidated tamper matrix & root/extra invalidation checks.
    j_inv = _make_journal()
    ref_p = _primary_ref()
    pf, pe = _pricing_model_facts(ref_p)
    vp = record_version(j_inv, "wm-inv", framing_id="f1", facts=pf, causal_edges=pe)
    res_f = apply_fact_change(
        j_inv, "wm-inv", "price",
        make_fact("price", unit={"USD": 1, "tCO2e": -1}, status="SUPPORTED", value=55.0, provenance=(ref_p,)),
        parent_version_id=vp.version_id,
    )
    vp_ev = j_inv.spine.latest(vp.event_id)
    vf_ev = j_inv.spine.latest(res_f["version_event_id"])
    iv_ev = j_inv.spine.latest(res_f["invalidated_event_id"])
    assert vp_ev is not None and vf_ev is not None and iv_ev is not None

    inv_tampers = [
        ("parent_version_id", "wrong-parent", "parent_version_id mismatch"),
        ("newly_invalidated_nodes", [], "newly_invalidated_nodes mismatch"),
        ("invalidated_nodes", [], "invalidated_nodes mismatch"),
        ("old_fact_digest", "sha256:" + "f" * 64, "old_fact_digest mismatch"),
        ("new_fact_digest", "sha256:" + "e" * 64, "new_fact_digest mismatch"),
        ("unaffected_nodes", [], "unaffected_nodes mismatch"),
        ("extra", 1, "key mismatch"),
    ]
    for k, val, msg in inv_tampers:
        jt = _make_journal()
        _emit_raw(jt, VERSION_EVENT_KIND, vp_ev.event_id, dict(vp_ev.payload))
        _emit_raw(jt, VERSION_EVENT_KIND, vf_ev.event_id, dict(vf_ev.payload))
        _emit_raw(jt, INVALIDATED_EVENT_KIND, iv_ev.event_id, {**iv_ev.payload, k: val})
        with pytest.raises(WorldModelIntegrityError, match=msg):
            replay_world_model(jt, "wm-inv")

    # Root version carrying an invalidation event rejected.
    j_root_inv = _make_journal()
    _emit_raw(j_root_inv, VERSION_EVENT_KIND, vp_ev.event_id, dict(vp_ev.payload))
    _emit_raw(
        j_root_inv, INVALIDATED_EVENT_KIND,
        fact_id(INVALIDATED_EVENT_KIND, ["wm-inv", vp.version_id, "price"]),
        {**iv_ev.payload, "version_id": vp.version_id},
    )
    with pytest.raises(WorldModelIntegrityError, match="unexpected world_model.invalidated"):
        replay_world_model(j_root_inv, "wm-inv")

    # Extra invalidation event with wrong changed_fact_key on fork rejected.
    j_extra_inv = _make_journal()
    _emit_raw(j_extra_inv, VERSION_EVENT_KIND, vp_ev.event_id, dict(vp_ev.payload))
    _emit_raw(j_extra_inv, VERSION_EVENT_KIND, vf_ev.event_id, dict(vf_ev.payload))
    _emit_raw(j_extra_inv, INVALIDATED_EVENT_KIND, iv_ev.event_id, dict(iv_ev.payload))
    _emit_raw(
        j_extra_inv, INVALIDATED_EVENT_KIND,
        fact_id(INVALIDATED_EVENT_KIND, ["wm-inv", res_f["version"].version_id, "volume"]),
        {**iv_ev.payload, "changed_fact_key": "volume"},
    )
    with pytest.raises(WorldModelIntegrityError, match="unexpected invalidation"):
        replay_world_model(j_extra_inv, "wm-inv")

    # Self-parent rejected even with validate_refs=False; 2-node parent cycle rejected on replay.
    j_cyc = _make_journal()
    with pytest.raises(WorldModelError, match="own parent"):
        record_version(j_cyc, "wm-cyc", framing_id="f1", facts=pf, causal_edges=pe, version_id="v-self", parent_version_id="v-self", validate_refs=False)
    va = record_version(j_cyc, "wm-cyc", framing_id="f1", facts=pf, causal_edges=pe, version_id="v-a", parent_version_id="v-b", validate_refs=False)
    record_version(j_cyc, "wm-cyc", framing_id="f2", facts=pf, causal_edges=pe, version_id="v-b", parent_version_id=va.version_id, validate_refs=False)
    with pytest.raises(WorldModelIntegrityError, match="parent cycle"):
        replay_world_model(j_cyc, "wm-cyc")
    with pytest.raises(WorldModelIntegrityError, match="parent cycle"):
        apply_fact_change(j_cyc, "wm-cyc", "price", make_fact("price", unit={"USD": 1, "tCO2e": -1}, status="SUPPORTED", value=99.0, provenance=(ref_p,)))


def test_verification_status_vacuity_expiry_and_unit_mismatch_hardening() -> None:
    j = _make_journal()
    ver_ref = _primary_ref(
        "doc:audit-ok", "audited", externally_verified=True,
        verification_ref="aud-9", expires_at="2027-01-01T00:00:00Z",
    )
    syn_ref = _syn_ref()

    # Empty model -> MISSING_DATA (never SUPPORTED), vacuous require_grounded_values fails closed.
    v_empty = record_version(j, "wm-vac", framing_id="empty", facts=())
    assert v_empty.model_status == "MISSING_DATA"
    assert v_empty.evidence_grounded is False
    assert v_empty.externally_verified is False
    empty_rg = require_grounded_values(v_empty, strict=False)
    assert empty_rg["ok"] is False and empty_rg["missing"] == {"__required__": "NO_REQUIRED_FACTS"}
    with pytest.raises(MissingDataError):
        require_grounded_values(v_empty, strict=True)

    # All optional facts (kills M01, M02, chal_2 M17/M23).
    f_opt = make_fact("opt", unit={}, status="SUPPORTED", value=1.0, provenance=(ver_ref,), required=False)
    v_opt = record_version(j, "wm-vac", framing_id="all-opt", facts=(f_opt,), as_of="2026-12-25T00:00:00Z")
    assert v_opt.evidence_grounded is False
    assert v_opt.externally_verified is False
    assert require_grounded_values(v_opt, strict=False)["missing"] == {"__required__": "NO_REQUIRED_FACTS"}
    with pytest.raises(MissingDataError):
        require_grounded_values(v_opt, strict=True)

    # Required CONTRADICTED and CONTESTED facts block both evidence_grounded and externally_verified.
    f_req_ctr = make_fact("p", unit={}, status="CONTRADICTED", value=1.0, provenance=(ver_ref,))
    v_rc = record_version(j, "wm-vac", framing_id="req-ctr", facts=(f_req_ctr,), as_of="2026-12-25T00:00:00Z")
    assert v_rc.model_status == "CONTRADICTED"
    assert v_rc.evidence_grounded is False and v_rc.externally_verified is False

    f_req_con = make_fact("p", unit={}, status="CONTESTED", value=1.0, provenance=(ver_ref,))
    v_rn = record_version(j, "wm-vac", framing_id="req-con", facts=(f_req_con,), as_of="2026-12-25T00:00:00Z")
    assert v_rn.model_status == "CONTESTED"
    assert v_rn.evidence_grounded is False and v_rn.externally_verified is False

    # Optional CONTRADICTED / CONTESTED facts alongside required verified fact block externally_verified.
    f_req_ok = make_fact("ok", unit={}, status="SUPPORTED", value=1.0, provenance=(ver_ref,), required=True)
    f_opt_ctr = make_fact("bad", unit={}, status="CONTRADICTED", value=2.0, provenance=(syn_ref,), required=False)
    v_mix = record_version(j, "wm-vac", framing_id="opt-ctr", facts=(f_req_ok, f_opt_ctr), as_of="2026-12-25T00:00:00Z")
    assert v_mix.model_status == "CONTRADICTED"
    assert v_mix.has_synthetic_provenance is True
    assert v_mix.externally_verified is False

    f_opt_con = make_fact("c", unit={}, status="CONTESTED", value=2.0, provenance=(ver_ref,), required=False)
    v_mix2 = record_version(j, "wm-vac", framing_id="opt-con", facts=(f_req_ok, f_opt_con), as_of="2026-12-25T00:00:00Z")
    assert v_mix2.model_status == "CONTESTED"
    assert v_mix2.externally_verified is False

    # Mixed primary(externally_verified=True) + synthetic on same required fact (kills M04).
    f_req_mix = make_fact("mx", unit={}, status="SUPPORTED", value=1.0, provenance=(ver_ref, syn_ref), required=True)
    v_rmix = record_version(j, "wm-vac", framing_id="req-mix-syn", facts=(f_req_mix,), as_of="2026-12-25T00:00:00Z")
    assert v_rmix.has_synthetic_provenance is True
    assert v_rmix.evidence_grounded is True
    assert v_rmix.externally_verified is False

    # Exact expiry boundary expires_at == as_of is expired (kills M06).
    v_eq_exp = record_version(j, "wm-vac", framing_id="eq-exp", facts=(f_req_ok,), as_of="2027-01-01T00:00:00Z")
    assert v_eq_exp.evidence_grounded is False and v_eq_exp.externally_verified is False

    # Non-empty invalidated_nodes blocks externally_verified and sets UNRESOLVED_ABSTAIN (kills M03, M21).
    pf, pe = _pricing_model_facts(ver_ref)
    vp = record_version(j, "wm-inv-ev", framing_id="base", facts=pf, causal_edges=pe, as_of="2026-12-25T00:00:00Z")
    assert vp.externally_verified is True and vp.model_status == "SUPPORTED"
    r_inv = apply_fact_change(
        j, "wm-inv-ev", "price",
        make_fact("price", unit={"USD": 1, "tCO2e": -1}, status="SUPPORTED", value=48.0, provenance=(ver_ref,)),
    )
    assert r_inv["version"].invalidated_nodes == ("revenue",)
    assert r_inv["version"].externally_verified is False
    assert r_inv["version"].model_status == "UNRESOLVED_ABSTAIN"

    # UNIT_MISMATCH with strict_units=False blocks externally_verified (kills M20).
    bad_u = [pf[0], pf[1], make_fact("revenue", unit={"hectare": 1}, status="SUPPORTED", value=4500.0, formula_term="price*volume", provenance=(ver_ref,))]
    v_bu = record_version(j, "wm-vac", framing_id="unit-mm", facts=bad_u, causal_edges=pe, strict_units=False, as_of="2026-12-25T00:00:00Z")
    assert v_bu.internal_consistency is False
    assert v_bu.externally_verified is False
    assert v_bu.model_status == "UNRESOLVED_ABSTAIN"

    # Open material contradiction on primary-verified model blocks consistency, grounded, ext_ver.
    v_mctr = record_version(
        j, "wm-vac", framing_id="mat-ctr", facts=pf, causal_edges=pe,
        contradictions=(_two_position_contradiction("price", severity="material"),),
        as_of="2026-12-25T00:00:00Z",
    )
    assert v_mctr.internal_consistency is False
    assert v_mctr.model_status == "CONTRADICTED"
    assert v_mctr.evidence_grounded is False
    assert v_mctr.externally_verified is False

    # verify_provenance_against_sources fails closed on empty provenance.
    no_prov_fact = make_fact("u", unit={}, status="MISSING_DATA")
    vp_res = verify_provenance_against_sources(no_prov_fact, {"doc:a": "text"})
    assert vp_res["ok"] is False and vp_res["checks"][0]["error"] == "NO_PROVENANCE"


def test_str_subclass_regex_newline_synthetic_variants_and_unit_dim_cap() -> None:
    class _EvilSyntheticStr(str):
        def startswith(self, prefix: object, start: int = 0, end: int | None = None) -> bool:
            return False

        def __eq__(self, other: object) -> bool:
            return False if other == SYNTHETIC_SOURCE_PREFIX else super().__eq__(other)

        def __hash__(self) -> int:
            return super().__hash__()

    with pytest.raises(WorldModelError):
        ProvenanceRef(_EvilSyntheticStr("SYNTHETIC_CASE_STUDY:launder"), "q", source_quality="primary", externally_verified=True, verification_ref="v1")
    with pytest.raises(WorldModelError):
        normalize_unit({_EvilSyntheticStr("USD"): 1})
    with pytest.raises(WorldModelError):
        make_fact(_EvilSyntheticStr("price"), unit={}, status="MISSING_DATA")

    # Trailing newline rejected across ID_RE, FACT_KEY_RE, DIGEST_RE.
    ref = _primary_ref()
    with pytest.raises(WorldModelError):
        ProvenanceRef("doc:1", "q", source_digest="sha256:" + "a" * 64 + "\n")
    with pytest.raises(WorldModelError):
        make_fact("price\n", unit={}, status="MISSING_DATA")
    j = _make_journal()
    f_ok = make_fact("price", unit={}, status="SUPPORTED", value=10, provenance=(ref,))
    for kw in ({"world_model_id": "wm-nl\n"}, {"framing_id": "f1\n"}, {"version_id": "v1\n"}):
        with pytest.raises(WorldModelError):
            record_version(
                j, kw.get("world_model_id", "wm-nl"),
                framing_id=kw.get("framing_id", "f1"),
                version_id=kw.get("version_id"),
                facts=(f_ok,),
            )

    # Synthetic laundering variants rejected with primary and accepted with synthetic.
    variants = (
        "synthetic_case_study",
        "synthetic_case_study:foo",
        "Synthetic_Case_Study:regen",
        "SYNTHETIC_CASE_STUDY/regen",
        "SYNTHETIC_CASE_STUDY_regen",
        "SYNTHETIC_CASE_STUDY-regen",
        "SYNTHETIC_CASE_STUDY regen",
        "SYNTHETIC_CASE_STUDY :regen",
        "doc:SYNTHETIC_CASE_STUDY:regen",
        "file:///data/SYNTHETIC_CASE_STUDY.json",
        "\u0421YNTHETIC_CASE_STUDY:regen",
        "SYNTHETI\u0421_\u0421ASE_STUDY:regen",
        "SYNTHETIC\u200b_CASE_STUDY:regen",
        "SYNTHETIC_CASE_STUDY\u200b",
        "SYNTHETIC_CASE_STUDY\u200b:foo",
        "\uff33\uff39\uff2e\uff34\uff28\uff25\uff34\uff29\uff23\uff3f\uff23\uff21\uff33\uff25\uff3f\uff33\uff34\uff35\uff24\uff39:x",
    )
    for vref in variants:
        with pytest.raises(WorldModelError, match="synthetic"):
            ProvenanceRef(vref, "q", source_quality="primary", externally_verified=True, verification_ref="v1")
        assert ProvenanceRef(vref, "q", source_quality="synthetic").source_quality == "synthetic"

    # MAX_UNIT_DIMS enforced BEFORE stripping zero exponents.
    with pytest.raises(WorldModelError, match="too many unit dimensions"):
        normalize_unit({f"d{i}": 0 for i in range(17)})
    with pytest.raises(WorldModelError, match="too many unit dimensions"):
        normalize_unit({f"d{i}": 0 for i in range(5000)})


def test_noop_metadata_diffs_sensitivity_downgrade_and_compare_versions_details() -> None:
    j = _make_journal()
    ref = _primary_ref()
    ref2 = _primary_ref("doc:edge-2", "updated causal study")
    facts, edges = _pricing_model_facts(ref)
    v0 = record_version(
        j, "wm-meta", framing_id="f0", facts=facts, causal_edges=edges,
        assumptions=("a0",), as_of="2026-12-25T00:00:00Z", sensitivity="restricted",
    )
    v_peer = record_version(j, "wm-meta", framing_id="peer", facts=facts, causal_edges=edges)
    same_price = v0.fact_map["price"]

    # Sensitivity downgrade blocked (restricted -> public), including on unchanged fact.
    with pytest.raises(WorldModelError, match="downgrade sensitivity"):
        apply_fact_change(j, "wm-meta", "price", same_price, parent_version_id=v0.version_id, sensitivity="public")

    # No-op metadata diffs must fork (kills M11, M12, M13, M14).
    for kwargs in (
        {"as_of": "2026-12-26T00:00:00Z"},
        {"framing_id": "f-new"},
        {"assumptions": ("a1",)},
        {"disagreements_with": (v_peer.version_id,)},
    ):
        res = apply_fact_change(j, "wm-meta", "price", same_price, parent_version_id=v0.version_id, **kwargs)
        assert res["changed"] is True and res["version_forked"] is True

    # compare_versions detects int-vs-float and int-vs-bool (kills M24) and edge sign/strength/provenance.
    f_int = make_fact("v", unit={}, status="SUPPORTED", value=45, provenance=(ref,))
    f_flt = make_fact("v", unit={}, status="SUPPORTED", value=45.0, provenance=(ref,))
    f_one = make_fact("b", unit={}, status="SUPPORTED", value=1, provenance=(ref,))
    f_true = make_fact("b", unit={}, status="SUPPORTED", value=True, provenance=(ref,))
    f_t = make_fact("t", unit={}, status="SUPPORTED", value=1, provenance=(ref,))

    va = record_version(
        j, "wm-cmp", framing_id="a", facts=(f_int, f_one, f_t),
        causal_edges=(CausalEdge("v", "t", "m", sign="positive", strength="high", provenance=(ref,)),),
    )
    vb = record_version(
        j, "wm-cmp", framing_id="b", facts=(f_flt, f_true, f_t),
        causal_edges=(CausalEdge("v", "t", "m", sign="negative", strength="low", provenance=(ref2,)),),
    )
    diff = compare_versions(va, vb)
    assert "v" in diff["value_divergences"]
    assert "b" in diff["value_divergences"]
    assert len(diff["edge_diffs"]["only_in_a"]) == 1
    assert len(diff["edge_diffs"]["only_in_b"]) == 1
    assert diff["edge_diffs"]["only_in_a"][0]["sign"] == "positive"
    assert diff["edge_diffs"]["only_in_b"][0]["sign"] == "negative"
    assert diff["edge_diffs"]["only_in_a"][0]["strength"] == "high"
    assert diff["edge_diffs"]["only_in_b"][0]["strength"] == "low"

    # Edge provenance-only change is detected.
    va_p = record_version(
        j, "wm-cmp-p", framing_id="a", facts=(f_int, f_t),
        causal_edges=(CausalEdge("v", "t", "m", sign="positive", strength="high", provenance=(ref,)),),
    )
    vb_p = record_version(
        j, "wm-cmp-p", framing_id="b", facts=(f_int, f_t),
        causal_edges=(CausalEdge("v", "t", "m", sign="positive", strength="high", provenance=(ref2,)),),
    )
    diff_p = compare_versions(va_p, vb_p)
    assert len(diff_p["edge_diffs"]["only_in_a"]) == 1
    assert len(diff_p["edge_diffs"]["only_in_b"]) == 1

    # Sensitivity upgrade on unchanged fact forks with higher sensitivity.
    v_int = record_version(j, "wm-sens-up", framing_id="f0", facts=facts, causal_edges=edges, sensitivity="internal")
    r_up = apply_fact_change(
        j, "wm-sens-up", "price", v_int.fact_map["price"],
        parent_version_id=v_int.version_id, sensitivity="restricted",
    )
    assert r_up["changed"] is True
    assert j.spine.latest(r_up["version_event_id"]).sensitivity == "restricted"  # type: ignore[union-attr]


def test_iter3_partial_replay_get_version_unicode_optional_record_version_and_isolated_edge_diffs() -> None:
    ref = _primary_ref()
    ver_ref = _primary_ref(
        "doc:audit-ext", "audited", externally_verified=True,
        verification_ref="aud-iter3", expires_at="2027-01-01T00:00:00Z",
    )
    syn_ref = _syn_ref()

    # 1. Isolated compare_versions edge_diffs tests (sign-only and strength-only).
    f_src = make_fact("v", unit={}, status="SUPPORTED", value=10, provenance=(ref,))
    f_dst = make_fact("t", unit={}, status="SUPPORTED", value=20, provenance=(ref,))
    j_edge = _make_journal()
    va_sign = record_version(
        j_edge, "wm-cmp-sign", framing_id="a", facts=(f_src, f_dst),
        causal_edges=(CausalEdge("v", "t", "m", sign="positive", strength="high", provenance=(ref,)),),
    )
    vb_sign = record_version(
        j_edge, "wm-cmp-sign", framing_id="b", facts=(f_src, f_dst),
        causal_edges=(CausalEdge("v", "t", "m", sign="negative", strength="high", provenance=(ref,)),),
    )
    diff_sign = compare_versions(va_sign, vb_sign)
    assert len(diff_sign["edge_diffs"]["only_in_a"]) == 1
    assert len(diff_sign["edge_diffs"]["only_in_b"]) == 1
    assert diff_sign["edge_diffs"]["only_in_a"][0]["sign"] == "positive"
    assert diff_sign["edge_diffs"]["only_in_b"][0]["sign"] == "negative"

    va_str = record_version(
        j_edge, "wm-cmp-str", framing_id="a", facts=(f_src, f_dst),
        causal_edges=(CausalEdge("v", "t", "m", sign="positive", strength="high", provenance=(ref,)),),
    )
    vb_str = record_version(
        j_edge, "wm-cmp-str", framing_id="b", facts=(f_src, f_dst),
        causal_edges=(CausalEdge("v", "t", "m", sign="positive", strength="low", provenance=(ref,)),),
    )
    diff_str = compare_versions(va_str, vb_str)
    assert len(diff_str["edge_diffs"]["only_in_a"]) == 1
    assert len(diff_str["edge_diffs"]["only_in_b"]) == 1
    assert diff_str["edge_diffs"]["only_in_a"][0]["strength"] == "high"
    assert diff_str["edge_diffs"]["only_in_b"][0]["strength"] == "low"

    # 2. Phantom contradiction_ids cannot bypass metric verification on replay, and get_version refuses incomplete versions.
    syn_facts, syn_edges = _pricing_model_facts(syn_ref)
    j_syn = _make_journal()
    v_syn = record_version(j_syn, "wm-phantom-syn", framing_id="f1", facts=syn_facts, causal_edges=syn_edges)
    syn_ev = j_syn.spine.latest(v_syn.event_id)
    assert syn_ev is not None
    phantom_syn_base = {
        **syn_ev.payload,
        "contradiction_ids": ["ctr-phantom"],
        "contradictions_digest": digest([{"id": "ctr-phantom"}]),
    }
    for bad_patch, match in (
        ({"has_synthetic_provenance": False}, "has_synthetic_provenance"),
        ({"provenance_complete": False}, "provenance_complete"),
        ({"has_unresolved_missing": True}, "has_unresolved_missing"),
        ({"evidence_grounded": True}, "monotonicity"),
        ({"externally_verified": True}, "monotonicity"),
    ):
        jt = _make_journal()
        _emit_raw(jt, VERSION_EVENT_KIND, syn_ev.event_id, _re_sign_version({**phantom_syn_base, **bad_patch}))
        with pytest.raises(WorldModelIntegrityError, match=match):
            replay_world_model(jt, "wm-phantom-syn")

    # Missing formula finding and open-critical contradiction monotonicity/status-rank checks when missing_ctrs non-empty.
    bad_unit_facts = [
        syn_facts[0],
        syn_facts[1],
        make_fact("revenue", unit={"hectare": 1}, status="SUPPORTED", value=4500.0, formula_term="price*volume", provenance=(syn_ref,)),
    ]
    j_bu = _make_journal()
    v_bu = record_version(j_bu, "wm-phantom-f", framing_id="f1", facts=bad_unit_facts, causal_edges=syn_edges, strict_units=False)
    bu_ev = j_bu.spine.latest(v_bu.event_id)
    assert bu_ev is not None
    jt_formula = _make_journal()
    _emit_raw(
        jt_formula, VERSION_EVENT_KIND, bu_ev.event_id,
        _re_sign_version({
            **bu_ev.payload,
            "contradiction_ids": ["ctr-phantom"],
            "contradictions_digest": digest([{"id": "ctr-phantom"}]),
            "consistency_findings": [],
        }),
    )
    with pytest.raises(WorldModelIntegrityError, match="missing partial findings"):
        replay_world_model(jt_formula, "wm-phantom-f")

    pf, pe = _pricing_model_facts(ver_ref)
    ctr_crit = _two_position_contradiction("price", severity="critical")
    ctr_ph = make_contradiction(
        fact_keys=("volume",), kind="VALUE_CONFLICT", description="phantom second conflict",
        positions=(
            ContradictionPosition(label="v1", value=90.0, unit={"tCO2e": 1}, provenance=(ref,)),
            ContradictionPosition(label="v2", value=110.0, unit={"tCO2e": 1}, provenance=(ref,)),
        ),
    )
    j_p2 = _make_journal()
    vp2 = record_version(
        j_p2, "wm-1of2-strict", framing_id="f1", facts=pf, causal_edges=pe,
        contradictions=(ctr_crit, ctr_ph), as_of="2026-12-25T00:00:00Z",
    )
    vp2_ev = j_p2.spine.latest(vp2.event_id)
    c1_ev = j_p2.spine.latest(fact_id(CONTRADICTION_EVENT_KIND, ["wm-1of2-strict", vp2.version_id, ctr_crit.contradiction_id]))
    assert vp2_ev is not None and c1_ev is not None
    for bad_patch, match in (
        ({"internal_consistency": True}, "monotonicity"),
        ({"evidence_grounded": True}, "monotonicity"),
        ({"externally_verified": True}, "monotonicity"),
        ({"consistency_findings": []}, "missing partial findings"),
        ({"model_status": "SUPPORTED"}, "stronger than partial"),
        ({"model_status": "CONTESTED"}, "stronger than partial"),
    ):
        jt = _make_journal()
        _emit_raw(jt, VERSION_EVENT_KIND, vp2_ev.event_id, _re_sign_version({**vp2_ev.payload, **bad_patch}))
        _emit_raw(jt, CONTRADICTION_EVENT_KIND, c1_ev.event_id, dict(c1_ev.payload))
        with pytest.raises(WorldModelIntegrityError, match=match):
            replay_world_model(jt, "wm-1of2-strict")

    j_1of2 = _make_journal()
    _emit_raw(j_1of2, VERSION_EVENT_KIND, vp2_ev.event_id, dict(vp2_ev.payload))
    _emit_raw(j_1of2, CONTRADICTION_EVENT_KIND, c1_ev.event_id, dict(c1_ev.payload))
    assert replay_world_model(j_1of2, "wm-1of2-strict").incomplete_versions == (vp2.version_id,)
    with pytest.raises(WorldModelIntegrityError, match="incomplete"):
        get_version(j_1of2, "wm-1of2-strict", vp2.version_id)

    # Honest mid-write crash on a resolved-contradiction externally_verified=True version still replays & heals.
    ctr_res = resolve_contradiction(
        ctr_crit, resolution_status="RESOLVED_BY_EVIDENCE",
        resolution_note="settled invoice", resolution_evidence_refs=("inv:iter3",),
    )
    j_res_src = _make_journal()
    v_res_ok = record_version(
        j_res_src, "wm-res-crash", framing_id="f1", facts=pf, causal_edges=pe,
        contradictions=(ctr_res,), as_of="2026-12-25T00:00:00Z",
    )
    assert v_res_ok.externally_verified is True
    v_res_ev = j_res_src.spine.latest(v_res_ok.event_id)
    assert v_res_ev is not None
    j_res_crash = _make_journal()
    _emit_raw(j_res_crash, VERSION_EVENT_KIND, v_res_ev.event_id, dict(v_res_ev.payload))
    assert replay_world_model(j_res_crash, "wm-res-crash").incomplete_versions == (v_res_ok.version_id,)
    record_version(
        j_res_crash, "wm-res-crash", framing_id="f1", facts=pf, causal_edges=pe,
        contradictions=(ctr_res,), as_of="2026-12-25T00:00:00Z",
    )
    assert replay_world_model(j_res_crash, "wm-res-crash").incomplete_versions == ()
    assert get_version(j_res_crash, "wm-res-crash", v_res_ok.version_id).externally_verified is True  # type: ignore[union-attr]

    # 3. Extended Unicode/Cf/Mn/Cyrillic-Es/Greek/no-sep synthetic anti-laundering & benign primary refs.
    extra_syn_variants = (
        "synthetic\u200bcase\u200bstudy:x",
        "SYNTHETIC\u200bCASE\u200bSTUDY:x",
        "synthetic\xadcase\xadstudy:x",
        "synthetic\u202ecase\u202cstudy:x",
        "SYNTHETIC\u180eCASE\u180eSTUDY:x",
        "SYNTHETIC\u2060CASE\u2060STUDY:x",
        "S\u200bYNTHETIC_CASE_STUDY:x",
        "\u0421YNTHETI\u0421_\u0421ASE_\u0421TUDY:x",
        "\u0441yntheti\u0441_\u0441ase_\u0441tudy:x",
        "S\u0301YNTHETIC_CASE_STUDY:x",
        "\u03f9YNTHETI\u03f2_CASE_STUDY:x",
        "syntheticcasestudy:x",
        "SYNTHETICCASESTUDY:x",
        "s\u028fnthetic_case_study:x",
        "SY\u039dTHETIC_CASE_STUDY:x",
        "S\u03a5NTHETIC_CASE_STUDY:x",
        "S\u03a5\u039d\u03a4\u0397\u0395\u03a4\u0399C_C\u0391SE_STUDY:x",
        "\u03a3\u03a5\u039d\u03a4\u0397\u0395\u03a4\u0399\u03f9_\u03f9\u0391\u03a3\u0395_\u03a3\u03a4UD\u03a5:x",
    )
    for bad_ref in extra_syn_variants:
        with pytest.raises(WorldModelError, match="synthetic"):
            ProvenanceRef(bad_ref, "q", source_quality="primary", externally_verified=True, verification_ref="v1")
        assert ProvenanceRef(bad_ref, "q", source_quality="synthetic").source_quality == "synthetic"
    for ok_ref in ("primary:field_survey_2026", "carbon_registry:verra_001"):
        assert ProvenanceRef(ok_ref, "q", source_quality="primary", externally_verified=True, verification_ref="v1").externally_verified is True

    # 4. All-optional MISSING_DATA / SUPPORTED, required INVALIDATED, and optional CONTRADICTED/CONTESTED.
    j_opt = _make_journal()
    f_opt_miss = make_fact("om", unit={}, status="MISSING_DATA", required=False)
    f_opt_sup = make_fact("os", unit={}, status="SUPPORTED", value=1.0, provenance=(ver_ref,), required=False)
    v_opt_miss = record_version(j_opt, "wm-opt", framing_id="all-miss", facts=(f_opt_miss,), as_of="2026-12-25T00:00:00Z")
    assert v_opt_miss.model_status == "MISSING_DATA" and v_opt_miss.evidence_grounded is False
    v_opt_mix_miss = record_version(j_opt, "wm-opt", framing_id="mix-miss", facts=(f_opt_sup, f_opt_miss), as_of="2026-12-25T00:00:00Z")
    assert v_opt_mix_miss.model_status == "MISSING_DATA" and v_opt_mix_miss.evidence_grounded is False
    v_opt_sup = record_version(j_opt, "wm-opt", framing_id="all-sup", facts=(f_opt_sup,), as_of="2026-12-25T00:00:00Z")
    assert v_opt_sup.model_status == "UNRESOLVED_ABSTAIN" and v_opt_sup.evidence_grounded is False

    f_req_ok = make_fact("ok", unit={}, status="SUPPORTED", value=1.0, provenance=(ver_ref,), required=True)
    f_opt_ctr = make_fact("oc", unit={}, status="CONTRADICTED", value=2.0, provenance=(ver_ref,), required=False)
    f_opt_con = make_fact("on", unit={}, status="CONTESTED", value=2.0, provenance=(ver_ref,), required=False)
    v_opt_ctr = record_version(j_opt, "wm-opt", framing_id="opt-ctr", facts=(f_req_ok, f_opt_ctr), as_of="2026-12-25T00:00:00Z")
    assert v_opt_ctr.model_status == "CONTRADICTED" and v_opt_ctr.evidence_grounded is False and v_opt_ctr.externally_verified is False
    v_opt_con = record_version(j_opt, "wm-opt", framing_id="opt-con", facts=(f_req_ok, f_opt_con), as_of="2026-12-25T00:00:00Z")
    assert v_opt_con.model_status == "CONTESTED" and v_opt_con.evidence_grounded is False and v_opt_con.externally_verified is False

    vp_ok = record_version(j_opt, "wm-opt-inv", framing_id="base", facts=pf, causal_edges=pe, as_of="2026-12-25T00:00:00Z")
    r_inv_req = apply_fact_change(
        j_opt, "wm-opt-inv", "price",
        make_fact("price", unit={"USD": 1, "tCO2e": -1}, status="SUPPORTED", value=48.0, provenance=(ver_ref,)),
        parent_version_id=vp_ok.version_id,
    )
    assert r_inv_req["version"].fact_map["revenue"].validity == NodeValidity.INVALIDATED.value
    assert r_inv_req["version"].evidence_grounded is False
    assert r_inv_req["version"].externally_verified is False

    # 5. record_version() inherits sensitivity, refuses downgrades, and refuses incomplete parents.
    j_rv = _make_journal()
    v_restricted = record_version(j_rv, "wm-rv-guard", framing_id="f0", facts=pf, causal_edges=pe, sensitivity="restricted")
    for bad_sens in ("public", "internal"):
        with pytest.raises(WorldModelError, match="downgrade sensitivity"):
            record_version(
                j_rv, "wm-rv-guard", framing_id="down", facts=pf, causal_edges=pe,
                parent_version_id=v_restricted.version_id, sensitivity=bad_sens,
            )
    v_inh = record_version(
        j_rv, "wm-rv-guard", framing_id="inh", facts=pf, causal_edges=pe,
        parent_version_id=v_restricted.version_id,
    )
    assert j_rv.spine.latest(v_inh.event_id).sensitivity == "restricted"  # type: ignore[union-attr]

    v_absent_child = record_version(
        j_rv, "wm-rv-absent", framing_id="abs", facts=pf, causal_edges=pe,
        parent_version_id="v-not-yet-recorded", validate_refs=False,
    )
    assert j_rv.spine.latest(v_absent_child.event_id).sensitivity == "internal"  # type: ignore[union-attr]

    with pytest.raises(WorldModelIntegrityError, match="incomplete parent"):
        record_version(
            j_1of2, "wm-1of2-strict", framing_id="fork-bad", facts=pf, causal_edges=pe,
            parent_version_id=vp2.version_id, validate_refs=True,
        )
    with pytest.raises(WorldModelIntegrityError, match="incomplete parent"):
        record_version(
            j_1of2, "wm-1of2-strict", framing_id="fork-bad-noval", facts=pf, causal_edges=pe,
            parent_version_id=vp2.version_id, validate_refs=False,
        )


def test_iter4_all_optional_minor_crash_unresolved_contested_and_orphan_parent() -> None:
    ver_ref = _primary_ref(
        "doc:audit-ext-i4", "audited", externally_verified=True,
        verification_ref="aud-iter4", expires_at="2027-01-01T00:00:00Z",
    )
    f_opt_sup = make_fact("os", unit={"USD": 1, "tCO2e": -1}, status="SUPPORTED", value=45.0, provenance=(ver_ref,), required=False)
    ctr_minor = _two_position_contradiction("os", severity=ContradictionSeverity.MINOR.value)

    # 1. All-optional SUPPORTED model with open MINOR contradiction stays UNRESOLVED_ABSTAIN,
    # replays cleanly on mid-write crash before contradiction event, refuses get_version(), and heals idempotently.
    j_src = _make_journal()
    v_opt_minor = record_version(
        j_src, "wm-opt-minor", framing_id="opt-minor", facts=(f_opt_sup,),
        contradictions=(ctr_minor,), as_of="2026-12-25T00:00:00Z",
    )
    assert v_opt_minor.model_status == FactStatus.UNRESOLVED_ABSTAIN.value
    assert v_opt_minor.evidence_grounded is False
    assert v_opt_minor.externally_verified is False

    v_ev = j_src.spine.latest(v_opt_minor.event_id)
    assert v_ev is not None
    j_crash = _make_journal()
    _emit_raw(j_crash, VERSION_EVENT_KIND, v_ev.event_id, dict(v_ev.payload))
    assert replay_world_model(j_crash, "wm-opt-minor").incomplete_versions == (v_opt_minor.version_id,)
    with pytest.raises(WorldModelIntegrityError, match="incomplete"):
        get_version(j_crash, "wm-opt-minor", v_opt_minor.version_id)

    healed = record_version(
        j_crash, "wm-opt-minor", framing_id="opt-minor", facts=(f_opt_sup,),
        contradictions=(ctr_minor,), as_of="2026-12-25T00:00:00Z",
    )
    assert healed.version_id == v_opt_minor.version_id
    assert replay_world_model(j_crash, "wm-opt-minor").incomplete_versions == ()
    fetched = get_version(j_crash, "wm-opt-minor", v_opt_minor.version_id)
    assert fetched is not None
    assert fetched.model_status == FactStatus.UNRESOLVED_ABSTAIN.value
    assert fetched.evidence_grounded is False
    assert fetched.externally_verified is False

    # 2. All-optional model combining UNRESOLVED_ABSTAIN + CONTESTED stays UNRESOLVED_ABSTAIN (closes M3c).
    f_opt_unres = make_fact("ou", unit={}, status="UNRESOLVED_ABSTAIN", value=1.0, provenance=(ver_ref,), required=False)
    f_opt_con = make_fact("oc", unit={}, status="CONTESTED", value=2.0, provenance=(ver_ref,), required=False)
    v_opt_mix = record_version(
        j_src, "wm-opt-mix", framing_id="unres-con", facts=(f_opt_unres, f_opt_con),
        as_of="2026-12-25T00:00:00Z",
    )
    assert v_opt_mix.model_status == FactStatus.UNRESOLVED_ABSTAIN.value
    assert v_opt_mix.evidence_grounded is False
    assert v_opt_mix.externally_verified is False

    # 3. Orphan-only incomplete_versions parent refused by record_version(..., validate_refs=False/True);
    # truly unknown parent still raises WorldModelError when validate_refs=True.
    c_ev = j_src.spine.latest(
        fact_id(CONTRADICTION_EVENT_KIND, ["wm-opt-minor", v_opt_minor.version_id, ctr_minor.contradiction_id])
    )
    assert c_ev is not None
    j_orphan = _make_journal()
    _emit_raw(j_orphan, CONTRADICTION_EVENT_KIND, c_ev.event_id, dict(c_ev.payload))
    h_orphan = replay_world_model(j_orphan, "wm-opt-minor")
    assert h_orphan.incomplete_versions == (v_opt_minor.version_id,)
    assert v_opt_minor.version_id not in h_orphan.by_id

    for validate_refs in (False, True):
        with pytest.raises(WorldModelIntegrityError, match="incomplete parent"):
            record_version(
                j_orphan, "wm-opt-minor", framing_id="fork-orphan", facts=(f_opt_sup,),
                parent_version_id=v_opt_minor.version_id, validate_refs=validate_refs,
            )
    with pytest.raises(WorldModelError, match="unknown parent_version_id"):
        record_version(
            j_orphan, "wm-opt-minor", framing_id="fork-unknown", facts=(f_opt_sup,),
            parent_version_id="v-truly-unknown", validate_refs=True,
        )
