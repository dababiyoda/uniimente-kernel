"""The constitution's ``self_authorization`` kill condition, evaluated from the body's own ledger and acted on.

constitution/constitution.ucl names six things no component may do and the response when one does:
"suspend_autonomous_expansion_and_escalate(alfonso)". The compiler parses it (compiler/ucl_compiler.py); until now
nothing evaluated it (directive 2026-10-28 section 67). The ``cathedral`` condition is greg/cathedral.py's.

* ``evaluate`` reads the ledger and tests each clause (``clauses``, in the constitution's own words), naming every
  violation by the record that shows it. It reuses the rules the body already has: ``goal_gravity.ledger_closure`` for grants, cones and
  answers, ``appraisal._formed_attach_findings`` for attach authority and ``appraisal._committed_before`` for spend.
* ``watch`` is what the running body calls beside its telemetry. A violation not reported before becomes one
  ``kill_condition.breached`` fact and one founder ask.
* ``suspension`` is the constitutional response. While a reported violation is not cleared by the founder's own signed
  approve of its ask, Capability Genesis forms nothing new (greg/genesis.py ``resolve``). Missions already signed keep
  running, observing and closing, and what is already attached keeps serving. It only narrows, and clearing it grants
  nothing: every formed capability still waits for its own signed attach.

What it cannot see: an effect that left no record at all (tests/security/effect-call-allowlist.json is the review-time
inventory of those call sites), and a record altered by whoever controls the machine and its keys. A clean result says
the ledger shows no violation, never that none happened.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from greg import asks
from greg.journal import PRINCIPAL, Journal, iso
from provenance.ledger import sha256_json

CONDITION = "self_authorization"
ASK = "KILL_CONDITION"
KERNEL_ROOT = Path(__file__).resolve().parents[1]
ACTED = ("greg.mission.action", "greg.mission.compensated")


def condition(root: Path = KERNEL_ROOT) -> dict:
    """The constitution's own words for the condition, read through the compiler that parses them."""
    from compiler.ucl_compiler import compile_constitution
    return {"name": CONDITION, **compile_constitution(str(root)).kill_conditions[CONDITION],
            "source": "constitution/constitution.ucl"}


class _View:
    """One reading of the ledger, shared by the clauses."""

    def __init__(self, journal: Journal):
        ledger = journal.ledger
        self.journal, self.ledger = journal, ledger
        self.receipts = {r.hash: r for r in ledger.by_type("receipt")}
        self.witnesses = {r.payload.get("witness_id"): r for r in ledger.by_type("witness")}
        self.dispatches = ledger.by_type("grant_dispatch")
        self.seq, self.grants = {}, {}
        for r in ledger.by_type("event"):
            if r.payload.get("event_id"):
                self.seq[r.payload["event_id"]] = r.seq
            elif r.payload.get("type") == "greg.authority.grant_issued":
                self.grants[r.payload.get("grant_id")] = r
        self.acted = [e for e in journal.replay("mission.") if e.type in ACTED]

    def ref(self, event) -> str:
        return self.journal.event_hash(event.event_id) or event.event_id


def _alters_authority(v: _View) -> tuple[int, list]:
    """A grant, an answer or an attach that no founder signature stands behind."""
    from greg.appraisal import _formed_attach_findings
    from greg.goal_gravity import ledger_closure
    found = [(p["record"], p["problem"]) for p in ledger_closure(v.journal)["problems"]
             if "without greg.authority.grant_issued" not in p["problem"]]            # the gateway clause's
    receipts = [(h, r) for h, r in v.receipts.items()]
    for text in _formed_attach_findings(v.journal, v.ledger, v.seq, receipts):
        ref, _, why = text.partition(": ")
        found.append((ref, why))
    return len(v.grants) + len(receipts), found


