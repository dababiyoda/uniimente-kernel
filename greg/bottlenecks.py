"""Bottlenecks across missions: what keeps GREG's missions waiting, measured from the ledger, and the two asks it raises.

Directive section 60 ("Mature GREG may legitimately say: ... Existing software is cheaper than building this
capability. Building this adapter costs approximately X. ... A human employee is currently the bottleneck.") and
section 62 ("What recurring bottleneck blocks the core mission? Then compare: internal process; software; external
provider; partnership; service; company; nonprofit; shared infrastructure; institution. Do not create legal entities
because organizational complexity feels sophisticated.").

* **Attribution.** Every founder ask a mission raised kept that mission waiting from the ask's ``created_at`` until
  it closed: a withdrawal, an answer the mission book counts (except for an ask that stays open until its work is
  observed), or the mission's end; an ask still open waits until ``now``. Each wait is attributed to one cause: a
  person's work (``human:<resource>``), another resource (``resource:<resource>``) or a founder decision
  (``decision:<kind>``). This module's own asks, and asks no mission raised, are not counted.
* **HUMAN_BOTTLENECK.** When a person's work is the largest measured cause of waiting, across at least
  ``HUMAN_MISSIONS`` missions and ``MIN_SECONDS``, GREG says so. Its options price building automation from this
  body's own build history (``genesis.built`` costs and the deficit-to-resolution time of each build), or say it is
  unpriced when the history is empty.
* **RECURRING_BOTTLENECK.** When one cause has kept at least ``RECURRING_MISSIONS`` missions waiting, GREG compares
  section 62's organizational forms, cheapest first, and recommends the cheapest one not yet tried: each earlier ask
  about the same cause that was closed, and after which the cause again blocked enough missions, moves the
  recommendation one form on. A legal form is only ever the founder's own act.

Both asks are records (greg.asks ANSWER_ONLY_RECORDS): an answer hires no one, buys nothing and forms nothing. One
ask per cause at a time; a new one only when the waits recorded after the last one closed meet the threshold again
(the COMPUTE asks' epochs, greg/compute.py). Read-only apart from the asks it records.
"""
from __future__ import annotations

from datetime import datetime, timezone
from statistics import median

from greg import asks
from greg.journal import Journal, fact_id
from provenance.ledger import sha256_json

HUMAN_BOTTLENECK = "HUMAN_BOTTLENECK"
RECURRING_BOTTLENECK = "RECURRING_BOTTLENECK"
OWN_KINDS = (HUMAN_BOTTLENECK, RECURRING_BOTTLENECK)
HUMAN_RESOURCES = ("human_worker", "professional")
MIN_SECONDS = 3600.0          # declared, not learned: an hour of mission waiting before GREG raises either ask
HUMAN_MISSIONS = 2
RECURRING_MISSIONS = 3

# Section 62's forms in its own order, which is also the order of commitment: each later form costs more to set up
# and to undo. (form, cost, expected effect). The first costs nothing in money, as every resource ask requires.
FORMS = (
    ("internal process: a ratified SOP or pre-approved step for this recurring wait",
     "none in money; your time to ratify it", "the recurring wait is answered by a procedure you signed once"),
    ("software: an installed tool or a capability GREG builds and you attach",
     "build or licence cost, priced in the evidence where history allows", "the wait disappears where software can do the work"),
    ("external provider: a contractor or vendor you engage for this work",
     "provider fees; you engage them, GREG contacts no one", "the work has a dedicated owner outside GREG"),
    ("partnership: an agreement with an organization that already does this work",
     "negotiation time and shared terms; you agree them", "the capacity of an established partner"),
    ("service: a recurring paid service", "a recurring fee you approve",
     "a standing service level for this work"),
    ("company: a separate company for this function", "legal formation and running costs; your own legal act, "
     "GREG creates no entity", "a durable owner for a large recurring function"),
    ("nonprofit: a nonprofit for this function", "legal formation and governance costs; your own legal act, "
     "GREG creates no entity", "a mission-bound owner where the work is public-benefit"),
    ("shared infrastructure: infrastructure shared with others facing the same constraint",
     "coordination costs; agreed by you", "the constraint is solved once for several parties"),
    ("institution: a standing institution for this constraint", "the highest setup and governance cost; your own "
     "legal act, GREG creates no entity", "a permanent public answer to the constraint"),
)
DO_NOTHING = ("do nothing: missions keep waiting on this cause", "none",
              "missions continue and finish later; nothing is bought, hired or formed")


