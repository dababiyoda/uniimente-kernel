"""Formats derived from one approved item: script, thread, page, newsletter issue, translation (``greg content``).

An item is a plain-text file, and its bytes are what the founder approved::

    # Title
    Audited suppliers may be paid about 12% sooner [1].

    Sources:
    [1] https://example.org/report

One claim per line, each ending in its citations. Everything a derivative carries (claims, hedges, citations,
sources) is therefore under one digest.

approval    ``approval`` finds that digest in the body's own ledger: a receipted ``daleobanks.publish`` whose organ
            record names the digest, dispatched under a scope the founder approved with a signed DECISION. There is
            no other way in: an edited item has another digest, and an approval file is not read. The founder signs
            the draft's path, not its text, so the last ``daleobanks.verify`` reading before he was asked must also
            name the digest: a draft swapped after the ask is not approved. An item whose mission was later
            corrected or expired (greg/corrections.py) is refused as stale.
wording     a derivative repeats the claims as written, or takes supplied wording (a person's or a model's), one
            line per claim, which ``check_wording`` refuses when it drops or changes a citation, a hedge, a
            limiting word, a negation, a figure, its unit of time or measure, or a name. That is a refuter, not
            proof of equal meaning, so each changed line is listed beside the approved one (``reworded``).
translation the same idea across languages through small fixed word lists (``LANGUAGES``): citations, figures,
            scales, months, names, hedge classes and negations must survive. It is not a semantic check.
effects     nothing here publishes, sends or contacts anyone. Each result is an unpublished draft that needs its own
            approval; a page is stored in a local site that ``foundry/systems/webserver.py`` serves on loopback only.
answers     ``citation_report`` counts, in answer-engine answers someone recorded, how many cite an owned page.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import unicodedata
from urllib.parse import unquote, urlsplit

from greg.cognition.evidence import (HEDGES, NEGATORS, NUMBER_WORDS, _OPENERS, _SPELLED, _spelled,
                                     distortions)

MAX_BYTES = 65536
MAX_CLAIMS = 32
POST_LIMIT = 280
UNPUBLISHED = {"published": False, "sent": False, "authority_created": False,
               "needs": "its own founder approval before anyone outside sees it"}
WORDING_LIMITS = ("citations, hedges, limiting words, negations, figures, units and names are counted; that is not proof "
                  "that the wording means the same: two figures or names that changed places, a negation that moved and "
                  "added words are not detected. Read each line of 'reworded' against the approved one")
# Words that narrow a claim or say how a figure bounds it. Losing one widens what is said even when no hedge is lost.
LIMITERS = frozenset("""some most many few only except unless if about average partly sometimes often usually nearly almost
                     up can should would expected believed reportedly potentially potential seems seem tends tend
                     least more less fewer than over under below above half quarter quarters third thirds""".split())
# Units a figure is read in, by every spelling. "3 months" is not "3 years".
_UNITS = {word: names.split()[0] for names in (
    "second seconds sec secs", "minute minutes min mins", "hour hours hr hrs", "day days", "week weeks", "month months",
    "year years yr yrs", "decade decades", "mg", "g gram grams", "kg kilogram kilograms", "ton tons tonne tonnes",
    "mm", "cm", "m metre metres meter meters", "km kilometre kilometres kilometer kilometers", "mile miles",
    "ml", "l litre litres liter liters", "point points", "dollar dollars", "euro euros", "pound pounds")
    for word in names.split()}

_MARK = re.compile(r"\[(\d{1,3})\]")
_CLAIM = re.compile(r"(\S.*?)\s*((?:\[\d{1,3}\]\s*)+)([.!?]?)")
_SOURCE = re.compile(r"\[(\d{1,3})\]\s+(\S.{0,499})")
_ABBREVIATION = re.compile(r"\b(?:Dr|Mr|Mrs|Ms|St|vs|No|Inc|Ltd|Co|e\.g|i\.e|U\.S|U\.K)\.\s")
_SENTENCE_END = re.compile(r"[.!?][\"'”’)]?\s+\S")
_LETTERS = re.compile(r"[^\W\d_]+")
_MONTHS = "January February March April May June July August September October November December".split()


class DerivativeError(ValueError):
    pass


def _clean(text, what: str, limit: int) -> str:
    """One line of bounded printable text. Control and bidirectional characters can hide what a reader sees."""
    if not isinstance(text, str) or not text.strip() or len(text) > limit:
        raise DerivativeError(f"{what} must be 1 to {limit} characters of text")
    if any(unicodedata.category(ch) in ("Cc", "Cf", "Zl", "Zp", "Cs") for ch in text):
        raise DerivativeError(f"{what} contains a control or invisible character")
    return " ".join(text.split())


def _instant(value, what: str) -> datetime:
    try:
        at = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        raise DerivativeError(f"{what} must be an ISO 8601 time") from None
    if at.tzinfo is None:
        raise DerivativeError(f"{what} needs a time zone")
    return at


def load_json(path) -> object:
    """Strict JSON: no NaN or Infinity, no repeated key (a second value would silently win)."""
    def unique(pairs):
        if len({k for k, _ in pairs}) != len(pairs):
            raise DerivativeError(f"{path}: repeated key")
        return dict(pairs)

    def constant(name):
        raise DerivativeError(f"{path}: {name} is not a value")
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique, parse_constant=constant)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DerivativeError(f"cannot read {path}: {exc}") from None


# -- the item ------------------------------------------------------------------------------------------------------

def parse(data: bytes) -> dict:
    """The approved bytes as title, cited claims and sources. A claim without a citation is refused."""
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_BYTES:
        raise DerivativeError(f"an item is 1 to {MAX_BYTES} bytes of text")
    try:
        lines = [line.strip() for line in data.decode("utf-8").split("\n")]
    except UnicodeDecodeError:
        raise DerivativeError("an item is UTF-8 text") from None
    lines = [_clean(line, "a line", 2000) for line in lines if line]
    if not lines or not lines[0].startswith("# ") or lines.count("Sources:") != 1:
        raise DerivativeError("an item starts with '# Title' and has one 'Sources:' section")
    cut = lines.index("Sources:")
    sources = {}
    for line in lines[cut + 1:]:
        found = _SOURCE.fullmatch(line)
        if not found or int(found[1]) in sources:
            raise DerivativeError(f"a source is one '[n] reference' line with its own number: {line[:80]!r}")
        sources[int(found[1])] = found[2]
    claims = []
    for line in lines[1:cut]:
        found = _CLAIM.fullmatch(line)
        if not found:
            raise DerivativeError(f"uncited claim: {line[:120]!r}")
        text = found[1] + found[3]
        if _MARK.search(text) or _SENTENCE_END.search(_ABBREVIATION.sub(" ", text)):
            raise DerivativeError(f"one claim per line, with its citations at the end: {line[:120]!r}")
        cites = [int(n) for n in _MARK.findall(found[2])]
        if len(set(cites)) != len(cites) or not set(cites) <= set(sources):
            raise DerivativeError(f"claim cites a source that is not listed, or one twice: {line[:120]!r}")
        claims.append({"text": text, "citations": cites})
    if not 1 <= len(claims) <= MAX_CLAIMS:
        raise DerivativeError(f"an item has 1 to {MAX_CLAIMS} claims")
    if set(sources) != {n for c in claims for n in c["citations"]}:
        raise DerivativeError("every listed source must be cited by a claim")
    return {"digest": "sha256:" + hashlib.sha256(data).hexdigest(), "title": lines[0][2:].strip(), "claims": claims,
            "sources": sources, "text": data.decode("utf-8")}


def approval(journal, digest: str, *, now: datetime) -> dict:
    """The founder's approval of exactly these bytes, from the ledger; refused when there is none in force."""
    from greg import corrections
    from greg.goal_gravity import founder_facts
    book = founder_facts(journal.ledger).book      # counts only answers a signed DECISION stands behind
    approved = {(r["mission_id"], r["scope_digest"]): rid for rid, r in book.requests.items()
                if r.get("kind") == "APPROVAL" and (book.answers.get(rid) or {}).get("answer") == "approve"}
    grants = {r.payload["grant_id"]: r.payload for r in journal.ledger.by_type("event")
              if r.payload.get("type") == "greg.authority.grant_issued"}
    at = journal.positions("")
    asked_at = {e.payload["request_id"]: at[e.event_id] for e in journal.replay("decision.requested")}
    withdrawn = {c["mission_id"]: c["state"] for c in corrections.claims(journal, now) if c["state"] != "CURRENT"}
    stale = None
    for event in journal.replay("mission.action"):
        p = event.payload
        if p.get("capability") != "daleobanks.publish" or p.get("status") != "DONE" or not p.get("receipt"):
            continue
        record = journal.ledger.find(p["receipt"])
        if record is None or record.record_type != "receipt":
            continue
        grant_id, result = record.payload.get("grant_id"), record.payload.get("result") or {}
        output, scope = result.get("output"), (grants.get(grant_id) or {}).get("scope_digest")
        request = approved.get((p["mission_id"], scope))
        if result.get("result_class") != "positive" or not isinstance(output, dict) or request is None:
            continue
        organ = output.get("daleobanks_ledger") or {}
        asked = [e.get("payload") or {} for e in organ.get("tail") or [] if e.get("event") == "greg_publish_request"]
        if organ.get("chain_ok") is not True or not any(
                "sha256:" + str(a.get("content_sha256")) == digest and a.get("greg_grant") == grant_id for a in asked):
            continue
        if _draft_read_before(journal, p["mission_id"], asked_at.get(request, -1), at) != digest:
            stale = "the draft was not read with these bytes before the founder was asked"
            continue
        if p["mission_id"] in withdrawn:
            stale = f"mission {p['mission_id']} is {withdrawn[p['mission_id']]}"
            continue
        return {"digest": digest, "mission_id": p["mission_id"], "request_id": request, "grant_id": grant_id,
                "receipt": p["receipt"]}
    if stale:
        raise DerivativeError(f"the approval of {digest} is stale: {stale}")
    raise DerivativeError(f"no founder-approved publish request on this ledger submitted {digest}")


