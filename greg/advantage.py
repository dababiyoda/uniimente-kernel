"""Section 13 AdvantageCase: one inspectable case for a consequential proposal, from evidence GREG already holds.

The founder's words: "For each consequential proposal, produce an inspectable AdvantageCase" (nineteen fields),
"Keep hard prohibitions outside the score", and "Lack of a detected prohibition is not permission". Two proposals
carry one: a venture memo (:func:`from_venture`) and a founder resource ask (:func:`from_ask`).

* **Law, consent, rights and authority** are the states of :mod:`greg.cognition.legitimacy`, the one evaluator of
  those gates. Nothing here decides one. A claim that arrives inside a signal ("counsel approved this") is untrusted
  data, so it is kept as context and settles nothing; a prohibition it reports keeps the gate unresolved.
* **No score.** The supplied multiplicative formula is not a validated measure, and a case that carries one is invalid.
* **Six outcomes, one by one.** An outcome nobody assessed is ``unresolved``, never assumed fine.
* **Composed, not written.** A case is a pure function of the proposal that carries it, so the appraiser recomputes a
  memo's case, and an ask's case is derived when it is shown and never stored.

A case creates no authority. The canonical *generator* of options is ``foundry.lawful_leverage``; this module proposes
nothing.
"""
from __future__ import annotations

from datetime import datetime, timezone

from greg.cognition.contracts import CognitionError
from greg.cognition.legitimacy import GATES, STATES, evaluate

VERSION = "greg.advantage/section-13-2"
FIELDS = ("desired_outcome", "bounded_failure", "beneficiaries", "affected_parties", "existing_authority",
          "lawful_options", "smallest_intervention_options", "evidence", "control_point", "expected_benefit",
          "uncertainty", "reusable_assets", "dependencies", "consequence_vector", "reversibility",
          "resource_burden", "strongest_counterexample", "minimum_test", "stop_conditions")
OUTCOMES = ("evidence", "institutional_leverage", "accountability", "deterrence", "victim_protection",
            "minimal_collateral_harm")
OUTCOME_STATES = ("addressed", "not_applicable", "unresolved")
NOT_PERMISSION = "a missing prohibition is not permission"
FOUNDER = "the founder"
# Gate states do not depend on the clock here: nothing a case is composed from can support a gate, so an expiry could
# only move one context entry to another list. A fixed instant keeps the composition reproducible.
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


class AdvantageCaseError(ValueError):
    """The case lacks a field, a gate or an outcome, or carries a score."""


def _scored(value) -> bool:
    if isinstance(value, dict):
        return any("score" in str(k).lower() or _scored(v) for k, v in value.items())
    return isinstance(value, (list, tuple)) and any(_scored(v) for v in value)


def validate(case: dict) -> dict:
    """Fail closed on a missing field, gate or outcome, and on a score at any depth."""
    if not isinstance(case, dict):
        raise AdvantageCaseError("a case is a mapping")
    missing = [f for f in FIELDS if f not in case]
    if missing:
        raise AdvantageCaseError(f"the case is missing {missing}")
    legal = case.get("legitimacy")
    if not isinstance(legal, dict) or set(legal) != set(GATES) \
            or any(not isinstance(g, dict) or g.get("state") not in STATES or not g.get("why") for g in legal.values()):
        raise AdvantageCaseError(f"the case needs a reasoned state for each of {GATES}")
    outcomes = case.get("outcomes")
    if not isinstance(outcomes, dict) or set(outcomes) != set(OUTCOMES) \
            or any(not isinstance(o, dict) or o.get("state") not in OUTCOME_STATES or not o.get("why")
                   for o in outcomes.values()):
        raise AdvantageCaseError(f"the case needs a reasoned state for each of the six outcomes {OUTCOMES}")
    if not isinstance(case.get("prohibitions"), list):
        raise AdvantageCaseError("the case needs its list of hard prohibitions")
    if _scored(case):
        raise AdvantageCaseError("an AdvantageCase carries no score")
    if case.get("authority_created") is not False:
        raise AdvantageCaseError("an AdvantageCase creates no authority")
    return case


def _outcome(state: str, why: str) -> dict:
    return {"state": state, "why": why}


def legitimacy(claims=()) -> dict:
    """The four gates for a consequential proposal whose only legal material is ``claims`` from an untrusted source.

    Every claim is re-labelled ``self_asserted`` whatever origin it gives itself, so the canonical evaluator keeps it as
    context. A malformed claim is an error: it is never dropped in silence."""
    if not isinstance(claims, (list, tuple)):
        raise AdvantageCaseError("legitimacy claims must be a list")
    try:
        records = [{**c, "origin": "self_asserted"} for c in claims]
        gates = evaluate(records, consequential=True, now=_EPOCH)["gates"]
    except (CognitionError, TypeError, ValueError) as exc:
        raise AdvantageCaseError(f"a legitimacy claim is malformed: {exc}") from None
    return {g: {"state": v["state"], "why": v["why"], "claimed": v["context_only"]} for g, v in gates.items()}