def _when(value) -> datetime | None:
    if not value:
        return None
    try:
        out = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return out if out.tzinfo else out.replace(tzinfo=timezone.utc)


def _at(event) -> datetime | None:
    """When an event happened: its own recorded ``at`` (the body's clock), else when it was appended."""
    return _when(event.payload.get("at")) or _when(event.occurred_at)


def cause(request: dict) -> str:
    resource = request.get("resource")
    if resource in HUMAN_RESOURCES:
        return f"human:{resource}"
    if resource:
        return f"resource:{resource}"
    return f"decision:{request.get('kind')}"


def waits(journal: Journal, now: datetime) -> list[dict]:
    """Every mission's wait on a founder ask: request id, mission, cause, seconds, open, ledger position."""
    from greg.missions import MissionBook
    decisions = journal.replay("decision.")
    still_open = {r["request_id"] for r in asks.open_requests(decisions, counted=MissionBook(journal).answers)}
    positions = journal.positions("")
    closing: dict = {}
    for e in decisions:
        if e.type in ("greg.decision.answered", "greg.decision.withdrawn"):
            closing.setdefault(e.payload.get("request_id"), []).append((e.type, _at(e)))
    ended = {}
    for e in journal.replay("mission."):
        p = e.payload
        if e.type == "greg.mission.achieved" or (e.type == "greg.mission.lifecycle"
                                                 and p.get("state") in ("ABANDONED", "SUPERSEDED")):
            ended.setdefault(p.get("mission_id"), _at(e))
    out = []
    for e in decisions:
        p = e.payload
        if e.type != "greg.decision.requested" or e.event_id != fact_id("decision.requested", p.get("request_id")):
            continue
        if p.get("kind") in OWN_KINDS or not p.get("mission_id") \
                or (p.get("evidence") or {}).get("function") == "human.follow_up":     # beside the wait, never a second one
            continue
        start = _when(p.get("created_at")) or _when(e.occurred_at)
        rid = p["request_id"]
        ends = [] if rid in still_open else [
            at for kind, at in closing.get(rid, []) if at is not None
            and (kind == "greg.decision.withdrawn" or p.get("kind") not in asks.OPEN_UNTIL_OBSERVED)]
        if ended.get(p["mission_id"]):
            ends.append(ended[p["mission_id"]])       # a mission that ended waits on nothing
        end = min(ends + [now])
        if start is None:
            continue
        out.append({"request_id": rid, "mission_id": p["mission_id"], "kind": p.get("kind"), "cause": cause(p),
                    "seconds": max(0.0, (end - start).total_seconds()), "open": end == now,
                    "position": positions.get(e.event_id, 0)})
    return out


def attribute(journal: Journal, now: datetime, *, after: int | None = None) -> dict:
    """Waiting by cause, largest first: {cause: {seconds, missions, asks}}. ``after`` keeps only asks recorded after
    that ledger position."""
    table: dict = {}
    for w in waits(journal, now):
        if after is not None and w["position"] <= after:
            continue
        row = table.setdefault(w["cause"], {"seconds": 0.0, "missions": set(), "asks": 0})
        row["seconds"] += w["seconds"]
        row["missions"].add(w["mission_id"])
        row["asks"] += 1
    ranked = sorted(table.items(), key=lambda kv: (-kv[1]["seconds"], kv[0]))
    return {c: {"seconds": round(r["seconds"], 3), "missions": sorted(r["missions"]), "asks": r["asks"]}
            for c, r in ranked}


def build_history(journal: Journal) -> dict:
    """What building a capability has cost on this body: per deficit that was built for, the builder calls' booked
    cost and the time from the deficit to its resolution. Medians over the builds whose figures are known."""
    opened = {e.payload.get("deficit_id"): _when(e.payload.get("at") or e.occurred_at)
              for e in journal.replay("deficit.opened")}
    resolved = {}
    for e in journal.replay("deficit.resolved"):
        resolved.setdefault(e.payload.get("deficit_id"), _when(e.payload.get("at") or e.occurred_at))
    costs: dict = {}
    for e in journal.replay("genesis.built"):
        costs.setdefault(e.payload.get("deficit_id"), []).append(e.payload.get("cost_usd"))
    builds = []
    for did, booked in costs.items():
        known = all(isinstance(c, (int, float)) and not isinstance(c, bool) for c in booked)
        start, end = opened.get(did), resolved.get(did)
        builds.append({"deficit_id": did, "builder_calls": len(booked),
                       "cost_usd": round(sum(booked), 6) if known else None,
                       "seconds": (end - start).total_seconds() if start and end else None})
    priced = [b["cost_usd"] for b in builds if b["cost_usd"] is not None]
    timed = [b["seconds"] for b in builds if b["seconds"] is not None]
    return {"builds": len(builds), "priced": len(priced), "timed": len(timed),
            "median_cost_usd": round(median(priced), 6) if priced else None,
            "median_seconds": round(median(timed), 3) if timed else None}


