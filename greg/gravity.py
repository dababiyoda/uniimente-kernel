"""Goal Gravity: one turn of persistent pressure toward a founder-authorized goal, on GREG's existing paths.

Founder directive 2026-10-07, section 19. The loop it implements toward:

    founder-authorized goal -> Backcast GPS (greg.path: active node, gate, Single Bottleneck Metric)
      -> persistent sensing (a typed, dated situation: evidence, never authority)
      -> Competency Compiler (cognition.reason "compile": which intelligence decides "test first or act")
      -> Lawful Leverage Foundry (foundry.lawful_leverage: generate, mutate, recombine, hard-filter,
         estimate, falsify, compare)
      -> institutional-leverage ranker (egregore.leverage: CandidateProposals for the existing Gate)
      -> law / rights / evidence / authority triage:
           EXECUTE_THROUGH_GATE  route inside authority the objective already holds; the proposal still
                                 goes to the existing Gate, and nothing here submits or executes it
           PREPARE               read-only and internal preparation under held authority
           FOUNDER_DECISION      one greg.asks ask: facts, costed options (one costs nothing), no pressure
           HOLD                  no defensible route: retain the current state
      -> receipt; the asset the cycle should leave; the next bottleneck.

Dormant (founder-paused) goals stay preserved: a situation naming a paused or blocked mission yields a wake proposal
(the founder's lifecycle decision), never an automatic resume. The objective is option density (earlier
sight, prepared resources, lawful timing), never a claim of controlling luck. This module writes no
ledger event, executes nothing, contacts no one, spends nothing and creates no authority.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib

from egregore.contracts import ContractError, SignalEnvelope, digest
from egregore.leverage import propose_institutional_leverage
from foundry import lawful_leverage, leverage_attack
from greg import asks
from greg import path as backcast

SCHEMA = "greg-goal-gravity/0.1"
DEFAULT_MAX_AGE = 7 * 86400
MAX_AGE_CEILING = 31_536_000          # the institutional-leverage ranker's own bound (365 days)
CLOCK_SKEW = timedelta(minutes=5)
MAX_CHANNELS = 8
MAX_SITUATION_BYTES = 262_144
SITUATION_FIELDS = {"situation_id", "goal", "source", "observed_at", "leverage_problem", "max_evidence_age_seconds",
                    "community_channels"}


class GravityError(ValueError):
    """A malformed situation, or GREG's own wording failed the ask screen. Nothing is recorded."""


def digest_bytes(raw: bytes) -> str:
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def _instant(value: str) -> datetime:
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise GravityError("timestamps must be ISO 8601") from exc
    if moment.tzinfo is None:
        raise GravityError("timestamps need a timezone")
    return moment


def _utcnow() -> datetime:
    """The trusted clock. A situation's own timestamps are sensed input and never decide expiry or freshness."""
    return datetime.now(timezone.utc)


def decision_instant(situation: dict, now: datetime | None = None) -> datetime:
    """When the decision is judged: the later of the trusted clock and the situation's declared as_of, so a
    backdated situation can neither revive an expired light cone nor make old evidence look fresh."""
    return max(now or _utcnow(), _instant(situation["leverage_problem"]["as_of"]))


def validate(situation: dict, now: datetime | None = None) -> dict:
    if not isinstance(situation, dict) or set(situation) - SITUATION_FIELDS:
        raise GravityError(f"a situation takes only {sorted(SITUATION_FIELDS)}")
    for key in ("situation_id", "source", "observed_at"):
        if not isinstance(situation.get(key), str) or not situation[key].strip():
            raise GravityError(f"situation.{key} is required text")
    goal = situation.get("goal")
    if not isinstance(goal, dict) or not isinstance(goal.get("statement"), str) or not goal["statement"].strip() \
            or set(goal) - {"statement", "mission_id", "founder_expression"}:
        raise GravityError("situation.goal needs a statement (optionally mission_id, founder_expression)")
    if not isinstance(situation.get("leverage_problem"), dict):
        raise GravityError("situation.leverage_problem is required")
    observed, as_of = _instant(situation["observed_at"]), _instant(situation["leverage_problem"].get("as_of", ""))
    if observed > as_of:
        raise GravityError("a situation cannot be observed after the decision time it informs")
    clock = now or _utcnow()
    if observed > clock + CLOCK_SKEW:
        raise GravityError("a situation cannot be observed in the future of the trusted clock")
    channels = situation.get("community_channels", [])
    if not isinstance(channels, list) or len(channels) > MAX_CHANNELS or len(set(map(str, channels))) != len(channels) \
            or not all(isinstance(c, str) and c.strip() for c in channels):
        raise GravityError(f"situation.community_channels is a list of at most {MAX_CHANNELS} distinct channel names")
    max_age = situation.get("max_evidence_age_seconds", DEFAULT_MAX_AGE)
    if isinstance(max_age, bool) or not isinstance(max_age, (int, float)) or not float(max_age).is_integer() \
            or not 0 < max_age <= MAX_AGE_CEILING:
        raise GravityError("situation.max_evidence_age_seconds is a positive whole number of seconds, at most 365 days")
    situation = {**situation, "max_evidence_age_seconds": int(max_age)} if "max_evidence_age_seconds" in situation \
        else situation
    if (decision_instant(situation, clock) - observed).total_seconds() > max_age:
        # The ranker refuses stale evidence; the founder must not be asked to decide on it either.
        raise GravityError("the situation is older than max_evidence_age_seconds at the decision time; sense again")
    return situation


