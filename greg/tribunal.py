"""Night shift -> morning tribunal: truthful review and governed founder critique.

The report is a read-only projection of retained history since the previous
review. It answers the founder's morning questions from evidence, labels every
claim with its reality status, and never counts process activity as a result.

Critique is a founder-signed command. It is appended as new evidence and never
edits the reviewed record. It becomes, explicitly and traceably:

* a binding strategy exclusion (policy correction the engine enforces), and/or
* a regression obligation that stays open in every report until closed; with a signed ``check`` the
  Body measures it, and it closes only on a pass observed after a failure (greg/improvement.py), and/or
* a preference note for future planning.

"Alfonso disliked this" (founder_judgment) and "evidence shows this failed"
(objective_failure) are different evidence types and are kept distinct.

The cycle closes with a founder-signed TRIBUNAL_REVIEWED naming the report's ``review.digest``: a commitment to the
retained history the report projected (every record up to its last event), which the running Body re-derives. What
arrived after that report was made stays in the next one. ``greg morning --mark-reviewed`` still advances the window
unsigned, from a stopped body, and is recorded as unsigned.
"""
from __future__ import annotations

from greg import anchor, asks, compounding, sop
from greg.journal import Journal, iso, utcnow
from provenance.ledger import sha256_json

EVIDENCE_TYPES = ("founder_judgment", "objective_failure")
VERDICTS = ("reject", "accept", "note")


class CritiqueError(ValueError):
    pass


class ReviewError(ValueError):
    pass


def review_digest(journal: Journal, through: str) -> str:
    """What a review signs: the last event the report projected, by its ledger record hash, which chains over
    everything retained before it. Two reports over different history never share it."""
    return sha256_json({"schema": "greg-tribunal-review/1", "through_event": through,
                        "through_record": journal.event_hash(through)})


def _window(journal: Journal):
    events = journal.replay()
    last = [e for e in events if e.type == "greg.tribunal.reported"]
    start = last[-1].payload["through_event"] if last else None
    if start is None:
        return events, None
    ids = [e.event_id for e in events]
    return (events[ids.index(start) + 1:] if start in ids else events), start


