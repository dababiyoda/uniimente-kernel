"""Trust floors under a venture's books (directive section 44, ask S44.A2).

"Revenue generated through deception is failure. Engagement that destroys trust is failure." A venture's objective is a
vector, not a revenue total: money is one component, and trust is a floor under it, never a weight traded against it.
A broken case always stays listed, with its cause and its price. What it does to the venture depends on whether it is
material (``standing``):

- **IMPAIRED**, not material: the money of every broken case still counted as revenue comes off the surplus, because it
  may have to be paid back. What was already refunded or charged back is out of the revenue, and is not taken twice. One failure among sound cases does not end an otherwise sound venture's claim.
- **BROKEN**, material: no surplus is claimed and node N7 (``greg.path.venture_compounding``) does not close on the
  venture, whatever it earned. Material means Alfonso marked the rejection a breach of trust, law or safety
  (``critique`` with ``breach``), or broken cases are at least as many as sound ones. That second rule is a default,
  not a founder ruling.

The other ventures are not affected.

Two floors, both read from facts the body already records. Nothing here writes, asks, spends or grants.

- **claims_stand**: every outcome the venture was paid for still stands. Broken by Alfonso's latest signed verdict on
  the closure (or its appraisal) being a rejection (a delegated device may reject, but only the founder key lifts it), by a REFUTED appraisal, or by a measurement under the closure that
  later failed on the same input (``greg.corrections``, REPLICATION_FAILED), until a later record requalifies it. An
  acceptance given first does not outlive a rejection given after it. A source that merely moved on (a shared bank
  export that grew) is not a broken floor.
- **paid_is_delivered**: money taken is followed by the outcome it paid for. Broken by a case whose payment was
  reconciled and whose mission ended, or ran past its signed horizon, without being achieved, or by a
  case that closed on a confirmation GREG wrote itself: that is not the buyer's word. One payment reference in
  one venture is one obligation: the latest case signed for it carries it, and an achieved case for it, or the whole
  price returned in the statement Alfonso exports (``greg.business_loop.after_life``), settles it. A paid case still inside its horizon is ``owed``, not broken.

What the ledger cannot see is listed in ``not_measured`` on every vector, so a held floor is never read as proof that
customers are content. A refund returns the money of an undelivered case; it does not lift a rejection.
"""
from __future__ import annotations

from datetime import datetime, timezone

from greg.journal import Journal