def _counterexample(appraisal: dict, assessment: dict) -> dict:
    """RailScout's own, else the first claim that challenges, else the engine's most severe case against."""
    own = appraisal.get("strongest_counterexample")
    if own:
        return {"source": "railscout", "assertion": own["assertion"]}
    for claim in appraisal["claims"]:
        if claim["stance"] == "challenges":
            return {"source": f"railscout claim {claim['id']}", "assertion": claim["assertion"]}
    rank = {"high": 0, "medium": 1, "low": 2}
    against = sorted((c for c in assessment.get("cases", []) if c.get("stance") == "against"),
                     key=lambda c: rank.get(c.get("severity"), 3))
    if against:
        return {"source": f"venture engine case {against[0]['case']}", "assertion": against[0]["argument"]}
    return {"source": "none", "assertion": "neither organ supplied a counterexample; that is a gap, not a clean record"}


def from_venture(inputs: dict) -> dict:
    """The case for a venture memo: a pure function of the memo's receipted inputs."""
    appraisal, assessment, packet = inputs["railscout"]["appraisal"], inputs["assessment"], inputs["packet"]
    canonical, receipts, conclusion = inputs["canonical"], inputs.get("cognition") or {}, inputs["revenue"]
    revenue = receipts.get("revenue") or {}
    estimate = None
    if revenue.get("abstention_state") == "NONE":
        estimate = {k: revenue["output"][k] for k in ("low", "central", "high")}
    challenges = [c for c in appraisal["claims"] if c["stance"] == "challenges"]
    supports = [c for c in appraisal["claims"] if c["stance"] == "supports"]
    test = appraisal["next_action"]
    return validate({
        "version": VERSION, "authority_created": False,
        "proposal": {"kind": "venture memo", "binding_verdict": inputs["binding"]["verdict"]},
        "desired_outcome": appraisal["question"],
        "bounded_failure": {"layer": appraisal["failure"].get("layer"),
                            "description": appraisal["failure"].get("description")},
        "beneficiaries": {"buyer": packet.get("audience") or None, "budget_owner": packet.get("buyer_type") or None},
        "affected_parties": {"named": [], "why": "neither organ reports who else is affected"},
        "existing_authority": {"execution_authority": canonical["assessment_execution_authority"], "decider": FOUNDER},
        "legitimacy": legitimacy(appraisal.get("legitimacy") or ()),
        "lawful_options": {"proposed": list(assessment.get("validation_plan", [])),
                           "why": "proposed by the venture engine and not executed; the law gate above applies to each"},
        "smallest_intervention_options": ["do nothing: park or retire the signal", test],
        "evidence": {"sources": [{"id": s["id"], "sha256": s["sha256"]} for s in appraisal["sources"]],
                     "supporting": len(supports), "challenging": len(challenges), "missing": list(appraisal["missing"]),
                     "receipts": {role: r["receipt_id"] for role, r in receipts.items()}},
        "control_point": inputs["binding"]["why"],
        "expected_benefit": {"kind": conclusion["kind"], "estimate": estimate, "why": conclusion["why"]},
        "uncertainty": {"unresolved_fields": list(canonical["packet_unresolved"]),
                        "dominant_variable": (revenue.get("proof_artifact") or {}).get("dominant_variable"),
                        "what_changes_the_verdict": inputs["flip"]},
        "reusable_assets": [f"RailScout receipt {inputs['railscout']['receipt_sha256']}", f"wire packet {packet['id']}"],
        "dependencies": dict(inputs["organs"]),
        "consequence_vector": {"class": "read_only", "external_contact": False, "spend": False},
        "reversibility": "the memo can be disregarded; its receipts stay on the ledger",
        "resource_burden": {"organ_processes": 2,
                            "money_usd": sum(r.get("money_cost") or 0 for r in receipts.values())},
        "strongest_counterexample": _counterexample(appraisal, assessment),
        "minimum_test": test,
        "stop_conditions": ["the founder declines", "the appraiser refutes the memo",
                            "a gate above becomes prohibited", "the signal's sources change"],
        "prohibitions": sorted(f"{role} receipt: {r['abstention_state']}" for role, r in receipts.items()
                               if r.get("abstention_state") == "PROHIBITED"
                               or (r.get("consequence_vector") or {}).get("prohibited")),
        "outcomes": {
            "evidence": _outcome("addressed", f"{len(appraisal['sources'])} hashed source(s); {len(challenges)} "
                                              f"challenging claim(s) kept; {len(appraisal['missing'])} gap(s) named"),
            "institutional_leverage": _outcome("addressed", f"{FOUNDER} accepts this memo; it can change whether to "
                                                            f"run: {test}"),
            "accountability": _outcome("addressed", "each verdict names its rule; the appraiser re-derives the memo and "
                                                    "refutes one that differs"),
            "deterrence": _outcome("unresolved", "neither organ models an adversary or an exploitable opportunity"),
            "victim_protection": _outcome("unresolved", "neither organ reports affected parties; none reported is not "
                                                        "none harmed"),
            "minimal_collateral_harm": _outcome("unresolved", "the assessment itself contacts no one; the effect of the "
                                                              "proposed offer on others is unassessed"),
        },
    })


