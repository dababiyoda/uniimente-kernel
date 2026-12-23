"""The line audit reads every directive line no ask answers, quotes it exactly, and cites only what exists.

acceptance/directive-line-audit.json is a reading, not evidence. These tests keep it complete and its citations
real; whether a cited test proves the line stays a reviewer's judgment. The completion verdict never reads it.
"""
from __future__ import annotations

import ast
import copy
import functools
import json
from pathlib import Path
import re

import pytest

from acceptance import directive

ROOT = Path(__file__).resolve().parents[2]
AUDIT = ROOT / "acceptance" / "directive-line-audit.json"
MAP = json.loads((ROOT / "acceptance" / "directive-sections.json").read_text(encoding="utf-8"))
READINGS = {"ANSWERED_BY_ASK", "ESTABLISHED", "PARTLY_BUILT", "NOT_BUILT", "FOUNDER_OR_EXTERNAL", "NOT_AN_OBLIGATION"}
CITES_A_TEST = {"ESTABLISHED", "PARTLY_BUILT"}
NAMES_THE_GAP = {"NOT_BUILT", "PARTLY_BUILT"}


@functools.lru_cache(maxsize=None)
def _names(path: Path) -> set[str]:
    return {n.name for n in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}


@functools.lru_cache(maxsize=1)
def _directive() -> tuple[dict, dict]:
    """Each section's listed lines, and those no ask answers."""
    texts = directive._source_texts(MAP, ROOT)
    return ({n: directive.listed_lines(t[1]) for n, t in texts.items()},
            {s["n"]: directive.accounted_lines(s, texts[s["n"]][1])[1] for s in MAP["sections"]})


def problems(audit: dict) -> list[str]:
    listed_in, unanswered = _directive()
    live = {a["id"] for s in MAP["sections"] for a in s["asks"] if "retired" not in a}
    out, read = [], {}
    for section in audit["sections"]:
        listed = listed_in[section["n"]]
        for row in section["lines"]:
            where = f"section {section['n']}: {row['line'][:60]!r}"
            if row["line"] not in listed:
                out.append(f"{where} is not a listed line of that section")
            if (section["n"], row["line"]) in read:
                out.append(f"{where} is read twice")
            read[section["n"], row["line"]] = row
            if row["reading"] not in READINGS:
                out.append(f"{where} has the unknown reading {row['reading']!r}")
            if not row.get("why", "").strip() or not row.get("second_reader", "").strip():
                out.append(f"{where} gives no reason or was not read twice")
            if row["reading"] == "ANSWERED_BY_ASK" and not row.get("asks"):
                out.append(f"{where} names no ask")
            if row["reading"] in CITES_A_TEST and not row.get("tests"):
                out.append(f"{where} cites no test")
            if row["reading"] in NAMES_THE_GAP and not row.get("missing", "").strip():
                out.append(f"{where} does not say what is missing")
            out += [f"{where} names {a}, which is not a live ask" for a in row.get("asks", []) if a not in live]
            for node in row.get("tests", []):
                path, _, name = node.partition("::")
                if not (ROOT / path).is_file():
                    out.append(f"{where} cites {path}, which does not exist")
                elif name and re.sub(r"\[.*", "", name.split("::")[-1]) not in _names(ROOT / path):
                    out.append(f"{where} cites {node}, which does not exist")
    for n, lines in unanswered.items():
        for line in lines:
            if (n, line) not in read:
                out.append(f"section {n}: {line[:60]!r} has no ask and no reading")
    return out


@pytest.fixture(scope="module")
def audit() -> dict:
    return json.loads(AUDIT.read_text(encoding="utf-8"))


def test_every_unanswered_line_is_read_and_every_citation_exists(audit):
    assert problems(audit) == []


def _first(audit, reading):
    return next(r for s in audit["sections"] for r in s["lines"] if r["reading"] == reading)


@pytest.mark.parametrize("reading,edit,expected", [
    ("ANSWERED_BY_ASK", {"asks": []}, "names no ask"),
    ("ANSWERED_BY_ASK", {"asks": ["S99.A1"]}, "not a live ask"),
    ("ESTABLISHED", {"tests": []}, "cites no test"),
    ("ESTABLISHED", {"tests": ["tests/unit/test_greg_platform.py::test_that_was_never_written"]}, "does not exist"),
    ("PARTLY_BUILT", {"tests": ["tests/unit/no_such_file.py"]}, "does not exist"),
    ("NOT_BUILT", {"missing": " "}, "does not say what is missing"),
    ("NOT_BUILT", {"reading": "DONE"}, "unknown reading"),
    ("NOT_AN_OBLIGATION", {"why": ""}, "gives no reason"),
    ("NOT_AN_OBLIGATION", {"second_reader": ""}, "not read twice"),
    ("NOT_BUILT", {"line": "* a line the founder never wrote."}, "not a listed line"),
])
def test_a_false_or_empty_reading_is_reported(audit, reading, edit, expected):
    changed = copy.deepcopy(audit)
    _first(changed, reading).update(edit)
    assert any(expected in p for p in problems(changed))


def test_a_dropped_or_repeated_line_is_reported(audit):
    dropped, repeated = copy.deepcopy(audit), copy.deepcopy(audit)
    gone = dropped["sections"][0]["lines"].pop(0)["line"]
    assert any(repr(gone[:60]) in p and "no ask and no reading" in p for p in problems(dropped))
    repeated["sections"][0]["lines"].append(copy.deepcopy(repeated["sections"][0]["lines"][0]))
    assert any("is read twice" in p for p in problems(repeated))


def test_the_completion_verdict_never_reads_the_audit():
    for path in (ROOT / "acceptance").glob("*.py"):
        assert "directive-line-audit" not in path.read_text(encoding="utf-8"), path.name


def test_every_line_the_recheck_credits_is_named_by_that_ask_and_no_other_is(audit):
    """The map names a rechecked line only on the asks the recheck says hold it, and those asks are its own section's."""
    named = {}
    for section in MAP["sections"]:
        for ask in section["asks"]:
            for line in ask.get("lines", []):
                named.setdefault((section["n"], line), set()).add(ask["id"])
    rows = {(s["n"], r["line"]): r["recheck"] for s in audit["sections"] for r in s["lines"] if "recheck" in r}
    assert rows and all(r["reason"].strip() for r in rows.values())
    held = {key: set(r["asks"]) for key, r in rows.items() if r["verdict"] == "HOLDS"}
    assert {key: named.get(key) for key in held} == held
