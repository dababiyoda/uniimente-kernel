"""What the founder says from the phone, and what the phone shows.

FOUNDER_NOTE is a signed statement, never a command. It is an objective, a preference or a principle, and it can
revise or withdraw an earlier one. GREG keeps it on the ledger and drafts with it in view (``taught``). It holds no
authority: nothing that grants, approves, routes or dispatches reads it. An objective becomes a mission only when the
founder key signs the draft (``greg notes draft <id> --key ...``), which a phone key cannot do (greg/founder.py
DEVICE_KINDS).

``briefing`` and ``evidence`` are read-only folds of the ledger for the page: budgets, opportunities, what was
learned, and one mission's evidence with the event ids a CRITIQUE needs to challenge it.
"""
from __future__ import annotations

import re

from greg.journal import Journal

KINDS = ("objective", "preference", "principle")
MAX_TEXT = 2000
# Words that ask for authority. The note is kept, and its record says that it granted none.
ASKS_AUTHORITY = re.compile(
    r"\b(?:you (?:may|can)|feel free to|go ahead and|without (?:asking|my approval|approval)|no need to ask|"
    r"(?:i )?(?:authori[sz]e|approve|permit|allow)(?:s|d)?)\b", re.I)
NO_AUTHORITY = ("This is kept as something you told GREG. It permits nothing new: spending, publishing, contacting "
                "anyone or a wider scope still needs your signed approval or a mission signed with your founder key.")
STOPWORDS = frozenset("about after again always before could every from have into just keep make more most never only "
                      "other please should some than that their them then there these they this those what when which "
                      "while will with without would your".split())
OPPORTUNITY_CAPABILITIES = ("pilot.decide", "venture.assess")


class NoteError(ValueError):
    pass


def apply_note(journal: Journal, body: dict, digest: str, *, signer: str, at: str) -> dict:
    """Record one signed note. ``revises`` names the note it replaces; ``withdrawn`` retires that note instead."""
    if set(body) - {"type", "text", "revises", "withdrawn"} or not {"type", "text"} <= set(body):
        raise NoteError("a note takes type and text, and optionally revises and withdrawn")
    kind, text = body["type"], body["text"]
    if kind not in KINDS:
        raise NoteError(f"a note is one of {', '.join(KINDS)}")
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
        raise NoteError(f"a note has 1 to {MAX_TEXT} characters of text")
    revises, withdrawn = body.get("revises"), body.get("withdrawn", False)
    if not isinstance(withdrawn, bool) or (withdrawn and revises is None):
        raise NoteError("withdrawn is true or false, and a withdrawal names the note it revises")
    note_id = "note-" + digest[7:31]
    kept = journal.retained("founder.note", note_id)     # the same command, applied again after a stop
    if kept is not None:
        return kept.payload
    if revises is not None:
        standing = {n["note_id"]: n for n in notes(journal)}
        if revises not in standing:
            raise NoteError("a note revises one that stands; that one is unknown, revised or withdrawn")
        if standing[revises]["type"] != kind:
            raise NoteError("a note revises one of its own type")
    record = {"note_id": note_id, "type": kind, "text": text.strip(), "revises": revises, "withdrawn": withdrawn,
              "signer": signer, "command_digest": digest, "at": at, "authority_changed": False,
              **({"asks_for_authority": True, "note": NO_AUTHORITY} if ASKS_AUTHORITY.search(text) else {})}
    journal.record("founder.note", record, key=note_id, sensitivity="confidential")
    return record


def notes(journal: Journal) -> list[dict]:
    """The notes that stand, oldest first: each revision replaces the one it names."""
    standing: dict[str, dict] = {}
    for event in journal.replay("founder.note"):
        note = event.payload
        standing.pop(note.get("revises"), None)
        if not note["withdrawn"]:
            standing[note["note_id"]] = note
    return list(standing.values())


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z][a-z-]{3,}", text.lower()) if w not in STOPWORDS}


