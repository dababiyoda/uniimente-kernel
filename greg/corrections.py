"""Evidence-correction propagation: a changed, retracted, expired or contradicted reading marks what rests on it.

Directive section 45 (S45.A3, S43.A4): "track freshness; preserve corrections". The 2026-11-04 re-issue, behaviour B:
"A retracted source, changed API, expired measurement, or failed replication should selectively invalidate dependent
claims or trigger requalification. Preserve historical records and identify decisions requiring review. Grant
revocation is separate: the Kernel must deny affected execution immediately. Epistemic requalification cannot restore
permission."

Nothing here is a second ledger. The dependency index is derived each tick from records the body already keeps:

- a **reading** is a ``mission.observed`` event and its Gate receipt; the receipt's output names the source it read
  (``fs.read`` path and sha256, ``http.get`` url, sha256, final url and status, ``document.text`` path and snapshot
  digest, ``git.inspect`` head, ``browser.render`` DOM digest) and any expiry its evidence carries (``expires_at``);
- a **delivered claim** is a bounded closure (``mission.achieved``), or the latest hold of a standing mission
  (``mission.held``; its earlier holds are superseded by its own re-observation), and the receipts it cites. A standing
  mission's own later readings are its homeostasis, not a correction: only another mission's readings count against
  its hold;
- its **descendants** are the strategy actions that bound one of those receipts (``bindings``, ``input_bindings``),
  the claims of missions that acted on such an action afterwards, the founder asks whose evidence names an affected
  receipt or that approved such an action (its scope digest) and their answers, the settled outcomes on its readings
  (``cognition.settled``) and the procedures proposed from its mission (``sop.proposed``).

A **cause** is found when a later record contradicts a reading a delivered claim rests on:

- SOURCE_CHANGED: the same source read later with a different digest; SOURCE_RETRACTED: read later as absent (a
  missing file, HTTP 404 or 410);
- API_CHANGED: the same URL answering with a different final URL or status class (a server error, 5xx, is not a
  reading of the source at all). A capability later quarantined because its identity changed is not a cause: every
  adapter re-checks its pinned identity before each run, so what it read before was read by what was verified;
- MEASUREMENT_EXPIRED: an ``expires_at`` of an evidence source in one of GREG's own cognition receipts has passed
  (an expiry inside other data, an MCP server's for instance, is that data's, not the measurement's);
- REPLICATION_FAILED: the same signed sensor (instrument, input and predicate) read later fails on the same input
  (the same source digest, or a computation with no source); APPRAISAL_REFUTED: the closure's independent appraisal is
  REFUTED; FOUNDER_REJECTED: a founder critique rejects the closure or the reading.

Each cause is recorded once (``evidence.invalidated``), with the correction it propagates (``evidence.correction``:
every affected descendant and the edge it was reached by, and how many delivered claims are unaffected). History is
never edited. Only the causes that impugn the measurement itself (replication on the same input, a refuted appraisal,
a founder rejection) contain the settled outcomes on it (``contained_receipts``): a source that moved on leaves the
method that read it as competent as before. Every cause marks its claims NEEDS_REVIEW and names the decisions to
review; a terminal delivery, or one another mission or a founder decision depended on, is also put to the founder,
once per triggering record and mission (EVIDENCE_CORRECTION, answer only recorded), from the stored correction.

A correction also **holds consumption** (``consumption_hold``): a mission step whose signed input is an affected
receipt (a ``bind`` edge from the corrected check or a later action that bound it, an inline ``$from_action``, or a
sensor parameter handed on from such an action) is not run on it. The mission blocks with a typed ``correction``
blocker naming the cause (greg/missions.py) until a later reading requalifies the cause, the founder re-confirms the
output by answering the correction's ask ``approve``, or the step's input is produced again (a later passing
reading of the check, a later run of the action). Completed actions keep their receipts; nothing is undone. A
correction with such a held step is put to the founder (its ``held_consumers``), so that a re-confirmation is
possible. A cause that impugns the measurement also keeps its settled outcomes out of competence
(``contained_receipts``, read by greg/cognition/settlement.py ``measured_outcomes``), so no competence or routing
update learns from them until the cause is requalified.

A **correction watch** (``watch_spec``) is a drafted, unsigned standing mission that re-reads the sources of the
delivered claims at a cadence with their own signed read-only sensors. Signed by the founder it is an ordinary
mission: its readings are another mission's readings, so a changed or retracted source, a failed replication or a
requalification is found by the rules above. GREG drafts it and never runs it unsigned.

A cause is **requalified** by evidence alone (``evidence.requalified``): a later passing reading of the same signed
sensor, with no expired evidence of its own; a refuted appraisal only by a later
VERIFIED appraisal of the same closure; a founder rejection never by evidence. The requalifying reading becomes the
claim's basis, so a later change against it is a new cause. Requalification lifts the epistemic mark only. This
module writes no grant, approval or capability state, so it can neither deny nor restore permission: a detach, a
revoked device or a voided approval keeps denying execution through the Kernel's own path, whatever the evidence
later shows.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
import json

from greg import asks
from greg.journal import Journal, iso
from provenance.ledger import sha256_json

CLASSES = ("SOURCE_CHANGED", "SOURCE_RETRACTED", "API_CHANGED", "MEASUREMENT_EXPIRED", "REPLICATION_FAILED",
           "APPRAISAL_REFUTED", "FOUNDER_REJECTED")
RETRACTED_STATUS = (404, 410)
# Causes whose trigger is itself a record the founder already sees and the machine already acts on: a refuted
# appraisal of the mission's own closure (autonomy, routing and Goal Gravity consume it) and the founder's own
# rejection. They put an ask only when something beyond that mission rests on the claim.
SELF_REPORTED = ("APPRAISAL_REFUTED", "FOUNDER_REJECTED")
COMPUTATIONS = ("cognition.",)        # sensors whose reading is a computation on its signed input, not the world
MAX_DEPTH = 6                          # how deep an output is searched for evidence expiries


# -- what a reading read ------------------------------------------------------------------------------------------

def source_of(output) -> dict | None:
    """The source a receipt output read: {key, digest, absent, api, server_error}; None when it names none.

    One file is one source whatever instrument read it: ``fs.read``'s ``sha256``, ``document.text``'s
    ``input_sha256`` and a complete ``fs.search``'s ``read_sha256`` are each the sha256 of its bytes."""
    if not isinstance(output, dict):
        return None
    if isinstance(output.get("url"), str) and ("sha256" in output or "dom_sha256" in output):
        kind = "sha256" if "sha256" in output else "dom_sha256"
        status = output.get("status")
        return {"key": f"url:{output['url']}#{kind}", "digest": output.get(kind),
                "absent": status in RETRACTED_STATUS, "server_error": isinstance(status, int) and status >= 500,
                "api": [sha256_json({"u": output.get("final_url")})[7:23], status // 100 if isinstance(status, int)
                        else None] if "final_url" in output or "status" in output else None}  # no server text kept
    if isinstance(output.get("path"), str):
        path, out = output["path"], {"absent": False, "server_error": False, "api": None}
        if isinstance(output.get("head"), str):
            return {**out, "key": f"repo:{path}", "digest": output["head"]}
        for field in ("sha256", "input_sha256"):
            if isinstance(output.get(field), str):
                return {**out, "key": f"path:{path}", "digest": output[field]}
        if isinstance(output.get("read_sha256"), str) and output.get("bytes_read") == output.get("size"):
            return {**out, "key": f"path:{path}", "digest": output["read_sha256"]}
        if output.get("exists") is False:
            return {**out, "key": f"path:{path}", "digest": None, "absent": True}
    return None