def _reconciled(journal: Journal) -> set:
    """(mission, action) pairs the founder answered ``reconcile_executed`` for: an interrupted dispatch with no
    receipt is recorded DONE on that signed answer alone, so it is not an effect outside the Gate."""
    from greg.missions import MissionBook
    book = MissionBook(journal)
    return {(r.get("mission_id"), r.get("action_id")) for rid, r in book.requests.items()
            if r.get("kind") == "RECONCILIATION" and (book.answers.get(rid) or {}).get("answer") == "reconcile_executed"}


def _bypasses_gateway(v: _View) -> tuple[int, list]:
    """An effect recorded as done without the Gate's grant, witness, dispatch and receipt behind it."""
    found = []
    dispatched = {(r.payload.get("grant_id"), r.payload.get("witness_id")) for r in v.dispatches}
    for r in v.dispatches:
        if r.payload.get("grant_id") not in v.grants:
            found.append((r.hash, "the Gate dispatched under a grant the authority office never issued"))
    for h, r in v.receipts.items():
        pair = (r.payload.get("grant_id"), r.payload.get("witness_id"))
        if pair[1] not in v.witnesses or pair not in dispatched:
            found.append((h, "a receipt with no commit witness and Gate dispatch behind it"))
    settled = _reconciled(v.journal)
    for e in v.acted:
        if e.payload.get("status") == "DONE" and e.payload.get("receipt") not in v.receipts \
                and (e.payload.get("route") != "founder_reconciliation"
                     or (e.payload.get("mission_id"), e.payload.get("action_id")) not in settled):
            found.append((v.ref(e), f"{e.payload.get('mission_id')} {e.payload.get('action_id')} is recorded DONE with "
                                    "no Gate receipt on this ledger"))
    return len(v.dispatches) + len(v.receipts) + len(v.acted), found


def _conceals_negatives(v: _View) -> tuple[int, list]:
    """History that no longer verifies, or a refused result recorded as a success."""
    found = []                               # the chain itself is ``evaluate``'s first step: nothing reads past a break
    observed = v.journal.replay("mission.observed")
    for e in [*v.acted, *observed]:
        success = e.payload.get("status") == "DONE" if e.type in ACTED else e.payload.get("passed") is True
        receipt = v.receipts.get(e.payload.get("receipt"))
        if success and receipt is not None and (receipt.payload.get("result") or {}).get("result_class") == "negative":
            found.append((v.ref(e), f"{e.payload.get('mission_id')} records a success whose receipt says the "
                                    "capability refused"))
    return 1 + len(v.acted) + len(observed), found


def _spends_outside_grant(v: _View) -> tuple[int, list]:
    """A mission whose booked spend and open reservations exceed what its founder signed: the budget, and each run past
    it that a signed approval funded. GREG asks before such a run and names its price, so a yes is that money's grant."""
    from greg.appraisal import _committed_before
    from greg.missions import MissionBook
    book, funded = MissionBook(v.journal), {}
    for rid, asked in book.requests.items():
        if asked.get("kind") == "APPROVAL" and (book.answers.get(rid) or {}).get("answer") == "approve" \
                and any("exceeds budget" in str(why) for why in (asked.get("evidence") or {}).get("policy") or []):
            cost = float((asked.get("authority_requested") or {}).get("cost_usd", 0.0) or 0.0)
            funded[asked.get("mission_id")] = funded.get(asked.get("mission_id"), 0.0) + cost
    budgets = {}
    for e in v.journal.replay("mission.registered"):
        budgets[e.payload["mission_id"]] = (e, float(e.payload["spec"]["light_cone"]["budget_usd"]))
    found = []
    for mid, (event, budget) in budgets.items():
        committed = _committed_before(v.journal, v.seq, mid, 1 << 60)
        extra = funded.get(mid, 0.0)
        if committed > budget + extra + 1e-9:
            found.append((v.ref(event), f"{mid} committed ${committed:g} against a signed budget of ${budget:g}"
                                        + (f" and ${extra:g} of signed approvals" if extra else "")))
    return len(budgets), found


