"""The founder's directive of 2026-12-15 is recorded faithfully, and it moves priority, sequence and two contracts only.

The directive answers three questions: a bounded retry, a lease-bounded worker deadline, and organ-side recording.
Its record may quote only words the message contains. Until the founder says where the full text may live, the source
file keeps its digest, headings and excerpts. When the full text is added, it must match that digest.
"""
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "docs/intent/sources/OPUS-MAXIMUS-ABSOLUTUM-2026-12-15-source.md"
RECORD = ROOT / "docs/intent/INTENT-20261215-OPUS-MAXIMUS-ABSOLUTUM.json"
LEDGER = ROOT / "docs/FOUNDER_INTENT_LEDGER.md"
REQUIRED = ["intent_id", "statement", "source_refs", "owner", "state", "binding_scope", "constitutional_constraints",
            "success_evidence", "failure_evidence", "dependencies", "conflicts", "next_review_trigger", "supersedes",
            "superseded_by", "implementation_refs"]
TITLE = "OPUS MAXIMUS ABSOLUTUM: Full-Machine Acceptance, Operational Resilience, and Institutional Completion"


def text() -> str:
    return SOURCE.read_text(encoding="utf-8")


def section(name: str) -> str:
    [body] = re.findall(rf"^## {re.escape(name)}\n\n(.*?)(?=\n## |\Z)", text(), flags=re.S | re.M)
    return body


def excerpts() -> list[str]:
    return re.findall(r'^- "(.+)"$', section("Excerpts the record and ledger rely on, word for word"), flags=re.M)


def headings() -> list[str]:
    return re.findall(r"^- (.+)$", section("Headings, in the order the message gives them"), flags=re.M)


def recorded_size_and_digest() -> tuple[int, str]:
    [(size, digest)] = re.findall(r"^\| A \| [^|]+ \| +(\d+) \| `([0-9a-f]{64})` \|$", text(), flags=re.M)
    return int(size), digest


def full_text() -> str | None:
    found = re.findall(r"^## A\. The directive\n\n````text\n(.*?)\n````$", text(), flags=re.S | re.M)
    return found[0] if found else None


def test_the_source_is_either_whole_and_matching_or_says_why_it_is_withheld():
    size, digest = recorded_size_and_digest()
    body = full_text()
    if body is None:
        why = section("Why the full text is not in this file yet")
        assert "REALITY-REPORT-2026-12-12" in why and "#361" in why
        return
    assert (len(body), hashlib.sha256(body.encode("utf-8")).hexdigest()) == (size, digest)
    assert body.split("\n", 1)[0] == TITLE
    for line in headings():
        assert f"\n{line}\n" in body, line
    for sentence in excerpts():
        assert sentence in body, sentence


def test_the_headings_cover_every_section_and_all_three_decisions():
    lines = headings()
    numerals = [h.split(".", 1)[0] for h in lines if not h.startswith("Decision ")]
    roman = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII", "XIII", "XIV", "XV", "XVI",
             "XVII", "XVIII", "XIX", "XX", "XXI", "XXII"]
    assert numerals == roman
    assert [h.split(":", 1)[0] for h in lines if h.startswith("Decision ")] == ["Decision 1", "Decision 2",
                                                                               "Decision 3"]


def test_the_record_has_every_ledger_field_and_quotes_only_the_message():
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    assert not [f for f in REQUIRED if f not in record]
    assert record["intent_id"] == RECORD.stem
    assert record["state"] == "active" and record["authority_delta"] == "none"
    words = excerpts()
    assert record["statement"] in words and record["exact_source_excerpt"] in words
    for decision in record["decisions"]:
        assert decision["state"] == "active_requirement"
        assert decision["heading"] in headings()
        for quoted in decision["quoted"]:
            assert any(quoted in e for e in words), quoted
    assert [d["id"] for d in record["decisions"]] == ["D1", "D2", "D3"]
    for ref in record["source_refs"]:
        assert (ROOT / ref).is_file(), ref


def test_the_ledger_entry_quotes_only_the_message():
    ledger = LEDGER.read_text(encoding="utf-8")
    [entry] = re.findall(r"^## Full-machine acceptance, operational resilience and institutional completion — "
                         r"2026-12-15\n(.*?)(?=^## )", ledger, flags=re.S | re.M)
    assert "`INTENT-20261215-OPUS-MAXIMUS-ABSOLUTUM`" in entry
    quotes = re.findall(r'"([^"]{12,})"', entry)
    assert len(quotes) >= 5
    words = excerpts() + [TITLE]
    for quoted in quotes:
        assert any(quoted in w for w in words), f"the ledger quotes words the message does not contain: {quoted}"


def test_the_conflicts_named_by_the_decisions_are_recorded():
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    conflicts = " ".join(record["conflicts"])
    for marker in ("#417", "#423", "23 OPEN gaps", "#361", "#437"):
        assert marker in conflicts, marker


def test_the_directive_moves_no_acceptance_measure_and_grants_nothing():
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    constraints = record["constitutional_constraints"]
    assert any("VEPMC" in c and "rehearsal" in c for c in constraints)
    assert any("never signs it by default" in c for c in constraints)
    assert any("cannot renew its own" in c for c in constraints)
    assert any("only narrow" in c for c in constraints)
