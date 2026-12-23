"""Is the institution getting better at its job? Fourteen measures and a lesson account, read from records alone.

Nothing here writes, decides or grants. A measure that no record supports is ``None`` with the reason, never zero and
never an estimate. Runs signed with a test key count as rehearsals: they fill the operating measures of the body they
ran on, and never the founder-device or collected-money ones.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from greg.journal import Journal

STOP_LIMIT_SECONDS = 60.0
# What a lesson can become. A stated preference is not a demonstrated improvement, so they are never the same row.
LESSONS = ("regression_test", "procedure", "demonstrated_improvement", "refuted_change", "mechanism",
           "corrected_result", "stated_preference", "unconverted")


def _instant(text) -> datetime:
    return datetime.fromisoformat(str(text).replace("Z", "+00:00"))


def _row(value, basis: str, why: str | None = None) -> dict:
    return {"value": value, "basis": basis, **({"unmeasured_because": why} if value is None else {})}


def lessons(journal: Journal) -> list[dict]:
    """Each material experience and what it became. ``unconverted`` is the honest rest: nothing reusable came of it."""
    from greg import sop
    out = []

    def add(event, kind, became, detail):
        out.append({"event_id": event.event_id, "experience": kind, "became": became, "detail": detail})

    closed: set[str] = set()                    # in order: a fix that was reverted reopens its test
    for e in journal.replay():
        if e.type == "greg.critique.regression_closed":
            closed.add(e.payload["regression_id"])
        elif e.type == "greg.critique.regression_reopened":
            closed.discard(e.payload["regression_id"])
    for e in journal.replay("critique.recorded"):
        p = e.payload
        test = p.get("regression")
        if test and test["regression_id"] in closed:
            add(e, "founder_critique", "regression_test", test["regression_id"])
        elif test or p["verdict"] == "reject":
            add(e, "founder_critique", "unconverted", f"open test {test['regression_id']}" if test else "rejected, no test")
        else:
            add(e, "founder_critique", "stated_preference", p["verdict"])
    ratified = sop.ratified(journal)
    for e in journal.replay("sop.proposed"):
        pid = e.payload["procedure_id"]
        add(e, "repeated_verified_run", "procedure", f"{pid} ({'ratified' if pid in ratified else 'waits for you'})")
    reverted = {e.payload["candidate_id"] for e in journal.replay("improvement.reverted")}
    for e in journal.replay("improvement.retained"):
        cid = e.payload["candidate_id"]
        add(e, "measured_change", "refuted_change" if cid in reverted else "demonstrated_improvement", cid)
    for e in journal.replay("improvement.rejected"):
        add(e, "measured_change", "refuted_change", e.payload["candidate_id"])
    for e in journal.replay("deficit.resolved"):
        add(e, "missing_capability", "mechanism", e.payload.get("capability_id"))
    for e in journal.replay("evidence.correction"):
        add(e, "wrong_evidence", "corrected_result", e.event_id)
    # A mission that did not verify is an experience too. A lesson counts only if a later record names that mission.
    taught = {e.payload.get("mission_id") for kind in ("deficit.resolved", "mission.strategy_excluded")
              for e in journal.replay(kind)}
    settled = set(sop.verified_appraisals(journal)) | sop.awaiting_appraisal(journal) | taught
    verdicts = {e.payload["mission_id"]: e for e in journal.replay("mission.appraised")}
    for mid, e in verdicts.items():
        if mid not in settled:
            add(e, "failed_appraisal", "unconverted", f"{mid}: {e.payload.get('verdict')}")
    return out


def _stops(home) -> list[float]:
    """Signature to confirmed cessation, in seconds, for every STOP this body's guard confirmed."""
    from greg import stopguard
    settings = stopguard.configured(home) if home else None
    if not settings:
        return []
    state = stopguard._state(stopguard.Paths(settings["directory"]), settings["public_key"])
    return [s["latch_to_confirmed_seconds"] for s in [*state["cleared"], state["stop"] or {}]
            if s.get("latch_to_confirmed_seconds") is not None]


