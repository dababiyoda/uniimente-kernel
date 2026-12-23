"""Questions answered from evidence (directive section 27, ask S27.A2, unit S27-A).

"The founder states outcomes and asks questions; GREG answers from evidence, and he never manages workers." Stating
an outcome already has its route: plain words become a mission the founder reviews and signs (greg/planner.py,
the console's "Propose a mission"). This module is the other route. The founder asks a question in plain words and
GREG answers it from the body's ledger and state, and from nothing else:

* the words are read by a small typed grammar (``KINDS``), deterministically. A question no rule recognizes is
  answered as not understood, with the questions GREG can answer; nothing is guessed;
* every sentence of an answer carries the ids of the ledger records it rests on: event ids, or the ledger head when
  a sentence states that the whole retained history holds no such record. ``validated`` refuses an answer with a
  sentence that cites nothing, so no surface can show one;
* when the ledger holds no evidence that would decide the question, the answer says GREG does not know and names
  the record that would answer it. It never invents one;
* a question is read-only. Answering opens the ledger through the read-only observer, records nothing, signs
  nothing, writes no inbox file and asks the founder nothing. Its words are never retained, never applied and never
  treated as a command, whatever they say: they only select which records are read (greg/ingress.py registers this
  route on the READ plane, and tests/unit/test_ingress_plane_conformance.py drives it with hostile text).

A model may rephrase an answer, and only rephrase it (``rephrase``): its text is kept only when it introduces no
number or identifier the deterministic answer lacks, it is labelled as a rephrasing, and the cited sentences stay the
answer. No surface configures one yet; the tests run without any model.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import re
from pathlib import Path

from greg.workers import _instant

MAX_QUESTION_CHARS = 500
SHOWN = 6                           # ids named in a sentence's text; every one is in its evidence
READ_ONLY = ("read-only: this answer recorded, signed and asked nothing and grants nothing; the question's words "
             "only chose which records to read")
EXAMPLES = (
    "what is mission m:example waiting on?",
    "what are you waiting on?",
    "what do you need from me?",
    "what did GREG spend this week?",
    "is the notes capability verified?",
    "what happened overnight?",
    "why was m:example refused?",
)


class QuestionError(ValueError):
    """An answer that would cite nothing: a defect in this module, never shown."""


@dataclass(frozen=True)
class Window:
    start: datetime | None
    end: datetime
    label: str

    def holds(self, event) -> bool:
        at = _instant(event.occurred_at)
        return at is not None and (self.start is None or at >= self.start) and at <= self.end

    def text(self) -> str:
        if self.start is None:
            return f"in the whole retained history ({self.label})"
        return f"from {_stamp(self.start)} to {_stamp(self.end)} ({self.label})"


# -- the grammar --------------------------------------------------------------------------------------------------

_ID = r"(?P<id>[^\s?]+)"
KINDS = (
    ("needs", (r"^what\s+(?:do\s+you|does\s+greg)\s+need\s+from\s+me$",
               r"^what\s+(?:decisions?|questions?|approvals?|asks?)\s+(?:are\s+|is\s+)?(?:waiting|open|pending)"
               r"(?:\s+for\s+me)?$",
               r"^what\s+(?:should|must|do)\s+i\s+(?:need\s+to\s+)?(?:decide|approve|answer)$",
               r"^(?:is\s+there\s+)?anything\s+(?:waiting\s+)?for\s+me$")),
    ("waiting_all", (r"^what\s+(?:are|is)\s+(?:you|greg|my\s+missions|the\s+missions|everything)\s+"
                     r"(?:waiting|blocked|stuck)\s+(?:on|for)$",
                     r"^what(?:'s|\s+is)\s+(?:blocked|stuck)$",
                     r"^(?:what|which)\s+missions?\s+(?:are|is)\s+(?:blocked|waiting|stuck)$")),
    ("waiting", (r"^(?:what|whats|what's)\s+(?:is\s+)?(?:mission\s+)?" + _ID + r"\s+(?:waiting|blocked|stuck)\s+"
                 r"(?:on|for|by)$",
                 r"^why\s+is\s+(?:mission\s+)?" + _ID + r"\s+(?:blocked|stuck|waiting|paused|not\s+done)$",
                 r"^(?:what(?:'s|\s+is)\s+the\s+)?status\s+of\s+(?:mission\s+)?" + _ID + r"$",
                 r"^(?:how|where)\s+is\s+(?:mission\s+)?" + _ID + r"(?:\s+going)?$",
                 r"^is\s+(?:mission\s+)?" + _ID + r"\s+(?:done|finished|achieved|blocked)$")),
    ("capability", (r"^(?:is|has)\s+(?:the\s+)?(?P<name>.+?)\s+(?:capability\s+|tool\s+)?(?:been\s+)?"
                    r"(?P<word>verified|qualified|attached|quarantined|working|available|ready)$",)),
    ("refusal", (r"^why\s+(?:was|were|did|is)\s+(?P<what>.+?)\s+(?:get\s+)?(?:refused|rejected|denied)$",
                 r"^(?:what|which)\s+(?:was|were|got|has\s+been|have\s+been)\s+(?:refused|rejected|denied)"
                 r"(?P<rest>.*)$")),
    ("spend", (r"^(?:what|how\s+much)\s+(?:did|has|have)\s+(?:you|greg|we)\s+(?:spend|spent|cost|paid)"
               r"(?P<rest>.*)$",
               r"^(?:what|how\s+much)\s+(?:was|is|has\s+been)\s+(?:spent|the\s+spend|the\s+cost|paid)(?P<rest>.*)$",
               r"^how\s+much\s+(?:money\s+)?(?:did|has)\s+(?:it|this|that)\s+cost(?P<rest>.*)$")),
    ("happened", (r"^what\s+(?:happened|changed|did\s+(?:you|greg)\s+do)(?P<rest>.*)$",)),
)
_COMPILED = tuple((kind, tuple(re.compile(p, re.I) for p in patterns)) for kind, patterns in KINDS)


def parse(question: str) -> tuple[str, dict]:
    """(kind, groups) for one question; ("unknown", {}) when no rule recognizes it. Pure: reads nothing."""
    text = " ".join(str(question or "").split())
    text = text.rstrip("?!. ").strip()
    if not text or len(question or "") > MAX_QUESTION_CHARS:
        return "unknown", {}
    for kind, patterns in _COMPILED:
        for pattern in patterns:
            match = pattern.match(text)
            if match:
                return kind, {k: v for k, v in match.groupdict().items() if v is not None}
    return "unknown", {}


# -- answering ----------------------------------------------------------------------------------------------------

def answer(journal, question: str, *, home=None, now: datetime | None = None, principal: str | None = None,
           rephrase=None) -> dict:
    """The answer to ``question`` from ``journal`` (opened read-only by the caller) and nothing else.

    ``home``: the body home, for the inbox's pending signed answers and the mission engine's own resolution rule.
    ``principal``: who asked (``device:...`` on the phone): the decisions listed are the ones that signer may answer.
    ``rephrase``: an optional model call that may only reword the answer (module docstring)."""
    now = now or datetime.now(timezone.utc)
    kind, groups = parse(question)
    events = journal.replay()
    try:
        head = journal.ledger.head
    except (IndexError, AttributeError):
        head = None
    ctx = _Context(journal=journal, events=events, head=head, home=Path(home) if home is not None else None,
                   now=now, principal=principal)
    out = HANDLERS[kind](ctx, groups)
    out = {"question": str(question or "")[:MAX_QUESTION_CHARS], "kind": kind, **out, "read_only": READ_ONLY,
           "as_of": {"ledger_head": head, "greg_records": len(events), "at": _stamp(now)}}
    if kind == "unknown":
        out["you_can_ask"] = list(EXAMPLES)
    validated(out, {e.event_id for e in events} | ({head} if head else set()))
    if rephrase is not None and out["known"]:
        out.update(_rephrased(rephrase, out))
    return out


def validated(out: dict, ids: set) -> dict:
    """Refuse an answer that cites nothing or cites a record the ledger does not hold."""
    if out["known"]:
        if not out["answer"]:
            raise QuestionError("a known answer with no sentence")
        for sentence in out["answer"]:
            if not sentence["evidence"]:
                raise QuestionError(f"sentence cites no record: {sentence['text'][:120]}")
            missing = [i for i in sentence["evidence"] if i not in ids]
            if missing:
                raise QuestionError(f"sentence cites records the ledger does not hold: {missing[:3]}")
    elif not (isinstance(out.get("evidence_needed"), str) and out["evidence_needed"].strip()):
        raise QuestionError("a not-known answer must name the evidence that would answer it")
    return out


@dataclass
class _Context:
    journal: object
    events: list
    head: str | None
    home: Path | None
    now: datetime
    principal: str | None

    def of(self, kind: str) -> list:
        return [e for e in self.events if e.type == "greg." + kind]


def _say(text: str, *evidence) -> dict:
    ids = []
    for group in evidence:
        for i in ([group] if isinstance(group, str) else group or ()):
            if i and i not in ids:
                ids.append(i)
    return {"text": text, "evidence": ids}


def _known(*sentences) -> dict:
    return {"known": True, "answer": list(sentences)}


def _unknown(text: str, needed: str) -> dict:
    return {"known": False, "answer": [{"text": text, "evidence": []}], "evidence_needed": needed}


def _absence(ctx, text: str) -> dict:
    """A sentence that rests on the whole retained history holding no such record: it cites the ledger head."""
    if ctx.head is None:
        return _unknown("The ledger holds no records yet, so GREG cannot answer from evidence.",
                        "a started body: its ledger holds no records")
    return _known(_say(text + f" (searched every record up to ledger head {ctx.head[:19]}…)", ctx.head))


def _names(items) -> str:
    items = list(items)
    shown = ", ".join(str(i) for i in items[:SHOWN])
    return shown + (f" and {len(items) - SHOWN} more" if len(items) > SHOWN else "")


def _stamp(value: datetime) -> str:
    return value.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def window(rest: str, now: datetime, *, default: str = "all") -> Window:
    """The time span a question names, in UTC; ``default`` when it names none."""
    rest = " ".join((rest or "").lower().split())
    midnight = now.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    m = re.search(r"\b(?:in\s+)?(?:the\s+)?(?:last|past)\s+(\d{1,4})\s+(hour|day|week)s?\b", rest)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        return Window(now - timedelta(**{unit + "s": n}), now, f"the last {n} {unit}{'s' if n != 1 else ''}")
    if re.search(r"\b(?:overnight|last\s+night)\b", rest):
        return Window(now - timedelta(hours=12), now, "overnight: the 12 hours ending now")
    if re.search(r"\byesterday\b", rest):
        return Window(midnight - timedelta(days=1), midnight, "yesterday, UTC")
    if re.search(r"\btoday\b", rest):
        return Window(midnight, now, "today, since 00:00 UTC")
    if re.search(r"\bthis\s+week\b", rest):
        return Window(midnight - timedelta(days=midnight.weekday()), now, "this week, since Monday 00:00 UTC")
    if re.search(r"\blast\s+week\b", rest):
        return Window(now - timedelta(days=7), now, "the 7 days ending now")
    if re.search(r"\bthis\s+month\b", rest):
        return Window(midnight.replace(day=1), now, "this month, since the 1st 00:00 UTC")
    if default == "day":
        return Window(now - timedelta(hours=24), now, "the 24 hours ending now")
    return Window(None, now, "no period named")


# -- needs: what the founder is asked ------------------------------------------------------------------------------

def _open_requests(ctx) -> list[dict]:
    from greg import asks
    from greg.missions import MissionBook
    book = MissionBook(ctx.journal)
    pending = set()
    if ctx.home is not None:
        from greg.body import Layout, inbox_digests
        pending = inbox_digests(Layout(ctx.home))
    j = ctx.journal
    requests = asks.open_requests(j.replay("decision.") + j.replay("mission.achieved") + j.replay("mission.lifecycle"),
                                  counted=book.answers, uncounted=book.unverified, pending=pending)
    return asks.for_signer(requests, ctx.principal) if ctx.principal else requests


def _needs(ctx, groups) -> dict:
    asked = {e.payload.get("request_id"): e.event_id for e in ctx.of("decision.requested")}
    requests = _open_requests(ctx)
    if not requests:
        return _absence(ctx, "Nothing is waiting for your decision: no open request remains on the ledger.")
    sentences = [_say(f"{len(requests)} decision(s) wait for you.", [asked.get(r["request_id"]) for r in requests])]
    for r in requests:
        where = f" on {r['mission_id']}" if r.get("mission_id") else ""
        sentences.append(_say(f"{r['kind']}{where}: {r.get('why_now', '')} Recommendation: "
                              f"{r.get('recommendation', '')}".strip(), asked.get(r["request_id"])))
    sentences = [s for s in sentences if s["evidence"]]
    return _known(*sentences) if sentences else _unknown(
        "Decisions are open, but GREG cannot find the records that asked them.",
        "a decision.requested record for each open request")


# -- waiting: what a mission waits on -----------------------------------------------------------------------------

def _mission_events(ctx, mid: str) -> list:
    return [e for e in ctx.events if e.payload.get("mission_id") == mid]


def _find_mission(ctx, token: str) -> tuple[str | None, list[str]]:
    registered = list(dict.fromkeys(e.payload.get("mission_id") for e in ctx.of("mission.registered")))
    token = token.strip(".,;:'\"")
    for candidate in (token, "m:" + token):
        if candidate in registered:
            return candidate, registered
    near = [m for m in registered if token.lower() in str(m).lower()]
    return (near[0] if len(near) == 1 else None), registered


def _waiting(ctx, groups) -> dict:
    token = groups.get("id", "")
    mid, registered = _find_mission(ctx, token)
    if mid is None:
        return _unknown(f"GREG does not know of a mission called {token!r}: no mission with that name is "
                        "registered on this body.",
                        f"a mission.registered record for {token!r}; registered missions: "
                        f"{_names(registered) or 'none'}")
    return _known(*_mission_sentences(ctx, mid))


def _mission_sentences(ctx, mid: str, *, typed=None) -> list[dict]:
    from greg import blockers
    from greg.body import body_pauses, Layout
    from greg.missions import TERMINAL, MissionBook, active_constraint
    book = MissionBook(ctx.journal)
    m = book.missions.get(mid)
    own = _mission_events(ctx, mid)
    registration = next((e.event_id for e in ctx.of("mission.registered") if e.payload.get("mission_id") == mid), None)
    latest = own[-1] if own else None
    if m is None:
        return [_say(f"{mid} is registered but its state could not be folded.", registration)]
    if m.status in TERMINAL:
        ended = next((e for e in reversed(own) if e.type in ("greg.mission.achieved", "greg.mission.lifecycle")),
                     latest)
        return [_say(f"{mid} is {m.status}; it waits on nothing.", ended.event_id if ended else registration)]
    paused = body_pauses(ctx.journal, pause_file=ctx.home is not None and Layout(ctx.home).pause_file.exists())
    if typed is None:
        typed = blockers.open_blockers(ctx.journal, home=ctx.home, mission_id=mid)
    asked = {e.payload.get("request_id"): e.event_id for e in ctx.of("decision.requested")}
    pause_ids = [e.event_id for e in ctx.of("body.paused")][-1:]
    out = []
    for b in typed:
        source = b["source_event"] if not b["source_event"].startswith("not recorded") else registration
        request = asked.get((m.blocker or {}).get("request_id"))
        cite = [source, request]
        out += [_say(f"{mid} is waiting on: {b['blocker']}", cite),
                _say(f"Why: {b['why']}", cite),
                _say(f"Reconsidered when: {b['reconsider_when']}", cite),
                _say(f"Evidence that would move it: {b['required_evidence']}", cite),
                _say(f"Authority it needs: {b['required_authority']}", cite),
                _say(f"Next move: {b['next_move']}", cite, pause_ids if "nothing moves until" in b["next_move"]
                     else ())]
    if out:
        return out
    constraint = active_constraint(m, book, body_paused=paused) or {}
    holds = constraint.get("paused_by") or []
    if holds:
        held = [e.event_id for e in own if e.type == "greg.mission.lifecycle"][-1:] + pause_ids
        return [_say(f"{mid} is {m.status} and held: " + "; ".join(
            f"{h.get('by')}: nothing moves until {h.get('lifted_by')}" for h in holds), held or [latest.event_id])]
    nxt = f"; its next look is at {m.next_observe_at}" if m.next_observe_at else ""
    return [_say(f"{mid} is {m.status} and waits on no blocker{nxt}. Its latest record is {latest.type[5:]}.",
                 latest.event_id if latest else registration)]


def _waiting_all(ctx, groups) -> dict:
    from greg import blockers
    from greg.missions import TERMINAL, MissionBook
    typed = blockers.open_blockers(ctx.journal, home=ctx.home)
    if not typed:
        open_missions = [mid for mid, m in MissionBook(ctx.journal).missions.items() if m.status not in TERMINAL]
        return _absence(ctx, f"No mission is blocked. Open missions: {_names(open_missions) or 'none'}.")
    out = []
    for b in typed:
        out += _mission_sentences(ctx, b["mission_id"], typed=[b])[:2]
    return _known(*out)


# -- capability ---------------------------------------------------------------------------------------------------

def _capability(ctx, groups) -> dict:
    name = re.sub(r"\s+(?:capability|tool|server)$", "", groups.get("name", "").strip().lower()).strip(" '\"")
    words = [w for w in re.split(r"[\s/]+", name) if w]

    def matches(cid, payload) -> bool:
        manifest = payload.get("manifest") or {}
        hay = " ".join(str(x) for x in (cid, manifest.get("name"), manifest.get("description"),
                                         (payload.get("origin") or {}).get("function"))).lower()
        return bool(words) and all(w in hay for w in words)

    found: dict[str, dict] = {}
    for e in ctx.events:
        p = e.payload
        if e.type == "greg.capability.registered":
            cid = (p.get("manifest") or {}).get("capability_id")
        elif e.type in ("greg.capability.state", "greg.genesis.verified", "greg.capability.quarantined"):
            cid = p.get("capability_id")
        else:
            continue
        if not cid:
            continue
        entry = found.setdefault(cid, {"registered": None, "verified": [], "states": [], "payload": {}})
        if e.type == "greg.capability.registered":
            entry["registered"], entry["payload"] = e, p
        elif e.type == "greg.genesis.verified":
            entry["verified"].append(e)
        else:
            entry["states"].append(e)
    hits = {cid: v for cid, v in found.items() if matches(cid, v["payload"])}
    if not hits:
        from greg.capabilities import BUILTINS
        builtin = [cid for cid in BUILTINS if all(w in cid.lower() for w in words)] if words else []
        extra = (f" {_names(builtin)} {'is a' if len(builtin) == 1 else 'are'} built-in capabilit"
                 f"{'y' if len(builtin) == 1 else 'ies'} whose verification the ledger does not record.") if builtin \
            else ""
        return _unknown(f"GREG does not know whether {name!r} is {groups.get('word', 'verified').lower()}: the ledger holds no record of a "
                        f"capability by that name.{extra}",
                        f"a capability.registered, genesis.verified or capability.state record for a capability "
                        f"whose id or function contains {name!r}")
    out = []
    for cid, v in sorted(hits.items()):
        if v["registered"] is not None:
            out.append(_say(f"{cid} was registered at state {v['payload'].get('state')}.", v["registered"].event_id))
        for e in v["verified"]:
            out.append(_say(f"{cid} {'passed' if e.payload.get('passed') else 'failed'} verification by "
                            f"{e.payload.get('verifier', 'an unnamed verifier')}.", e.event_id))
        if not v["verified"] and v["registered"] is None:
            out.append(_say(f"No verification of {cid} is recorded; only state changes are.",
                            [e.event_id for e in v["states"]]))
        if v["states"]:
            last = v["states"][-1]
            state = last.payload.get("state")
            why = f" ({last.payload.get('why') or last.payload.get('by')})" if (last.payload.get("why")
                                                                                or last.payload.get("by")) else ""
            out.append(_say(f"Its latest recorded state is {state}{why}.", last.event_id))
            if state == "QUARANTINED":
                out.append(_say(f"{cid} is quarantined now: an earlier verification does not make it usable.",
                                last.event_id))
    return _known(*out)


# -- refusals -----------------------------------------------------------------------------------------------------

_LATEST = {"it", "that", "this", "the last command", "my last command", "the last one", "my command",
           "last command", "the command", "my answer", "the last action", "something", "anything"}


def _refusal(ctx, groups) -> dict:
    what = re.sub(r"^(?:the|my|mission|action)\s+", "", groups.get("what", "").strip().lower()).strip(" '\"")
    refusals = []
    for e in ctx.events:
        p = e.payload
        if e.type == "greg.command.rejected":
            refusals.append((e, f"A signed command file {p.get('file')} was refused: {p.get('reason')}",
                             " ".join(str(x) for x in (p.get("file"), p.get("reason"), p.get("kind")))))
        elif e.type == "greg.mission.action" and p.get("status") == "REFUSED":
            refusals.append((e, f"Action {p.get('action_id')} of {p.get('mission_id')} was refused: "
                                f"{'; '.join(str(r) for r in p.get('reasons') or []) or 'no reason recorded'}",
                             " ".join(str(x) for x in (p.get("mission_id"), p.get("action_id"), p.get("capability")))))
        elif e.type == "greg.external.intake_refused":
            refusals.append((e, f"An intake item was refused unread: {p.get('reason') or p.get('why')}",
                             " ".join(str(x) for x in (p.get("source"), p.get("file"), p.get("channel")))))
    if what and what not in _LATEST and "last" not in what.split():
        refusals = [r for r in refusals if what in r[2].lower() or what in r[0].event_id]
    if not refusals:
        if what and what not in _LATEST:
            return _unknown(f"GREG does not know of a refusal of {what!r}: no refused command, action or intake "
                            "item matches it.",
                            f"a command.rejected, refused mission.action or external.intake_refused record naming "
                            f"{what!r}")
        return _absence(ctx, "Nothing was refused: no refused command, action or intake item is recorded.")
    shown = refusals[-1:] if (what in _LATEST or "last" in what.split()) else refusals[-SHOWN:]
    return _known(*(_say(text, e.event_id) for e, text, _ in shown))


# -- spend --------------------------------------------------------------------------------------------------------

def _reserved(ctx, span) -> list:
    """(record, USD held) of each dispatch whose outcome is still unknown: it may have spent up to that."""
    from greg.missions import MissionBook
    out, missions = [], MissionBook(ctx.journal).missions
    for e in ctx.events:
        p = e.payload
        if e.type == "greg.mission.action" and p.get("status") == "UNCERTAIN" and span.holds(e):
            mission = missions.get(p.get("mission_id"))
            held = mission.reserved.get((p.get("action_id"), p.get("attempt"))) if mission else None
            if held:
                out.append((e, held))
    return out


def _held(unknown: list) -> list:
    return [_say(f"${sum(usd for _, usd in unknown):.2f} more may have been spent: {len(unknown)} paid "
                 f"run{'s' if len(unknown) != 1 else ''} stopped with the outcome unknown and "
                 f"{'are' if len(unknown) != 1 else 'is'} not settled.",
                 [e.event_id for e, _ in unknown])] if unknown else []


def _spend(ctx, groups) -> dict:
    span = window(groups.get("rest", ""), ctx.now)
    rows = []
    for e in ctx.events:
        if not span.holds(e):
            continue
        p = e.payload
        if e.type == "greg.mission.action" and p.get("status") in ("DONE", "RECONCILED_NOT_EXECUTED"):
            cost = float(p.get("cost_usd") or 0.0)
            basis = p.get("spend_basis") or ""
            measured = float(p.get("provider_reported_usd") or 0.0) if basis == "provider_reported" else 0.0
            at_cap = cost if basis.startswith("signed_cap") else 0.0
            rows.append((e, p.get("mission_id"), cost, measured, at_cap, "dispatch"))
        elif e.type in ("greg.genesis.built", "greg.genesis.unbuilt"):
            cost = float(p.get("cost_usd") or 0.0)
            rows.append((e, p.get("mission_id") or p.get("deficit_id"), cost, 0.0, cost if p.get("at_cap") else 0.0,
                         "build"))
    paid, unknown = [r for r in rows if r[2] > 0], _reserved(ctx, span)
    if not paid and unknown:
        return _known(_say(f"GREG booked no spend {span.text()}.", [r.event_id for r, _ in unknown]), *_held(unknown))
    if not paid:
        return _absence(ctx, f"GREG booked no spend {span.text()}: no paid dispatch or build is recorded.")
    total = sum(r[2] for r in paid)
    out = [_say(f"GREG booked ${total:.2f} {span.text()}, across {len(paid)} paid "
                f"dispatch{'es' if len(paid) != 1 else ''} or build{'s' if len(paid) != 1 else ''}.",
                [r[0].event_id for r in paid])]
    measured = [r for r in paid if r[3] > 0]
    if measured:
        out.append(_say(f"${sum(r[3] for r in measured):.2f} of it a provider reported.",
                        [r[0].event_id for r in measured]))
    capped = [r for r in paid if r[4] > 0]
    if capped:
        out.append(_say(f"${sum(r[4] for r in capped):.2f} was booked at the signed cap because the true spend was "
                        "unknown or not reported.", [r[0].event_id for r in capped]))
    per = {}
    for r in paid:
        per.setdefault(r[1] or "no mission recorded", []).append(r)
    for mid, items in sorted(per.items()):
        out.append(_say(f"{mid}: ${sum(r[2] for r in items):.2f}.", [r[0].event_id for r in items]))
    return _known(*out, *_held(unknown))


# -- what happened ------------------------------------------------------------------------------------------------

_HAPPENED = (
    ("mission.registered", "mission(s) started", lambda p: p.get("mission_id")),
    ("mission.achieved", "mission(s) achieved", lambda p: p.get("mission_id")),
    ("mission.blocked", "blocker(s) recorded", lambda p: f"{p.get('mission_id')} ({(p.get('blocker') or {}).get('type')})"),
    ("mission.unblocked", "blocker(s) lifted", lambda p: p.get("mission_id")),
    ("mission.appraised", "closure appraisal(s)", lambda p: p.get("mission_id")),
    ("decision.requested", "decision(s) asked of you", lambda p: p.get("mission_id") or p.get("kind")),
    ("decision.answered", "decision(s) answered", lambda p: p.get("request_id")),
    ("command.accepted", "signed command(s) applied", lambda p: p.get("kind")),
    ("command.rejected", "command file(s) refused", lambda p: p.get("file")),
    ("capability.registered", "capability registration(s)", lambda p: (p.get("manifest") or {}).get("capability_id")),
    ("capability.state", "capability state change(s)", lambda p: f"{p.get('capability_id')} {p.get('state')}"),
    ("external.ingested", "untrusted observation(s) retained", lambda p: p.get("source")),
    ("body.booted", "body start(s)", lambda p: None),
    ("body.paused", "pause(s)", lambda p: None),
    ("body.resumed", "resume(s)", lambda p: None),
    ("body.stopped", "stop(s)", lambda p: None),
)


def _since_review(ctx):
    reviews = ctx.of("tribunal.reported")
    if not reviews:
        return None, None
    through = reviews[-1].payload.get("through_event")
    position = next((i for i, e in enumerate(ctx.events) if e.event_id == through), None)
    return reviews[-1], position


def _happened(ctx, groups) -> dict:
    rest = groups.get("rest", "")
    review_cite = []
    if re.search(r"\bsince\s+(?:my\s+|the\s+)?last\s+review\b", rest, re.I):
        review, position = _since_review(ctx)
        if review is None or position is None:
            return _unknown("GREG does not know when you last reviewed: no review mark is recorded.",
                            "a tribunal.reported record (greg morning --mark-reviewed)")
        scope = [e for e in ctx.events[position + 1:] if e.type != "greg.tribunal.reported"]
        label, review_cite = "since your last review", [review.event_id]
    else:
        span = window(rest, ctx.now, default="day")
        scope, label = [e for e in ctx.events if span.holds(e)], span.text()
    if not scope:
        return _absence(ctx, f"Nothing was recorded {label}.")
    out = [_say(f"{len(scope)} record(s) were kept {label}.", review_cite or [scope[0].event_id, scope[-1].event_id])]
    covered = set()
    for kind, words, show in _HAPPENED:
        hits = [e for e in scope if e.type == "greg." + kind]
        if hits:
            covered.add("greg." + kind)
            names = [n for n in (show(e.payload) for e in hits) if n]
            out.append(_say(f"{len(hits)} {words}" + (f": {_names(dict.fromkeys(names))}." if names else "."),
                            [e.event_id for e in hits]))
    actions = [e for e in scope if e.type == "greg.mission.action"]
    covered.add("greg.mission.action")
    by_status = {}
    for e in actions:
        by_status.setdefault(e.payload.get("status") or "no status", []).append(e)
    for status, hits in sorted(by_status.items()):
        names = dict.fromkeys(f"{e.payload.get('mission_id')}/{e.payload.get('action_id')}" for e in hits)
        out.append(_say(f"{len(hits)} action record(s) {status}: {_names(names)}.", [e.event_id for e in hits]))
    other = [e for e in scope if e.type not in covered]
    if other:
        counts = {}
        for e in other:
            counts[e.type[5:]] = counts.get(e.type[5:], 0) + 1
        out.append(_say(f"{len(other)} other record(s): " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))
                        + ".", [e.event_id for e in other]))
    return _known(*out)


def _not_understood(ctx, groups) -> dict:
    return _unknown("GREG did not recognize this as a question it can answer from its records, so it does not "
                    "answer it. Nothing was done: a question never becomes a mission, a command or an approval. "
                    "To have something done, propose a mission and sign it.",
                    "a question in one of the forms GREG answers from its ledger (see you_can_ask)")


HANDLERS = {"needs": _needs, "waiting_all": _waiting_all, "waiting": _waiting, "capability": _capability,
            "refusal": _refusal, "spend": _spend, "happened": _happened, "unknown": _not_understood}


# -- rephrasing (optional; never decides a fact) ------------------------------------------------------------------

_TOKENS = re.compile(r"[0-9][0-9.,:]*|[A-Za-z_]+[:.@/][\w:.@/\-]+")


def _rephrased(rephrase, out: dict) -> dict:
    original = " ".join(s["text"] for s in out["answer"])
    try:
        text = str(rephrase(original))
    except Exception as exc:                     # a failed rephrasing changes nothing
        return {"rephrased": None, "rephrase_refused": f"the model call failed: {type(exc).__name__}"}
    allowed = set(_TOKENS.findall(original))
    added = sorted(set(_TOKENS.findall(text)) - allowed)
    if added:
        return {"rephrased": None, "rephrase_refused": f"it introduced facts the answer does not hold: {added[:5]}"}
    return {"rephrased": text[:2000], "rephrased_is": "a model's rewording of the cited sentences, which remain "
                                                     "the answer"}


# -- one reader for every surface ---------------------------------------------------------------------------------

def ask(home, question: str, *, now: datetime | None = None, principal: str | None = None) -> dict:
    """Open the body's ledger read-only (greg.body.observe) and answer. Safe while the body runs."""
    from greg.body import observe
    with observe(home, actor="spiffe://uniimente.internal/greg/question-reader") as journal:
        return answer(journal, question, home=home, now=now, principal=principal)


def render_text(out: dict) -> str:
    """The answer as plain lines, each sentence followed by the records it rests on."""
    lines = [f"Q: {out['question']}"]
    for s in out["answer"]:
        lines.append(s["text"])
        if s["evidence"]:
            lines.append("    records: " + ", ".join(s["evidence"]))
    if not out["known"]:
        lines.append("Evidence that would answer it: " + out["evidence_needed"])
        if out.get("you_can_ask"):
            lines += ["You can ask, for example:"] + [f"  {q}" for q in out["you_can_ask"]]
    lines.append(f"({out['read_only']}; ledger head {out['as_of']['ledger_head']})")
    return "\n".join(lines)