def morning_report(journal: Journal, engine=None, *, now=None, heartbeat: dict | None = None,
                   pending=()) -> dict:
    events, previous = _window(journal)
    by = lambda kind: [e.payload for e in events if e.type == "greg." + kind]
    all_events = journal.replay()
    missions = {e.payload["mission_id"]: e.payload["spec"] for e in all_events if e.type == "greg.mission.registered"}
    touched = sorted({e.payload.get("mission_id") for e in events if e.payload.get("mission_id") in missions})
    actions = by("mission.action")
    observations = by("mission.observed")
    done = [a for a in actions if a["status"] == "DONE"]
    failures = [a for a in actions if a["status"] in ("REFUSED", "UNAVAILABLE", "UNCERTAIN")]
    # Surprise = predicted effect did not appear: a DONE action whose advanced
    # checks were still failing at the next observation of that check.
    surprises = []
    for action in done:
        if not action.get("at"):     # reconciliations retained before 2026-10-14 carry no time to order by
            continue
        spec = missions.get(action["mission_id"], {})
        strategy = next((s for s in spec.get("strategies", []) if s["action_id"] == action["action_id"]), None)
        for check in (strategy or {}).get("advances", []):
            later = [o for o in observations if o["mission_id"] == action["mission_id"]
                     and o["check_id"] == check and o["at"] >= action["at"]]
            if later and not later[0]["passed"]:
                surprises.append({"action_id": action["action_id"], "check_id": check,
                                  "expected": "check passes after action", "observed": later[0]["detail"]})
    critiques = [e.payload for e in all_events if e.type == "greg.critique.recorded"]
    closed = set()   # closed only through its own proven close condition; a reverted fix reopens it
    for e in all_events:
        if e.type == "greg.critique.regression_closed":
            closed.add(e.payload["regression_id"])
        elif e.type == "greg.critique.regression_reopened":
            closed.discard(e.payload["regression_id"])
    regressions = [c["regression"] for c in critiques if c.get("regression")
                   and c["regression"]["regression_id"] not in closed]
    from greg import improvement
    checks = improvement.regression_checks(journal)
    ok, chain = journal.ledger.verify_chain()
    status = {}
    if engine is not None:
        engine.book.rebuild()
        for mid, m in engine.book.missions.items():
            status[mid] = {"status": m.status, "paused": m.paused, "rung": m.rung, "blocker": m.blocker,
                           "next_observe_at": m.next_observe_at, "spent_usd": m.spent_usd}
    from greg.missions import MissionBook
    # an answer row the mission book does not count (no founder-signed DECISION behind it) leaves its ask open
    book = engine.book if engine is not None else MissionBook(journal)
    open_requests = asks.open_requests(all_events, counted=book.answers, uncounted=book.unverified, pending=pending)
    from greg import presence
    reviews = [e.payload for e in all_events if e.type == "greg.tribunal.reported"]
    # presence is reported from where the last review ended, not from when it was signed: a gap between is unseen
    ended = (reviews[-1].get("through_at") or reviews[-1].get("at")) if reviews else None
    since = presence._t(ended) if ended else None
    usage = sop.model_usage(journal)
    report = {
        "reality_status": "RETAINED_EVIDENCE_PROJECTION",
        "window": {"after_event": previous, "events": len(events),
                   "opened_by": None if not reviews else {"signed": reviews[-1].get("signed", False), "at": reviews[-1]["at"],
                                                          "command_digest": reviews[-1].get("command_digest")}},
        "review": None if not events else {
            "digest": (reviewed := review_digest(journal, events[-1].event_id)), "through_event": events[-1].event_id,
            "through_at": events[-1].occurred_at, "sign_with": f"greg review {reviewed} --key YOUR_FOUNDER_KEY"},
        # Asked first: a quiet night means nothing unless GREG was actually running.
        "q0_was_i_present": presence.summary(journal, now=now or utcnow(), since=since, heartbeat=heartbeat),
        "q1_goals_worked_on": [{"mission_id": mid, "intended_effect": missions[mid]["intended_effect"],
                                 "state": status.get(mid)} for mid in touched],
        "q2_why": {mid: missions[mid]["founder_expression"][:300] for mid in touched},
        # .get: a founder reconciliation is an action record with no dispatch (no route or receipt);
        # retained records written before it named its capability must still render.
        "q3_what_i_did": [{k: a.get(k) for k in ("mission_id", "action_id", "capability", "route", "status",
                                                   "receipt", "cost_usd", "at")} for a in actions],
        "q4_intentionally_not_done": [{"mission_id": b["mission_id"], "blocker": b["blocker"]}
                                      for b in by("mission.blocked")],
        "q5_what_changed_in_reality": {
            "setpoints_reached": by("mission.setpoint"), "missions_achieved": by("mission.achieved"),
            "checks_passing": sorted({(o["mission_id"], o["check_id"]) for o in observations if o["passed"]}),
            "note": "changes are re-observed through read-only sensors; worker claims are not counted"},
        "q6_what_failed": failures + [{"deficit_route": r} for r in by("genesis.route")
                                      if "failed" in r["result"] or "cannot verify" in r["result"]]
                          + [{"verification": v} for v in by("genesis.verified") if not v["passed"]]
                          + by("command.rejected"),
        "q7_surprises": surprises,
        "q8_evidence": {"ledger_head": journal.ledger.head, "chain_verified": ok, "chain": chain,
                        "external_anchor": anchor.summary(journal),
                        "receipts": [a["receipt"] for a in done if a.get("receipt")]},
        "q9_learned": {"capabilities_acquired": by("deficit.resolved"), "sops_proposed": by("sop.proposed"),
                       "sops_awaiting_ratification": sop.awaiting_ratification(journal),
                       "sops_compounding": sop.trend(journal)["compounding"],
                       # a later, different mission that used a capability an earlier one formed, and what that
                       # earlier acquisition cost which the later mission did not pay (greg/compounding.py)
                       "capabilities_reused": compounding.retained_reuse(journal)["reuses"],
                       "critiques_applied": [c["critique_id"] for c in critiques]},
        "q10_retain": sorted({a["capability"] for a in done if a.get("capability")}),
        "q11_change": [{"regression_id": r["regression_id"], "description": r["description"],
                        **({"check": _check_view(checks[r["regression_id"]], now or utcnow())} if "check" in r else {})}
                       for r in regressions],
        "q12_decisions_required": [asks.surface(r) for r in open_requests],
        "q13_tonight": [{"mission_id": mid, **st} for mid, st in status.items()
                        if st["status"] not in ("ACHIEVED", "ABANDONED", "SUPERSEDED")],
        "metrics": {"actions_done": len(done), "actions_failed": len(failures),
                    "founder_decisions_requested": len(by("decision.requested")),
                    "asks_with_wording_withheld": len(by("ask.wording_withheld")),
                    "founder_commands_accepted": len(by("command.accepted")),
                    "model_calls": usage["model_calls"], "model_cost_usd": usage["model_cost_usd"],
                    "model_cost_known": usage["cost_known"],
                    "model_route_attempts_recorded": usage["model_route_attempts_recorded"],
                    "verified_mission_closures": len(by("mission.achieved")),
                    # booked spend: every completed action, and a metered dispatch the founder reconciled as not
                    # executed, which keeps its signed cap (H.G4)
                    "spend_usd": round(sum(a.get("cost_usd") or 0.0 for a in actions
                                           if a["status"] in ("DONE", "RECONCILED_NOT_EXECUTED")), 6)},
        "claims_not_made": ["no external business outcome", "no Mac verification unless recorded by the Mac package",
                            "no model output treated as evidence",
                            "no continuous operation beyond the presence measured in q0"],
    }
    from greg import metrics, routing
    report["single_bottleneck_metric"] = metrics.vepmc(journal)
    from greg import path as devpath
    where = devpath.position(journal)
    report["developmental_position"] = {"achieved": where["achieved"], "active": where["active"],
                                        "next": where["next"], "pull_forward_seams": where["pull_forward_seams"]}
    report["appraisals"] = [e.payload for e in journal.replay("mission.appraised")]
    report["routing_knowledge"] = routing.routing_knowledge(journal)
    report["learning"] = improvement.report(journal, journal.ledger)   # kept, rejected, reverted, expired
    from greg import goal_gravity          # persistent goals: what woke, what was asked, what is stopped
    report["goal_gravity"] = goal_gravity.morning_section(journal)
    from greg import blockers               # section 29: each open blocker, typed (what lifts it, who must act)
    report["blockers"] = blockers.section(journal, engine=engine)
    report["report_digest"] = sha256_json(report)
    return report


