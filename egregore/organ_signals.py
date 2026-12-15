"""Organ outputs as experience: canonical organ contracts -> SignalEnvelope observations (directive section 8).

DALEOBANKS (perception) and WealthMachineIntelligence (assessment) already speak canonical kernel
contracts through ``adapters/``. This module is the next ring: it turns a schema-valid canonical
``opportunity-packet`` or ``venture-assessment`` into typed observations the world model can
integrate, so organ output stops being a dead record and starts changing goal state. It lives in
``egregore/`` rather than ``adapters/`` because the pinned boundary package that organs install
ships ``adapters/`` and must not depend on ``egregore``.

Rules (same as ``adapters/README.md``): declared mapping, information lost and added, assumptions;
no fabricated fields; identity from transport, never payload; no authority inflation.

* Trust is ``attributed`` only when the caller passes the result of
  ``adapters.bridge_transport.verify_headers`` together with the raw ``body`` it verified: the
  transport identity must be the producing organ, the body's digest must equal the verified digest,
  and re-adapting the body must yield the same canonical identifier. Otherwise ``untrusted``. Never
  ``verified``: an HMAC proves possession of a shared key, not an isolated identity. This is a
  consistency check on in-process inputs, not a security boundary: an in-process caller can build an
  envelope directly, which is why trust is attributed and never verified.
* Evidence types are honest. A WMI verdict and opportunity score are typed ``simulation``
  (they establish a hypothesis: the engine's market inputs are fixed constants), committee cases
  ``adversarial_review``; DALEOBANKS synthesis fields are untyped. None of it can clear a
  ``market_demand`` gate, which only an ``empirical_experiment`` outcome can.
* Signal identity includes content, so a corrected packet is a new signal, never a silent overwrite.
* Arrays become ``<name>_count`` plus ``<name>.<i>`` because observations are scalars.

Two later routes follow the same rules:

* DALEOBANKS perception: ``adapters/daleobanks_context_packet.py`` turns a DALEOBANKS ContextPacket into a
  kernel-valid canonical ContextPacket (or an explicit unresolved set); ``context_packet_signal`` and
  ``context_gap_signal`` make either one experience. Attributed trust covers only what the verified body itself
  said: a field an institutional resolver supplied, or one altered after verification, is observed ``untrusted``
  (``venture_plan_signal`` applies the same rule).
* WMI plan fields: ``adapters/wealthmachine_venture_signals.py`` keeps ``validation_plan``,
  ``recommended_next_action`` and ``monetization_paths`` under the PROPOSED venture-assessment 1.2 shape;
  ``venture_plan_signal`` makes them beliefs the relevance router, the intersection detector and plan metrics
  read. They are recommendations and echoes, not outcomes, so they never feed ``AsymmetryRetention``.
"""
from __future__ import annotations

from typing import Any, Mapping

import hashlib
import json

from adapters import daleobanks_context_packet as _dcp
from adapters import daleobanks_opportunity as _dop
from adapters import wealthmachine_assessment as _wva
from adapters import wealthmachine_venture_signals as _wvs
from adapters.contract_validation import strict_json, validate_contract
from adapters.daleobanks_opportunity import AdaptationResult

from .contracts import ContractError, SignalEnvelope, digest

CONFIDENCE = 0.5   # neither canonical contract carries a confidence; this declared constant is added information

