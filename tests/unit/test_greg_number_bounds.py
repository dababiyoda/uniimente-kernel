"""A number too large to use is refused in words, once: it is neither an outcome nobody knows nor a stopped body.

``math.isfinite`` and ``float`` raise on an integer too large for a double. The entry check of every reasoning request
called the first, so such a request ended in an OverflowError that no caller expected: the action was recorded
UNCERTAIN, tried three times, and the founder was then asked for another strategy. Selection called the second on a
strategy's signed cost, on every turn: one such mission stopped all of them (the light cone's budget had the same
defect and is tested in ``test_greg_node_revoke.py``).
"""
from __future__ import annotations

import pytest

from greg.cognition.contracts import CognitionError, number, strict_data
from greg.cognition.cortex import reason, registry_view
from greg.cognition.genomes.contract import GenomeError, finite

HUGE = 10 ** 400
CALCULATE = {"problem_id": "p", "operation": "calculate", "data": {"expression": "cap * 4", "variables": {"cap": 3}}}


@pytest.mark.parametrize("value", (HUGE, -HUGE, float("inf"), float("-inf"), float("nan"), 1e13, -10 ** 13, True, "3", None))
def test_an_unusable_number_is_refused_in_words(value):
    with pytest.raises(CognitionError):
        number(value)
    with pytest.raises(GenomeError):
        finite(value)


@pytest.mark.parametrize("value", (0, -5, 3, 2.5, 1e12, -10 ** 12, 1e-300))
def test_a_usable_number_passes_unchanged(value):
    assert number(value) == value and type(number(value)) is type(value)
    assert finite(value) == value and type(finite(value)) is float


@pytest.mark.parametrize("change", (
    {"data": {"expression": "cap * 4", "variables": {"cap": HUGE}}},
    {"geometry": {"latency_limit": HUGE}},
    {"operation": "optimize", "data": {
        "variables": {"x": [0, 5]}, "constraints": [{"coefficients": {"x": 1}, "op": "<=", "rhs": HUGE}],
        "objective": {"coefficients": {"x": 1}, "sense": "max"}}},
    {"operation": "bandit_plan_exact", "data": {"arm_priors": [[HUGE, 1], [1, 1]], "horizon": 4}},
))
def test_a_request_that_holds_one_is_refused_before_any_solver_runs(change):
    with pytest.raises(CognitionError, match="finite number"):
        reason({**CALCULATE, **change}, registry=registry_view(), trusted_clock=True)
    with pytest.raises(CognitionError):
        strict_data({"deep": [{"n": HUGE}]})


def test_on_a_real_body_the_action_is_refused_once_and_the_other_mission_goes_on(tmp_path):
    from greg.body import Body
    from tests.greg_fixtures import Clock, drop, make_body, mission, signed
    docs = tmp_path / "docs"
    docs.mkdir()
    a = docs / "a.txt"
    a.write_text("x" * 50)
    (tmp_path / "body").mkdir()
    home, key, body_id, _ = make_body(tmp_path / "body", read_roots=[docs])

    def size(check_id, least):
        return {"check_id": check_id, "description": check_id, "sensor": {
            "capability": "fs.read", "target": "fs:a", "params": {"path": str(a)}},
            "predicate": {"op": "gte", "field": "bytes", "value": least}}
    clock = Clock()
    drop(home, signed(key, body_id, "MISSION", mission(
        "m:huge", checks=[size("bigger", 60)], ceiling="read_only", capabilities=["fs.read", "cognition.solve"],
        targets=("fs:*", "cognition:pack"), strategies=[{
            "action_id": "pack", "capability": "cognition.solve", "target": "cognition:pack", "advances": ["bigger"],
            "rationale": "a number no method can use",
            "params": {**CALCULATE, "data": {"expression": "cap * 4", "variables": {"cap": HUGE}}}}])))
    drop(home, signed(key, body_id, "MISSION", mission(
        "m:other", checks=[size("there", 1)], ceiling="read_only", capabilities=["fs.read"], targets=("fs:*",),
        strategies=[])))
    with Body(home, clock=clock) as body:
        body.boot()
        for _ in range(6):
            body.tick()
            clock.advance(60)
        actions = [e.payload for e in body.journal.replay("mission.action") if e.payload["mission_id"] == "m:huge"]
        assert [a["status"] for a in actions] == ["REFUSED"]
        assert body.engine.book.missions["m:other"].status == "ACHIEVED"


@pytest.mark.parametrize("cost", (HUGE, float("inf")))
def test_a_mission_whose_cost_cannot_be_computed_with_is_refused_at_signing(tmp_path, cost):
    """Selection converts the cost on every turn, before any mission is stepped: this one used to stop them all."""
    from greg.missions import MissionError, validate_mission
    from tests.greg_fixtures import mission, note_check, write_strategy
    spec = mission("m:dear", checks=[note_check("n", tmp_path / "n.txt", "x")], capabilities=["fs.read", "fs.write"],
                   strategies=[write_strategy("w", "n.txt", "x", ["n"], cost_usd=cost)])
    with pytest.raises(MissionError, match="too large to be an amount of money"):
        validate_mission(spec)
    spec["strategies"][0]["cost_usd"] = 12.5
    assert validate_mission(spec) is spec


def test_a_body_that_receives_such_a_mission_goes_on_with_the_others(tmp_path):
    from greg.body import Body
    from tests.greg_fixtures import Clock, drop, make_body, mission, note_check, signed, write_strategy
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "a.txt").write_text("alpha")
    (tmp_path / "body").mkdir()
    home, key, body_id, _ = make_body(tmp_path / "body", read_roots=[docs])
    check = note_check("a", docs / "a.txt", "alpha")
    drop(home, signed(key, body_id, "MISSION", mission(
        "m:dear", checks=[{**check, "predicate": {**check["predicate"], "value": "omega"}}],
        capabilities=["fs.read", "fs.write"], strategies=[write_strategy("w", "n.txt", "x", ["a"], cost_usd=HUGE)])))
    drop(home, signed(key, body_id, "MISSION", mission(
        "m:other", checks=[check], capabilities=["fs.read"], strategies=[], ceiling="read_only")))
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        for _ in range(3):
            body.tick()
            clock.advance(60)
        [refused] = [e.payload["reason"] for e in body.journal.replay("command.rejected")]
        assert "too large to be an amount of money" in refused
        assert {k: m.status for k, m in body.engine.book.missions.items()} == {"m:other": "ACHIEVED"}


def test_the_premise_report_sizes_what_a_float_can_hold_and_says_when_it_cannot():
    from greg.impact import difference
    rows = {(a, b): difference({"x": a}, {"x": b})["values"][0] for a, b in (
        (2, 5), (1, HUGE), (HUGE, 1), (1.5, HUGE))}
    assert rows[2, 5]["relative"] == 1.5 and rows[HUGE, 1]["relative"] == 1.0
    assert rows[1, HUGE]["relative"] is None and rows[1, HUGE]["change"] == HUGE - 1
    assert rows[1.5, HUGE]["relative"] is None and rows[1.5, HUGE]["change"] is None
