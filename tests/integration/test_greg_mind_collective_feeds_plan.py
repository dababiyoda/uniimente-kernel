"""Founder directive of 2026-11-22, Mind item 3: "Make those layers useful on the same mission."

#486 put cheap sensing, the collective and a specialist plan on one mission, but the collective's answer could only
gate it: a ``$from_action`` handoff carries a producer's value unchanged, and a quorum answers a choice (a string),
which no plan number can take. Here the founder-signed mission states what each collective choice means for the plan
(a ``$cases`` table beside ``$from_action``); the collective decides which entry applies, and the plan reads it.

* The table is the founder's signed literal: the collective picks an entry, it never writes a number.
* A choice the table does not name binds nothing: the plan waits, it is never given a default.
* ``$cases`` takes plain values only (no nested handoff) and never under a protected key.
"""
from __future__ import annotations

import copy

import pytest

pytest.importorskip("scipy")
pytest.importorskip("ortools")

from greg.body import Body
from greg.pipeline import BindingError, resolve
from tests.greg_fixtures import Clock, drop, make_body, mission, signed
from tests.integration.test_greg_mind_layers_one_mission import QUORUM, SENSED, TRACK

# What each team decision means for the plan: the founder signs this table; the vote only picks an entry.
DAY_CAP = {"$from_action": {"action_id": "agree", "field": "output.choice", "type": "string"},
           "$cases": {"open": 5, "closed": 0}}
AGREED = {"check_id": "agreed", "description": "the collective step's own retained answer names a choice",
          "sensor": {"capability": "pipeline.inspect", "target": "pipeline:agree",
                     "params": {"action_id": "agree", "field": "output.choice", "type": "string"}},
          "predicate": {"op": "equals", "field": "available", "value": True}}


def _plan():
    return {"problem_id": "t:plan", "compile": {
        "geometry": {"geometry": "optimization", "consequence_class": "read_only"},
        "data": {"variables": {"day": [0, 100], "night": [0, 100]},
                 "constraints": [{"coefficients": {"day": 1, "night": 1}, "op": "<=",
                                  "rhs": {"$from_action": {"action_id": "sense", "field": "answer.agents",
                                                           "type": "integer"}}},
                                 {"coefficients": {"day": 1}, "op": "<=", "rhs": DAY_CAP}],
                 "objective": {"sense": "max", "coefficients": {"day": 3, "night": 2}},
                 "formalization_complete": True}}}


def _spec(votes):
    quorum = copy.deepcopy(QUORUM)
    for observation, choice in zip(quorum["data"]["observations"], votes):
        observation["choice"] = choice
    plan = _plan()

    def strategy(aid, params, advances):
        return {"action_id": aid, "capability": "cognition.solve", "target": "cognition:t", "params": params,
                "advances": [advances], "rationale": aid}
    planned = {"check_id": "planned", "description": "planned",
               "sensor": {"capability": "cognition.solve", "target": "cognition:t", "params": plan},
               "predicate": {"op": "equals", "field": "state", "value": "ANSWERED"}}
    return mission("m:vote", checks=[SENSED, AGREED, planned],
                   strategies=[strategy("sense", TRACK, "sensed"), strategy("agree", quorum, "agreed"),
                               strategy("plan", plan, "planned")],
                   capabilities=["cognition.solve", "pipeline.inspect"],
                   targets=("cognition:*", "pipeline:sense", "pipeline:agree"), ceiling="internal_write")


