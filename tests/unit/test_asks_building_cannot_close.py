"""Every ask that building cannot close has one action (directive 2026-12-23, section 13: "Nothing should silently
disappear"): a founder decision, a way to get its evidence, or a guard that keeps showing the rule holds."""
from collections import Counter
import json
from pathlib import Path
import re

import pytest

ROOT = Path(__file__).resolve().parents[2]
PAGE = ROOT / "docs/collaboration/ASKS-BUILDING-CANNOT-CLOSE-2026-12-23.md"
SECTIONS = {"FOUNDER_ONLY": ("## 1.", "F"), "EXTERNAL": ("## 2.", "E"), "PRINCIPLE": ("## 3.", "P")}


def asks(node):
    if isinstance(node, dict):
        if "ask" in node:
            yield node
        node = list(node.values())
    if isinstance(node, list):
        for child in node:
            yield from asks(child)


def rows(page: str, kind: str) -> list[str]:
    heading, letter = SECTIONS[kind]
    [section] = [part for part in re.split(r"^(?=## )", page, flags=re.M) if part.startswith(heading)]
    return re.findall(rf"^\| {letter}\d+ \|.*$", section, flags=re.M)


def missing_or_twice(page: str, register: dict, kind: str) -> tuple[set, set]:
    """Asks of ``kind`` with no row, and asks named by more than one row or that are not in the register."""
    known = {a["id"] for a in asks(register)}
    open_here = {a["id"] for a in asks(register) if (a.get("blocker") or {}).get("class") == kind}
    named = Counter(i for row in rows(page, kind) for i in re.findall(r"\bS\d+\.A\d+\b", row))
    return open_here - set(named), {i for i, n in named.items() if n > 1 or i not in known}


@pytest.mark.parametrize("kind", SECTIONS)
def test_every_ask_building_cannot_close_has_exactly_one_action(kind):
    register = json.loads((ROOT / "acceptance/directive-sections.json").read_text())
    assert missing_or_twice(PAGE.read_text(), register, kind) == (set(), set())


def test_a_dropped_a_repeated_and_an_invented_ask_are_found():
    register = json.loads((ROOT / "acceptance/directive-sections.json").read_text())
    page = PAGE.read_text()
    assert missing_or_twice(page.replace("S36.A1", ""), register, "FOUNDER_ONLY") == ({"S36.A1"}, set())
    assert missing_or_twice(page.replace("S25.A3", "S25.A3, S5.A3"), register, "EXTERNAL")[1] == {"S5.A3"}
    assert missing_or_twice(page.replace("S41.A3", "S41.A3, S99.A9"), register, "PRINCIPLE")[1] == {"S99.A9"}


def test_every_guard_named_for_a_standing_rule_exists():
    for row in rows(PAGE.read_text(), "PRINCIPLE"):
        guards = re.findall(r"`(tests/[\w/.]+\.py)`", row)
        assert guards and all((ROOT / g).is_file() for g in guards), row
