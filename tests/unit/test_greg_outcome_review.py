"""Settled outcomes read together (ported from #143's SG-A40): contradictions and thin evidence, nothing written."""
from __future__ import annotations

import json

from greg import cli
from greg.body import Body
from greg.cognition.compiler import SETTLED_MIN_N
from greg.cognition.cortex import reason, registry_view
from greg.cognition.outcome_review import review, review_outcomes
from tests.greg_fixtures import Clock, drop, make_body, mission, signed

EXPR = {"problem_id": "c:mean", "operation": "estimate",
        "data": {"factors": [{"name": "a", "low": 1, "central": 2, "high": 3}]}}


def outcome(mission_id, correct, given="sha256:x", check="sha256:c", **extra):
    return {"method": "cognition.exact", "method_version": "1", "geometry_key": "g", "input_digest": given,
            "check_digest": check, "mission_id": mission_id, "correct": correct, **extra}


def test_one_input_settled_both_ways_is_named_and_not_averaged_away():
    out = review_outcomes([outcome("m:a", True), outcome("m:b", False), outcome("m:c", True, given="sha256:y")], set())
    [found] = out["contradictions"]
    assert (found["input_digest"], found["correct_in"], found["incorrect_in"]) == ("sha256:x", ["m:a"], ["m:b"])
    assert found["same_check"] is True and "not deterministic" in found["reading"]
    assert [(c["settled"], c["correct"]) for c in out["cells"]] == [(3, 2)]


def test_different_checks_on_one_input_are_not_called_nondeterminism():
    [found] = review_outcomes([outcome("m:a", True), outcome("m:b", False, check="sha256:other")],
                              set())["contradictions"]
    assert found["same_check"] is False and "different things" in found["reading"]


def test_two_versions_or_two_inputs_that_disagree_are_no_contradiction():
    assert review_outcomes([outcome("m:a", True), outcome("m:b", False, method_version="2"),
                            outcome("m:c", False, given="sha256:y")], set())["contradictions"] == []


def test_evidence_is_thin_until_the_compilers_own_threshold():
    few = review_outcomes([outcome(f"m:{i}", True) for i in range(SETTLED_MIN_N - 1)], set())["cells"][0]
    enough = review_outcomes([outcome(f"m:{i}", True) for i in range(SETTLED_MIN_N)], set())["cells"][0]
    assert few["thin"] and not enough["thin"] and few["wilson95"][0] < enough["wilson95"][0] < 1


def test_a_settled_mission_is_reviewed_from_the_journal_and_the_review_writes_nothing(tmp_path, capsys):
    home, key, body_id, _ = make_body(tmp_path)
    value = reason(EXPR, registry=registry_view())["output"]
    step = {"capability": "cognition.solve", "target": "cognition:c", "params": EXPR}
    drop(home, signed(key, body_id, "MISSION", mission(
        "m:mean", checks=[{"check_id": "mean", "description": "the estimate", "sensor": step,
                           "predicate": {"op": "equals", "field": "output", "value": value}}],
        strategies=[{"action_id": "solve", **step, "advances": ["mean"], "rationale": "estimate"}],
        capabilities=["cognition.solve"], targets=("cognition:*",), ceiling="read_only")))
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        before = review(body.journal, registry_view(body.journal))
        for _ in range(6):
            body.tick()
            clock.advance(31)
        events = len(list(body.journal.replay()))
        out = review(body.journal, registry_view(body.journal))
        assert len(list(body.journal.replay())) == events and out["writes"] == "none"
    assert before["settled_outcomes"] == 0 and "cognition.estimation" in before["unexercised"]
    assert [(c["method"], c["settled"], c["correct"], c["thin"]) for c in out["cells"]] == [
        ("cognition.estimation", 1, 1, True)]
    assert "cognition.estimation" not in out["unexercised"] and out["authority_created"] is False
    capsys.readouterr()
    assert cli.main(["--home", str(home), "cognition", "review"]) == 0
    assert json.loads(capsys.readouterr().out) == out
