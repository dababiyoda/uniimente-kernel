"""Organ outputs become typed experience through canonical contracts (directive section 8, NOTHING IS DISCONNECTED).

Fixtures are the same synthetic wire payloads the phase-zero integration test uses; nothing here
reaches a live organ.
"""
from __future__ import annotations

import hashlib
import json

import pytest

from adapters import daleobanks_opportunity as dop
from adapters import wealthmachine_assessment as wva
from egregore.contracts import ContractError
from egregore.goals import GoalSpec, PlanNode, WakeCondition
from egregore.organ_signals import (ASSUMPTIONS, INFORMATION_ADDED, INFORMATION_LOST, assessment_signal, packet_signal,
                                    resolution_signals, unresolved_signal)
from tests.integration.test_phase_zero_connection import wire_assessment, wire_packet
from tests.unit.test_goal_gravity import AUTH_REF, T0, T1, T2, brief_move, governor, make_loop, stack  # noqa: F401

KERNEL = "spiffe://uniimente.internal/organ/constitutional-controller"


def bound(wire, identity):
    """The raw body a verify_headers call verified, and the shape of the result it returns for that body."""
    body = json.dumps(wire, sort_keys=True).encode("utf-8")
    return {"identity": identity, "signed": "true", "identity_isolated": "false",
            "body_digest": hashlib.sha256(body).hexdigest()}, body


TRANSPORT, BODY = bound(wire_packet(), "daleobanks")


def canonical_packet():
    result = dop.adapt(wire_packet(), transport_identity="daleobanks")
    assert result.unresolved == ["governing_bottleneck"]
    return dop.resolve(result, {"governing_bottleneck": "no automated input generator"}, resolved_by=KERNEL)


def score_goal(problem_class, packet_id):
    return GoalSpec.build(
        founder_intent=f"decide the parser venture ({problem_class})", desired_state="a decided parser venture", priority=2,
        authority={"authorized_by": "alfonso_lopez", "authorization_ref": AUTH_REF, "legal_principal": "alfonso_lopez",
                   "max_consequence_class": "internal_write"}, time_horizon="weeks",
        plan=[PlanNode.build(node_id="V1", outcome="score known", gate=f"{problem_class} gate",
                             sbm=f"opportunity:{packet_id}.wmi.opportunity_score", sbm_direction="gte", sbm_target=0.5,
                             interventions=(brief_move(payload={"topic": problem_class}),), problem_class=problem_class),
              PlanNode.build(node_id="V2", outcome="next", gate="next", sbm="parser.next", sbm_direction="eq", sbm_target=True,
                             interventions=(brief_move(intervention_id="n", payload={"topic": "next"}),))],
        wake_conditions=(WakeCondition.build(kind="domain", match="venture"),))


def test_mapping_is_declared_and_partial_translations_are_refused():
    assert INFORMATION_LOST and INFORMATION_ADDED and ASSUMPTIONS
    partial = dop.adapt(wire_packet(), transport_identity="daleobanks")
    with pytest.raises(ContractError):
        packet_signal(partial)
    gap = unresolved_signal(partial)
    obs = {o["attribute"]: o for o in gap.payload["observations"]}
    assert obs["unresolved.governing_bottleneck"]["value"] is True and obs["unresolved_count"]["value"] == 1
    with pytest.raises(ContractError):
        packet_signal({"packet_id": "not canonical"})


def test_a_canonical_packet_integrates_with_honest_trust_and_content_identity(stack):
    loop = make_loop(stack)
    packet = canonical_packet()
    untrusted = packet_signal(packet)
    attributed = packet_signal(packet, transport=TRANSPORT, body=BODY)
    assert untrusted.trust_level == "untrusted" and attributed.trust_level == "attributed"
    with pytest.raises(ContractError):
        packet_signal(packet, transport={"identity": "daleobanks"}, body=BODY)   # not a verify_headers result
    with pytest.raises(ContractError):
        packet_signal(packet, transport=TRANSPORT)   # a digest without the body it verified binds nothing
    with pytest.raises(ContractError):
        packet_signal(packet, body=BODY)   # a body without its verified transport proves nothing
    with pytest.raises(ContractError):
        packet_signal(packet, transport={**TRANSPORT, "identity": "wealthmachine"}, body=BODY)   # wrong organ
    with pytest.raises(ContractError):
        packet_signal(packet, transport=TRANSPORT, body=BODY + b" ")   # digest mismatch
    other_transport, other_body = bound({**wire_packet(), "id": "00000000-0000-4000-8000-0000000000ff"}, "daleobanks")
    with pytest.raises(ContractError):   # a genuinely verified body for a different packet
        packet_signal(packet, transport=other_transport, body=other_body)
    resolution = resolution_signals(packet)   # the resolver's answer travels under the resolver's identity
    loop.turn(trigger_id="t1", now=T1, signals=[attributed, *resolution], resources=governor())
    subject = f"opportunity:{packet['packet_id']}"
    resolved = loop.world.belief(subject, "resolved.governing_bottleneck")
    assert resolved.value == "no automated input generator" and resolved.source == KERNEL
    assert resolved.trust_level == "untrusted" and loop.world.belief(subject, "governing_bottleneck") is None
    assert loop.world.belief(subject, "affected_actor_count").establishes == "fact_within_model"
    assert loop.world.belief(subject, "pain_owner").establishes is None   # organ synthesis is untyped
    assert packet_signal(packet, transport=TRANSPORT, body=BODY).signal_id == attributed.signal_id   # redelivery is the same signal
    changed = {**packet, "governing_bottleneck": "no generator and no budget"}
    assert packet_signal(changed).signal_id != untrusted.signal_id   # a correction is a new signal


