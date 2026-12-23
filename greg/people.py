"""One record of a person or partner, joined across missions (directive sections 41 and 43).

Nothing here is a second store. A record is computed when it is read, from two sources the body already keeps:

- the founder-signed missions that name the person (a business case's buyer, a shared work's person, a partnership, a
  customer's question) and what those missions observed;
- founder-signed ``PERSON_RECORD`` commands, re-verified at their ledger position (``goal_gravity.founder_facts``). Each
  carries one act: ``declare`` (roles, terms digest, expertise with evidence), ``consent`` (may be contacted until a
  date), ``withdraw`` (may not), ``replied`` (they answered in one mission) or ``erase``.

What changes because of it (greg/missions.py):

- a step that contacts a recorded person is held unless their consent is on record and unexpired; a withdrawal or an
  erasure holds it for anyone, recorded or not. A mission that names its person (``person``) also needs Alfonso's
  approval of that contact before he is asked to make it;
- a step that needs a field is refused at registration, and held later, when the named person has not declared that
  field with evidence, or the evidence has expired;
- a follow-up is raised once, after the signed silence, and never after a reply, a refusal or a withdrawal;
- a customer's question is answered only with the words of the signed case, or by Alfonso.

A record grants nothing: consent only lifts a hold this module put there. Commands carry identifiers, dates and sha256
digests, never a message or a document. The ledger is append-only, so ``erase`` hides everything before it from every
record and stops contact; it does not rewrite the signed missions that named the person, and the case folders are
Alfonso's to delete.
"""
from __future__ import annotations

from datetime import datetime, timedelta
import hashlib
import re
import unicodedata
import weakref

from greg.founder import instant
from greg.journal import Journal, iso

ROLES = ("customer", "creator", "institution", "distribution_partner", "worker")
PARTNER_ROLES = ("creator", "institution", "distribution_partner")
ACTS = {"declare": ({"roles"}, {"terms_sha256", "expertise"}), "consent": ({"evidence_sha256", "until"}, set()),
        "withdraw": (set(), set()), "replied": ({"mission_id"}, set()), "erase": (set(), set())}
PERSON = re.compile(r"[a-z0-9][a-z0-9-]{1,59}")
FIELD = re.compile(r"[a-z0-9][a-z0-9_-]{1,59}")
DIGEST = re.compile(r"[0-9a-f]{64}")
MISSION = re.compile(r"m:[a-z0-9][a-z0-9._-]{2,80}")
# Steps in which Alfonso approaches the person. Answering a question they asked is not an approach: it needs no
# consent, but a withdrawal still stops it.
CONTACT = ("human.send_offer", "human.agree_terms", "human.contact_partner", "human.follow_up")
REPLY = ("human.send_answer",)
FOLLOW_UP = "human.follow_up"
MAX_QUESTION_BYTES = 20_000


class PeopleError(ValueError):
    """A person record, or a mission about a person, that does not hold."""


def person_id(name: str) -> str:
    """The identifier a name is kept under: accents folded; a name with no Latin letters, or too long, by its digest.

    One name typed two ways is one identifier: composed or decomposed letters, invisible characters, and any
    apostrophe, hyphen or dash. A withdrawal recorded under one spelling must hold the next case under the other."""
    typed = unicodedata.normalize("NFKC", str(name))
    words = "".join(c if c.isalnum() or unicodedata.category(c)[0] == "M" else " " for c in typed
                    if unicodedata.category(c) != "Cf").split()
    name = " ".join(words) or typed
    folded = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", folded.lower()).strip("-")
    digest = hashlib.sha256(name.casefold().encode()).hexdigest()[:8]
    if any(c.isalpha() and not unicodedata.normalize("NFKD", c)[0].isascii() for c in name) or len(slug) < 2:
        return "p-" + digest
    return slug if len(slug) <= 60 else slug[:51].strip("-") + "-" + digest


def target_person(target) -> str | None:
    """The person a strategy's target names; ``person:human.send_offer`` names a step and ``person:alfonso`` the founder."""
    scheme, _, name = str(target or "").partition(":")
    return name if scheme == "person" and PERSON.fullmatch(name) and name not in ("alfonso", "named") else None


def person_of(spec: dict) -> str | None:
    """Who a signed mission is about: its ``person``, else its buyer, else the one person its steps name."""
    if spec.get("person"):
        return spec["person"]["id"]
    buyer = ((spec.get("provenance") or {}).get("inputs") or {}).get("buyer")
    if isinstance(buyer, str) and buyer.strip():
        return person_id(buyer)
    named = {p for s in spec.get("strategies", []) if (p := target_person(s.get("target")))}
    return named.pop() if len(named) == 1 else None


