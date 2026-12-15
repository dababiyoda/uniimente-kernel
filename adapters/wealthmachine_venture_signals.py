"""Contract-version adapter: wire VentureAssessment 1.1 -> PROPOSED canonical VentureAssessment 1.2
(contracts/venture-assessment-1.2.proposed.schema.json).

The 1.1 adapter (``wealthmachine_assessment``) declares ``validation_plan``, ``monetization_paths`` and
``recommended_next_action`` lost because the canonical 1.1 contract has no field for them. This adapter keeps
them under a proposed 1.2 shape (the 1.1 contract plus those three optional fields) without touching the 1.1
contract, which pinned organs share. It composes the 1.1 adapter, so wire validation, identity from transport,
the committee mapping and the asserted authority constants are exactly the 1.1 adapter's.

What WealthMachineIntelligence actually puts in the three fields (``src/services/opportunity_intake.py``,
``OpportunityIntakeService._to_assessment``; DALEOBANKS's offline mock evaluator in
``services/wealthmachine_client.py`` builds the same shape):

* ``validation_plan`` = ``[packet.smallest_validation_action, ENGINE_TEMPLATE_STEPS[0], ENGINE_TEMPLATE_STEPS[1]]``
  with empty entries removed. Two of the three steps are the same fixed text for every opportunity; the first
  is the inbound DALEOBANKS packet's own ``smallest_validation_action``.
* ``recommended_next_action`` = ``validation_plan[0]``, or ``"gather evidence"`` when the plan is empty (unreachable
  today: the two fixed steps are always present).
* ``monetization_paths`` = the inbound DALEOBANKS packet's ``monetization_paths``, echoed unchanged (DALEOBANKS's
  idea refinery writes them as ``"paid <offer>"``).

So the three fields are recommendations and echoes, not outcomes. They become experience (beliefs the loop's
relevance router, intersection detector and plan metrics read; ``egregore/organ_signals.venture_plan_signal``).
They are not retention input: ``AsymmetryRetention.retain`` takes a ledgered outcome bound to a move the goal
executed, and nothing here is one.

Source contract:  contracts/wire-venture-assessment.schema.json
Dest contracts:   contracts/venture-assessment.schema.json (the 1.1 core, unchanged)
                  contracts/venture-assessment-1.2.proposed.schema.json (PROPOSED; kernel-side validation only)
"""
from __future__ import annotations

from dataclasses import dataclass, field

from adapters import wealthmachine_assessment as _wva
from adapters.daleobanks_context_packet import validate_kernel_side

PROPOSED_CONTRACT_FILE = "venture-assessment-1.2.proposed.schema.json"
SCHEMA_VERSION = "1.2"
PLAN_FIELDS = ("validation_plan", "recommended_next_action", "monetization_paths")

# The two fixed steps WMI appends to every plan (byte-identical in DALEOBANKS's mock evaluator).
ENGINE_TEMPLATE_STEPS = (
    "Draft landing-page copy and collect waitlist interest (no payment yet)",
    "Run 3-5 buyer interviews from engaged repliers",
)
EMPTY_PLAN_FALLBACK = "gather evidence"

WIRE_FIELDS = ("id", "opportunity_packet_id", "go_no_go", "opportunity_score", "market_alignment", "expected_roi",
               "risk_level", "legal_readiness", "product_hypothesis", "pricing_hypothesis", "validation_plan",
               "monetization_paths", "recommended_next_action", "requires_human_approval", "reasons", "cases",
               "created_at", "schema_version")

