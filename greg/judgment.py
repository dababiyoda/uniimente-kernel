"""GREG's outcome forecasts beside its asks, and how they turned out, under a protocol frozen in advance.

The question is what will happen, never what the founder will decide. Each APPROVAL ask seals, before any answer,
one forecast PER ANSWER about one observable proposition: every success check the action advances is seen passing by
the mission's horizon. Only the forecast for the answer the founder gave is ever scored; the other branch is an
unobserved counterfactual and stays one. A good score says the forecast was good, not that the decision was wise.

* **Blind.** The ask says a forecast is sealed, and no founder surface shows it before the answer. So it cannot steer
  the answer, or which branch gets observed, and agreement with it is independent. It is on the ledger, not secret.
* **Kept apart.** What the founder tends to answer is a description (``founder``). What the founder wants is the
  signed mission. What GREG recommends is the ask's own recommendation. This holds only the forecast and what happened.
* **Sealed.** The forecast and its baselines are part of the ``decision.requested`` record (greg/asks.py, one
  writer, one identity per request) with the SHA-256 of ``judgment-protocol.json``. They precede every answer on the
  hash-chained ledger, and an ask recorded without one is never given one later.
* **Honest about what it is.** The forecaster pulls a capability's own outcome rate toward the overall rate for the
  same answer: simple history, not GREG's integrated judgment. No model is called.
* **Evidence classes, never mixed.** ``internal`` is GREG's own later observation of the signed checks. ``outside``
  is a founder-signed report that declares an outside source; it is ``record_held`` when GREG also holds the cited
  record and finds the quoted words in it. Neither is independent verification of the outcome, and none is claimed.
  ``founder_reported`` is testimony: kept, never counted.
* **Unknown stays unknown.** See ``resolution`` in the protocol: UNRESOLVED, CENSORED, CONFOUNDED and DISPUTED score
  nothing. Misses go unseen more easily than hits, so below a floor of coverage no result counts as good; and an ask whose forecast cannot be read is listed as INVALID, never dropped.

Nothing here creates authority, changes an ask's scope digest, or feeds routing, approval or autonomy. A fault here
costs an ask its forecast (``judgment.unavailable``), never the ask.
"""
from __future__ import annotations

import hashlib
import json
import random
from datetime import datetime, timedelta
from pathlib import Path

from greg import routing
from greg.journal import fact_id, iso

_PROTOCOL = (Path(__file__).resolve().parent / "judgment-protocol.json").read_bytes()
PROTOCOL = json.loads(_PROTOCOL)
PROTOCOL_DIGEST = "sha256:" + hashlib.sha256(_PROTOCOL).hexdigest()
VERSION = "greg-judgment/3"
ANSWERS = ("approve", "reject")
MARGIN, PULL, ENOUGH = (PROTOCOL["position"][k] for k in ("margin", "pull", "outcomes_per_answer"))
EXPLORATORY, CONFIRMATORY, EFFECT = (PROTOCOL["decisions"][k] for k in (
    "exploratory_missions", "confirmatory_missions", "smallest_effect"))
WINDOW, CADENCES = PROTOCOL["resolution"]["final_share"], PROTOCOL["resolution"]["final_cadences"]
COVERAGE = PROTOCOL["decisions"]["coverage_floor"]
BASELINES = ("constant", "base_rate", "capability_history")
SOURCES = ("external_record", "sensor_observation", "founder_reported")
OUTSIDE = ("external_record", "sensor_observation")
REPORT_FIELDS = {"judgment", "occurred", "source", "note", "record", "quote"}
MIN_QUOTE = 12
SEALED = ("GREG has sealed a forecast for each answer. It is not shown before you answer, so it cannot steer you; "
          "`greg judgment` shows it afterwards.")


class JudgmentError(ValueError):
    pass


def _when(value) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else None


def _p(value: float) -> float:
    return float(min(0.9999, max(0.0001, round(value, 4))))


# -- the forecast -------------------------------------------------------------------------------------

