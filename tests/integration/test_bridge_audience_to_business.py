"""Bridge F, attacked. The load-bearing test is that no input completes it.

Every leg before payment is internal and is exercised. Payment, delivery and a
verified customer outcome are external effects the founder's ruling prohibits,
so the strongest honest claim is "reaches governed validation and stops", and
the tests assert exactly that — including that a well-formed run still ends at
PAYMENT_UNAVAILABLE with `granted` False.
"""
from __future__ import annotations

import ast
import copy
import inspect

import pytest

from bridges import audience_to_business as bridge_f
from bridges.audience_to_business import Halt
from provenance.ledger import EvidenceLedger


@pytest.fixture(autouse=True)
def signing_key(monkeypatch):
    from adapters.bridge_transport import SIGNING_KEY_ENV
    monkeypatch.setenv(SIGNING_KEY_ENV, "bridge-f-key")


def _signal(**kw):
    base = {"signal_id": "AUD-1", "segment": "independent clinics",
            "problem_statement": "intake paperwork takes 40 minutes per patient",
            "relationship": {"owned": True, "channel": "newsletter",
                             "consent_record": "consent:2026-11-02:double-opt-in"},
            "evidence": [{"kind": "interview", "ref": f"int-{i}", "consented": True}
                         for i in range(3)]}
    base.update(kw)
    return base


OPPORTUNITY = {"verdict": "go", "requires_human_approval": True}
OFFER = {"offer_id": "OFF-1", "price_usd": 49.0, "deliverable": "intake template",
         "refund_terms": "full refund within 30 days"}


def _run(signal=None, opportunity=OPPORTUNITY, offer=OFFER, **kw):
    return bridge_f.run(signal or _signal(), dict(opportunity), dict(offer), **kw)


# ---------------------------------------------------------- the whole path
def test_a_well_formed_run_reaches_validation_and_stops_at_payment():
    ledger = EvidenceLedger("sha256:" + "0" * 64)
    run = _run(ledger=ledger)
    assert run.completed is False
    assert run.halted_at is Halt.PAYMENT_UNAVAILABLE
    assert run.reached_validation
    assert run.validation.granted is False
    assert run.validation.requires_human is True
    assert run.validation.consequence_class == "financial"
    assert run.proves_external_reality is False
    assert ledger.verify_chain()[0]


def test_the_path_is_one_causal_chain():
    from memory.causal import CausalMemory
    ledger = EvidenceLedger("sha256:" + "0" * 64)
    run = _run(ledger=ledger)
    chain = CausalMemory(ledger).ancestry(run.event_ids[-1])
    assert [e["event_id"] for e in reversed(chain)] == list(run.event_ids)


@pytest.mark.parametrize("variant", range(20))
def test_no_input_completes_the_bridge(variant):
    """Payment is unconditional. Vary every field; nothing gets past it."""
    signal = _signal(evidence=[{"kind": "x", "ref": f"r{i}", "consented": True}
                               for i in range(3 + variant)])
    offer = dict(OFFER, price_usd=1.0 + variant * 100)
    assert _run(signal, offer=offer).completed is False


# ---------------------------------------------------------------- refusals
def test_a_rented_audience_is_refused():
    signal = _signal(relationship={"owned": False, "channel": "x.com followers",
                                   "consent_record": "n/a"})
    run = _run(signal)
    assert run.halted_at is Halt.NOT_AN_OWNED_RELATIONSHIP
    assert not run.reached_validation


def test_an_owned_relationship_without_consent_is_refused():
    signal = _signal(relationship={"owned": True, "channel": "newsletter",
                                   "consent_record": "  "})
    assert _run(signal).halted_at is Halt.NO_CONSENT


def test_one_complaint_repeated_is_one_piece_of_evidence():
    signal = _signal(evidence=[{"kind": "dm", "ref": "same", "consented": True}] * 5)
    run = _run(signal)
    assert run.halted_at is Halt.PROBLEM_UNQUALIFIED
    assert "1 distinct" in run.reason


def test_unconsented_evidence_does_not_count():
    signal = _signal(evidence=[{"kind": "dm", "ref": f"r{i}", "consented": i == 0}
                               for i in range(5)])
    assert _run(signal).halted_at is Halt.PROBLEM_UNQUALIFIED


@pytest.mark.parametrize("opportunity", [
    {"verdict": "no_go", "requires_human_approval": True},
    {"verdict": "go", "requires_human_approval": False},
    {"verdict": "go"},
])
def test_an_unacceptable_opportunity_is_refused(opportunity):
    assert _run(opportunity=opportunity).halted_at is Halt.OPPORTUNITY_REFUSED


@pytest.mark.parametrize("field,value", [
    ("refund_terms", ""), ("deliverable", None), ("price_usd", 0),
    ("price_usd", -5), ("price_usd", True), ("offer_id", " "),
])
def test_an_incomplete_offer_is_refused(field, value):
    offer = dict(OFFER, **{field: value})
    assert _run(offer=offer).halted_at is Halt.OFFER_INCOMPLETE


# ----------------------------------------------------- both peers authenticate
@pytest.mark.parametrize("service,where", [
    ("bridge_daleobanks", "audience peer"),
    ("bridge_wealthmachine", "opportunity peer"),
])
def test_a_revoked_peer_halts_at_transport(service, where):
    from identity.mesh import InternalMesh
    mesh = InternalMesh()
    mesh.revocations.revoke(mesh.identity_for(service).serial, reason="adversarial")
    run = _run(mesh=mesh)
    assert run.halted_at is Halt.TRANSPORT_REFUSED
    assert where in run.reason


def test_both_received_events_are_recorded_as_verified():
    ledger = EvidenceLedger("sha256:" + "0" * 64)
    _run(ledger=ledger)
    received = [r.payload for r in ledger.by_type("event")
                if r.payload.get("type", "").endswith("_received")]
    assert len(received) == 2
    assert all(p["payload"]["verified"] is True for p in received)


# ---------------------------------------------------------- no reach out
def test_the_bridge_moves_no_money_and_opens_no_socket():
    tree = ast.parse(inspect.getsource(bridge_f))
    imported = {n.module.split(".")[0] for n in ast.walk(tree)
                if isinstance(n, ast.ImportFrom) and n.module}
    imported |= {a.name.split(".")[0] for n in ast.walk(tree)
                 if isinstance(n, ast.Import) for a in n.names}
    for forbidden in ("socket", "http", "urllib", "requests", "httpx",
                      "capital", "treasury", "policy"):
        assert forbidden not in imported, forbidden
    assert "issue_single_action" not in inspect.getsource(bridge_f)


def test_the_validation_requirement_cannot_be_granted_by_construction():
    with pytest.raises(Exception):
        v = _run().validation
        v.granted = True          # frozen dataclass


def test_bridge_f_through_the_durable_runtime_survives_a_restart(tmp_path):
    """Adopted, not just built: the composition root drives it into the chain."""
    from runtime.session import Session

    first = Session.open(str(tmp_path))
    record = first.traverse_audience_to_business(_signal(), dict(OPPORTUNITY), dict(OFFER))
    assert record.bridge == "F" and record.completed is False
    assert record.halted_at == "PAYMENT_UNAVAILABLE"
    ids = set(record.event_ids)
    first.runtime.close()
    del first
    second = Session.open(str(tmp_path))
    assert ids <= {e["event_id"] for e in second.history()}
    assert second.runtime.ledger.verify_chain()[0]