def taught(standing: list[dict], text: str) -> list[dict]:
    """The founder's teachings a draft must have in view: every principle, and the preferences that share a word."""
    words = _words(text)
    return [{"note_id": n["note_id"], "type": n["type"], "text": n["text"]} for n in standing
            if n["type"] == "principle" or (n["type"] == "preference" and words & _words(n["text"]))]


def evidence(journal: Journal, mission_id: str) -> dict | None:
    """One mission's evidence, newest first. Each row names its event, which is what a CRITIQUE challenges."""
    spec = next((e.payload["spec"] for e in journal.replay("mission.registered")
                 if e.payload["mission_id"] == mission_id), None)
    if spec is None:
        return None
    said: dict[str, list] = {}
    for e in journal.replay("critique.recorded"):
        said.setdefault(e.payload["target_event_id"], []).append(
            {k: e.payload[k] for k in ("verdict", "evidence_type", "text")})
    rows = []
    for e in journal.replay("mission."):
        p, what = e.payload, e.type.removeprefix("greg.mission.")
        if p.get("mission_id") != mission_id or what not in ("action", "observed", "achieved", "held", "unmet"):
            continue
        rows.append({"event_id": e.event_id, "what": what, "at": e.occurred_at, "action_id": p.get("action_id"),
                     "check_id": p.get("check_id"), "status": p.get("status"), "passed": p.get("passed"),
                     "capability": p.get("capability"), "cost_usd": p.get("cost_usd"), "receipt": p.get("receipt"),
                     "reasons": p.get("reasons"), "challenges": said.get(e.event_id, [])})
    return {"mission_id": mission_id, "intended_effect": spec["intended_effect"], "rows": rows[::-1][:50],
            "rows_total": len(rows)}


# Every opportunity GREG looked at leaves one of these behind. "Validated" needs verified money, never a verdict.
DISPOSITIONS = ("validated_opportunity", "awaiting_founder", "rejected_thesis", "market_failure",
                "stronger_research_question", "missing_capability", "transferable_mechanism", "reusable_procedure")


def disposition(decision: dict, *, paid: bool = False) -> dict:
    """What this opportunity became, and what is kept from it, from the decision alone."""
    verdict, e = decision.get("verdict"), decision.get("economics") or {}
    if paid:
        return {"disposition": "validated_opportunity", "kept": "verified revenue on this mission"}
    if verdict == "PROPOSE":
        return {"disposition": "awaiting_founder", "kept": "a deal both sides gain from, on paper; no buyer has paid"}
    if verdict in ("CONDITIONAL", "ABSTAIN", "needs_more_evidence"):
        ask = e.get("confirm_next") or e.get("cases_without_a_value")
        question = (f"which of {', '.join(ask[:5])}{' ...' if len(ask) > 5 else ''} "
                    f"{'are real' if e.get('confirm_next') else 'are worth what'}?" if ask else decision.get("reason"))
        return {"disposition": "stronger_research_question", "kept": question or "what evidence would decide it"}
    if verdict == "WALK_AWAY" and "mutual_fee_range" in decision:
        if decision["mutual_fee_range"]:
            return {"disposition": "rejected_thesis", "kept": f"rejected at this fee; reopen when {decision.get('reopen_when')}"}
        if e.get("eligible"):
            return {"disposition": "market_failure", "kept": "the problem is real, but serving it costs more than it "
                                                             "is worth here; a cheaper way to serve it would reopen it"}
    return {"disposition": "rejected_thesis", "kept": decision.get("reason") or "the buyer's own process solves it"}


