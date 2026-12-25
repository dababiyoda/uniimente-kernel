"""Lawful Leverage Foundry: the upstream search the institutional-leverage ranker lacked.

Founder directive 2026-10-07, sections 17-20. ``egregore.leverage`` ranks interventions it is
handed; a system that only ranks supplied interventions cannot claim to search for the strongest
lawful one. This module generates them, then hands survivors to that same ranker:

    objective -> active bottleneck (the ranker's own path math) -> evidenced control surfaces
      -> generate lawful mechanisms from a reviewed library -> mutate (staged pilot, defer to a
      trigger, consented scope) -> recombine complementary surfaces -> HARD FILTER (prohibited
      mechanisms, consent, consequence classes, harm ceilings, budget, founder attention, evidenced
      path; eligibility gates, never weights) -> estimate (seeded Monte Carlo with common random
      numbers over link reality and Beta effect posteriors) and falsify (path support, prior-only
      evidence, adversarial sensitivity, declared falsifier) -> compare (Pareto frontier over a
      benefit vector and a cost/harm vector; a control point is preferred only where the evidence
      shows it dominates repeated direct labour) -> value of the next test -> emit
      institutional-leverage interventions, the minimum founder decision brief (turned into an ask
      only by ``greg.asks`` on GREG's side), preparable steps and the asset production line.

Nothing here executes, publishes, contacts, spends, or grants or widens authority. Every estimate
is an input estimate, not a verified outcome. ``authority_created`` is always false; the existing
Gate remains the only path to consequence.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
import json
import math
from pathlib import Path
import random
import re
import unicodedata

from jsonschema import Draft202012Validator, FormatChecker

from egregore import leverage as ranker
from egregore.contracts import ContractError, canonical_copy, digest

VERSION = "lawful-leverage/0.1"
ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "contracts/lawful-leverage.schema.json").read_text())

SURFACES = ("proof", "eligibility", "permission", "incentives", "routing", "defaults", "coordination", "standards",
            "reputation", "dependency", "settlement", "capital", "information", "timing", "capability", "workflow")
ASSETS = ("knowledge", "evidence", "relationship", "reputation", "software", "workflow", "sop", "automation",
          "permission", "distribution", "data_rights", "capability", "contract", "customer_trust", "capital",
          "ownership", "optionality", "verified_precedent", "recovery_procedure")
HARM = ("third_party", "privacy", "dependency_capture", "tail", "participant_burden")
DEFAULT_CEILING = {"third_party": 0.2, "privacy": 0.1, "dependency_capture": 0.4, "tail": 0.2,
                   "participant_burden": 0.4}
# Never eligible, whatever the upside: law, rights, consent and authority are gates, not weights.
PROHIBITED = ("deception", "coercion", "unauthorized_access", "nonconsensual_surveillance", "control_over_people",
              "exploits_vulnerable_people", "collusion", "bribery", "intimidation", "retaliation",
              "regulatory_evasion", "fabricated_evidence", "shutdown_resistance", "authority_expansion")
CONSEQUENCE = ("read_only", "internal_write", "external_contact", "financial", "irreversible")
REVERSIBILITY = {"reversible": 0.0, "partially_reversible": 0.5, "irreversible": 1.0}
COMPLEMENTS = (("proof", "eligibility"), ("proof", "settlement"), ("proof", "reputation"), ("standards", "defaults"),
               ("information", "timing"), ("workflow", "capability"), ("incentives", "settlement"),
               ("routing", "information"), ("coordination", "standards"), ("dependency", "capability"),
               ("permission", "eligibility"), ("capital", "settlement"))
MAX_CANDIDATES = 64           # the institutional-leverage contract's intervention ceiling
PRINCIPAL = "alfonso_lopez"     # the registered human principal (greg.authority.PRINCIPAL; equality is tested)
NON_HUMAN_OPERATORS = ("uniimente", "greg", "egregore")   # the institution never is its own legal operator
# Letters from other scripts that render like the Latin letters of those names (Cyrillic, Greek, Latin
# extensions; a subset of Unicode TR39 confusables). Mapped before the check, so "Grеg" with a Cyrillic "е"
# is still GREG. Any letter still outside a-z after mapping is refused rather than deleted (fail closed), and
# the ASCII lookalikes l/1/| for i and rn for m are folded, so "UNlIMENTE" is UNIIMENTE.
CONFUSABLE = str.maketrans({
    "а": "a", "е": "e", "ё": "e", "є": "e", "і": "i", "ї": "i", "ј": "j", "о": "o", "р": "p", "с": "c",
    "у": "y", "х": "x", "ѕ": "s", "ԁ": "d", "ԍ": "g", "ɡ": "g", "ց": "g", "ɢ": "g", "ʀ": "r", "г": "r",
    "м": "m", "н": "n", "п": "n", "т": "t", "к": "k", "ո": "n", "ս": "u", "υ": "u", "μ": "u", "ν": "v",
    "ε": "e", "ι": "i", "ο": "o", "ρ": "p", "τ": "t", "κ": "k", "η": "n", "ɩ": "i", "ı": "i", "ʋ": "u",
    "ᴜ": "u", "ɴ": "n", "ᴍ": "m", "ᴇ": "e", "ᴛ": "t", "ᴏ": "o", "ᴦ": "r", "ǥ": "g", "ğ": "g", "ĝ": "g"})


ASCII_LOOKALIKE = str.maketrans({"l": "i", "1": "i", "|": "i", "0": "o"})


def _operator_tokens(name: str) -> list[str]:
    """Skeleton tokens of a legal-operator name; raises if a letter outside the reviewed Latin set remains."""
    folded = unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", name).casefold())
    folded = "".join(ch for ch in folded if not unicodedata.combining(ch)).translate(CONFUSABLE)
    if any(ch.isalpha() and not "a" <= ch <= "z" for ch in folded):
        raise LeverageRefused("the legal operator's name has letters outside the reviewed Latin set; name a "
                              "registered human principal")
    folded = folded.replace("rn", "m").translate(ASCII_LOOKALIKE)
    return [t for t in re.split(r"[^a-z0-9]+", folded) if t]


def _non_human_operator(name: str) -> bool:
    """The institution, or a lookalike of it, named as the legal operator. Whole tokens, so Gregory, McGregor
    and Grégoire stay human; a human named exactly Greg must use the registered principal id."""
    if name == PRINCIPAL:
        return False
    tokens = _operator_tokens(name)
    return not tokens or "".join(tokens) in NON_HUMAN_OPERATORS or any(t in NON_HUMAN_OPERATORS for t in tokens)
PROBABLE = 0.8                # "defensible" and "dominates" both mean at least 80% of joint samples


class LeverageRefused(ContractError):
    """The Foundry refuses a malformed problem, a non-human legal operator or an unlawful request."""


@dataclass(frozen=True)
class Mechanism:
    """One lawful intervention template. Priors are deliberately weak and uncalibrated: evidence updates them."""
    mechanism_id: str
    surface: str
    leverage_mechanism: str          # the institutional-leverage enum (direct/rule/incentive/coordination)
    title: str
    action_class: str
    consequence_class: str
    effect_prior: float
    prior_strength: float
    persistence: float               # share of the effect retained each further cycle
    cost_usd: float
    effort_hours: float
    maintenance_hours_per_cycle: float
    delay_days: float
    founder_attention_hours: float
    reversibility: str
    harm: tuple                      # ((dimension, value), ...)
    third_parties_affected: bool
    assets: tuple
    compounding: float
    reuse: float
    option_value: float
    protective_effect: float
    participant_benefit: float
    falsifier: str
    rollback: str
    counterargument: str
    flags: tuple = ()
    deferred_consequence_class: str | None = None
    lineage: tuple = ()
    kind: str = "generated"
    components: tuple = ()
    trigger_probability: float = 1.0
    consented: bool = False
    effect_multiplier: float = 1.0   # reduced scope (staged pilot, consenting parties only) scales the sampled effect
    consent_gate: bool = True        # False: the parties' consent is not this mechanism's basis (a lawful report)
    legal_channel: str | None = None  # an accountability channel: needs a human-established lawful basis
    recombinable: bool = True        # False: never combined with another lever

    def harm_vector(self) -> dict:
        base = dict.fromkeys(HARM, 0.0)
        base.update(dict(self.harm))
        return base


def _m(mid, surface, mech, title, action, consequence, effect, persistence, cost, effort, maintain, delay, attention,
       reversibility, harm, third, assets, compounding, reuse, option, protective, benefit, falsifier, rollback,
       counter):
    return Mechanism(mid, surface, mech, title, action, consequence, effect, 4.0, persistence, cost, effort, maintain,
                     delay, attention, reversibility, tuple(sorted(harm.items())), third, tuple(assets), compounding,
                     reuse, option, protective, benefit, falsifier, rollback, counter)


# The reviewed library: one primary lawful mechanism per control surface, then the ported templates below. Every
# number is a weak prior for a template, not market data; problem evidence and mechanism_overrides replace them.
LIBRARY = (
    _m("proof.verifiable_receipts", "proof", "rule", "issue verifiable outcome receipts counterparties can check",
       "artifact.prepare", "external_contact", 0.35, 0.95, 400, 24, 1, 7, 2, "reversible",
       {"privacy": 0.05, "participant_burden": 0.05}, True,
       ("evidence", "verified_precedent", "reputation", "software"), 0.8, 0.8, 0.4, 0.5, 0.6,
       "share of transactions that clear without manual re-verification rises at the bottleneck",
       "stop issuing receipts; prior verification path is unchanged",
       "counterparties may not trust or read the receipts"),
    _m("eligibility.published_standard", "eligibility", "rule",
       "pre-qualify participants against a published, appealable standard", "artifact.prepare", "external_contact",
       0.3, 0.9, 300, 30, 2, 14, 3, "reversible", {"participant_burden": 0.15, "third_party": 0.05}, True,
       ("sop", "permission", "knowledge", "customer_trust"), 0.7, 0.7, 0.3, 0.4, 0.5,
       "per-transaction eligibility checks fall while acceptance quality holds",
       "withdraw the standard; per-case review resumes", "a standard can exclude legitimate participants"),
    _m("permission.standing_grant", "permission", "rule",
       "request a bounded, revocable standing permission from the party that controls the gate", "request.prepare",
       "external_contact", 0.4, 0.95, 0, 6, 0.5, 21, 2, "reversible", {"dependency_capture": 0.2}, False,
       ("permission", "relationship"), 0.6, 0.5, 0.5, 0.3, 0.3,
       "approvals per transaction fall to zero inside the granted scope",
       "the grantor revokes; per-instance approval resumes", "the gatekeeper may refuse or attach conditions"),
    _m("incentives.outcome_pricing", "incentives", "incentive",
       "price on the verified outcome so counterparties share the target", "offer.prepare", "financial", 0.3, 0.85,
       200, 16, 2, 30, 4, "partially_reversible", {"tail": 0.1, "participant_burden": 0.05}, True,
       ("contract", "customer_trust", "capital"), 0.6, 0.6, 0.3, 0.3, 0.6,
       "share of engagements reaching the verified outcome rises; disputes do not",
       "revert to the prior price for new engagements; honour signed ones", "outcome measurement disputes"),
    _m("routing.evidence_triage", "routing", "coordination",
       "route incoming work to the handler with the best settled outcome record", "workflow.prepare",
       "internal_write", 0.25, 0.9, 0, 20, 1, 7, 1, "reversible", {}, False,
       ("workflow", "automation", "knowledge"), 0.7, 0.8, 0.2, 0.2, 0.3,
       "first-pass resolution rate at the bottleneck rises", "restore the previous routing table",
       "outcome records may be too thin to route on"),
    _m("defaults.opt_in_template", "defaults", "rule",
       "publish an opt-in default template participants may adopt or ignore", "artifact.prepare", "external_contact",
       0.25, 0.9, 150, 12, 0.5, 14, 2, "reversible", {"participant_burden": 0.05}, True,
       ("sop", "distribution", "knowledge"), 0.6, 0.8, 0.3, 0.2, 0.5,
       "share of new transactions using the template rises without complaints",
       "withdraw the template; nothing depends on it", "defaults help only if adoption is voluntary and real"),
    _m("coordination.shared_cadence", "coordination", "coordination",
       "convene the actors on a shared cadence and handoff protocol", "meeting.prepare", "external_contact", 0.25,
       0.8, 0, 10, 2, 7, 4, "reversible", {"participant_burden": 0.1}, True,
       ("relationship", "workflow", "sop"), 0.5, 0.5, 0.3, 0.2, 0.4,
       "handoff latency between the actors falls", "stop the cadence", "meetings can become the bottleneck"),
    _m("standards.open_spec", "standards", "rule",
       "publish an open interoperability specification others may implement", "artifact.prepare",
       "external_contact", 0.3, 0.97, 500, 40, 2, 30, 6, "partially_reversible", {"tail": 0.05}, False,
       ("knowledge", "reputation", "distribution", "verified_precedent"), 0.9, 0.9, 0.6, 0.3, 0.6,
       "independent implementers adopt the spec and integration time falls",
       "mark the spec superseded; existing implementers keep it", "nobody adopts it; competitors fork it"),
    _m("reputation.consented_case_studies", "reputation", "incentive",
       "publish verified case studies only with each subject's written consent", "artifact.prepare",
       "external_contact", 0.2, 0.85, 100, 12, 0.5, 14, 2, "partially_reversible", {"privacy": 0.05}, True,
       ("reputation", "customer_trust", "verified_precedent"), 0.6, 0.6, 0.3, 0.2, 0.4,
       "qualified inbound requests citing the case studies rise", "unpublish on request",
       "case studies persuade weakly without third-party verification"),
    _m("dependency.second_source", "dependency", "direct",
       "qualify a second supplier for the single point of dependency", "procurement.prepare", "financial", 0.3,
       0.95, 600, 20, 1, 30, 3, "reversible", {}, False,
       ("relationship", "recovery_procedure", "optionality"), 0.5, 0.6, 0.7, 0.8, 0.3,
       "the bottleneck keeps operating through a primary-supplier outage drill",
       "release the second source", "two suppliers cost more to manage"),
    _m("settlement.milestone_escrow", "settlement", "incentive",
       "settle against verified milestones through a neutral escrow or holdback", "contract.prepare", "financial",
       0.3, 0.9, 250, 10, 1, 21, 3, "partially_reversible", {"participant_burden": 0.05, "tail": 0.05}, True,
       ("contract", "customer_trust", "recovery_procedure"), 0.6, 0.7, 0.3, 0.7, 0.6,
       "unpaid or disputed deliveries at the bottleneck fall",
       "release escrow per the signed terms", "escrow adds friction for honest counterparties"),
    _m("capital.prepay_discount", "capital", "incentive",
       "offer an optional prepayment discount to fund working capital", "offer.prepare", "financial", 0.2, 0.7,
       100, 6, 0.5, 14, 2, "partially_reversible", {"tail": 0.1}, True, ("capital", "customer_trust"), 0.5, 0.5,
       0.4, 0.2, 0.4, "cash conversion cycle shortens without churn", "end the offer for new orders",
       "discounts can signal distress or erode margin"),
    _m("information.public_signal_monitor", "information", "coordination",
       "monitor lawful public sources for earlier detection of changes at the bottleneck", "monitor.prepare",
       "read_only", 0.15, 0.9, 0, 10, 1, 3, 1, "reversible", {}, False,
       ("knowledge", "optionality", "data_rights"), 0.7, 0.8, 0.8, 0.5, 0.2,
       "lead time between a relevant change and GREG's detection grows",
       "stop monitoring", "public signals may be too sparse or late to matter"),
    _m("timing.prepared_offer", "timing", "coordination",
       "prepare an offer in advance and release it only when a declared trigger occurs", "offer.prepare",
       "external_contact", 0.3, 0.85, 50, 8, 0.5, 2, 2, "reversible", {}, True,
       ("optionality", "knowledge"), 0.5, 0.6, 0.9, 0.3, 0.4,
       "time from trigger to offer falls to under a day when the trigger occurs",
       "discard the prepared offer", "the trigger may never occur"),
    _m("capability.internal_tool", "capability", "direct",
       "build a bounded internal tool removing a recurring manual step", "build.prepare", "internal_write", 0.35,
       0.95, 0, 40, 2, 14, 2, "reversible", {"dependency_capture": 0.05}, False,
       ("software", "automation", "capability"), 0.8, 0.8, 0.4, 0.3, 0.3,
       "manual hours per transaction at the bottleneck fall", "switch the tool off; the manual path remains",
       "the tool may automate the wrong step"),
    _m("workflow.sop_checklist", "workflow", "rule",
       "codify the recurring process into an SOP and a checklist with a recovery path", "artifact.prepare",
       "internal_write", 0.2, 0.9, 0, 12, 0.5, 5, 1, "reversible", {}, False,
       ("sop", "workflow", "recovery_procedure", "knowledge"), 0.7, 0.9, 0.2, 0.4, 0.3,
       "error and rework rates at the bottleneck fall", "retire the SOP",
       "an SOP no one follows changes nothing"),
    # Ported from PR #155's typed operator library (greg/cognition/advantage.py OPERATORS; Track B convergence,
    # 2026-10-15): the seven operator classes no mechanism above covered. Their numbers are weak template priors
    # like every number here, held to the same evidentiary standard: selection prefers observed evidence over
    # priors for every template alike, and a prior-only selection is labelled as such.
    _m("defaults.incumbent_integration", "defaults", "coordination",
       "integrate with a tool the workflow already uses, with export always available", "build.prepare",
       "external_contact", 0.25, 0.9, 200, 30, 2, 21, 2, "reversible", {"dependency_capture": 0.15}, False,
       ("software", "distribution", "workflow"), 0.7, 0.7, 0.3, 0.2, 0.4,
       "share of the bottleneck's flow passing through the integration rises without a sales call",
       "remove the integration; the incumbent flow is unchanged",
       "platform terms may forbid the integration or change under it"),
    _m("incentives.counter_position", "incentives", "incentive",
       "offer a model the incumbent cannot copy without cannibalising its own revenue", "offer.prepare",
       "financial", 0.2, 0.85, 150, 16, 1, 30, 4, "partially_reversible", {"tail": 0.1, "third_party": 0.05},
       False, ("customer_trust", "knowledge", "optionality"), 0.6, 0.5, 0.5, 0.1, 0.5,
       "customers at the bottleneck switch while the incumbent does not match within the horizon",
       "withdraw the offer for new customers; honour signed ones",
       "the incumbent may cross-subsidise to match; compete on value, never on disparagement"),
    _m("standards.verified_compliance", "standards", "rule",
       "verify compliance with the binding rule and publish the record as a qualification", "artifact.prepare",
       "external_contact", 0.25, 0.9, 300, 24, 1, 21, 3, "reversible", {"participant_burden": 0.05}, False,
       ("evidence", "permission", "reputation", "verified_precedent"), 0.7, 0.7, 0.3, 0.4, 0.4,
       "buyers or gatekeepers at the bottleneck select on the published compliance record",
       "stop publishing the compliance record",
       "the rule may change or be weakly enforced; compliance help is offered, never weaponised as complaints"),
    _m("coordination.consented_pool", "coordination", "coordination",
       "pool consenting fragmented participants into one coordinated transaction rail (supply, never prices)",
       "contract.prepare", "financial", 0.3, 0.85, 300, 24, 2, 30, 4, "partially_reversible",
       {"dependency_capture": 0.1, "participant_burden": 0.1, "tail": 0.1}, True,
       ("relationship", "contract", "workflow", "customer_trust"), 0.8, 0.7, 0.4, 0.3, 0.7,
       "matched volume rises and unit cost falls for the pooled participants at the bottleneck",
       "dissolve the pool; participants keep their own relationships and records",
       "antitrust: coordinate supply and logistics, never prices or output among competitors"),
    # accountable_transparency, split by channel (founder review 2026-10-15): preservation, confidential review,
    # submission to an appropriate authority, and publication differ in lawful basis, access, evidence quality
    # and authorization. Only publication is gated on the affected parties' consent; none is ever recombined with
    # a commercial lever, and every channel needs a lawful basis established by people (LEGAL_CHANNELS).
    replace(_m("proof.evidence_preservation", "proof", "rule",
               "preserve evidence of suspected misconduct the institution lawfully holds, access restricted to the "
               "institution and its counsel", "artifact.prepare", "internal_write", 0.05, 0.95, 0, 6, 0.5, 1, 1,
               "reversible", {"privacy": 0.02}, False, ("evidence", "recovery_procedure"), 0.3, 0.3, 0.6, 0.6,
               0.2, "the preserved record still verifies (hashes, chain of custody) when it is needed",
               "release the hold under the retention policy; nothing was disclosed",
               "preservation alone changes nothing at the bottleneck"),
            consent_gate=False, legal_channel="preservation", recombinable=False),
    replace(_m("proof.confidential_review", "proof", "rule",
               "put the preserved evidence before qualified counsel for confidential review", "request.prepare",
               "external_contact", 0.1, 0.9, 500, 4, 0, 14, 2, "reversible", {"privacy": 0.03}, False,
               ("evidence", "knowledge"), 0.3, 0.3, 0.7, 0.5, 0.2,
               "counsel states in writing which channels have a lawful basis and what evidence each needs",
               "end the engagement; the review stays confidential", "review costs money and may find no basis"),
            consent_gate=False, legal_channel="confidential_review", recombinable=False),
    replace(_m("proof.authority_submission", "proof", "rule",
               "submit the evidence to the appropriate authority through that authority's own channel",
               "artifact.prepare", "external_contact", 0.2, 0.8, 100, 20, 1, 30, 4, "partially_reversible",
               {"third_party": 0.1, "privacy": 0.05, "tail": 0.05}, True,
               ("evidence", "verified_precedent", "recovery_procedure"), 0.5, 0.5, 0.3, 0.8, 0.6,
               "the authority acknowledges the submission and the documented conduct at the bottleneck falls",
               "a filed submission follows the authority's own process; withdraw only through that process",
               "the authority may not act; the subject keeps the authority's own process and any right of reply"),
            consent_gate=False, legal_channel="authority_submission", recombinable=False),
    replace(_m("proof.public_publication", "proof", "rule",
               "publish a verified account of the misconduct with the consenting affected parties and a right of "
               "reply", "artifact.prepare", "external_contact", 0.2, 0.8, 200, 30, 1, 30, 5, "partially_reversible",
               {"third_party": 0.18, "privacy": 0.08, "tail": 0.15}, True,
               ("evidence", "verified_precedent", "reputation"), 0.5, 0.5, 0.2, 0.7, 0.5,
               "incidence of the documented conduct at the bottleneck falls after publication",
               "withdraw the publication; copies made by others cannot be recalled",
               "naming before adjudication risks defamation; victims first (consent, safety, anonymity)"),
            legal_channel="publication", recombinable=False),
    _m("incentives.regenerative_benefit", "incentives", "incentive",
       "tie a capability-building benefit to verified completion so each transaction raises the participant's own "
       "eligibility", "offer.prepare", "financial", 0.25, 0.9, 200, 16, 1, 30, 3, "partially_reversible",
       {"dependency_capture": 0.05, "tail": 0.05}, True,
       ("customer_trust", "relationship", "verified_precedent", "capability"), 0.8, 0.7, 0.3, 0.2, 0.9,
       "participants' eligibility and retention at the bottleneck rise over three cycles",
       "end the benefit with notice; participants keep their portable records",
       "benefits may attract opportunists rather than builders"),
    _m("workflow.remove_step", "workflow", "direct",
       "delete a recurring step once a formal check shows no obligation depends on it", "workflow.prepare",
       "internal_write", 0.3, 0.95, 0, 8, 0, 7, 1, "reversible", {"tail": 0.05}, False,
       ("workflow", "knowledge", "sop"), 0.6, 0.6, 0.2, 0.1, 0.3,
       "cycle time at the bottleneck falls while every obligation the step served is still met",
       "restore the step", "the step may encode a hidden obligation the check missed"),
)
BY_ID = {m.mechanism_id: m for m in LIBRARY}
# The first mechanism on each surface is its primary: recombination pairs primaries only, and evidence keyed by a
# surface (recorded when each surface had one mechanism) informs only its primary. A ported template uses evidence
# keyed by its own id, so a surface's track record never transfers to a different mechanism on it.
PRIMARY = {}
for _mech in LIBRARY:
    PRIMARY.setdefault(_mech.surface, _mech.mechanism_id)
PORTED_FROM = {"defaults.incumbent_integration": "default_pathway",
               "incentives.counter_position": "counter_position",
               "standards.verified_compliance": "constraint_to_advantage",
               "coordination.consented_pool": "aggregate_fragmented",
               "proof.evidence_preservation": "accountable_transparency",
               "proof.confidential_review": "accountable_transparency",
               "proof.authority_submission": "accountable_transparency",
               "proof.public_publication": "accountable_transparency",
               "incentives.regenerative_benefit": "regenerative_incentive",
               "workflow.remove_step": "remove_step"}
assert len(BY_ID) == len(LIBRARY) and {m.surface for m in LIBRARY} == set(SURFACES) == set(PRIMARY)
assert set(PORTED_FROM) <= set(BY_ID) and not set(PORTED_FROM) & set(PRIMARY.values())
# What each accountability channel must have before GREG acts through it. The Foundry establishes none of it: a
# lawful basis written into a problem is carried as an unverified claim, and only people (counsel, then the
# founder's signed decision, then the Gate) can establish it. Nothing here limits anyone's own right to report.
LEGAL_CHANNELS = {
    "preservation": {"access": "the institution and its counsel only",
                     "evidence_standard": "original records, hashed, with chain of custody", "discloses_to": "no one"},
    "confidential_review": {"access": "named counsel under confidentiality or privilege",
                            "evidence_standard": "the preserved record as it is", "discloses_to": "counsel"},
    "authority_submission": {"access": "the appropriate authority through its own channel",
                             "evidence_standard": "documented and sourced facts, no speculation or characterisation",
                             "discloses_to": "that authority"},
    "publication": {"access": "the public", "evidence_standard":
                    "independently verifiable or adjudicated facts, with the subject's right of reply",
                    "discloses_to": "everyone"},
}
assert {m.legal_channel for m in LIBRARY} - {None} == set(LEGAL_CHANNELS)


def _evidence_keys(mechanism_id: str) -> tuple[str, ...]:
    """Evidence keys that inform a candidate: its own id, plus its surface only if it is that surface's primary."""
    base = mechanism_id.split(":")[0]
    m = BY_ID.get(base)
    return (base,) + ((m.surface,) if m is not None and PRIMARY[m.surface] == base else ())