PACKET_FIELD_MAPPING = {
    "subject": "opportunity:<packet_id>",
    "observed_failure|pain_owner|budget_owner|payer|governing_bottleneck|cheapest_decisive_test|smallest_intervention|"
    "possible_business_form|missing_proof|existing_workaround|mandate_capable_actor|wedge_to_control_path":
        "same-named attribute, string value, untyped (organ synthesis establishes nothing)",
    "capital_requirement_usd": "same-named attribute, number, untyped",
    "affected_actors": "affected_actor_count (deterministic_computation) + affected_actor.<i> (untyped)",
    "key_risks": "key_risk_count (deterministic_computation) + key_risk.<i> (untyped)",
    "evidence_refs": "evidence_ref_count (deterministic_computation) and the envelope's evidence_refs",
}
ASSESSMENT_FIELD_MAPPING = {
    "subject": "opportunity:<packet_id> (the assessment's packet), attributes namespaced wmi.*",
    "verdict": "wmi.recommended_verdict, typed simulation (establishes hypothesis)",
    "opportunity_score": "wmi.opportunity_score, typed simulation (establishes hypothesis)",
    "adversarial_cases.<name>": "wmi.case.<name>, typed adversarial_review (establishes objection)",
    "adversarial_cases.capping_cases": "wmi.capping_case_count + wmi.capping_case.<i>, adversarial_review",
    "structured_reasons": "wmi.reason_count + wmi.reason.<i>, untyped",
    "requires_human_approval": "wmi.requires_human_approval, deterministic_computation, confidence 1.0",
    "evidence_state.confidence": "observation confidence when present",
}
CONTEXT_FIELD_MAPPING = {
    "subject": "context:<packet_id>; domain 'perception'; tags context-packet, organ:daleobanks, source:<source>, "
               "risk:<band> and topic:<topic> when a topic is present",
    "source|actor|topic|human_cost|system_failure|evidence_needed|risk|recommended_action":
        "same-named attribute, untyped (organ keyword synthesis establishes nothing); omitted when null",
    "confidence": "packet_confidence, untyped (DALEOBANKS's text-cleanliness score, not belief in the claims)",
    "claims": "claim_count (deterministic_computation) + claim.<i> (untyped)",
    "stakes": "stake_count (deterministic_computation) + stake.<i> (untyped, e.g. 'level:high')",
    "incentives": "incentive_count (deterministic_computation) + incentive.<i> (untyped), when present",
    "provenance.evidence_refs": "evidence_ref_count (deterministic_computation) and the envelope's evidence_refs",
    "raw_ref": "the envelope's evidence_refs (a pointer to DALEOBANKS's raw vault)",
    "observation confidence": f"min({CONFIDENCE}, packet confidence) for untyped attributes; 1.0 for counts",
}
VENTURE_PLAN_FIELD_MAPPING = {
    "subject": "opportunity:<packet_id> (the assessment's packet), attributes namespaced wmi.*",
    "validation_plan": "wmi.validation_step_count (deterministic_computation) + wmi.validation_step.<i> (untyped) + "
                       "wmi.validation_step_origin.<i> and wmi.non_template_step_count (deterministic_computation: "
                       "comparison with WMI's two fixed steps)",
    "recommended_next_action": "wmi.recommended_next_action (untyped) + wmi.next_action_origin "
                               "(deterministic_computation: first_validation_step | empty_plan_fallback | unmatched)",
    "monetization_paths": "wmi.monetization_path_count (deterministic_computation) + wmi.monetization_path.<i> (untyped)",
    "evidence_state.confidence": "observation confidence for untyped attributes when present",
}
INFORMATION_LOST = (
    "array semantics (flattened to indexed scalar attributes)",
    "schema_version (kept on the envelope payload, not as an observation)",
    "everything the wire->canonical adapters already drop (see adapters/*.py INFORMATION_LOST)",
    "null-valued ContextPacket fields: absence is not observed as a belief",
)
INFORMATION_ADDED = (
    "subject key opportunity:<packet_id>",
    f"confidence constant {CONFIDENCE} when the contract carries none",
    "content digest of the canonical object as an evidence reference and in the signal identity",
    "epistemic method typing per attribute (declared above)",
    "subject key context:<packet_id>, domain 'perception' and the ContextPacket tags (declared above)",
    "the DALEOBANKS spiffe id as a ContextPacket envelope's source (the contract has no author; DALEOBANKS is the "
    "only producer the adapter admits, and trust stays untrusted without a verified transport)",
    "WMI step origins and next-action origin (deterministic comparison with WMI's fixed steps)",
)
ASSUMPTIONS = (
    "a verified transport result bound to the raw body it verified is the only basis for attributed trust",
    "WMI scores are simulations over constant market inputs, not measurements",
    "on every route, attributed trust covers only what the verified body itself said: a field a resolver supplied, "
    "or one altered after verification, is observed untrusted (the envelope keeps the transport's trust); a gap must "
    "be the verified body's own adaptation; only references the body backs travel as evidence on the envelope",
    "a field a resolver supplied to a Resolved object is observed under the resolver's identity "
    "(resolution_signals), never under the producer's; a plain dict copy loses that attribution and the field is "
    "then observed untrusted under the producer's source",
    "WMI plan fields are recommendations and echoes, not outcomes: they never feed AsymmetryRetention",
)