def yielded(journal: Journal) -> dict:
    """What the opportunities taught beyond their own verdicts: read from records, never asserted."""
    from greg import sop
    used: dict[str, set] = {}
    for e in journal.replay("mission.action"):
        p = e.payload
        if p.get("capability") in OPPORTUNITY_CAPABILITIES and p.get("status") == "DONE":
            used.setdefault(p["capability"], set()).add(p["mission_id"])
    return {"transferable_mechanism": sorted(c for c, missions in used.items() if len(missions) > 1),
            "reusable_procedure": sorted(sop.ratified(journal)),
            "missing_capability": sorted({e.payload.get("function") for e in journal.replay("deficit.opened")
                                          if e.payload.get("function")} -
                                         {e.payload.get("function") for e in journal.replay("deficit.resolved")})}


def opportunities(journal: Journal) -> list[dict]:
    """The latest delivered commercial decision per mission, read from its receipt. A verdict is a private
    recommendation, never cash: verified revenue is only in ``ventures``."""
    from greg import venture_books
    latest: dict[str, dict] = {}
    paid = {mid for row in venture_books.books(journal) if float(row["verified_revenue"]) > 0 for mid in row["cases"]}
    for e in journal.replay("mission.action"):
        p = e.payload
        if p.get("capability") not in OPPORTUNITY_CAPABILITIES or p.get("status") != "DONE" or not p.get("receipt"):
            continue
        receipt = journal.ledger.find(p["receipt"])
        output = ((receipt.payload.get("result") or {}).get("output") or {}) if receipt is not None else {}
        decision = output.get("decision", output)      # pilot.decide nests its decision; a venture memo is flat
        latest[p["mission_id"]] = {
            "mission_id": p["mission_id"], "event_id": e.event_id, "at": e.occurred_at,
            "verdict": decision.get("verdict"), "supersedes": output.get("supersedes"),
            "decision": {k: v for k, v in {**decision, **(decision.get("economics") or {})}.items() if k != "path" and
                         (isinstance(v, (str, int, float, bool)) or v is None)},
            "revisions": latest.get(p["mission_id"], {}).get("revisions", -1) + 1,
            **disposition(decision, paid=p["mission_id"] in paid)}
    return sorted(latest.values(), key=lambda row: row["at"], reverse=True)


def briefing(journal: Journal, home=None) -> dict:
    """Notes, budgets, opportunities and learning, in one read."""
    from greg import metrics, routing, scorecard, sop, venture_books
    from greg.missions import MissionBook
    book = MissionBook(journal)
    budgets = [{"mission_id": mid, "status": m.status, "budget_usd": m.cone.budget_usd, "spent_usd": m.spent_usd,
                "committed_usd": m.committed_usd, "mandate_ends": m.cone.horizon,
                "actions_done": m.actions_done} for mid, m in book.missions.items()]
    challenged = [{"critique_id": e.payload["critique_id"], "verdict": e.payload["verdict"],
                   "text": e.payload["text"], "regression": e.payload.get("regression")}
                  for e in journal.replay("critique.recorded")]
    capabilities: dict[str, str] = {}
    for e in journal.replay("capability.state"):
        capabilities[e.payload["capability_id"]] = e.payload["state"]
    corrections = journal.replay("evidence.correction")
    return {
        "notes": notes(journal),
        "budgets": budgets,
        "opportunities": opportunities(journal), "opportunities_yielded": yielded(journal),
        "ventures": venture_books.books(journal),
        "learning": {
            "critiques": challenged[-20:][::-1], "critiques_total": len(challenged),
            "corrections_propagated": len(corrections),
            "track_record": routing.track_record(journal),
            "procedures_ratified": sorted(sop.ratified(journal)),
            "procedures_waiting_for_you": [r.get("procedure_id") for r in sop.awaiting_ratification(journal)],
            "capability_states": capabilities},
        "scorecard": scorecard.scorecard(journal, home),
        "progress": {"verified_founder_device_closures": metrics.vepmc(journal)["VEPMC"],
                     "missions_registered": len(book.missions),
                     "missions_achieved": sum(1 for m in book.missions.values() if m.status == "ACHIEVED")},
    }
