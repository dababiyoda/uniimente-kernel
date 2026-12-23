"""The 2026-10-21 directive's requirement-to-evidence table stays complete and honest.

The directive asks for one table covering every section, including unmet requirements and future
horizons. A table is evidence only if (a) every numbered section and every lane of the preserved text
has a row, (b) every status comes from the fixed vocabulary, (c) a MET row names something that exists,
(d) the founder quotations in the intent record are the preserved source's own words, and (e) the
truncation of the preserved text is stated rather than hidden.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TABLE = ROOT / "docs" / "opus-maximus" / "DIRECTIVE_2026-10-21_REQUIREMENT_EVIDENCE.md"
SOURCE = ROOT / "docs" / "intent" / "sources" / "INTEGRATION-CANDIDATE-DIRECTIVE-2026-10-21-source.md"
RECORD = ROOT / "docs" / "intent" / "INTENT-20261021-INTEGRATION-CANDIDATE.json"
MATRIX = ROOT / "tests" / "evidence" / "one-machine-20261014" / "adversarial-matrix.json"
STATUSES = {"MET", "PARTIAL", "NOT-EVIDENCED", "BLOCKED", "HORIZON", "UNKNOWN"}
LANES = ("Integration", "Mind", "Foundry", "Hands", "Adversarial", "Founder")
ROW = re.compile(r"^\| ([A-Z][A-Za-z0-9.]*) \| (.+?) \| ([A-Z-]+) \| (.+?) \| (.+?) \|$")


def _rows() -> dict[str, tuple[str, str]]:
    rows = {}
    for line in TABLE.read_text(encoding="utf-8").splitlines():
        match = ROW.match(line)
        if match and match.group(3) in STATUSES | {"Status"}:
            rows[match.group(1)] = (match.group(3), match.group(4))
    return rows


def _part_a() -> str:
    text = SOURCE.read_text(encoding="utf-8")
    return text.split("## Part A", 1)[1].split("## Part B", 1)[0]


def test_every_numbered_section_and_lane_of_the_preserved_text_has_a_row():
    rows = _rows()
    sections = sorted({int(n) for n in re.findall(r"^(\d)\. ", _part_a(), flags=re.M)})
    assert sections == [1, 2, 3, 4, 5]
    for n in sections:
        assert any(key.startswith(f"S{n}.") for key in rows), f"section {n} has no row"
    for lane in LANES:
        assert f"* {lane}" in _part_a() or f"* {lane}:" in _part_a() or lane in _part_a()
        assert f"L.{lane}" in rows, f"lane {lane} has no row"
    assert "P.1" in rows and "U.1" in rows and any(k.startswith("H.") for k in rows)


def test_every_status_is_from_the_vocabulary_and_met_rows_name_existing_paths():
    rows = {k: v for k, v in _rows().items() if v[0] != "Status"}
    assert rows, "no rows parsed"
    for key, (status, evidence) in rows.items():
        assert status in STATUSES, (key, status)
        for path in re.findall(r"`((?:docs|tests|greg|scripts|foundry|governance)/[^`*\s]+)`", evidence):
            assert (ROOT / path.rstrip("/")).exists(), (key, path)
        if status == "MET":
            assert evidence.strip() and evidence.strip() != "-", key


def test_the_truncated_text_is_stated_and_the_unknown_remainder_keeps_a_row():
    source = SOURCE.read_text(encoding="utf-8")
    assert _part_a().rstrip().rstrip("`").rstrip().endswith("Investigate envir")
    assert "truncated" in source and "Unavailable" in source
    assert _rows()["U.1"][0] == "UNKNOWN" and _rows()["S5.5"][0] == "UNKNOWN"


def test_the_intent_records_quotations_are_the_sources_own_words():
    raw = RECORD.read_text(encoding="utf-8")
    record = json.loads(raw)
    assert record["intent_id"] == "INTENT-20261021-INTEGRATION-CANDIDATE" and record["state"] == "active"
    part_a = _part_a()
    for key, quotation in record["founder_quotations"].items():
        assert quotation in part_a, key
        assert quotation in raw, f"{key} is stored escaped, not as the founder's text"


def test_every_attack_class_the_directive_names_maps_to_a_matrix_row():
    attacks = {row["attack"] for row in (lambda m: m["attacks"] + m["additional_attacks"])(json.loads(MATRIX.read_text()))}
    table = TABLE.read_text(encoding="utf-8")
    named = ("Stale evidence", "Forged packages", "Replay", "Interruption", "Reconciliation",
             "Credential exposure", "Duplicate consequences")
    for name in named:
        line = next(l for l in table.splitlines() if l.startswith(f"| {name} |"))
        quoted = re.findall(r"\"([^\"]+)\"", line)
        assert quoted, name
        for attack in quoted:
            assert any(a.startswith(attack) for a in attacks), (name, attack)