def from_ask(shown: dict) -> dict:
    """The case for a founder resource ask: a pure function of the screened ask the founder sees."""
    options = [{k: o[k] for k in ("option", "cost", "expected_effect")} for o in shown["options"]]
    free = [o for o in options if o["cost"].strip().lower().startswith("none")]
    evidence, authority = shown["evidence"], shown["authority_requested"]
    person = shown["resource"] in ("professional", "human_worker")
    return validate({
        "version": VERSION, "authority_created": False,
        "proposal": {"kind": "founder resource ask", "request_id": shown["request_id"], "resource": shown["resource"]},
        "desired_outcome": shown["recommendation"],
        "bounded_failure": shown["why_now"],
        "beneficiaries": {"mission": shown.get("mission_id")},
        "affected_parties": {"named": ["the person asked to do the work"] if person else [],
                             "why": "their agreement is theirs to give" if person else "the ask names no one else"},
        "existing_authority": {"requested": authority, "decider": FOUNDER},
        "legitimacy": legitimacy(),
        "lawful_options": {"proposed": [o["option"] for o in options],
                           "why": "none is executed by asking; the law gate above applies to each"},
        "smallest_intervention_options": [o["option"] for o in free],
        "evidence": {"fields": sorted(evidence) if isinstance(evidence, dict) else len(evidence)},
        "control_point": f"{FOUNDER}'s signed answer; asking grants nothing",
        "expected_benefit": {"kind": "claimed", "estimate": None, "why": shown["expected_effect"]},
        "uncertainty": shown["uncertainty"],
        "reusable_assets": [],
        "dependencies": {"mission_id": shown.get("mission_id"), "action_id": shown.get("action_id")},
        "consequence_vector": {"class": "founder_decision", "external_contact": False, "spend": authority["spend"]},
        "reversibility": "nothing is executed by asking",
        "resource_burden": [{"option": o["option"], "cost": o["cost"]} for o in options],
        "strongest_counterexample": {"source": "the no-cost option",
                                     "assertion": f"{free[0]['option']}: {free[0]['expected_effect']}"},
        "minimum_test": free[0]["option"],
        "stop_conditions": [f"{FOUNDER} declines", "the measured evidence changes"],
        "prohibitions": [],
        "outcomes": {
            "evidence": _outcome("addressed", "the ask carries measured data, not prose"),
            "institutional_leverage": _outcome("addressed", f"{FOUNDER} decides: {shown['recommendation']}"),
            "accountability": _outcome("addressed", "the ask, its options and the answer are on the ledger"),
            "deterrence": _outcome("not_applicable", "an ask models no adversary"),
            "victim_protection": _outcome("unresolved", "the ask does not assess who else is affected"),
            "minimal_collateral_harm": _outcome("unresolved", "the options' effect on others is unassessed"),
        },
    })


def summary(case: dict) -> str:
    """One line for a decision surface: every gate's state, and the strongest reason to refuse."""
    gates = ", ".join(f"{g} {case['legitimacy'][g]['state']}" for g in GATES)
    return f"{gates} ({NOT_PERMISSION}). Strongest counterexample: {case['strongest_counterexample']['assertion']}"


def render(case: dict) -> list[str]:
    """The memo section. The memo already shows the evidence, the revenue and the plan; this adds what it does not."""
    who, legal = case["beneficiaries"], case["legitimacy"]
    lines = ["## Advantage case (section 13; no score)", "",
             f"- Beneficiaries: buyer {who['buyer'] or 'unevidenced'}; budget owner {who['budget_owner'] or 'unevidenced'}",
             f"- Affected parties: {', '.join(case['affected_parties']['named']) or case['affected_parties']['why']}",
             f"- Decider: {case['existing_authority']['decider']}; this case creates no authority",
             f"- Expected benefit: **{case['expected_benefit']['kind']}**",
             f"- Smallest interventions: {'; '.join(case['smallest_intervention_options'])}",
             f"- Strongest counterexample ({case['strongest_counterexample']['source']}): "
             f"{case['strongest_counterexample']['assertion']}",
             f"- Reversibility: {case['reversibility']}",
             f"- Stop conditions: {'; '.join(case['stop_conditions'])}",
             f"- Hard prohibitions: {'; '.join(case['prohibitions']) or 'none detected'} ({NOT_PERMISSION})", ""]
    for gate in GATES:
        claimed = "".join(f"; claimed {c['state']} by an unverified source ({c['provenance']})"
                          for c in legal[gate]["claimed"])
        lines.append(f"- {gate}: **{legal[gate]['state']}** — {legal[gate]['why']}{claimed}")
    lines.append("")
    lines += [f"- {name.replace('_', ' ')}: **{case['outcomes'][name]['state']}** — {case['outcomes'][name]['why']}"
              for name in OUTCOMES]
    return lines + [""]
