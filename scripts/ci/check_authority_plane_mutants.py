"""Each way a second authority plane is detected must fail a test when removed (directive ask S67.A1).

    python scripts/ci/check_authority_plane_mutants.py
"""
from __future__ import annotations

from pathlib import Path

from mutation_harness import run  # scripts/ci/mutation_harness.py: the shared loop

ROOT = Path(__file__).resolve().parents[2]
TESTS = "tests/unit/test_authority_plane_detection.py"
C = "scripts/ci/check_authority_singleton.py"
MUTANTS = [
    (C, "an import alias hides a gate", "self.names[alias.asname or alias.name] = alias.name", "pass"),
    (C, "a class used by name is not an act", '            self._add("builds:" + self._plane(node))\n\n', "            pass\n\n"),
    (C, "a class reached through its module is not an act",
     '            self._add("builds:" + self._plane(node))\n        elif', "            pass\n        elif"),
    (C, "a dunder of the class is a static helper", ' or node.attr.startswith("__")', ""),
    (C, "a class named in a string is not an act", 'self._add("names:" + node.value)', "pass"),
    (C, "a redefined authority class is not an act", 'self._add("defines:" + node.name)', "pass"),
    (C, "a granting function is not an act", 'self._add("defines:grant")', "pass"),
    (C, "a base class is not read", '*getattr(node, "bases", ())', ""),
    (C, "an authority record is not an act", 'self._add("records:" + ("unread" if value == "None" else value))', "pass"),
    (C, "a record kind held in a constant is not read", "self.constants.get(name, {None})", "set()"),
    (C, "a record kind passed by keyword is not read", 'if k.arg == "record_type"', 'if k.arg == "none"'),
    (C, "an isinstance check is an act", 'node.func.id in {"isinstance", "issubclass"}', "False"),
    (C, "an unlisted act passes", "if found[key] != entries.get(key, 0):", "if key in entries and found[key] != entries[key]:"),
    (C, "a stale entry passes", "for key in sorted(found.keys() | entries.keys()):", "for key in sorted(found.keys()):"),
    (C, "an entry needs no reason", ' or not str(e.get("why", "")).strip()', ""),
    (C, "GREG's path may hold a sandbox gate", 'e.get("role") not in {"canonical", "canonical_part"}', "False"),
    (C, "a second canonical owner passes", "len(modules) > 1]", "len(modules) > 9]"),
    (C, "law elsewhere passes", 'if path.parent != root / "constitution":', "if False:"),
    (C, "a renamed registry passes", "if want and want <= found]", "if False]"),
    (C, "the acts are not checked in CI", "    failures += act_problems(ROOT, listed)\n", ""),
]


if __name__ == "__main__":
    raise SystemExit(run(MUTANTS, TESTS, prefix="authority-plane-mutants-", root=ROOT))