FIELD_MAPPING = {
    **{k: v for k, v in _wva.FIELD_MAPPING.items() if k != "schema_version"},
    "schema_version": "'1.2', the proposed contract's own version (the wire's 1.0/1.1 stays on the 1.1 core)",
    "validation_plan": "validation_plan (pass-through, order kept; omitted when the wire omits it)",
    "recommended_next_action": "recommended_next_action (pass-through; omitted when the wire omits it)",
    "monetization_paths": "monetization_paths (pass-through, order kept; omitted when the wire omits it)",
}
# Wire key -> where it went. Every wire key is either here or in INFORMATION_LOST.
WIRE_KEY_MAPPING = {
    "id": "assessment_id", "opportunity_packet_id": "packet_id", "go_no_go": "verdict",
    "opportunity_score": "opportunity_score", "requires_human_approval": "requires_human_approval (asserted true)",
    "reasons": "structured_reasons", "cases": "adversarial_cases", "created_at": "assessed_at",
    "schema_version": "the 1.1 core's schema_version", "validation_plan": "validation_plan",
    "recommended_next_action": "recommended_next_action", "monetization_paths": "monetization_paths",
}
INFORMATION_LOST = (
    *(f for f in _wva.INFORMATION_LOST if f not in PLAN_FIELDS),
    "cases[].stance, cases[].severity and cases[].resolved, except as summarized in adversarial_cases.capping_cases "
    "(as in the 1.1 adapter)",
    "a repeated case name after its first argument (as in the 1.1 adapter)",
)
INFORMATION_ADDED = (
    "assessed_by from the verified transport identity (as in the 1.1 adapter)",
    "execution_authority = false and requires_human_approval = true, asserted (as in the 1.1 adapter)",
    "schema_version '1.2' on the proposed object",
)
ASSUMPTIONS = (
    "the three fields are recommendations for human review: they confer no authority and nothing here turns a "
    "step into a move",
    "monetization_paths and the first validation step are DALEOBANKS's, echoed by WMI; their author is the packet, "
    "not the assessment",
    "the 1.2 contract is PROPOSED: no organ boundary admits it; adopting it is a constitutional decision",
)


@dataclass
class VentureAdaptation:
    """Both forms of one wire assessment: the canonical 1.1 core and the proposed 1.2 object."""
    core: dict          # valid against venture-assessment.schema.json (what assessment_signal takes)
    proposed: dict      # valid against venture-assessment-1.2.proposed.schema.json (what venture_plan_signal takes)
    mapping: dict = field(default_factory=lambda: dict(FIELD_MAPPING))
    information_lost: tuple = INFORMATION_LOST
    information_added: tuple = INFORMATION_ADDED
    assumptions: tuple = ASSUMPTIONS


def validate_proposed(assessment: dict) -> dict:
    return validate_kernel_side(assessment, PROPOSED_CONTRACT_FILE)


def adapt(wire: dict, *, transport_identity: str, evidence_state: dict | None = None) -> VentureAdaptation:
    """Translate a wire assessment into the 1.1 core and the proposed 1.2 object. Fails closed on either side."""
    core = _wva.adapt(wire, transport_identity=transport_identity, evidence_state=evidence_state)
    proposed = {**core, "schema_version": SCHEMA_VERSION}
    for name in ("validation_plan", "monetization_paths"):
        if name in wire:
            proposed[name] = list(wire[name])
    if "recommended_next_action" in wire:
        proposed["recommended_next_action"] = wire["recommended_next_action"]
    validate_proposed(proposed)
    return VentureAdaptation(core=core, proposed=proposed)


def step_origin(step: str) -> str:
    """'engine_template' for one of WMI's two fixed steps; otherwise 'not_engine_template' (in WMI's code, the
    inbound packet's smallest_validation_action, which this adapter cannot confirm without the packet)."""
    return "engine_template" if step in ENGINE_TEMPLATE_STEPS else "not_engine_template"


def next_action_origin(assessment: dict) -> str | None:
    """How the recommended next action relates to the plan, by WMI's own rule; None when there is no action."""
    action = assessment.get("recommended_next_action")
    if action is None:
        return None
    plan = assessment.get("validation_plan") or []
    if plan and action == plan[0]:
        return "first_validation_step"
    if not plan and action == EMPTY_PLAN_FALLBACK:
        return "empty_plan_fallback"
    return "unmatched"
