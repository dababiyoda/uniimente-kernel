"""Founder directive of 2026-11-22, Mind item 3: "GREG should turn a plain-English goal into a plan" and "Make those
layers useful on the same mission."

Before this change a plan in words took only numbers as limits, so a plan whose limits come from sensing or a
collective needed a second, hand-structured mission. Now a limit may name an input the founder declares beside the
words: ``day + night <= agents.`` is bound to a basal tracker's sensed agents, ``day at most site.`` to a quorum's
choice read through the founder's table of what each choice means. One signed words mission senses, votes, acquires
the LP engine it lacks, and plans. A real Body; a per-test founder key.
"""
from __future__ import annotations

import copy

import pytest

pytest.importorskip("scipy")

from greg.body import Body
from greg.templates import plan_in_words, read_plan_words
from tests.greg_fixtures import Clock, drop, make_body, signed
from tests.integration.test_greg_mind_layers_one_mission import QUORUM, TRACK

WORDS = "Maximize 3 day + 2 night. day + night <= agents. day at most site."


def _inputs(votes=None):
    quorum = copy.deepcopy(QUORUM)
    for observation, choice in zip(quorum["data"]["observations"], votes or ()):
        observation["choice"] = choice
    return {"agents": {"step": {"capability": "cognition.solve", "target": "cognition:sense", "params": TRACK},
                       "field": "answer.agents", "type": "integer"},
            "site": {"step": {"capability": "cognition.solve", "target": "cognition:vote", "params": quorum},
                     "field": "output.choice", "type": "string", "cases": {"open": 4.2, "closed": 0}}}


def _run(tmp_path, votes, ticks=14):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    spec = plan_in_words(text=WORDS, inputs=_inputs(votes), auto_attach=True)
    with Body(home, clock=clock) as body:
        body.boot()
        for cid in ("cognition.basal_kalman", "cognition.queue_erlang", "cognition.collective"):
            drop(home, signed(key, body_id, "CAPABILITY_ATTACH", {"capability_id": cid}), name=f"a-{cid}.json")
        drop(home, signed(key, body_id, "MISSION", spec), name="b-words.json")
        for _ in range(ticks):
            body.tick()
            clock.advance(31)
        m = body.engine.book.missions[spec["mission_id"]]
        out = {}
        for e in body.journal.replay("mission.action"):
            p = e.payload
            if p.get("mission_id") == m.mission_id and p.get("status") == "DONE" and p.get("receipt"):
                out[p["action_id"]] = body.journal.ledger.find(p["receipt"]).payload["result"]["output"]
        seen = [e.payload for e in body.journal.replay("mission.observed")
                if e.payload.get("mission_id") == m.mission_id and e.payload["check_id"] == "certified-plan"
                and e.payload.get("receipt")]
        if seen:
            out["plan"] = body.journal.ledger.find(seen[-1]["receipt"]).payload["result"]["output"]
        routes = [(e.payload["route"], e.payload["result"]) for e in body.journal.replay("genesis.route")]
        return m, out, routes


@pytest.mark.parametrize("votes,day", [(("open", "open", "open", "closed"), 4.2),
                                       (("closed", "closed", "closed", "open"), 0)])
def test_one_words_mission_senses_votes_acquires_and_plans(tmp_path, votes, day):
    m, out, routes = _run(tmp_path, votes)
    assert m.status == "ACHIEVED", (m.status, m.blocker)
    assert ("installed_package", "acquired") in routes                 # the LP engine was acquired, not present
    agents = out["in-agents"]["answer"]["agents"]
    assert out["in-agents"]["state"] == "ANSWERED" and agents > 5
    assert out["in-site"]["output"]["choice"] == votes[0]
    plan = out["plan"]
    assert plan["certified"] is True and plan["authority_created"] is False
    assert plan["objective"] == pytest.approx(3 * day + 2 * (agents - day))


def test_a_vote_with_no_quorum_leaves_the_plan_unsolved(tmp_path):
    m, out, _ = _run(tmp_path, ("open", "open", "closed", "closed"), ticks=8)   # 2-2: no quorum, no choice
    assert m.status != "ACHIEVED" and "plan" not in out


def test_the_words_name_only_declared_inputs():
    assert read_plan_words(WORDS, inputs={"agents", "site"})["constraints"][0]["rhs"] == {"$input": "agents"}
    with pytest.raises(ValueError, match="could not read"):
        read_plan_words(WORDS)                                           # undeclared names are unread, as before
    with pytest.raises(ValueError, match="both a quantity"):
        read_plan_words("Maximize agents. agents <= site.", inputs={"agents", "site"})


@pytest.mark.parametrize("change,why", [
    (lambda i: i.pop("site"), "could not read"),
    (lambda i: i.__setitem__("spare", i["agents"]), "no limit names"),
    (lambda i: i["site"].pop("cases"), "needs the founder's cases"),
    (lambda i: i["agents"].__setitem__("cases", {"a": 1}), "only a string input"),
    (lambda i: i["site"]["cases"].__setitem__("open", "lots"), "to a number"),
    (lambda i: i["agents"]["step"].__setitem__("capability", "fs.write"), "cognition capability"),
    (lambda i: i["agents"]["step"].__setitem__("target", "workspace:x"), "cognition capability"),
])
def test_a_malformed_input_is_refused_before_signing(change, why):
    inputs = _inputs()
    change(inputs)
    with pytest.raises(ValueError, match=why):
        plan_in_words(text=WORDS, inputs=inputs)


def test_a_plan_without_inputs_is_unchanged():
    spec = plan_in_words(text="Maximize 40 chairs + 30 tables. 2 chairs + 3 tables <= 120.")
    assert [s["action_id"] for s in spec["strategies"]] == ["solve"]
    assert spec["light_cone"]["capabilities"] == ["acquired.lp.optimize.*"]