LABELS = {"paused": "founder-paused missions (a signed LIFECYCLE pause); only the founder resumes them",
          "dormant": "the #158 contract's name for the same founder-paused missions, preserved for existing "
                     "readers in the 'dormant' list, wake.was and named_mission_state; 'paused' (wake.was_label, "
                     "named_mission_label) is the unambiguous label, because in egregore Goal Gravity 'dormant' "
                     "means a sleeping, wakeable goal, which a founder-paused mission is not"}
LEGACY = {"paused": "dormant"}   # label -> the preserved #158 value


def _goals(journal, mission_id: str | None) -> dict:
    """Active, founder-paused and blocked missions from the canonical journal; read-only.

    The #158 contract is preserved: founder-paused missions are listed under ``dormant`` and reported as
    ``dormant`` in ``wake.was`` and ``named_mission_state``. The label ``paused`` is added alongside (the
    ``paused`` list, ``wake.was_label``, ``named_mission_label``), because in egregore Goal Gravity
    ``dormant`` means a sleeping goal that evidence may wake."""
    if journal is None:
        return {"source": "no body ledger here", "active": [], "paused": [], "dormant": [], "blocked": [],
                "wake": None, "labels": LABELS}
    from greg.missions import MissionBook
    book = MissionBook(journal)
    rows = {"active": [], "paused": [], "blocked": []}
    for mid, m in sorted(book.missions.items()):
        if m.status != "ACTIVE":
            continue
        key = "paused" if m.paused else "blocked" if m.blocker else "active"
        rows[key].append({"mission_id": mid, "blocker": m.blocker, "rung": m.rung})
    wake = None
    if mission_id:
        state = next((k for k, v in rows.items() for r in v if r["mission_id"] == mission_id), None)
        if state in ("paused", "blocked"):
            wake = {"mission_id": mission_id, "was": LEGACY.get(state, state), "was_label": state,
                    "proposal": "the situation bears on this goal; resuming it is the founder's signed lifecycle "
                                "decision", "automatic_resume": False}
        rows["named_mission_state"] = LEGACY.get(state, state) if state else "UNKNOWN_TO_THIS_LEDGER"
        rows["named_mission_label"] = state or "UNKNOWN_TO_THIS_LEDGER"
    return {"source": "greg.missions.MissionBook projection", **rows, "dormant": rows["paused"], "wake": wake,
            "labels": LABELS}


CLASS_ORDER = lawful_leverage.CONSEQUENCE
UNSIGNED_HELD = ("read_only",)   # without a founder-signed mission, a sensed situation holds no more than reading


