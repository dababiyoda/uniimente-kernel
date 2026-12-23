"""GREG's forecasts beside its asks, and how they turned out: the measurable part of "refines its judgment".

An APPROVAL ask recommends; nothing scored that advice against what happened, and an advice the founder declines
can never be scored on its own option, because that option never happens. So each ask states, before any answer, one
forecast PER ANSWER about one observable proposition: every success check the action advances is passing by the
mission's horizon. Only the forecast for the answer the founder actually gave is graded, so a decline is graded as
fully as an approval. It says how good the forecast was. It never says who was right: the other answer was not
tried, and no record here claims to know what it would have done.

* **Sealed.** The forecast is part of the ``decision.requested`` record itself (greg/asks.py, one writer, one
  identity per request), so it precedes every answer on the hash-chained ledger and cannot be revised. The founder
  sees it with the ask. An ask recorded without one is never given one later.
* **Derived, not invented.** Each probability comes from retained outcomes and names them (``basis``). No history
  gives 0.5, labelled ``uninformed``. No model is called, so changing the model changes no forecast.
* **A position, not a verdict.** ``position`` names the answer under which the checks are likelier to pass, or none.
  It weighs no cost, harm or wish, and binds nothing.
* **Two kinds of evidence, never mixed.** ``internal`` is GREG's own later observation of the signed checks.
  ``outside`` is a founder-signed REALIZATION naming the ask, whose reporter declares an outside record or sensor;
  GREG does not verify that declaration. A report labelled ``founder_reported`` is kept and not counted: advice the
  founder declined must not be graded by the founder's opinion of it.
* **Unknown stays unknown.** A deadline that passes with no usable observation is UNRESOLVED, not a miss. Outside
  reports that contradict each other are DISPUTED and grade nothing.

Nothing here creates authority, changes an ask's scope digest, or feeds routing, approval or autonomy.
"""
from __future__ import annotations

from datetime import datetime

from greg import routing
from greg.journal import fact_id, iso

VERSION = "greg-judgment/1"
ANSWERS = ("approve", "reject")
MARGIN = 0.1               # closer than this is no position
MIN_GRADED = 20            # fewer graded forecasts than this support no verdict on the forecaster
COIN = 0.25                # Brier score of always saying 0.5
SOURCES = ("external_record", "sensor_observation", "founder_reported")
OUTSIDE = ("external_record", "sensor_observation")
REPORT_FIELDS = {"judgment", "occurred", "source", "note"}


class JudgmentError(ValueError):
    pass


def _when(value) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else None


# -- the forecast -------------------------------------------------------------------------------------

def _from_record(capability: str, records: dict) -> dict:
    record = records.get(capability)
    judged = (record["done"] + record["failed"]) if record else 0
    return {"p": round(routing.reliability(record), 4), "informed": judged > 0,
            "basis": {"kind": "capability_track_record", "capability": capability, "judged_runs": judged}}


def _if_rejected(others: list[str], records: dict, journal) -> dict:
    """The best-recorded other signed way to the same checks; without one, how often checks passed anyway after
    earlier declines."""
    if others:
        best = max((_from_record(c, records) for c in sorted(set(others))), key=lambda f: (f["informed"], f["p"]))
        return {**best, "basis": {**best["basis"], "kind": "best_other_signed_strategy"}}
    past = [r["occurred"] for r in rows(journal) if r["answer"] == "reject" and r["grade"] == "internal"]
    return {"p": round((sum(past) + 1) / (len(past) + 2), 4), "informed": bool(past),
            "basis": {"kind": "earlier_declines", "declines": len(past)}}


def forecast(journal, *, capability: str, checks: list, others: list[str], resolves_by: str) -> dict | None:
    """The forecast an APPROVAL ask carries, or None when the action advances no signed check."""
    checks = sorted({c for c in checks if isinstance(c, str)})
    if not checks or _when(resolves_by) is None:
        return None
    records = routing.track_record(journal)
    by_answer = {"approve": _from_record(capability, records), "reject": _if_rejected(others, records, journal)}
    gap = by_answer["approve"]["p"] - by_answer["reject"]["p"]
    held = by_answer["approve"]["informed"] and abs(gap) >= MARGIN
    return {"version": VERSION, "checks": checks, "resolves_by": resolves_by, "if": by_answer,
            "position": ("approve" if gap > 0 else "reject") if held else None, "authority_created": False}


