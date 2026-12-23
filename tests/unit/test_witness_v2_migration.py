"""The v2 witness contract, and the promise that v1 stays true.

FOUNDER-RULING-2026-08-22 approved GAP-BRIDGE-D-001 and GAP-BRIDGE-G-001 as ONE
coordinated migration, and named what it must support: explicit legacy reading,
deterministic signing/canonicalisation, tamper detection, version negotiation,
migration tests, downgrade refusal, and causal-memory ingestion. Each has a
section below.

The constraint that shapes every test here is the ruling's other sentence:
*"Old signed records remain historical truth. Do not rewrite them and do not
fabricate values that were never recorded."* So the load-bearing assertions are
mostly about what the contract REFUSES to produce.
"""
from __future__ import annotations

import json

import pytest

from provenance import commit_witness as v1mod
from provenance import witness_v2 as wc
from provenance.witness_v2 import (
    UNRECORDED,
    DowngradeRefused,
    WitnessContractError,
)

KEY = b"test-witness-key"


def _v1_record() -> dict:
    """A genuine v1 witness, built by the v1 code and signed by the v1 signer.

    Constructed through `provenance.commit_witness` rather than hand-written, so
    these tests measure the real historical format instead of a restatement of
    it that could drift.
    """
    from dataclasses import asdict

    witness = v1mod.new_witness(
        actor="mp-001", legal_principal="Alfonso Lopez",
        action_class="publish", payload={"body": "hello"}, target="sandbox://x",
        policy_version="1.0.0", constitution_hash="sha256:" + "a" * 64,
        grant_id="grant-1", capability="publish.text",
        budget_reservation_id="res-1", expected_outcome="published",
        evidence_refs=["ev-1"])
    signer = v1mod.WitnessSigner(key=KEY)
    signer.sign(witness)
    return asdict(witness)


def _v2_record() -> dict:
    record = wc.upgrade_shape(
        {k: v for k, v in _v1_record().items() if k != "signature"},
        evidence_confidence=0.72, consequence_class="reversible",
        exposure_ceiling_usd=25.0, predicted_success_probability=0.55)
    record["signature"] = wc.sign(record, KEY)
    return record


# ------------------------------------------------------- explicit legacy read
def test_a_v1_record_is_identified_by_the_absence_of_a_version():
    assert wc.detect_version(_v1_record()) == 1
    assert wc.detect_version(_v2_record()) == 2


def test_v1_signatures_still_verify_under_the_v2_reader():
    """The whole promise of the migration, in one assertion.

    If this fails, the archive has been invalidated and no amount of new
    capability compensates.
    """
    assert wc.verify(_v1_record(), KEY) is True


def test_the_v2_canonical_form_of_a_v1_record_matches_the_v1_implementation():
    """Byte equality against the original signer, not against a restatement.

    Asserting only "the signature verifies" would pass if both sides shared the
    same mistake. This compares the bytes to `commit_witness._canon`, the code
    that actually produced the historical signatures.
    """
    record = _v1_record()
    unsigned = {k: v for k, v in record.items() if k != "signature"}
    assert wc.canonical_bytes(unsigned, version=1) == v1mod._canon(unsigned)


def test_reading_a_v1_record_reports_unrecorded_and_never_a_default():
    """The ruling's hard line: absent facts stay absent.

    A `0.0` here would be indistinguishable from a genuine zero-confidence
    prediction, and would enter a calibration curve as one.
    """
    reading = wc.read(_v1_record())

    assert reading.evidence_confidence == UNRECORDED
    assert reading.consequence_class == UNRECORDED
    assert reading.exposure_ceiling_usd == UNRECORDED
    assert reading.predicted_success_probability == UNRECORDED
    assert set(reading.unrecorded) == {
        "evidence_confidence", "consequence_class", "exposure_ceiling_usd",
        "predicted_success_probability"}

    assert reading.evidence_confidence != 0.0
    assert reading.evidence_confidence is not None
    assert reading.evidence_confidence is not False


def test_the_authority_reference_was_already_there_and_is_not_reinvented():
    """`grant_id` predates v2 and v2 does not duplicate it.

    The ruling required the applicable authority reference to be preserved.
    Adding a second field for a fact v1 already carried would have manufactured
    the appearance of a fix.
    """
    assert "grant_id" in wc.V1_SIGNED_FIELDS
    assert "grant_id" not in wc.V2_ADDED_FIELDS
    assert wc.read(_v1_record()).grant_id == "grant-1"


