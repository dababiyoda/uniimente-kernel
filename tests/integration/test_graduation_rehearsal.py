"""CANARY-0001 traversed end to end through the real Gate, touching nothing.

Ruling 8 required the packet "proven end-to-end against a consequence-inert
rehearsal". This is the proof: the real Consequence Gate, a real signed witness,
a real receipt, real reconciliation — with exactly one substitution, at the
outermost point, where the external act would be.

The assertion that matters most is the last one. A rehearsal that could move
`clean_verified_outcomes` would let internal effort look like external proof,
which is the single failure this institution is built to refuse.
"""
from __future__ import annotations

import os

import pytest

from bridges.reality_to_learning import clean_verified_outcomes
from graduation.packet import PACKET
from graduation.rehearsal import REHEARSAL_PREFIX, RehearsalResult, rehearse
from compiler.ucl_compiler import compile_constitution
from identity.machine_passport import PassportRegistry
from provenance.commit_witness import WitnessSigner
from policy.consequence_gate import ConsequenceGate
from provenance.ledger import EvidenceLedger

TARGET = f"{REHEARSAL_PREFIX}daleobanks/canary-0001"


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture
def wired(monkeypatch):
    """A real Gate over a real ledger, with a real passport for the actor.

    Wired exactly as Bridge C's own integration tests wire it, so the rehearsal
    runs against the institution's real configuration rather than a friendlier
    one built for this test.
    """
    monkeypatch.setenv("UNIIMENTE_ENV", "development")
    compiled = compile_constitution(ROOT)
    passports = PassportRegistry()
    ledger = EvidenceLedger(compiled.constitution_hash)
    gate = ConsequenceGate(compiled=compiled, passports=passports, ledger=ledger,
                           signer=WitnessSigner(env="development"))
    actor = passports.issue(
        kind="agent", creator="alfonso", owner_organ="daleobanks",
        legal_principal="alfonso_lopez",
        declared_capabilities=[PACKET.capability],
        budget_ceiling_usd=0.0,
        consequence_class=PACKET.consequence_class)
    return gate, ledger, actor.passport_id


def _run(wired):
    gate, ledger, actor = wired
    result = rehearse(gate=gate, actor=actor,
                      legal_principal="alfonso_lopez", target=TARGET,
                      standing_grant=None)
    return result, ledger


# ------------------------------------------------------------ the traversal
def test_the_rehearsal_traverses_or_refuses_for_a_stated_reason(wired):
    """Either it completes, or it halts somewhere named. Never silently.

    Written to accept both outcomes deliberately: the Gate is entitled to refuse
    an `external_contact` proposal without a founder-authorised grant, and that
    refusal is a CORRECT result for an unauthorised canary — arguably the most
    reassuring one. What is not acceptable is a traversal that neither completes
    nor says where it stopped.
    """
    result, _ = _run(wired)
    assert isinstance(result, RehearsalResult)
    assert result.reached, "a traversal that reports no steps proves nothing"
    if not result.completed:
        assert result.halted_at, "halted with no stated stage"
        assert result.reason, "halted with no stated reason"


def test_the_gate_actually_ran_and_recorded_the_attempt(wired):
    """Real machinery, not a stub: the ledger carries the attempt either way."""
    result, ledger = _run(wired)
    assert any(r.record_type in ("event", "witness", "receipt")
               for r in ledger.records), "nothing reached the ledger"
    assert any("gate reached state" in step for step in result.reached)


def test_the_unauthorized_canary_does_not_reach_a_receipt_by_default(wired):
    """An external_contact action with no founder grant must not just work.

    If this ever starts passing without an authorization being supplied, the
    Gate has stopped gating the one class of action the founder reserved.
    """
    result, ledger = _run(wired)
    if result.completed:
        pytest.fail(
            "an external_contact rehearsal completed with no founder-authorised "
            "grant; the Gate is not enforcing the reserved class"
        )
    assert result.halted_at == "gate"


def test_the_prediction_stays_honest_and_the_floor_reads_containment():
    """CONTRADICTION-0003, resolved by splitting the field — and still pinned.

    This test used to assert the honest 0.55 was refused by the 0.70 floor,
    and said: "If the floor was lowered or the field was split under
    CONTRADICTION-0003, update this test deliberately." The field was split.

    What it pins now: the prediction is STILL 0.55 (not raised), the floor is
    STILL 0.70 (not lowered), and the floor is cleared only by a containment
    confidence DERIVED from checkable packet properties.
    """
    from graduation.packet import CONTAINMENT_CHECKS, containment_confidence
    from policy.engine import EVIDENCE_THRESHOLDS

    floor = EVIDENCE_THRESHOLDS[PACKET.consequence_class]
    assert floor == 0.7
    assert PACKET.preregistration.predicted_confidence == 0.55
    assert PACKET.preregistration.predicted_confidence < floor

    contained, failed = containment_confidence()
    assert failed == () and contained == 1.0
    assert len(CONTAINMENT_CHECKS) >= 10