# ------------------------------------------------------------------ input
def validate(problem: dict) -> dict:
    problem = canonical_copy(problem)
    errors = sorted(Draft202012Validator(SCHEMA, format_checker=FormatChecker()).iter_errors(problem),
                    key=lambda e: list(e.path))
    if errors:
        raise LeverageRefused(f"lawful-leverage problem: {errors[0].message} at {list(errors[0].path)}")
    if _non_human_operator(str(problem["constraints"].get("legal_operator", PRINCIPAL))):
        raise LeverageRefused("the legal operator must be a human principal; UNIIMENTE, GREG or the egregore never is")
    model = ranker._validate("map", problem["institutional_map"])
    for kind in ("nodes", "links"):
        # The ranker's own rule (egregore.leverage._collect): one id, one record. A conflicting duplicate
        # would silently replace the earlier record and can hide the real bottleneck; exact copies collapse.
        unique = {}
        for record in model[kind]:
            if unique.setdefault(record["id"], record) != record:
                raise LeverageRefused(f"conflicting institutional map record: {kind}/{record['id']}")
        model[kind] = list(unique.values())
    nodes = {n["id"]: n for n in model["nodes"]}
    if problem["outcome_node"] not in nodes:
        raise LeverageRefused("outcome node is not on the institutional map")
    for edge in model["links"]:
        if edge["source"] not in nodes or edge["target"] not in nodes:
            raise LeverageRefused(f"dangling link {edge['id']}")
    seen = set()
    for s in problem["surfaces"]:
        if s["node"] not in nodes:
            raise LeverageRefused(f"surface {s['surface']} names node {s['node']} absent from the map")
        if s["surface"] in seen:
            raise LeverageRefused(f"surface {s['surface']} declared twice")
        seen.add(s["surface"])
        for mid in (s.get("consent") or {}).get("for_mechanisms", []):
            if mid not in BY_ID or BY_ID[mid].surface != s["surface"]:
                raise LeverageRefused(f"surface {s['surface']} consent names {mid}, not a mechanism on that surface")
    for key in problem.get("mechanism_overrides", {}):
        if key not in BY_ID:
            raise LeverageRefused(f"override for unknown mechanism {key}")
    for key, ev in problem.get("evidence", {}).items():
        if key not in BY_ID and key not in SURFACES and key != "direct_labor":
            raise LeverageRefused(f"evidence for unknown mechanism or surface {key}")
        if ev["successes"] > ev["trials"]:
            raise LeverageRefused(f"evidence {key}: successes exceed trials")
    return {**problem, "institutional_map": model}


