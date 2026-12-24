"""Night shift -> morning tribunal: truthful review and governed founder critique.

The report is a read-only projection of retained history since the previous
review. It answers the founder's morning questions from evidence, labels every
claim with its reality status, and never counts process activity as a result.

Critique is a founder-signed command. It is appended as new evidence and never
edits the reviewed record. It becomes, explicitly and traceably:

* a binding strategy exclusion (policy correction the engine enforces), and/or
* a regression obligation that stays open in every report until closed (one that names a check of a live
  mission closes only on that check failing before and passing after, greg/improvement.py), and/or
* a preference note for future planning.

"Alfonso disliked this" (founder_judgment) and "evidence shows this failed"
(objective_failure) are different evidence types and are kept distinct.
"""
from __future__ import annotations

from greg import anchor, asks, compounding, sop, ventures
from greg.journal import Journal, iso, utcnow
from provenance.ledger import sha256_json

EVIDENCE_TYPES = ("founder_judgment", "objective_failure")
VERDICTS = ("reject", "accept", "note")


class CritiqueError(ValueError):
    pass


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
    all_events, fresh = journal.replay(), {e.event_id for e in events}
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
    checks = improvement.check_regressions(journal)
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
    since = presence._t(reviews[-1]["at"]) if reviews and reviews[-1].get("at") else None
    usage = sop.model_usage(journal)
    report = {
        "reality_status": "RETAINED_EVIDENCE_PROJECTION",
        # what a signed review of this report names: everything up to this event, and the hash that fixes it
        "window": {"after_event": previous, "events": len(events),
                   "through_event": all_events[-1].event_id if all_events else None},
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
            "venture_verdicts": [c for c in ventures.changes(journal) if c["event_id"] in fresh],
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
                        **({"check": {k: checks[r["regression_id"]][k] for k in ("condition", "failed", "why_open")
                                      if k in checks[r["regression_id"]]}} if r["regression_id"] in checks else {})}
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


def mark_reviewed(journal: Journal, report: dict) -> None:
    # the report's own last event, not the ledger's: what arrived since was never shown, so the next report starts there
    journal.record("tribunal.reported", {"through_event": report["window"]["through_event"], "report_digest": report["report_digest"],
                                         "at": iso(utcnow())}, key=report["report_digest"])


def reviewed(journal: Journal, body: dict, command_digest: str, now) -> dict:
    """Apply a founder-signed review of the morning report on a running body (S30.A3).

    It names the last event the report covered and that event's hash, which fixes every record before it. The next
    report starts after it; anything recorded since stays in that report. It answers no ask, accepts no closure and
    grants nothing."""
    if set(body) - {"note"} != {"through_event", "through_event_hash"} or not isinstance(body.get("note", ""), str):
        raise CritiqueError("a review names exactly through_event and through_event_hash, with an optional note")
    order = {e.event_id: i for i, e in enumerate(journal.replay())}
    through = body["through_event"]
    if not isinstance(through, str) or through not in order:
        raise CritiqueError("a review must name a retained event")
    if journal.event_hash(through) != body["through_event_hash"]:
        raise CritiqueError("the reviewed event's hash is not this ledger's: the report was read from another ledger")
    last = [e.payload["through_event"] for e in journal.replay("tribunal.reported")]
    if last and last[-1] in order and order[through] <= order[last[-1]]:
        raise CritiqueError("a later or equal review is already recorded; a review never moves back")
    record = {"through_event": through, "through_event_hash": body["through_event_hash"], "at": iso(now),
              "signed": True, "command_digest": command_digest, "note": body.get("note", "")[:1000],
              "authority_changed": False}
    journal.record("tribunal.reported", record, key=command_digest)
    return record


def critique(journal: Journal, engine, body: dict, command_digest: str) -> dict:
    """Apply a founder-signed critique without rewriting the criticized history."""
    required = {"target_event_id", "verdict", "evidence_type", "text"}
    if not required <= set(body) or set(body) - required - {"exclude_strategy", "regression", "regression_check",
                                                    "attention", "failure_claim"}:
        raise CritiqueError("critique needs target_event_id, verdict, evidence_type, text")
    if body["verdict"] not in VERDICTS or body["evidence_type"] not in EVIDENCE_TYPES:
        raise CritiqueError("unknown verdict or evidence type")
    target = next((e for e in journal.replay() if e.event_id == body["target_event_id"]), None)
    if target is None:
        raise CritiqueError("critique must reference a retained event")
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
    if "regression_check" in body:
        if epistemic or not body.get("regression"):
            raise CritiqueError("a regression check needs a regression description, and brief labels close their own way")
        try:
            check_condition = improvement.check_close_condition(engine.book, body["regression_check"])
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
    if body.get("regression"):
        condition = (check_condition if "regression_check" in body else
                     "a test or check that fails on the criticized behavior" if not epistemic else
                     improvement.claim_close_condition() if "failure_claim" in epistemic
                     else improvement.attention_close_condition(record["attention"])
                     if any(record["attention"].values()) else "a test or check that fails on the criticized behavior")
        record["regression"] = {"regression_id": "reg-" + command_digest[7:23],
                                "description": str(body["regression"])[:1000], "state": "OPEN",
                                "close_condition": condition}
    if body.get("exclude_strategy") and not target.payload.get("mission_id"):      # refused before anything is kept
        raise CritiqueError("strategy exclusion needs a mission-bound target event")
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
