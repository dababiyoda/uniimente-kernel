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

    # Simulate crash after writing forked world_model.version (missing world_model.invalidated).
    new_price = make_fact("price", unit={"USD": 1, "tCO2e": -1}, status="SUPPORTED", value=60.0, provenance=(ref,))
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
