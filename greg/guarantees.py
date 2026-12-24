"""A mission's constraints and unacceptable outcomes, checked against its own signed light cone (section 19).

Before this, ``constraints`` and ``unacceptable_outcomes`` were stored as text and nothing read them. ``classify``
reads each entry for the effects the cone can express (spending, paying a counterparty, contacting or
publishing, network access, writing, merging or pushing) and says what the signed cone makes of it:

- ``ENFORCED``: the cone already forbids it (an unacceptable "spending" with a budget of 0; "paid" or "purchase"
  under a ceiling below financial, since a budget below that ceiling covers metered compute and worker spend, not
  payments to anyone; "contacting anyone" under a ceiling below external_contact). The Gate's existing scope check is what enforces it.
- ``CONTRADICTED``: the cone permits exactly what the words forbid ("spending" with a budget above 0; "network
  fetches" with a capability whose manifest reaches the network). ``validate_mission`` refuses such a mission, so
  the founder corrects the words or the cone before it runs. Only a total ban can be contradicted this way, or a
  stated spending limit below the budget. "Never contact anyone without my approval" is a condition and "never
  publish the draft" is narrower than the cone: neither is refused because the cone admits the effect.
- ``ADVISORY``: the words name nothing the cone can express, or name it too narrowly or too vaguely to check.
  They stay a declared intention, said so, never presented as a guarantee.

It reads words with a fixed phrase list, so it can call a checkable entry ADVISORY; it never calls an unchecked
entry ENFORCED. It grants nothing and changes no scope.
"""
from __future__ import annotations

from fnmatch import fnmatch
import re

from greg.lightcone import LightCone

CATEGORIES = {
    "spend": r"spend\w*|spent|money|charg(?:e|es|ing)",
    "pay": r"pay\w*|paid|purchas\w*|buy|buying",
    "contact": r"contact\w*|publish\w*|sent|send\w*|email\w*|outreach|post(?:s|ed|ing)?",
    "network": r"network\w*|internet|fetch\w*|download\w*|https?",
    "write": r"writ\w+|written|modif\w+|delet\w+|overwrit\w+",
    "merge": r"merg\w+|push\w*|commit\w*|deploy\w*",
}
_WORDS = {c: re.compile(rf"\b(?:{p})\b", re.IGNORECASE) for c, p in CATEGORIES.items()}
_HEAD = {c: re.compile(rf"^(?:any |all |unapproved |unsigned )?(?:{p})\b", re.IGNORECASE)
         for c, p in CATEGORIES.items()}
_NEGATED = re.compile(r"^(?:nothing (?:is|gets|will be)|no|never|do not|don't|without|not)\b", re.IGNORECASE)
# What a total ban may say besides its negation and its effects. Any other word narrows it (whom, what, unless).
_FILLER = re.compile(r"\b(?:nothing|no|never|do|don't|without|not|any|all|ever|at|or|and|nor|is|are|be|gets|will|been|"
                     r"the|a|an|one|anyone|anybody|anything|someone|people|outside|external|calls?|requests?|access|"
                     r"connections?|money|funds?|kind|of|whatsoever)\b|[^\w\s]", re.IGNORECASE)
# A stated limit on spending: "more than $20", "over 1,500 dollars", "over the budget".
_LIMIT = re.compile(r"\b(?:more than|greater than|in excess of|over|above|beyond|past|exceed\w*)\s+"
                    r"(?:(?:(?:the|my|its|this|signed|approved|total|agreed)\s+)*(?P<own>budget|cap|limit)|"
                    r"(?:a total of\s+)?(?:(?P<dollar>\$|usd\s*)(?P<a>\d[\d,]*(?:\.\d+)?)|"
                    r"(?P<b>\d[\d,]*(?:\.\d+)?)\s*(?:usd|dollars?)))"
                    r"(?P<rest>.*)$", re.IGNORECASE)
# "never forget to send it": what follows the negation is wanted, not forbidden.
_WANTED = re.compile(r"^\W*(?:nothing (?:is|gets|will be)|no|never|do not|don't|not)\s+"
                     r"(?:skip|forget|fail|stop|delay|omit|neglect|finish|close)\w*\b", re.IGNORECASE)
_RANK = ("read_only", "internal_write", "external_contact", "financial", "irreversible")


def _manifests(cone: LightCone) -> tuple[list, list[str]]:
    """(builtin manifests the cone's capability patterns name, patterns that name no builtin)."""
    from greg.capabilities import BUILTINS
    found, unknown = [], []
    for pattern in sorted(cone.capabilities):
        hits = [entry[0] for cid, entry in BUILTINS.items() if fnmatch(cid, pattern)]
        found += hits
        if not hits:
            unknown.append(pattern)
    return found, unknown


def _total(text: str) -> bool:
    """Whether the words forbid their effects outright: nothing is left once the effects and plain fillers go."""
    for words in _WORDS.values():
        text = words.sub(" ", text)
    return not _FILLER.sub(" ", text).strip()


