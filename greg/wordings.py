"""Wording the founder taught GREG: "when I say it like this, I mean that".

GREG's fixed routes know a limited number of wordings. When GREG does not start what he asked, he says it another way, and may then sign that
mission with one more line in it: his first wording means the same (``provenance.wording``). From then on GREG reads the first wording as the
second, with other files, numbers, repositories or text in it.

* Nothing here is guessed, scored or read by a model. A sentence is recognized only when every word is the one he taught, in the same order. What
  may differ is what both of his sentences said: a path, a checksum, a quoted phrase, a number, a repository, or the text he dictated.
* It grants nothing. The sentence it leads to goes through GREG's own routes and their gate like any other, he is shown what was read, and he
  signs that mission as he signs every mission.
* It answers no doubt. Where the gate stops because words of his would be left out, he is still asked, with his own earlier answer ready to send.
* A sentence with a word that can turn a request round ("stop", "not", "later", "already", "anything") is never learned as one without it
  (``teachable``): a slip of his must not make "stop the brief" start one. The rule is applied when he teaches and again whenever a wording is
  read, so a signed mission file from elsewhere cannot get round it.
* The wordings are his signed missions in the ledger; there is no second store. The latest one wins, and a signed critique ends one (``ended``).
"""
from __future__ import annotations

import re

from greg import wordgate

MOST = 400                                              # characters, as in the mission contract; a longer sentence is not a habit
ENDS = "Stop reading these words this way: "            # how the critique begins that ends a wording and says nothing against the mission
_CHECK = re.compile(r"(?:is|confirm|verify)\b", re.I)          # it only looks at a file: a "?" more or less says nothing
_NOTE = re.compile(r"make a note\b", re.I)
_CHANGE = re.compile(r"[^:\"]{3,80}:\s+([^\s\"][^\"]*?)[ .!]*")          # "Change shop code: TEXT"
_DIGEST = re.compile(r"\b[0-9a-fA-F]{64}\b")
_NUMBER = re.compile(r"(?<![\w.,/$-])\d[\d,]*(?:\.\d+)?(?![\w/-]|[.,]\d)")
_FORMS = {"quoted": r"\"[^\"]{1,300}\"", "text": r"[^\"]{1,300}?", "file": r"~?/[^\s'\",;?!()]*[^\s'\",;?!().:]", "digest": r"[0-9a-fA-F]{64}", "number": r"\d[\d,]*(?:\.\d+)?"}


def _plain(text) -> str:
    return re.sub("[\u2018\u2019]", "'", re.sub("[\u201c\u201d]", '"', " ".join(str(text).split())))


def _said(text, means: str) -> str:
    return _plain(text).rstrip(" .!?" if _CHECK.match(means) else " .!")


def _same(a: str, b: str) -> bool:
    a, b = (re.sub(r"(?<=\d),(?=\d{3})", "", x.lower()).rstrip(" .!?") for x in (a, b))
    return a == b


def _turned(own: str) -> set:
    """The ways in which a sentence's own words may turn a request round, take it back, put it off or hand it on (greg/wordgate.py)."""
    pieces = [own[a:b] for a, b in wordgate._pieces(own)]
    return {name for name in ("AGAINST", "REFUSED", "ANOTHER_TIME") if getattr(wordgate, name).search(own)} | {
        name for name, form, some in (("NOT_YET", wordgate.NOT_YET.match, pieces), ("CALLED_BACK", wordgate.CALLED_BACK.fullmatch, pieces),
                                      ("HANDED_OFF", wordgate.HANDED_OFF.fullmatch, pieces[1:])) if any(map(form, some))}


def _split(text: str, values) -> list:
    """The sentence as its own words (strings) and, between them, the places where one of ``values`` stands (its number)."""
    parts = [text]
    for i, (kind, value) in enumerate(values):
        value = f"{re.escape(value)}|{int(value):,}" if kind == "number" and value.isdigit() else re.escape(value)
        form = re.compile(rf"(?<![\w/~-])(?:{value})(?![\w/-])", 0 if kind in ("file", "digest") else re.I)
        parts = [x for p in parts for x in ([p] if isinstance(p, int) else [y for own in form.split(p) for y in (i, own)][1:])]
    return parts


