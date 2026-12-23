"""Founder directive of 2026-11-22, Mind item 3: "Build cheap sensing and control, collective intelligence, specialist
reasoning, capability formation and repair, and the intelligence that coordinates them all. Make those layers useful on
the same mission."

One signed mission on a real Body with a per-test founder key:

* cheap sensing: a basal tracker reads today's noisy counts against the standing plan and an Erlang stage turns the
  tracked rate into agents (the ``track_then_staff`` chain);
* collective: independent observers vote on whether the site is open (the ``quorum`` operation);
* specialist: the shift plan is a programme whose capacity is the sensing stage's answer, handed over by a signed
  ``$from_action`` binding, never retyped.

A sensing chain whose families are built but not attached asks once for all of them and waits (the line's
``chain_deficit``); a plain step that ran without its family asks the same way. Once the founder has attached what an
ask named, that step runs again: it used to stay "executed but still failing" for good.
"""
from __future__ import annotations

import pytest

pytest.importorskip("scipy")
pytest.importorskip("ortools")

from greg.body import Body
from tests.greg_fixtures import Clock, drop, make_body, mission, signed
from tests.integration.test_greg_composition_v5 import synthetic

TRACK = {"problem_id": "t:sense", "chain": {"question": "how many agents for block 20", "payload": synthetic(block=20)}}
QUORUM = {"problem_id": "t:open", "operation": "quorum", "data": {
    "observations": [{"observer_id": o, "independence_group": g, "choice": c, "weight": 1.0}
                     for o, g, c in (("ana", "door", "open"), ("ben", "camera", "open"),
                                     ("cy", "badge", "open"), ("dee", "phone", "closed"))],
    "minimum_independent": 3, "threshold": 0.7}}
# Two shifts share the sensed capacity; day agents earn 3, night agents 2. The capacity is the sensing answer.
PLAN = {"problem_id": "t:plan", "compile": {
    "geometry": {"geometry": "optimization", "consequence_class": "read_only"},
    "data": {"variables": {"day": [0, 100], "night": [0, 100]},
             "constraints": [{"coefficients": {"day": 1, "night": 1}, "op": "<=",
                              "rhs": {"$from_action": {"action_id": "sense", "field": "answer.agents",
                                                       "type": "integer"}}},
                             {"coefficients": {"day": 1}, "op": "<=", "rhs": 5}],
             "objective": {"sense": "max", "coefficients": {"day": 3, "night": 2}},
             "formalization_complete": True}}}


def _check(cid, params, value, field="state"):
    return {"check_id": cid, "description": cid,
            "sensor": {"capability": "cognition.solve", "target": "cognition:t", "params": params},
            "predicate": {"op": "equals", "field": field, "value": value}}


def _strategy(aid, params, advances):
    return {"action_id": aid, "capability": "cognition.solve", "target": "cognition:t", "params": params,
            "advances": [advances], "rationale": aid}


SENSED = {"check_id": "sensed", "description": "the sensing step's own retained answer names the agents",
          "sensor": {"capability": "pipeline.inspect", "target": "pipeline:sense",
                     "params": {"action_id": "sense", "field": "answer.agents", "type": "integer"}},
          "predicate": {"op": "equals", "field": "available", "value": True}}
OPENED = {"check_id": "open", "description": "the collective step's own retained vote says open",
          "sensor": {"capability": "pipeline.inspect", "target": "pipeline:agree",
                     "params": {"action_id": "agree", "field": "output.choice", "type": "string"}},
          "predicate": {"op": "equals", "field": "value", "value": "open"}}
SPEC = mission("m:layers", checks=[SENSED, OPENED,
                                   _check("planned", PLAN, "ANSWERED")],
               strategies=[_strategy("sense", TRACK, "sensed"), _strategy("agree", QUORUM, "open"),
                           _strategy("plan", PLAN, "planned")],
               capabilities=["cognition.solve", "pipeline.inspect"], targets=("cognition:*", "pipeline:*"),
               ceiling="internal_write")


def _ticks(body, clock, n):
    for _ in range(n):
        body.tick()
        clock.advance(31)


def _asks(body, kind):
    return [e.payload for e in body.journal.replay("decision.requested")
            if e.payload.get("mission_id") == "m:layers" and e.payload.get("kind") == kind]


def _attach(home, key, body_id, cid, n):
    drop(home, signed(key, body_id, "CAPABILITY_ATTACH", {"capability_id": cid}), name=f"z{n}-{cid}-attach.json")