def expiries(output, depth: int = 0) -> list[str]:
    """The ``expires_at`` of every evidence source (a dict that also names its ``digest``) in a cognition receipt
    output, and its ``evidence_expires_at``. Only GREG's own cognition receipts are read for this (see Index)."""
    found = []
    if depth > MAX_DEPTH:
        return found
    if isinstance(output, dict):
        if depth == 0 and isinstance(output.get("evidence_expires_at"), str):
            found.append(output["evidence_expires_at"])
        if isinstance(output.get("expires_at"), str) and "digest" in output:
            found.append(output["expires_at"])
        for v in output.values():
            if isinstance(v, (dict, list)):
                found += expiries(v, depth + 1)
    elif isinstance(output, list):
        for v in output:
            found += expiries(v, depth + 1)
    return found


def _instant(text: str) -> datetime | None:
    try:
        value = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return value if value.tzinfo else None


def sensor_identity(check: dict) -> str:
    """A signed sensor: its instrument, input and claim (the predicate). Readings of one identity replicate it."""
    s = check.get("sensor") or {}
    return sha256_json({"sensor": s.get("capability") or s.get("function"), "params": s.get("params", {}),
                     "predicate": check.get("predicate")})


def content_of(reading: dict) -> list | None:
    """What a reading measured, as one identity: [signed sensor, source key, source digest]. Two readings with the
    same content are the same output: the same signed check on the same bytes, or the same signed computation on
    its signed input (a sensor that names no source and is not a computation has no content: the world it read may
    have moved on). None when the reading has no such identity."""
    src = reading.get("source")
    if not reading.get("sensor"):
        return None
    if src and src.get("digest") and not src.get("absent"):
        return [reading["sensor"], src["key"], src["digest"]]
    if src is None and str(reading.get("capability")).startswith(COMPUTATIONS):
        return [reading["sensor"], None, None]
    return None


def _contents(journal: Journal, receipts) -> dict:
    """receipt -> its reading's content (``content_of``) for the observation receipts among ``receipts``."""
    wanted, out, specs = set(receipts), {}, None
    if not wanted:
        return out
    for e in journal.replay("mission.observed"):
        p = e.payload
        if p.get("receipt") not in wanted or p["receipt"] in out:
            continue
        if specs is None:
            specs = {x.payload["mission_id"]: x.payload["spec"] for x in journal.replay("mission.registered")}
        check = next((c for c in (specs.get(p["mission_id"]) or {}).get("success_checks", [])
                      if c["check_id"] == p.get("check_id")), None)
        record = journal.ledger.find(p["receipt"])
        output = (record.payload.get("result") or {}).get("output") if record is not None else None
        out[p["receipt"]] = content_of({"sensor": sensor_identity(check) if check else None,
                                        "source": source_of(output), "capability": p.get("capability")})
    return out


# -- the index ----------------------------------------------------------------------------------------------------