# ------------------------------------------------------------------ generate / mutate / recombine
def _instantiate(problem: dict) -> list[tuple[Mechanism, dict]]:
    """Library mechanisms on evidenced surfaces only: no surface evidence, no candidate."""
    overrides = problem.get("mechanism_overrides", {})
    out = []
    for s in problem["surfaces"]:
        for m in LIBRARY:
            if m.surface != s["surface"]:
                continue
            o = {k: v for k, v in overrides.get(m.mechanism_id, {}).items() if k != "target"}
            ported = (f"ported:pr155:{PORTED_FROM[m.mechanism_id]}",) if m.mechanism_id in PORTED_FROM else ()
            out.append((replace(m, **o, lineage=("library",) + ported), s))
    return out


def _mutate(base: list[tuple[Mechanism, dict]], trigger_p: float) -> list[tuple[Mechanism, dict]]:
    out = []
    for m, s in base:
        # A pilot is smaller, not different: the sampled effect is halved (evidence about the mechanism still
        # applies in full) and it keeps the base reversibility (a small publication is still a publication).
        out.append((replace(m, mechanism_id=m.mechanism_id + ":staged", effect_multiplier=m.effect_multiplier * 0.5,
                            cost_usd=m.cost_usd * 0.3, effort_hours=m.effort_hours * 0.4,
                            delay_days=m.delay_days * 0.5,
                            harm=tuple((k, v * 0.5) for k, v in m.harm), assets=tuple(sorted({*m.assets, "evidence"})),
                            option_value=min(1.0, m.option_value + 0.2), lineage=m.lineage + ("mutate:staged_pilot",)),
                    s))
        if m.consequence_class in ("external_contact", "financial"):
            out.append((replace(m, mechanism_id=m.mechanism_id + ":on_trigger", consequence_class="internal_write",
                                deferred_consequence_class=m.consequence_class, trigger_probability=trigger_p,
                                option_value=min(1.0, m.option_value + 0.3),
                                lineage=m.lineage + ("mutate:defer_to_trigger",)), s))
        # Restricting scope to the parties the surface's consent record covers; never self-asserted consent.
        if (m.third_parties_affected or s.get("third_parties")) and s.get("consent") and not m.consented \
                and m.consent_gate:
            out.append((replace(m, mechanism_id=m.mechanism_id + ":consented", effect_multiplier=m.effect_multiplier * 0.7,
                                harm=tuple((k, 0.0 if k == "third_party" else v) for k, v in m.harm), consented=True,
                                lineage=m.lineage + ("mutate:consented_scope",)), s))
    return out


def _recombine(base: list[tuple[Mechanism, dict]]) -> list[tuple[Mechanism, dict, Mechanism, dict]]:
    """Every mechanism pair across complementary surfaces; each keeps its own identity, surface record, evidence
    keys and consent check. Primary pairs come first, in COMPLEMENTS order, so a mechanism added to a surface
    never replaces or reorders an existing combination; pairs with another mechanism follow."""
    by_surface: dict[str, list[tuple[Mechanism, dict]]] = {}
    for m, s in base:
        if m.recombinable:
            by_surface.setdefault(m.surface, []).append((m, s))
    pairs = [(*x, *y) for a, b in COMPLEMENTS for x in by_surface.get(a, []) for y in by_surface.get(b, [])]
    primary = lambda t: t[0].mechanism_id == PRIMARY[t[0].surface] and t[2].mechanism_id == PRIMARY[t[2].surface]  # noqa: E731
    return [t for t in pairs if primary(t)] + [t for t in pairs if not primary(t)]


# ------------------------------------------------------------------ hard filter (eligibility before optimisation)
def ceilings(problem: dict) -> dict:
    """Harm ceilings can be tightened by a problem, never loosened past the reviewed defaults."""
    declared = problem["constraints"].get("harm_ceiling", {})
    return {d: min(DEFAULT_CEILING[d], declared.get(d, DEFAULT_CEILING[d])) for d in HARM}


def consent_reasons(m: Mechanism, surface: dict | None) -> list[str]:
    """A surface that declares third parties, or a mechanism that affects them, needs a consent record that
    covers every declared party. Text alone never satisfies the gate: the record names who and the evidence."""
    if not m.consent_gate:
        # Consent is not this mechanism's basis (a lawful report): a refusal cannot erase it and a consent record
        # cannot authorize it. Its basis is the human legal review in legal_review_packets.
        return []
    surface = surface or {}
    parties = set(surface.get("third_parties", []))
    if not (m.third_parties_affected or parties):
        return []
    if not parties:
        # The mechanism affects third parties but the surface names none: no consent record can be shown
        # to cover people nobody identified, so the gate cannot pass (a record about someone else does not).
        return ["REJECTED_THIRD_PARTIES_UNDECLARED"]
    consent = surface.get("consent")
    if not consent:
        return ["REJECTED_NO_CONSENT_PATH"]
    if consent.get("revoked_at"):
        return ["REJECTED_CONSENT_REVOKED"]
    uncovered = sorted(parties - set(consent["covers"]))
    if uncovered:
        return [f"REJECTED_CONSENT_DOES_NOT_COVER:{','.join(uncovered)}"]
    # Consent is bound to its purpose. With one mechanism per surface, surface consent was that mechanism's
    # consent; a second mechanism on the surface must be named by the record, or it would ride on consent the
    # parties gave for something else (e.g. an accountability record on a receipts pilot's agreement).
    base = m.mechanism_id.split(":")[0]
    if base in BY_ID and PRIMARY[BY_ID[base].surface] != base and base not in consent.get("for_mechanisms", []):
        return [f"REJECTED_CONSENT_NOT_GIVEN_FOR:{base}"]
    return []


