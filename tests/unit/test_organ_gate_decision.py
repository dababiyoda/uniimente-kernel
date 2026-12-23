"""Directive S51-A: an organ's consequence seam verifies a Kernel gate decision, not an organ-local approximation.

The Kernel's own ConsequenceGate runs the effect's whole pipeline (identity, principal, policy, pre-existing grant,
budget, signed Commit Witness, commit-time revalidation, dispatch claim, receipt); its executor for an organ effect
(greg.organs.seam_executor) signs a decision bound to that witness. The organ's seam
(greg.organs.verify_gate_decision) allows one effect only on such a decision, checked with the Kernel's public key
alone, and consults no organ-local grant. Every key here is a per-test key.
"""
import ast
import os
from datetime import datetime, timedelta, timezone

import pytest
import yaml
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from compiler.ucl_compiler import compile_constitution
from greg import organs
from provenance.digests import compact_json_bytes
from greg.capabilities import CapabilityError
from identity.machine_passport import PassportRegistry
from policy import disclosure
from policy.consequence_gate import ConsequenceGate
from policy.engine import Proposal
from provenance.commit_witness import WitnessSigner, sha256_obj
from provenance.ledger import EvidenceLedger

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
EFFECT = dict(organ="daleobanks", action="publish_post", resource="draft-42", target="x.com",
              content="The exact words a human approved.")


@pytest.fixture
def kernel():
    compiled = compile_constitution(ROOT)
    passports = PassportRegistry()
    ledger = EvidenceLedger(compiled.constitution_hash)
    signer = WitnessSigner(key=os.urandom(32), env="production")
    gate = ConsequenceGate(compiled=compiled, passports=passports, ledger=ledger, signer=signer)
    actor = passports.issue(kind="agent", creator="alfonso", owner_organ="uniimente-kernel",
                            legal_principal="alfonso_lopez", declared_capabilities=["draft.publish"],
                            budget_ceiling_usd=5.0, consequence_class="external_contact")
    return {"gate": gate, "ledger": ledger, "signer": signer, "actor": actor, "seam_key": Ed25519PrivateKey.generate()}


def _proposal(actor_id, payload):
    proposal = Proposal(actor=actor_id, legal_principal="alfonso_lopez", action_class="draft.publish",
                    objective="organ.publish", payload=payload, target="organ:daleobanks",
                    consequence_class="external_contact", evidence_confidence=0.9,
                    evidence_refs=["sha256:" + "a" * 64], estimated_cost_usd=0.0,
                    requested_capability="draft.publish", expected_outcome="organ seam decision issued")
    return disclosure.attach(
        proposal, effects=[{"effect": "The post becomes public. Some people may read it before it is deleted.",
                            "reversibility": "partial", "correction": "delete the post"}],
        parties=["anyone who sees the post"], systems=["x.com"],
        controls={"limits": "one decision for these exact words", "observed_by": "the Gate's receipt",
                  "stopped_by": "revoke the grant before it runs"})


def _decide(kernel, payload=None, **executor_kw):
    gate = kernel["gate"]
    proposal = _proposal(kernel["actor"].passport_id, payload or organs.seam_payload(**EFFECT))
    grant = gate.grants.issue_single_action(proposal=proposal, policy_version="1.0.0")
    executor = organs.seam_executor(ledger=kernel["ledger"], signer=kernel["signer"], seam_key=kernel["seam_key"],
                                    **executor_kw)
    return gate.run(proposal, executor=executor, standing_grant=grant)


def _receipted_decision(kernel, rec):
    receipts = [r.payload for r in kernel["ledger"].by_type("receipt") if r.payload["action_id"] == rec.action_id]
    assert len(receipts) == 1
    return receipts[0]["result"]["organ_decision"]


def _verify(kernel, token, **overrides):
    asked = {**EFFECT, **overrides}
    kw = {k: asked.pop(k) for k in ("used", "now", "kernel_public_key") if k in asked}
    kw.setdefault("kernel_public_key", kernel["seam_key"].public_key())
    kw.setdefault("used", set())
    return organs.verify_gate_decision(token, **asked, **kw)