# -- the founder-signed acts ---------------------------------------------------------------------

def _later(value, now: datetime, name: str) -> str:
    try:
        at = instant(value) if isinstance(value, str) else None
    except (ValueError, OverflowError):
        at = None
    if at is None:
        raise PeopleError(f"{name} is a date with a time zone, such as 2027-06-30T00:00:00Z")
    if at <= now:
        raise PeopleError(f"{name} is already past")
    return value


def _digest(value, name: str) -> str:
    if not isinstance(value, str) or not DIGEST.fullmatch(value):
        raise PeopleError(f"{name} is the 64-hex sha256 of a document you keep")
    return value


def validate(body, now: datetime) -> dict:
    """One ``PERSON_RECORD`` body, or PeopleError. Exact fields only, so nothing else about a person is retained."""
    if not isinstance(body, dict) or not isinstance(body.get("act"), str) or body["act"] not in ACTS:
        raise PeopleError(f"a person record names one act of {sorted(ACTS)}")
    required, optional = ACTS[body["act"]]
    extra = set(body) - {"person", "act"} - required - optional
    missing = ({"person"} | required) - set(body)
    if extra or missing:
        raise PeopleError(f"{body['act']}: missing {sorted(missing)}, not accepted {sorted(extra)}")
    if not isinstance(body["person"], str) or not PERSON.fullmatch(body["person"]) or body["person"] == "alfonso":
        raise PeopleError("person is a short identifier (lowercase letters, digits and hyphens)")
    if body["act"] == "consent":
        _digest(body["evidence_sha256"], "evidence_sha256")
        _later(body["until"], now, "until")
    if body["act"] == "replied" and not (isinstance(body["mission_id"], str) and MISSION.fullmatch(body["mission_id"])):
        raise PeopleError("mission_id names the mission they replied in")
    if body["act"] == "declare":
        roles = body["roles"]
        if not isinstance(roles, list) or not roles or any(r not in ROLES for r in roles) or len(set(roles)) != len(roles):
            raise PeopleError(f"roles is a list of different values from {ROLES}")
        if "terms_sha256" in body:
            _digest(body["terms_sha256"], "terms_sha256")
        fields = []
        for item in body.get("expertise", []) if isinstance(body.get("expertise", []), list) else [None]:
            if not isinstance(item, dict) or set(item) != {"field", "evidence_sha256", "until"} \
                    or not isinstance(item["field"], str) or not FIELD.fullmatch(item["field"]):
                raise PeopleError("each expertise is a field, its evidence_sha256 and an until date")
            _digest(item["evidence_sha256"], f"evidence_sha256 of {item['field']}")
            _later(item["until"], now, f"until of {item['field']}")
            fields.append(item["field"])
        if len(set(fields)) != len(fields):
            raise PeopleError("each field of expertise is declared once")
    return body


_SEEN: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()


def signed_acts(journal: Journal) -> list[dict]:
    """Every PERSON_RECORD that verifies at its ledger position, oldest first. An in-process record counts for nothing."""
    from greg import goal_gravity
    ledger = getattr(journal, "ledger", None)
    if ledger is None or not any(e.payload.get("kind") == "PERSON_RECORD" for e in journal.replay("command.accepted")):
        return []
    records = ledger.records
    cached = _SEEN.get(ledger)
    if cached is not None and 0 < cached[0] <= len(records) and records[cached[0] - 1].hash == cached[1] \
            and not any(goal_gravity._founder_record(r) for r in records[cached[0]:]):
        return cached[2]
    seen = len(records), records[-1].hash
    facts = goal_gravity.founder_facts(ledger)
    acts = [{**c["envelope"]["body"], "issued_at": c["envelope"]["issued_at"], "command": d, "event": facts.signed_at.get(d)}
            for d, c in facts.signed.items() if c["kind"] == "PERSON_RECORD" and c["principal"] == "founder"]
    _SEEN[ledger] = (*seen, acts)
    return acts