# ------------------------------------------------ what the institution can ask
def test_a_v2_record_answers_all_five_questions_the_ruling_named():
    """What did we believe, how sure, under what authority, what exposure."""
    reading = wc.read(_v2_record())

    assert reading.expected_outcome == "published"     # what did we believe
    assert reading.evidence_confidence == 0.72         # how confident
    assert reading.grant_id == "grant-1"               # under what authority
    assert reading.exposure_ceiling_usd == 25.0        # what exposure permitted
    assert reading.consequence_class == "reversible"
    assert reading.predicted_success_probability == 0.55  # will it work
    assert reading.unrecorded == ()


def test_only_v2_records_are_calibratable_and_v1_never_becomes_so():
    """The Bridge D gap, closed for new records and honestly open for old ones."""
    assert wc.read(_v2_record()).calibratable is True
    assert wc.read(_v1_record()).calibratable is False


# ------------------------------------- CONTRADICTION-0003: the split field
def test_confidence_and_prediction_are_separate_facts():
    """Option A. The policy floor reads `evidence_confidence`; calibration
    reads `predicted_success_probability`. A preregistered canary can be
    well-founded to act (0.9) and honestly uncertain to succeed (0.55)."""
    record = wc.upgrade_shape(
        {k: v for k, v in _v1_record().items() if k != "signature"},
        evidence_confidence=0.9, consequence_class="external_contact",
        exposure_ceiling_usd=0.0, predicted_success_probability=0.55)
    reading = wc.read(record)
    assert reading.evidence_confidence == 0.9
    assert reading.predicted_success_probability == 0.55


def test_a_v2_record_with_no_preregistered_prediction_is_not_calibratable():
    """None is signed as None and read as UNRECORDED — never imputed from
    evidence_confidence, which would re-fuse the two meanings."""
    record = wc.upgrade_shape(
        {k: v for k, v in _v1_record().items() if k != "signature"},
        evidence_confidence=0.9, consequence_class="internal_write",
        exposure_ceiling_usd=0.0)
    record["signature"] = wc.sign(record, KEY)
    assert wc.verify(record, KEY)
    reading = wc.read(record)
    assert reading.predicted_success_probability == UNRECORDED
    assert reading.calibratable is False
    assert reading.authority_reconstructable is True


def test_a_prediction_outside_zero_one_is_refused():
    with pytest.raises(wc.WitnessContractError):
        wc.upgrade_shape(
            {k: v for k, v in _v1_record().items() if k != "signature"},
            evidence_confidence=0.9, consequence_class="internal_write",
            exposure_ceiling_usd=0.0, predicted_success_probability=1.5)


def test_policy_never_reads_the_prediction():
    """The floor must not be satisfiable by inflating the prediction, nor
    blocked by an honest low one. AST: policy/engine.evaluate never names it."""
    import ast, inspect
    from policy import engine
    tree = ast.parse(inspect.getsource(engine.evaluate))
    names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert "predicted_success_probability" not in names
    assert "evidence_confidence" in names


def test_only_v2_records_can_reconstruct_the_authority_they_ran_under():
    """The Bridge G gap. `grant_id` alone was never sufficient.

    It names which permission applied without stating the ceiling that
    permission carried — an auditor could see *which* grant and not *how much*
    it allowed.
    """
    assert wc.read(_v2_record()).authority_reconstructable is True
    assert wc.read(_v1_record()).authority_reconstructable is False


# ------------------------------------------------------------ tamper detection
@pytest.mark.parametrize("field,value", [
    ("target", "sandbox://elsewhere"),
    ("grant_id", "grant-2"),
    ("evidence_confidence", 0.99),
    ("exposure_ceiling_usd", 1000000.0),
    ("consequence_class", "irreversible"),
    ("expected_outcome", "something else"),
])
def test_altering_any_signed_field_breaks_verification(field, value):
    record = _v2_record()
    assert wc.verify(record, KEY) is True
    record[field] = value
    assert wc.verify(record, KEY) is False


def test_the_new_fields_are_actually_covered_by_the_signature():
    """The migration's whole point is that these are DURABLE.

    A v2 field outside the signed set would be editable after the fact, which
    would make the exposure ceiling a comment rather than a record.
    """
    for name in wc.V2_ADDED_FIELDS:
        assert name in wc.V2_SIGNED_FIELDS


