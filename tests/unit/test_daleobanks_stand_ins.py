"""Every stand-in DALEOBANKS organ offers the ledger calls GREG's bridge makes.

The bridge runs inside the organ's interpreter, so a stand-in that lacks a method the bridge calls fails only where
that test runs: Canonical CI job 11 went red on the line at 4227a8ac when the bridge began to call
``DecisionLedger.record`` (as the real organ defines it) and one stand-in still named it ``append``.
"""
from pathlib import Path
import re

from greg import daleobanks_bridge

TESTS = Path(__file__).resolve().parents[1]


def bridge_calls() -> set:
    """Methods the bridge calls on the organ's DecisionLedger, read from the program it runs inside the organ."""
    source = Path(daleobanks_bridge.__file__).read_text(encoding="utf-8")
    program = source[source.index("ledger = DecisionLedger()"):source.index('out["ledger"]')]
    return set(re.findall(r"\bledger\.(\w+)\(", program))


def missing(text: str) -> set:
    """Bridge calls the DecisionLedger written in ``text`` does not define."""
    body = text[text.index("class DecisionLedger"):]
    indent = re.search(r"\n([ \t]+)def ", body).group(1)
    methods = set()
    for line in body.split("\n")[1:]:
        if line.strip() and not line.startswith(indent):
            break
        methods |= set(re.findall(rf"^{indent}def (\w+)\(", line))
    return bridge_calls() - methods


def stand_ins() -> list:
    """Test files holding an organ the bridge can run: its ledger and its multiplexer."""
    return [p for p in sorted(TESTS.rglob("test_*.py")) if p != Path(__file__)
            and "class DecisionLedger" in (t := p.read_text(encoding="utf-8")) and "class SocialMultiplexer" in t]


def test_every_stand_in_organ_has_the_ledger_calls_the_bridge_makes():
    assert {"record", "replay", "verify_chain"} <= bridge_calls()
    assert len(stand_ins()) >= 2
    assert {p.name: m for p in stand_ins() if (m := missing(p.read_text(encoding="utf-8")))} == {}


def test_a_stand_in_without_a_bridge_call_is_named():
    assert missing("class DecisionLedger:\n    def append(self):\n        pass\n    def replay(self):\n        pass\n"
                   "def record(self):\n    pass\n") == {"record", "verify_chain"}