def state(journal: Journal, person: str) -> dict | None:
    """What the signed acts say of one person now, or None. A stop outranks anything signed before it, whenever that
    arrives: a consent signed on Monday and delivered on Friday does not undo Wednesday's withdrawal."""
    out, stopped = None, None
    for act in signed_acts(journal):
        if act["person"] != person:
            continue
        at = instant(act["issued_at"])
        if act["act"] in ("withdraw", "erase"):
            stopped = at if stopped is None else max(at, stopped)
        elif act["act"] in ("consent", "declare") and stopped is not None and at < stopped:
            continue
        out = out or {"person": person, "replied": []}
        if act["act"] == "erase":
            out = {"person": person, "replied": [], "erased": act["issued_at"], "erased_event": act["event"]}
        elif act["act"] == "withdraw":
            out.pop("consent", None)
            out["withdrawn"] = act["issued_at"]
        elif act["act"] == "consent":
            out["consent"] = {k: act[k] for k in ("evidence_sha256", "until", "issued_at")}
            out.pop("withdrawn", None)
        elif act["act"] == "declare":
            out["declared"] = {k: act[k] for k in ("roles", "terms_sha256", "expertise") if k in act}
        else:
            out["replied"].append(act["mission_id"])
    return out


def admit(journal: Journal, book, body, now: datetime, issued_at: str) -> dict:
    """The command path's check of one PERSON_RECORD before it is accepted."""
    act = validate(body, now)
    known = state(journal, act["person"]) or {}
    stops = [known[k] for k in ("withdrawn", "erased") if k in known]
    if act["act"] in ("consent", "declare") and any(instant(issued_at) < instant(s) for s in stops):
        raise PeopleError(f"signed before {act['person']}'s latest withdrawal or erasure; sign it again if it is still true")
    if act["act"] == "replied":
        m = book.missions.get(act["mission_id"])
        if m is None or person_of(m.spec) != act["person"]:
            raise PeopleError(f"{act['mission_id']} is not a mission about {act['person']}")
    return {"person": act["person"], "act": act["act"], "authority_changed": False}


# -- what holds a step ---------------------------------------------------------------------------

def contact_refusal(journal: Journal, person: str, now: datetime, *, consent_needed: bool) -> str | None:
    """Why this person may not be contacted now, else None."""
    known = state(journal, person)
    if known is None:
        return f"no consent of {person} to be contacted is on record" if consent_needed else None
    if "withdrawn" in known:
        return f"{person} withdrew consent to be contacted"
    if "consent" in known:
        return None if instant(known["consent"]["until"]) > now else f"the recorded consent of {person} has expired"
    if "erased" in known:
        return f"the record of {person} was erased at their request"
    return f"no consent of {person} to be contacted is on record" if consent_needed or "declared" in known else None


def staff_stopped(journal: Journal, member: dict) -> bool:
    """Whether a roster member (greg/missions.py) withdrew or was erased, under their roster id or their name."""
    known = [state(journal, p) or {} for p in {member["person_id"], person_id(member["name"])}]
    return any("consent" not in k and ("withdrawn" in k or "erased" in k) for k in known)


def contacts(spec: dict, strategy: dict, consequence_class: str | None = None) -> bool:
    """Whether this step reaches the person the mission is about."""
    return strategy.get("function") in CONTACT + REPLY or bool(spec.get("person")) and (
        target_person(strategy.get("target")) == spec["person"]["id"] or consequence_class == "external_contact")


def expertise_needed(strategy: dict) -> str | None:
    """The field a step needs of the person it names: signed as ``expertise``, or the field of ``professional.<field>``."""
    function = str(strategy.get("function") or "")
    return strategy.get("expertise") or (function.removeprefix("professional.") if function.startswith("professional.")
                                         and target_person(strategy.get("target")) else None)


def expertise_lacking(journal: Journal, strategy: dict, now: datetime) -> str | None:
    field = expertise_needed(strategy)
    if field is None:
        return None
    person = target_person(strategy.get("target"))
    known = state(journal, person) if person else None
    held = [e for e in ((known or {}).get("declared") or {}).get("expertise", []) if e["field"] == field]
    if not held:
        return f"{person or 'nobody named'} has no declared expertise in {field}"
    return None if instant(held[0]["until"]) > now else f"the evidence of {person}'s expertise in {field} has expired"


def hold(journal: Journal, spec: dict, strategy: dict, now: datetime, consequence_class: str | None = None) -> str | None:
    """Why a step of a signed mission waits on a person's record, else None."""
    lacking = expertise_lacking(journal, strategy, now)
    if lacking:
        return lacking
    person = person_of(spec)
    if person is None or not contacts(spec, strategy, consequence_class):
        return None
    if strategy.get("function") in REPLY:
        known = state(journal, person) or {}
        stopped = "consent" not in known and ("withdrawn" in known or "erased" in known)
        return f"{person} asked not to be contacted" if stopped else None
    return contact_refusal(journal, person, now, consent_needed=bool(spec.get("person")))