def _share(came_true: list) -> float:
    return _p((sum(came_true) + 1) / (len(came_true) + 2))


def _expected(answer: str, capability: str, past: list[dict]) -> dict:
    """The same quantity for either answer: how often the proposition came true after that answer, for this
    capability, pulled toward the rate over every capability while its own outcomes are few."""
    overall = [r["occurred"] for r in past if r["answer"] == answer]
    own = [r["occurred"] for r in past if r["answer"] == answer and r["category"] == capability]
    base = _share(overall)
    return {"p": _p((sum(own) + PULL * base) / (len(own) + PULL)),
            "basis": {"answer": answer, "own_outcomes": len(own), "all_outcomes": len(overall)}}


def _history(capability: str, others: list[str], records: dict, base: dict) -> dict:
    """Baseline: how often the capability itself succeeded when it ran; for a decline, the best other signed way."""
    def of(name):
        return _p(routing.reliability(records.get(name)))
    return {"approve": of(capability), "reject": max(map(of, others)) if others else base["reject"]}


def _coverage(all_rows: list[dict]) -> dict:
    """Of the forecasts past their deadline or already true, per answer, how many were resolved either way."""
    out = {}
    for a in ANSWERS:
        mine = [r["state"] for r in all_rows if r["same_protocol"] and r["answer"] == a]
        counts = {s: mine.count(s) for s in ("RESOLVED", "UNRESOLVED", "CENSORED", "CONFOUNDED", "DISPUTED", "OPEN")}
        due = counts["RESOLVED"] + counts["UNRESOLVED"]
        out[a] = {**counts, "share_resolved": round(counts["RESOLVED"] / due, 4) if due else None}
    return out


def _covered(coverage: dict, answers=ANSWERS) -> bool:
    return all(coverage[a]["share_resolved"] is not None and coverage[a]["share_resolved"] >= COVERAGE for a in answers)


def forecast(journal, *, capability: str, checks: list, others: list[str], resolves_by: str, now: datetime,
             cadence_seconds: float = 3600, book=None) -> dict | None:
    """The forecast an APPROVAL ask carries, or None when the action advances no signed check."""
    checks = sorted({c for c in checks if isinstance(c, str)})
    if not checks or _when(resolves_by) is None:
        return None
    # ``now`` matters: without it no missed deadline is known, and only the successes would be learned from
    all_rows = rows(journal, now=now, book=book)
    past = [r for r in all_rows if r["grade"] and r["same_protocol"]]
    by_answer = {a: _expected(a, capability, past) for a in ANSWERS}
    base = {a: _share([r["occurred"] for r in past if r["answer"] == a]) for a in ANSWERS}
    gap = by_answer["approve"]["p"] - by_answer["reject"]["p"]
    worse = suspended(past)
    period = max(0.0, (_when(resolves_by) - now).total_seconds())
    held = abs(gap) >= MARGIN and _covered(_coverage(all_rows)) and all(by_answer[a]["basis"]["all_outcomes"] >= ENOUGH for a in ANSWERS)
    return {"version": VERSION, "protocol": PROTOCOL_DIGEST, "forecaster": "outcome_history", "model": None,
            "as_of": iso(now), "category": capability, "checks": checks, "resolves_by": resolves_by,
            "final_seconds": min(period, max(period * WINDOW, cadence_seconds * CADENCES)), "if": by_answer,
            "baselines": {"constant": {a: 0.5 for a in ANSWERS}, "base_rate": base,
                          "capability_history": _history(capability, others, routing.track_record(journal), base)},
            "position": ("approve" if gap > 0 else "reject") if held and not worse else None,
            "suspended": worse, "authority_created": False}