def signed_authority(journal, mission_id: str | None, at: str | None = None) -> dict:
    """The authority a founder signed for this goal: the named mission's light cone, or read-only.

    A paused mission lends nothing (the pause is the founder's decision), and neither does a cone whose
    horizon has passed at the decision time ``at``; omitted, ``at`` is the trusted clock now, as in
    ``LightCone.admits``."""
    if journal is not None and mission_id:
        from greg.missions import MissionBook
        m = MissionBook(journal).missions.get(mission_id)
        if m is not None and m.status == "ACTIVE" and m.paused:
            return {"source": f"mission {mission_id} is paused: read-only", "held": list(UNSIGNED_HELD),
                    "budget_usd": 0.0}
        moment = _instant(at) if at is not None else _utcnow()
        if m is not None and m.status == "ACTIVE" and moment >= _instant(m.spec["light_cone"]["horizon"]):
            return {"source": f"mission {mission_id} light cone expired: read-only", "held": list(UNSIGNED_HELD),
                    "budget_usd": 0.0}
        if m is not None and m.status == "ACTIVE":
            cone = m.spec["light_cone"]
            ceiling = CLASS_ORDER.index(cone["max_consequence_class"])
            return {"source": f"signed mission {mission_id} light cone",
                    "held": [c for c in CLASS_ORDER[:ceiling + 1] if c != "irreversible"],
                    "budget_usd": float(cone.get("budget_usd", 0.0))}
    return {"source": "no signed mission: read-only", "held": list(UNSIGNED_HELD), "budget_usd": None}


def _clamped(problem: dict, signed: dict) -> dict:
    """A sensed situation may narrow authority, never widen it: held = declared AND signed; budget capped."""
    c = dict(problem["constraints"])
    c["held_authority"] = [x for x in c["held_authority"] if x in signed["held"]]
    if signed["budget_usd"] is not None:
        c["budget_usd"] = min(c["budget_usd"], signed["budget_usd"])
    return {**problem, "constraints": c}


def _signal(situation: dict, report: dict) -> SignalEnvelope:
    # Only Foundry-filtered interventions reach the ranker: a sensed map's own interventions never bypass
    # the hard eligibility gates.
    model = situation["leverage_problem"]["institutional_map"]
    interventions = report["interventions"]
    refs = set()
    for kind in ("nodes", "links"):
        for record in model.get(kind, []):
            refs |= set(record["evidence_refs"])
    for record in interventions:
        refs |= set(record["evidence_refs"])
        for claim in record.get("narrative", {}).get("claims", ()):
            refs |= set(claim["evidence_refs"])
    return SignalEnvelope.build(source=situation["source"], source_event_id=situation["situation_id"],
                                observed_at=situation["observed_at"],
                                payload={"institutional_map": {**model, "interventions": interventions}},
                                evidence_refs=sorted(refs))


def _rank(situation: dict, report: dict) -> dict:
    problem = situation["leverage_problem"]
    context = {"institutional_leverage": {
        "objective": problem["objective"], "outcome_node": problem["outcome_node"], "as_of": problem["as_of"],
        "max_evidence_age_seconds": situation.get("max_evidence_age_seconds", DEFAULT_MAX_AGE),
        "budget_usd": problem["constraints"]["budget_usd"], "max_candidates": 3}}
    try:
        proposals = propose_institutional_leverage((_signal(situation, report),), context)
    except ContractError as exc:
        return {"state": "NO_VIABLE_ROUTE", "reason": str(exc), "proposals": []}
    rows = []
    for rank, p in enumerate(proposals, start=1):
        trace = p.payload["institutional_leverage"]
        rows.append({"rank": rank, "candidate_proposal_id": p.candidate_id,
                     "intervention_id": trace["route"]["intervention_id"], "action_class": p.action_class,
                     "target": p.target, "consequence_class": p.consequence_class,
                     "execution_authority": p.execution_authority, "score": trace["route"]["score"]})
    return {"state": "PROPOSED_FOR_GATE", "proposals": rows,
            "note": "CandidateProposals for the existing Consequence Gate; not submitted, not executed"}


class _ReadOnlyJournal:
    """The canonical journal for reading only. Goal Gravity writes no ledger event; handing the compiler this view
    (replay and ledger, no ``record``) makes any ask it would record come back prepared instead."""

    def __init__(self, journal):
        self._journal = journal
        self.ledger = getattr(journal, "ledger", None)

    def replay(self, prefix=""):
        return self._journal.replay(prefix)


