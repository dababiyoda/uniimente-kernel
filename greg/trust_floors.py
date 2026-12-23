"""Trust floors under a venture's books (directive section 44, ask S44.A2).

"Revenue generated through deception is failure. Engagement that destroys trust is failure." A venture's objective is a
vector, not a revenue total: money is one component, and trust is a floor under it, never a weight traded against it.
While a floor is broken GREG makes no compounding claim for the venture, whatever it earned: ``venture_books.books``
withholds its reinvestable surplus and node N7 (``greg.path.venture_compounding``) does not close on it. The other
ventures are not affected.

Two floors, both read from facts the body already records. Nothing here writes, asks, spends or grants.

- **claims_stand**: every outcome the venture was paid for still stands. Broken by Alfonso's latest signed verdict on
  the closure (or its appraisal) being a rejection, by a REFUTED appraisal, or by a measurement under the closure that
  later failed on the same input (``greg.corrections``, REPLICATION_FAILED), until a later record requalifies it. An
  acceptance given first does not outlive a rejection given after it. A source that merely moved on (a shared bank
  export that grew) is not a broken floor.
- **paid_is_delivered**: money taken is followed by the outcome it paid for. Broken by a case whose payment was
  reconciled and whose mission ended, or ran past its signed horizon, without being achieved. One payment reference in
  one venture is one obligation: the latest case signed for it carries it, and an achieved case for it settles it. A
  paid case still inside its horizon is ``owed``, not broken.

What the ledger cannot see is listed in ``not_measured`` on every vector, so a held floor is never read as proof that
customers are content. A refund is not read here yet: until it is, a case refunded instead of delivered stays broken.
"""
from __future__ import annotations

from datetime import datetime, timezone

from greg.journal import Journal

HELD, BROKEN = "HELD", "BROKEN"
IMPUGNING = ("REPLICATION_FAILED", "APPRAISAL_REFUTED")
NOT_MEASURED = ("complaints made outside GREG", "refunds and chargebacks", "attention or engagement cost to people",
                "whether a buyer would buy again")


def _cases(journal: Journal) -> tuple[dict, set]:
    """(mission_id -> (venture, reference) for every registered venture case, in registration order; the missions among
    them whose latest payment reading passed)."""
    cases, checks, latest = {}, {}, {}
    for e in journal.replay("mission.registered"):
        spec = e.payload["spec"]
        paid = [c for c in spec.get("success_checks", []) if c["sensor"].get("capability") == "business.reconcile"]
        if spec.get("venture") and paid:
            mid = e.payload["mission_id"]
            cases[mid] = (spec["venture"], str(paid[0]["sensor"]["params"].get("reference")))
            checks[mid] = {c["check_id"] for c in paid}
    for e in journal.replay("mission.observed"):
        if e.payload["check_id"] in checks.get(e.payload["mission_id"], ()):
            latest[(e.payload["mission_id"], e.payload["check_id"])] = bool(e.payload["passed"])
    return cases, {mid for mid, names in checks.items() if all(latest.get((mid, c)) for c in names)}


def _claim_breaks(journal: Journal, cases: dict) -> dict:
    """mission_id -> why the outcome it was paid for no longer stands."""
    closures, breaks, verdicts = {}, {}, {}
    for kind in ("mission.achieved", "mission.appraised"):
        for e in journal.replay(kind):
            if e.payload.get("mission_id") in cases:
                closures[e.event_id] = e.payload["mission_id"]
    for e in journal.replay("critique.recorded"):      # ledger order: the founder's last verdict is the one that holds
        mid = closures.get(e.payload.get("target_event_id"))
        if mid and e.payload.get("verdict") in ("accept", "reject"):
            verdicts[mid] = e
    for mid, e in verdicts.items():
        if e.payload["verdict"] == "reject":
            breaks.setdefault(mid, []).append({"why": "the founder rejected the outcome in a signed critique",
                                               "evidence": e.payload["critique_id"]})
    requalified = {e.payload["cause_id"] for e in journal.replay("evidence.requalified")}
    for e in journal.replay("evidence.correction"):
        p = e.payload
        if p["class"] in IMPUGNING and p["cause_id"] not in requalified:
            for mid in {c["mission_id"] for c in p["affected"]["claims"]} & set(cases):
                breaks.setdefault(mid, []).append({"why": f"{p['class']}: {p['why']}", "evidence": p["cause_id"]})
    return breaks