def _invalid(j) -> str | None:
    """Why a sealed forecast cannot be scored by this code, or None."""
    try:
        if j["version"] != VERSION:
            return "sealed by another version of the forecaster"
        sound = (isinstance(j["protocol"], str) and bool(j["checks"]) and _when(j["as_of"]) is not None
                 and _when(j["resolves_by"]) is not None and type(j["final_seconds"]) in (int, float)
                 and j["final_seconds"] >= 0 and j["position"] in (None, *ANSWERS)
                 and all(type(p) is float and 0 < p < 1 for a in ANSWERS
                         for p in (j["if"][a]["p"], *(j["baselines"][b][a] for b in BASELINES))))
    except (KeyError, TypeError):
        sound = False
    return None if sound else "malformed"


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
    record, quote = body.get("record"), body.get("quote")
    if (record is None) != (quote is None) or (record is not None and source not in OUTSIDE):
        raise JudgmentError("an outside report may cite record (its content_sha256) and quote together")
    if record is not None and not _holds(journal, record, quote):
        raise JudgmentError("GREG holds no unquarantined record with that hash containing that quote "
                            f"(at least {MIN_QUOTE} characters)")
    payload = {"request_id": row["request_id"], "record": record, "quote": quote, "occurred": body["occurred"], "source": source, "note": note[:300],
               "at": iso(now), "command_digest": command_digest, "authority_created": False}
    journal.record("judgment.reported", payload, key=command_digest, sensitivity="confidential")
    return payload


def _holds(journal, record, quote) -> bool:
    """Whether an outside item GREG itself retained (greg/dataplane.py) has this hash and contains these words.
    It shows the cited record exists here and says that. It does not show the record is authentic or relevant."""
    if not isinstance(quote, str) or len(quote.strip()) < MIN_QUOTE:
        return False
    return any(e.payload.get("content_sha256") == record and not e.payload.get("quarantined")
               and quote.strip() in str(e.payload.get("content", "")) for e in journal.replay("external.ingested"))


def _reports(journal) -> dict:
    """request id -> reports whose signed REALIZATION still verifies and says exactly this."""
    from greg.cognition.settlement import _signed_realizations
    events = journal.replay("judgment.reported")
    signed = _signed_realizations(journal) if events else {}
    out = {}
    for e in events:
        p = e.payload
        digest = p.get("command_digest")
        body = (signed.get(digest) or {}).get("body") or {} if isinstance(digest, str) else {}
        if isinstance(p.get("request_id"), str) and (body.get("judgment"), body.get("occurred"), body.get("source", "founder_reported"), body.get("record"),
                body.get("quote")) == (p.get("request_id"), p.get("occurred"), p.get("source"), p.get("record"),
                                       p.get("quote")):
            held = p.get("record") is not None and _holds(journal, p["record"], p["quote"])
            out.setdefault(p["request_id"], []).append({**p, "record_held": held})
    return out


# -- grading ----------------------------------------------------------------------------------------------

def _observed(j: dict, observations: list, *, now: datetime | None, others_ran: list = ()) -> tuple[str, bool | None]:
    """(state, occurred) from the signed checks as measured after the answer and by the deadline.

    A hit needs every check seen passing together. A miss needs a check whose last reading, taken in the sealed final
    window, was failing: a failure seen early and then nobody looking is UNRESOLVED. ``others_ran``: positions at
    which an action the founder approved in another ask ran; from the first of them on, nothing here is this answer's."""
    from greg.missions import measured
    due, latest, confounded = _when(j["resolves_by"]), {}, min(others_ran, default=None)
    for place, o in observations:
        if confounded is not None and place > confounded:
            return "CONFOUNDED", None
        at = _when(o.get("at"))
        if o.get("check_id") in j["checks"] and measured(o) and not o.get("failure_class") and not o.get("declined") \
                and at is not None and at <= due:
            latest[o["check_id"]] = (o.get("passed") is True, at)
            if len(latest) == len(j["checks"]) and all(passed for passed, _ in latest.values()):
                return "RESOLVED", True
    if now is None or now < due:
        return "OPEN", None
    if confounded is not None:
        return "CONFOUNDED", None
    late = due - timedelta(seconds=j["final_seconds"])
    return ("RESOLVED", False) if any(not p and at >= late for p, at in latest.values()) else ("UNRESOLVED", None)


