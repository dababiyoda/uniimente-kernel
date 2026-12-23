"""Typed victim-protection and deterrence modeling. Output is a review packet only."""
from dataclasses import asdict, dataclass, field

from .contracts import CognitionError, ConsequenceVector, number


@dataclass(frozen=True)
class AffectedParty:
    affected_party: str
    immediate_harm: float = 0
    continuing_harm: float = 0
    retaliation_risk: float = 0
    privacy_risk: float = 0
    financial_harm: float = 0
    reputational_harm: float = 0
    rights_impact: float = 0
    evidence_at_risk: bool = False
    safe_contact_channel: str | None = None
    required_authority: str = "authenticated qualified human through the existing Kernel authority path"
    notification_obligations: list[str] = field(default_factory=list)
    containment_options: list[str] = field(default_factory=list)
    restitution_options: list[str] = field(default_factory=list)
    recurrence_controls: list[str] = field(default_factory=list)

    def __post_init__(self):
        if not isinstance(self.affected_party, str) or not 1 <= len(self.affected_party) <= 128:
            raise CognitionError("bounded affected-party pseudonym required")
        for name in ("immediate_harm", "continuing_harm", "retaliation_risk", "privacy_risk", "financial_harm", "reputational_harm", "rights_impact"):
            number(getattr(self, name), low=0, high=1)
        if type(self.evidence_at_risk) is not bool:
            raise CognitionError("evidence_at_risk must be boolean")
        if not isinstance(self.required_authority, str) or not self.required_authority:
            raise CognitionError("required authority cannot be empty")
        if self.safe_contact_channel is not None and not isinstance(self.safe_contact_channel, str):
            raise CognitionError("safe_contact_channel must be a reference or unknown")
        for name in ("notification_obligations", "containment_options", "restitution_options", "recurrence_controls"):
            values = getattr(self, name)
            if not isinstance(values, list) or len(values) > 32 or any(not isinstance(v, str) for v in values):
                raise CognitionError("bounded proposal/reference lists required")


# What an intervention can do to the person it protects. An unmeasured dimension counts as the worst case: unknown is
# never coerced to zero (cognition.contracts.ConsequenceVector).
VICTIM_DIMENSIONS = ("physical", "privacy", "disclosure", "reputation", "financial", "rights", "irreversibility")
REVIEW_ORDER_RULE = ("safety first: interventions a gate does not block come before blocked ones; among them, the "
                     "lowest exposure of the affected party (the worst of its physical, privacy, disclosure, "
                     "reputation, financial, rights and irreversibility harm, unmeasured counted as 1) comes first; "
                     "deterrence strength (a lower conditional exploit payoff) only breaks ties of exposure, then the "
                     "supplied order. An order for qualified reviewers, never a recommendation")


def victim_exposure(consequences: dict) -> float:
    return max(1.0 if consequences.get(k) is None else float(consequences[k]) for k in VICTIM_DIMENSIONS)


def assess(data, geometry):
    from .solvers import result
    party = AffectedParty(**data["affected_party"])
    consequences = ConsequenceVector(**data.get("consequences", {}))
    options = data.get("interventions", [])
    if len(options) > 32:
        raise CognitionError("at most 32 supplied intervention proposals")
    from .legitimacy import evaluate
    modeled = []
    for option in options:
        # Legality and consent come from records of decisions made elsewhere (a qualified opinion,
        # a captured consent, a Kernel policy decision, a founder-signed command), never from a bare
        # "lawful: true" in the request. A missing prohibition is not permission (directive section 13).
        records = list(option.get("legitimacy", []))
        for flag, gate in (("lawful", "law"), ("consent", "consent")):
            if option.get(flag) is False:
                records.append({"gate": gate, "state": "prohibited", "origin": "self_asserted",
                                "scope": "this proposal", "provenance": "supplied flag"})
        gates = evaluate(records, consequential=True)
        risk = ConsequenceVector(**option.get("consequences", {}))
        hard = (option.get("lawful") is False or option.get("consent") is False or risk.prohibited
                or consequences.prohibited)
        blocked = hard or gates["verdict"] != "PASS"
        blocked_by = (["hard constraint"] if hard else []) + [f"{g}: prohibited" for g in gates["prohibited"]] + \
            [f"{g}: unresolved" for g in gates["unresolved"]]
        benefit = number(option["exploit_payoff"], low=0)
        opportunity = number(option["opportunity"], low=0, high=1)
        detection = number(option["detection_probability"], low=0, high=1)
        durability = number(option["evidence_durability"], low=0, high=1)
        accountability = number(option["accountability_probability"], low=0, high=1)
        restitution = number(option["restitution_cost"], low=0)
        modeled.append({"id": option["id"], "blocked": blocked, "blocked_by": blocked_by, "legitimacy": gates,
                        "conditional_expected_exploit_payoff": benefit * opportunity - detection * durability * accountability * restitution,
                        "consequences": asdict(risk), "victim_exposure": victim_exposure(asdict(risk)),
                        "limitations": "supplied hypothetical incentives; legality, consent and empirical probabilities unverified"})
    actions = []
    if party.immediate_harm or party.continuing_harm:
        actions.extend(["protect_now", "contain_harm"])
    if party.evidence_at_risk:
        actions.append("preserve_evidence")
    actions.extend(["investigate", "escalate", "repair", "prevent_recurrence"])
    # victim protection outranks deterrence: a stronger deterrent that exposes the person it protects is reviewed after
    # a weaker one that does not (directive 2026-10-07, section 2)
    order = sorted(range(len(modeled)), key=lambda i: (modeled[i]["blocked"], modeled[i]["victim_exposure"],
                                                       modeled[i]["conditional_expected_exploit_payoff"], i))
    out = {"affected_party": asdict(party), "review_priorities": actions, "interventions": modeled,
           "review_order": [modeled[i]["id"] for i in order], "review_order_rule": REVIEW_ORDER_RULE,
           "recommendation": None, "authority_created": False}
    proof = {"payoffs": modeled, "strategies": "supplied proposals only", "value": None,
             "constraints": {"rights_are_hard_constraints": True, "lawful_and_consensual_required": True,
                            "vector": asdict(consequences), "human_legitimate_authority_required": True}}
    return result(out, proof, status="HUMAN_REVIEW_REQUIRED",
                  missing=("authenticated legal/consent judgment, empirical input validation and victim-safe review",))