def _voi(report: dict, registry, journal) -> dict:
    """Ask the Mind (Competency Compiler) whether to test before acting, through the one cognition path."""
    voi = report["value_of_information"]
    if voi.get("state") != "MONETISED":
        return {"state": "NOT_ROUTED", "reason": voi.get("state")}
    from greg.cognition.compiler import run
    from greg.cognition.cortex import registry_view
    registry = registry if registry is not None else registry_view(journal)
    journal = _ReadOnlyJournal(journal) if journal is not None else None
    test = next(r for r in report["candidates"] if r["candidate_id"] == voi["test"])
    receipt = run({"problem_id": f"{report['problem_id']}-voi"[:96], "compile": {
        "geometry": {"geometry": "strategic", "decision_type": "act_or_test", "uncertainty_structure": "posterior",
                     "consequence_class": test["authority"]["consequence_class"],
                     "reversibility": test["reversibility"],
                     "objective": "value of the staged pilot before committing the route"},
        "data": voi["cognition_request"], "evidence_refs": [report["receipt_id"]]}},
        registry=registry, journal=journal)
    out = {"state": receipt["state"], "method": receipt["method_or_composition_selected"],
           "receipt_id": receipt["receipt_id"], "result": receipt["result"],
           "requirements": receipt["requirements"], "abstentions": receipt["abstentions"]}
    attach = receipt.get("founder_attach_ask") or {}
    if attach.get("state") == "PREPARED_NOT_RECORDED":
        out["attach_ask_prepared"] = {"request_id": attach.get("request_id"), "kind": attach.get("kind"),
                                      "state": "PREPARED_NOT_RECORDED",
                                      "note": "the turn records nothing; the compiler records it when run on the body"}
    if receipt["state"] in ("ANSWERED", "WORLD_UNVERIFIED") and isinstance(receipt["result"], dict):
        # WORLD_UNVERIFIED is the canonical path's conditional result for a high-consequence geometry: the
        # arithmetic is checked; the world assumptions and the consequence authority are not
        out["conditional"] = receipt["state"] == "WORLD_UNVERIFIED"
        out["recomputation"] = {
            "consistent": bool(receipt["result"]["acquire"]) == bool(voi["test_may_pay"]),
            "nature": "the same EVPI arithmetic re-computed on a stride subsample through the canonical cognition "
                      "path with an independent verifier; it checks the arithmetic, not the model"}
    elif receipt["state"] == "CAPABILITY_DEFICIT":
        out["meaning"] = ("the value-of-information intelligence is registered but not attached on this body; "
                          "attaching it is the founder's decision; the Foundry's banded estimate stands "
                          "uncorroborated")
    return out


def _measured_trust(journal) -> dict:
    """What GREG's own record says about trusting its predictions this turn: forecast calibration from receipt-
    bound realizations, settled competence, and the forecasts still waiting for a realization (what the founder or
    a sensor can report). Read-only; a MISCALIBRATED or unmeasured forecaster is shown, never hidden."""
    if journal is None or getattr(journal, "ledger", None) is None:
        return {"source": "no body ledger here: no retained receipts to measure", "forecast_calibration": "unmeasured",
                "settled_outcomes": 0}
    from greg.cognition.settlement import awaiting_realization, community_outcome_claims, competence, \
        decisions_to_recheck, outcome_calibration
    calibration = outcome_calibration(journal)
    by_method = {}
    for row in calibration.get("levels", []):
        key = f"{row['method']}@{row['method_version']}"
        states = by_method.setdefault(key, set())
        states.add(row["state"])
    rows = competence(journal)
    # a conflicted construction claim is listed beside what awaits a report, but no further report settles it
    waiting = awaiting_realization(journal)
    conflicted = sum(1 for row in waiting if row.get("kind") == "objective_conflict")
    from greg.cognition.disclosure import contested_receipts
    return {"source": "greg.cognition.settlement over the canonical journal",
            "forecast_calibration": calibration["verdict"], "forecasts_scored": calibration["n"],
            "per_method": {k: ("MISCALIBRATED" if "MISCALIBRATED" in v else "INSUFFICIENT_EVIDENCE"
                               if "INSUFFICIENT_EVIDENCE" in v else "CALIBRATED") for k, v in sorted(by_method.items())},
            "conflicting_realizations": len(calibration.get("conflicts", [])),
            "awaiting_realization": len(waiting) - conflicted,
            "conflicting_construction_claims": conflicted,
            # disputes whose resolution can change a settled-outcome selection, and decisions made on evidence a
            # founder-signed resolution later rejected: work the founder can act on, never acted on here
            "disputes_to_investigate": sum(1 for row in waiting if row.get("kind") == "objective_conflict"
                                           and row.get("priority") == "investigate"),
            # of those disputes, the ones an attached read-only observer can decide: a bounded verification mission
            # is prepared for the founder to sign; it runs nothing here
            "verifications_prepared": sum(1 for row in waiting if row.get("kind") == "objective_conflict"
                                          and "prepared_verification" in row),
            "decisions_to_recheck": len(decisions_to_recheck(journal)),
            # community outcome claims that contradict the record with enough independent support (section 42):
            # each names the deciding observation; none moves competence until a signed settlement does
            "community_challenges": sum(1 for row in community_outcome_claims(journal)["claims"]
                                        if "challenge" in row),
            "settled_outcomes": sum(r["count"] for r in rows.values()),
            "settled_correct": sum(r["correct"] for r in rows.values()),
            # receipts whose committed claims an outside actor's response to an evidence package contests, claim by
            # claim (SG-A42); a contest is not a refutation and moves nothing
            "contested_receipts": len(contested_receipts(journal)),
            "note": "competence and calibration are evidence about methods, never authority"}