def _facts(journal, place: dict) -> tuple[dict, dict, set]:
    """Receipted observations and founder-signed endings by mission, and the actions that ran, with their positions.
    A row that is malformed, cites no retained receipt, or has no signature behind it, is not evidence here. The
    receipt is shown to exist; what it says is not judged again (the engine judged it when it wrote the row)."""
    from greg.founder import accepted_body
    from greg.goal_gravity import signed_commands
    observed, ended, ran, endings = {}, {}, set(), None
    for e in journal.replay("mission."):
        p, at = e.payload, place[e.event_id]
        mid = p.get("mission_id")
        if not isinstance(mid, str):
            continue
        if e.type == "greg.mission.observed":
            receipt = p.get("receipt")
            held = journal.ledger.find(receipt) if isinstance(receipt, str) else None
            if held is not None and held.record_type == "receipt" and isinstance(p.get("check_id"), str):
                observed.setdefault(mid, []).append((at, p))
        elif e.type == "greg.mission.action":
            ran.add((mid, p.get("action_id"), at))
        elif e.type == "greg.mission.lifecycle" and p.get("state") in ("ABANDONED", "SUPERSEDED"):
            endings = signed_commands(journal, "LIFECYCLE") if endings is None else endings
            digest = p.get("command_digest")
            said = accepted_body(endings[digest]) if isinstance(digest, str) and digest in endings else None
            if said and (said.get("mission_id"), said.get("state")) == (mid, p["state"]):
                ended[mid] = _when(e.occurred_at)
    return observed, ended, ran


def _score_against(j: dict, answer: str, occurred: bool | None) -> dict | None:
    if occurred is None:
        return None
    return {"occurred": occurred, "brier": round((j["if"][answer]["p"] - occurred) ** 2, 4),
            "baselines": {b: None if j["baselines"][b][answer] == j["if"][answer]["p"] else
                          round((j["baselines"][b][answer] - occurred) ** 2, 4) for b in BASELINES}}