def _check_view(row: dict, now) -> dict:
    from greg.founder import instant
    last = row["last"]
    return {"state": row["state"], "demonstrates_the_criticism": row["state"] == "FAILING",
            "last_reading": last and {k: last[k] for k in ("reading", "at", "detail", "receipt")},
            "measured_until": row["check"]["horizon"],
            **({"expired": True} if now >= instant(row["check"]["horizon"]) else {})}


def mark_reviewed(journal: Journal, report: dict) -> None:
    """The unsigned review: whoever can run the stopped body's CLI advances the window to this report's last event."""
    window, review = report["window"], report["review"] or {}
    journal.record("tribunal.reported", {"through_event": review.get("through_event", window["after_event"]),
                                         "through_at": review.get("through_at"), "signed": False,
                                         "report_digest": report["report_digest"], "at": iso(utcnow())},
                   key=report["report_digest"])


def reviewed(journal: Journal, body: dict, command_digest: str, now) -> dict:
    """Apply a founder-signed TRIBUNAL_REVIEWED: the next report starts after the last event of the report it names.

    The digest must be one this body derives for a report ending inside the current window. A forged digest, one from
    another body, and one of a report an earlier review already covered match nothing and are refused; nothing newer
    than the report it names is ever marked."""
    if set(body) != {"review_digest"} or not isinstance(body["review_digest"], str):
        raise ReviewError("a review is exactly {review_digest}: the review.digest of the report you read")
    prior = journal.retained("tribunal.reported", command_digest)
    if prior is not None:        # this very command applied before its acceptance was written (a killed body)
        return prior.payload
    events, _ = _window(journal)
    through = next((e for e in events if review_digest(journal, e.event_id) == body["review_digest"]), None)
    if through is None:
        raise ReviewError("no unreviewed report of this body has this digest: it is forged, from another body, or an "
                          "earlier review already covers it; read `greg morning` again")
    return journal.record("tribunal.reported", {
        "through_event": through.event_id, "through_at": through.occurred_at, "signed": True,
        "review_digest": body["review_digest"], "command_digest": command_digest, "at": iso(now)},
        key=command_digest).payload