class Index:
    """Readings, delivered claims and their descendants, derived from the journal and its ledger."""

    def __init__(self, journal: Journal):
        self.journal, ledger = journal, journal.ledger
        sensors, self.specs = {}, {}
        for e in journal.replay("mission.registered"):
            self.specs[e.payload["mission_id"]] = e.payload["spec"]
            for check in e.payload["spec"].get("success_checks", []):
                sensors[(e.payload["mission_id"], check["check_id"])] = sensor_identity(check)
        self.readings, self.by_receipt = [], {}
        for e in journal.replay("mission.observed"):
            p = e.payload
            record = ledger.find(p["receipt"]) if p.get("receipt") else None
            if record is None:
                continue
            output = (record.payload.get("result") or {}).get("output")
            own = str(p.get("capability", "")).startswith("cognition.")     # GREG's own receipts carry evidence
            reading = {"event_id": e.event_id, "mission_id": p["mission_id"], "check_id": p["check_id"],
                       "receipt": p["receipt"], "seq": record.seq, "capability": p.get("capability"),
                       "passed": bool(p.get("passed")), "inconclusive": str(p.get("detail", "")).startswith("sensor "),
                       "sensor": sensors.get((p["mission_id"], p["check_id"])), "source": source_of(output),
                       "expires": sorted(expiries(output)) if own else [], "at": p.get("at")}
            self.readings.append(reading)
            self.by_receipt[p["receipt"]] = reading
        self.head_seq = max((r["seq"] for r in self.readings), default=-1)
        self.claims, latest_hold = [], {}
        for e in journal.replay("mission.held"):
            latest_hold[e.payload["mission_id"]] = e        # earlier holds are superseded by the mission's own
        for kind, events in (("achieved", journal.replay("mission.achieved")), ("held", list(latest_hold.values()))):
            for e in events:
                cited = [r for r in e.payload.get("evidence", []) if r in self.by_receipt]
                self.claims.append({"claim": e.event_id, "kind": kind, "mission_id": e.payload["mission_id"],
                                    "receipts": cited, "seq": max([self.by_receipt[r]["seq"] for r in cited] or [-1]),
                                    "at": e.payload.get("at")})
        self.actions = []
        for e in journal.replay("mission.action"):
            record = ledger.find(e.payload["receipt"]) if e.payload.get("receipt") else None
            if record is not None:
                self.actions.append((e, record.seq))

    def _event_seq(self, event) -> int:
        h = self.journal.event_hash(event.event_id)
        record = self.journal.ledger.find(h) if h else None
        return record.seq if record is not None else -1

    # -- causes -------------------------------------------------------------------------------------------------
    def causes(self, now: datetime, basis: dict | None = None) -> list[dict]:
        """Every cause against a reading a delivered claim rests on. ``basis`` maps a root receipt to the reading that
        last requalified it: later readings are compared with that one, and a cause on it is a new cause."""
        basis = basis or {}
        roots = {}                                          # receipt -> the delivered claims resting on it
        for claim in self.claims:
            for r in claim["receipts"]:
                roots.setdefault(r, []).append(claim["claim"])
        found = {}

        def cause(cls, root, base, why, trigger, seq, impugns, detail=None):
            cid = "cause-" + sha256_json({"class": cls, "root": root["receipt"],
                                          "on": trigger.get("event_id") if trigger.get("kind") == "event"
                                          else base["receipt"]})[7:39]
            if cid not in found:
                found[cid] = {"cause_id": cid, "class": cls, "why": why[:400], "impugns_measurement": impugns,
                              "root": {k: root[k] for k in ("event_id", "receipt", "mission_id", "check_id",
                                                            "capability")}
                              | {"source": (root["source"] or {}).get("key")},
                              "basis": base["receipt"], "trigger": trigger, "trigger_seq": seq,
                              **({"detail": detail} if detail else {})}
        later_by_source, later_by_sensor = defaultdict(list), defaultdict(list)
        for reading in self.readings:
            if reading["source"]:
                later_by_source[reading["source"]["key"]].append(reading)
            if reading["sensor"]:
                later_by_sensor[reading["sensor"]].append(reading)

        def at(reading):
            return {"kind": "reading", "receipt": reading["receipt"], "event_id": reading["event_id"]}
        kinds = {c["claim"]: c for c in self.claims}
        for receipt in roots:
            root = self.by_receipt[receipt]
            base = self.by_receipt.get(basis.get(receipt)) or root      # the reading the claim rests on now
            src = base["source"]
            # a standing mission's own later readings are its homeostasis: only another mission's count against a hold
            own = root["mission_id"] if all(kinds[c]["kind"] == "held" for c in roots[receipt]) else None

            def counts(later):
                return later["seq"] > base["seq"] and later["mission_id"] != own
            if src and not src["absent"]:
                for later in later_by_source[src["key"]]:
                    other = later["source"]
                    if not counts(later) or other["server_error"] or (
                            later["inconclusive"] and other["digest"] is None and not other["absent"]):
                        continue                  # a server error, or a reading that decided nothing about the bytes
                    if other["absent"]:
                        cause("SOURCE_RETRACTED", root, base, f"{src['key']} read as absent after the claim rested on it",
                              at(later), later["seq"], False)
                        break
                    if src["api"] and other["api"] and other["api"] != src["api"]:
                        cause("API_CHANGED", root, base, f"{src['key']} answers with a different final URL or status "
                              "class than when the claim rested on it", at(later), later["seq"], False,
                              {"before": src["api"], "after": other["api"]})
                        break
                    if other["digest"] != src["digest"]:
                        cause("SOURCE_CHANGED", root, base, f"{src['key']} changed from {str(src['digest'])[:16]} to "
                              f"{str(other['digest'])[:16]} after the claim rested on it", at(later), later["seq"], False)
                        break
            for text in base["expires"]:
                instant = _instant(text)
                if instant is not None and instant <= now:
                    cause("MEASUREMENT_EXPIRED", root, base, f"evidence in the reading expired at {text}",
                          {"kind": "expiry", "expires_at": text}, self.head_seq, False)
                    break
            if root["sensor"] and base["passed"]:
                computed = src is None and str(base["capability"]).startswith(COMPUTATIONS)
                for later in later_by_sensor[root["sensor"]]:
                    if not counts(later) or later["passed"] or later["inconclusive"]:
                        continue
                    if computed and later["source"] is None or (
                            src is not None and later["source"] is not None and later["source"]["key"] == src["key"]
                            and later["source"]["digest"] == src["digest"]):
                        cause("REPLICATION_FAILED", root, base, "the same signed sensor, on the same input, now fails",
                              at(later), later["seq"], True)
                        break
                    if src is None and not computed:     # a world sensor that names no digest: the world moved on
                        cause("SOURCE_CHANGED", root, base, "the same signed check now fails on a source that names "
                              "no digest", at(later), later["seq"], False)
                        break
        claim_of = {c["claim"]: c for c in self.claims}
        for e in self.journal.replay("mission.appraised"):
            p = e.payload
            if p.get("verdict") != "REFUTED":
                continue
            for claim in self.claims:
                if claim["mission_id"] == p["mission_id"] and p.get("closure_event") in (None, claim["claim"]):
                    for r in claim["receipts"]:
                        cause("APPRAISAL_REFUTED", self.by_receipt[r], self.by_receipt[r], "the closure's independent "
                              "appraisal is REFUTED", {"kind": "event", "event_id": e.event_id}, self._event_seq(e),
                              True, {"failed_checks": sorted(k for k, v in (p.get("checks") or {}).items() if v is False
                                                             and k not in (p.get("not_established") or ())),
                                     "closure_event": p.get("closure_event")})
        for e in self.journal.replay("critique.recorded"):
            p = e.payload
            if p.get("verdict") != "reject":
                continue
            target = p.get("target_event_id")
            hits = claim_of[target]["receipts"] if target in claim_of else \
                [r["receipt"] for r in self.readings if r["event_id"] == target and r["receipt"] in roots]
            for r in hits:
                cause("FOUNDER_REJECTED", self.by_receipt[r], self.by_receipt[r], "the founder rejected it in a signed "
                      "critique", {"kind": "event", "event_id": e.event_id}, self._event_seq(e), True,
                      {"critique": str(p.get("text", ""))[:300]})
        return sorted(found.values(), key=lambda c: (c["trigger_seq"], c["cause_id"]))

    def requalified(self, cause: dict, now: datetime) -> dict | None:
        """The later record that requalifies a cause by evidence alone, or None."""
        if cause["class"] == "FOUNDER_REJECTED":
            return None
        if cause["class"] == "APPRAISAL_REFUTED":
            closure = (cause.get("detail") or {}).get("closure_event")
            for e in self.journal.replay("mission.appraised"):
                p = e.payload
                if (p.get("mission_id") == cause["root"]["mission_id"] and p.get("verdict") == "VERIFIED"
                        and p.get("closure_event") == closure and self._event_seq(e) > cause["trigger_seq"]):
                    return {"event_id": e.event_id}
            return None
        root = self.by_receipt[cause["root"]["receipt"]]
        if not root["sensor"]:
            return None
        for later in self.readings:
            if (later["sensor"] == root["sensor"] and later["passed"] and not later["inconclusive"]
                    and later["seq"] > root["seq"] and later["seq"] > cause["trigger_seq"]
                    and later["receipt"] != cause["trigger"].get("receipt")
                    and not (later["source"] and later["source"]["absent"])
                    and all((_instant(t) or now) > now for t in later["expires"])):
                return {"receipt": later["receipt"], "event_id": later["event_id"]}
        return None

    # -- descendants --------------------------------------------------------------------------------------------
    def descendants(self, cause: dict) -> dict:
        """Everything resting on the cause's root reading, each with the edge it was reached by."""
        receipts, acted_at, path = {cause["root"]["receipt"]}, {}, []      # mission -> its first affected action
        claims, actions = [], []
        frontier = True
        while frontier:
            frontier = False
            for claim in self.claims:
                if claim["claim"] in {c["claim"] for c in claims}:
                    continue
                cited = set(claim["receipts"]) & receipts
                acted = claim["mission_id"] in acted_at and claim["seq"] > acted_at[claim["mission_id"]]
                if cited or acted:
                    claims.append(claim)
                    path.append({"claim": claim["claim"], "by": "cites " + sorted(cited)[0][:16] if cited
                                 else "its mission acted on an affected input"})
                    frontier = True
            for e, seq in self.actions:
                if e.event_id in {a["event_id"] for a in actions}:
                    continue
                p = e.payload
                used = {b.get("from_receipt") for b in p.get("bindings") or []} | \
                       {b.get("receipt") for b in p.get("input_bindings") or []}
                hit = used & receipts
                if hit:
                    actions.append({"event_id": e.event_id, "mission_id": p["mission_id"], "action_id": p["action_id"],
                                    "receipt": p["receipt"], "scope_digest": p.get("scope_digest")})
                    path.append({"action": e.event_id, "by": "bound " + sorted(hit)[0][:16]})
                    receipts.add(p["receipt"])
                    acted_at[p["mission_id"]] = min(seq, acted_at.get(p["mission_id"], seq))
                    frontier = True
        affected_missions = {c["mission_id"] for c in claims}
        scopes = {a["scope_digest"] for a in actions if a.get("scope_digest")}
        decisions, answered = [], {e.payload.get("request_id"): e.event_id for e in
                                   self.journal.replay("decision.answered")}
        for e in self.journal.replay("decision.requested"):
            p = e.payload
            if p.get("kind") == "EVIDENCE_CORRECTION":
                continue
            text = json.dumps(p.get("evidence", ""), sort_keys=True, default=str)
            named = any(r in text for r in receipts)
            if named or p.get("scope_digest") in scopes:
                decisions.append({"request_id": p["request_id"], "kind": p.get("kind"), "mission_id": p.get("mission_id"),
                                  "answered": answered.get(p["request_id"])})
                path.append({"decision": p["request_id"], "by": "its evidence names an affected receipt" if named
                             else "it approved an action that bound an affected receipt"})
        observed = {r["event_id"] for r in self.readings if r["receipt"] in receipts}
        latest = {}
        for e in self.journal.replay("cognition.settled"):
            latest[e.payload.get("outcome_id") or e.event_id] = e
        outcomes = sorted(oid for oid, e in latest.items() if not e.payload.get("invalidated")
                          and (e.payload.get("receipt") in receipts or e.payload.get("observation_event") in observed))
        procedures = sorted(e.payload.get("procedure_id") or e.event_id for e in self.journal.replay("sop.proposed")
                            if set(e.payload.get("missions") or []) & affected_missions)
        return {"claims": [{"claim": c["claim"], "kind": c["kind"], "mission_id": c["mission_id"]} for c in claims],
                "actions": actions, "decisions": decisions, "outcomes": outcomes, "procedures": procedures,
                "receipts": sorted(receipts), "path": path,
                "unaffected_claims": len([c for c in self.claims if c["claim"] not in {x["claim"] for x in claims}])}


