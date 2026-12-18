"""Founder directive of 2026-11-22, Mind item 3, all five layers on one signed mission:

"Build cheap sensing and control, collective intelligence, specialist reasoning, capability formation and repair, and
the intelligence that coordinates them all. Make those layers useful on the same mission. GREG should turn a
plain-English goal into a plan, notice what it overlooked, recruit the right model or solver, challenge its best
answer, and create or acquire a missing tool when existing ones fail. After testing the tool, return to the original
goal."

A real Body; a per-test founder key. Composes #477 (acquire, recruit, challenge, overlooked) with #486 and #487
(sensing, the collective, the founder's case table) on one revision.

1. Capability formation: a plain-English plan mission acquires and attaches ``lp.optimize``.
2. Cheap sensing: a basal tracker reads today's noisy counts; an Erlang stage turns them into agents.
3. The collective: four independent observers vote whether the site is open; the founder's table says an open site
   allows 4.2 day agents (a fractional bound, so the integer route cannot take the plan).
4. Specialist reasoning: the high-consequence shift plan, whose capacity is the sensed agents and whose day bound is
   the collective's entry, is refused by the integer route and answered by the acquired engine; the mission closes.
5. Coordination: the answer is challenged one number at a time, names the number its decision hinges on, and the
   audit names what it overlooked against its own plan.
"""
from __future__ import annotations

import pytest

pytest.importorskip("scipy")
pytest.importorskip("ortools")

from greg.body import Body
from greg.templates import plan_in_words
from tests.greg_fixtures import Clock, drop, make_body, mission, signed
from tests.integration.test_greg_mind_collective_feeds_plan import AGREED
from tests.integration.test_greg_mind_layers_one_mission import QUORUM, SENSED, TRACK
from tests.unit.test_greg_next_route import PLAN as ACQUIRE

GEOMETRY = {"geometry": "optimization", "consequence_class": "financial", "deterministic_or_stochastic": "stochastic"}
SHIFTS = {"problem_id": "t:five", "compile": {"geometry": GEOMETRY, "data": {
    "variables": {"day": [0, 100], "night": [0, 100]},
    "constraints": [{"coefficients": {"day": 1, "night": 1}, "op": "<=",
                     "rhs": {"$from_action": {"action_id": "sense", "field": "answer.agents", "type": "integer"}}},
                    {"coefficients": {"day": 1}, "op": "<=",
                     "rhs": {"$from_action": {"action_id": "agree", "field": "output.choice", "type": "string"},
                             "$cases": {"open": 4.2, "closed": 0}}}],
    "objective": {"sense": "max", "coefficients": {"day": 3, "night": 2}}, "formalization_complete": True}}}


def _strategy(aid, params, advances):
    return {"action_id": aid, "capability": "cognition.solve", "target": "cognition:t", "params": params,
            "advances": [advances], "rationale": aid}


SPEC = mission("m:five", checks=[
    SENSED, AGREED,
    {"check_id": "planned", "description": "a conditional plan for the shifts",
     "sensor": {"capability": "cognition.solve", "target": "cognition:t", "params": SHIFTS},
     "predicate": {"op": "equals", "field": "state", "value": "WORLD_UNVERIFIED"}}],
    strategies=[_strategy("sense", TRACK, "sensed"), _strategy("agree", QUORUM, "agreed"),
                _strategy("plan", SHIFTS, "planned")],
    capabilities=["cognition.solve", "pipeline.inspect"],
    targets=("cognition:*", "pipeline:sense", "pipeline:agree"), ceiling="internal_write")


def test_all_five_layers_serve_one_signed_mission(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        drop(home, signed(key, body_id, "MISSION", plan_in_words(text=ACQUIRE, auto_attach=True)), name="a-plan.json")
        for _ in range(3):
            body.tick()
            clock.advance(31)
        formed = [cid for cid, st in body.registry.state.items() if st == "ATTACHED" and "lp" in cid]
        assert formed, "1. the plan mission acquired and attached the LP engine"
        for cid in ("cognition.basal_kalman", "cognition.queue_erlang", "cognition.collective"):
            drop(home, signed(key, body_id, "CAPABILITY_ATTACH", {"capability_id": cid}), name=f"b-{cid}.json")
        drop(home, signed(key, body_id, "MISSION", SPEC), name="c-five.json")
        for _ in range(12):
            body.tick()
            clock.advance(31)
        m = body.engine.book.missions["m:five"]
        assert m.status == "ACHIEVED", (m.status, m.blocker)
        latest = {}
        for e in body.journal.replay("mission.action"):
            p = e.payload
            if p.get("mission_id") == "m:five" and p.get("status") == "DONE" and p.get("receipt"):
                latest[p["action_id"]] = body.journal.ledger.find(p["receipt"]).payload["result"]["output"]
        planned = [e.payload for e in body.journal.replay("mission.observed")
                   if e.payload.get("mission_id") == "m:five" and e.payload["check_id"] == "planned"][-1]
        r = body.journal.ledger.find(planned["receipt"]).payload["result"]["output"]

    # 2. cheap sensing, 3. the collective
    agents = latest["sense"]["answer"]["agents"]
    assert latest["sense"]["state"] == "ANSWERED" and agents > 5
    assert latest["agree"]["output"]["choice"] == "open"
    # 4. the integer route refused the fractional bound; the acquired engine answered and the mission closed
    assert [t["method"] for t in r["routes_tried"]] == ["cognition.optimization"]
    assert r["method_or_composition_selected"] in formed and r["state"] == "WORLD_UNVERIFIED"
    assert r["result"]["objective"] == pytest.approx(3 * 4.2 + 2 * (agents - 4.2))
    # 5. challenged one number at a time; the audit names what the plan overlooked
    assert r["sensitivity"]["decision_hinges_on"], r["sensitivity"]
    assert any(d.startswith("challenge:") for d in r["dissent"]), r["dissent"]
    assert any(o.startswith("tail bound") for o in r["overlooked"]), r["overlooked"]