def check_mission(journal: Journal, book, spec: dict, now: datetime) -> None:
    """Registration: the parts of a mission that rest on a person's record or on a signed case."""
    for s in spec["strategies"]:
        lacking = expertise_lacking(journal, s, now)
        if lacking:
            raise PeopleError(f"strategy {s['action_id']}: {lacking}; declare it with evidence (greg people declare) or "
                              "name someone who has it")
    about = spec.get("person")
    if about:
        declared = (state(journal, about["id"]) or {}).get("declared")
        if declared is None or about["role"] not in declared["roles"]:
            raise PeopleError(f"{about['id']} is not declared as a {about['role']} (greg people declare)")
        if about.get("terms_sha256") != declared.get("terms_sha256"):
            raise PeopleError(f"the terms of this mission are not the terms declared for {about['id']}")
    question = spec.get("question")
    if question:
        case = book.missions.get(question["case"])
        if case is None or not case_terms(case.spec):
            raise PeopleError(f"{question['case']} is not a signed case on this body")
        if spec.get("person") or person_of(spec) != person_of(case.spec):
            raise PeopleError("a question is about the buyer of its case")
        writes = [s["params"].get("content") for s in spec["strategies"] if s.get("capability") == "fs.write"]
        expected = [answer_text(case.spec, question)] if question["terms"] else []
        if writes != expected:
            raise PeopleError("an answer GREG writes to a customer quotes the signed terms of the case and nothing else")


# -- follow-up -----------------------------------------------------------------------------------

def replied(journal: Journal, book, m) -> bool:
    """A reply Alfonso recorded, or a question from the customer about this case."""
    person = person_of(m.spec)
    return bool(person) and m.mission_id in (state(journal, person) or {"replied": []})["replied"] \
        or any((o.spec.get("question") or {}).get("case") == m.mission_id for o in book.missions.values())


def silent_since(journal: Journal, m, strategy: dict) -> datetime | None:
    """When the last of the step's preconditions was first observed passing: from then on the person has the message."""
    first = {}
    for e in journal.replay("mission.observed"):
        p = e.payload
        if p["mission_id"] == m.mission_id and p.get("passed") and p["check_id"] in strategy["requires"]:
            first.setdefault(p["check_id"], instant(p["at"]))
    return max(first.values()) if set(first) == set(strategy["requires"]) else None


def follow_up_due(journal: Journal, book, m, strategy: dict, now: datetime) -> bool:
    """Whether the one follow-up is raised now; the caller has already seen that the person may be contacted and that
    no reply is on record."""
    if any(r.get("mission_id") == m.mission_id and (r.get("evidence") or {}).get("function") == FOLLOW_UP
           for r in book.requests.values()):
        return False                                                   # raised once, whatever became of it
    seen = [e.payload for e in journal.replay("human.refusal_observed") if e.payload["mission_id"] == m.mission_id]
    if not seen or seen[-1]["at"] != iso(now) \
            or seen[-1]["declined"] or seen[-1]["inconclusive"]:
        return False                                                   # not known, this pass, that they did not decline
    since = silent_since(journal, m, strategy)
    return since is not None and now >= since + timedelta(days=strategy["follow_up"]["after_days"])


# -- customer questions --------------------------------------------------------------------------

_WORD = re.compile(r"\w+")
_PLAIN = frozenset("a an and are at do does for hello hi how i in is it me my of on our please tell thank "
                   "thanks that the there this to us was we what which with you your s".split())
# Which signed term answers which words. A question with any other word is not answered from the terms.
_ASKS = {"price": frozenset("price cost costs amount total much".split()),
         "currency": frozenset("currency".split()),
         "reference": frozenset("payment reference".split()),
         "acceptance": frozenset("acceptance accepted terms criteria".split()),
         "offer": frozenset("offer offered include included includes receive get".split())}
_TERMS = ("offer", "price", "currency", "acceptance", "reference")


def case_terms(spec: dict) -> dict:
    inputs = (spec.get("provenance") or {}).get("inputs") or {}
    return {k: str(inputs[k]) for k in _TERMS} if spec["mission_id"].startswith("m:case-") \
        and all(k in inputs for k in _TERMS) else {}


