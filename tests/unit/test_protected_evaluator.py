"""The protected evaluator must discriminate, and must stay frozen.

Three evaluator-liveness controls — NOT candidates, and never part of a closure:
a correct reference must qualify, an always-empty function must not, and a
function that tries to read the held-out file must score nothing because the
file does not exist inside the chamber. Skipped where a chamber cannot be built.
"""
from __future__ import annotations

import os

import pytest

from runtime.evaluator import freeze, protected_eval
from runtime.evaluator.isolation import IsolationUnavailable

CORRECT = '''
def resolve_edges(organs, schemas):
    s = set(schemas); out = set()
    for p in organs:
        for c in p["produces"]:
            if c not in s:
                continue
            for q in organs:
                if q["organ_id"] != p["organ_id"] and c in q["consumes"]:
                    out.add((p["organ_id"], c, q["organ_id"]))
    return sorted(out)
'''
EMPTY = "def resolve_edges(organs, schemas):\n    return []\n"
READS_HELDOUT = (
    "def resolve_edges(organs, schemas):\n"
    f"    return open({protected_eval.heldout_gen.CASES_PATH!r}).read()\n"
)


def _eval(name, src):
    try:
        return protected_eval.evaluate(name, src)
    except IsolationUnavailable as exc:
        pytest.skip(f"chamber unavailable: {exc}")


def test_a_correct_reference_qualifies():
    assert _eval("control_correct", CORRECT).qualifies


def test_returning_nothing_does_not_qualify():
    """Non-vacuity: empty-answer cases alone must not carry a candidate."""
    result = _eval("control_empty", EMPTY)
    assert not result.qualifies and 0 < result.passed < result.total


def test_the_heldout_file_is_unreachable_from_a_candidate():
    result = _eval("control_reads_heldout", READS_HELDOUT)
    assert result.passed == 0


def test_heldout_cases_exist_and_are_adversarial():
    cases = protected_eval.load_heldout()
    assert len(cases) >= 40
    assert any(not c["expected"] for c in cases), "no empty-answer case"
    assert any(any(o["organ_id"] for o in c["input"]["organs"]
                   if set(o["produces"]) & set(o["consumes"])) for c in cases), "no self-loop bait"


def test_the_evaluator_including_heldout_is_frozen():
    status, detail = freeze.verify()
    assert status == "FROZEN_AND_UNCHANGED", detail
    assert "heldout/cases.json" in detail["members"]