def test_a_wmi_score_can_clear_a_forecast_gate_but_never_a_demand_gate(stack):
    compiled, passports, ledger, gate, actor = stack
    from capabilities.genome import GenomeRegistry
    from capabilities.router import CapabilityRouter
    from egregore.gravity import GoalGravityLoop
    genomes = GenomeRegistry()
    loop = GoalGravityLoop(ledger=ledger, compiled=compiled, passports=passports, actor=actor.passport_id,
                           legal_principal="alfonso_lopez", genomes=genomes,
                           capability_router=CapabilityRouter(genomes, ledger=ledger))
    wire = {**wire_assessment(), "opportunity_score": 0.8}
    assessment = wva.adapt(wire, transport_identity="wealthmachine")
    packet_id = assessment["packet_id"]
    forecast = loop.registry.authorize(score_goal("forecast", packet_id), now=T0)
    demand = loop.registry.authorize(score_goal("market_demand", packet_id), now=T0)
    transport, body = bound(wire, "wealthmachine")
    signal = assessment_signal(assessment, transport=transport, body=body)
    assert signal.trust_level == "attributed"
    turn = loop.turn(trigger_id="t1", now=T1, signals=[signal], resources=governor(), evidence_confidence=0.9)
    by_goal = {p["goal_id"]: p for p in turn.processed}
    assert by_goal[forecast]["active_node_id"] == "V2"   # a hypothesis-grade score answers a forecast
    assert by_goal[demand]["active_node_id"] == "V1"     # but never proves demand
    assert any("market_demand gate needs external_fact" in b for b in loop.registry.state(demand).blockers)
    belief = loop.world.belief(f"opportunity:{packet_id}", "wmi.recommended_verdict")
    assert belief.value == "go" and belief.establishes == "hypothesis"
    case = loop.world.belief(f"opportunity:{packet_id}", "wmi.case.bear")
    assert case.establishes == "objection"
    assert loop.world.belief(f"opportunity:{packet_id}", "wmi.requires_human_approval").value is True


# ------------------------------------------------------------------ attributed trust is bound to the body, field by field

def _trust_by_attribute(signal):
    return {o["attribute"]: o.get("trust_level", signal.trust_level) for o in signal.payload["observations"]}


def test_a_packet_field_changed_after_verification_is_not_attributed_to_the_organ():
    """The verified body binds every field, not only the id: an altered field under the same id is untrusted."""
    packet = canonical_packet()
    honest = _trust_by_attribute(packet_signal(packet, transport=TRANSPORT, body=BODY))
    assert honest["observed_failure"] == "attributed" and honest["payer"] == "attributed"
    assert "governing_bottleneck" not in honest   # the kernel's resolver supplied it: never under DALEOBANKS's source
    plain = _trust_by_attribute(packet_signal(dict(packet), transport=TRANSPORT, body=BODY))
    assert plain["governing_bottleneck"] == "untrusted"   # a plain copy lost the attribution: untrusted, not attributed

    from adapters.contract_validation import Resolved
    altered = Resolved({**packet, "payer": "someone the organ never named"}, packet.resolutions)
    trust = _trust_by_attribute(packet_signal(altered, transport=TRANSPORT, body=BODY))
    assert trust["payer"] == "untrusted"
    assert trust["observed_failure"] == "attributed"   # what the body did say stays attributed
    assert {k: v for k, v in trust.items() if k != "payer"} == {k: v for k, v in honest.items() if k != "payer"}


def test_a_packet_whose_provenance_was_changed_attributes_nothing():
    """created_by and created_at set the source and time of every observation: altering either untrusts them all."""
    packet = canonical_packet()
    for field, value in (("created_by", "spiffe://uniimente.internal/organ/wealthmachine"),
                         ("created_at", "2001-01-01T00:00:00Z")):
        trust = _trust_by_attribute(packet_signal({**packet, field: value}, transport=TRANSPORT, body=BODY))
        assert set(trust.values()) == {"untrusted"}, field