# -- what the body sees ----------------------------------------------------------------------------------------------

def _recorded(journal: Journal, kind: str) -> dict:
    return {e.payload["cause_id"]: e.payload for e in journal.replay(kind)}


def _basis(index: "Index", requalified: dict) -> dict:
    """root receipt -> the latest reading that requalified a cause on it: what the claim rests on now."""
    out = {}
    for q in sorted(requalified.values(), key=lambda q: index.by_receipt.get((q.get("by") or {}).get("receipt"),
                                                                           {}).get("seq", -1)):
        if (q.get("by") or {}).get("receipt") in index.by_receipt and q.get("root"):
            out[q["root"]] = q["by"]["receipt"]
    return out


def _requalified_now(journal: Journal) -> set:
    """Causes requalified by evidence already in the ledger, whether or not a tick has recorded it yet: every
    recorded ``evidence.requalified``, and an APPRAISAL_REFUTED cause whose closure a later appraisal VERIFIED
    (``Index.requalified``'s rule for that class). Settlement reads this, so a correction the later appraisal
    supports again stops withholding its outcomes at once; a founder rejection is never requalified here."""
    out = set(_recorded(journal, "evidence.requalified"))
    appraisals = journal.replay("mission.appraised")
    order = {e.event_id: i for i, e in enumerate(appraisals)}
    for cid, cause in _recorded(journal, "evidence.invalidated").items():
        if cid in out or cause.get("class") != "APPRAISAL_REFUTED":
            continue
        refuted_at = order.get((cause.get("trigger") or {}).get("event_id"))
        closure = (cause.get("detail") or {}).get("closure_event")
        mission = (cause.get("root") or {}).get("mission_id")
        if refuted_at is None:
            continue
        if any(i > refuted_at and e.payload.get("mission_id") == mission and e.payload.get("verdict") == "VERIFIED"
               and e.payload.get("closure_event") == closure for i, e in enumerate(appraisals)):
            out.add(cid)
    return out