def test_a_kernel_gate_decision_allows_exactly_its_one_effect_at_the_organ_seam(kernel):
    rec = _decide(kernel)
    assert rec.state == "recorded", rec.refusal_reasons
    token = _receipted_decision(kernel, rec)
    body = token["decision"]
    # The decision is the Gate's: bound to the witness and grant the Gate wrote and receipted.
    assert body["witness_id"] == rec.witness_id and body["grant_id"] == rec.grant_id
    assert body["constitution_hash"] == kernel["gate"].compiled.constitution_hash
    ok, msg = kernel["ledger"].verify_chain()
    assert ok, msg

    used = set()
    allowed = _verify(kernel, token, used=used)
    assert allowed.allowed and allowed.reason == "kernel_gate_decision"
    assert allowed.witness_id == rec.witness_id and allowed.grant_id == rec.grant_id
    # One decision, one effect: the seam's own spent set refuses a replay.
    again = _verify(kernel, token, used=used)
    assert not again.allowed and again.reason == "decision_already_used"


@pytest.mark.parametrize("field,value", [("content", "Different words from the approved ones."),
                                         ("resource", "draft-43"), ("target", "linkedin.com"),
                                         ("action", "reply_post"), ("organ", "wealthmachine")])
def test_the_seam_refuses_any_effect_outside_the_kernel_decision(kernel, field, value):
    token = _receipted_decision(kernel, _decide(kernel))
    refused = _verify(kernel, token, **{field: value})
    expected = "content_sha256" if field == "content" else field
    assert not refused.allowed and refused.reason == "outside_kernel_decision:" + expected


def test_an_organ_cannot_mint_or_alter_a_kernel_decision(kernel):
    token = _receipted_decision(kernel, _decide(kernel))
    organ_key = Ed25519PrivateKey.generate()
    # Signed by any other key (an organ's own): refused by key id, before any effect is considered.
    own = {"decision": {**token["decision"], "key_id": organs.seam_key_id(organ_key.public_key())}}
    own["signature"] = organ_key.sign(compact_json_bytes(own["decision"], default=str)).hex()
    assert _verify(kernel, own).reason == "not_signed_by_the_kernel_seam_key"
    # Claiming the Kernel's key id does not help: the signature does not verify.
    forged = {"decision": dict(token["decision"]),
              "signature": organ_key.sign(compact_json_bytes(token["decision"], default=str)).hex()}
    assert _verify(kernel, forged).reason == "kernel_signature_invalid"
    # Widening a genuine decision to another resource breaks the Kernel's signature.
    widened = {"decision": {**token["decision"],
                            "payload": organs.seam_payload(**{**EFFECT, "resource": "draft-99"})},
               "signature": token["signature"]}
    assert _verify(kernel, widened, resource="draft-99").reason == "kernel_signature_invalid"
    for junk in (None, "ALLOW", {}, {"decision": "ALLOW", "signature": "00"}, {**token, "extra": 1},
                 {"decision": token["decision"], "signature": "not-hex"}):
        refused = _verify(kernel, junk)
        assert not refused.allowed and refused.reason == "unreadable_decision", junk


def test_a_seam_without_a_spent_set_refuses_rather_than_allowing_replays(kernel):
    token = _receipted_decision(kernel, _decide(kernel))
    with pytest.raises(TypeError):
        organs.verify_gate_decision(token, kernel_public_key=kernel["seam_key"].public_key(), **EFFECT)
    assert _verify(kernel, token, used=None).reason == "no_spent_decision_set"
    assert _verify(kernel, token, used=[]).reason == "no_spent_decision_set"


def test_a_decision_never_reaches_an_organ_the_gate_target_does_not_name(kernel):
    # The grant and witness name organ:daleobanks; a payload naming another organ is refused at the executor.
    elsewhere = organs.seam_payload(**{**EFFECT, "organ": "wealthmachine"})
    rec = _decide(kernel, payload=elsewhere)
    assert rec.state == "reconciliation_required"
    assert any("another target" in r for r in rec.refusal_reasons)
    assert not kernel["ledger"].by_type("receipt")
    # And the seam itself refuses a decision whose signed Gate target is not its own organ.
    token = _receipted_decision(kernel, _decide(kernel))
    assert token["decision"]["gate_target"] == organs.seam_gate_target("daleobanks")
    refused = _verify(kernel, token, organ="wealthmachine")
    assert not refused.allowed and refused.reason == "outside_kernel_decision:organ"
    # Even a Kernel-signed body that names one organ in its payload and another as its Gate target is refused.
    body = {**token["decision"], "payload": elsewhere, "payload_hash": sha256_obj(elsewhere)}
    skewed = {"decision": body, "signature": kernel["seam_key"].sign(compact_json_bytes(body, default=str)).hex()}
    assert _verify(kernel, skewed, organ="wealthmachine").reason == "gate_target_not_this_organ"