def test_an_assessment_field_changed_after_verification_is_not_attributed_to_the_organ():
    wire = {**wire_assessment(), "opportunity_score": 0.4}
    transport, body = bound(wire, "wealthmachine")
    assessment = wva.adapt(wire, transport_identity="wealthmachine")
    honest = _trust_by_attribute(assessment_signal(assessment, transport=transport, body=body))
    assert set(honest.values()) == {"attributed"}

    inflated = _trust_by_attribute(assessment_signal({**assessment, "opportunity_score": 0.99},
                                                     transport=transport, body=body))
    assert inflated["wmi.opportunity_score"] == "untrusted"
    assert inflated["wmi.recommended_verdict"] == "attributed"

    redirected = _trust_by_attribute(assessment_signal(
        {**assessment, "packet_id": "00000000-0000-4000-8000-000000000000"}, transport=transport, body=body))
    assert set(redirected.values()) == {"untrusted"}   # a changed subject untrusts every observation on it


def test_the_kernels_own_evidence_state_does_not_lower_an_assessments_trust():
    """evidence_state is supplied by the caller at adapt time, never by WMI: it is not a change to the body."""
    wire = {**wire_assessment(), "opportunity_score": 0.7}
    transport, body = bound(wire, "wealthmachine")
    state = {"confidence": 0.6, "evidence_refs": ["sha256:" + "a" * 64]}
    assessment = wva.adapt(wire, transport_identity="wealthmachine", evidence_state=state)
    assert assessment["evidence_state"] == state
    trust = _trust_by_attribute(assessment_signal(assessment, transport=transport, body=body))
    assert set(trust.values()) == {"attributed"}


def test_per_observation_trust_lowers_but_never_raises_the_world_model_belief(stack):
    """End to end: an altered field reaches the world model untrusted, the untouched ones attributed."""
    loop = make_loop(stack)
    packet = canonical_packet()
    altered = {**packet, "payer": "someone the organ never named"}
    loop.turn(trigger_id="t-alter", now=T1, signals=[packet_signal(altered, transport=TRANSPORT, body=BODY)],
              resources=governor())
    subject = f"opportunity:{packet['packet_id']}"
    assert loop.world.belief(subject, "payer").trust_level == "untrusted"
    assert loop.world.belief(subject, "observed_failure").trust_level == "attributed"


def test_a_lower_trust_reading_from_the_same_source_never_replaces_the_verified_one(stack):
    """organ-trust-06: an altered field (untrusted, same organ source) refreshed the attributed belief, erasing the
    verified value from the belief state with no contradiction recorded."""
    loop = make_loop(stack)
    packet = canonical_packet()
    loop.turn(trigger_id="t1", now=T1, signals=[packet_signal(packet, transport=TRANSPORT, body=BODY)],
              resources=governor())
    from adapters.contract_validation import Resolved
    altered = Resolved({**packet, "payer": "someone the organ never named"}, packet.resolutions)
    loop.turn(trigger_id="t2", now=T1, signals=[packet_signal(altered, transport=TRANSPORT, body=BODY)],
              resources=governor())
    belief = loop.world.belief(f"opportunity:{packet['packet_id']}", "payer")
    assert belief.value == packet["payer"] and belief.trust_level == "attributed" and belief.contradicted
    assert [a["value"] for a in belief.alternatives] == ["someone the organ never named"]
    assert any(c["key"].endswith(":payer") or "payer" in c["key"] for c in loop.world.contradictions())


def test_a_resolver_supplied_opportunity_field_is_observed_under_the_resolver():
    packet = canonical_packet()
    [signal] = resolution_signals(packet)
    assert signal.source == KERNEL and signal.trust_level == "untrusted"
    assert [o["attribute"] for o in signal.payload["observations"]] == ["resolved.governing_bottleneck"]
    assert resolution_signals(dict(packet)) == []   # a plain copy carries no attribution (declared)


def test_a_forged_opportunity_gap_is_refused():
    """organ-trust-01 (opportunity route): a forged creator or gap with a genuinely verified body."""
    result = dop.adapt(wire_packet(), transport_identity="daleobanks")
    assert unresolved_signal(result, transport=TRANSPORT, body=BODY).trust_level == "attributed"
    import dataclasses
    for change in ({"unresolved": ["governing_bottleneck", "payer"]},
                   {"partial": {**result.partial, "created_by": "spiffe://uniimente.internal/organ/wealthmachine"}}):
        with pytest.raises(ContractError):
            unresolved_signal(dataclasses.replace(result, **change), transport=TRANSPORT, body=BODY)
