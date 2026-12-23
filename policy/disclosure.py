"""Consequence disclosure: what a person must be told before an effect leaves the institution.

Founder directive of 2026-12-23: approving an action is not accepting every permanent consequence it may
have. The request must say plainly what will happen, what of it can and cannot be undone, who and what it
touches, how it can be limited or corrected, and how far and how long the approval reaches. A permanent
consequence proceeds only when the founder accepts it explicitly.

This is not a second authority. ``policy.engine.evaluate`` reads it, the one Consequence Gate enforces what
``evaluate`` returns, and approval still comes only from the existing signed founder decision. A disclosure
grants nothing. Neither can the proposer accept one: ``evaluate`` never reads an acceptance from a proposal.
"""
from __future__ import annotations

from provenance.ledger import sha256_json

#: Classes whose effects leave the institution. Each needs a disclosure; the others do not.
EXTERNAL_CLASSES = ("external_contact", "financial", "irreversible")

REVERSIBLE_INTERNAL = "reversible_internal"
BOUNDED_EXTERNAL = "bounded_recoverable_external"
PARTIALLY_IRREVERSIBLE = "partially_irreversible"
MATERIALLY_IRREVERSIBLE = "materially_irreversible"
PROHIBITED = "prohibited"
TIERS = (REVERSIBLE_INTERNAL, BOUNDED_EXTERNAL, PARTIALLY_IRREVERSIBLE, MATERIALLY_IRREVERSIBLE, PROHIBITED)

#: How far one consequence can be undone after it happens. ``partial``: it can be corrected, but something limited
#: remains (a deleted post some people already read; a refund that keeps a fee). ``irreversible``: it stands.
REVERSIBILITY = ("reversible", "partial", "irreversible")
CONTROLS = ("limits", "observed_by", "stopped_by")
AFFECTED = ("parties", "systems", "resources", "information")
FIELDS = frozenset({"action", "intended_outcome", "effects", "affected", "controls", "scope", "valid_hours"})
SCOPE = ("capability", "target", "consequence_class", "cost_usd", "executions")
MAX_VALID_HOURS = 72     # the Gate's own approval lifetime (policy.consequence_gate.APPROVAL_TTL)

UNDECLARED = {"effect": "This capability does not say which of its effects can be undone. Treat every effect as "
                        "permanent.",
              "reversibility": "irreversible", "correction": "none is known"}


def build(*, action: str, intended_outcome: str, effects: list, parties: list, systems: list, resources: list,
          information: list, controls: dict, capability: str, target: str, consequence_class: str,
          cost_usd: float, valid_hours: int = MAX_VALID_HOURS) -> dict:
    """A disclosure for one execution of one exact action. Undeclared effects are disclosed as permanent."""
    return {"action": action, "intended_outcome": intended_outcome,
            "effects": [dict(e) for e in effects] or [dict(UNDECLARED)],
            "affected": {"parties": list(parties), "systems": list(systems), "resources": list(resources),
                         "information": list(information)},
            "controls": dict(controls),
            "scope": {"capability": capability, "target": target, "consequence_class": consequence_class,
                      "cost_usd": float(cost_usd), "executions": 1},
            "valid_hours": valid_hours}


def attach(proposal, *, effects: list, parties: list, systems: list, controls: dict, resources: list | None = None,
           information: list | None = None, action: str | None = None):
    """Declare a proposal's consequences on the proposal itself. Its scope is read from the proposal, never retyped."""
    cost = float(proposal.estimated_cost_usd)
    proposal.context["consequence_disclosure"] = build(
        action=action or f"{proposal.action_class}: {proposal.objective}", intended_outcome=proposal.expected_outcome,
        effects=effects, parties=parties, systems=systems,
        resources=resources or [f"at most ${cost:.2f}" if cost > 0 else "none: no money moves"],
        information=information or ["the action's payload"], controls=controls,
        capability=proposal.requested_capability, target=proposal.target,
        consequence_class=proposal.consequence_class, cost_usd=cost)
    return proposal


def attach_declared(proposal, declared):
    """``declared`` is what the host that runs the capability says it causes: ``attach``'s keywords, by capability id.
    A goal or a model never writes it. A capability the host did not declare stays undeclared."""
    entry = (declared or {}).get(proposal.requested_capability)
    if entry is not None and proposal.consequence_class in EXTERNAL_CLASSES:
        return attach(proposal, **entry)
    return attach_undeclared(proposal)


def attach_undeclared(proposal):
    """For a proposal whose author cannot vouch for what it causes (a model's candidate move): an external action is
    disclosed as permanent, so it reaches a human instead of passing as harmless."""
    if proposal.consequence_class in EXTERNAL_CLASSES and "consequence_disclosure" not in proposal.context:
        attach(proposal, effects=[UNDECLARED], parties=["not declared"], systems=[proposal.target],
               controls={"limits": "one execution under a single-use grant", "observed_by": "the Gate's receipt",
                         "stopped_by": "revoking the grant before it runs"})
    return proposal