def floors(journal: Journal, now: datetime | None = None) -> dict:
    """venture -> its two floors, each HELD or BROKEN with the cases and records that broke it."""
    from greg.missions import TERMINAL, MissionBook
    cases, paid = _cases(journal)
    if not paid:
        return {}
    now, missions = now or datetime.now(timezone.utc), MissionBook(journal).missions
    out = {cases[mid][0]: {"claims_stand": {"state": HELD, "broken_by": []},
                           "paid_is_delivered": {"state": HELD, "broken_by": [], "owed": []}}
           for mid in cases if mid in paid}
    for mid, causes in _claim_breaks(journal, {m: cases[m] for m in cases if m in paid}).items():
        out[cases[mid][0]]["claims_stand"]["broken_by"] += [{"mission_id": mid, **c} for c in causes]
    for key in dict.fromkeys(cases[mid] for mid in cases if mid in paid):   # one payment reference is one obligation
        carried = [mid for mid in cases if cases[mid] == key]
        if any(missions[mid].status == "ACHIEVED" for mid in carried):
            continue
        last = carried[-1]                      # a superseded or renewed case is carried by the latest one signed for it
        m, floor = missions[last], out[key[0]]["paid_is_delivered"]
        if m.status in TERMINAL:
            why = f"paid under {key[1]}, then {m.status.lower()} without the outcome"
        elif datetime.fromisoformat(m.cone.horizon.replace("Z", "+00:00")) <= now:
            why = f"paid under {key[1]}, and the signed horizon {m.cone.horizon} passed without the outcome"
        else:
            floor["owed"].append(last)
            continue
        floor["broken_by"].append({"mission_id": last, "why": why, "evidence": key[1]})
    for row in out.values():
        for floor in row.values():
            floor["state"] = BROKEN if floor["broken_by"] else HELD
    return out


def broken(row: dict | None) -> list[str]:
    """The broken floors of one venture, in words; empty when both hold or nothing was paid."""
    return [f"{name}: {b['mission_id']} ({b['why']})" for name, floor in (row or {}).items()
            for b in floor["broken_by"]]


def hold(rows: list[dict], by_venture: dict) -> list[dict]:
    """Books rows with each venture's floors applied. A broken floor withholds the surplus and says so; the figure the
    waterfall reached is kept beside it, so what trust cost is visible."""
    for row in rows:
        why = broken(by_venture.get(row["venture"]))
        row["trust_floors"] = BROKEN if why else HELD if row["venture"] in by_venture else "NOTHING_PAID"
        if why:
            row["surplus_before_trust_floors"] = row.get("surplus_for_reinvestment")
            row["surplus_for_reinvestment"] = None
            row["why"] = "a trust floor is broken, so no surplus is claimed: " + "; ".join(why)
    return rows


def vectors(journal: Journal, now: datetime | None = None) -> list[dict]:
    """Each venture's objective vector: money, both floors, what is not measured, and whether a compounding claim may be
    made. A claim needs every floor held and a positive surplus; money never buys back a floor."""
    from greg import venture_books
    by_venture, money = floors(journal, now), {}
    for row in venture_books.books(journal, now):
        money.setdefault(row["venture"], []).append(
            {k: row.get(k) for k in ("currency", "verified_revenue", "surplus_for_reinvestment",
                                     "surplus_before_trust_floors") if k in row})
    out = []
    for venture in sorted(set(by_venture) | set(money)):
        why = broken(by_venture.get(venture))
        if not why and not any(venture_books.reinvestable(m) for m in money.get(venture, [])):
            why = ["no positive surplus after signed obligations and reserves"]
        out.append({"venture": venture, "money": money.get(venture, []), "trust": by_venture.get(venture),
                    "not_measured": list(NOT_MEASURED), "compounding_claim": "REFUSED" if why else "SUPPORTED",
                    **({"why": why} if why else {})})
    return out
