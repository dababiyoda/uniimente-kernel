"""The founder's five consequence tiers, held at the one policy engine every organ's Gate run crosses.

Both directions are tested: an undisclosed or unaccepted permanent effect cannot run, and a disclosed one the
approval path accepted does. Every counterparty here is an in-memory stub.
"""
import copy
import os

import pytest

from compiler.ucl_compiler import compile_constitution
from identity.machine_passport import PassportRegistry
from policy import disclosure as d
from policy.consequence_gate import ConsequenceGate
from policy.engine import Proposal, Verdict, evaluate
from provenance.commit_witness import WitnessSigner
from provenance.ledger import EvidenceLedger

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
COMPILED = compile_constitution(ROOT)
CONTROLS = {"limits": "one run", "observed_by": "the receipt", "stopped_by": "revoke the grant"}


def proposal(klass="external_contact", *, kinds=("reversible",), actor="a", **kw):
    p = Proposal(**{**dict(actor=actor, legal_principal="alfonso_lopez", action_class="draft.publish",
                           objective="o", payload={"text": "x"}, target="sandbox:outbox", consequence_class=klass,
                           evidence_confidence=0.95, evidence_refs=["sha256:" + "a" * 64], estimated_cost_usd=0.0,
                           requested_capability="draft.publish", expected_outcome="queued"), **kw})
    if kinds is not None:
        d.attach(p, effects=[{"effect": f"effect {k}", "reversibility": k, "correction": "c"} for k in kinds],
                 parties=["nobody"], systems=["stub"], controls=CONTROLS)
    return p


def verdict(p, **kw):
    return evaluate(COMPILED, p, identity_ok=True, grant=None, **kw)


def run(p_kw, *, approver=None):
    passports, ledger = PassportRegistry(), EvidenceLedger(COMPILED.constitution_hash)
    gate = ConsequenceGate(compiled=COMPILED, passports=passports, ledger=ledger, signer=WitnessSigner(env="development"))
    actor = passports.issue(kind="agent", creator="alfonso", owner_organ="uniimente-kernel",
                            legal_principal="alfonso_lopez", declared_capabilities=["draft.publish"],
                            budget_ceiling_usd=5.0, consequence_class="external_contact")
    p, ran = proposal(actor=actor.passport_id, **p_kw), []
    grant = gate.grants.issue_single_action(proposal=p, policy_version="1.0.0")
    rec = gate.run(p, standing_grant=grant, approver=approver,
                   executor=lambda q: ran.append(1) or {"observed_outcome": "queued", "result_class": "positive"})
    return rec, ran


@pytest.mark.parametrize("klass,kinds,expected", [
    ("read_only", None, d.REVERSIBLE_INTERNAL), ("internal_write", None, d.REVERSIBLE_INTERNAL),
    ("external_contact", ("reversible",), d.BOUNDED_EXTERNAL),
    ("financial", ("reversible", "partial"), d.PARTIALLY_IRREVERSIBLE),
    ("external_contact", ("reversible", "partial", "irreversible"), d.MATERIALLY_IRREVERSIBLE),
    ("irreversible", ("reversible",), d.MATERIALLY_IRREVERSIBLE),       # the class cannot be talked down
    ("external_contact", None, d.MATERIALLY_IRREVERSIBLE),               # silence is not harmlessness
    ("a_class_nobody_defined", None, d.MATERIALLY_IRREVERSIBLE)])
def test_the_worst_disclosed_consequence_decides_the_tier(klass, kinds, expected):
    assert d.tier(klass, proposal(klass, kinds=kinds).context.get("consequence_disclosure")) == expected


def test_a_prohibited_action_stays_prohibited_however_well_it_is_disclosed():
    banned = next(a for a, needs in COMPILED.reserved_matters.items() if needs == [])
    assert verdict(proposal(action_class=banned)).verdict is Verdict.DENY
    assert d.tier("external_contact", None, prohibited=True) == d.PROHIBITED