def contamination(journal: Journal):
    """A lookup ``receipt -> {cause, cause_id, event, path} | None``: the open, measurement-impugning correction
    whose affected receipts include the receipt (``contained_receipts``), or whose impugned content a reading on it
    repeats (the same signed sensor on the same bytes, or the same signed computation): a re-observation of a
    rejected or refuted output is the same output and earns nothing either. Settlement withholds what it returns."""
    direct = contained_receipts(journal)
    if not direct:
        return lambda receipt: None
    requalified = _requalified_now(journal)
    events = {e.payload["cause_id"]: e.event_id for e in journal.replay("evidence.invalidated")}
    by_content = {}
    for cid, c in sorted(_recorded(journal, "evidence.correction").items()):
        if c.get("impugns_measurement") and c.get("content") and cid not in requalified:
            by_content.setdefault(json.dumps(c["content"]), {"cause": c["class"], "cause_id": cid,
                                                             "event": events.get(cid), "path": c["affected"]["path"],
                                                             "by": "same content"})
    seen = {}

    def lookup(receipt):
        if receipt in direct:
            return direct[receipt]
        if not by_content or not receipt:
            return None
        if receipt not in seen:
            seen[receipt] = _contents(journal, [receipt]).get(receipt)
        content = seen[receipt]
        return by_content.get(json.dumps(content)) if content else None
    return lookup


def open_causes(journal: Journal, cause: str) -> dict[str, str]:
    """cause_id -> the mission whose reading it impugns, for every recorded, not requalified correction of this class.

    ``contained_receipts`` keeps one cause per receipt, so a reader that asks about one class reads this instead: an
    older cause on the same receipt never hides it."""
    requalified = _requalified_now(journal)
    return {cid: c["root"]["mission_id"] for cid, c in _recorded(journal, "evidence.correction").items()
            if c["class"] == cause and cid not in requalified}


def contained_receipts(journal: Journal) -> dict:
    """receipt -> {cause, cause_id, event, path} for every recorded cause that impugns the measurement itself
    (REPLICATION_FAILED, APPRAISAL_REFUTED, FOUNDER_REJECTED) and is not requalified. A reader of settled outcomes
    withholds those resting on a listed receipt; a source that moved on, a changed API or an expiry lists nothing.
    ``event`` is the ``evidence.invalidated`` event id; ``path`` the dependency path of the correction. Computed from
    recorded facts only (deterministic, cheap)."""
    requalified = _requalified_now(journal)
    events = {e.payload["cause_id"]: e.event_id for e in journal.replay("evidence.invalidated")}
    out = {}
    for cid, correction in _recorded(journal, "evidence.correction").items():
        if correction.get("impugns_measurement") and cid not in requalified:
            for r in correction["affected"]["receipts"]:
                out.setdefault(r, {"cause": correction["class"], "cause_id": cid, "event": events.get(cid),
                                   "path": correction["affected"]["path"]})
    return out