HELD, IMPAIRED, BROKEN, NOTHING_PAID = "HELD", "IMPAIRED", "BROKEN", "NOTHING_PAID"
IMPUGNING = ("REPLICATION_FAILED", "APPRAISAL_REFUTED")
NOT_MEASURED = ("complaints made outside GREG", "refunds and chargebacks missing from the exported statement",
                "attention or engagement cost to people",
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


def _served(journal: Journal, mid: str, spec: dict) -> bool:
    """False when GREG produced the evidence that the buyer was served (found in review of #506)."""
    from greg.asks import human_work
    from greg.path import _greg_wrote_human_evidence
    own = {c for s in spec.get("strategies", []) if not human_work(s.get("function") or s.get("capability"))
           for c in s.get("advances", [])}
    return "outcome_confirmed" not in own and not _greg_wrote_human_evidence(journal, mid, spec)


def _returned(spec: dict) -> bool:
    """True when the exported statement shows the whole price went back to the buyer."""
    from greg.business_loop import TERMINATED, after_life
    [paid] = [c for c in spec["success_checks"] if c["sensor"].get("capability") == "business.reconcile"][:1]
    return after_life(paid["sensor"]["params"])["state"] == TERMINATED


def _claim_breaks(journal: Journal, cases: dict) -> dict:
    """mission_id -> why the outcome it was paid for no longer stands."""
    closures, breaks, verdicts = {}, {}, {}
    for kind in ("mission.achieved", "mission.appraised"):
        for e in journal.replay(kind):
            if e.payload.get("mission_id") in cases:
                closures[e.event_id] = e.payload["mission_id"]
    by_founder = {e.payload["digest"] for e in journal.replay("command.accepted") if e.payload.get("signer") == "founder"}
    for e in journal.replay("critique.recorded"):      # ledger order: the last verdict is the one that holds
        mid, word = closures.get(e.payload.get("target_event_id")), e.payload.get("verdict")
        if mid and (word == "reject" or word == "accept" and (mid not in verdicts
                                                              or e.payload["command_digest"] in by_founder)):
            verdicts[mid] = e
    for mid, e in verdicts.items():
        if e.payload["verdict"] == "reject":
            breaks.setdefault(mid, []).append({"why": "the founder rejected the outcome in a signed critique",
                                               "evidence": e.payload["critique_id"],
                                               **({"breach": e.payload["breach"]} if e.payload.get("breach") else {})})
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
        if any(missions[mid].status == "ACHIEVED" and _served(journal, mid, missions[mid].spec) for mid in carried):
            continue
        last = carried[-1]                      # a superseded or renewed case is carried by the latest one signed for it
        m, floor = missions[last], out[key[0]]["paid_is_delivered"]
        if _returned(m.spec):
            continue
        if m.status == "ACHIEVED":
            why = f"paid under {key[1]}, then closed on a confirmation GREG wrote itself, not the buyer's"
        elif m.status in TERMINAL:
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


def standing(row: dict | None, sound: set) -> tuple[str, list[str]]:
    """(state, the material reasons) of one venture from its floors and its closed cases that no floor broke."""
    if row is None:
        return NOTHING_PAID, []
    causes = [b for floor in row.values() for b in floor["broken_by"]]
    failed = {b["mission_id"] for b in causes}
    if not failed:
        return HELD, []
    material = [f"{b['mission_id']}: marked a {b['breach']} breach by the founder" for b in causes if b.get("breach")]
    if len(failed) >= len(sound - failed):
        material.append(f"{len(failed)} broken case(s) against {len(sound - failed)} sound")
    return (BROKEN if material else IMPAIRED), material


def hold(rows: list[dict], by_venture: dict, closed: dict) -> list[dict]:
    """Books rows with each venture's floors applied. ``closed``: mission_id -> (venture, currency, amount) as counted
    in revenue at its signed price; what a row's ``after_life`` says was kept of it is what is still at risk. The figure the waterfall reached is kept beside the one left, so what trust cost is visible."""
    from decimal import Decimal
    for row in rows:
        floors_, venture = by_venture.get(row["venture"]), row["venture"]
        state, material = standing(floors_, {mid for mid, c in closed.items() if c[0] == venture})
        row["trust_floors"], why = state, broken(floors_)
        if not why:
            continue
        failed = {b["mission_id"] for floor in floors_.values() for b in floor["broken_by"]}
        kept = {mid: life["net"] for mid, life in row.get("after_life", {}).items() if life.get("net") is not None}
        at_risk = sum((Decimal(kept.get(mid, c[2])) for mid, c in closed.items()
                       if mid in failed and c[1] == row["currency"]), Decimal(0))
        surplus = row.get("surplus_for_reinvestment")
        row.update(broken_cases=why, revenue_at_risk=str(at_risk), surplus_before_trust_floors=surplus)
        if state == BROKEN:
            row["surplus_for_reinvestment"] = None
            row["why"] = "a trust floor is broken, so no surplus is claimed: " + "; ".join(why + material)
        elif surplus is not None:
            row["surplus_for_reinvestment"] = str(max(Decimal(surplus) - at_risk, Decimal("0.00")))
            row["why"] = "the revenue of broken cases may have to be paid back, so it is off the surplus: " + "; ".join(why)
    return rows


def vectors(journal: Journal, now: datetime | None = None) -> list[dict]:
    """Each venture's objective vector: money, both floors, what is not measured, and whether a compounding claim may be
    made. A claim needs a standing that is not BROKEN and a positive surplus; money never buys back a material
    breach."""
    from greg import venture_books
    by_venture, money = floors(journal, now), {}
    closed = venture_books._closed_cases(journal)
    for row in venture_books.books(journal, now):
        money.setdefault(row["venture"], []).append(
            {k: row.get(k) for k in ("currency", "verified_revenue", "surplus_for_reinvestment", "revenue_at_risk",
                                     "surplus_before_trust_floors") if k in row})
    out = []
    for venture in sorted(set(by_venture) | set(money)):
        state, material = standing(by_venture.get(venture), {mid for mid, c in closed.items() if c[0] == venture})
        why = broken(by_venture.get(venture)) + material if state == BROKEN else []
        if not why and not any(venture_books.reinvestable(m) for m in money.get(venture, [])):
            why = ["no positive surplus after signed obligations, reserves and revenue at risk"]
        out.append({"venture": venture, "money": money.get(venture, []), "standing": state,
                    "trust": by_venture.get(venture), "not_measured": list(NOT_MEASURED),
                    "compounding_claim": "REFUSED" if why else "SUPPORTED", **({"why": why} if why else {})})
    return out