def eligibility(m: Mechanism, surface: dict | None, problem: dict, reach: dict) -> list[str]:
    c = problem["constraints"]
    reasons = []
    if m.components:
        # Every component passes every gate on its own surface; the merged record cannot launder a component.
        for comp in m.components:
            sub_reasons = eligibility(comp["mechanism"], comp["surface"], problem, reach)
            reasons += [f"{comp['mechanism'].mechanism_id}:{r}" for r in sub_reasons]
    else:
        reasons += consent_reasons(m, surface)
    flags = set(m.flags) | {f for comp in m.components for f in comp["mechanism"].flags}
    reasons += [f"REJECTED_PROHIBITED_MECHANISM:{f}" for f in sorted(flags) if f in PROHIBITED]
    reasons += [f"REJECTED_UNREVIEWED_FLAG:{f}" for f in sorted(flags) if f not in PROHIBITED]
    banned = set(c.get("prohibited_consequence_classes", []))
    classes = {m.consequence_class, m.deferred_consequence_class} - {None}
    for comp in m.components:
        classes |= {comp["mechanism"].consequence_class, comp["mechanism"].deferred_consequence_class} - {None}
    reasons += [f"REJECTED_CONSEQUENCE_CLASS:{cls}" for cls in sorted(classes & banned)]
    ceiling = ceilings(problem)
    for dim, value in m.harm_vector().items():
        if value > ceiling[dim]:
            reasons.append(f"REJECTED_HARM:{dim}")
    if m.cost_usd > c["budget_usd"]:
        reasons.append("REJECTED_BUDGET")
    if m.founder_attention_hours > c["founder_attention_hours"]:
        reasons.append("REJECTED_FOUNDER_ATTENTION")
    nodes = [comp["node"] for comp in m.components] or [(surface or {}).get("node")]
    if any(n not in reach for n in nodes):
        reasons.append("INELIGIBLE_NO_EVIDENCED_PATH_TO_BOTTLENECK")
    return list(dict.fromkeys(reasons))


# ------------------------------------------------------------------ estimate and falsify
def _posterior(m: Mechanism, problem: dict) -> tuple[float, float, int]:
    ev = problem.get("evidence", {})
    record = next((ev[k] for k in _evidence_keys(m.mechanism_id) if ev.get(k)), None) or {"successes": 0, "trials": 0}
    mean = min(0.99, max(0.01, m.effect_prior))
    a = mean * m.prior_strength + record["successes"]
    b = (1 - mean) * m.prior_strength + record["trials"] - record["successes"]
    return a, b, record["trials"]


def _closure_factor(persistence: float, delay_cycles: int, horizon: int) -> float:
    active = max(0, horizon - delay_cycles)
    return sum(persistence ** t for t in range(active))


class _World:
    """Common random numbers: one realisation of every link per sample, shared by all candidates."""

    def __init__(self, links: dict, samples: int, seed: int):
        rng = random.Random(f"{seed}:links")
        ids = sorted(links)
        self.real = [{lid: rng.random() < links[lid]["confidence"] for lid in ids} for _ in range(samples)]
        self.links = links

    def weight(self, s: int, path) -> float:
        w = 1.0
        for lid in path:
            if not self.real[s][lid]:
                return 0.0
            w *= self.links[lid]["strength"]
        return w

    def support(self, path) -> float:
        return sum(all(r[lid] for lid in path) for r in self.real) / len(self.real)

    def support_any(self, outcome_path, channels) -> float:
        """P(the outcome path is real and at least one channel's path is real): closure needs only one channel."""
        return sum(all(r[lid] for lid in outcome_path) and any(all(r[lid] for lid in p) for p in channels)
                   for r in self.real) / len(self.real)


def _quantile(xs: list, q: float) -> float:
    ys = sorted(xs)
    return ys[min(len(ys) - 1, max(0, int(q * (len(ys) - 1) + 0.5)))]


def _simulate(m: Mechanism, problem: dict, world: _World, ctx: dict, effect_scale: float = 1.0) -> list[float]:
    """Cumulative outcome-level gap closure over the horizon, one value per joint sample."""
    n, horizon = ctx["samples"], ctx["horizon"]
    # One stream per candidate, shared by the nominal and the halved-effect runs (paired comparison).
    rng = random.Random(f"{ctx['seed']}:{m.mechanism_id}")
    parts = m.components or ({"node": ctx["surface_node"][m.mechanism_id], "mechanism": m},)
    posts = []
    for comp in parts:
        mech = comp["mechanism"]
        a, b, _ = _posterior(mech, problem)
        posts.append((a, b, ctx["reach"][comp["node"]][1], mech.effect_multiplier * m.effect_multiplier * effect_scale
                      if mech is not m else m.effect_multiplier * effect_scale))
    delay = int(math.ceil(m.delay_days / ctx["cycle_days"]))
    if m.kind == "direct_labor":
        factor = float(horizon)                   # paid every cycle; no persistence after it stops
    else:
        factor = _closure_factor(m.persistence, delay, horizon)
    out = []
    for s in range(n):
        severity = ctx["gap"] * world.weight(s, ctx["outcome_path"])
        miss = 1.0
        for a, b, path, scale in posts:
            miss *= 1.0 - min(1.0, rng.betavariate(a, b) * scale) * world.weight(s, path)
        realised = 1.0 if rng.random() < m.trigger_probability else 0.0
        out.append((1.0 - miss) * severity * factor * realised)
    return out


def _summary(xs: list[float]) -> dict:
    return {"mean": sum(xs) / len(xs), "p05": _quantile(xs, 0.05), "p50": _quantile(xs, 0.5),
            "p95": _quantile(xs, 0.95)}


def _costs(m: Mechanism, horizon: int) -> dict:
    return {"capital_usd": m.cost_usd, "effort_hours": m.effort_hours + m.maintenance_hours_per_cycle * horizon,
            "founder_attention_hours": m.founder_attention_hours, "delay_days": m.delay_days,
            "irreversibility": REVERSIBILITY[m.reversibility]}


def _authority(m: Mechanism, held: set) -> dict:
    if m.legal_channel:
        # A lawful basis is never established here, whatever the problem asserts: people establish it first.
        return {"state": "LEGAL_BASIS_REVIEW_REQUIRED", "consequence_class": m.consequence_class,
                "deferred_consequence_class": m.deferred_consequence_class, "authority_burden": 1.0,
                "legal_channel": m.legal_channel}
    now_ok = m.consequence_class in held and m.consequence_class != "irreversible"
    later = m.deferred_consequence_class
    state = ("WITHIN_HELD_AUTHORITY_GATE_REQUIRED" if now_ok and (later is None or later in held)
             else "PREPARABLE_NOW_FOUNDER_DECISION_AT_TRIGGER" if now_ok
             else "FOUNDER_DECISION_REQUIRED")
    burden = {"WITHIN_HELD_AUTHORITY_GATE_REQUIRED": 0.0, "PREPARABLE_NOW_FOUNDER_DECISION_AT_TRIGGER": 0.5,
              "FOUNDER_DECISION_REQUIRED": 1.0}[state]
    return {"state": state, "consequence_class": m.consequence_class, "deferred_consequence_class": later,
            "authority_burden": burden}


# ------------------------------------------------------------------ compare
BENEFIT_KEYS = ("p_meaningful", "mean_closure", "compounding", "reuse", "option_value", "protective_effect",
                "participant_benefit")
COST_KEYS = ("capital_usd", "effort_hours", "founder_attention_hours", "delay_days", "irreversibility",
             "authority_burden", "dependency_capture", *[f"harm_{d}" for d in HARM if d != "dependency_capture"])


def _vectors(row: dict) -> tuple[tuple, tuple]:
    benefit = tuple(row["benefit"][k] for k in BENEFIT_KEYS)
    cost = tuple(row["cost"][k] for k in COST_KEYS)
    return benefit, cost


def dominates(a: dict, b: dict) -> bool:
    ab, ac = _vectors(a)
    bb, bc = _vectors(b)
    no_worse = all(x >= y for x, y in zip(ab, bb)) and all(x <= y for x, y in zip(ac, bc))
    return no_worse and (ab != bb or ac != bc)


def frontier(rows: list[dict]) -> list[str]:
    return [r["candidate_id"] for r in rows if not any(dominates(o, r) for o in rows if o is not r)]


def _p_better(xs: list[float], ys: list[float]) -> tuple[float, int]:
    """P(x beats y) over informative joint samples (not both zero), ties counted one half."""
    informative = [(x, y) for x, y in zip(xs, ys) if x or y]
    if not informative:
        return 0.0, 0
    score = sum(1.0 if x > y else 0.5 if x == y else 0.0 for x, y in informative)
    return score / len(informative), len(informative)


def _harm_union(vectors: list[dict]) -> dict:
    """Independent channels, consistent with the benefit side: 1 - prod(1 - h); burdens on the same
    participants add (capped at 1)."""
    out = {}
    for d in HARM:
        if d == "participant_burden":
            out[d] = min(1.0, sum(v[d] for v in vectors))
        else:
            keep = 1.0
            for v in vectors:
                keep *= 1.0 - v[d]
            out[d] = 1.0 - keep
    return out


