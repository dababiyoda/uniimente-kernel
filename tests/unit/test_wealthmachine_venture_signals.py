"""WMI validation plans, next actions and monetization paths as Goal Gravity input (docs/GOAL_GRAVITY.md section 4).

The fixture is the wire VentureAssessment WealthMachineIntelligence's own ``OpportunityIntakeService`` returned,
run offline, for the FIRE packet of WMI ``tests/test_opportunity_intake.py`` (only ``id`` and ``created_at`` were
then fixed). Nothing here reaches a live organ or the network.

What the tests pin down: the three fields survive under the PROPOSED venture-assessment 1.2 shape with declared
loss; they become beliefs the intersection detector reads; and the loop has no retention consumer for them,
because ``AsymmetryRetention`` takes a ledgered outcome bound to an executed move and a plan is neither.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import tempfile

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from adapters import wealthmachine_assessment as wva
from adapters import wealthmachine_venture_signals as wvs
from adapters.contract_validation import validate_contract
from adapters.daleobanks_context_packet import schema_validator
from adapters.daleobanks_opportunity import AdapterError
from egregore.contracts import ContractError
from egregore.goals import GoalSpec, OpportunityFactor, PlanNode, WakeCondition
from egregore.organ_signals import assessment_signal, venture_plan_signal
from provenance.ledger import EvidenceLedger
from tests.unit.test_goal_gravity import AUTH_REF, T0, T1, brief_move, governor, make_loop, stack  # noqa: F401

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FIRST_STEP = ("Post one educational thread on the thesis and offer a free checklist waitlist; measure saves, replies, "
              "and signups")

FIRE_ASSESSMENT = {
    "id": "494d1e71-109a-49b3-9b67-95e47c04e9f4",
    "opportunity_packet_id": "packet-fire-1",
    "go_no_go": "go",
    "opportunity_score": 0.696,
    "market_alignment": 0.49,
    "expected_roi": "modeled 14.225x over 18 months; unknown until validation — no revenue promises",
    "risk_level": "low",
    "legal_readiness": "review_required",
    "product_hypothesis": "educational checklist",
    "pricing_hypothesis": "$33.64 modeled price point; test willingness to pay before building",
    "validation_plan": [FIRST_STEP, "Draft landing-page copy and collect waitlist interest (no payment yet)",
                        "Run 3-5 buyer interviews from engaged repliers"],
    "monetization_paths": ["paid checklist", "paid workshop", "paid newsletter"],
    "recommended_next_action": FIRST_STEP,
    "requires_human_approval": True,
    "reasons": [
        "opportunity score 0.696 meets the 0.55 threshold",
        "engine risk level: Ultra Low",
        "[bear] only 1 evidence item(s); demand is asserted, not shown; willingness to pay is untested until a buyer "
        "commits value",
        "[incumbent_response] an incumbent with distribution can copy educational checklist quickly; the durable edge "
        "must be trust and cultural specificity, not the artifact itself",
        "[adoption_friction] audience interest does not imply workflow change; the smallest validation action must "
        "measure behavior, not applause",
        "finance content must remain educational; no personalized advice",
    ],
    "cases": [
        {"case": "bull", "stance": "for", "severity": "medium",
         "argument": "opportunity score 0.696 clears threshold; 3 monetization paths identified", "resolved": False},
        {"case": "bear", "stance": "against", "severity": "medium",
         "argument": "only 1 evidence item(s); demand is asserted, not shown; willingness to pay is untested until a "
                     "buyer commits value", "resolved": False},
        {"case": "fraud_manipulation", "stance": "neutral", "severity": "low",
         "argument": "no sybil indicators in the evidence set; keep verifying provenance", "resolved": False},
        {"case": "incumbent_response", "stance": "against", "severity": "medium",
         "argument": "an incumbent with distribution can copy educational checklist quickly; the durable edge must be "
                     "trust and cultural specificity, not the artifact itself", "resolved": False},
        {"case": "adoption_friction", "stance": "against", "severity": "medium",
         "argument": "audience interest does not imply workflow change; the smallest validation action must measure "
                     "behavior, not applause", "resolved": False},
        {"case": "do_nothing", "stance": "against", "severity": "low",
         "argument": "skipping this preserves founder attention for a stronger signal; the cost of waiting is one cycle "
                     "of learning, not the market", "resolved": False},
        {"case": "opportunity_cost", "stance": "against", "severity": "low",
         "argument": "score 0.696 vs. alignment 0.49: compare against the best alternative use of the same attention "
                     "and budget", "resolved": False},
    ],
    "created_at": "2026-10-13T12:30:00+00:00",
    "schema_version": "1.1",
}


def wire(**overrides):
    out = copy.deepcopy(FIRE_ASSESSMENT)
    out.update(overrides)
    return out


def adapted(**overrides):
    return wvs.adapt(wire(**overrides), transport_identity="wealthmachine")


def bound(payload):
    body = json.dumps(payload, sort_keys=True).encode("utf-8")
    return {"identity": "wealthmachine", "signed": "true", "identity_isolated": "false",
            "body_digest": hashlib.sha256(body).hexdigest()}, body


def independent_validator():
    schema = json.load(open(os.path.join(ROOT, "contracts", "venture-assessment-1.2.proposed.schema.json")))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=FormatChecker())


# ---------------------------------------------------------------- declared mapping and loss

def test_every_wire_key_is_mapped_or_declared_lost():
    schema = json.load(open(os.path.join(ROOT, "contracts", "wire-venture-assessment.schema.json")))
    assert set(wvs.WIRE_FIELDS) == set(schema["properties"])   # the source list cannot drift from the wire contract
    lost = " ".join(wvs.INFORMATION_LOST)
    lost_tokens = {w.strip(",()") for w in lost.split()}
    for key in wvs.WIRE_FIELDS:
        assert (key in wvs.WIRE_KEY_MAPPING) != (key in lost_tokens), key   # exactly one of mapped or lost
    for case_key in ("stance", "severity", "resolved"):
        assert f"cases[].{case_key}" in lost
    assert wvs.INFORMATION_ADDED and wvs.ASSUMPTIONS


def test_every_proposed_field_has_a_declared_source():
    proposed = json.load(open(os.path.join(ROOT, "contracts", "venture-assessment-1.2.proposed.schema.json")))
    assert {k.split(".")[0] for k in wvs.FIELD_MAPPING} == set(proposed["properties"])
    current = json.load(open(os.path.join(ROOT, "contracts", "venture-assessment.schema.json")))
    # 1.2 is 1.1 plus exactly the three plan fields; 1.1 itself is untouched and still has none of them.
    assert set(proposed["properties"]) - set(current["properties"]) == set(wvs.PLAN_FIELDS)
    assert not set(wvs.PLAN_FIELDS) & set(current["properties"])
    assert proposed["required"] == current["required"]
    assert "PROPOSED" in proposed["description"] and "constitutional decision" in proposed["description"]


@pytest.mark.parametrize("field,value", [
    ("market_alignment", 0.9), ("expected_roi", "modeled 99x"), ("risk_level", "high"),
    ("legal_readiness", "standard"), ("product_hypothesis", "paid course"), ("pricing_hypothesis", "$1"),
    ("schema_version", "1.0"),
])
def test_declared_losses_never_reach_the_proposed_object(field, value):
    assert adapted(**{field: value}).proposed == adapted().proposed


@pytest.mark.parametrize("field,value,dest", [
    ("validation_plan", ["Run 3-5 buyer interviews from engaged repliers"], "validation_plan"),
    ("monetization_paths", ["paid workshop"], "monetization_paths"),
    ("recommended_next_action", "gather evidence", "recommended_next_action"),
    ("go_no_go", "defer", "verdict"),
    ("opportunity_score", 0.5, "opportunity_score"),
    ("reasons", ["changed"], "structured_reasons"),
    ("created_at", "2026-10-13T12:31:00+00:00", "assessed_at"),
])
def test_every_mapped_wire_key_reaches_its_declared_destination(field, value, dest):
    before, after = adapted().proposed, adapted(**{field: value}).proposed
    assert {k for k in set(before) | set(after) if before.get(k) != after.get(k)} == {dest}


# ---------------------------------------------------------------- mapping and schema validity

def test_the_real_wmi_assessment_maps_field_by_field():
    result = adapted()
    p = result.proposed
    assert p["schema_version"] == "1.2" and result.core["schema_version"] == "1.1"
    assert p["validation_plan"] == FIRE_ASSESSMENT["validation_plan"]
    assert p["recommended_next_action"] == FIRST_STEP
    assert p["monetization_paths"] == ["paid checklist", "paid workshop", "paid newsletter"]
    assert p["assessed_by"] == "spiffe://uniimente.internal/organ/wealthmachine"
    assert p["requires_human_approval"] is True and p["execution_authority"] is False
    assert {k: v for k, v in p.items() if k not in wvs.PLAN_FIELDS and k != "schema_version"} == \
        {k: v for k, v in result.core.items() if k != "schema_version"}
    assert result.core == wva.adapt(wire(), transport_identity="wealthmachine")   # the 1.1 core is exactly 1.1's


def test_output_validates_against_the_proposed_contract_and_the_core_against_the_current_one():
    result = adapted()
    assert list(independent_validator().iter_errors(result.proposed)) == []
    validate_contract(result.core, "venture-assessment")
    with pytest.raises(ValueError):   # 1.1 has no room for the plan fields: why a 1.2 shape is needed at all
        validate_contract(result.proposed, "venture-assessment")
    with pytest.raises(ValueError, match="unregistered contract"):   # not admitted at any organ boundary
        validate_contract(result.proposed, "venture-assessment-1.2.proposed")


def test_a_missing_format_implementation_refuses(monkeypatch):
    proposed = adapted().proposed
    schema_validator.cache_clear()
    from adapters.contract_validation import validator
    validator.cache_clear()
    monkeypatch.delitem(FormatChecker.checkers, "date-time", raising=False)
    try:
        with pytest.raises(AdapterError, match="format implementation unavailable"):
            adapted()                        # the composed 1.1 adapter refuses first
        with pytest.raises(AdapterError, match="format implementation unavailable"):
            wvs.validate_proposed(proposed)  # and the proposed-contract validator refuses on its own
    finally:
        schema_validator.cache_clear()
        validator.cache_clear()


def test_step_and_next_action_origins_follow_wmis_own_rule():
    assert [wvs.step_origin(s) for s in FIRE_ASSESSMENT["validation_plan"]] == [
        "not_engine_template", "engine_template", "engine_template"]
    assert wvs.next_action_origin(adapted().proposed) == "first_validation_step"
    assert wvs.next_action_origin({"validation_plan": [], "recommended_next_action": "gather evidence"}) == \
        "empty_plan_fallback"
    assert wvs.next_action_origin({"validation_plan": ["a"], "recommended_next_action": "b"}) == "unmatched"
    assert wvs.next_action_origin({}) is None


# ---------------------------------------------------------------- missing inputs

def test_absent_plan_fields_stay_absent_never_filled():
    bare = wire()
    for name in wvs.PLAN_FIELDS:
        del bare[name]
    result = wvs.adapt(bare, transport_identity="wealthmachine")
    assert not set(wvs.PLAN_FIELDS) & set(result.proposed)   # no "gather evidence" fallback invented
    with pytest.raises(ContractError, match="no plan field"):
        venture_plan_signal(result.proposed)
    only_action = wire()
    del only_action["validation_plan"]
    obs = {o["attribute"]: o["value"] for o in venture_plan_signal(
        wvs.adapt(only_action, transport_identity="wealthmachine")).payload["observations"]}
    assert obs["wmi.next_action_origin"] == "unmatched" and "wmi.validation_step_count" not in obs


@pytest.mark.parametrize("missing", ["id", "created_at", "opportunity_packet_id", "go_no_go"])
def test_a_missing_required_core_field_is_refused_not_invented(missing):
    payload = wire()
    del payload[missing]
    with pytest.raises(AdapterError):
        wvs.adapt(payload, transport_identity="wealthmachine")


# ---------------------------------------------------------------- hostile inputs

@pytest.mark.parametrize("field,value", [
    ("go_no_go", "execute"), ("risk_level", "none"), ("requires_human_approval", False),
    ("validation_plan", "one step"), ("validation_plan", [1, 2]), ("monetization_paths", [None]),
    ("recommended_next_action", ["a"]), ("opportunity_score", 7), ("created_at", "tomorrow"),
])
def test_wrong_enums_and_types_are_refused(field, value):
    with pytest.raises(AdapterError):
        adapted(**{field: value})


@pytest.mark.parametrize("extra", [
    {"assessed_by": "spiffe://uniimente.internal/organ/constitutional-controller"},
    {"execution_authority": True}, {"trust_level": "verified"}, {"author": "alfonso"},
])
def test_a_payload_cannot_name_its_own_author_trust_or_authority(extra):
    with pytest.raises(AdapterError):
        wvs.adapt({**wire(), **extra}, transport_identity="wealthmachine")


def test_identity_comes_from_transport_and_proposed_objects_cannot_inflate_authority():
    with pytest.raises(AdapterError, match="unknown transport identity"):
        wvs.adapt(wire(), transport_identity="spiffe://uniimente.internal/organ/wealthmachine")
    proposed = adapted().proposed
    for forged in ({**proposed, "execution_authority": True}, {**proposed, "requires_human_approval": False},
                   {**proposed, "schema_version": "1.1"}, {**proposed, "assessed_by": "wmi"},
                   {**proposed, "next_move": "execute"}):
        with pytest.raises(ContractError):
            venture_plan_signal(forged)


def test_attributed_trust_binds_to_the_verified_body():
    payload = wire()
    transport, body = bound(payload)
    result = wvs.adapt(payload, transport_identity="wealthmachine")
    assert venture_plan_signal(result.proposed, transport=transport, body=body).trust_level == "attributed"
    assert venture_plan_signal(result.proposed).trust_level == "untrusted"
    with pytest.raises(ContractError):
        venture_plan_signal(result.proposed, transport={**transport, "identity": "daleobanks"}, body=body)
    with pytest.raises(ContractError):
        venture_plan_signal(result.proposed, transport=transport, body=body + b" ")
    other_transport, other_body = bound(wire(id="00000000-0000-4000-8000-0000000000aa"))
    with pytest.raises(ContractError, match="not adapted from the verified body"):
        venture_plan_signal(result.proposed, transport=other_transport, body=other_body)
    # Same id, altered plan: what the verified body never said is not attributed to WMI.
    altered = venture_plan_signal({**result.proposed, "monetization_paths": ["paid signals group"]},
                                  transport=transport, body=body)
    trust = {o["attribute"]: o.get("trust_level", altered.trust_level) for o in altered.payload["observations"]}
    assert altered.trust_level == "attributed"
    assert trust["wmi.monetization_path.0"] == trust["wmi.monetization_path_count"] == "untrusted"
    assert trust["wmi.validation_step.0"] == trust["wmi.recommended_next_action"] == "attributed"


def test_plan_observations_are_typed_as_what_they_are():
    obs = {o["attribute"]: o for o in venture_plan_signal(adapted()).payload["observations"]}
    assert obs["wmi.validation_step_count"]["value"] == 3
    assert obs["wmi.non_template_step_count"]["value"] == 1   # two of WMI's three steps are fixed text
    assert obs["wmi.validation_step_origin.1"]["value"] == "engine_template"
    assert obs["wmi.monetization_path_count"]["value"] == 3 and obs["wmi.monetization_path.0"]["value"] == "paid checklist"
    for name in ("wmi.validation_step.0", "wmi.recommended_next_action", "wmi.monetization_path.2"):
        assert "method" not in obs[name] and obs[name]["confidence"] == 0.5   # recommendations establish nothing
    for name in ("wmi.validation_step_count", "wmi.non_template_step_count", "wmi.next_action_origin"):
        assert obs[name]["method"] == "deterministic_computation" and obs[name]["confidence"] == 1.0
    assert {o["subject"] for o in obs.values()} == {f"opportunity:{adapted().proposed['packet_id']}"}


# ---------------------------------------------------------------- end to end on a JSONL ledger

def fire_goal(packet_id):
    subject = f"opportunity:{packet_id}"
    return GoalSpec.build(
        founder_intent="decide the FIRE checklist venture when it has a specific, monetizable test",
        desired_state="a founder decision on the FIRE checklist venture", priority=2,
        authority={"authorized_by": "alfonso_lopez", "authorization_ref": AUTH_REF, "legal_principal": "alfonso_lopez",
                   "max_consequence_class": "internal_write"}, time_horizon="weeks",
        plan=[PlanNode.build(node_id="F1", outcome="decision package", gate="founder decision", sbm="fire.decided",
                             sbm_direction="eq", sbm_target=True,
                             interventions=(brief_move(payload={"topic": "fire checklist"}),))],
        wake_conditions=(WakeCondition.build(kind="tag", match="never-emitted", weight=1.0),),
        opportunity_factors=(
            OpportunityFactor.build(factor_id="monetizable", domain="market", subject=subject,
                                    attribute="wmi.monetization_path_count", direction="gte", threshold=1, weight=1.0,
                                    effect="upside_up"),
            OpportunityFactor.build(factor_id="specific-test", domain="validation", subject=subject,
                                    attribute="wmi.non_template_step_count", direction="gte", threshold=1, weight=1.0,
                                    effect="feasibility_up")),
        intersection_threshold=2.0)


def test_wmi_plan_fields_reach_the_intersection_detector_on_a_jsonl_ledger_but_never_retention(stack):
    compiled, *_ = stack
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "ledger.jsonl")
        ledger = EvidenceLedger(compiled.constitution_hash, path=path)
        loop = make_loop(stack, ledger=ledger)
        payload = wire()
        transport, body = bound(payload)
        result = wvs.adapt(payload, transport_identity="wealthmachine")
        goal_id = loop.registry.authorize(fire_goal(result.proposed["packet_id"]), now=T0)
        core = assessment_signal(result.core, transport=transport, body=body)   # the 1.1 route is unchanged
        plan = venture_plan_signal(result.proposed, transport=transport, body=body)
        turn = loop.turn(trigger_id="t1", now=T1, signals=[core, plan], resources=governor())
        assert goal_id in turn.woken
        assert loop.registry.state(goal_id).wake_reason.startswith("favorable intersection")
        summary = next(p for p in turn.processed if p["goal_id"] == goal_id)
        assert summary["intersection"]["favorable"] and summary["intersection"]["domains"] == ["market", "validation"]
        subject = f"opportunity:{result.proposed['packet_id']}"
        assert loop.world.belief(subject, "wmi.recommended_next_action").value == FIRST_STEP
        assert loop.world.belief(subject, "wmi.recommended_verdict").value == "go"   # 1.1 core beliefs alongside
        assert loop.world.belief(subject, "wmi.monetization_path_count").trust_level == "attributed"

        # Retention has no consumer for a plan: it takes a ledgered outcome bound to an executed move.
        with pytest.raises(ValueError, match="ledgered outcome"):
            loop.retention.retain(goal_id=goal_id, outcome_ref=loop.world.record_hash(plan.signal_id),
                                  what_worked=[FIRST_STEP], assets=[], now=T1)
        assert not ledger.by_type("egregore.asset_retained")

        ledger.close()
        reopened = EvidenceLedger(compiled.constitution_hash, path=path)
        ok, msg = reopened.verify_chain()
        assert ok, msg
        loop2 = make_loop(stack, ledger=reopened)
        assert loop2.world.belief(subject, "wmi.non_template_step_count").value == 1
        assert loop2.detector.detect(loop2.registry.get(goal_id), now=T1, record=False).favorable
        reopened.close()


def test_a_plan_of_only_fixed_steps_is_not_evidence_of_a_specific_test(stack):
    loop = make_loop(stack)
    result = adapted(validation_plan=list(wvs.ENGINE_TEMPLATE_STEPS),
                     recommended_next_action=wvs.ENGINE_TEMPLATE_STEPS[0])   # the packet had no validation action
    goal_id = loop.registry.authorize(fire_goal(result.proposed["packet_id"]), now=T0)
    turn = loop.turn(trigger_id="t1", now=T1, signals=[venture_plan_signal(result)], resources=governor())
    assert goal_id not in turn.woken
    report = loop.detector.detect(loop.registry.get(goal_id), now=T1, record=False)
    assert not report.favorable and "specific-test" in report.unsatisfied


# ------------------------------------------------------------------ sixth-increment review: organ trust

def test_the_next_action_origin_is_untrusted_when_either_field_it_reads_changed():
    """organ-trust-05: the origin compares the next action with the plan but was bound to the next action only, so a
    changed plan flipped it while it stayed attributed."""
    payload = wire(recommended_next_action="Call ten buyers")
    transport, body = bound(payload)
    proposed = wvs.adapt(payload, transport_identity="wealthmachine").proposed
    honest = {o["attribute"]: (o["value"], o.get("trust_level", "attributed"))
              for o in venture_plan_signal(proposed, transport=transport, body=body).payload["observations"]}
    assert honest["wmi.next_action_origin"] == ("unmatched", "attributed")
    steered = {**proposed, "validation_plan": ["Call ten buyers", *proposed["validation_plan"][1:]]}
    seen = {o["attribute"]: (o["value"], o.get("trust_level", "attributed"))
            for o in venture_plan_signal(steered, transport=transport, body=body).payload["observations"]}
    assert seen["wmi.next_action_origin"] == ("first_validation_step", "untrusted")