def _validated(obj: Mapping[str, Any], contract: str) -> None:
    if not isinstance(obj, Mapping):
        raise ContractError(f"{contract} must be an object")
    try:
        validate_contract(dict(obj), contract)
    except ValueError as exc:   # one failure type for callers; the contract message is kept
        raise ContractError(str(exc)) from exc


def _trust(transport: Mapping[str, Any] | None, body: bytes | None, *, organ: str, canonical_id: str, kind: str) -> str:
    """``attributed`` only for a verify_headers result bound to the body it verified; else ``untrusted``."""
    if transport is None:
        if body is not None:
            raise ContractError("a body without its verified transport result proves nothing; pass both or neither")
        return "untrusted"
    if transport.get("signed") != "true" or not transport.get("body_digest"):
        raise ContractError("transport must be the verify_headers result for this body")
    if transport.get("identity") != organ:
        raise ContractError(f"transport identity {transport.get('identity')!r} is not the producing organ {organ!r}")
    if not isinstance(body, (bytes, bytearray)):
        raise ContractError("attributed trust needs the raw body bytes that verify_headers verified")
    if hashlib.sha256(bytes(body)).hexdigest() != transport["body_digest"]:
        raise ContractError("the body does not match the verified transport digest")
    try:
        wire = strict_json(bytes(body))   # duplicate keys and NaN are refused: no parser differential
        if kind == "venture-assessment":
            adapted_id = _wva.adapt(wire, transport_identity=organ)["assessment_id"]
        elif kind == "venture-plan":
            adapted_id = _wvs.adapt(wire, transport_identity=organ).proposed["assessment_id"]
        elif kind == "context-packet":
            adapted_id = _dcp.adapt(wire, transport_identity=organ).partial.get("packet_id")
        else:
            adapted_id = _dop.adapt(wire, transport_identity=organ).partial.get("packet_id")
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        raise ContractError(f"the verified body does not adapt: {exc}") from exc
    if adapted_id != canonical_id:
        raise ContractError("the canonical object was not adapted from the verified body")
    return "attributed"


def _flatten(prefix: str, items: list, method_count: str = "deterministic_computation",
             confidence: float = CONFIDENCE) -> list[dict[str, Any]]:
    out = [{"attribute": f"{prefix}_count", "value": len(items), "confidence": 1.0, "method": method_count}]
    out += [{"attribute": f"{prefix}.{i}", "value": v, "confidence": confidence} for i, v in enumerate(items)
            if isinstance(v, (str, int, float, bool)) or v is None]
    return out


_TRUST_KIND = {"venture-assessment": "venture-assessment", "venture-plan": "venture-plan",
               "context-packet": "context-packet", "context-gap": "context-packet"}


def _envelope(kind: str, obj: Mapping[str, Any], *, ident: str, source: str, observed_at: str, subject: str,
              attributes: list[dict[str, Any]], extra_refs: list[str], organ: str,
              transport: Mapping[str, Any] | None, body: bytes | None = None, domain: str = "venture",
              extra_tags: tuple[str, ...] = ()) -> SignalEnvelope:
    content = digest({"kind": f"egregore-organ-{kind}", "object": dict(obj)})
    observations = [{"subject": subject, **a} for a in attributes]
    return SignalEnvelope.build(
        source=source, source_event_id=f"{kind}:{ident}:{content[7:23]}", observed_at=observed_at,
        payload={"observations": observations, "domain": domain, "tags": [kind, f"organ:{organ}", *extra_tags],
                 "schema_version": obj.get("schema_version")},
        evidence_refs=tuple(list(extra_refs) + [content]),
        trust_level=_trust(transport, body, organ=organ, canonical_id=ident,
                           kind=_TRUST_KIND.get(kind, "opportunity-packet")))