#: For exercises whose counterparty is a loopback emulator or an in-memory stub: nothing leaves this machine.
def attach_sandbox(proposal):
    return attach(proposal, effects=[{"effect": "A record is written inside a local sandbox. Nobody outside receives it.",
                                      "reversibility": "reversible", "correction": "discard the sandbox"}],
                  parties=["none: synthetic"], systems=["a local sandbox"], information=["synthetic test data"],
                  controls={"limits": "one run against the sandbox", "observed_by": "the Gate's receipt",
                            "stopped_by": "revoking the grant before it runs"})


def digest(disclosure: dict) -> str:
    """What an acceptance names: change one word of the disclosure and the acceptance no longer fits."""
    return sha256_json(disclosure)


def _text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def shape_problems(disclosure) -> list[str]:
    """What is missing or malformed. An incomplete disclosure is not a disclosure."""
    if not isinstance(disclosure, dict):
        return ["no consequence disclosure"]
    if set(disclosure) != FIELDS:
        return ["disclosure needs exactly " + ", ".join(sorted(FIELDS))]
    out = [f"disclosure {f} must be text" for f in ("action", "intended_outcome") if not _text(disclosure[f])]
    effects = disclosure["effects"]
    if not isinstance(effects, list) or not effects:
        out.append("disclosure names no foreseeable consequence")
    else:
        for i, e in enumerate(effects):
            if not isinstance(e, dict) or set(e) != {"effect", "reversibility", "correction"} \
                    or e["reversibility"] not in REVERSIBILITY or not _text(e["effect"]) or not _text(e["correction"]):
                out.append(f"consequence {i + 1} needs effect, reversibility ({'/'.join(REVERSIBILITY)}) and correction")
    affected = disclosure["affected"]
    if not isinstance(affected, dict) or set(affected) != set(AFFECTED) \
            or any(not isinstance(affected[k], list) or not affected[k] or not all(map(_text, affected[k]))
                   for k in AFFECTED):
        out.append("disclosure must name the affected " + ", ".join(AFFECTED) + " (write 'none' where none is)")
    controls = disclosure["controls"]
    if not isinstance(controls, dict) or set(controls) != set(CONTROLS) or not all(map(_text, controls.values())):
        out.append("disclosure must say what limits, observes and stops the action")
    scope = disclosure["scope"]
    if not isinstance(scope, dict) or set(scope) != set(SCOPE):
        out.append("disclosure scope needs exactly " + ", ".join(SCOPE))
    elif type(scope["executions"]) is not int or scope["executions"] != 1:
        out.append("a disclosure covers exactly one execution")
    hours = disclosure["valid_hours"]
    if type(hours) is not int or not 0 < hours <= MAX_VALID_HOURS:
        out.append(f"disclosure valid_hours must be 1 to {MAX_VALID_HOURS}")
    return out


def problems(disclosure, proposal) -> list[str]:
    """Why this disclosure does not cover this proposal. Empty when it does.

    The scope must be the proposal's own, so a disclosure written for a milder action cannot be reused."""
    out = shape_problems(disclosure)
    if out:
        return out
    actual = {"capability": proposal.requested_capability, "target": proposal.target,
              "consequence_class": proposal.consequence_class, "cost_usd": proposal.estimated_cost_usd,
              "executions": 1}
    return [f"disclosure {k} is {disclosure['scope'][k]!r}, but the action's is {v!r}"
            for k, v in actual.items() if disclosure["scope"][k] != v]


def tier(consequence_class: str, disclosure: dict | None, *, prohibited: bool = False) -> str:
    """Which of the five founder tiers an action falls in. The worst disclosed consequence decides, and an
    external action with no usable disclosure counts as materially irreversible."""
    if prohibited:
        return PROHIBITED
    external = consequence_class not in ("read_only", "internal_write")   # an unknown class is not internal
    usable = disclosure is not None and not shape_problems(disclosure)
    if external and not usable:
        return MATERIALLY_IRREVERSIBLE
    kinds = {e["reversibility"] for e in disclosure["effects"]} if usable else set()
    if consequence_class == "irreversible" or "irreversible" in kinds:
        return MATERIALLY_IRREVERSIBLE
    if "partial" in kinds:
        return PARTIALLY_IRREVERSIBLE
    return BOUNDED_EXTERNAL if external else REVERSIBLE_INTERNAL


def permanent(disclosure: dict) -> list[str]:
    """The consequences nobody can undo, in the words the founder is asked to accept."""
    return [e["effect"] for e in disclosure["effects"] if e["reversibility"] == "irreversible"]


def request_view(consequence_class: str, disclosure: dict) -> dict:
    """What an approval request shows and what an acceptance must name."""
    t = tier(consequence_class, disclosure)
    view = {**disclosure, "tier": t, "sha256": digest(disclosure),
            "reversible": [e["effect"] for e in disclosure["effects"] if e["reversibility"] == "reversible"],
            "partially_reversible": [e["effect"] for e in disclosure["effects"] if e["reversibility"] == "partial"],
            "irreversible": permanent(disclosure)}
    if t == MATERIALLY_IRREVERSIBLE:
        view["acceptance_required"] = ("Approving is not enough. To proceed, the signed decision must also accept "
                                       "these permanent consequences by naming this disclosure's sha256.")
    return view