def _draft_read_before(journal, mission_id: str, position: int, at: dict) -> str | None:
    """The digest of the draft in the mission's last ``daleobanks.verify`` reading before the founder was asked."""
    found = None
    for event in journal.replay("mission.observed"):
        if event.payload["mission_id"] == mission_id and event.payload.get("receipt") and at[event.event_id] < position:
            record = journal.ledger.find(event.payload["receipt"])
            output = ((record.payload.get("result") or {}).get("output") if record is not None else None)
            if isinstance(output, dict) and output.get("draft_sha256"):
                found = output["draft_sha256"]
    return found


def load_item(journal, path, *, now: datetime | None = None) -> dict:
    """The one way to an item every format below takes: parsed from its bytes and found approved."""
    try:
        with open(path, "rb") as handle:
            data = handle.read(MAX_BYTES + 1)
    except OSError as exc:
        raise DerivativeError(f"cannot read the item: {exc}") from None
    item = parse(data)
    return {**item, "approval": approval(journal, item["digest"], now=now or datetime.now(timezone.utc))}


def _approved(item: dict) -> dict:
    """The item, unless anything in it no longer matches the bytes that were approved."""
    stands = item.get("approval") or {}
    if parse(item["text"].encode()) != {k: v for k, v in item.items() if k != "approval"} or \
            stands.get("digest") != item["digest"]:
        raise DerivativeError("the item is not the approved text")
    return item