def _body_says(kind: str, body: bytes | None, organ: str,
               evidence_state: Mapping[str, Any] | None = None) -> dict[str, Any] | None:
    """The canonical fields the verified body itself adapts to; None without a body (trust is then untrusted).

    An assessment's ``evidence_state`` is the kernel's, passed to the adapter by the caller, never said by the body:
    it is handed through unchanged so that it is not mistaken for a change."""
    if body is None:
        return None
    try:
        wire = strict_json(bytes(body))
        if kind == "venture-assessment":
            return dict(_wva.adapt(wire, transport_identity=organ,
                                   evidence_state=dict(evidence_state) if evidence_state is not None else None))
        return dict(_dop.adapt(wire, transport_identity=organ).partial)
    except (ValueError, TypeError, KeyError, AttributeError):
        return None   # _trust refuses this body with the precise reason


def _unbacked(fielded: list[tuple[tuple[str, ...], dict[str, Any]]], obj: Mapping[str, Any],
              said: Mapping[str, Any] | None, *, envelope: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    """Attributed trust covers only what the verified body said.

    An attribute drawn from a field that differs from the body's own adaptation (resolved later, or changed after
    verification) is recorded untrusted, whatever the envelope's trust. ``envelope`` names the fields that set every
    observation's subject, source or time: when one of them differs, every attribute is untrusted, because none of
    them is then what the body said about what it said it about."""
    if said is None:
        return [a for _, a in fielded]
    changed = {name for name in set(obj) | set(said) if obj.get(name) != said.get(name)}
    if changed.intersection(envelope):
        return [{**a, "trust_level": "untrusted"} for _, a in fielded]
    return [{**a, "trust_level": "untrusted"} if changed.intersection(sources) else a for sources, a in fielded]


def _resolver_fields(obj: Any) -> dict[str, str]:
    """{canonical field: resolving identity} for a :class:`adapters.contract_validation.Resolved` object."""
    return dict(getattr(obj, "resolutions", {}) or {})


def _without_resolved(fielded: list[tuple[tuple[str, ...], dict[str, Any]]], resolved: Mapping[str, str]):
    """A field a resolver supplied is never observed under the producer's source (see :func:`resolution_signals`)."""
    return [(sources, a) for sources, a in fielded if not set(sources) & set(resolved)]


def _refs(claimed: list[str], backed: list[str] | None, field: str):
    """Envelope evidence references and observations for the rest. With a verified body, only references the body
    backs go on the envelope (and so on every observation); any other reference is kept as its own untrusted
    observation, never as evidence for attributed ones."""
    if backed is None:
        return list(claimed), []
    extra = [r for r in claimed if r not in backed]
    return list(backed), [((field,), {"attribute": f"unbacked_evidence_ref.{i}", "value": r, "confidence": CONFIDENCE,
                                      "trust_level": "untrusted"}) for i, r in enumerate(extra)]


def packet_signal(packet: Mapping[str, Any], *, transport: Mapping[str, Any] | None = None,
                  body: bytes | None = None) -> SignalEnvelope:
    """A schema-valid canonical OpportunityPacket as experience. Partial translations are refused."""
    if isinstance(packet, AdaptationResult):
        raise ContractError("an unresolved translation is not a packet; use unresolved_signal")
    _validated(packet, "opportunity-packet")
    fielded: list[tuple[tuple[str, ...], dict[str, Any]]] = []
    for name in ("observed_failure", "pain_owner", "budget_owner", "payer", "governing_bottleneck",
                 "cheapest_decisive_test", "smallest_intervention", "possible_business_form", "missing_proof",
                 "existing_workaround", "mandate_capable_actor", "wedge_to_control_path", "capital_requirement_usd"):
        if name in packet:
            fielded.append(((name,), {"attribute": name, "value": packet[name], "confidence": CONFIDENCE}))
    fielded += [(("affected_actors",), a) for a in _flatten("affected_actor", list(packet.get("affected_actors", [])))]
    fielded += [(("key_risks",), a) for a in _flatten("key_risk", list(packet.get("key_risks", [])))]
    fielded.append((("evidence_refs",), {"attribute": "evidence_ref_count",
                                         "value": len(packet.get("evidence_refs", [])),
                                         "confidence": 1.0, "method": "deterministic_computation"}))
    said = _body_says("opportunity-packet", body, "daleobanks")
    refs, extra = _refs(list(packet.get("evidence_refs", [])),
                        None if said is None else list(said.get("evidence_refs", [])), "evidence_refs")
    fielded = _without_resolved(fielded + extra, _resolver_fields(packet))
    attrs = _unbacked(fielded, packet, said, envelope=("packet_id", "created_by", "created_at", "schema_version"))
    return _envelope("opportunity-packet", packet, ident=packet["packet_id"], source=packet["created_by"],
                     observed_at=packet["created_at"], subject=f"opportunity:{packet['packet_id']}", attributes=attrs,
                     extra_refs=refs, organ="daleobanks", transport=transport, body=body)


def assessment_signal(assessment: Mapping[str, Any], *, transport: Mapping[str, Any] | None = None,
                  body: bytes | None = None) -> SignalEnvelope:
    """A schema-valid canonical VentureAssessment as experience, typed as the hypothesis it is."""
    _validated(assessment, "venture-assessment")
    conf = float((assessment.get("evidence_state") or {}).get("confidence", CONFIDENCE))
    fielded: list[tuple[tuple[str, ...], dict[str, Any]]] = [
        (("verdict",), {"attribute": "wmi.recommended_verdict", "value": assessment["verdict"],
                                 "confidence": conf, "method": "simulation"})]
    if "opportunity_score" in assessment:
        fielded.append((("opportunity_score",), {"attribute": "wmi.opportunity_score",
                                                          "value": assessment["opportunity_score"],
                                                          "confidence": conf, "method": "simulation"}))
    cases = dict(assessment.get("adversarial_cases", {}))
    capping = list(cases.pop("capping_cases", []))
    for name, argument in sorted(cases.items()):
        fielded.append((("adversarial_cases",), {"attribute": f"wmi.case.{name}", "value": argument,
                                                          "confidence": conf, "method": "adversarial_review"}))
    fielded += [(("adversarial_cases",), {**a, "method": "adversarial_review"})
                for a in _flatten("wmi.capping_case", capping)]
    fielded += [(("structured_reasons",), a) for a in _flatten("wmi.reason",
                                                                list(assessment.get("structured_reasons", [])))]
    fielded.append((("requires_human_approval",), {"attribute": "wmi.requires_human_approval",
                                                   "value": bool(assessment["requires_human_approval"]),
                                                   "confidence": 1.0, "method": "deterministic_computation"}))
    said = _body_says("venture-assessment", body, "wealthmachine", assessment.get("evidence_state"))
    attrs = _unbacked(fielded, assessment, said,
                      envelope=("assessment_id", "packet_id", "assessed_by", "assessed_at", "schema_version"))
    refs = list((assessment.get("evidence_state") or {}).get("evidence_refs", []))
    return _envelope("venture-assessment", assessment, ident=assessment["assessment_id"], source=assessment["assessed_by"],
                     observed_at=assessment["assessed_at"], subject=f"opportunity:{assessment['packet_id']}",
                     attributes=attrs, extra_refs=refs, organ="wealthmachine", transport=transport, body=body)


def unresolved_signal(result: AdaptationResult, *, transport: Mapping[str, Any] | None = None,
                  body: bytes | None = None) -> SignalEnvelope:
    """A translation that could not complete is itself knowledge: which underwriting facts are missing."""
    if not isinstance(result, AdaptationResult) or result.resolved:
        raise ContractError("unresolved_signal takes an unresolved AdaptationResult")
    partial = result.partial
    if not partial.get("packet_id") or not partial.get("created_at") or not partial.get("created_by"):
        raise ContractError("the partial translation lacks identity or observation time")
    if body is not None:
        # A gap is what the verified body could not say: the gap, the partial and the producer must be the body's
        # own adaptation, never the caller's object (a forged or stale gap would otherwise be attributed).
        try:
            own = _dop.adapt(strict_json(bytes(body)), transport_identity="daleobanks")
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            raise ContractError(f"the verified body does not adapt: {exc}") from exc
        if sorted(own.unresolved) != sorted(result.unresolved) or dict(own.partial) != dict(partial):
            raise ContractError("the gap was not adapted from the verified body")
    attrs = [{"attribute": f"unresolved.{f}", "value": True, "confidence": 1.0, "method": "deterministic_computation"}
             for f in sorted(result.unresolved)]
    attrs.append({"attribute": "unresolved_count", "value": len(result.unresolved), "confidence": 1.0,
                  "method": "deterministic_computation"})
    return _envelope("opportunity-gap", {"partial": partial, "unresolved": sorted(result.unresolved)},
                     ident=partial["packet_id"], source=partial["created_by"], observed_at=partial["created_at"],
                     subject=f"opportunity:{partial['packet_id']}", attributes=attrs,
                     extra_refs=list(partial.get("evidence_refs", [])), organ="daleobanks", transport=transport, body=body)


# ------------------------------------------------------------------ DALEOBANKS perception (ContextPacket)

def _validated_context(packet: Mapping[str, Any]) -> None:
    if not isinstance(packet, Mapping):
        raise ContractError("context-packet must be an object")
    try:
        _dcp.validate_canonical(dict(packet))
    except ValueError as exc:   # AdapterError is a ValueError; one failure type for callers
        raise ContractError(str(exc)) from exc


def _context_body(body: bytes | None) -> Any:
    """The verified body's own ContextAdaptation; None when there is no body (trust is then untrusted anyway)."""
    if body is None:
        return None
    try:
        return _dcp.adapt(strict_json(bytes(body)), transport_identity=_dcp.PRODUCER)
    except (ValueError, TypeError, KeyError, AttributeError):
        return None   # _trust refuses this body with the precise reason


def context_packet_signal(packet: Mapping[str, Any], *, transport: Mapping[str, Any] | None = None,
                          body: bytes | None = None) -> SignalEnvelope:
    """A kernel-valid canonical ContextPacket as experience. Unresolved translations are refused."""
    if isinstance(packet, _dcp.ContextAdaptation):
        raise ContractError("an unresolved translation is not a packet; resolve it or use context_gap_signal")
    _validated_context(packet)
    own = _context_body(body)
    said = None if own is None else own.partial
    # The body's own confidence bounds every attributed observation's: a changed packet confidence is observed
    # untrusted and never raises the others.
    conf = min(CONFIDENCE, float(packet["confidence"]),
               float(said["confidence"]) if said is not None and said.get("confidence") is not None else 1.0)
    fielded: list[tuple[tuple[str, ...], dict[str, Any]]] = []
    for name in ("source", "actor", "topic", "human_cost", "system_failure", "evidence_needed", "risk",
                 "recommended_action"):
        if packet.get(name) is not None:
            fielded.append(((name,), {"attribute": name, "value": packet[name], "confidence": conf}))
    fielded.append((("confidence",), {"attribute": "packet_confidence", "value": packet["confidence"],
                                      "confidence": conf}))
    for name, prefix in (("claims", "claim"), ("stakes", "stake"), ("incentives", "incentive")):
        if name in packet:
            fielded += [((name,), a) for a in _flatten(prefix, list(packet[name]), confidence=conf)]
    claimed = list(packet["provenance"]["evidence_refs"])
    fielded.append((("provenance",), {"attribute": "evidence_ref_count", "value": len(claimed), "confidence": 1.0,
                                      "method": "deterministic_computation"}))
    # raw_ref is the audit pointer into DALEOBANKS's vault: observed as its own field, and on the envelope only
    # when the body itself said it.
    fielded.append((("raw_ref",), {"attribute": "raw_ref", "value": packet["raw_ref"], "confidence": conf}))
    backed = None if own is None else list(own.evidence_refs) + ([said["raw_ref"]] if said.get("raw_ref") else [])
    refs, extra = _refs(claimed + [packet["raw_ref"]], backed, "provenance")
    fielded = _without_resolved(fielded + extra, _resolver_fields(packet))
    attrs = _unbacked(fielded, packet, said, envelope=("packet_id", "created_at"))
    tags = [f"source:{packet['source']}", f"risk:{packet['risk']}"]
    if packet.get("topic"):
        tags.append(f"topic:{packet['topic']}")
    return _envelope("context-packet", packet, ident=packet["packet_id"],
                     source=_dcp.SPIFFE_BY_TRANSPORT_IDENTITY[_dcp.PRODUCER], observed_at=packet["created_at"],
                     subject=f"context:{packet['packet_id']}", attributes=attrs,
                     extra_refs=refs, organ=_dcp.PRODUCER, transport=transport, body=body,
                     domain="perception", extra_tags=tuple(tags))


def context_gap_signal(result: Any, *, transport: Mapping[str, Any] | None = None,
                       body: bytes | None = None) -> SignalEnvelope:
    """A ContextPacket translation that could not complete is itself knowledge: which facts are missing."""
    if not isinstance(result, _dcp.ContextAdaptation) or result.resolved:
        raise ContractError("context_gap_signal takes an unresolved ContextAdaptation")
    partial = result.partial
    if not partial.get("packet_id") or not partial.get("created_at"):
        raise ContractError("the partial translation lacks identity or observation time")
    if result.producer != _dcp.SPIFFE_BY_TRANSPORT_IDENTITY[_dcp.PRODUCER]:
        raise ContractError("a ContextPacket gap is DALEOBANKS's; another producer is refused")
    if body is not None:
        own = _context_body(body)
        if own is None:
            raise ContractError("the verified body does not adapt")
        if (sorted(own.unresolved) != sorted(result.unresolved) or dict(own.partial) != dict(partial)
                or list(own.evidence_refs) != list(result.evidence_refs)):
            raise ContractError("the gap was not adapted from the verified body")
    attrs = [{"attribute": f"unresolved.{f}", "value": True, "confidence": 1.0, "method": "deterministic_computation"}
             for f in sorted(result.unresolved)]
    attrs.append({"attribute": "unresolved_count", "value": len(result.unresolved), "confidence": 1.0,
                  "method": "deterministic_computation"})
    refs = list(result.evidence_refs) + ([partial["raw_ref"]] if partial.get("raw_ref") else [])
    return _envelope("context-gap", {"partial": partial, "unresolved": sorted(result.unresolved)},
                     ident=partial["packet_id"], source=result.producer, observed_at=partial["created_at"],
                     subject=f"context:{partial['packet_id']}", attributes=attrs, extra_refs=refs,
                     organ=_dcp.PRODUCER, transport=transport, body=body, domain="perception",
                     extra_tags=(f"source:{partial['source']}",))


# ------------------------------------------------------------------ WMI plan fields (PROPOSED venture-assessment 1.2)

_PLAN_ENVELOPE = ("assessment_id", "packet_id", "assessed_by", "assessed_at")

def venture_plan_signal(assessment: Any, *, transport: Mapping[str, Any] | None = None,
                        body: bytes | None = None) -> SignalEnvelope:
    """WMI's validation plan, next action and monetization paths as experience on the opportunity's subject.

    Input is the proposed 1.2 object (``adapt(...).proposed``). The 1.1 core travels through ``assessment_signal``.
    """
    if isinstance(assessment, _wvs.VentureAdaptation):
        assessment = assessment.proposed
    if not isinstance(assessment, Mapping):
        raise ContractError("venture-assessment 1.2 must be an object")
    try:
        _wvs.validate_proposed(dict(assessment))
    except ValueError as exc:
        raise ContractError(str(exc)) from exc
    if not any(name in assessment for name in _wvs.PLAN_FIELDS):
        raise ContractError("the assessment carries no plan field; its core travels through assessment_signal")
    conf = float((assessment.get("evidence_state") or {}).get("confidence", CONFIDENCE))
    fielded: list[tuple[tuple[str, ...], dict[str, Any]]] = []
    if "validation_plan" in assessment:
        plan = list(assessment["validation_plan"])
        fielded += [(("validation_plan",), a) for a in _flatten("wmi.validation_step", plan, confidence=conf)]
        origins = [_wvs.step_origin(step) for step in plan]
        fielded += [(("validation_plan",), {"attribute": f"wmi.validation_step_origin.{i}", "value": o,
                                            "confidence": 1.0, "method": "deterministic_computation"})
                    for i, o in enumerate(origins)]
        fielded.append((("validation_plan",), {"attribute": "wmi.non_template_step_count",
                                               "value": sum(1 for o in origins if o != "engine_template"),
                                               "confidence": 1.0, "method": "deterministic_computation"}))
    if "recommended_next_action" in assessment:
        fielded.append((("recommended_next_action",), {"attribute": "wmi.recommended_next_action",
                                                       "value": assessment["recommended_next_action"],
                                                       "confidence": conf}))
        # The origin compares the next action with the plan's steps: it reads both fields.
        fielded.append((("recommended_next_action", "validation_plan"), {"attribute": "wmi.next_action_origin",
                                                       "value": _wvs.next_action_origin(dict(assessment)),
                                                       "confidence": 1.0, "method": "deterministic_computation"}))
    if "monetization_paths" in assessment:
        fielded += [(("monetization_paths",), a)
                    for a in _flatten("wmi.monetization_path", list(assessment["monetization_paths"]), confidence=conf)]
    said = None
    if body is not None:
        # Attributed trust covers only what the verified body itself said (the same rule on every route).
        try:
            said = _wvs.adapt(strict_json(bytes(body)), transport_identity="wealthmachine").proposed
        except (ValueError, TypeError, KeyError, AttributeError):
            said = None   # _trust refuses this body with the precise reason
    attrs = _unbacked(fielded, {k: v for k, v in assessment.items() if k in _wvs.PLAN_FIELDS or k in _PLAN_ENVELOPE},
                      None if said is None else {k: v for k, v in said.items()
                                                 if k in _wvs.PLAN_FIELDS or k in _PLAN_ENVELOPE},
                      envelope=_PLAN_ENVELOPE)
    refs = list((assessment.get("evidence_state") or {}).get("evidence_refs", []))
    return _envelope("venture-plan", assessment, ident=assessment["assessment_id"], source=assessment["assessed_by"],
                     observed_at=assessment["assessed_at"], subject=f"opportunity:{assessment['packet_id']}",
                     attributes=attrs, extra_refs=refs, organ="wealthmachine", transport=transport,
                     body=body)


# ------------------------------------------------------------------ resolver answers under the resolver's identity

def resolution_signals(packet: Mapping[str, Any], *, observed_at: str | None = None) -> list[SignalEnvelope]:
    """The fields a resolver supplied to a :class:`adapters.contract_validation.Resolved` packet, one untrusted
    envelope per resolving identity, under that identity as the source. The producer's envelope never carries them,
    so two resolvers' different answers are retained as a contradiction instead of one refreshing the other."""
    resolved = _resolver_fields(packet)
    if not resolved:
        return []
    context = "provenance" in packet and "raw_ref" in packet
    subject = f"context:{packet['packet_id']}" if context else f"opportunity:{packet['packet_id']}"
    at = observed_at or packet["created_at"]
    out = []
    for resolver in sorted(set(resolved.values())):
        fields = sorted(f for f, who in resolved.items() if who == resolver)
        attrs = []
        for name in fields:
            value = packet.get(name)
            if isinstance(value, list):
                attrs += _flatten(f"resolved.{name}", value)
            elif isinstance(value, dict):
                attrs += [{"attribute": f"resolved.{name}.{k}", "value": v, "confidence": CONFIDENCE}
                          for k, v in sorted(value.items()) if isinstance(v, (str, int, float, bool)) or v is None]
            else:
                attrs.append({"attribute": f"resolved.{name}", "value": value, "confidence": CONFIDENCE})
        content = digest({"kind": "egregore-organ-resolution", "packet_id": packet["packet_id"], "resolver": resolver,
                          "fields": {f: packet.get(f) for f in fields}})
        out.append(SignalEnvelope.build(
            source=resolver, source_event_id=f"resolution:{packet['packet_id']}:{content[7:23]}", observed_at=at,
            payload={"observations": [{"subject": subject, **a} for a in attrs],
                     "domain": "perception" if context else "venture", "tags": ["resolution"]},
            evidence_refs=(content,), trust_level="untrusted"))
    return out