def _community(journal, channels) -> dict:
    """What the community said on the channels a situation names, as typed evidence (section 23), or that there is no
    intake to read. It is shown and counted; by its own rule it changes no route, priority or authority."""
    if not channels:
        return {"state": "NOT_ASKED", "channels": []}
    if journal is None:
        return {"state": "NO_BODY_LEDGER", "channels": []}
    from greg import dataplane
    rows = [dataplane.community_evidence(journal, channel) for channel in channels]
    return {"state": "READ" if any(r["items"] for r in rows) else "NO_ITEMS", "channels": rows}


def _community_counts(community: dict) -> list[dict]:
    """The part a founder ask may carry: counts only. A stranger's words never enter GREG's question."""
    return [{"channel": r["channel"], "items": r["items"], "distinct_claims": r["distinct_claims"],
             "claims_by_kind": {k: len(v["claims"]) for k, v in sorted(r["by_kind"].items())},
             "suspected_campaigns": len(r["coordination_flags"])} for r in community["channels"] if r["items"]]


def _metrics(journal) -> dict:
    """The Mind's and the body's metrics, each measured by its own owner and never combined (section 27)."""
    from greg.metrics import vepmc
    from greg.mission_control import vpl
    mind, body = vpl(), vepmc(journal) if getattr(journal, "ledger", None) is not None else None
    return {"mind": {"metric": "VPL (Verified Polyintelligence Lift)", "value": mind["VPL"],
                     "families": mind["families"], "stale_lifts": len(mind["stale_lifts"])},
            "body": {"metric": "VEPMC (embodied mission closure)",
                     "value": body["founder_tier_count"] if body else None,
                     **({"structural_candidates": body["structural_candidate_count"],
                         "evidence_level": body["evidence_level"]} if body else {"missing": "no body ledger here"})},
            "combined": None}


def _margins(problem: dict, chosen: dict, candidates: list) -> dict:
    """How far the selected route, and every eligible route that harms anyone, stays inside each hard harm ceiling:
    the frontier may be approached, never crossed. Harm stays a vector; no total is computed."""
    ceiling = lawful_leverage.ceilings(problem)

    def margin(row):
        return {d: round(ceiling[d] - row["harm_vector"].get(d, 0.0), 6) for d in ceiling}
    return {"harm_vector": chosen["harm_vector"], "harm_ceiling": ceiling, "harm_margin": margin(chosen),
            "eligible_routes_with_harm": {r["candidate_id"]: {"harm_vector": r["harm_vector"], "harm_margin": margin(r)}
                                          for r in candidates if r["eligibility"] == "ELIGIBLE"
                                          and any(v > 0 for v in r["harm_vector"].values())}}


def _immune(journal) -> dict:
    """Section 22 signals the turn should see: decoupling, common causes, fragile capabilities."""
    if journal is None:
        return {"source": "no body ledger here", "warnings": []}
    from greg import resilience
    return {"source": "greg.resilience over the canonical journal", "warnings": resilience.summary(journal)["warnings"]}