def _run(tmp_path, votes):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        for cid in ("cognition.basal_kalman", "cognition.queue_erlang", "cognition.collective"):
            drop(home, signed(key, body_id, "CAPABILITY_ATTACH", {"capability_id": cid}), name=f"a-{cid}.json")
        drop(home, signed(key, body_id, "MISSION", _spec(votes)), name="m.json")
        for _ in range(12):
            body.tick()
            clock.advance(31)
        m = body.engine.book.missions["m:vote"]
        latest = {}
        for e in body.journal.replay("mission.action"):
            p = e.payload
            if p.get("mission_id") == "m:vote" and p.get("status") == "DONE" and p.get("receipt"):
                latest[p["action_id"]] = body.journal.ledger.find(p["receipt"]).payload["result"]["output"]
        planned = [e.payload for e in body.journal.replay("mission.observed")
                   if e.payload.get("mission_id") == "m:vote" and e.payload["check_id"] == "planned"]
        plan = body.journal.ledger.find(planned[-1]["receipt"]).payload["result"]["output"] \
            if planned and planned[-1].get("receipt") else None
        return m, latest, planned, plan


@pytest.mark.parametrize("votes,cap", [(("open", "open", "open", "closed"), 5),
                                       (("closed", "closed", "closed", "open"), 0)])
def test_the_teams_choice_sets_the_plans_day_capacity_through_the_founders_table(tmp_path, votes, cap):
    m, latest, _planned, plan = _run(tmp_path, votes)
    assert m.status == "ACHIEVED", (m.status, m.blocker)
    agents = latest["sense"]["answer"]["agents"]
    choice = latest["agree"]["output"]["choice"]
    assert choice == votes[0] and latest["agree"]["output"]["quorum_crossed"]
    assert plan["state"] == "ANSWERED" and plan["result"]["solver_status"] == "OPTIMAL"
    solution = plan["result"]["solution"]
    assert solution["day"] == cap and solution["day"] + solution["night"] == agents, (choice, agents, solution)


def test_a_vote_with_no_quorum_binds_nothing_and_the_plan_is_never_given_a_default(tmp_path):
    m, latest, planned, _plan_out = _run(tmp_path, ("open", "open", "closed", "closed"))     # 2-2: no quorum
    assert m.status != "ACHIEVED"
    assert latest["agree"]["output"]["choice"] is None and not latest["agree"]["output"]["quorum_crossed"]
    assert not [p for p in planned if p["passed"]], "no plan was answered on a choice the team did not make"


# ------------------------------------------------------------------ the binding's own rules
class _Journal:
    """A producer receipt for ``agree`` whose choice is ``choice``."""

    def __init__(self, choice):
        self.choice = choice
        self.ledger = self

    def replay(self, prefix):
        event = type("E", (), {})()
        event.payload = {"mission_id": "m", "action_id": "agree", "status": "DONE", "receipt": "r"}
        event.event_id = "e"
        return [event] if prefix == "mission.action" else []

    def find(self, ref):
        record = type("R", (), {})()
        record.record_type, record.seq, record.hash = "receipt", 1, "sha256:r"
        record.payload = {"result": {"result_class": "positive", "output": {"output": {"choice": self.choice}}}}
        return record


def test_cases_map_only_a_named_choice_to_the_founders_value():
    value, provenance = resolve({"rhs": DAY_CAP}, _Journal("open"), "m")
    assert value == {"rhs": 5} and provenance[0]["case"] == "open"
    assert resolve({"rhs": DAY_CAP}, _Journal("closed"), "m")[0] == {"rhs": 0}
    with pytest.raises(BindingError, match="names no case"):
        resolve({"rhs": DAY_CAP}, _Journal("half"), "m")


@pytest.mark.parametrize("bad,why", [
    ({**DAY_CAP, "$cases": {}}, "at least one"),
    ({**DAY_CAP, "$cases": {"open": {"$from_action": DAY_CAP["$from_action"]}}}, "plain values"),
    ({**DAY_CAP, "$cases": ["open"]}, "at least one"),
    ({**DAY_CAP, "extra": 1}, "cannot modify"),
])
def test_a_malformed_case_table_is_refused(bad, why):
    with pytest.raises(BindingError, match=why):
        resolve({"rhs": bad}, _Journal("open"), "m")


def test_cases_never_set_a_protected_key():
    with pytest.raises(BindingError, match="cannot modify"):
        resolve({"max_budget_usd": DAY_CAP}, _Journal("open"), "m")