# -- wording -------------------------------------------------------------------------------------------------------

_MAY_MONTH = re.compile(r"\b(?:(?:in|on|since|until|by|last|next|of|from|to|before|after|during|early|mid|late|\d{1,2})"
                        r"[\s-]+May\b|May(?=\s+\d))")
_SCALES = {"thousand": r"thousand", "million": r"millions?", "billion": r"billions?", "trillion": r"trillions?"}


def _words(text: str) -> list[str]:
    """Lower-case words, without the month of May: it is not the hedge."""
    return [w.lower() for w in _LETTERS.findall(_MAY_MONTH.sub(" ", re.sub(r"n['’]t\b", " not", text)))]


def _digits(text: str, *, keep_one: bool = False) -> str:
    """Spelled numbers as digits. ``keep_one`` leaves "one", which other languages write as an article."""
    return _SPELLED.sub(lambda m: m[0] if keep_one and m[0].lower() == "one" else _spelled(m), text)


def _units(text: str) -> Counter:
    """The unit each figure is followed by, as in "3 years", "3-year" and "1.5kg"."""
    found = re.findall(r"\d[\s-]*(?:(?:thousand|[mbtr]*illions?)\s+)?([A-Za-z]+)\b", _digits(text))
    return Counter(_UNITS[w.lower()] for w in found if w.lower() in _UNITS)


def _scales_in(text: str, table: dict) -> Counter:
    found = Counter()
    for name, pattern in table.items():                 # in table order: "mil millones" is taken before "mil"
        text, n = re.subn(rf"\b(?:{pattern})\b", " ", text, flags=re.I)
        found[name] += n
    return +found


def _amounts(text: str, *, group: str = ",", percent: str = "percent|per cent") -> Counter:
    """Signed figures as plain decimals, read by the language's own thousands separators, and currency signs."""
    text = re.sub(rf"(\d)\s*(?:(?:{percent})\b|%)", r"\1%", text, flags=re.I)
    out = Counter(ch for ch in text if ch in "$€£¥")
    for sign, whole, dec, pct in re.findall(
            rf"((?<![\w)\]])[-−])?[$€£¥]?(\d{{1,3}}(?:[{re.escape(group)}]\d{{3}})+(?!\d)|\d+)"
            r"(?:[.,](\d+))?(%?)", text):
        out[("-" if sign else "") + (re.sub(r"\D", "", whole).lstrip("0") or "0") + ("." + dec if dec else "") + pct] += 1
    return out


def _months(text: str) -> Counter:
    found = Counter(_MONTHS.index(w) for w in _LETTERS.findall(text) if w in _MONTHS and w != "May")
    found[_MONTHS.index("May")] = len(_MAY_MONTH.findall(text))
    return +found


def _names(text: str) -> tuple[set[str], str | None]:
    """Capitalised words, and the first word apart when only its place may have capitalised it."""
    words = [w for w in _LETTERS.findall(text) if len(w) > 1]
    names = {w for i, w in enumerate(words) if w[0].isupper() and w not in _MONTHS and w.lower() not in NUMBER_WORDS
             and (i or w.lower() not in _OPENERS)}
    first = words[0] if words and words[0] in names else None
    if first and not (first[1:].lower() != first[1:] or first in words[1:] or len(words) > 1 and words[1][0].isupper()):
        return names - {first}, first
    return names, None


def _split_marks(text: str) -> tuple[str, list[int]]:
    return re.sub(r"\s+([.!?,;:])", r"\1", " ".join(_MARK.sub(" ", text).split())), sorted(int(n) for n in _MARK.findall(text))


def check_wording(claim: dict, wording: str, *, cited: bool = True) -> str:
    """The supplied wording without its markers, or a refusal naming what it changed."""
    text, marks = _split_marks(_clean(wording, "wording", 2000))
    problems = []
    if cited and marks != sorted(claim["citations"]):
        problems.append(f"citations {marks} instead of {sorted(claim['citations'])}")
    old, new = _words(claim["text"]), _words(text)
    guarded = HEDGES | LIMITERS                     # counted: "may fall and may rise" keeps both
    lost = sorted(Counter(w for w in old if w in guarded) - Counter(new))
    if lost:
        problems.append(f"dropped {lost}")
    negations = [sum(w in NEGATORS for w in words) for words in (old, new)]
    if negations[0] != negations[1]:
        problems.append("changed a negation")
    if _amounts(_digits(text)) != _amounts(_digits(claim["text"])) or \
            _scales_in(text, _SCALES) != _scales_in(claim["text"], _SCALES):
        problems.append("changed the figures")
    if _units(text) != _units(claim["text"]):
        problems.append("changed the unit of a figure")
    if _months(text) != _months(claim["text"]):
        problems.append("changed a month")
    names = sorted(n for n in _names(claim["text"])[0] if n.lower() not in _LETTERS.findall(text.lower()))
    if names:
        problems.append(f"dropped the names {names}")
    problems += [c["detail"] for c in distortions(text, [claim["text"]]) if c["class"] not in ("figure", "negation")]
    if problems:
        raise DerivativeError(f"wording refused for {claim['text'][:80]!r}: " + "; ".join(problems))
    return text