def step(situation: dict, *, journal=None, registry=None, path_data: dict | None = None,
         now: datetime | None = None) -> dict:
    """One Goal Gravity turn. Read-only: returns a report and, where needed, one prepared founder ask."""
    now = now or _utcnow()
    situation = validate(situation, now)
    position = backcast.position(journal, path_data)
    signed = signed_authority(journal, situation["goal"].get("mission_id"),
                              decision_instant(situation, now).isoformat())
    problem = _clamped(situation["leverage_problem"], signed)
    report = lawful_leverage.compile(problem)
    ranked = _rank({**situation, "leverage_problem": problem}, report)
    voi = _voi(report, registry, journal)
    chosen = next(r for r in report["candidates"] if r["candidate_id"] == report["selected"])
    authority = chosen["authority"]["state"]
    attack = leverage_attack.search(problem)
    community = _community(journal, situation.get("community_channels", []))
    disposition = {"WITHIN_HELD_AUTHORITY_GATE_REQUIRED": "EXECUTE_THROUGH_GATE",
                   "PREPARABLE_NOW_FOUNDER_DECISION_AT_TRIGGER": "PREPARE",
                   "FOUNDER_DECISION_REQUIRED": "FOUNDER_DECISION",
                   "LEGAL_BASIS_REVIEW_REQUIRED": "LEGAL_REVIEW",
                   "NO_AUTHORITY_NEEDED": "HOLD"}[authority]
    ask = None
    if report["decision_brief"]:
        brief = report["decision_brief"]
        brief = {**brief, "evidence": {**brief["evidence"], "one_false_input_would_change_this": attack["inputs_to_verify"],
                                       "community": _community_counts(community)}}
        packet = asks.resource_request(**brief, mission_id=situation["goal"].get("mission_id"))
        asks.validate(packet)
        violations = asks.screen(packet)
        if violations:
            raise GravityError(f"GREG's wording failed the ask screen: {violations}")
        ask = {**packet, "state": "PREPARED_NOT_RECORDED",
               "record_with": "greg.asks.record on the body (the one path for decision.requested)"}
        if disposition == "EXECUTE_THROUGH_GATE":
            disposition = "FOUNDER_DECISION"          # value trade-offs need the founder even inside held authority
    legal = []
    for kwargs in report["legal_review_packets"]:      # accountability channels: people establish the basis
        packet = asks.resource_request(**kwargs, mission_id=situation["goal"].get("mission_id"))
        asks.validate(packet)
        violations = asks.screen(packet)
        if violations:
            raise GravityError(f"GREG's wording failed the ask screen: {violations}")
        legal.append({**packet, "state": "PREPARED_NOT_RECORDED",
                      "record_with": "greg.asks.record on the body (the one path for decision.requested)"})
    top = ranked["proposals"][0]["intervention_id"] if ranked["proposals"] else None
    dissent = []
    if top and top != report["selected"]:
        dissent.append(f"the institutional-leverage ranker (mean-based score) ranks {top} first; the Foundry "
                       f"selected {report['selected']} ({report['selection_rule']}); both are kept for the founder")
    outward = [x for x in attack["exploit_paths"] if x["newly_reaches_outside"]]
    if outward:
        dissent.append(f"red team: {len(outward)} single false input(s) would turn this into a route that reaches "
                       f"outside: {', '.join(sorted({x['input'] for x in outward})[:8])}")
    active = position.get("active") or {}
    result = {
        "schema": SCHEMA, "situation_id": situation["situation_id"], "goal": situation["goal"],
        "backcast": {"active_node": active.get("id"), "gate": active.get("gate"), "sbm": active.get("sbm"),
                     "achieved": position.get("achieved"), "horizons_at_active_node":
                     position.get("horizons", {}).get("at_active_node")},
        "metrics_kept_distinct": {"mind": "VPL (Verified Polyintelligence Lift)",
                                  "body": "VEPMC (embodied mission closure)"},
        "metrics": _metrics(journal), "community": community, "red_team": attack,
        "goals": _goals(journal, situation["goal"].get("mission_id")),
        "sensing": {"source": situation["source"], "observed_at": situation["observed_at"],
                    "trust": "untrusted input evidence; validated, never authority"},
        "authority": {"source": signed["source"], "held_effective": problem["constraints"]["held_authority"],
                      "held_declared_by_situation": situation["leverage_problem"]["constraints"]["held_authority"],
                      "rule": "a sensed situation may narrow authority, never widen it"},
        "supplied_interventions_ignored": [i.get("id") for i in
                                           situation["leverage_problem"]["institutional_map"].get("interventions", [])],
        "leverage": {"receipt_id": report["receipt_id"], "bottleneck": report["bottleneck"],
                     "selected": report["selected"], "selection_rule": report["selection_rule"],
                     "selection_basis": report["selection_basis"],
                     "selection_basis_note": report["selection_basis_note"],
                     "runner_up": report["runner_up"], "value_tradeoffs": report["value_tradeoffs_for_founder"],
                     "generated": report["generated"], **_margins(problem, chosen, report["candidates"]),
                     "rejected": {r["candidate_id"]: r["reasons"] for r in report["candidates"] if r["reasons"]}},
        "mind": {"value_of_information": voi, "measured_trust": _measured_trust(journal)},
        "immune_signals": _immune(journal),
        "gate": ranked, "disposition": disposition, "founder_ask": ask, "legal_review_asks": legal,
        "preparable": report["preparable"],
        "asset_line": report["asset_line"], "dissent": dissent,
        "authority_created": False, "ledger_writes": 0, "executes": False,
        "reality_status": "COMPUTED_PROPOSAL_NOT_AN_OUTCOME",
    }
    result["receipt_id"] = digest({k: v for k, v in result.items() if k != "receipt_id"})
    return result