def test_weakening_containment_drops_the_floor_input_and_the_gate_refuses_again():
    """Hostile control: the containment number cannot be kept high by fiat.
    Give the canary a budget and an exposure ceiling and a lost kill switch,
    and the derived confidence falls under the floor."""
    from dataclasses import replace
    from graduation.packet import containment_confidence
    from policy.engine import EVIDENCE_THRESHOLDS

    weakened = replace(PACKET, budget_usd=50.0, exposure_ceiling_usd=500.0,
                       kill_switch="none", rollback=" ",
                       reconciliation_method="trust the 200 response")
    contained, failed = containment_confidence(weakened)
    assert contained < EVIDENCE_THRESHOLDS[PACKET.consequence_class]
    assert "zero budget" in failed and "kill switch specified" in failed


def test_the_rehearsal_records_both_numbers_separately(wired):
    """Driven to a witness with a TEST-issued grant on a rehearsal target and
    an inert executor — this test stands in for policy, not for the founder,
    and nothing leaves the process. The signed v2 witness carries the honest
    prediction for calibration and the containment score for the floor, never
    one in place of the other. CVO stays 0."""
    gate, ledger, actor = wired
    result = rehearse(
        gate=gate, actor=actor, legal_principal="alfonso_lopez", target=TARGET,
        authorizer=lambda p: gate.grants.issue_single_action(
            proposal=p, policy_version="1.0.0"))
    witnesses = [r.payload for r in ledger.by_type("witness")]
    assert witnesses, result.reason
    for w in witnesses:
        assert w["witness_version"] == 2
        assert w["predicted_success_probability"] == 0.55
        assert w["evidence_confidence"] == 1.0
        assert w["consequence_class"] == "external_contact"
        assert w["exposure_ceiling_usd"] == 0.0
    assert clean_verified_outcomes(ledger) == 0


def test_with_the_floor_resolved_the_only_gate_blocker_is_founder_authority(wired):
    """The rehearsal now halts at the gate for the reason that SHOULD stop an
    unauthorized external act: no pre-existing (founder-issued) grant."""
    result, _ = _run(wired)
    assert result.completed is False and result.halted_at == "gate"
    assert "pre-existing grant" in result.reason
    assert "floor" not in result.reason


# ------------------------- the assertion the whole packet exists to protect
def test_a_rehearsal_never_moves_the_single_bottleneck_metric(wired):
    """CVO is 0 before and 0 after. This is the wall, asserted."""
    _, ledger = wired[0], wired[1]
    before = clean_verified_outcomes(ledger)
    result, ledger = _run(wired)
    after = clean_verified_outcomes(ledger)

    assert before == 0
    assert after == 0, (
        "a consequence-inert rehearsal moved the Single Bottleneck Metric. "
        "Internal effort must never register as external proof."
    )
    assert result.clean_verified_outcomes == 0
    assert result.proves_external_reality is False


def test_the_rehearsal_writes_no_externally_verified_outcome(wired):
    """The stronger form: not merely CVO == 0, but no record that could count.

    Bridge D refuses self-attestation, so a rehearsal cannot produce an
    externally verified outcome even by trying. Checked at the ledger rather
    than through the metric, so a change to how CVO is computed cannot make
    this pass by accident.
    """
    _, ledger = _run(wired)
    verified = [r for r in ledger.records
                if isinstance(r.payload, dict)
                and r.payload.get("validation_status") == "externally_verified"]
    assert verified == [], f"a rehearsal produced verified outcomes: {verified}"


def test_the_closure_verdict_is_unmoved_by_a_rehearsal(wired):
    """The whole-body reading must not improve because we practised."""
    from bridges.closure_verdict import assess

    _, ledger = _run(wired)
    verdict = assess(ledger, change_id="CANARY-0001-rehearsal")
    assert verdict["overall"] in ("FALSELY_CLOSED", "OPEN", "PARTIALLY_CLOSED")
    assert verdict["overall"] != "CLOSED", (
        "a rehearsal closed the whole-body verdict; nothing external happened"
    )


# ------------------------------------------------------------ inertness
def test_nothing_left_the_process(wired):
    """No target outside the rehearsal namespace appears anywhere in the ledger."""
    _, ledger = _run(wired)
    for record in ledger.records:
        payload = record.payload if isinstance(record.payload, dict) else {}
        target = str(payload.get("target", ""))
        if target:
            assert target.startswith(REHEARSAL_PREFIX), (
                f"a non-rehearsal target reached the ledger: {target!r}")