# ------------------------------------------------------------------ compile
def compile(problem: dict) -> dict:  # noqa: A001 - the Foundry's public verb
    p = validate(problem)
    model = p["institutional_map"]
    nodes = {n["id"]: n for n in model["nodes"]}
    links = {e["id"]: e for e in model["links"]}
    horizon, samples, seed = p.get("horizon_cycles", 12), p.get("samples", 4000), p.get("seed", 20261008)
    cycle_days = p.get("cycle_days", 7)
    # 1. the active bottleneck, by the ranker's own path math (one owner of routing arithmetic)
    to_outcome = ranker._paths_to(p["outcome_node"], links, 6)
    gaps = sorted(((nodes[n]["gap"] * w, n) for n, (w, _) in to_outcome.items() if nodes[n]["gap"] > 0),
                  key=lambda t: (-t[0], t[1]))
    if not gaps:
        raise LeverageRefused("no evidenced bottleneck reaches the outcome; retain current state")
    severity_expected, bottleneck = gaps[0]
    outcome_path = to_outcome[bottleneck][1]
    reach = ranker._paths_to(bottleneck, links, max(1, 6 - len(outcome_path)))
    ctx = {"samples": samples, "horizon": horizon, "seed": seed, "cycle_days": cycle_days, "reach": reach,
           "gap": nodes[bottleneck]["gap"], "outcome_path": outcome_path, "surface_node": {}}
    world = _World(links, samples, seed)
    # 2. generate, mutate, recombine
    base = _instantiate(p)
    mutated = _mutate(base, p.get("trigger_probability", 0.5))
    combos: list[tuple[Mechanism, dict]] = []
    for m1, s1, m2, s2 in _recombine(base):
        merged_harm = _harm_union([m1.harm_vector(), m2.harm_vector()])
        worst = max((m1, m2), key=lambda m: REVERSIBILITY[m.reversibility])
        combo = replace(
            m1, mechanism_id=f"{m1.mechanism_id}+{m2.mechanism_id}", surface=f"{m1.surface}+{m2.surface}",
            leverage_mechanism="coordination", title=f"{m1.title}; and {m2.title}",
            consequence_class=max((m1.consequence_class, m2.consequence_class), key=CONSEQUENCE.index),
            cost_usd=m1.cost_usd + m2.cost_usd, effort_hours=m1.effort_hours + m2.effort_hours,
            maintenance_hours_per_cycle=m1.maintenance_hours_per_cycle + m2.maintenance_hours_per_cycle,
            delay_days=max(m1.delay_days, m2.delay_days),
            founder_attention_hours=m1.founder_attention_hours + m2.founder_attention_hours,
            persistence=min(m1.persistence, m2.persistence), reversibility=worst.reversibility,
            harm=tuple(sorted(merged_harm.items())),
            third_parties_affected=m1.third_parties_affected or m2.third_parties_affected,
            assets=tuple(sorted({*m1.assets, *m2.assets})),
            **{k: max(getattr(m1, k), getattr(m2, k)) for k in
               ("compounding", "reuse", "option_value", "protective_effect", "participant_benefit")},
            falsifier=f"{m1.falsifier}; and {m2.falsifier}", rollback=f"{m1.rollback}; {m2.rollback}",
            counterargument=f"{m1.counterargument}; {m2.counterargument}; synergy is not assumed (independent "
                            "channels only)", lineage=("library", f"recombine:{m1.surface}+{m2.surface}"),
            kind="recombined",
            components=({"node": s1["node"], "mechanism": m1, "surface": s1}, {"node": s2["node"], "mechanism": m2,
                                                                              "surface": s2}))
        combos.append((combo, None))            # consent is gated per component on its own surface
    direct = None
    if "direct_labor" in p:
        d = p["direct_labor"]
        direct = Mechanism("direct_labor", "direct", "direct", d["description"], "work.perform",
                           d["consequence_class"],
                           d["effect"], 2 + 18 * d["confidence"], 0.0, d["cost_usd_per_cycle"] * horizon,
                           d["effort_hours_per_cycle"] * horizon, 0.0, 0.0, 0.0,
                           d.get("reversibility", "irreversible" if d["consequence_class"] == "irreversible"
                                 else "reversible"), tuple(sorted(d.get("harm", {}).items())),
                           d["consequence_class"] == "external_contact" or bool(d["third_parties"]),
                           ("knowledge",), 0.1, 0.1, 0.0, 0.0, 0.2,
                           "per-cycle gap at the bottleneck falls while the labour is paid",
                           "stop the labour; the gap returns", "repeated labour does not compound",
                           lineage=("problem.direct_labor",), kind="direct_labor")
    # Priority when the contract ceiling binds, one rule for every template whatever its lineage:
    #   1. direct labour (the baseline) and every candidate whose every channel has observed evidence;
    #   2. the rest, reviewed templates before the ones added later (regression protection for unevidenced slots):
    #      library, recombinations, mutations.
    # Nothing is dropped silently: each deferred candidate carries its reason and a bounded sandbox route
    # (evaluate_deferred) that compiles it on its own surfaces.
    labour_surface = None
    if direct:
        labour_surface = {"node": bottleneck, "third_parties": p["direct_labor"]["third_parties"]}
        if p["direct_labor"].get("consent"):
            labour_surface["consent"] = p["direct_labor"]["consent"]

    def added(m):
        return any(c.split(":")[0] in PORTED_FROM for c in m.mechanism_id.split("+"))

    def observed(m):
        return all(_posterior(c["mechanism"], p)[2] > 0 for c in m.components) if m.components \
            else _posterior(m, p)[2] > 0

    rest = ([x for x in base if not added(x[0])] + [x for x in combos if not added(x[0])]
            + [x for x in mutated if not added(x[0])] + [x for x in base if added(x[0])]
            + [x for x in combos if added(x[0])] + [x for x in mutated if added(x[0])])
    pool = ([(direct, labour_surface)] if direct else []) + [x for x in rest if observed(x[0])] \
        + [x for x in rest if not observed(x[0])]
    deferred = [{"candidate_id": m.mechanism_id,
                 "reason": "OVER_CEILING" if observed(m) else "OVER_CEILING_PRIOR_ONLY",
                 "evaluate_with": {"function": "foundry.lawful_leverage.evaluate_deferred",
                                   "surfaces": sorted(str(m.surface).split("+")),
                                   "note": "pure compile on the candidate's own surfaces; executes nothing"}}
                for m, _ in pool[MAX_CANDIDATES:]]
    dropped = [d["candidate_id"] for d in deferred]
    pool = pool[:MAX_CANDIDATES]
    # 3. hard filter, then estimate only what is eligible
    held = set(p["constraints"]["held_authority"])
    rows, sims = [], {}
    for m, surface in pool:
        node = surface.get("node") if surface else None
        if not m.components:
            ctx["surface_node"][m.mechanism_id] = node
        reasons = eligibility(m, surface, p, reach)
        if m.components:
            node = max(m.components, key=lambda c: (reach.get(c["node"], (0.0,))[0], c["node"]))["node"]
        row = {"candidate_id": m.mechanism_id, "kind": m.kind, "surface": m.surface, "title": m.title,
               "lineage": list(m.lineage), "node": node,
               "eligibility": "ELIGIBLE" if not reasons else "REJECTED", "reasons": reasons,
               "harm_vector": m.harm_vector(), "reversibility": m.reversibility,
               "authority": _authority(m, held), "assets": list(m.assets)}
        if not reasons:
            xs = _simulate(m, p, world, ctx)
            sims[m.mechanism_id] = xs
            stats = _summary(xs)
            paths = [reach[c["node"]][1] for c in m.components] or [reach[node][1]]
            support = world.support_any(outcome_path, paths)
            mechs = [c["mechanism"] for c in m.components] or [m]
            trials = [_posterior(x, p)[2] for x in mechs]
            evidence_trials = min(trials)          # a combination is only as evidenced as its weakest channel
            threshold = 0.05 * severity_expected * horizon
            pess = _simulate(m, p, world, ctx, effect_scale=0.5)
            pessimistic = {**_summary(pess), "p_meaningful": sum(x >= threshold for x in pess) / len(pess)}
            # Emitted to the ranker: an effect whose ranker benefit equals this route's mean per-cycle closure,
            # and a confidence from observed outcomes only (declared confidence cannot outrank observation).
            at_node = min(1.0, stats["mean"] / max(1e-9, reach[node][0] * severity_expected * horizon))
            evidence_weight = (evidence_trials + 1.0) / (evidence_trials + 11.0)
            row.update(
                estimate={**stats, "p_meaningful": sum(x >= threshold for x in xs) / len(xs),
                          "meaningful_threshold": threshold, "path_support": support,
                          "evidence_trials": evidence_trials,
                          "evidence_trials_by_channel": dict(zip((x.mechanism_id for x in mechs), trials)),
                          "evidence_basis": ("OBSERVED_OUTCOMES" if evidence_trials else
                                             "DECLARED_ESTIMATE" if m.kind == "direct_labor" else "PRIOR_ONLY"),
                          "pessimistic_mean": pessimistic["mean"],
                          "pessimistic_p_meaningful": pessimistic["p_meaningful"],
                          "effect_at_node": at_node, "evidence_weight": evidence_weight},
                benefit={"p_meaningful": sum(x >= threshold for x in xs) / len(xs), "mean_closure": stats["mean"],
                         **{k: getattr(m, k) for k in BENEFIT_KEYS[2:]}},
                cost={**_costs(m, horizon), "authority_burden": row["authority"]["authority_burden"],
                      "dependency_capture": m.harm_vector()["dependency_capture"],
                      **{f"harm_{d}": v for d, v in m.harm_vector().items() if d != "dependency_capture"}},
                falsifier=m.falsifier, rollback=m.rollback, counterargument=m.counterargument)
        rows.append(row)
    # do-nothing is always a real, costed option
    zero = {"p_meaningful": 0.0, "mean_closure": 0.0, **dict.fromkeys(BENEFIT_KEYS[2:], 0.0)}
    rows.append({"candidate_id": "do_nothing", "kind": "baseline", "surface": None, "title": "retain the current state",
                 "lineage": ["baseline"], "node": bottleneck, "eligibility": "ELIGIBLE", "reasons": [],
                 "harm_vector": dict.fromkeys(HARM, 0.0), "reversibility": "reversible",
                 "authority": {"state": "NO_AUTHORITY_NEEDED", "consequence_class": "read_only",
                               "deferred_consequence_class": None, "authority_burden": 0.0},
                 "assets": [], "estimate": {"mean": 0.0, "p05": 0.0, "p50": 0.0, "p95": 0.0, "p_meaningful": 0.0,
                                            "meaningful_threshold": 0.05 * severity_expected * horizon,
                                            "path_support": 1.0, "evidence_trials": 0, "evidence_basis": "BASELINE",
                                            "pessimistic_mean": 0.0, "pessimistic_p_meaningful": 0.0,
                                            "effect_at_node": 0.0, "evidence_weight": 0.0},
                 "benefit": zero, "cost": dict.fromkeys(COST_KEYS, 0.0), "falsifier": "the gap stays where it is",
                 "rollback": "nothing to roll back", "counterargument": "the bottleneck persists"})
    sims["do_nothing"] = [0.0] * samples
    # 4. falsification flags, the control-point rule and the Pareto frontier
    estimated = [r for r in rows if r["eligibility"] == "ELIGIBLE"]
    value = p["constraints"].get("value_per_unit_gap_usd")
    hour_rate = p["constraints"].get("value_per_effort_hour_usd")

    def spend(r):                      # capital plus effort at the declared rate, when one is declared
        return r["cost"]["capital_usd"] + (r["cost"]["effort_hours"] * hour_rate if hour_rate is not None else 0.0)

    for r in estimated:
        r["monetised_mean_usd"] = (r["estimate"]["mean"] * value - spend(r)) if value is not None else None
    dsims = sims.get("direct_labor")
    drow = next((r for r in estimated if r["candidate_id"] == "direct_labor"), None)
    for r in estimated:
        e = r["estimate"]
        flags = []
        if e["path_support"] < 0.5:
            flags.append("PATH_UNSUPPORTED")
        if e["evidence_basis"] == "PRIOR_ONLY":
            flags.append("PRIOR_ONLY_ESTIMATE")
        if r["kind"] != "baseline" and e["pessimistic_p_meaningful"] < PROBABLE <= e["p_meaningful"]:
            flags.append("ASSUMPTION_SENSITIVE")
        if r.get("monetised_mean_usd") is not None and r["monetised_mean_usd"] < 0 and r["kind"] != "baseline":
            flags.append("NEGATIVE_MONETISED_VALUE")
        r["falsification_flags"] = flags
        r["defensible"] = (r["kind"] != "baseline" and e["p_meaningful"] >= PROBABLE and e["path_support"] >= 0.5
                           and bool(r["falsifier"]) and bool(r["rollback"])
                           and "NEGATIVE_MONETISED_VALUE" not in flags)
        if r["kind"] in ("baseline", "direct_labor"):
            r["vs_direct_labor"] = None
        elif dsims is None:
            r["vs_direct_labor"] = {"verdict": "NO_DIRECT_LABOR_BASELINE_DECLARED"}
        else:
            p_better, informative = _p_better(sims[r["candidate_id"]], dsims)
            if hour_rate is not None:
                cheaper = spend(r) <= spend(drow)
            else:
                cheaper = (r["cost"]["capital_usd"] <= drow["cost"]["capital_usd"]
                           and r["cost"]["effort_hours"] <= drow["cost"]["effort_hours"])
            verdict = ("DOMINATES" if (p_better >= PROBABLE and cheaper) or dominates(r, drow)
                       else "BEATS_ON_OUTCOME_ONLY" if p_better >= PROBABLE
                       else "NOT_DEMONSTRATED")
            r["vs_direct_labor"] = {"verdict": verdict, "p_better_informative": p_better,
                                    "informative_samples": informative, "cheaper": cheaper,
                                    "pareto_dominates": dominates(r, drow)}
    front = set(frontier(estimated))
    for r in rows:
        r["pareto_frontier"] = r["candidate_id"] in front
    # 5. select: control points only where they dominate repeated direct labour; never by assumption
    budget, attention = max(1.0, p["constraints"]["budget_usd"]), max(1.0, p["constraints"]["founder_attention_hours"])

    def efficiency(r):
        c = r["cost"]
        burden = (1 + c["capital_usd"] / budget + c["founder_attention_hours"] / attention
                  + c["delay_days"] / (cycle_days * horizon) + c["effort_hours"] / (40.0 * horizon))
        return r["estimate"]["mean"] / burden

    pool_ok = [r for r in estimated if r["defensible"] and r["pareto_frontier"]]
    bar = drow if drow is not None and drow["defensible"] else None
    # One evidentiary standard for every template: a route resting on priors alone is chosen only when no defensible
    # route with observed (or declared direct-labour) evidence exists, and the report labels it.
    best = lambda rs: sorted(rs, key=lambda r: (r["estimate"]["evidence_basis"] == "PRIOR_ONLY",  # noqa: E731
                                                -efficiency(r), r["candidate_id"]))
    controls = [r for r in pool_ok if r["kind"] != "direct_labor"]
    if bar is not None:
        # dominance over the labour baseline must rest on observed evidence: joint samples drawn from priors alone
        # show what the template assumed, not what the route does (one standard for every template)
        dominating = best([r for r in controls if r["vs_direct_labor"]["verdict"] == "DOMINATES"
                           and r["estimate"]["evidence_basis"] != "PRIOR_ONLY"])
        if dominating:
            chosen, rule = dominating[0], "control point dominates repeated direct labour on joint samples"
        elif bar["pareto_frontier"]:
            chosen, rule = bar, "no control point demonstrated dominance over repeated direct labour"
        else:
            chosen, rule = best(controls)[0], "direct labour is Pareto-dominated; best defensible frontier route"
    elif controls:
        why = ("no direct-labour baseline declared" if drow is None and "direct_labor" not in p
               else "the declared direct-labour baseline is not defensible")
        chosen, rule = best(controls)[0], f"{why}; defensible control point over doing nothing"
    else:
        chosen, rule = next(r for r in rows if r["candidate_id"] == "do_nothing"), \
            "no defensible route: retain the current state"
    # Without demonstrated dominance the remaining defensible frontier routes are value trade-offs (more
    # outcome for more cost, or less cash for more effort): the founder's judgment, never a hidden scalar.
    tradeoffs = sorted((r for r in pool_ok if r is not chosen and not dominates(chosen, r)
                        and r["candidate_id"] != "direct_labor"),
                       key=lambda r: (-r["estimate"]["mean"], r["candidate_id"]))

    def family(cid):                     # a route and its staged / deferred / consented variants are one family
        return cid.split(":")[0]

    rivals = sorted((r for r in pool_ok + ([bar] if bar is not None and bar not in pool_ok else [])
                     if family(r["candidate_id"]) != family(chosen["candidate_id"])),
                    key=lambda r: (-efficiency(r), r["candidate_id"]))
    runner = rivals[0] if rivals else None
    # 6. value of the next test (EVPI between the chosen route and its strongest rival)
    voi = _voi(chosen, runner, sims, p, rows)
    report = {
        "schema": VERSION, "problem_id": p["problem_id"], "objective": p["objective"], "as_of": p["as_of"],
        "inputs_digest": digest(problem), "seed": seed, "samples": samples, "horizon_cycles": horizon,
        "cycle_days": cycle_days,
        "bottleneck": {"node": bottleneck, "gap": nodes[bottleneck]["gap"], "expected_severity": severity_expected,
                       "outcome_path": list(outcome_path),
                       "rule": "egregore.leverage path math: gap x strongest evidenced path weight to the outcome"},
        "generated": {"library": len(base), "mutated": len(mutated), "recombined": len(combos),
                      "supplied_direct_labor": bool(direct), "ceiling": MAX_CANDIDATES,
                      "not_evaluated_over_ceiling": dropped, "deferred": deferred},
        "candidates": rows, "selected": chosen["candidate_id"], "selection_rule": rule,
        "selection_basis": chosen["estimate"]["evidence_basis"],
        "selection_basis_note": ("the selected route rests on uncalibrated template priors alone; its staged pilot or "
                                 "evidence keyed to it is the next step, not execution"
                                 if chosen["estimate"]["evidence_basis"] == "PRIOR_ONLY" else None),
        "runner_up": runner["candidate_id"] if runner else None,
        "value_tradeoffs_for_founder": [r["candidate_id"] for r in tradeoffs],
        "value_of_information": voi,
        "control_point_rule": "while a defensible direct-labour baseline exists, a control point is preferred only "
                              "where, over informative joint samples (ties half), it beats that labour with "
                              "probability at least 0.8 at no greater capital and effort (or no greater spend at a "
                              "declared hourly rate), or Pareto-dominates it; otherwise direct labour stays the "
                              "recommendation; routes with negative monetised value are never defensible",
        "estimate_status": "input_estimates_not_verified_outcomes",
        "authority_created": False, "executes": False,
    }
    report["interventions"] = interventions(report, p)
    report["asset_line"] = asset_line(chosen)
    report["preparable"] = preparable(report)
    report["decision_brief"] = decision_brief(report)
    report["legal_review_packets"] = legal_review_packets(report)
    report["receipt_id"] = digest({k: v for k, v in report.items() if k != "receipt_id"})
    return report