def test_a_decision_is_in_force_only_for_its_bounded_window(kernel):
    t0 = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
    token = _receipted_decision(kernel, _decide(kernel, ttl_seconds=60, now=lambda: t0))
    assert _verify(kernel, token, now=t0 + timedelta(seconds=59)).allowed
    assert _verify(kernel, token, now=t0 + timedelta(seconds=60)).reason == "decision_not_in_force"
    assert _verify(kernel, token, now=t0 - timedelta(seconds=1)).reason == "decision_not_in_force"


def test_no_decision_exists_without_the_kernel_gate_having_admitted_the_effect(kernel):
    proposal = _proposal(kernel["actor"].passport_id, organs.seam_payload(**EFFECT))
    executor = organs.seam_executor(ledger=kernel["ledger"], signer=kernel["signer"], seam_key=kernel["seam_key"])
    # Called outside the Gate there is no dispatch claim and no witness to attest: it refuses.
    with pytest.raises(CapabilityError, match="no single Gate dispatch claim"):
        executor(proposal)
    # The Gate never fills in a missing grant, so the executor never runs and nothing is signed.
    refused = kernel["gate"].run(proposal, executor=executor)
    assert refused.state == "refused"
    assert not kernel["ledger"].by_type("receipt")
    # A payload that is not exactly a seam payload is refused at the executor; the Gate records no receipt.
    rec = _decide(kernel, payload={**organs.seam_payload(**EFFECT), "extra": "scope"})
    assert rec.state == "reconciliation_required"
    assert not kernel["ledger"].by_type("receipt")


def test_a_witness_under_another_kernel_signer_is_not_attested(kernel):
    proposal = _proposal(kernel["actor"].passport_id, organs.seam_payload(**EFFECT))
    grant = kernel["gate"].grants.issue_single_action(proposal=proposal, policy_version="1.0.0")
    stranger = WitnessSigner(key=os.urandom(32), env="production")
    executor = organs.seam_executor(ledger=kernel["ledger"], signer=stranger, seam_key=kernel["seam_key"])
    rec = kernel["gate"].run(proposal, executor=executor, standing_grant=grant)
    assert rec.state == "reconciliation_required"
    assert any("does not verify under the Kernel signer" in r for r in rec.refusal_reasons)


def test_the_seam_keeps_no_competing_plane():
    # The Kernel side adds no gate, grant issuer or ledger: greg/organs.py constructs none of them.
    tree = ast.parse(open(os.path.join(ROOT, "greg", "organs.py")).read())
    called = {(n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", None))
              for n in ast.walk(tree) if isinstance(n, ast.Call)}
    assert not called & {"ConsequenceGate", "GrantIssuer", "issue_single_action", "EvidenceLedger", "WitnessSigner"}
    # The organ side's check takes the Kernel's public key and nothing organ-local.
    import inspect
    params = inspect.signature(organs.verify_gate_decision).parameters
    assert "kernel_public_key" in params and not {"grant_id", "grant", "session"} & set(params)
    # DALEOBANKS's manifest states that every external action needs the Kernel gate, and records its organ-local
    # publish seam and the Kernel check that replaces it (as a comment: its live fields feed a frozen corpus).
    path = os.path.join(ROOT, "organs", "daleobanks.manifest.yaml")
    manifest = yaml.safe_load(open(path))
    assert manifest["authority"]["external_actions_require_kernel_gate"] is True
    text = open(path).read()
    assert "services/publish_authority.py" in text and "greg.organs.verify_gate_decision" in text


def test_no_organ_decision_is_signed_for_an_effect_whose_consequences_are_not_disclosed(kernel):
    proposal = _proposal(kernel["actor"].passport_id, organs.seam_payload(**EFFECT))
    proposal.context.pop("consequence_disclosure")
    grant = kernel["gate"].grants.issue_single_action(proposal=proposal, policy_version="1.0.0")
    rec = kernel["gate"].run(proposal, standing_grant=grant, executor=organs.seam_executor(
        ledger=kernel["ledger"], signer=kernel["signer"], seam_key=kernel["seam_key"]))
    assert rec.state == "refused" and rec.refusal_reasons == ["no consequence disclosure"]
    assert not kernel["ledger"].by_type("receipt")