def critique(journal: Journal, engine, body: dict, command_digest: str, *, signer: str = "founder",
             issued_at: str | None = None) -> dict:
    """Apply a founder-signed critique without rewriting the criticized history."""
    required = {"target_event_id", "verdict", "evidence_type", "text"}
    if not required <= set(body) or set(body) - required - {"exclude_strategy", "regression", "attention", "failure_claim",
                                                                 "check"}:
        raise CritiqueError("critique needs target_event_id, verdict, evidence_type, text")
    if body["verdict"] not in VERDICTS or body["evidence_type"] not in EVIDENCE_TYPES:
        raise CritiqueError("unknown verdict or evidence type")
    target = next((e for e in journal.replay() if e.event_id == body["target_event_id"]), None)
    if target is None:
        raise CritiqueError("critique must reference a retained event")
    if body.get("exclude_strategy") and not target.payload.get("mission_id"):
        raise CritiqueError("strategy exclusion needs a mission-bound target event")
    critique_id = "crit-" + command_digest[7:31]
    record = {"critique_id": critique_id, "target_event_id": target.event_id,
              "target_event_hash": journal.event_hash(target.event_id), "target_type": target.type,
              "verdict": body["verdict"], "evidence_type": body["evidence_type"], "text": body["text"][:4000],
              "command_digest": command_digest, "history_rewritten": False}
    # Typed evidence for greg.improvement: a preference label is what Alfonso wants; a failure claim is a
    # statement about the world to verify independently. Neither is recorded as truth.
    from greg import improvement
    epistemic = {}
    try:
        if "attention" in body:
            record["attention"] = improvement.validate_labels(body["attention"])
            epistemic["attention"] = improvement.EPISTEMIC["attention"]
        if "failure_claim" in body:
            record["failure_claim"] = improvement.validate_claim(body["failure_claim"])
            epistemic["failure_claim"] = improvement.EPISTEMIC["failure_claim"]
    except improvement.ImprovementError as exc:
        raise CritiqueError(str(exc)) from exc
    if epistemic:
        if target.type != "greg.mission.action" or target.payload.get("status") != "DONE" \
                or target.payload.get("capability") != improvement.CAPABILITY:
            raise CritiqueError("brief labels and failure claims must reference a delivered brief action")
        if not target.payload.get("receipt"):
            # A founder-reconciled delivery has no receipt, so improvement could never read what it showed.
            raise CritiqueError("the reconciled brief has no retained inputs to label: its delivery was "
                                "reconciled by the founder without a receipt")
        record["epistemic"] = {**epistemic, "is_truth": False}
    check = None
    if "check" in body:
        if signer != "founder":     # it starts new observation, which a device may not do (MISSION is founder-key only)
            raise CritiqueError("a critique with a check needs the founder key")
        if epistemic or not body.get("regression"):
            raise CritiqueError("a check belongs to a regression description, and not to brief labels or a failure "
                                "claim: those close through their own held-out evidence")
        try:
            check = improvement.validate_check(engine, body["check"], issued_at=issued_at)
        except (improvement.ImprovementError, ValueError) as exc:
            raise CritiqueError(str(exc)) from exc
    if body.get("regression"):
        condition = (improvement.CHECK_CLOSE_CONDITION if check else
                     "a test or check that fails on the criticized behavior" if not epistemic else
                     improvement.claim_close_condition() if "failure_claim" in epistemic
                     else improvement.attention_close_condition(record["attention"])
                     if any(record["attention"].values()) else "a test or check that fails on the criticized behavior")
        record["regression"] = {"regression_id": "reg-" + command_digest[7:23],
                                "description": str(body["regression"])[:1000], "state": "OPEN",
                                "close_condition": condition, **({"check": check} if check else {})}
    journal.record("critique.recorded", record, key=critique_id)
    reverted = improvement.founder_revert(journal, record, target, utcnow())
    if reverted:
        record["reverted"] = reverted
    if body.get("exclude_strategy"):
        mission_id = target.payload.get("mission_id")
        action_id = target.payload.get("action_id") or body["exclude_strategy"]
        engine.exclude_strategy(mission_id, action_id, f"founder critique ({body['evidence_type']}): "
                                + body["text"][:200], critique_id)
    return record
