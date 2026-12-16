"""Zero silent omissions of preserved founder sources (directive scoreboard measure 2).

Every entry in docs/intent/sources must be named by an intent record or the Founder Intent Ledger,
or listed in docs/intent/SOURCE-COVERAGE.json with the record that carries its intent. A new source
nobody cites fails here instead of sitting unread.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INTENT = ROOT / "docs" / "intent"
COVERAGE = json.loads((INTENT / "SOURCE-COVERAGE.json").read_text())


def _citations() -> str:
    texts = [p.read_text(errors="ignore") for p in list(INTENT.glob("*.json")) + list(INTENT.glob("*.md"))
             if p.name != "SOURCE-COVERAGE.json"]
    texts.append((ROOT / "docs" / "FOUNDER_INTENT_LEDGER.md").read_text())
    return "\n".join(texts)


def test_every_preserved_founder_source_is_cited_or_accounted_for():
    cited, listed = _citations(), COVERAGE["covered_elsewhere"]
    orphans = sorted(p.name for p in (INTENT / "sources").iterdir() if p.name not in cited and p.name not in listed)
    assert not orphans, "founder sources no intent record names (cite them or account for them): " + ", ".join(orphans)


def test_coverage_entries_are_live_and_not_redundant():
    cited = _citations()
    for name, entry in COVERAGE["covered_elsewhere"].items():
        assert (INTENT / "sources" / name).exists(), f"{name}: listed but gone; remove the entry"
        assert name not in cited, f"{name}: now cited by an intent record; remove the entry"
        assert entry["carried_by"].strip() and entry["evidence"].strip()


def test_unpreserved_founder_sources_stay_visible():
    for entry in COVERAGE["not_preserved"]:
        assert all(entry[k].strip() for k in ("source", "received", "why", "decision"))