def units(item: dict, wording: list | None = None) -> list[dict]:
    """Every claim of the item, in order, with its citations: as approved, or in checked supplied wording."""
    _approved(item)
    if wording is None:
        return [dict(c) for c in item["claims"]]
    if not isinstance(wording, list) or len(wording) != len(item["claims"]):
        raise DerivativeError(f"wording needs one line for each of the {len(item['claims'])} claims")
    return [{"text": check_wording(c, w), "citations": c["citations"]} for c, w in zip(item["claims"], wording)]


def _reworded(item: dict, said: list[dict]) -> list[dict]:
    return [{"approved": c["text"], "wording": u["text"]} for c, u in zip(item["claims"], said) if c["text"] != u["text"]]


def _cited(unit: dict) -> str:
    return unit["text"] + " " + "".join(f"[{n}]" for n in unit["citations"])


def _result(kind: str, item: dict, **fields) -> dict:
    return {"format": kind, "item": item["digest"], "approval": item["approval"], "title": item["title"], **fields,
            **UNPUBLISHED}


# -- script (43:12) and thread (43:22) -------------------------------------------------------------------------------

SIZE, FPS, WORDS_PER_SECOND, MAX_SECONDS = (480, 270), 4, 2.5, 120


def _wrap(text: str) -> list[str]:
    """Lines that fit the renderer's frame, measured with the font it draws with; nothing runs off the edge."""
    from PIL import ImageFont
    font, width = ImageFont.load_default(), SIZE[0] - SIZE[0] // 10
    lines, line = [], ""
    for word in text.split():
        while font.getlength(word) > width:                 # a long URL breaks inside the word
            keep = next(n for n in range(len(word), 0, -1) if font.getlength(word[:n]) <= width)
            lines, line, word = lines + ([line] if line else []) + [word[:keep]], "", word[keep:]
        if line and font.getlength(line + " " + word) > width:
            lines, line = lines + [line], word
        else:
            line = (line + " " + word).strip()
    return lines + ([line] if line else [])