def scorecard(journal: Journal, home: str | Path | None = None) -> dict:
    from greg import compounding, metrics, resilience, sop, venture_books
    events = journal.replay()
    verified = set(sop.verified_appraisals(journal))
    costs = sop._mission_costs(journal)
    span = (_instant(events[-1].occurred_at) - _instant(events[0].occurred_at)).total_seconds() / 604800 if events else 0
    opened = {e.payload["deficit_id"]: e.payload.get("mission_id") for e in journal.replay("deficit.opened")}
    resolved = {e.payload["deficit_id"] for e in journal.replay("deficit.resolved")}
    formed = [d for d in resolved if opened.get(d) in verified]
    acknowledged = {e.payload.get("mission_id") for e in journal.replay("propagation.ack")} - {None}
    attempts: dict[tuple, int] = {}
    for e in journal.replay("mission.action"):
        p = e.payload
        if p.get("status") == "DONE":
            attempt = (p["mission_id"], p["action_id"], p.get("attempt"))
            attempts[attempt] = attempts.get(attempt, 0) + 1
    recovery = resilience.summary(journal)["episodes"]
    reuse = compounding.retained_reuse(journal)["reuses"]
    stops = _stops(home)
    money: dict[str, float] = {}
    for row in venture_books.books(journal):
        money[row["currency"]] = money.get(row["currency"], 0.0) + float(row["verified_revenue"])
    n = len(verified)
    known = all(costs[m]["cost_known"] for m in verified)
    account = lessons(journal)
    converted = sum(x["became"] != "unconverted" for x in account)
    no_outcome = "no mission has been independently verified yet"
    measures = {
        "verified_founder_device_closures": _row(metrics.vepmc(journal)["VEPMC"],
                                                 "all nine VEPMC conditions, founder key"),
        "verified_outcomes": _row(n, "missions the separate appraiser verified"),
        "developmental_closures_per_week": _row(round(len(formed) / span, 3) if span >= 1 else None,
                                                "a capability GREG found missing, formed, and used to a verified end",
                                                "less than a week of records"),
        "cross_organ_acknowledged_missions": _row(len(acknowledged), "missions with a signed organ acknowledgement"),
        "deficits_resolved": _row(f"{len(resolved)} of {len(opened)}", "missing capabilities found, and resolved"),
        "failures_recovered": _row(f"{recovery['recovered']} of {recovery['failures']}", "checks that failed, then passed"),
        "recovered_without_founder": _row(recovery["recovered_without_founder"], "share of recoveries with no answer from you",
                                          "nothing has failed and recovered"),
        "attempts_done_twice": _row(sum(c - 1 for c in attempts.values()), "one attempt recorded done more than once; must be 0"),
        "founder_interventions_per_outcome": _row(
            round(sum(sum(costs[m]["interventions"].values()) for m in verified) / n, 3) if n else None,
            "questions and your own steps, per verified mission", no_outcome),
        "founder_minutes_per_outcome": _row(None, "your attention", "GREG does not watch how long you spend, and the time "
                                                                      "between a question and your answer is not attention"),
        "model_cost_usd_per_outcome": _row(
            round(sum(costs[m]["model_cost_usd"] for m in verified) / n, 6) if n and known else None,
            "model spend; the computer's own running cost is not metered",
            "a model call did not report its cost" if n else no_outcome),
        "stop_seconds_worst": _row(max(stops) if stops else None, f"guard-confirmed; the limit is {STOP_LIMIT_SECONDS:.0f} s",
                                   "no guard-confirmed STOP on this body"),
        "capabilities_reused_by_other_missions": _row(len({r["capability_id"] for r in reuse}) if reuse else 0,
                                                       "formed for one mission, used by a later different one"),
        "verified_collected_value": _row(money or None, "delivered and paid, per currency", "no collected payment is verified"),
    }
    return {"measures": measures, "lessons": {"experiences": len(account), "converted": converted,
                                              "by_kind": {k: sum(x["became"] == k for x in account) for k in LESSONS},
                                              "unconverted": [x for x in account if x["became"] == "unconverted"][-20:]},
            "read_only": True}