@pytest.mark.parametrize("klass", d.EXTERNAL_CLASSES)
def test_an_undisclosed_external_effect_is_denied_not_put_to_a_human(klass):
    out = verdict(proposal(klass, kinds=None))
    assert out.verdict is Verdict.DENY and "consequence_disclosure" in out.missing


def test_internal_work_needs_no_disclosure():
    assert verdict(proposal("internal_write", kinds=None)).verdict is Verdict.ALLOW


def test_recoverable_and_partial_effects_proceed_and_permanent_ones_wait_for_a_human():
    assert verdict(proposal(kinds=("reversible",))).verdict is Verdict.ALLOW
    assert verdict(proposal(kinds=("partial",))).verdict is Verdict.ALLOW
    out = verdict(proposal(kinds=("irreversible",)))
    assert out.verdict is Verdict.REQUIRE_HUMAN and "effect irreversible" in out.reasons[0]


def test_a_proposal_cannot_accept_its_own_permanent_consequences():
    p = proposal(kinds=("irreversible",))
    p.context.update(accepted=True, accepts=d.digest(p.context["consequence_disclosure"]), human_approval=True)
    assert verdict(p).verdict is Verdict.REQUIRE_HUMAN


@pytest.mark.parametrize("field,value", [("target", "elsewhere"), ("estimated_cost_usd", 9.0),
                                         ("requested_capability", "other"), ("consequence_class", "financial")])
def test_a_disclosure_written_for_another_action_does_not_cover_this_one(field, value):
    p = proposal()
    setattr(p, field, value)
    out = verdict(p)
    assert out.verdict is Verdict.DENY and any("but the action's is" in r for r in out.reasons)


@pytest.mark.parametrize("damage", [
    lambda x: x.pop("affected"), lambda x: x.update(effects=[]), lambda x: x["effects"][0].update(correction=" "),
    lambda x: x["effects"][0].update(reversibility="mostly"), lambda x: x["affected"].update(parties=[]),
    lambda x: x["controls"].pop("stopped_by"), lambda x: x["scope"].update(executions=2),
    lambda x: x["scope"].update(executions=True), lambda x: x.update(valid_hours=10_000),
    lambda x: x.update(extra="hidden")])
def test_an_incomplete_or_widened_disclosure_is_not_one(damage):
    p = proposal()
    damage(p.context["consequence_disclosure"])
    assert verdict(p).verdict is Verdict.DENY


def test_any_change_to_the_disclosure_changes_what_an_acceptance_names():
    one = proposal(kinds=("irreversible",)).context["consequence_disclosure"]
    two = copy.deepcopy(one)
    two["effects"][0]["effect"] += "."
    assert d.digest(one) != d.digest(two)


def test_a_human_is_never_asked_to_approve_what_evidence_already_refuses():
    """The 0.9 evidence floor for irreversible actions was declared and never reached: the human check came first."""
    out = verdict(proposal("irreversible", evidence_confidence=0.6))
    assert out.verdict is Verdict.DENY and "sufficient_evidence" in out.missing
    assert verdict(proposal("irreversible")).verdict is Verdict.REQUIRE_HUMAN


def test_through_the_gate_a_permanent_effect_runs_only_when_the_approval_path_says_yes():
    rec, ran = run({"kinds": ("irreversible",)})
    assert rec.state == "expired" and not ran
    rec, ran = run({"kinds": ("irreversible",)}, approver=lambda p, reasons: (False, "no"))
    assert rec.state == "denied" and not ran
    rec, ran = run({"kinds": ("irreversible",)}, approver=lambda p, reasons: (True, "accepted"))
    assert rec.state == "recorded" and ran == [1]


def test_through_the_gate_a_legitimate_recoverable_effect_is_not_obstructed():
    rec, ran = run({"kinds": ("partial",)})
    assert rec.state == "recorded" and ran == [1]


def test_a_models_candidate_move_is_disclosed_as_permanent_not_as_harmless():
    p = d.attach_undeclared(proposal(kinds=None))
    assert d.tier(p.consequence_class, p.context["consequence_disclosure"]) == d.MATERIALLY_IRREVERSIBLE
    assert verdict(p).verdict is Verdict.REQUIRE_HUMAN
