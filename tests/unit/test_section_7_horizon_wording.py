"""Section 7's capability list stays on the path word for word (ask S7.A2; unit S7-A).

"do not erase that destination because the current implementation cannot yet deliver it." The list is read from
the founder's verbatim source of 2026-10-28, not from the path, so an item dropped from both the path and a guard
built on the path still fails here. Every copy of section 7 in the source is read (the directive was given twice).
"""
from __future__ import annotations

import re
from pathlib import Path

from greg import path as devpath

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "docs/intent/sources/OPUS-MAXIMUS-MASTER-BUILD-DIRECTIVE-2026-10-28-source.md"
HEADING = "7. NEVER SILENTLY SHRINK THE CAPABILITY HORIZON"


def section_7_items() -> list[list[str]]:
    """The bullet items of every copy of section 7, as written (trailing ';' dropped)."""
    lines = SOURCE.read_text(encoding="utf-8").splitlines()
    copies = []
    for start in (i for i, line in enumerate(lines) if line.strip() == HEADING):
        items = []
        for line in lines[start + 1:]:
            if re.match(r"^\d+\. ", line):
                break
            if line.startswith("* "):
                items.append(line[2:].strip().rstrip(";").strip())
        copies.append(items)
    return copies


def test_the_source_gives_section_7_and_every_copy_lists_the_same_items():
    copies = section_7_items()
    assert len(copies) >= 1 and all(copies), "section 7 not found in the verbatim source"
    assert all(c == copies[0] for c in copies), "the copies of section 7 in the source disagree"
    assert len(copies[0]) == 18


def test_every_section_7_item_is_covered_word_for_word_by_a_horizon():
    covered = {c.lower(): h["id"] for h in devpath.load()["horizons"] for c in h["covers"]}
    missing = [item for item in section_7_items()[0] if item.lower() not in covered]
    assert not missing, f"section 7 items with no horizon on greg/path.json covering them word for word: {missing}"


def test_a_horizon_that_covers_a_section_7_item_is_not_dropped_as_obsolete():
    horizons = {h["id"]: h for h in devpath.load()["horizons"]}
    covered = {c.lower(): hid for hid, h in horizons.items() for c in h["covers"]}
    for item in section_7_items()[0]:
        horizon = horizons[covered[item.lower()]]
        assert horizon.get("node"), (item, horizon["id"])
        assert "OBSOLETE" not in str(horizon.get("feasibility", "")).upper(), (item, horizon["id"])
