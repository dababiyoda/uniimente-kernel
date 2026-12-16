"""A mission's constraints and unacceptable outcomes, checked against its own signed light cone (section 19).

Before this, ``constraints`` and ``unacceptable_outcomes`` were stored as text and nothing read them. ``classify``
reads each entry for the effects the cone can express (spending, paying a counterparty, contacting or
publishing, network access, writing, merging or pushing) and says what the signed cone makes of it:

- ``ENFORCED``: the cone already forbids it (an unacceptable "spending" with a budget of 0; "paid" or "purchase"
  under a ceiling below financial, since a budget below that ceiling covers metered compute and worker spend, not
  payments to anyone; "contacting anyone" under a ceiling below external_contact). The Gate's existing scope check is what enforces it.
- ``CONTRADICTED``: the cone permits exactly what the words forbid ("spending" with a budget above 0; "network
  fetches" with a capability whose manifest reaches the network). ``validate_mission`` refuses such a mission, so
  the founder corrects the words or the cone before it runs.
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
            verdicts = [(c, *_verdict(c, cone)) for c in categories]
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
