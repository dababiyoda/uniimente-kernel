"""Founder directive of 2026-11-22, Mind item 3, on one mission: "Make those layers useful on the same mission."

Composed from #408 (the next competent route), #434 (the per-number challenge) and the overlooked audit, and run as
INTENT-20261112-CONVERGENCE-USEFUL-PATH asks, on one revision. A real Body; a per-test founder key.

1. A signed plan mission acquires the missing tool: Capability Genesis forms and attaches ``lp.optimize``.
2. A signed high-consequence cognition mission compiles a continuous programme. The integer route refuses it
   (MODEL_INVALID); the attached engine answers on GREG's certificate, and the mission returns to its goal and closes.
3. The answer is challenged one number at a time and names the number its decision hinges on.
4. The audit names what the answer overlooked against its own plan's requirements.

Composing found the gap this fixes: an answer served by the attached engine was never challenged (the formed route
skipped the sensitivity operator every other route runs).
"""
from __future__ import annotations

import pytest

pytest.importorskip("scipy")
pytest.importorskip("ortools")

from greg.body import Body
from greg.templates import plan_in_words
from tests.greg_fixtures import Clock, drop, make_body, mission, signed
from tests.unit.test_greg_next_route import PLAN

# max 3x + 2y s.t. x + y <= 4.5 (binding), x <= 4.2: optimum x = 4.2, y = 0.3, value 13.2. Raising the x bound by
# 10% (to 4.62) drops y from the plan (x = 4.5, y = 0): the decision hinges on that bound.
PROGRAMME = {"variables": {"x": [0, 4.2], "y": [0, 10]},
             "constraints": [{"coefficients": {"x": 1, "y": 1}, "op": "<=", "rhs": 4.5}],
             "objective": {"sense": "max", "coefficients": {"x": 3, "y": 2}}, "formalization_complete": True}
GEOMETRY = {"geometry": "optimization", "consequence_class": "financial", "deterministic_or_stochastic": "stochastic"}


def _ticks(body, clock, n):
    for _ in range(n):
        body.tick()
        clock.advance(31)


def test_one_mission_acquires_the_tool_recruits_it_challenges_the_answer_and_names_what_it_overlooked(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    drop(home, signed(key, body_id, "MISSION", plan_in_words(text=PLAN, auto_attach=True)), name="a-plan.json")
    params = {"problem_id": "t:item3", "compile": {"geometry": GEOMETRY, "data": PROGRAMME}}
    spec = mission("m:item3", checks=[{
        "check_id": "answered", "description": "a conditional answer to the programme",
        "sensor": {"capability": "cognition.solve", "target": "cognition:t", "params": params},
        "predicate": {"op": "equals", "field": "state", "value": "WORLD_UNVERIFIED"}}],
        strategies=[{"action_id": "solve", "capability": "cognition.solve", "target": "cognition:t",
                     "params": params, "advances": ["answered"], "rationale": "answer"}],
        capabilities=["cognition.solve"], targets=("cognition:*",), ceiling="internal_write")
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        _ticks(body, clock, 3)
        attached = [cid for cid, st in body.registry.state.items() if st == "ATTACHED" and "lp" in cid]
        assert attached, "1. the plan mission acquired and attached the LP engine"
        drop(home, signed(key, body_id, "MISSION", spec), name="b-item3.json")
        _ticks(body, clock, 3)
        status = body.engine.book.missions["m:item3"].status
        receipts = [r.payload["result"]["output"] for r in body.ledger.by_type("receipt")
                    if isinstance(r.payload["result"].get("output"), dict)
                    and r.payload["result"]["output"].get("problem_id") == "t:item3"]
    r = receipts[-1]
    # 2. the refused route, the recruited engine, and the original goal closed
    assert [t["method"] for t in r["routes_tried"]] == ["cognition.optimization"]
    assert r["method_or_composition_selected"] in attached and status == "ACHIEVED"
    assert r["state"] == "WORLD_UNVERIFIED" and r["result"]["objective"] == pytest.approx(13.2)
    # 3. challenged one number at a time, naming the hinge
    assert "variables.x[1]" in r["sensitivity"]["decision_hinges_on"]
    assert any(d.startswith("challenge: the decision changes when") for d in r["dissent"])
    # 4. what the answer overlooked against its own plan
    assert any(o.startswith("tail bound") for o in r["overlooked"])
    assert {a["status"] for a in r["requirements_audit"]} >= {"met", "unmet", "deferred"}