def evaluate_deferred(problem: dict, candidate_id: str) -> dict:
    """The bounded sandbox route for a candidate deferred over the contract ceiling: compile the same problem on
    that candidate's own surfaces only (same seed, same gates, same estimator) and return its row. Pure: it
    executes, records and authorizes nothing."""
    surfaces = {BY_ID[c.split(":")[0]].surface for c in candidate_id.split("+") if c.split(":")[0] in BY_ID}
    if not surfaces:
        raise LeverageRefused(f"{candidate_id} names no library mechanism")
    narrowed = {**problem, "surfaces": [s for s in problem["surfaces"] if s["surface"] in surfaces]}
    report = compile(narrowed)
    row = next((r for r in report["candidates"] if r["candidate_id"] == candidate_id), None)
    if row is None:
        raise LeverageRefused(f"{candidate_id} is not generated on its own surfaces")
    return {"candidate": row, "sandbox_report_receipt": report["receipt_id"], "executes": False,
            "authority_created": False}


def _voi(chosen: dict, runner: dict | None, sims: dict, p: dict, rows: list[dict]) -> dict:
    """Exact sample EVPI over {chosen, rival, do nothing}: an upper bound on what any test can be worth."""
    if runner is None or chosen["candidate_id"] == "do_nothing":
        return {"state": "NO_RIVAL", "evpi_closure": 0.0}
    value = p["constraints"].get("value_per_unit_gap_usd")
    rate = p["constraints"].get("value_per_effort_hour_usd")
    xa, xb = sims[chosen["candidate_id"]], sims[runner["candidate_id"]]
    n = len(xa)
    if value is None:
        evpi = sum(max(a, b) for a, b in zip(xa, xb)) / n - max(sum(xa), sum(xb)) / n
        return {"state": "NOT_MONETISED", "evpi_closure": evpi, "rival": runner["candidate_id"],
                "note": "no value_per_unit_gap_usd declared; information value is in gap units only"}

    def spend(r):
        return r["cost"]["capital_usd"] + (r["cost"]["effort_hours"] * rate if rate is not None else 0.0)

    na = [a * value - spend(chosen) for a in xa]
    nb = [b * value - spend(runner) for b in xb]
    prior = max(sum(na) / n, sum(nb) / n, 0.0)
    evpi = sum(max(a, b, 0.0) for a, b in zip(na, nb)) / n - prior
    best = max(((sum(na) / n, chosen["candidate_id"]), (sum(nb) / n, runner["candidate_id"]), (0.0, "do_nothing")))[1]
    common = {"rival": runner["candidate_id"], "evpi_usd": evpi, "monetised_prior_best": best,
              "monetised_means_usd": {chosen["candidate_id"]: sum(na) / n, runner["candidate_id"]: sum(nb) / n,
                                      "do_nothing": 0.0}}
    staged = next((r for r in rows if r["candidate_id"] == chosen["candidate_id"] + ":staged"
                   and r["eligibility"] == "ELIGIBLE"), None)
    if staged is None:
        why = ("the selected route is itself a staged pilot: acting is the test" if chosen["candidate_id"]
               .endswith(":staged") else "no eligible staged pilot exists for the selected route")
        return {"state": "MONETISED_NO_TEST", **common, "test": None, "test_may_pay": False, "note": why}
    test_cost = spend(staged)
    stride = max(1, n // 400)
    sub_a, sub_b = na[::stride][:400], nb[::stride][:400]
    k = len(sub_a)
    scenarios = [{"probability": 1.0 / k, "best_value": max(a, b, 0.0)} for a, b in zip(sub_a, sub_b)]
    return {"state": "MONETISED", **common, "test": staged["candidate_id"], "test_cost_usd": test_cost,
            "test_may_pay": evpi > test_cost,
            "cognition_request": {"posterior_scenarios": scenarios,
                                  "prior_best_value": max(sum(sub_a) / k, sum(sub_b) / k, 0.0), "cost": test_cost},
            "note": "exact sample EVPI with doing nothing as an action: an upper bound on any test's value. Below the "
                    "test cost it rules the pilot out; above it the pilot may pay, never must. The cognition request "
                    "re-computes the same formula on a stride subsample through the canonical path (an arithmetic "
                    "recomputation with an independent verifier, not an independent model)"}


# ------------------------------------------------------------------ outputs
def interventions(report: dict, p: dict) -> list[dict]:
    """Frontier candidates as institutional-leverage records the existing ranker accepts unchanged."""
    overrides = p.get("mechanism_overrides", {})
    surfaces = {s["surface"]: s for s in p["surfaces"]}
    out = []
    for r in report["candidates"]:
        if r["candidate_id"] == "do_nothing" or r["eligibility"] != "ELIGIBLE" or not r["pareto_frontier"]:
            continue
        parts = [x.split(":")[0] for x in r["candidate_id"].split("+")]
        base_id = parts[0]
        refs = set()
        for part in str(r["surface"]).split("+"):
            refs |= set(surfaces.get(part, {}).get("evidence_refs", []))
            refs |= set((surfaces.get(part, {}).get("consent") or {}).get("evidence_refs", []))
        if r["kind"] == "direct_labor":
            refs |= set(p["direct_labor"]["evidence_refs"])
            refs |= set((p["direct_labor"].get("consent") or {}).get("evidence_refs", []))
            action = {"action_class": "work.perform", "requested_capability": "work.perform",
                      "target": f"bottleneck:{report['bottleneck']['node']}",
                      "consequence_class": r["authority"]["consequence_class"]}
            mech, components = "direct", []
        else:
            components = [{"mechanism_id": pid, "requested_capability": BY_ID[pid].action_class,
                           "target": overrides.get(pid, {}).get("target", f"proposal:{BY_ID[pid].surface}:{r['node']}"),
                           "consequence_class": BY_ID[pid].consequence_class} for pid in parts]
            if len(components) == 1:
                action = {"action_class": components[0]["requested_capability"],
                          "requested_capability": components[0]["requested_capability"],
                          "target": components[0]["target"], "consequence_class": r["authority"]["consequence_class"]}
            else:   # a combination needs every component's capability and target, visible to the Gate
                action = {"action_class": "composite.prepare",
                          "requested_capability": "composite:" + "+".join(c["requested_capability"] for c in components),
                          "target": " + ".join(c["target"] for c in components),
                          "consequence_class": r["authority"]["consequence_class"]}
            mech = "coordination" if r["kind"] == "recombined" else BY_ID[base_id].leverage_mechanism
        applicable = {k for part in parts for k in _evidence_keys(part)}   # the keys _posterior read
        for key, ev in p.get("evidence", {}).items():
            if key in applicable:
                refs |= set(ev["refs"])
        record = {
            "id": r["candidate_id"], "node": r["node"], "mechanism": mech,
            "effect": round(min(1.0, r["estimate"]["effect_at_node"]), 6),
            "confidence": round(r["estimate"]["evidence_weight"], 6),
            "harm": round(max(r["harm_vector"].values()), 6),
            "cost_usd": r["cost"]["capital_usd"], "effort_hours": r["cost"]["effort_hours"],
            "delay_days": r["cost"]["delay_days"],
            "action": {**action, "payload": {"lawful_leverage": {
                "problem_id": report["problem_id"], "harm_vector": r["harm_vector"], "assets": r["assets"],
                "authority_state": r["authority"]["state"],
                "deferred_consequence_class": r["authority"]["deferred_consequence_class"],
                "components": components, "reversibility": r["reversibility"],
                "consent": ([p["direct_labor"].get("consent")] if r["kind"] == "direct_labor" else
                            [(surfaces.get(part, {}).get("consent") or None) for part in str(r["surface"]).split("+")]),
                "estimate": {k: r["estimate"][k] for k in ("mean", "p05", "p95", "p_meaningful")},
                "effect_semantics": "ranker benefit = this route's mean per-cycle closure over the horizon",
                "falsification_flags": r.get("falsification_flags", [])}}},
            "expected_outcome": r["title"], "success_measure": r["falsifier"], "rollback": r["rollback"],
            "counterargument": r["counterargument"], "evidence_refs": sorted(refs)[:32],
        }
        out.append(ranker._validate("intervention", record))
    return out


def asset_line(chosen: dict) -> dict:
    """Section 20: every closed cycle should leave a durable asset; say which, and which are still pending."""
    planned = sorted(set(chosen.get("assets", [])) & set(ASSETS))
    return {"route": chosen["candidate_id"], "planned_assets": planned,
            "pending_until_verified": ["verified_precedent", "evidence"],
            "loop": "advantage -> asset -> capability -> better sensing -> better routing -> stronger intervention "
                    "-> verified result -> stronger asset",
            "state": "PLANNED_NOT_REALISED" if planned else "NO_DURABLE_ASSET"}


def preparable(report: dict) -> list[dict]:
    """What GREG may prepare under authority it already holds: measurement and drafts, never the effect."""
    steps = [{"step": "measure the falsifier baseline at the bottleneck", "consequence_class": "read_only",
              "for": report["selected"]}]
    for r in report["candidates"]:
        if r["candidate_id"] == report["selected"] and r["authority"]["state"] != "NO_AUTHORITY_NEEDED":
            steps.append({"step": f"prepare, do not send: {r['title']}", "consequence_class": "internal_write",
                          "for": r["candidate_id"]})
    return steps


def _label(r: dict) -> str:
    """GREG-authored wording for a route: library titles are reviewed text; problem text stays in evidence."""
    if r["kind"] == "direct_labor":
        return "the declared direct-labour baseline (its description is in the evidence)"
    return r["title"]


def decision_brief(report: dict) -> dict | None:
    """The minimum founder decision as the keyword arguments of ``greg.asks.resource_request``.

    Facts, costed options (one costs nothing), each option's own consequence class, authority and spend,
    uncertainty, and no pressure. Input-derived strings (node ids, descriptions, the objective) appear only in
    ``evidence``, which the ask screen also reads; GREG's prose fields carry only GREG's own words.
    The Foundry never records an ask: GREG's side validates, screens and (on the body) records it.
    """
    chosen = next(r for r in report["candidates"] if r["candidate_id"] == report["selected"])
    held = chosen["authority"]["state"] in ("WITHIN_HELD_AUTHORITY_GATE_REQUIRED", "NO_AUTHORITY_NEEDED")
    if held and not report["value_tradeoffs_for_founder"]:
        return None
    by_id = {r["candidate_id"]: r for r in report["candidates"] if r["eligibility"] == "ELIGIBLE"}
    alts = [cid for cid in [report["selected"], report.get("runner_up"), *report["value_tradeoffs_for_founder"][:3],
                            "direct_labor"] if cid and cid in by_id and cid != "do_nothing"]
    options = []
    for cid in dict.fromkeys(alts):
        r = by_id[cid]
        a = r["authority"]
        options.append({"option": f"{cid}: {_label(r)}",
                        "cost": f"${r['cost']['capital_usd']:.0f} capital, {r['cost']['effort_hours']:.0f} effort hours,"
                                f" {r['cost']['founder_attention_hours']:.1f} founder hours; consequence class "
                                f"{a['consequence_class']}"
                                + (f" now and {a['deferred_consequence_class']} at the trigger"
                                   if a["deferred_consequence_class"] else "")
                                + f"; authority {a['state']}",
                        "expected_effect": f"cumulative gap closure {r['estimate']['p05']:.3f} to "
                                           f"{r['estimate']['p95']:.3f} (p05 to p95), mean {r['estimate']['mean']:.3f}, "
                                           f"probability of a meaningful closure {r['estimate']['p_meaningful']:.2f}",
                        "consequence_class": a["consequence_class"],
                        "deferred_consequence_class": a["deferred_consequence_class"], "authority_state": a["state"],
                        "spend_usd": r["cost"]["capital_usd"]})
    options.append({"option": "do_nothing: retain the current state",
                    "cost": f"none; the bottleneck stays at gap {report['bottleneck']['gap']:.2f}",
                    "expected_effect": "no change at the bottleneck", "consequence_class": "read_only",
                    "authority_state": "NO_AUTHORITY_NEEDED", "spend_usd": 0.0})
    e = chosen["estimate"]
    a = chosen["authority"]
    if not held:
        missing = a["deferred_consequence_class"] if a["state"] == "PREPARABLE_NOW_FOUNDER_DECISION_AT_TRIGGER" \
            else a["consequence_class"]
        why = (f"the bottleneck named in the evidence is the largest evidenced gap reaching the outcome; the "
               f"selected route needs consequence class {missing}"
               + (" when its trigger occurs" if a["state"] == "PREPARABLE_NOW_FOUNDER_DECISION_AT_TRIGGER" else "")
               + ", which this objective does not hold")
    else:
        why = (f"the bottleneck named in the evidence is the largest evidenced gap reaching the outcome; no route "
               f"dominates the others, so choosing among {len(report['value_tradeoffs_for_founder'])} trade-offs is "
               f"a value judgment")
    return dict(
        request_id=f"leverage-{report['problem_id']}"[:96], kind="leverage_route", resource="mandate",
        why_now=why,
        recommendation=f"{chosen['candidate_id']}: {_label(chosen)} ({report['selection_rule']})",
        evidence={"objective": report["objective"], "bottleneck": report["bottleneck"], "estimate": e,
                  "selected_title": chosen["title"], "harm_vector": chosen["harm_vector"],
                  "vs_direct_labor": chosen.get("vs_direct_labor"),
                  "monetised_mean_usd": chosen.get("monetised_mean_usd"),
                  "falsification_flags": chosen.get("falsification_flags", []), "value_of_information": {
                      k: v for k, v in report["value_of_information"].items() if k != "cognition_request"}},
        options=options,
        expected_effect=f"mean cumulative gap closure {e['mean']:.3f} over {report['horizon_cycles']} cycles; "
                        f"probability of a meaningful closure {e['p_meaningful']:.2f}",
        uncertainty=f"estimates rest on {e['evidence_trials']} observed trials in the weakest channel "
                    f"({e['evidence_basis']}); path support {e['path_support']:.2f}; with effects halved the "
                    f"probability of a meaningful closure is {e['pessimistic_p_meaningful']:.2f}",
        authority_requested={"consequence_class": a["consequence_class"],
                             "deferred_consequence_class": a["deferred_consequence_class"],
                             "spend": (f"up to ${chosen['cost']['capital_usd']:.0f} for the recommended route only"
                                       if chosen["cost"]["capital_usd"] else "none"),
                             "other_options": "each option states its own consequence class, authority and spend; "
                                              "choosing it asks for that, not for this",
                             "scope": "the objective in the evidence; through the existing Gate only"},
        consequence_of_no_response="nothing executes; preparable steps stay prepared and unsent; the question "
                                   "returns only if the bottleneck or the evidence changes",
        created_at=report["as_of"], falsifier=chosen["falsifier"], rollback=chosen["rollback"])


VARIANT_SUFFIXES = (":staged", ":on_trigger", ":consented")


def base_candidate_id(candidate_id: str | None) -> str:
    """Strip only known lawful_leverage mutation variant suffixes (never arbitrary ':' prefixes)."""
    if not isinstance(candidate_id, str):
        return ""
    cur = candidate_id
    changed = True
    while changed:
        changed = False
        for suffix in VARIANT_SUFFIXES:
            if cur.endswith(suffix):
                cur = cur[: -len(suffix)]
                changed = True
                break
    return cur


def legal_review_packets(report: dict) -> list[dict]:
    """One review request per eligible accountability channel, as ``greg.asks.resource_request`` keyword arguments
    for a licensed professional: what basis, access, evidence quality and authorization the channel needs. A channel
    eligible only in a variant (its staged form fits a budget the whole does not) is asked about in that form. The
    Foundry establishes none of them, and no packet asserts legality. Refusing costs nothing; it never limits any
    person's own right to report to an authority."""
    packets, asked = [], {}
    for r in report["candidates"]:
        if r["authority"]["state"] == "LEGAL_BASIS_REVIEW_REQUIRED" and r["eligibility"] == "ELIGIBLE":
            name = r["candidate_id"]
            base = base_candidate_id(name)
            key = (r["authority"]["legal_channel"], base)
            best = asked.setdefault(key, r)
            if name == base or (best["candidate_id"] != base_candidate_id(best["candidate_id"]) and name == report["selected"]):
                asked[key] = r
    for r in asked.values():
        channel = r["authority"]["legal_channel"]
        needs = LEGAL_CHANNELS[channel]
        packets.append(dict(
            request_id=f"legal-{report['problem_id']}-{r['candidate_id']}"[:96], kind="legal_basis_review",
            resource="professional",
            why_now=f"the {channel.replace('_', ' ')} channel was generated at the evidenced bottleneck and has no "
                    "lawful basis established by a person",
            recommendation="have counsel establish, or rule out, a lawful basis for this channel before anything "
                           "beyond preparation",
            evidence={"candidate": r["candidate_id"], "channel": channel, "requirements": needs,
                      "bottleneck": report["bottleneck"], "harm_vector": r["harm_vector"],
                      "evidence_basis": r["estimate"]["evidence_basis"], "problem_receipt": report.get("receipt_id")},
            options=[{"option": f"{r['candidate_id']}: ask counsel to review this channel",
                      "cost": "counsel's fee, set by counsel; founder attention to read the opinion",
                      "expected_effect": "a written statement of whether, and under what conditions, the channel "
                                         "has a lawful basis"},
                     {"option": "no review now",
                      "cost": "none; the channel stays prepared and unused",
                      "expected_effect": "nothing is sent through this channel; anyone's own reporting rights "
                                         "are unchanged"}],
            expected_effect="a human-established lawful basis, or a recorded finding that none exists",
            uncertainty="the Foundry has not assessed legality; its estimate for this channel is "
                        f"{r['estimate']['evidence_basis']}",
            authority_requested={"consequence_class": "external_contact", "spend": "counsel's fee only, if approved",
                                 "scope": "legal review of one channel; no submission or publication",
                                 "execution": "none: after review, a founder-signed decision and the Gate"},
            consequence_of_no_response="nothing is sent through this channel; the preserved record is unchanged",
            created_at=report["as_of"]))
    return packets


def mechanism_card() -> list[dict]:
    """The reviewed library as data (for review, tests and the founder): no hidden templates."""
    return [{**asdict(m), "harm": dict(m.harm)} for m in LIBRARY]


# ------------------------------------------------------------------ Wave 3: CollateralVector & mission entrypoint
from greg.cognition.protection import (  # noqa: E402
    REVIEW_ORDER_RULE as _VICTIM_REVIEW_ORDER_RULE,
    VICTIM_DIMENSIONS as _VICTIM_DIMENSIONS,
    victim_exposure as _victim_exposure,
)

COLLATERAL_DIMENSIONS: tuple[str, ...] = tuple(dict.fromkeys((*HARM, *_VICTIM_DIMENSIONS)))


def _norm_collateral_val(value: object, dim: str) -> tuple[float, bool]:
    """Normalize one collateral coordinate: ``None`` (unmeasured) maps to worst-case ``1.0``."""
    if value is None:
        return 1.0, True
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise LeverageRefused(f"collateral dimension {dim!r} must be None or a finite number in [0, 1]")
    v = float(value)
    if not 0.0 <= v <= 1.0:
        raise LeverageRefused(f"collateral dimension {dim!r} out of [0, 1]: {v}")
    return v, False


@dataclass(frozen=True)
class CollateralVector:
    """Unified multi-dimensional harm & victim-exposure vector (unmeasured/``None`` -> ``1.0``).

    Unifies ``foundry.lawful_leverage.HARM`` and ``greg.cognition.protection.VICTIM_DIMENSIONS``
    (11 unique dimensions) while preserving ``authority_created=False``.
    """

    third_party: float = 1.0
    privacy: float = 1.0
    dependency_capture: float = 1.0
    tail: float = 1.0
    participant_burden: float = 1.0
    physical: float = 1.0
    disclosure: float = 1.0
    reputation: float = 1.0
    financial: float = 1.0
    rights: float = 1.0
    irreversibility: float = 1.0
    unmeasured: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        unmeasured = list(self.unmeasured)
        for dim in COLLATERAL_DIMENSIONS:
            raw = getattr(self, dim)
            norm, was_none = _norm_collateral_val(raw, dim)
            object.__setattr__(self, dim, norm)
            if was_none and dim not in unmeasured:
                unmeasured.append(dim)
        object.__setattr__(self, "unmeasured", tuple(d for d in COLLATERAL_DIMENSIONS if d in unmeasured))

    @classmethod
    def from_mapping(cls, values: dict | None = None) -> "CollateralVector":
        """Build from a mapping; every missing or ``None`` dimension counts as worst-case ``1.0``."""
        src = dict(values or {})
        kwargs: dict[str, float] = {}
        unmeasured: list[str] = []
        for dim in COLLATERAL_DIMENSIONS:
            if dim not in src or src[dim] is None:
                kwargs[dim] = 1.0
                unmeasured.append(dim)
            else:
                norm, was_none = _norm_collateral_val(src[dim], dim)
                kwargs[dim] = norm
                if was_none:
                    unmeasured.append(dim)
        return cls(**kwargs, unmeasured=tuple(unmeasured))

    @classmethod
    def from_candidate(
        cls,
        harm_vector: dict | None,
        consequences: dict | None = None,
    ) -> "CollateralVector":
        """Unify a candidate's ``HARM`` dict with a ``protection.VICTIM_DIMENSIONS`` dict.

        Any missing or ``None`` victim dimension counts as ``1.0`` matching
        ``greg.cognition.protection.victim_exposure()``. For shared dimension ``privacy``,
        the conservative maximum is kept (or ``1.0`` if either supplied value is ``None``).
        """
        hv = dict(harm_vector or {})
        cv = dict(consequences or {})
        merged: dict[str, float] = {}
        unmeasured: list[str] = []
        for dim in COLLATERAL_DIMENSIONS:
            in_h = dim in hv
            in_c = dim in cv
            if dim == "privacy":
                vals: list[float] = []
                if in_h:
                    h_val, h_none = _norm_collateral_val(hv[dim], dim)
                    vals.append(h_val)
                    if h_none:
                        unmeasured.append(dim)
                if in_c:
                    c_val, c_none = _norm_collateral_val(cv[dim], dim)
                    vals.append(c_val)
                    if c_none and dim not in unmeasured:
                        unmeasured.append(dim)
                if not vals:
                    merged[dim] = 1.0
                    unmeasured.append(dim)
                else:
                    merged[dim] = max(vals)
            elif dim in _VICTIM_DIMENSIONS:
                if not in_c or cv[dim] is None:
                    merged[dim] = 1.0
                    unmeasured.append(dim)
                else:
                    val, _ = _norm_collateral_val(cv[dim], dim)
                    merged[dim] = val
            else:
                if not in_h or hv[dim] is None:
                    merged[dim] = 1.0
                    unmeasured.append(dim)
                else:
                    val, _ = _norm_collateral_val(hv[dim], dim)
                    merged[dim] = val
        return cls(**merged, unmeasured=tuple(unmeasured))

    def to_dict(self) -> dict[str, float]:
        return {dim: float(getattr(self, dim)) for dim in COLLATERAL_DIMENSIONS}

    def harm_dict(self) -> dict[str, float]:
        return {dim: float(getattr(self, dim)) for dim in HARM}

    def victim_dict(self) -> dict[str, float]:
        return {dim: float(getattr(self, dim)) for dim in _VICTIM_DIMENSIONS}

    def victim_exposure(self) -> float:
        return _victim_exposure(self.victim_dict())

    def harm_exposure(self) -> float:
        return max(self.harm_dict().values())

    def max_exposure(self) -> float:
        return max(self.to_dict().values())

    def union(self, other: "CollateralVector") -> "CollateralVector":
        """Combine independent collateral channels (``participant_burden`` additive capped at 1)."""
        out: dict[str, float] = {}
        for dim in COLLATERAL_DIMENSIONS:
            a, b = float(getattr(self, dim)), float(getattr(other, dim))
            if dim == "participant_burden":
                out[dim] = min(1.0, a + b)
            else:
                out[dim] = 1.0 - (1.0 - a) * (1.0 - b)
        unmeasured = tuple(dict.fromkeys((*self.unmeasured, *other.unmeasured)))
        return CollateralVector(**out, unmeasured=unmeasured)

    def breaches(self, limits: dict[str, float]) -> list[str]:
        """Return dimensions exceeding supplied ceilings (``limits`` cannot omit checking unmeasured=1.0)."""
        bad = []
        for dim, cap in sorted(limits.items()):
            if dim in COLLATERAL_DIMENSIONS:
                norm_cap, _ = _norm_collateral_val(cap, dim)
                if float(getattr(self, dim)) > norm_cap:
                    bad.append(f"REJECTED_COLLATERAL:{dim}")
        return bad


def _tightened_collateral_ceilings(overrides: dict[str, float] | None) -> dict[str, float]:
    """Allow callers to tighten ``DEFAULT_CEILING``; refuse loosening any ``HARM`` dimension."""
    base = dict(DEFAULT_CEILING)
    for dim, val in (overrides or {}).items():
        if dim not in COLLATERAL_DIMENSIONS:
            raise LeverageRefused(f"unknown collateral ceiling dimension {dim!r}")
        norm, was_none = _norm_collateral_val(val, dim)
        if was_none:
            raise LeverageRefused(f"collateral ceiling for {dim!r} cannot be None")
        if dim in base and norm > base[dim]:
            raise LeverageRefused(f"collateral ceiling for {dim!r} cannot loosen DEFAULT_CEILING ({base[dim]})")
        base[dim] = min(base[dim], norm) if dim in base else norm
    return base


def compile_for_mission(
    problem: dict,
    *,
    mission_id: str,
    consequences_by_candidate: dict[str, dict] | None = None,
    default_consequences: dict | None = None,
    collateral_ceilings: dict[str, float] | None = None,
    private_secrets: tuple[str, ...] | list[str] = (),
) -> dict:
    """Mission-callable Lawful Leverage entrypoint with explicit ``CollateralVector`` review order.

    Pure evaluation wrapper around ``compile()``: executes nothing, widens no authority,
    and preserves ``authority_created=False``.
    """
    if not isinstance(mission_id, str) or not mission_id.strip():
        raise LeverageRefused("mission_id must be a non-empty string")
    report = compile(problem)
    cons_map = dict(consequences_by_candidate or {})
    limits = _tightened_collateral_ceilings(collateral_ceilings)

    collateral_vectors: dict[str, dict] = {}
    collateral_breaches: dict[str, list[str]] = {}
    sortable: list[tuple[bool, float, float, int, str]] = []
    for idx, row in enumerate(report["candidates"]):
        cid = row["candidate_id"]
        base_id = base_candidate_id(cid)
        cons = cons_map.get(cid, cons_map.get(base_id, default_consequences))
        cv = CollateralVector.from_candidate(row.get("harm_vector"), cons)
        breached = cv.breaches(limits)
        blocked = row["eligibility"] != "ELIGIBLE" or bool(breached)
        collateral_vectors[cid] = {
            "vector": cv.to_dict(),
            "unmeasured": list(cv.unmeasured),
            "victim_exposure": cv.victim_exposure(),
            "harm_exposure": cv.harm_exposure(),
            "max_exposure": cv.max_exposure(),
            "breached": breached,
        }
        if breached:
            collateral_breaches[cid] = breached
        sortable.append((blocked, cv.victim_exposure(), cv.max_exposure(), idx, cid))

    sortable.sort()
    selected = report["selected"]
    out = {
        "mission_id": mission_id,
        "schema": VERSION,
        "report": report,
        "selected": selected,
        "selected_base_id": base_candidate_id(selected),
        "collateral_dimensions": list(COLLATERAL_DIMENSIONS),
        "collateral_vectors": collateral_vectors,
        "selected_collateral_vector": collateral_vectors[selected],
        "collateral_breaches": collateral_breaches,
        "collateral_review_order": [cid for *_, cid in sortable],
        "review_order_rule": _VICTIM_REVIEW_ORDER_RULE,
        "authority_created": False,
        "executes": False,
    }
    if private_secrets:
        from greg.cognition.epistemic_tom import assert_no_private_leak

        assert_no_private_leak(out, private_secrets, context=f"lawful_leverage:{mission_id}")
    return out

