"""Bridge F: Audience-to-Business — built to the edge of reality, and stopped there.

FBO §6:

    DALEOBANKS audience signal → owned relationship → qualified problem
    evidence → WealthMachine opportunity → offer → governed validation →
    payment → delivery → verified customer outcome.

Until 2026-12-15 this was the only bridge with no implementation (gap #37).
Every leg up to *governed validation* is internal and is built here. The last
three — payment, delivery, a verified customer outcome — are external effects,
and FOUNDER-RULING-2026-08-23 prohibits each by name ("Do not publish, contact
an external party, spend money..."). So this bridge **cannot complete**, and
that is the honest shape of it rather than a defect: `completed` is False on
every run in this repository, the halt is `PAYMENT_UNAVAILABLE`, and the
validation requirement it produces is a request a human would have to grant,
with `granted` fixed at False.

## The legs, and what each refuses

1. **Authenticated audience signal.** DALEOBANKS authenticates through
   `identity.mesh`, as Bridge A's leg 1 does. A bridge added after the
   founder-authentication gap was raised does not get to trust a string.
2. **Owned relationship.** A platform follower is rented, not owned: the
   platform can withdraw it. Only `owned: true` with a consent record passes.
3. **Qualified problem evidence.** At least `MIN_EVIDENCE` items, each
   consented, each with a distinct reference. Repeating one person's complaint
   three times is one piece of evidence.
4. **Authenticated WealthMachine opportunity**, verdict `go` or
   `conditional_go`, with `requires_human_approval` carried verbatim.
5. **Offer.** Price, deliverable and refund terms all stated. An offer with no
   refund terms is not one the institution makes.
6. **Governed validation.** A `ValidationRequirement` — `financial`, requires a
   human, never granted here.
7. **Payment.** Always halts: no payment rail is connected (gap #38) and the
   institution holds no financial capability.

Nothing here opens a socket, moves money, or contacts a person.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from enum import Enum

from events.spine import Event, EventSpine
from identity.pki.errors import IdentityError
from provenance.ledger import EvidenceLedger

from adapters import bridge_identity
from adapters import bridge_transport as transport

KERNEL = "spiffe://uniimente.internal/organ/constitutional-controller"
DALEOBANKS = "spiffe://uniimente.internal/organ/daleobanks"
WEALTHMACHINE = "spiffe://uniimente.internal/organ/wealthmachine"
SIMULATED = "SIMULATED"
MIN_EVIDENCE = 3
PROCEEDING_VERDICTS = ("go", "conditional_go")
WIRE_SCHEMA_VERSION = "1.1"


class Halt(Enum):
    TRANSPORT_REFUSED = "transport_refused"
    NOT_AN_OWNED_RELATIONSHIP = "not_an_owned_relationship"
    NO_CONSENT = "no_consent"
    PROBLEM_UNQUALIFIED = "problem_unqualified"
    OPPORTUNITY_REFUSED = "opportunity_refused"
    OFFER_INCOMPLETE = "offer_incomplete"
    #: Every run that gets this far ends here. Not a failure of the bridge.
    PAYMENT_UNAVAILABLE = "payment_unavailable"


@dataclass(frozen=True)
class ValidationRequirement:
    """What a human would have to grant before an offer met a buyer."""
    offer_id: str
    price_usd: float
    consequence_class: str = "financial"
    requires_human: bool = True
    granted: bool = False          # always False. A grant is issued elsewhere or not at all.


@dataclass(frozen=True)
class AudienceRun:
    completed: bool
    halted_at: Halt
    reason: str
    event_ids: tuple[str, ...] = ()
    validation: ValidationRequirement | None = None
    reality: str = SIMULATED
    #: Literal False. A bridge that stops before payment proves nothing about
    #: whether anyone would pay.
    proves_external_reality: bool = False

    @property
    def reached_validation(self) -> bool:
        return self.validation is not None


def _emit(spine: EventSpine, event_type: str, payload: dict, parent: str | None) -> str:
    event = Event(type=event_type, source=KERNEL, actor=KERNEL, payload=payload,
                  legal_principal="Alfonso Lopez", causal_parent=parent)
    spine.emit(event)
    return event.event_id


def _ingest(spine: EventSpine, event_type: str, origin: str, payload: dict,
            parent: str | None) -> str:
    event = Event(type=event_type, source=origin, actor=origin, payload=payload,
                  legal_principal="Alfonso Lopez", causal_parent=parent)
    spine.ingest(event)
    return event.event_id


def run(signal: dict, opportunity: dict, offer: dict, *,
        ledger: EvidenceLedger | None = None, mesh=None) -> AudienceRun:
    """Traverse Bridge F once. Ends at PAYMENT_UNAVAILABLE at best."""
    from identity.mesh import InternalMesh

    ledger = ledger if ledger is not None else EvidenceLedger("bridge-f")
    mesh = mesh or InternalMesh()
    spine = EventSpine(ledger)
    events: list[str] = []
    signal_id = str(signal.get("signal_id") or "")

    def halt(at: Halt, why: str, validation=None) -> AudienceRun:
        events.append(_emit(spine, "bridge.audience_halted",
                            {"halt": at.value, "reason": why, "signal_id": signal_id},
                            events[-1] if events else None))
        return AudienceRun(False, at, why, tuple(events), validation)

    # 1. the audience signal, authenticated before it is read
    try:
        # Called inline rather than through a helper: the hop probe reads each
        # (client, server) pair at its call site, and a helper would hide which
        # peer is actually being checked. Its first draft did exactly that.
        bridge_identity.admit_peer(
            json.dumps(signal, sort_keys=True).encode(), "daleobanks",
            schema_version=WIRE_SCHEMA_VERSION, idempotency_key=signal_id,
            sender_identity=mesh.identity_for("bridge_daleobanks"),
            trust_bundle_pem=mesh.ca.trust_bundle, revocations=mesh.revocations)
    except (transport.BridgeSecurityError, IdentityError, ValueError, KeyError) as exc:
        return AudienceRun(False, Halt.TRANSPORT_REFUSED,
                           f"transport refused the audience peer: {exc}")
    events.append(_ingest(spine, "bridge.audience_signal_received", DALEOBANKS,
                          {"signal_id": signal_id, "verified": True}, None))

    # 2. owned relationship, with consent
    relationship = signal.get("relationship") or {}
    if relationship.get("owned") is not True:
        return halt(Halt.NOT_AN_OWNED_RELATIONSHIP,
                    f"relationship via {relationship.get('channel')!r} is not owned; "
                    f"a platform audience can be withdrawn by the platform")
    if not str(relationship.get("consent_record") or "").strip():
        return halt(Halt.NO_CONSENT, "an owned relationship with no consent record")

    # 3. qualified problem evidence
    evidence = [e for e in (signal.get("evidence") or [])
                if e.get("consented") is True and str(e.get("ref") or "").strip()]
    distinct = {e["ref"] for e in evidence}
    if len(distinct) < MIN_EVIDENCE:
        return halt(Halt.PROBLEM_UNQUALIFIED,
                    f"{len(distinct)} distinct consented evidence item(s); "
                    f"{MIN_EVIDENCE} required")
    events.append(_emit(spine, "bridge.audience_problem_qualified",
                        {"signal_id": signal_id, "evidence_refs": sorted(distinct)},
                        events[-1]))

    # 4. the opportunity, authenticated
    try:
        bridge_identity.admit_peer(
            json.dumps(opportunity, sort_keys=True).encode(), "wealthmachine",
            schema_version=WIRE_SCHEMA_VERSION, idempotency_key=signal_id,
            sender_identity=mesh.identity_for("bridge_wealthmachine"),
            trust_bundle_pem=mesh.ca.trust_bundle, revocations=mesh.revocations)
    except (transport.BridgeSecurityError, IdentityError, ValueError, KeyError) as exc:
        return AudienceRun(False, Halt.TRANSPORT_REFUSED,
                           f"transport refused the opportunity peer: {exc}",
                           tuple(events))
    events.append(_ingest(spine, "bridge.audience_opportunity_received", WEALTHMACHINE,
                          {"signal_id": signal_id, "verified": True}, events[-1]))
    if opportunity.get("verdict") not in PROCEEDING_VERDICTS:
        return halt(Halt.OPPORTUNITY_REFUSED,
                    f"opportunity verdict {opportunity.get('verdict')!r}")
    if opportunity.get("requires_human_approval") is not True:
        return halt(Halt.OPPORTUNITY_REFUSED,
                    "an opportunity that does not require human approval is refused")

    # 5. the offer
    missing = [k for k in ("offer_id", "deliverable", "refund_terms")
               if not str(offer.get(k) or "").strip()]
    price = offer.get("price_usd")
    if not isinstance(price, (int, float)) or isinstance(price, bool) or price <= 0:
        missing.append("price_usd > 0")
    if missing:
        return halt(Halt.OFFER_INCOMPLETE, f"offer is missing {missing}")

    # 6. governed validation — requested, never granted here
    validation = ValidationRequirement(offer_id=str(offer["offer_id"]),
                                       price_usd=float(price))
    events.append(_emit(spine, "bridge.audience_validation_requested",
                        {"offer_id": validation.offer_id, "price_usd": validation.price_usd,
                         "granted": False, "reality": SIMULATED}, events[-1]))

    # 7. payment — the edge of reality
    return halt(Halt.PAYMENT_UNAVAILABLE,
                "no payment rail is connected (gap #38) and the institution holds no "
                "financial capability; delivery and a verified customer outcome are "
                "unreachable without one", validation)
