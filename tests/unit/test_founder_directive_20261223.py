"""The founder's directive of 2026-12-23 is recorded faithfully, and it moves priority and sequence only.

Its record and ledger entry may quote only words the message contains. Until the founder says whether the full text may
be published, the source file keeps its digest, headings and excerpts; a full text added later must match that digest.
"""
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "docs/intent/sources/OPUS-MAXIMUS-SUPREME-2026-12-23-source.md"
RECORD = ROOT / "docs/intent/INTENT-20261223-OPUS-MAXIMUS-SUPREME.json"
LEDGER = ROOT / "docs/FOUNDER_INTENT_LEDGER.md"
REQUIRED = ["intent_id", "statement", "source_refs", "owner", "state", "binding_scope", "constitutional_constraints",
            "success_evidence", "failure_evidence", "dependencies", "conflicts", "next_review_trigger", "supersedes",
            "superseded_by", "implementation_refs"]
ROMAN = ("I II III IV V VI VII VIII IX X XI XII XIII XIV XV XVI XVII XVIII XIX XX XXI XXII XXIII XXIV XXV XXVI XXVII "
         "XXVIII XXIX XXX XXXI").split()


def listed(heading: str, pattern: str) -> list[str]:
    [body] = re.findall(rf"^## {re.escape(heading)}\n\n(.*?)(?=\n## |\Z)", SOURCE.read_text(encoding="utf-8"),
                        flags=re.S | re.M)
    return re.findall(pattern, body, flags=re.M)


def excerpts() -> list[str]:
    return listed("Excerpts the record and ledger rely on, word for word", r'^- "(.+)"$')


def headings() -> list[str]:
    return listed("Headings, in the order the message gives them", r"^- (.+)$")


def test_every_section_is_listed_in_order():
    assert [h.split(".", 1)[0] for h in headings()] == ROMAN


def test_the_source_is_either_whole_and_matching_or_says_why_it_is_withheld():
    text = SOURCE.read_text(encoding="utf-8")
    [(size, digest)] = re.findall(r"^\| A \| [^|]+ \| +(\d+) \| `([0-9a-f]{64})` \|$", text, flags=re.M)
    whole = re.findall(r"^## A\. The directive\n\n````text\n(.*?)\n````$", text, flags=re.S | re.M)
    if not whole:
        assert "## Why the full text is not in this file yet" in text and "#361" in text
        return
    assert (len(whole[0]), hashlib.sha256(whole[0].encode("utf-8")).hexdigest()) == (int(size), digest)
    assert not [line for line in headings() if f"\n{line}\n" not in whole[0]]
    assert not [sentence for sentence in excerpts() if sentence not in whole[0]]


def test_the_record_has_every_ledger_field_and_quotes_only_the_message():
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    assert not [f for f in REQUIRED if f not in record]
    assert record["intent_id"] == RECORD.stem and record["state"] == "active" and record["authority_delta"] == "none"
    assert record["statement"] in excerpts() and record["exact_source_excerpt"] in excerpts()
    assert not [ref for ref in [*record["source_refs"], *record["implementation_refs"]] if not (ROOT / ref).is_file()]


def test_the_ledger_entry_quotes_only_the_message():
    [entry] = re.findall(r"^## Finish and connect the whole institution, and prove it in one mission — 2026-12-23\n"
                         r"(.*?)(?=^## )", LEDGER.read_text(encoding="utf-8"), flags=re.S | re.M)
    assert f"`{RECORD.stem}`" in entry
    quotes = [q for q in re.findall(r'"([^"]{12,})"', entry) if not q.startswith("OPUS MAXIMUS, Supreme")]
    assert len(quotes) >= 5
    for quoted in quotes:
        assert any(quoted in e for e in excerpts()), f"the ledger quotes words the message does not contain: {quoted}"


def test_the_directive_grants_nothing_and_keeps_the_failed_trial():
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    assert any("no runtime act" in c for c in record["constitutional_constraints"])
    assert any("developmental period" in c for c in record["constitutional_constraints"])
    assert "Trial 3, round 1 at 0/1" in record["executable_interpretation"]
    assert "VEPMC at 0" in record["executable_interpretation"]