def answering_terms(question: bytes, case: dict) -> list[str]:
    """The signed terms that answer a question, or [] when it goes to Alfonso.

    The text is data: every word must be plain connecting words, a word that asks for a term, or a word of a term it asks
    for. "What is the price?" is answered with the price; "can the price be lower?", or an instruction, is not."""
    try:
        words = set(_WORD.findall(unicodedata.normalize("NFKC", question.decode()).casefold())) - _PLAIN
    except UnicodeDecodeError:
        return []
    terms = case_terms(case)
    asked = [t for t in _TERMS if words & _ASKS[t]]
    if "price" in asked and "currency" not in asked:
        asked.insert(asked.index("price") + 1, "currency")
    known = set().union(*(_ASKS[t] | set(_WORD.findall(terms[t].casefold())) for t in asked)) if asked else set()
    return asked if words <= known else []


def answer_text(case: dict, question: dict) -> str:
    terms = case_terms(case)
    return (f"# Answer {question_ref(question)}\n\nFrom the terms signed for {terms['reference']}:\n\n"
            + "".join(f"- {t}: {terms[t]}\n" for t in question["terms"])
            # The words that close the question never stand together here: a reply that only quotes this is no yes.
            + f"\nIf this answers your question, reply with the word CONFIRMED, then {question_ref(question)}.\n")


def question_ref(question: dict) -> str:
    return "QUESTION-" + question["sha256"][:12].upper()


# -- the joined record ---------------------------------------------------------------------------

def _row(m, refused: set, accepted: set) -> dict:
    spec, passed = m.spec, sorted(c for c, o in m.observations.items() if o.get("passed"))
    kind = "question" if spec.get("question") else "partnership" if spec.get("person") else \
        "case" if case_terms(spec) else "work"
    outcome = "completed" if m.status == "ACHIEVED" else "declined" if m.mission_id in refused else \
        m.status.lower() if m.status != "ACTIVE" else "open"
    promised = {k: spec["question"][k] for k in ("case", "sha256")} if spec.get("question") else \
        case_terms(spec) or {"terms": spec["founder_expression"]}
    return {"mission_id": m.mission_id, "kind": kind, "promised": promised,
            "agreed": any(c in passed for c in ("buyer_accepted", "consent_recorded", "customer_confirmed")),
            "observed": passed, "outcome": outcome, "accepted_by_founder": m.mission_id in accepted}


def record(journal: Journal, person: str, now: datetime, *, book=None) -> dict | None:
    """Everything the body knows of one person, or None. After an erasure, only what came after it."""
    from greg.missions import MissionBook
    book = book or MissionBook(journal)
    known = state(journal, person)
    position = journal.positions("")
    after = position.get((known or {}).get("erased_event"), -1)
    registered = {e.payload["mission_id"]: position.get(e.event_id, -1) for e in journal.replay("mission.registered")}
    refused = {e.payload["mission_id"] for e in journal.replay("human.refusal_honored")}
    closures = {e.event_id: e.payload["mission_id"] for k in ("mission.achieved", "mission.appraised") for e in journal.replay(k)}
    accepted = {closures.get(e.payload.get("target_event_id")) for e in journal.replay("critique.recorded")
                if e.payload.get("verdict") == "accept"}
    rows = [_row(m, refused, accepted) for mid, m in book.missions.items()
            if person_of(m.spec) == person and registered.get(mid, -1) > after]
    if known is None and not rows:
        return None
    why = contact_refusal(journal, person, now, consent_needed=True)
    return {"person": person, **({"erased": known["erased"]} if known and "erased" in known else {}),
            **{k: v for k, v in ((known or {}).get("declared") or {}).items()},
            "consent": (known or {}).get("consent"), "contact_consented": why is None, **({"why_not": why} if why else {}),
            "missions": rows}


def records(journal: Journal, now: datetime) -> list[dict]:
    from greg.missions import MissionBook
    book = MissionBook(journal)
    people = {a["person"] for a in signed_acts(journal)} | {p for m in book.missions.values() if (p := person_of(m.spec))}
    return [r for p in sorted(people) if (r := record(journal, p, now, book=book)) is not None]


def earlier(journal: Journal, book, m, now: datetime) -> list[dict]:
    """The other missions of the same person, for the ask Alfonso reads before he approaches them again."""
    person = person_of(m.spec)
    rows = ((record(journal, person, now, book=book) if person else None) or {"missions": []})["missions"]
    return [{k: r[k] for k in ("mission_id", "kind", "outcome")} for r in rows if r["mission_id"] != m.mission_id][:20]