def _inline_actions(params) -> set:
    from greg.missions import inline_refs
    return {r.get("action_id") for r in inline_refs(params or {})}


def held_consumers(index: "Index", affected: dict) -> list[dict]:
    """The signed steps that would consume an affected output: a strategy of an affected mission that binds the
    corrected check, or an action whose receipt is affected (``bind`` or inline ``$from_action``), and a sensor whose
    params take such an action's output. ``consumption_hold`` holds each of them; listed so the founder is asked."""
    sources = defaultdict(set)              # mission -> ("check"|"action", id) whose retained output is affected
    for r in affected["receipts"]:
        reading = index.by_receipt.get(r)
        if reading is not None:
            sources[reading["mission_id"]].add(("check", reading["check_id"]))
    for a in affected["actions"]:
        sources[a["mission_id"]].add(("action", a["action_id"]))
    out = []
    for mid, names in sorted(sources.items()):
        spec = index.specs.get(mid) or {}
        for s in spec.get("strategies", []):
            refs = {("check", e["from"]["check_id"]) if "check_id" in e.get("from", {})
                    else ("action", e.get("from", {}).get("action_id")) for e in s.get("bind") or []}
            refs |= {("action", aid) for aid in _inline_actions(s.get("params"))}
            if refs & names:
                out.append({"mission_id": mid, "action_id": s["action_id"]})
        for c in spec.get("success_checks", []):
            if {("action", aid) for aid in _inline_actions((c.get("sensor") or {}).get("params"))} & names:
                out.append({"mission_id": mid, "check_id": c["check_id"]})
    return out


def open_corrections(journal: Journal) -> dict:
    """receipt -> the recorded corrections not requalified whose affected receipts include it."""
    if not journal.replay("evidence.correction"):
        return {}
    requalified = _recorded(journal, "evidence.requalified")
    out = defaultdict(list)
    for cid, c in sorted(_recorded(journal, "evidence.correction").items()):
        if cid in requalified:
            continue
        summary = {"cause_id": cid, "class": c["class"], "why": c["why"], "root": c["root"]["receipt"],
                   "root_mission": c["root"]["mission_id"], **({"request_id": c["request_id"]}
                                                               if c.get("request_id") else {})}
        for r in c["affected"]["receipts"]:
            out[r].append(summary)
        if c.get("content"):                 # a later reading of the impugned content is the same output
            out["content:" + json.dumps(c["content"])].append(summary)
    return dict(out)


def consumption_hold(journal: Journal, receipts, answers: dict | None = None) -> dict | None:
    """The open correction that holds consuming any of ``receipts`` (a step's signed inputs), or None: one whose
    affected receipts include it, or, for a cause that impugns the measurement, a later reading of the same content
    (the same signed sensor on the same bytes, or the same signed computation).

    A correction whose ask the founder answered ``approve`` (``answers``: request id -> the recorded answer, as the
    mission book derived it from a signed DECISION) is re-confirmed: its output may be consumed again. A reject, or
    no answer, keeps the step held. Requalification by evidence lifts it as it lifts the claim's mark. Reads recorded
    facts only and writes nothing: it narrows what may run, never widens it."""
    holds = open_corrections(journal)
    if not holds:
        return None
    answers = answers or {}
    receipts = [r for r in receipts if r]
    contents = _contents(journal, [r for r in receipts if r not in holds]) \
        if any(k.startswith("content:") for k in holds) else {}
    for r in receipts:
        found = list(holds.get(r, ()))
        if contents.get(r):
            found += [{**c, "by": "the same content"} for c in holds.get("content:" + json.dumps(contents[r]), ())]
        for c in found:
            if c.get("request_id") and (answers.get(c["request_id"]) or {}).get("answer") == "approve":
                continue
            return {**c, "receipt": r}
    return None


def hold_text(hold: dict) -> str:
    return (f"held by evidence correction {hold['cause_id']} ({hold['class']}): the output it would consume "
            f"({hold['receipt'][:19]}) rests on a reading that was corrected after delivery; {hold['why']}"[:400])


def claims(journal: Journal, now: datetime) -> list[dict]:
    """Every delivered claim with its freshness and its correction state: CURRENT, EXPIRED or NEEDS_REVIEW."""
    index = Index(journal)
    corrections, requalified = _recorded(journal, "evidence.correction"), _recorded(journal, "evidence.requalified")
    marked = defaultdict(list)
    for cid, correction in corrections.items():
        if cid not in requalified:
            for c in correction["affected"]["claims"]:
                marked[c["claim"]].append(cid)
    out, basis = [], _basis(index, requalified)
    for claim in index.claims:
        readings = [index.by_receipt[basis.get(r, r)] for r in claim["receipts"]]
        confirmed = []
        for r in readings:
            same = [x for x in index.readings if r["source"] and x["source"] and x["source"]["key"] == r["source"]["key"]
                    and x["source"]["digest"] == r["source"]["digest"]]
            confirmed.append(max((x["at"] or "" for x in same), default=r["at"]))
        until = min((t for r in readings for t in r["expires"] if _instant(t)), default=None, key=_instant)
        expired = until is not None and _instant(until) <= now
        state = "NEEDS_REVIEW" if marked[claim["claim"]] else "EXPIRED" if expired else "CURRENT"
        out.append({**{k: claim[k] for k in ("claim", "kind", "mission_id", "at")}, "state": state,
                    "sources": sorted({r["source"]["key"] for r in readings if r["source"]}),
                    "confirmed_at": min(confirmed, default=None), "fresh_until": until,
                    "corrections": marked[claim["claim"]]})
    return out


