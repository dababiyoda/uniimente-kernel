"""The 2026-12-23 directive: the eight-ask ruling stays scoped, the limit stays the rule, nothing is signed for him."""
from __future__ import annotations

import json
from pathlib import Path
import re

from acceptance import directive

ROOT = Path(__file__).resolve().parents[2]
RULING = ROOT / "docs/deliberations/FOUNDER-RULING-2026-12-23-eight-ask-closure.md"
SOURCE = ROOT / "docs/intent/sources/FOUNDER-EXECUTION-DIRECTIVE-2026-12-23-source.md"
RECORD = ROOT / "docs/intent/INTENT-20261223-FOUNDER-EXECUTION-DIRECTIVE.json"
REQUEST = ROOT / "docs/collaboration/WU-09-AUTHORIZATION-REQUEST-2026-12-23.md"
STATE = ROOT / "docs/collaboration/INSTITUTIONAL-STATE-2026-12-23.json"
EIGHT = {"S6.A3", "S11.A1", "S27.A2", "S31.A3", "S34.A2", "S34.A3", "S43.A4", "S54.A2"}


def test_the_ruling_names_one_pull_request_and_eight_asks_and_the_limit_is_unchanged():
    exception = next(line for line in RULING.read_text().splitlines() if line.startswith("| **Exception**"))
    assert set(re.findall(r"S\d+\.A\d+", exception)) == EIGHT and re.findall(r"#\d+", exception) == ["#445"]
    assert directive.CLOSE_BUDGET == 5
    assert "FOUNDER-RULING" not in (ROOT / "acceptance/directive.py").read_text()     # no code reads it as a waiver


def test_the_quotations_are_the_ones_the_source_keeps():
    source, record = SOURCE.read_text(), json.loads(RECORD.read_text())
    assert f"> {record['statement']}" in source and f"> {record['exact_source_excerpt']}" in source
    quoted = [line for line in RULING.read_text().splitlines() if line.startswith("> ")]
    assert quoted and all(line in source.splitlines() for line in quoted)


def test_the_authorization_request_is_not_a_grant():
    text = REQUEST.read_text()
    body = json.loads(re.search(r"```json\n(.*?)```", text, re.S).group(1))
    assert set(body) == {"subject", "tuple", "level"}          # no signature, key or nonce
    assert "prepared, unsigned" in text


def test_every_ask_is_reconciled_once():
    state = json.loads(STATE.read_text())
    asks = {a["id"] for s in json.loads((ROOT / "acceptance/directive-sections.json").read_text())["sections"]
            for a in s["asks"]}
    rows = [r["id"] for r in state["asks"]]
    assert set(rows) == asks and len(rows) == len(asks) == sum(state["counts"].values())
    unmet = [r for r in state["asks"] if r["state"] not in ("MET_ON_LINE", "BUILT_IN_OPEN_PR")]
    assert all(r.get("open_because") for r in unmet)