def _price(history: dict) -> str:
    if not history["priced"]:
        return "unpriced: no build on this body's ledger has a known cost"
    hours = f", {history['median_seconds'] / 3600:.1f} h median from deficit to resolution" \
        if history["median_seconds"] is not None else ""
    return (f"approximately ${history['median_cost_usd']:.2f} per capability (median of {history['priced']} "
            f"build(s) on this body{hours})")


def state(journal: Journal, kind: str, cause_name: str) -> dict:
    """This module's asks of ``kind`` about one cause: pending ids, how many closed, and where the last closed."""
    from greg.missions import MissionBook
    requested = [e for e in journal.replay("decision.requested")
                 if e.payload.get("kind") == kind and (e.payload.get("evidence") or {}).get("cause") == cause_name
                 and e.event_id == fact_id("decision.requested", e.payload.get("request_id"))]
    if not requested:
        return {"epoch": 0, "pending": [], "closed_at": None}
    decisions = journal.replay("decision.")
    still_open = {r["request_id"] for r in asks.open_requests(decisions, counted=MissionBook(journal).answers)}
    ids = [e.payload["request_id"] for e in requested]
    closed = [rid for rid in ids if rid not in still_open]
    positions = journal.positions("")
    closing = [positions[e.event_id] for e in decisions
               if e.type in ("greg.decision.answered", "greg.decision.withdrawn")
               and e.payload.get("request_id") in closed and e.event_id in positions]
    return {"epoch": len(closed), "pending": [rid for rid in ids if rid in still_open],
            "closed_at": max(closing) if closing else None}


def _request_id(kind: str, cause_name: str, epoch: int) -> str:
    return f"req-{kind.lower().replace('_', '-')}-" + sha256_json({"cause": cause_name, "epoch": epoch})[7:23]


def _iso(now: datetime) -> str:
    return now.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _human(journal: Journal, now: datetime) -> dict | None:
    table = attribute(journal, now)
    if not table:
        return None
    top, _ = next(iter(table.items()))
    if not top.startswith("human:"):
        return None
    standing = state(journal, HUMAN_BOTTLENECK, top)
    if standing["pending"]:
        return None
    window = attribute(journal, now, after=standing["closed_at"]) if standing["closed_at"] is not None else table
    row = window.get(top)
    if not row or next(iter(window)) != top or len(row["missions"]) < HUMAN_MISSIONS or row["seconds"] < MIN_SECONDS:
        return None
    rid = _request_id(HUMAN_BOTTLENECK, top, standing["epoch"])
    if journal.retained("decision.requested", rid) is not None:
        return None
    history = build_history(journal)
    resource = top.split(":", 1)[1]
    who = "a licensed professional's" if resource == "professional" else "a person's"
    message = asks.resource_request(
        request_id=rid, kind=HUMAN_BOTTLENECK, resource=resource,
        why_now=(f"{who} work is the largest measured cause of mission waiting: {row['seconds'] / 3600:.1f} h across "
                 f"{len(row['missions'])} missions and {row['asks']} asks"),
        recommendation="compare the options below on their measured cost; the build price comes from this body's "
                       "own build history, a provider's price is not known to GREG",
        expected_effect="missions stop waiting on one person's capacity for this kind of work",
        options=[
            {"option": DO_NOTHING[0], "cost": DO_NOTHING[1], "expected_effect": DO_NOTHING[2]},
            {"option": "another person for this work (you arrange it; GREG hires and pays no one)",
             "cost": "that person's time and pay, set by you", "expected_effect": "more human capacity for this work"},
            {"option": "build automation for the part software can do (a Genesis build you attach)",
             "cost": _price(history), "expected_effect": "the automatable part stops waiting on a person"},
            {"option": "existing software or a service for this work",
             "cost": "provider price, not known to GREG", "expected_effect": "the work moves to a product built for it"}],
        evidence={"cause": top, "attribution": dict(list(window.items())[:5]), "build_history": history,
                  "epoch": standing["epoch"],
                  "thresholds": {"min_seconds": MIN_SECONDS, "min_missions": HUMAN_MISSIONS}},
        uncertainty="waiting time is measured from ask creation to its close; it does not show how much of the wait "
                    "the person could have avoided; the build price is a median of past builds of other "
                    "capabilities, not a quote for this one",
        authority_requested={"spend": "none requested; any hire, purchase or build is a separate decision of yours",
                             "hire": "none: GREG contacts, hires and pays no one"},
        consequence_of_no_response="nothing changes; missions keep waiting on this work as they do now",
        created_at=_iso(now),
        argued_from="measured waiting on the ledger and this body's own build history")
    return asks.record(journal, message)