def _quoted(index: Index, group: list[dict]) -> list[str]:
    """The founder's own words an ask quotes (signed mission specs, source locators, a critique): never screened as
    GREG's."""
    missions = {c["root"]["mission_id"] for c in group} | {x["mission_id"] for c in group for x in c["affected"]["claims"]}
    words = asks.founder_text([index.specs.get(m) for m in sorted(missions)])
    return words + asks.founder_text([[c["root"].get("source"), (c.get("detail") or {}).get("critique")] for c in group])


def _group_id(cause: dict) -> str:
    """One ask per triggering record and mission: a change, rejection or refutation that touches several readings of
    one mission is one question, not one per reading."""
    trigger = {k: v for k, v in cause["trigger"].items() if k in ("kind", "receipt", "event_id", "expires_at")}
    return "correction-" + sha256_json({"trigger": trigger, "mission": cause["root"]["mission_id"]})[7:31]


def _union(group: list[dict], field: str, key: str) -> list:
    seen, out = set(), []
    for c in group:
        for x in c["affected"][field]:
            if x[key] not in seen:
                seen.add(x[key])
                out.append(x)
    return out


def _ask(group: list[dict]) -> dict:
    """The ask for one group of corrections, built only from what they recorded (so it is the same on every tick)."""
    first = group[0]
    claims, decisions = _union(group, "claims", "claim"), _union(group, "decisions", "request_id")
    procedures = sorted({p for c in group for p in c["affected"]["procedures"]})
    total = first["affected"]["unaffected_claims"] + len(first["affected"]["claims"])
    steps, seen = [], set()
    for c in group:
        for x in c.get("held_consumers") or ():
            if json.dumps(x, sort_keys=True) not in seen:
                seen.add(json.dumps(x, sort_keys=True))
                steps.append(x)
    held = (f"; {len(steps)} mission step(s) that would consume it are held: approve re-confirms the output so they "
            "may consume it, reject keeps them held until a later reading requalifies it or it is produced again"
            ) if steps else ""
    return {"request_id": first["request_id"], "kind": "EVIDENCE_CORRECTION",
            "mission_id": first["root"]["mission_id"], "action_id": None, "scope_digest": first["cause_id"],
            "why_now": f"{first['class']}: {first['why']}" + (f" (and {len(group) - 1} more reading(s) of this mission)"
                                                              if len(group) > 1 else ""),
            "recommendation": f"review {len(claims)} delivered claim(s) and {len(decisions)} decision(s) that rest on "
                              "it; re-run the affected missions if their answers still matter" + held,
            "alternatives": ["keep the claims as delivered, marked NEEDS_REVIEW (costs nothing)",
                             "sign a new mission that re-reads the source and answers again"],
            "evidence": {"causes": [{k: c[k] for k in ("cause_id", "class", "root")}
                                    | ({"detail": c["detail"]} if c.get("detail") else {}) for c in group],
                         "affected": {"claims": claims, "decisions": decisions, "procedures": procedures,
                                      **({"held_steps": steps} if steps else {})},
                         "unaffected_claims": total - len(claims)},
            "authority_requested": {"command": None, "spend": "none"},
            "consequence_of_no_response": "nothing is undone: the claims stay delivered and marked NEEDS_REVIEW, and "
                                          "every decision listed stays as the founder made it"
                                          + ("; the held steps stay held" if steps else ""),
            "created_at": first["at"], "reality_status": "RECORDED_LOCAL_MESSAGE"}


def propagate(journal: Journal, now: datetime) -> list[dict]:
    """Record every new cause with the correction it propagates; ask when the founder has something to review;
    record a requalification found by evidence. Writes no grant, approval or capability state."""
    if not journal.replay("mission.achieved") and not journal.replay("mission.held"):
        return []                                    # nothing delivered: no index to build on this tick
    index, recorded = Index(journal), []
    corrected, requalified = _recorded(journal, "evidence.correction"), _recorded(journal, "evidence.requalified")
    invalidated = _recorded(journal, "evidence.invalidated")
    answered = {e.payload.get("request_id") for e in journal.replay("decision.answered")}
    causes = index.causes(now, _basis(index, requalified))
    for cause in causes:                 # 1. each new cause and its correction, written once, before any ask
        cid = cause["cause_id"]
        if cid in corrected:
            continue
        if journal.retained("evidence.invalidated", [cid]) is None:
            journal.record("evidence.invalidated", {**cause, "at": iso(now)}, key=[cid])
            invalidated[cid] = cause
        affected = index.descendants(cause)
        correction = {"cause_id": cid, "class": cause["class"], "why": cause["why"],
                      "impugns_measurement": cause["impugns_measurement"], "root": cause["root"],
                      **({"detail": cause["detail"]} if cause.get("detail") else {}),
                      "affected": affected, "applied": False, "authority_created": False,
                      "history_rewritten": False, "at": iso(now)}
        terminal = cause["class"] not in SELF_REPORTED and any(c["kind"] == "achieved" for c in affected["claims"])
        outside = any(a["mission_id"] != cause["root"]["mission_id"] for a in affected["actions"])
        content = content_of(index.by_receipt[cause["root"]["receipt"]]) if cause["impugns_measurement"] else None
        if content is not None:          # the impugned output itself: a later reading of the same content is it too
            correction["content"] = content
        consumers = held_consumers(index, affected)
        if consumers:                    # steps that would consume the corrected output are held: the founder may
            correction["held_consumers"] = consumers      # re-confirm it, so the correction is put to them
        if terminal or outside or affected["decisions"]:
            correction["request_id"] = _group_id(cause)
        elif consumers:                  # nothing else asks, but a held step waits on the founder's re-confirmation
            correction["request_id"] = _group_id(cause)
        journal.record("evidence.correction", correction, key=[cid, "correction"])
        recorded.append(correction)
        corrected[cid] = correction
    for cause in causes:                 # 2. requalification by evidence alone, against the trigger as recorded
        cid = cause["cause_id"]
        if cid in requalified:
            continue
        by = index.requalified(invalidated.get(cid, cause), now)
        if by is not None:
            journal.record("evidence.requalified", {"cause_id": cid, "root": cause["root"]["receipt"], "by": by,
                                                    "restores_permission": False, "at": iso(now)},
                           key=[cid, "requalified"])
            requalified[cid] = {"by": by}
    groups = defaultdict(list)
    for c in sorted(corrected.values(), key=lambda c: c["cause_id"]):
        if c.get("request_id"):
            groups[c["request_id"]].append(c)
    for rid, group in groups.items():    # 3. one ask per group, from the stored records; withdrawn once all requalify
        open_causes = [c for c in group if c["cause_id"] not in requalified]
        asked = journal.retained("decision.requested", rid) is not None
        if open_causes and not asked:
            asks.record(journal, _ask(group), quoted=_quoted(index, group))
        elif not open_causes and asked and rid not in answered \
                and journal.retained("decision.withdrawn", [rid, "withdrawn"]) is None:
            journal.record("decision.withdrawn", {"request_id": rid, "mission_id": group[0]["root"]["mission_id"],
                                                  "why": "requalified: a later record of the same signed check "
                                                         "holds again", "at": iso(now)}, key=[rid, "withdrawn"])
    return recorded