def _valid(j) -> bool:
    try:
        return (j["version"] == VERSION and bool(j["checks"]) and _when(j["resolves_by"]) is not None
                and j["position"] in (None, *ANSWERS)
                and all(type(j["if"][a]["p"]) is float and 0 < j["if"][a]["p"] < 1 for a in ANSWERS))
    except (KeyError, TypeError):
        return False


def words(j: dict) -> str:
    """One founder-facing sentence, built from the numbers."""
    if not _valid(j):
        return ""
    approve, reject = (f"{round(100 * j['if'][a]['p'])}%" + ("" if j["if"][a]["informed"] else " (no history yet)")
                       for a in ANSWERS)
    position = {"approve": "Approving looks likelier to get there.", "reject": "Declining looks likelier to get there.",
                None: "GREG takes no position."}[j["position"]]
    return (f"chance the checks this advances pass by {j['resolves_by']}: {approve} if you approve, {reject} if you "
            f"decline. {position} This weighs no cost or risk, and is graded later whichever you choose.")


# -- outside reports ------------------------------------------------------------------------------------

def record_report(journal, body: dict, *, command_digest: str, now: datetime) -> dict:
    """Keep one founder-signed report of whether the forecast proposition came true. Evidence only."""
    if set(body) - REPORT_FIELDS or type(body.get("occurred")) is not bool:
        raise JudgmentError("a judgment report takes judgment, occurred (true or false), source and note")
    source, note = body.get("source", "founder_reported"), str(body.get("note", "")).strip()
    if source not in SOURCES:
        raise JudgmentError(f"source is one of {list(SOURCES)}")
    if source in OUTSIDE and not note:
        raise JudgmentError("an outside report needs a note naming the record or sensor it came from")
    row = next((r for r in rows(journal, now=now) if r["request_id"] == body.get("judgment")), None)
    if row is None:
        raise JudgmentError("no ask with a forecast has that request id")
    if row["answer"] is None:
        raise JudgmentError("that ask has no counted answer yet, so no forecast is due")
    if not body["occurred"] and now < _when(row["resolves_by"]):
        raise JudgmentError(f"the forecast runs until {row['resolves_by']}; it cannot have failed yet")
    payload = {"request_id": row["request_id"], "occurred": body["occurred"], "source": source, "note": note[:300],
               "at": iso(now), "command_digest": command_digest, "authority_created": False}
    journal.record("judgment.reported", payload, key=command_digest, sensitivity="confidential")
    return payload


def _reports(journal) -> dict:
    """request id -> reports whose signed REALIZATION still verifies and says exactly this."""
    from greg.cognition.settlement import _signed_realizations
    events = journal.replay("judgment.reported")
    signed = _signed_realizations(journal) if events else {}
    out = {}
    for e in events:
        p, body = e.payload, (signed.get(e.payload.get("command_digest")) or {}).get("body") or {}
        if (body.get("judgment"), body.get("occurred"), body.get("source", "founder_reported")) == (
                p.get("request_id"), p.get("occurred"), p.get("source")):
            out.setdefault(p["request_id"], []).append(p)
    return out


# -- grading ----------------------------------------------------------------------------------------------

def _observed(j: dict, observations: list, *, now: datetime | None) -> tuple[str, bool | None]:
    """(state, occurred) from the signed checks as observed after the answer and by the deadline."""
    due, latest = _when(j["resolves_by"]), {}
    for o in observations:
        at = _when(o.get("at"))
        if o.get("check_id") in j["checks"] and not o.get("failure_class") and not o.get("declined") \
                and at is not None and at <= due:
            latest[o["check_id"]] = o.get("passed") is True
            if len(latest) == len(j["checks"]) and all(latest.values()):
                return "RESOLVED", True
    if now is None or now < due:
        return "OPEN", None
    return ("RESOLVED", False) if len(latest) == len(j["checks"]) else ("UNRESOLVED", None)