def script(item: dict, wording: list | None = None) -> dict:
    """One scene for each claim with its sources on screen, as the brief ``media_engine`` renders."""
    step = max(12, SIZE[1] // 14)
    room = (SIZE[1] - SIZE[1] // 8 - SIZE[1] // 10) // step - 2
    scenes, said = [], units(item, wording)
    for n, unit in enumerate(said, 1):
        shown = _wrap(_cited(unit)) + [part for c in unit["citations"] for part in _wrap(f"[{c}] {item['sources'][c]}")]
        if len(shown) > room:
            raise DerivativeError(f"claim {n} needs {len(shown)} lines and a frame holds {room}; supply shorter wording")
        scenes.append({"narration": _cited(unit), "lines": shown,
                       "seconds": max(3, round(len(unit["text"].split()) / WORDS_PER_SECOND))})
    seconds = sum(s["seconds"] for s in scenes)
    if seconds > MAX_SECONDS:
        raise DerivativeError(f"the script runs {seconds} seconds; the limit is {MAX_SECONDS}")
    title = item["title"]
    if len(_wrap("GREG · " + title)) > 1:
        raise DerivativeError("the title does not fit one line of the frame")
    return _result("video_script", item, seconds=seconds, limits=WORDING_LIMITS, reworded=_reworded(item, said),
                   brief={"title": title, "size": list(SIZE), "fps": FPS, "scenes": scenes})


def render_script(engine, item: dict, wording: list | None = None) -> dict:
    """The existing media engine renders the script. It is rebuilt here, so an edited script file cannot reach it."""
    return engine.produce("video", script(item, wording)["brief"])


def thread(item: dict, wording: list | None = None, *, limit: int = POST_LIMIT) -> dict:
    """Numbered short posts. A claim over the limit needs shorter wording; it is never cut."""
    if type(limit) is not int or not 80 <= limit <= 5000:
        raise DerivativeError("the post limit is a whole number from 80 to 5000")
    said = units(item, wording)
    bodies = [item["title"]] + [_cited(u) for u in said] + \
             [f"Source [{n}] {ref}" for n, ref in sorted(item["sources"].items())]
    posts = [f"{body} ({i}/{len(bodies)})" for i, body in enumerate(bodies, 1)]
    for i, post in enumerate(posts, 1):
        if len(post) > limit:
            raise DerivativeError(f"post {i} is {len(post)} characters; the limit is {limit}: supply shorter wording")
    return _result("thread", item, posts=posts, limits=WORDING_LIMITS, reworded=_reworded(item, said))


# -- owned page (43:23) ----------------------------------------------------------------------------------------------

def page(item: dict, site, *, path: str, base_url: str, description: str | None = None,
         wording: list | None = None) -> dict:
    """The item as a page of the local owned site, with search metadata. Whether any engine indexes it is external."""
    said = units(item, wording)
    if description is None:
        description = said[0]["text"]
    elif not any(_restates(claim, description) for claim in item["claims"]):
        raise DerivativeError("the description must restate one claim of the item with its hedges and figures")
    stored = site.publish_page(path, title=item["title"], description=description, base_url=base_url,
                               paragraphs=[_cited(u) for u in said],
                               sources=[f"[{n}] {ref}" for n, ref in sorted(item["sources"].items())],
                               reason="derived from an approved item",
                               evidence=[item["digest"], item["approval"]["receipt"]])
    return _result("page", item, page=stored, limits=WORDING_LIMITS, reworded=_reworded(item, said),
                   index_state="not observed: indexing and ranking are external")


def _restates(claim: dict, text: str) -> bool:
    try:
        check_wording(claim, text, cited=False)
        return True
    except DerivativeError:
        return False


# -- newsletter (43:15) ----------------------------------------------------------------------------------------------

_ADDRESS = re.compile(r"[A-Za-z0-9._%+'-]{1,64}@(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,24}")


def _list_key(name: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", name).split()).casefold()


def recipients(records: list, list_name: str, *, now: datetime) -> dict:
    """Addresses whose latest word on this list is consent. One bad record refuses the file: it may be the
    unsubscribe that was missed. An unsubscribe counts whatever its date and however the list's name is spelled (case,
    spaces); consent only up to now, for exactly this list, and only when it is later than every unsubscribe of that
    address."""
    if not isinstance(records, list) or len(records) > 100000:
        raise DerivativeError("subscriber records are a list")
    consent, stopped = {}, {}
    for n, r in enumerate(records, 1):
        if not isinstance(r, dict) or set(r) != {"list", "address", "event", "at", "source_ref"} or \
                r["event"] not in ("consent", "unsubscribe") or not isinstance(r["list"], str) or \
                not isinstance(r["address"], str) or not _ADDRESS.fullmatch(r["address"].strip()):
            raise DerivativeError(f"subscriber record {n} is malformed")
        at, address = _instant(r["at"], f"subscriber record {n} 'at'"), r["address"].strip().lower()
        if r["event"] == "unsubscribe":
            if _list_key(r["list"]) in (_list_key(list_name), "*"):
                stopped[address] = max(at, stopped.get(address, at))
        else:
            _clean(r["source_ref"], f"subscriber record {n} 'source_ref' (where consent was given)", 512)
            if r["list"] == list_name and at <= now:
                consent[address] = max(at, consent.get(address, at))
    send_to = sorted(a for a, at in consent.items() if a not in stopped or at > stopped[a])
    known = {r["address"].strip().lower() for r in records}
    return {"to": send_to, "excluded": {"unsubscribed": len(set(stopped) - set(send_to)),
                                        "no_consent_for_this_list": len(known - set(send_to) - set(stopped))}}


def newsletter(items: list[dict], records: list, *, list_name: str, sender: str, unsubscribe: str,
               now: datetime | None = None) -> dict:
    """One issue from approved items and its recipient list. It sends nothing."""
    if not 1 <= len(items) <= 12 or len({i["digest"] for i in items}) != len(items):
        raise DerivativeError("an issue has 1 to 12 different items")
    list_name, sender = _clean(list_name, "the list name", 128), _clean(sender, "the sender's name and address", 300)
    link = urlsplit(_clean(unsubscribe, "the unsubscribe address", 500))
    if not (link.scheme == "https" and link.hostname or link.scheme == "mailto" and _ADDRESS.fullmatch(link.path)):
        raise DerivativeError("every issue carries an https or mailto unsubscribe address")
    who = recipients(records, list_name, now=now or datetime.now(timezone.utc))
    parts = []
    for item in items:
        parts.append("\n".join([item["title"], "", *(_cited(u) for u in units(item)), "",
                                *(f"[{n}] {ref}" for n, ref in sorted(item["sources"].items()))]))
    body = "\n\n---\n\n".join(parts) + f"\n\n---\n\n{sender}\nYou receive this because you asked for {list_name}.\n" \
                                       f"Unsubscribe: {unsubscribe}\n"
    return {"format": "newsletter", "items": [i["digest"] for i in items], "approvals": [i["approval"] for i in items],
            "list": list_name, "subject": items[0]["title"], "body": body, "to": who["to"],
            "excluded": who["excluded"], **UNPUBLISHED}


# -- translation (43:18) -----------------------------------------------------------------------------------------------

# Per language: hedge classes, negations, months, small numbers 2..12, scales, thousands and decimal separators.
_HEDGE_CLASS = {"possible": {"may", "might", "could", "can", "possibly", "perhaps"}, "only": {"only"}, "some": {"some"},
                "likely": {"likely", "probably"},
                "suggests": {"suggests", "suggest", "suggested", "appears", "appear"}, "preliminary": {"preliminary"},
                "approximate": {"estimated", "approximately", "roughly", "about", "nearly", "almost"}}
LANGUAGES = {
    "es": {"only": "solo sólo solamente únicamente único única únicos únicas",
           "some": "algún alguno alguna algunos algunas", "possible": "puede pueden podría podrían quizá quizás posiblemente",
           "likely": "probable probables probablemente",
           "suggests": "sugiere sugieren sugirió parece parecen", "preliminary": "preliminar preliminares",
           "approximate": "aproximadamente alrededor cerca casi estimado estimada estimados estimadas",
           "negation": "no nunca sin ningún ninguna ninguno nadie nada tampoco",
           "months": "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre",
           "numbers": "dos tres cuatro cinco seis siete ocho nueve diez once doce", "percent": r"por ciento",
           "scales": {"billion": r"mil millones", "million": r"mill(?:ón|ones)", "trillion": r"bill(?:ón|ones)",
                      "thousand": r"mil"}, "group": ".\u00a0\u202f "},
    "pt": {"only": "só somente apenas unicamente único única únicos únicas",
           "some": "algum alguns alguma algumas", "possible": "pode podem poderia poderiam talvez possivelmente", "likely": "provável prováveis provavelmente",
           "suggests": "sugere sugerem sugeriu parece parecem", "preliminary": "preliminar preliminares",
           "approximate": "aproximadamente cerca quase estimado estimada estimados estimadas",
           "negation": "não nunca sem nenhum nenhuma ninguém nada nem",
           "months": "janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro",
           "numbers": "dois três quatro cinco seis sete oito nove dez onze doze", "percent": r"por cento",
           "scales": {"billion": r"bilh(?:ão|ões)|mil milhões", "million": r"milh(?:ão|ões)",
                      "trillion": r"trilh(?:ão|ões)", "thousand": r"mil"}, "group": ".\u00a0\u202f "},
    "fr": {"only": "seulement uniquement seul seule seuls seules", "some": "certain certains certaines quelques",
           "possible": "peut peuvent pourrait pourraient peut-être possiblement",
           "likely": "probable probables probablement",
           "suggests": "suggère suggèrent semble semblent", "preliminary": "préliminaire préliminaires",
           "approximate": "environ approximativement presque estimé estimée estimés estimées",
           "negation": "ne n sans ni", "months": "janvier février mars avril mai juin juillet août septembre octobre "
                                                  "novembre décembre",
           "numbers": "deux trois quatre cinq six sept huit neuf dix onze douze", "percent": r"pour cent",
           "scales": {"billion": r"milliards?", "million": r"millions?", "trillion": r"billions?", "thousand": r"mille"},
           "group": "\u00a0\u202f "},
    "de": {"only": "nur lediglich ausschließlich einzige einzigen einziger",
           "some": "einige einigen einiger manche manchen", "possible": "kann können könnte könnten möglicherweise vielleicht", "likely": "wahrscheinlich vermutlich",
           "suggests": "scheint scheinen nahelegt nahelegen nahe",
           "preliminary": "vorläufig vorläufige vorläufigen vorläufiger",
           "approximate": "etwa ungefähr rund fast circa geschätzt geschätzte geschätzten",
           "negation": "nicht nie niemals kein keine keinen keinem keiner ohne niemand nichts weder",
           "months": "Januar Februar März April Mai Juni Juli August September Oktober November Dezember",
           "numbers": "zwei drei vier fünf sechs sieben acht neun zehn elf zwölf", "percent": r"Prozent",
           "scales": {"billion": r"Milliarden?", "million": r"Millionen?", "trillion": r"Billionen?",
                      "thousand": r"tausend"},
           "group": ".\u00a0\u202f "},
}
TRANSLATION_LIMITS = ("a fixed-list check of citations, figures, scales, months, names, hedge classes and negations; units "
                      "and limiting words other than 'only' and 'some' (at least, fewer than, most) are not checked. It "
                      "does not show that the translation means the same, reads well or is complete. A person who reads "
                      "both languages must review it")


def _number_words(text: str, words: str) -> str:
    table = {w: str(i) for i, w in enumerate(words.split(), 2)}
    return _LETTERS.sub(lambda m: table.get(m[0].lower(), m[0]), text)


def _hedge_classes(text: str) -> dict:
    """Every English hedge by class. "about" and "nearly" hedge a figure; elsewhere "about" names a subject."""
    words = _words(re.sub(r"\b(?:about|nearly|almost)\b(?!\s+[$€£¥\d])", " ", _digits(text), flags=re.I))
    found = {name: sorted(w for w in words if w in members) for name, members in _HEDGE_CLASS.items()}
    return {name: hedges for name, hedges in found.items() if hedges}


def check_translation(claim: dict, translated: str, language: str, glossary: dict | None = None,
                      names: set | None = None) -> str:
    """The translated claim without its markers, or a refusal naming what did not survive. ``names`` limits the name
    check to these words (a title in title case capitalises everything)."""
    lang, source = LANGUAGES[language], claim["text"]
    text, marks = _split_marks(_clean(translated, "a translated claim", 3000))
    problems = []
    if text.casefold() == source.casefold():
        problems.append("it is the original, not a translation")
    if marks != sorted(claim["citations"]):
        problems.append(f"citations {marks} instead of {sorted(claim['citations'])}")
    new = re.findall(r"peut-être|[^\W\d_]+", text.lower())
    problems += [f"the hedge {words} did not survive" for name, words in _hedge_classes(source).items()
                 if sum(w in lang[name].split() for w in new) < len(words)]
    wanted, got = sum(w in NEGATORS for w in _words(source)), sum(w in lang["negation"].split() for w in new)
    if got < wanted or (got and not wanted):         # more is allowed: many languages negate twice
        problems.append("a negation was dropped or added")
    if _scales_in(source, _SCALES) != _scales_in(text, lang["scales"]):
        problems.append("a scale word (thousand, million, billion) changed")
    months = lang["months"].lower().split()
    if _months(source) != Counter(months.index(w) for w in new if w in months):
        problems.append("a month changed")
    amounts = (_amounts(_digits(source, keep_one=True)),
               _amounts(_number_words(text, lang["numbers"]), group=lang["group"], percent=lang["percent"]))
    if amounts[0] != amounts[1]:
        problems.append(f"figures {sorted(amounts[1].elements())} instead of {sorted(amounts[0].elements())}")
    lost, left = [], source
    for term, given in (glossary or {}).items():
        left, found = re.subn(rf"\b{re.escape(term)}\b", "_", left)
        if found and given not in text:
            lost.append(term)
    expected = _names(left)[0] if names is None else names & set(_LETTERS.findall(left))
    lost += sorted(n for n in expected if not re.search(rf"\b{re.escape(n)}\b", text))
    if lost:
        problems.append(f"names {lost} missing (put a translated name in the glossary)")
    if problems:
        raise DerivativeError(f"translation refused for {claim['text'][:80]!r}: " + "; ".join(problems))
    return text


def _glossary(value) -> dict:
    """Declared translations of names, shown to the reviewer. A name entry may not carry a figure or a hedge away."""
    if not isinstance(value, dict) or len(value) > 200:
        raise DerivativeError("the glossary maps a name to its translation")
    guarded = HEDGES | LIMITERS | NEGATORS | set(_SCALES) | {m.lower() for m in _MONTHS}
    for term, given in value.items():
        _clean(term, "a glossary name", 120), _clean(given, "a glossary translation", 120)
        if not term[0].isupper() or any(ch.isdigit() for ch in term + given) or \
                guarded & {w.lower() for w in _LETTERS.findall(term)}:
            raise DerivativeError(f"glossary entry {term!r} is not a name")
    return value


def translation(item: dict, supplied: dict) -> dict:
    """A second-language version: ``{language, translator, title, claims, glossary?}``, made by a person or a model."""
    _approved(item)
    if not isinstance(supplied, dict) or not {"language", "translator", "title", "claims"} <= set(supplied) or \
            set(supplied) - {"language", "translator", "title", "claims", "glossary"}:
        raise DerivativeError("a translation needs language, translator, title and claims (and may have a glossary)")
    language, claims = supplied["language"], supplied["claims"]
    if not isinstance(language, str) or language not in LANGUAGES:
        raise DerivativeError(f"no marker lists for that language; known: {', '.join(sorted(LANGUAGES))}")
    if not isinstance(claims, list) or len(claims) != len(item["claims"]):
        raise DerivativeError(f"a translation needs one line for each of the {len(item['claims'])} claims")
    glossary = _glossary(supplied.get("glossary", {}))
    found = [_names(c["text"]) for c in item["claims"]]
    title = check_translation({"text": item["title"], "citations": []}, supplied["title"], language, glossary,
                              set().union(*(names for names, _ in found)))
    done = [{"text": check_translation(c, t, language, glossary), "citations": c["citations"]}
            for c, t in zip(item["claims"], claims)]
    return _result("translation", item, language=language, translator=_clean(supplied["translator"], "translator", 200),
                   translated_title=title, claims=done, sources=item["sources"], glossary=glossary,
                   first_words_not_checked=sorted({w for _, w in found if w}), semantic_proof=False,
                   limits=TRANSLATION_LIMITS)


# -- recorded answers (43:24) -----------------------------------------------------------------------------------------

_URL = re.compile(r"https?://[^\s<>\"'\])}|`“”‘’—、。，；：！？」』》]+", re.I)     # ends where prose or markup goes on


def _place(url: str) -> tuple[str, str] | None:
    """(host, path) of a web address, or None. The host is the one a browser would open, whatever stands before an @."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname or \
            port not in (None, 80, 443):
        return None
    return parts.hostname.rstrip(".").lower(), unquote(parts.path).rstrip("/") or "/"


def citation_report(answers: list, owned: list[str], *, now: datetime | None = None,
                    since: datetime | None = None) -> dict:
    """How many recorded answers cite an owned page: counts, denominators and dates, by engine and by question.

    An answer record is ``{engine, question, asked_at, answer, citations}``. A record that cannot be read refuses the
    report, because leaving it out would move the denominator."""
    now = now or datetime.now(timezone.utc)
    pages = {_place(u) for u in owned if isinstance(u, str)}
    if not pages or None in pages or len(owned) > 10000:
        raise DerivativeError("name the owned pages as http(s) addresses")
    if not isinstance(answers, list) or not answers:
        raise DerivativeError("no recorded answers")
    seen, repeated, spelled = {}, 0, {}             # one engine or question, however its capitals are written
    for n, a in enumerate(answers, 1):
        if not isinstance(a, dict) or set(a) != {"engine", "question", "asked_at", "answer", "citations"} or \
                not isinstance(a["answer"], str) or not isinstance(a["citations"], list) or \
                not all(isinstance(c, str) for c in a["citations"]):
            raise DerivativeError(f"answer {n} needs engine, question, asked_at, answer and citations")
        engine = _clean(a["engine"], f"answer {n} engine", 120)
        question = _clean(a["question"], f"answer {n} question", 1000)
        at = _instant(a["asked_at"], f"answer {n} asked_at")
        if at > now:
            raise DerivativeError(f"answer {n} is dated in the future")
        key = (engine.casefold(), question.casefold(), at)
        if key in seen:
            if (seen[key]["answer"], seen[key]["citations"]) != (a["answer"], a["citations"]):
                raise DerivativeError(f"answer {n} contradicts another record of the same engine, question and time")
            repeated += 1
            continue
        links = {_place(u.rstrip(".,;:!?*~")) for u in a["citations"] + _URL.findall(a["answer"])}
        engine, question = spelled.setdefault(key[0], engine), spelled.setdefault((key[1],), question)
        seen[key] = {**a, "engine": engine, "question": question, "at": at, "cited": sorted(links & pages)}
    rows = [r for r in seen.values() if since is None or r["at"] >= since]
    older = len(seen) - len(rows)

    def tally(group: list) -> dict:
        cited = [r for r in group if r["cited"]]
        return {"answers": len(group), "citing_an_owned_page": len(cited),
                "rate": round(len(cited) / len(group), 4) if group else None,
                "first": min(r["at"] for r in group).isoformat() if group else None,
                "last": max(r["at"] for r in group).isoformat() if group else None}

    def by(field: str) -> dict:
        return {name: tally([r for r in rows if r[field] == name]) for name in sorted({r[field] for r in rows})}
    return {"total": tally(rows), "by_engine": by("engine"), "by_question": by("question"),
            "cited_pages": dict(sorted(Counter(f"{h}{p}" for r in rows for h, p in r["cited"]).items())),
            "repeated_records": repeated, "before_window": older, "owned_pages": len(pages),
            "limits": "counts over answers someone recorded and supplied; engines were not asked here, the sample is not "
                      "random, a citation is not a visit, and only the exact host and path of an owned page count"}


# -- command line ----------------------------------------------------------------------------------------------------

def add_parser(sub) -> None:
    top = sub.add_parser("content", help="derive a script, thread, page, newsletter issue or checked translation from an "
                                         "item the founder approved, or count citations in recorded answers; publishes "
                                         "and sends nothing")
    cs = top.add_subparsers(dest="content_cmd", required=True)
    for name in ("approved", "script", "thread", "page", "newsletter", "translation"):
        c = cs.add_parser(name)
        c.add_argument("--item", required=True, action="append", help="the approved text file")
        if name != "approved":
            c.add_argument("--out", help="write the result here (a new file, readable by you only)")
        if name in ("script", "thread", "page"):
            c.add_argument("--wording", help="JSON list: supplied wording, one line per claim, with its citations")
        if name == "script":
            c.add_argument("--render", help="also render the video into this directory; needs --canon")
            c.add_argument("--canon", help="JSON canon of the media engine")
        elif name == "page":
            c.add_argument("--site", required=True); c.add_argument("--path", required=True)
            c.add_argument("--base-url", required=True); c.add_argument("--description")
        elif name == "newsletter":
            c.add_argument("--subscribers", required=True, help="JSON list of consent and unsubscribe records")
            c.add_argument("--list", required=True, dest="list_name"); c.add_argument("--sender", required=True)
            c.add_argument("--unsubscribe", required=True)
        elif name == "translation":
            c.add_argument("--translation", required=True, help="JSON: language, translator, title, claims, glossary")
    g = cs.add_parser("citations", help="recorded answer-engine answers that cite an owned page")
    g.add_argument("--answers", required=True, action="append", help="JSON file: one record or a list")
    g.add_argument("--owned", action="append", default=[], help="an owned page's address")
    g.add_argument("--site", help="also count every page with a canonical address in this local site")
    g.add_argument("--since", help="ISO 8601: leave out older answers"); g.add_argument("--out")


def _derive(args, items: list[dict]) -> dict:
    wording = load_json(args.wording) if getattr(args, "wording", None) else None
    item = items[0]
    if args.content_cmd != "newsletter" and len(items) != 1:
        raise DerivativeError("one --item, except for a newsletter")
    if args.content_cmd == "approved":
        return _result("item", item, claims=item["claims"], sources=item["sources"])
    if args.content_cmd == "script":
        made = script(item, wording)
        if args.render:
            if not args.canon:
                raise DerivativeError("--render needs --canon, the canon the video is made under")
            from foundry.systems.media_engine import Engine
            engine = Engine(Path(args.render), key_seed=os.urandom(32), canon=load_json(args.canon),
                            clock=lambda: datetime.now(timezone.utc).isoformat())
            made["video"] = render_script(engine, item, wording)
        return made
    if args.content_cmd == "thread":
        return thread(item, wording)
    if args.content_cmd == "page":
        from foundry.systems.webserver import Site
        return page(item, Site(Path(args.site)), path=args.path, base_url=args.base_url, description=args.description,
                    wording=wording)
    if args.content_cmd == "translation":
        return translation(item, load_json(args.translation))
    return newsletter(items, load_json(args.subscribers), list_name=args.list_name, sender=args.sender,
                      unsubscribe=args.unsubscribe)


def main(args, journal) -> dict:
    """Run one ``greg content`` command against a read-only journal and return what to print."""
    out = getattr(args, "out", None)
    if out and os.path.lexists(out):
        raise DerivativeError(f"{out} exists; a result never replaces a file")
    if out and not os.path.isdir(os.path.dirname(out) or "."):       # before anything is stored or rendered
        raise DerivativeError(f"{out} is in no existing directory")
    if args.content_cmd == "citations":
        owned, answers = list(args.owned), []
        if args.site:
            from foundry.systems.webserver import Site
            owned += Site(Path(args.site)).canonical_urls()
        for path in args.answers:
            read = load_json(path)
            answers += read if isinstance(read, list) else [read]
        result = citation_report(answers, owned, since=_instant(args.since, "--since") if args.since else None)
    else:
        try:
            result = _derive(args, [load_item(journal, p) for p in args.item])
        except (RuntimeError, ValueError, OSError) as exc:           # the site's or the media engine's own refusal
            raise DerivativeError(str(exc)) from None
    if not out:
        return result
    with open(os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as handle:
        json.dump(result, handle, indent=1, ensure_ascii=False, allow_nan=False)
    return {"wrote": str(out), "format": result.get("format", "citations"),
            **({"recipients": len(result["to"]), "excluded": result["excluded"]} if "to" in result else {}), **UNPUBLISHED}