def test_a_sensing_stage_missing_its_tracker_asks_the_founder_to_attach_it_not_for_new_strategies(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        drop(home, signed(key, body_id, "MISSION", SPEC), name="m.json")
        _ticks(body, clock, 4)
        asks = _asks(body, "CAPABILITY_ATTACH")
        named = {c for a in asks for c in a["authority_requested"].get("capabilities", [])}
        assert {"cognition.basal_kalman", "cognition.queue_erlang"} <= named, ("one ask names both sensing stages' unattached families", asks,
                                                    [a["why_now"] for a in _asks(body, "NO_STRATEGY")])
        ask = next(a for a in asks if "cognition.basal_kalman" in a["authority_requested"]["capabilities"])
        assert ask["action_id"] == "sense" and "cognition.basal_kalman" in ask["recommendation"]
        assert not [r for r in body.registry.state.items() if r == ("cognition.basal_kalman", "ATTACHED")], \
            "asking grants nothing"


@pytest.mark.parametrize("wait", [2, 8], ids=["attached-at-once", "attached-after-the-sensor-question"])
def test_the_layers_answer_one_mission_once_the_founder_attaches_what_it_asked_for(tmp_path, wait):
    """``wait``: turns before each attach. Left long enough, the vote's old empty answer reads as a sensor that cannot
    be read and that is asked; the attach must answer it, or the vote never runs again."""
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        drop(home, signed(key, body_id, "MISSION", SPEC), name="m.json")
        _ticks(body, clock, 4)
        attached = []
        for n in range(6):                  # the founder attaches exactly what each new ask names, nothing else
            wanted = sorted({c for a in _asks(body, "CAPABILITY_ATTACH")
                             for c in a["authority_requested"]["capabilities"]} - set(attached))
            if not wanted:
                break
            for cid in wanted:
                _attach(home, key, body_id, cid, n)
                attached.append(cid)
            _ticks(body, clock, wait)
        _ticks(body, clock, 6)
        m = body.engine.book.missions["m:layers"]
        assert bool(_asks(body, "SENSOR_FAILURE")) == (wait == 8)
        assert m.status == "ACHIEVED", (m.status, attached, m.blocker)
        # one ask for both sensing stages (tracker, and the Erlang stage it feeds), then one for the collective
        assert attached == ["cognition.basal_kalman", "cognition.queue_erlang", "cognition.collective"], attached
        retried = [e.payload["action_id"] for e in body.journal.replay("mission.retry_attached")
                   if e.payload["mission_id"] == "m:layers"]
        assert retried == ["agree"], retried    # the chain waited on its methods, so only the plain step failed
        # a missing method never became "revise your strategies"
        assert _asks(body, "NO_STRATEGY") == [], [a["why_now"] for a in _asks(body, "NO_STRATEGY")]
        latest = {}
        for e in body.journal.replay("mission.action"):
            p = e.payload
            if p.get("mission_id") == "m:layers" and p.get("status") == "DONE" and p.get("receipt"):
                latest[p["action_id"]] = body.journal.ledger.find(p["receipt"]).payload["result"]["output"]
        agents = latest["sense"]["answer"]["agents"]
        assert latest["sense"]["state"] == "ANSWERED" and isinstance(agents, int) and agents > 5
        opened = [e.payload for e in body.journal.replay("mission.observed")
                  if e.payload.get("mission_id") == "m:layers" and e.payload["check_id"] == "open"]
        assert opened[-1]["passed"] and opened[-1]["detail"] == "'open' == 'open'", opened[-1]   # 3 of 4 observers
        planned = [e.payload for e in body.journal.replay("mission.observed")
                   if e.payload.get("mission_id") == "m:layers" and e.payload["check_id"] == "planned"][-1]
        plan = body.journal.ledger.find(planned["receipt"]).payload["result"]["output"]
        assert planned["passed"] and plan["state"] == "ANSWERED" and plan["result"]["solver_status"] == "OPTIMAL"
        solution = plan["result"]["solution"]
        # the specialist plan used the sensed capacity, handed over by the signed binding, never retyped
        assert solution["day"] == 5 and solution["day"] + solution["night"] == agents, (agents, solution)
        assert plan["result"]["objective_value"] == 3 * 5 + 2 * (agents - 5)


def test_a_step_that_still_falls_short_with_its_method_runs_again_once_not_for_ever(tmp_path):
    split = {**QUORUM, "problem_id": "t:split", "data": {**QUORUM["data"], "threshold": 0.9}}   # 3 of 4 is not 90%
    spec = mission("m:layers", checks=[OPENED], strategies=[_strategy("agree", split, "open")],
                   capabilities=["cognition.solve", "pipeline.inspect"], targets=("cognition:*", "pipeline:*"),
                   ceiling="internal_write")
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        drop(home, signed(key, body_id, "MISSION", spec), name="m.json")
        _ticks(body, clock, 2)
        _attach(home, key, body_id, "cognition.collective", 0)
        _ticks(body, clock, 12)
        runs = [e for e in body.journal.replay("mission.action") if e.payload["mission_id"] == "m:layers"]
        retried = [e for e in body.journal.replay("mission.retry_attached")]
        assert (len(runs), len(retried)) == (2, 1), "one run without the method, one with it"
        assert body.engine.book.missions["m:layers"].status != "ACHIEVED"      # a split vote is not a yes