def test_a_wrong_key_does_not_verify():
    assert wc.verify(_v2_record(), b"a-different-key") is False


def test_an_unsigned_record_does_not_verify():
    record = _v2_record()
    del record["signature"]
    assert wc.verify(record, KEY) is False


# --------------------------------------------------------- downgrade refusal
def test_a_v2_record_cannot_be_presented_as_v1():
    """The laundering attack: drop the fields, keep the record.

    An inconvenient exposure ceiling would become an unrecorded one, and the
    result would look like ordinary history.
    """
    with pytest.raises(DowngradeRefused, match="cannot be presented as v1"):
        wc.refuse_downgrade(_v2_record(), target_version=1)


def test_presenting_a_record_at_its_own_version_or_higher_is_fine():
    wc.refuse_downgrade(_v2_record(), target_version=2)
    wc.refuse_downgrade(_v1_record(), target_version=1)
    wc.refuse_downgrade(_v1_record(), target_version=2)


def test_stripping_the_v2_fields_does_not_produce_a_valid_v1_record():
    """Even performing the downgrade by hand fails at verification.

    Two independent barriers: `refuse_downgrade` refuses the request, and the
    signature would not verify anyway because it was computed over the v2 field
    set. The second matters because it holds for code that never calls the
    first.
    """
    stripped = {k: v for k, v in _v2_record().items()
                if k not in wc.V2_ADDED_FIELDS}
    assert wc.detect_version(stripped) == 1
    assert wc.verify(stripped, KEY) is False


# ------------------------------------------------------- version negotiation
def test_negotiation_refuses_a_version_the_reader_does_not_accept():
    with pytest.raises(WitnessContractError, match="this reader accepts"):
        wc.negotiate(_v2_record(), accepted=frozenset({1}))


def test_negotiation_returns_the_records_own_version_never_a_lower_one():
    assert wc.negotiate(_v2_record(), accepted=frozenset({1, 2})) == 2
    assert wc.negotiate(_v1_record(), accepted=frozenset({1, 2})) == 1


def test_a_record_from_a_future_version_is_refused_not_read_optimistically():
    record = _v2_record()
    record["witness_version"] = 99
    with pytest.raises(WitnessContractError, match="not a version this kernel knows"):
        wc.detect_version(record)


def test_a_malformed_version_is_refused():
    record = _v2_record()
    record["witness_version"] = "two"
    with pytest.raises(WitnessContractError, match="not an integer"):
        wc.detect_version(record)


# ------------------------------------------------------------------ migration
def test_upgrade_shape_requires_every_new_value_from_the_caller():
    """There is no way to upgrade a historical record, and that is the design.

    Each new fact must be supplied by a caller that actually holds it. A
    default would let someone "migrate the archive" by fabricating evidence.
    """
    import inspect

    signature = inspect.signature(wc.upgrade_shape)
    for name in ("evidence_confidence", "consequence_class",
                 "exposure_ceiling_usd"):
        assert signature.parameters[name].default is inspect.Parameter.empty, (
            f"{name} has a default; that default would become fabricated evidence"
        )


def test_upgrade_shape_refuses_a_record_that_is_already_v2():
    with pytest.raises(WitnessContractError, match="expects a v1-shaped record"):
        wc.upgrade_shape(_v2_record(), evidence_confidence=0.5,
                         consequence_class="reversible",
                         exposure_ceiling_usd=1.0)


def test_upgrading_drops_the_old_signature_rather_than_carrying_it_forward():
    """A v1 signature over a v2 record would verify nothing and imply much."""
    upgraded = wc.upgrade_shape(
        {k: v for k, v in _v1_record().items() if k != "signature"},
        evidence_confidence=0.5, consequence_class="reversible",
        exposure_ceiling_usd=1.0)
    assert "signature" not in upgraded


def test_a_partial_record_is_refused_rather_than_canonicalised():
    record = _v2_record()
    del record["exposure_ceiling_usd"]
    with pytest.raises(WitnessContractError, match="missing signed fields"):
        wc.canonical_bytes({k: v for k, v in record.items()
                            if k != "signature"}, version=2)