def _values(said: str, means: str, names) -> list[tuple[str, str]]:
    """What both sentences say and another request may say otherwise; the text he dictates first, then the longest first."""
    quoted = [m[0] for m in re.finditer(_FORMS["quoted"], means)]
    found = [("quoted", q) for q in quoted] + [("text", q[1:-1]) for q in quoted] + [("text", m[1]) for m in [_CHANGE.fullmatch(means)] if m]
    found += [("file", m[0].rstrip(".:")) for m in wordgate.A_PATH.finditer(means)] + [("digest", m[0]) for m in _DIGEST.finditer(means)]
    found += [("repository", n) for n in names if len(_split(means, [("repository", n)])) > 1] + [("number", m[0]) for m in _NUMBER.finditer(means)]
    both = [v for v in dict.fromkeys(found) if len(_split(said, [v])) > 1]
    if set(_DIGEST.findall(means)) - {v for _, v in both}:
        return []                                       # "is it the one the vendor lists?": that checksum is of that file, so only the very same request means it again
    return sorted(both, key=lambda v: (list(_FORMS).index(v[0]) if v[0] in ("quoted", "text") else 2, -len(v[1])))


def _may_stand(kind: str, value: str, means: str) -> bool:
    """Whether words he did not put in quotes are the text, now that GREG's own routes will see them as text: a note is one thing to write down, a
    phrase to look for is one piece. (A change to code is read by the gate itself, whole.)"""
    if kind != "text" or _CHANGE.fullmatch(means):
        return True
    from greg import plainwords
    return not plainwords.NOT_ONE_NOTE.search(value) if _NOTE.match(means) else len(wordgate._pieces(value)) == 1


def _read(said: str, means: str, text: str, names) -> str | None:
    """The plain sentence for ``text`` when it is ``said`` with other values in it, or None."""
    means = _plain(means)
    said, text = _said(said, means), _said(text, means)
    values = _values(said, means, names)
    spoken, forms, form, seen = _split(said, values), {**_FORMS, "repository": "|".join(sorted(map(re.escape, names), key=len, reverse=True))}, "", set()
    if values and not {w.lower() for p in spoken if isinstance(p, str) for w in re.findall(r"[^\W\d_]{2,}", p)} - set(wordgate.COMMON):
        return None                                     # "the ~/a.txt": nothing in it tells it from other requests
    for part in spoken:
        form += r"\s+".join(map(re.escape, re.split(r"\s+", part))) if isinstance(part, str) else f"(?P=v{part})" if part in seen else f"(?P<v{part}>{forms[values[part][0]]})"
        seen.add(part)
    readings, exact = set(), {n.lower(): n for n in names}
    for longest in ("?", ""):                           # text that could end in two places is not read at all
        if (m := re.fullmatch(form.replace("{1,300}?", "{1,300}" + longest), text, re.I)) is None:
            return None
        new = [m[f"v{i}"].strip() if i in seen else old for i, (_, old) in enumerate(values)]
        if not all(_may_stand(kind, value, means) for (kind, _), value in zip(values, new)):
            return None
        new = [v.replace(",", "") if kind == "number" else exact.get(v.lower(), v) if kind == "repository" else v for (kind, _), v in zip(values, new)]
        readings.add("".join(p if isinstance(p, str) else new[p] for p in _split(means, values)))
    return readings.pop() if len(readings) == 1 else None


def teachable(said: str, means: str, names=()) -> bool:
    """Whether his first wording may be remembered as meaning the second."""
    means = _plain(means)
    said = _said(said, means)
    if not said or max(len(said), len(means)) > MOST or _same(said, means):
        return False
    values = _values(said, means, names)
    own = [re.sub(_FORMS["quoted"], " ", " ".join(p if isinstance(p, str) else "it" for p in _split(x, values))) for x in (said, means)]
    return not _turned(own[0]) - _turned(own[1]) and _same(_read(said, means, said, names) or "", means)          # and it leads back to the very sentence he meant


def recalled(text: str, wordings, names=()) -> tuple[str, dict] | None:
    """The plain sentence his own wording gives for these words, and that wording; the latest he taught wins."""
    for wording in reversed(list(wordings)):
        if teachable(wording["said"], wording["means"], names) and (plain := _read(wording["said"], wording["means"], text, names)):
            return plain, wording
    return None


def ended(critique: dict) -> bool:
    """Whether a signed critique of the mission that taught a wording ends that wording. A rejection also counts against the mission; the note the
    console signs does not, so a procedure GREG learned from that mission stands."""
    return critique.get("verdict") == "reject" or str(critique.get("text", "")).startswith(ENDS)


def taught(journal) -> list[dict]:
    """The wordings he signed, in the order he taught them, less those he ended."""
    over = {e.payload["target_event_id"] for e in journal.replay("critique.recorded") if ended(e.payload)}
    out = []
    for event in journal.replay("mission.registered"):
        wording = (event.payload["spec"].get("provenance") or {}).get("wording")
        if isinstance(wording, dict) and isinstance(wording.get("said"), str) and isinstance(wording.get("means"), str) and event.event_id not in over:
            out.append({"said": wording["said"], "means": wording["means"], "event_id": event.event_id, "mission_id": event.payload["mission_id"], "on": str(event.occurred_at)[:10]})
    return out