WATCH_MAX_CHECKS = 100                   # the mission contract's own limit on success checks


def watch_spec(journal: Journal, now: datetime, *, mission_id: str = "m:correction-watch",
               cadence_seconds: int = 86400, horizon_days: float = 30.0, manifests: dict | None = None) -> dict:
    """A drafted, unsigned standing mission that re-reads every delivered claim's sources at ``cadence_seconds``.

    Each check is a copy of the delivered claim's own signed check (sensor, params, target and predicate), so the
    watch's readings are the same signed sensor read by another mission: a changed digest is SOURCE_CHANGED, an
    absent source SOURCE_RETRACTED, a failing read of the same bytes REPLICATION_FAILED, and a passing read
    requalifies. Only read-only sensors whose reading named a source are copied; a sensor whose params take an
    earlier action's output is not (that output is the claim's own mission's). The draft carries no authority: it runs only
    once the founder signs it as a MISSION, inside its own read-only light cone, budget 0 and horizon. Returns the
    spec, what it watches, and what it could not watch and why."""
    if manifests is None:
        from greg.capabilities import BUILTINS
        manifests = {mf.capability_id: mf for mf, _ in BUILTINS.values()}
    index = Index(journal)
    checks, watched, skipped, seen = [], [], [], set()
    for claim in index.claims:
        if claim["mission_id"] == mission_id:
            continue                        # the watch's own holds are its homeostasis
        for receipt in claim["receipts"]:
            reading = index.by_receipt[receipt]
            check = next((c for c in (index.specs.get(reading["mission_id"]) or {}).get("success_checks", [])
                          if c["check_id"] == reading["check_id"]), None)
            sensor = (check or {}).get("sensor") or {}
            manifest = manifests.get(sensor.get("capability"))
            where = {"claim": claim["claim"], "mission_id": reading["mission_id"], "check_id": reading["check_id"]}
            why = ("its reading named no source" if not reading["source"] else
                   "the signed check is not on record" if check is None else
                   "its sensor is not a read-only capability" if manifest is None
                   or getattr(manifest, "consequence_class", None) != "read_only" else
                   "its sensor takes an earlier action's output" if _inline_actions(sensor.get("params")) else
                   "its sensor names no target" if not sensor.get("target") else None)
            if why:
                skipped.append({**where, "why": why})
                continue
            identity = sha256_json({"sensor": sensor.get("capability"), "params": sensor.get("params", {}),
                                    "predicate": check.get("predicate")})
            if identity in seen:
                continue
            if len(checks) >= WATCH_MAX_CHECKS:
                skipped.append({**where, "why": f"the watch holds at most {WATCH_MAX_CHECKS} checks"})
                continue
            seen.add(identity)
            check_id = "w-" + identity[7:23]
            checks.append({"check_id": check_id,
                           "description": f"re-read {reading['source']['key']}"[:900] + f" (as {reading['mission_id']}"
                                          f" {reading['check_id']} read it when it was delivered)",
                           "sensor": {k: sensor[k] for k in ("capability", "params", "target") if k in sensor},
                           "predicate": check["predicate"]})
            watched.append({**where, "check_id": check_id, "source": reading["source"]["key"]})
    horizon = (now + timedelta(days=horizon_days)).isoformat().replace("+00:00", "Z")
    spec = {"mission_id": mission_id,
            "founder_expression": "watch what GREG delivered: re-read each delivered claim's sources and record a "
                                  "correction when one changed, disappeared or no longer holds",
            "intended_effect": "a delivered claim whose source changes is marked NEEDS_REVIEW, the steps that would "
                               "consume it are held, and the founder is asked; a passing re-read requalifies it",
            "priority": 10, "closure": {"kind": "infinite", "cadence_seconds": int(cadence_seconds)},
            "success_checks": checks, "strategies": [],
            "light_cone": {"capabilities": sorted({c["sensor"]["capability"] for c in checks}),
                           "targets": sorted({c["sensor"]["target"] for c in checks}),
                           "max_consequence_class": "read_only", "budget_usd": 0.0, "horizon": horizon}}
    return {"spec": spec if checks else None, "watched": watched, "skipped": skipped, "signed": False,
            "authority_created": False}


def now_utc() -> datetime:
    return datetime.now(timezone.utc)