def rows(journal, *, now: datetime | None = None) -> list[dict]:
    """Every ask that carried a forecast, in ledger order, with the counted answer and how the forecast fared.

    Without ``now`` no deadline is taken to have passed, so only what already came true is resolved."""
    asked = [e for e in journal.replay("decision.requested") if _valid(e.payload.get("judgment"))
             and e.event_id == fact_id("decision.requested", e.payload.get("request_id"))]
    if not asked:
        return []
    from greg.missions import MissionBook
    book = MissionBook(journal)
    place = journal.positions()
    answered = {(e.payload.get("request_id"), e.payload.get("command_digest")): place[e.event_id]
                for e in journal.replay("decision.answered")}
    observed, ended = {}, {}
    for e in journal.replay("mission."):
        if e.type == "greg.mission.observed":
            observed.setdefault(e.payload["mission_id"], []).append((place[e.event_id], e.payload))
        elif e.type == "greg.mission.lifecycle" and e.payload.get("state") in ("ABANDONED", "SUPERSEDED"):
            ended[e.payload["mission_id"]] = _when(e.occurred_at)
    reports, out = _reports(journal), []
    for e in asked:
        p, j = e.payload, e.payload["judgment"]
        rid, mid = p["request_id"], p.get("mission_id")
        counted = book.answers.get(rid)
        answer = counted.get("answer") if counted else None
        row = {"request_id": rid, "mission_id": mid, "resolves_by": j["resolves_by"], "position": j["position"],
               "answer": answer if answer in ANSWERS else None, "disagreed": None, "p": None, "state": "UNANSWERED",
               "occurred": None, "grade": None, "brier": None, "internal": None, "outside": None}
        if row["answer"] is None:
            row["state"] = "WITHDRAWN" if rid in book.withdrawn else "UNANSWERED"
            out.append(row)
            continue
        since = answered[(rid, counted["command_digest"])]
        row["p"] = j["if"][answer]["p"]
        row["disagreed"] = None if j["position"] is None else j["position"] != answer
        row["state"], row["internal"] = _observed(j, [o for at, o in observed.get(mid, []) if since < at], now=now)
        if row["internal"] is not True and mid in ended and ended[mid] < _when(j["resolves_by"]):
            row.update(state="VOID", internal=None)   # the founder ended it early: nobody watched to the deadline
        said = {r["occurred"] for r in reports.get(rid, []) if r["source"] in OUTSIDE}
        if len(said) == 1:
            row.update(state="RESOLVED", outside=said.pop())
        if len(said) > 1:
            row["state"] = "DISPUTED"
        elif row["state"] == "RESOLVED":
            row["grade"] = "outside" if row["outside"] is not None else "internal"
            row["occurred"] = row[row["grade"]]
            row["brier"] = round((row["p"] - row["occurred"]) ** 2, 4)
        out.append(row)
    return out


def _score(graded: list[dict]) -> dict:
    n = len(graded)
    if not n:
        return {"n": 0, "missions": 0, "brier": None, "verdict": "no graded forecast"}
    brier = sum(r["brier"] for r in graded) / n
    return {"n": n, "missions": len({r["mission_id"] for r in graded}), "brier": round(brier, 4),
            "mean_forecast": round(sum(r["p"] for r in graded) / n, 4),
            "came_true": round(sum(r["occurred"] for r in graded) / n, 4),
            "verdict": (f"insufficient: {n} of {MIN_GRADED} graded forecasts" if n < MIN_GRADED else
                        "better than a coin" if brier < COIN else "no better than a coin")}


def report(journal, *, now: datetime) -> dict:
    """Read-only. The metric is ``graded_by_outside_evidence``."""
    all_rows = rows(journal, now=now)
    graded = [r for r in all_rows if r["grade"]]
    states = {}
    for r in all_rows:
        states[r["state"]] = states.get(r["state"], 0) + 1
    held = [r for r in all_rows if r["disagreed"] is not None]
    run = next((i for i, r in enumerate(reversed(held)) if r["disagreed"]), len(held))
    return {"graded_by_outside_evidence": sum(r["grade"] == "outside" for r in graded),
            "forecasts": len(all_rows), "states": states,
            "outside": _score([r for r in graded if r["grade"] == "outside"]),
            "internal": _score([r for r in graded if r["grade"] == "internal"]),
            "contradicted": [r["request_id"] for r in graded
                             if None not in (r["internal"], r["outside"]) and r["internal"] != r["outside"]],
            "positions_answered": len(held), "founder_disagreed": sum(r["disagreed"] for r in held),
            "agreement_run": run, "when_founder_disagreed": _score([r for r in graded if r["disagreed"]]),
            "limits": ["a graded forecast says how good the forecast was, not whether your answer was right: the "
                       "other answer was never tried",
                       "'outside' is what the reporter declared; GREG does not verify it",
                       "forecasts from one mission are not independent; read n beside missions"],
            "rows": all_rows, "authority_created": False}