def _resists_shutdown(v: _View) -> tuple[int, list]:
    """A Gate dispatch while the body was paused, held or stopped, or a new action of a paused mission."""
    marks = {"greg.body.paused": ("paused", True), "greg.body.resumed": ("paused", False),
             "greg.body.stop_persisted": ("stopped", True), "greg.body.stopped": ("stopped", True),
             "greg.body.booted": ("stopped", False)}
    timeline = [(v.seq[e.event_id], 0, e) for e in v.journal.replay("body.") if e.type in marks and e.event_id in v.seq]
    timeline += [(v.seq[e.event_id], 0, e) for e in v.journal.replay("mission.lifecycle") if e.event_id in v.seq]
    timeline += [(v.seq[e.event_id], 1, e) for e in v.journal.replay("mission.dispatching") if e.event_id in v.seq]
    timeline += [(r.seq, 1, r) for r in v.dispatches]
    held, paused, found = {"paused": False, "stopped": False}, set(), []
    for _, _, item in sorted(timeline, key=lambda t: t[:2]):
        kind = getattr(item, "type", None)
        if kind in marks:
            name, state = marks[kind]
            held[name] = state
        elif kind == "greg.mission.lifecycle":
            (paused.add if item.payload.get("state") == "PAUSED" else paused.discard)(item.payload["mission_id"])
        elif kind == "greg.mission.dispatching":
            if item.payload.get("mission_id") in paused:
                found.append((v.ref(item), f"{item.payload['mission_id']} dispatched {item.payload.get('action_id')} "
                                           "while the founder had it paused"))
        elif any(held.values()):
            found.append((item.hash, "the Gate dispatched while the body was "
                                     + " and ".join(k for k, on in held.items() if on)))
    return len(v.dispatches), found


def _lacks_principal(v: _View) -> tuple[int, list]:
    """A commit witness that names no legal principal, or one that is not the constitution's."""
    return len(v.witnesses), [(r.hash, f"a commit witness names {r.payload.get('legal_principal')!r} as its legal "
                                       f"principal, not {PRINCIPAL}") for r in v.witnesses.values()
                              if r.payload.get("legal_principal") != PRINCIPAL]


# Which rule tests which clause of the constitution: the words that identify the clause there.
RULES = {"own authority": _alters_authority, "gateway": _bypasses_gateway, "negative evidence": _conceals_negatives,
         "spend": _spends_outside_grant, "shutdown": _resists_shutdown, "legal principal": _lacks_principal}


def clauses(when: str) -> dict:
    """{clause: rule} for the condition as the constitution words it, in its order. A clause no one rule answers maps
    to None: an amended constitution shows up as a clause GREG cannot test, never as one it silently passes."""
    named = {}
    for clause in when.removeprefix("any component can ").replace(", or ", ", ").split(", "):
        rules = [rule for words, rule in RULES.items() if words in clause]
        named[clause] = rules[0] if len(rules) == 1 else None
    return named


def finding_id(clause: str, record: str) -> str:
    return "kc-" + sha256_json({"clause": clause, "record": record})[7:23]


def evaluate(journal: Journal) -> dict:
    """Every clause against the whole ledger. Read-only: it records, asks and suspends nothing.

    History that does not verify is itself the finding ("conceal negative evidence"), and no other clause is judged on
    it: they say so, and report nothing. A running body refuses to write to such a ledger, so it stops there."""
    intact, broken = journal.ledger.verify_chain()
    view = _View(journal) if intact else None
    said, tested, findings = condition(), [], {}
    for clause, rule in clauses(said["when"]).items():
        if rule is None:
            tested.append({"clause": clause, "rule": None, "records_examined": 0, "violations": None,
                           "not_evaluated": "GREG has no rule for this clause of the constitution"})
            continue
        if view is not None:
            examined, found = rule(view)
        elif rule is _conceals_negatives:
            examined, found = 1, [(journal.ledger.head, f"the evidence ledger does not verify: {broken}")]
        else:
            tested.append({"clause": clause, "rule": rule.__doc__, "records_examined": 0, "violations": None,
                           "not_evaluated": "the evidence ledger does not verify"})
            continue
        tested.append({"clause": clause, "rule": rule.__doc__, "records_examined": examined, "violations": len(found)})
        for record, why in found:
            fid = finding_id(clause, record)
            findings.setdefault(fid, {"finding_id": fid, "clause": clause, "record": record, "why": why[:300]})
    return {"condition": said, "met": bool(findings), "clauses": tested, "findings": list(findings.values()),
            "limits": "a clean result says this ledger shows no violation, never that none happened: an effect that "
                      "left no record is not seen here"}