def _spend_limit(text: str, cone: LightCone) -> tuple[str, str] | None:
    """What the signed budget makes of a stated spending limit, or None when the words state none."""
    found = _LIMIT.search(text)
    if found is None:
        return None
    qualified = bool(re.search(r"\w", found["rest"]))        # "on adverts", "a week": not a limit on the whole mission
    if found["own"]:
        return (("ADVISORY", "names a limit on part of the spending; budget_usd bounds only the whole") if qualified
                else ("ENFORCED", f"budget_usd is {cone.budget_usd:g}, the limit the words name"))
    stated = float((found["a"] or found["b"]).replace(",", ""))
    if cone.budget_usd <= stated:                          # the whole budget fits, so any part of it does
        return "ENFORCED", f"budget_usd is {cone.budget_usd:g}, within the stated {stated:g}"
    if qualified:
        return "ADVISORY", f"budget_usd is {cone.budget_usd:g}; the words limit only part of it to {stated:g}"
    return "CONTRADICTED", f"budget_usd is {cone.budget_usd:g}, above the stated {stated:g}"


def _judge(category: str, cone: LightCone, text: str) -> tuple[str, str]:
    status, basis = _verdict(category, cone)
    if status != "CONTRADICTED":                           # the cone forbids the whole effect, or cannot say
        return status, basis
    if category == "spend" and (limited := _spend_limit(text, cone)) is not None:
        return limited
    if not _total(text):
        return "ADVISORY", f"{basis}; the words set a condition or a narrower limit, not a total ban"
    return status, basis


def _verdict(category: str, cone: LightCone) -> tuple[str, str]:
    rank = _RANK.index(cone.max_consequence_class)
    if category == "spend":
        return (("ENFORCED", "budget_usd is 0") if cone.budget_usd == 0 else
                ("CONTRADICTED", f"budget_usd is {cone.budget_usd:g}"))
    if category == "pay":   # a light cone never reaches financial: each payment is its own founder decision
        return (("ENFORCED", f"max_consequence_class {cone.max_consequence_class} is below financial; payments "
                             "are never delegated to a light cone") if rank < _RANK.index("financial") else
                ("CONTRADICTED", f"max_consequence_class {cone.max_consequence_class} admits payments"))
    if category == "contact":
        return (("ENFORCED", f"max_consequence_class {cone.max_consequence_class} is below external_contact")
                if rank < _RANK.index("external_contact") else
                ("CONTRADICTED", f"max_consequence_class {cone.max_consequence_class} admits external contact"))
    if category == "network":
        manifests, unknown = _manifests(cone)
        reaching = sorted({m.capability_id for m in manifests if m.network != "none"})
        if reaching:
            return "CONTRADICTED", f"capabilities {', '.join(reaching)} reach the network"
        if unknown:
            return "ADVISORY", f"capabilities {', '.join(unknown)} are not built in, so their network is unknown here"
        return "ENFORCED", "no capability in the cone reaches the network"
    # write and merge: a read-only ceiling forbids both; a wider one may name targets the words exclude, which the
    # cone's patterns cannot be matched against reliably, so the entry stays a stated intention.
    if rank == 0:
        return "ENFORCED", "max_consequence_class is read_only"
    return "ADVISORY", f"max_consequence_class {cone.max_consequence_class} admits writes; the words name a narrower limit"


def _categories(text: str, *, forbids: bool) -> list[str]:
    text = " ".join(str(text).split())
    if forbids:                                   # an unacceptable outcome names the effect it rules out
        return [c for c, head in _HEAD.items() if head.search(text)]
    if _WANTED.search(text):
        return []
    if _NEGATED.search(text):                     # a constraint only rules something out when it says so
        return [c for c, words in _WORDS.items() if words.search(text)]
    return []


def classify(spec: dict) -> list[dict]:
    """One record per constraint and unacceptable outcome: ``{field, text, status, categories, basis}``."""
    cone = LightCone.from_dict(spec["light_cone"])
    records = []
    for field, forbids in (("constraints", False), ("unacceptable_outcomes", True)):
        for text in spec.get(field) or []:
            categories = _categories(text, forbids=forbids)
            verdicts = [(c, *_judge(c, cone, " ".join(str(text).split()))) for c in categories]
            if not verdicts:
                status, basis = "ADVISORY", "names no effect the signed light cone can express"
            elif any(v == "CONTRADICTED" for _, v, _ in verdicts):
                status = "CONTRADICTED"
                basis = "; ".join(f"{c}: {why}" for c, v, why in verdicts if v == "CONTRADICTED")
            elif all(v == "ENFORCED" for _, v, _ in verdicts):
                status, basis = "ENFORCED", "; ".join(f"{c}: {why}" for c, _, why in verdicts)
            else:
                status = "ADVISORY"
                basis = "; ".join(f"{c}: {why}" for c, v, why in verdicts if v != "ENFORCED")
            records.append({"field": field, "text": text, "status": status, "categories": categories,
                            "basis": basis})
    return records


def contradictions(spec: dict) -> list[dict]:
    return [r for r in classify(spec) if r["status"] == "CONTRADICTED"]