# ------------------------------------------------------ deterministic bytes
def test_canonicalisation_is_stable_across_key_ordering():
    """Signing must not depend on dict insertion order."""
    record = _v2_record()
    unsigned = {k: v for k, v in record.items() if k != "signature"}
    shuffled = dict(reversed(list(unsigned.items())))
    assert wc.canonical_bytes(unsigned) == wc.canonical_bytes(shuffled)
    assert wc.sign(unsigned, KEY) == wc.sign(shuffled, KEY)


def test_a_v2_field_smuggled_into_a_v1_record_does_not_change_its_bytes():
    """Field selection is by version, not by whatever the dict happens to hold.

    Otherwise adding a key to a historical record would silently change its
    canonical form, and its signature would stop covering what it appears to
    say.
    """
    record = _v1_record()
    unsigned = {k: v for k, v in record.items() if k != "signature"}
    smuggled = dict(unsigned, exposure_ceiling_usd=999999.0)
    assert wc.canonical_bytes(smuggled, version=1) == \
        wc.canonical_bytes(unsigned, version=1)


def test_the_canonical_bytes_are_json_with_sorted_keys():
    record = _v2_record()
    unsigned = {k: v for k, v in record.items() if k != "signature"}
    parsed = json.loads(wc.canonical_bytes(unsigned))
    assert list(parsed) == sorted(parsed)
    assert set(parsed) == set(wc.V2_SIGNED_FIELDS)


# ------------------------------------------------------ the live gate emits v2
def _live_witness(tmp_path, **overrides):
    """One real pass through the real Gate; returns (gate, stored witness payload, receipt state)."""
    from foundry.systems import kernel_stack as ks

    gate, passports, ledger = ks.gate_stack(tmp_path / "ledger.jsonl")
    worker = ks.agent(passports)
    proposal = ks.proposal(worker.passport_id, evidence_confidence=0.83, **overrides)
    grant = gate.grants.issue_single_action(proposal=proposal, policy_version=gate.policy_version)
    rec = gate.run(proposal, executor=lambda p: {"observed_outcome": "ok"}, standing_grant=grant,
                   approver=lambda *a, **k: (True, "test"))
    assert rec.state == "recorded", rec.refusal_reasons
    (stored,) = ledger.by_type("witness")
    return gate, stored.payload, grant


def test_the_gate_records_what_it_believed_and_what_it_permitted(tmp_path):
    gate, w, grant = _live_witness(tmp_path, predicted_success_probability=0.2)
    assert wc.detect_version(w) == wc.WITNESS_CONTRACT_VERSION
    assert w["evidence_confidence"] == 0.83
    assert w["consequence_class"] == "external_contact"
    assert w["exposure_ceiling_usd"] == float(grant["spending_limit_usd"])
    assert w["predicted_success_probability"] == 0.2
    assert gate.signer.verify_record(w)


@pytest.mark.parametrize("field, value", [
    ("evidence_confidence", 0.99), ("exposure_ceiling_usd", 1_000_000.0), ("consequence_class", "read_only"),
    ("predicted_success_probability", 0.99)])
def test_changing_a_v2_fact_after_signing_breaks_the_signature(tmp_path, field, value):
    gate, w, _ = _live_witness(tmp_path, predicted_success_probability=0.2)
    assert not gate.signer.verify_record({**w, field: value})


def test_policy_never_reads_the_prediction():
    """CONTRADICTION-0003 A: a low forecast costs nothing at admission and a high one buys nothing."""
    import inspect
    from policy import engine
    assert "predicted_success_probability" not in inspect.getsource(engine.evaluate)


def test_one_reader_opens_both_versions_and_nothing_altered(tmp_path):
    from dataclasses import asdict

    gate, w, grant = _live_witness(tmp_path)
    opened = gate.signer.open_record(w)
    assert (opened.witness_id, opened.grant_id) == (w["witness_id"], grant["grant_id"])
    v1 = asdict(gate.signer.sign(v1mod.CommitWitness(**{**asdict(opened), "signature": None})))
    assert wc.detect_version(v1) != wc.WITNESS_CONTRACT_VERSION and gate.signer.open_record(v1) is not None
    for bad in ({**w, "target": "elsewhere"}, {k: v for k, v in w.items() if k != "exposure_ceiling_usd"},
                {**w, "unknown_field": 1}, {**v1, "payload_hash": "sha256:" + "0" * 64}, {}, None):
        assert gate.signer.open_record(bad) is None