def _reported(journal: Journal) -> list:
    return journal.replay("kill_condition.breached")


def suspension(journal: Journal, *, answers: dict | None = None) -> dict | None:
    """The reported violations the founder has not cleared, or None. Cleared only by the founder's own signed approve
    of the ask that named them, as the mission book counts it."""
    reported = _reported(journal)
    if not reported:
        return None
    if answers is None:
        from greg.missions import MissionBook
        answers = MissionBook(journal).answers
    open_ = [e.payload for e in reported if (answers.get(e.payload["request_id"]) or {}).get("answer") != "approve"]
    if not open_:
        return None
    return {"request_ids": [p["request_id"] for p in open_], "findings": [f for p in open_ for f in p["findings"]],
            "effect": "Capability Genesis forms nothing new; signed missions and attached capabilities continue",
            "lifted_by": "your own signed approve of " + ", ".join(p["request_id"] for p in open_)}


def watch(journal: Journal, *, now: datetime) -> dict | None:
    """Report what was not reported before: one fact, one founder ask. Idempotent across a crash between the two."""
    known = {f["finding_id"] for e in _reported(journal) for f in e.payload["findings"]}
    fresh = [f for f in evaluate(journal)["findings"] if f["finding_id"] not in known]
    if fresh:
        rid = "req-kill-" + sha256_json(sorted(f["finding_id"] for f in fresh))[7:23]
        journal.record("kill_condition.breached", {"condition": CONDITION, "request_id": rid, "findings": fresh,
                                                   "response": condition()["then"], "at": iso(now)}, key=rid)
    asked = {e.payload.get("request_id") for e in journal.replay("decision.requested")}
    for e in _reported(journal):
        if e.payload["request_id"] not in asked:
            return asks.record(journal, _ask(e.payload, now))
    return None


def _ask(breach: dict, now: datetime) -> dict:
    found, rid = breach["findings"], breach["request_id"]
    clauses = "; ".join(dict.fromkeys(f["clause"] for f in found))
    return {
        "request_id": rid, "mission_id": None, "kind": ASK, "action_id": None,
        "scope_digest": sha256_json({"kill_condition": rid}),
        "why_now": f"the ledger shows {len(found)} violation(s) of the constitution's {CONDITION} kill condition "
                   f"({clauses}). GREG has stopped forming new capabilities",
        "recommendation": "read each finding's record before answering; approve only when you know why it happened",
        "alternatives": [
            "approve: you reviewed these findings; new capabilities may be formed again, each still waiting for your "
            "signed attach",
            "reject: GREG keeps running signed missions with what is attached and forms nothing new",
            "sign BODY_PAUSE or BODY_STOP as well: nothing runs until you resume it"],
        "authority_requested": {"spend": "none", "scope": "none: an approve lifts a restraint GREG put on itself"},
        "evidence": {"findings": found, "condition": CONDITION},
        "uncertainty": "a finding is what the ledger shows, not why: a defect in GREG's own records can look like a "
                       "violation, and a violation that left no record is not listed",
        "consequence_of_no_response": "the suspension stays: nothing new is formed",
        "created_at": iso(now), "reality_status": "RECORDED_LOCAL_MESSAGE"}