# -- Goal Gravity inside a signed mission ----------------------------------------------------------

def _raise_ask(journal, ask: dict, problem_id: str) -> dict:
    """Put one prepared ask on the founder's list, once per state of the evidence. An ask this mission raised on the
    same problem from older evidence is withdrawn, so the founder is never left answering a superseded question."""
    message = {k: v for k, v in ask.items() if k not in ("state", "record_with")}
    base = message["request_id"]
    message = {**message, "leverage_problem": problem_id, "leverage_ask": base,
               "request_id": f"{base}-{message['scope_digest'].removeprefix('sha256:')[:12]}"}
    asked = [e.payload for e in journal.replay("decision.requested")
             if e.payload.get("leverage_ask") == base and e.payload.get("mission_id") == message["mission_id"]]
    if not any(p["request_id"] == message["request_id"] for p in asked):
        asks.record(journal, message)
    closed = {e.payload["request_id"] for kind in ("decision.answered", "decision.withdrawn")
              for e in journal.replay(kind)}
    for old in asked:
        if old["request_id"] != message["request_id"] and old["request_id"] not in closed:
            journal.record("decision.withdrawn", {
                "request_id": old["request_id"], "mission_id": old["mission_id"],
                "why": f"the evidence changed; the current question is {message['request_id']}"},
                key=[old["request_id"], "withdrawn"])
    return {"request_id": message["request_id"], "kind": message["kind"], "state": "RECORDED",
            "scope_digest": message["scope_digest"]}


def turn(params: dict, ctx) -> dict:
    """``gravity.turn``: one Goal Gravity turn for the signed mission that runs it. Read-only.

    The situation is a file under the mission's read roots: sensed evidence, never authority. The turn always runs
    under the calling mission's own light cone; a situation naming another mission is refused, because it would borrow
    that mission's authority. Asks are recorded for the founder only while the Gate is running the turn (it issued a
    grant); the independent appraiser re-runs the same turn on a read-only ledger and records nothing."""
    from pathlib import Path
    import json
    from greg.capabilities import CapabilityError, _inside
    if ctx.manifest.capability_id != "gravity.turn" or ctx.target != f"goal:{ctx.mission_id}" or not ctx.mission_id:
        raise CapabilityError("a Goal Gravity turn targets goal:<the mission that runs it>")
    if not isinstance(params, dict) or set(params) != {"situation"}:
        raise CapabilityError("a Goal Gravity turn takes exactly one situation file")
    if ctx.journal is None:
        raise CapabilityError("a Goal Gravity turn needs the canonical journal")
    path = _inside(Path(params["situation"]), ctx.read_roots)
    if path.stat().st_size > MAX_SITUATION_BYTES:
        raise CapabilityError(f"the situation is larger than {MAX_SITUATION_BYTES} bytes")
    raw = path.read_bytes()
    try:
        situation = json.loads(raw)
        goal = situation["goal"]
        if goal.get("mission_id", ctx.mission_id) != ctx.mission_id:
            raise GravityError(f"the situation names mission {goal['mission_id']}; a turn runs only under its own")
        result = step({**situation, "goal": {**goal, "mission_id": ctx.mission_id}}, journal=ctx.journal,
                      registry=ctx.capability_registry)
    except (GravityError, lawful_leverage.LeverageRefused, ValueError, TypeError, KeyError, AttributeError) as exc:
        raise CapabilityError(f"Goal Gravity refused the situation: {exc}") from exc
    if ctx.grant_id:
        problem_id = situation["leverage_problem"]["problem_id"]
        if result["founder_ask"]:
            result["founder_ask"] = _raise_ask(ctx.journal, result["founder_ask"], problem_id)
        # a legal question is raised only when the selected route needs one: questions about routes nobody chose stay
        # prepared in the report and never reach the founder's list
        selected_base = lawful_leverage.base_candidate_id(result["leverage"]["selected"])  # strip known variant suffix only
        result["legal_review_asks"] = [_raise_ask(ctx.journal, a, problem_id)
                                       if lawful_leverage.base_candidate_id(a["evidence"]["candidate"]) == selected_base else a
                                       for a in result["legal_review_asks"]]
        raised = [result["founder_ask"], *result["legal_review_asks"]]
        result["ledger_writes"] = f"asks only: {sum((a or {}).get('state') == 'RECORDED' for a in raised)}"
    result["situation_sha256"] = digest_bytes(raw)
    result["receipt_id"] = digest({k: v for k, v in result.items() if k != "receipt_id"})
    return result


