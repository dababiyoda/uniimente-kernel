"""The founder's five answers of 2026-12-23 are recorded with their limits, and none of them grants a runtime act."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INTENT = ROOT / "docs/intent"
SLUGS = ("NO-BLIND-REPEAT", "REPEAT-APPROVAL-LIMITS", "BLOCKED-IS-NOT-VERIFIED", "SUMMARIES-ONLY",
         "INTEGRATOR-CHOOSES-OWNERS")
REQUIRED = ("intent_id", "statement", "source_refs", "owner", "state", "binding_scope", "constitutional_constraints",
            "success_evidence", "failure_evidence", "dependencies", "conflicts", "next_review_trigger", "supersedes",
            "superseded_by", "implementation_refs")


def record(slug: str) -> dict:
    return json.loads((INTENT / f"INTENT-20261223-{slug}.json").read_text(encoding="utf-8"))


def test_each_answer_has_every_ledger_field_and_keeps_its_question():
    ledger = (ROOT / "docs/FOUNDER_INTENT_LEDGER.md").read_text(encoding="utf-8")
    for slug in SLUGS:
        r = record(slug)
        assert not [f for f in REQUIRED if f not in r], slug
        assert r["intent_id"] == f"INTENT-20261223-{slug}" and r["state"] == "active"
        assert r["exact_source_excerpt"] == "Yes to all" and "Recommended:" in r["source_refs"][2]
        assert "authorizes no runtime act" in r["constitutional_constraints"][0]
        assert not [ref for ref in r["implementation_refs"] if not (ROOT / ref).is_file()], slug
        assert f"intent/{r['intent_id']}.json" in ledger


def test_a_repeat_approval_keeps_every_limit_the_founder_agreed_to():
    limits = record("REPEAT-APPROVAL-LIMITS")["executable_interpretation"]
    assert all(limit in limits["ends"] for limit in ("7 days", "20 runs", "one failure"))
    assert limits["never"] == ["money", "publishing", "messages", "credentials", "anything irreversible"]
    assert "goes back to the founder" in limits["before_it_takes_effect"]


def test_the_two_december_directives_stay_summaries():
    for name in ("OPUS-MAXIMUS-ABSOLUTUM-2026-12-15", "OPUS-MAXIMUS-SUPREME-2026-12-23"):
        text = (INTENT / f"sources/{name}-source.md").read_text(encoding="utf-8")
        assert "## A. The directive" not in text and "INTENT-20261223-SUMMARIES-ONLY" in text