def rows(journal, *, now: datetime | None = None, book=None) -> list[dict]:
    """Every ask that carried a forecast, in ledger order, with the counted answer and how the forecast fared.

    Without ``now`` no deadline is taken to have passed, so only what already came true is resolved."""
    asked = [e for e in journal.replay("decision.requested") if e.payload.get("judgment") is not None
             and e.event_id == fact_id("decision.requested", e.payload.get("request_id"))]
    if not asked:
        return []
    from greg.missions import MissionBook
    book = book or MissionBook(journal)
    place = journal.positions()
    answered = {(e.payload.get("request_id"), str(e.payload.get("command_digest"))): place[e.event_id]
                for e in journal.replay("decision.answered") if isinstance(e.payload.get("request_id"), str)}
    observed, ended, ran = _facts(journal, place)
    approved = {}                                      # mission -> request id -> action the founder approved in it
    for rid, a in book.answers.items():
        if a.get("answer") == "approve" and rid in book.requests:
            approved.setdefault(book.requests[rid].get("mission_id"), {})[rid] = book.requests[rid].get("action_id")
    dropped = {}
    for e in journal.replay("decision.withdrawn"):
        dropped.setdefault(str(e.payload.get("request_id")), place[e.event_id])
    reports, out = _reports(journal), []
    for e in asked:
        p, j = e.payload, e.payload["judgment"]
        rid, mid = p["request_id"], p.get("mission_id")
        why = _invalid(j)
        j = j if isinstance(j, dict) else {}
        row = {"request_id": rid, "mission_id": mid, "category": j.get("category"), "resolves_by": j.get("resolves_by"),
               "same_protocol": j.get("protocol") == PROTOCOL_DIGEST, "answer": None, "position": None, "p": None,
               "disagreed": None, "state": "INVALID", "why": why, "grade": None, "evidence": None, "occurred": None,
               "internal": None, "outside": None, "founder_testimony": None}
        out.append(row)
        if why:
            continue
        counted = book.answers.get(rid)
        answer = counted.get("answer") if counted else None
        if answer not in ANSWERS:                       # still sealed: the row says nothing about what it says
            row["state"] = "WITHDRAWN" if rid in book.withdrawn else "UNANSWERED"
            continue
        since = answered[(rid, str(counted["command_digest"]))]
        row.update(answer=answer, position=j["position"], p=j["if"][answer]["p"],
                   disagreed=None if j["position"] is None else j["position"] != answer)
        action = p.get("action_id")
        until = dropped.get(rid)
        used = until is not None and any(m == mid and a == action and since < at < until for m, a, at in ran)
        # the book voids only authority that was never used; a withdrawal is judged by what ran before it
        voided = answer == "approve" and (rid in book.voided or (rid in book.withdrawn and not used))
        others = {a for other, a in approved.get(mid, {}).items() if other != rid and a != action
                  or other != rid and answer == "reject"}
        state, internal = _observed(j, [(at, o) for at, o in observed.get(mid, []) if since < at], now=now,
                                    others_ran=[at for m, a, at in ran if m == mid and a in others and at > since])
        mine = reports.get(rid, [])
        testimony = {r["occurred"] for r in mine if r["source"] not in OUTSIDE}
        said = {r["occurred"] for r in mine if r["source"] in OUTSIDE}
        row["founder_testimony"] = testimony.pop() if len(testimony) == 1 else None
        if voided or (internal is not True and mid in ended and ended[mid] < _when(j["resolves_by"])):
            row["state"] = "CENSORED"      # the answer was undone unused, or the mission ended early: never a miss
            continue
        row["internal"] = _score_against(j, answer, internal)
        row["outside"] = _score_against(j, answer, next(iter(said))) if len(said) == 1 else None
        row["state"] = "DISPUTED" if len(said) > 1 else "RESOLVED" if said else state
        if row["state"] == "RESOLVED":
            row["grade"] = "outside" if said else "internal"
            row["occurred"] = row[row["grade"]]["occurred"]
            row["evidence"] = ("internal_observation" if not said else "record_held"
                               if any(r["record_held"] for r in mine) else "declared_outside")
    return out


def _pool(all_rows: list[dict], pool: str) -> list[dict]:
    """Every forecast one kind of evidence scored. An outside report never takes a row out of the internal pool."""
    return [{"mission_id": r["mission_id"], "category": r["category"], "p": r["p"], "disagreed": r["disagreed"], **r[pool]}
            for r in all_rows if r["same_protocol"] and r[pool] is not None]


def _by_mission(pairs) -> list[float]:
    missions = {}
    for mission, value in pairs:
        missions.setdefault(mission, []).append(value)
    return [sum(v) / len(v) for _, v in sorted(missions.items())]


def versus(pool: list[dict], baseline: str, *, covered: bool = True) -> dict:
    """Forecast minus baseline Brier, averaged within each mission, with a bootstrap interval over missions. Rows
    where both said the same number compare nothing and are left out, and counted. Without coverage nothing is better."""
    differ = [r for r in pool if r["baselines"][baseline] is not None]
    d = _by_mission((r["mission_id"], r["brier"] - r["baselines"][baseline]) for r in differ)
    n = len(d)
    out = {"missions": n, "same_number": len(pool) - len(differ), "difference": None, "interval": None,
           "verdict": "too few missions"}
    if n < 2:
        return out
    rng, draws = random.Random(PROTOCOL["scoring"]["seed"]), PROTOCOL["scoring"]["resamples"]
    means = sorted(sum(rng.choices(d, k=n)) / n for _ in range(draws))
    mean, low, high = sum(d) / n, means[int(0.025 * draws)], means[int(0.975 * draws) - 1]
    if n >= EXPLORATORY:
        out["verdict"] = ("worse" if low > 0 and mean >= EFFECT else "exploratory: no verdict yet" if n < CONFIRMATORY
                          else "too many unresolved" if not covered else "better" if high < 0 and mean <= -EFFECT else "no demonstrated difference")
    return {**out, "difference": round(mean, 4), "interval": [round(low, 4), round(high, 4)]}