# -- Goal Gravity on the Body path: which signed mission the engine attends to first ---------------

SELECTION_SCHEMA = "greg-goal-gravity-selection/0.1"
SELECTION_RULE = ("founder-signed priority first; then the learned reliability of the mission's strategy "
                  "capabilities (routing track record), a tiebreak only; then mission id")


def select(missions, journal) -> dict:
    """Rank the founder-signed missions the engine will step this tick, in the order it steps them.

    Authority-neutral by construction: it orders only missions the founder already signed, each inside
    its own light cone, and every ACTIVE mission is still stepped (paused ones are listed as excluded,
    terminal ones are omitted). It narrows nothing and widens nothing. Engaging only the top candidate,
    leaving the rest dormant, would change what runs: that is reserved for a founder ruling
    (ADR-GOAL-GRAVITY-001), as is the choice between this path and egregore.GoalGravityLoop."""
    from greg import routing
    from greg.missions import TERMINAL
    record = routing.track_record(journal)
    ranking, excluded = [], []
    for m in missions:
        if m.status in TERMINAL:
            continue
        if m.paused:
            excluded.append({"mission_id": m.mission_id, "reason": "paused by the founder"})
            continue
        capabilities = sorted({s["capability"] for s in m.spec.get("strategies", []) if s.get("capability")})
        learned = [routing.reliability(record.get(c)) for c in capabilities]
        ranking.append({"mission_id": m.mission_id, "priority": m.spec.get("priority", 0),
                        "reliability": round(sum(learned) / len(learned), 4) if learned else 0.5})
    ranking.sort(key=lambda r: (-r["priority"], -r["reliability"], r["mission_id"]))
    return {"schema": SELECTION_SCHEMA, "rule": SELECTION_RULE, "ranking": ranking,
            "excluded": sorted(excluded, key=lambda r: r["mission_id"]),
            "selected": ranking[0]["mission_id"] if ranking else None,
            "engagement": "ordering only: every signed ACTIVE mission is still stepped each tick",
            "authority_created": False}


class _Prefix:
    """The journal as it stood just before one ledger position: what Goal Gravity saw when it ranked."""

    def __init__(self, journal, before_seq: int):
        self._journal = journal
        self._seq = {r.payload.get("event_id"): r.seq for r in journal.ledger.by_type("event")}
        self._before = before_seq
        self.ledger = journal.ledger

    def replay(self, kind_prefix: str = ""):
        return [e for e in self._journal.replay(kind_prefix) if self._seq.get(e.event_id, 1 << 60) < self._before]


def rederive(journal, ranked_event) -> dict:
    """Re-run the selection over the journal prefix the recorded ranking was computed from."""
    from greg.missions import MissionBook
    seq = next(r.seq for r in journal.ledger.by_type("event") if r.payload.get("event_id") == ranked_event.event_id)
    prefix = _Prefix(journal, seq)
    book = MissionBook(prefix)
    return select(sorted(book.missions.values(), key=lambda m: m.mission_id), prefix)


def consistent(journal, ranked_event) -> list[str]:
    """Why a recorded selection is not what the rule produces from the ledger it was computed over (empty: it
    is). Membership, signed priorities, paused exclusions and learned reliability are all re-derived; the
    recorded fact must equal the re-derivation exactly."""
    recorded = ranked_event.payload
    again = rederive(journal, ranked_event)
    return [f"recorded {field} differs from the re-derived one" for field in ("ranking", "excluded", "selected")
            if recorded.get(field) != again[field]]