def _recurring(journal: Journal, now: datetime) -> dict | None:
    table = attribute(journal, now)
    for name in table:
        standing = state(journal, RECURRING_BOTTLENECK, name)
        if standing["pending"]:
            continue
        window = attribute(journal, now, after=standing["closed_at"]) if standing["closed_at"] is not None else table
        row = window.get(name)
        if not row or len(row["missions"]) < RECURRING_MISSIONS or row["seconds"] < MIN_SECONDS:
            continue
        rid = _request_id(RECURRING_BOTTLENECK, name, standing["epoch"])
        if journal.retained("decision.requested", rid) is not None:
            continue
        step = min(standing["epoch"], len(FORMS) - 1)
        form, _, _ = FORMS[step]
        history = build_history(journal)
        options = [{"option": f, "cost": _price(history) if f.startswith("software") else c, "expected_effect": e}
                   for f, c, e in FORMS]
        options.append({"option": DO_NOTHING[0], "cost": DO_NOTHING[1], "expected_effect": DO_NOTHING[2]})
        tried = ("" if not step else
                 f"; {step} earlier ask(s) about this cause were closed and it blocked {len(row['missions'])} "
                 "missions recorded after the last, so the cheaper form(s) did not hold")
        message = asks.resource_request(
            request_id=rid, kind=RECURRING_BOTTLENECK, resource="capability",
            why_now=(f"{name} kept {len(row['missions'])} missions waiting, {row['seconds'] / 3600:.1f} h in "
                     f"{row['asks']} asks" + tried),
            recommendation=f"start with the cheapest form not yet tried: {form.split(':')[0]}",
            expected_effect="the recurring wait is answered once instead of mission by mission",
            options=options,
            evidence={"cause": name, "attribution": row, "forms_in_order": [f.split(":")[0] for f, _, _ in FORMS],
                      "recommended_step": step, "epoch": standing["epoch"], "build_history": history,
                      "thresholds": {"min_seconds": MIN_SECONDS, "min_missions": RECURRING_MISSIONS}},
            uncertainty="the forms are ordered by setup cost and commitment as section 62 lists them; whether a "
                        "form suffices is shown only by whether the cause recurs after it",
            authority_requested={"spend": "none requested; any cost is a separate decision of yours",
                                 "legal_entity": "none: GREG never forms a company, nonprofit or institution, and "
                                                 "is never its legal operator"},
            consequence_of_no_response="nothing changes; this cause keeps blocking missions as it does now",
            created_at=_iso(now),
            argued_from="measured waiting on the ledger across missions")
        return asks.record(journal, message)
    return None


def recommend(journal: Journal, *, now: datetime | None = None) -> list[dict]:
    """Raise what the ledger supports: at most one HUMAN_BOTTLENECK and one RECURRING_BOTTLENECK ask per call."""
    now = now or datetime.now(timezone.utc)
    return [shown for shown in (_human(journal, now), _recurring(journal, now)) if shown is not None]


def status(journal: Journal, *, now: datetime | None = None) -> dict:
    """Read-only: waiting by cause, the build history, and this module's asks."""
    now = now or datetime.now(timezone.utc)
    mine = [e.payload for e in journal.replay("decision.requested") if e.payload.get("kind") in OWN_KINDS]
    return {"attribution": attribute(journal, now), "build_history": build_history(journal),
            "asks": [{"request_id": p["request_id"], "kind": p["kind"], "cause": (p.get("evidence") or {}).get("cause")}
                     for p in mine]}