def suspended(all_rows: list[dict]) -> list[str]:
    """The baselines this forecaster is shown to be worse than, in either evidence pool, by the frozen rule."""
    pools = [_pool(all_rows, g) for g in ("internal", "outside")]
    return [b for b in BASELINES if any(versus(pool, b)["verdict"] == "worse" for pool in pools)]


def _brief(pool: list[dict]) -> dict:
    d = _by_mission((r["mission_id"], r["brier"]) for r in pool)
    return {"n": len(pool), "missions": len(d), "brier": round(sum(d) / len(d), 4) if d else None}


def _score(pool: list[dict], covered: bool) -> dict:
    from memory.causal import CausalMemory        # the Kernel's calibration table, not a second one
    return {**_brief(pool), "versus": {b: versus(pool, b, covered=covered) for b in BASELINES},
            "calibration": CausalMemory.calibrate([(r["p"], r["occurred"]) for r in pool]) if pool else None,
            "by_category": {c: _brief([r for r in pool if r["category"] == c]) for c in sorted(
                {r["category"] for r in pool})}}


def report(journal, *, now: datetime, all_rows: list[dict] | None = None) -> dict:
    """Read-only. The metric is ``graded_by_outside_evidence``."""
    all_rows = rows(journal, now=now) if all_rows is None else all_rows
    ours = [r for r in all_rows if r["same_protocol"]]
    inside, outside = _pool(all_rows, "internal"), _pool(all_rows, "outside")
    states, classes = {}, {k: 0 for k in ("internal_observation", "declared_outside", "record_held")}
    for r in all_rows:
        states[r["state"]] = states.get(r["state"], 0) + 1
        if r["evidence"] and r["same_protocol"]:
            classes[r["evidence"]] += 1
    held = [r for r in ours if r["disagreed"] is not None]
    run = next((i for i, r in enumerate(reversed(held)) if r["disagreed"]), len(held))
    answered = [r for r in all_rows if r["answer"]]
    coverage = _coverage(all_rows)
    covered = _covered(coverage, [a for a in ANSWERS if any(r["answer"] == a for r in answered)])
    scored = _score(outside, covered)
    return {"graded_by_outside_evidence": len(outside),
            "evidence": {**classes, "independently_verified": 0,
                         "founder_testimony_not_counted": sum(r["founder_testimony"] is not None for r in all_rows)},
            "protocol": PROTOCOL_DIGEST, "forecaster": PROTOCOL["arms"]["forecast"],
            "absent_arms": {k: v for k, v in PROTOCOL["arms"].items() if v.startswith("ABSENT")},
            "forecasts": len(all_rows), "states": states,
            "not_pooled": sum(not r["same_protocol"] for r in all_rows),
            "asks_without_forecast_after_a_fault": len(journal.replay("judgment.unavailable")),
            "suspended": suspended(all_rows),
            "retain_eligible": all(v["verdict"] == "better" for v in scored["versus"].values()),
            "outside": scored, "internal": _score(inside, covered), "coverage": coverage,
            "contradicted": [r["request_id"] for r in ours if r["internal"] and r["outside"]
                             and r["internal"]["occurred"] != r["outside"]["occurred"]],
            "founder": {"approved": sum(r["answer"] == "approve" for r in answered), "answered": len(answered),
                        "forecast_made": False, "note": "a description only: GREG does not forecast your answers"},
            "positions_answered": len(held), "founder_disagreed": sum(r["disagreed"] for r in held),
            "agreement_run": run, "when_founder_disagreed": _brief([r for r in inside if r["disagreed"]]),
            "when_founder_agreed": _brief([r for r in inside if r["disagreed"] is False]),
            "limits": PROTOCOL["limits"], "rows": all_rows, "authority_created": False}
