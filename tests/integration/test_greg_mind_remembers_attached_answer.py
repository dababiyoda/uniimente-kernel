"""Founder directive of 2026-11-22, Mind item 3: "Remember what worked, what failed, and what should change the
next decision."

The one-mission test (``test_greg_mind_item3_one_mission.py``) ends with the attached ``lp.optimize`` engine's
answer: WORLD_UNVERIFIED, because the request is high-consequence. Before this change that answer could never be
scored: settlement credits ANSWERED compilations only, and a REALIZATION bound only forecasts and GREG's own
constructions. After the mission, nothing awaited a realization and competence was empty, so GREG could not learn
whether the engine's answer worked.

Now the answer is offered for realization. A signed REALIZATION reporting the realized objective settles it as that
engine's outcome on this geometry: kept within the declared tolerance is a success, short of it is a failure. The
answer is still never scored on its certificate alone. The settled counts are what the compiler's existing rules
read (``_settled_inhibition``, ``_settled_preference``, after ``SETTLED_MIN_N`` outcomes); that threshold is not
lowered here, so one mission records the memory and does not yet change a decision.

A real Body; a per-test founder key. The realized values are synthetic test inputs, not real-world outcomes.
"""
from __future__ import annotations

import pytest

pytest.importorskip("scipy")
pytest.importorskip("ortools")

from greg.body import Body
from greg.cognition import compiler, settlement
from greg.templates import compiled_question, plan_in_words
from tests.greg_fixtures import Clock, drop, make_body, mission, signed
from tests.integration.test_greg_mind_item3_one_mission import (
    GEOMETRY,
    PROGRAMME,
)
from tests.unit.test_greg_next_route import PLAN

PROMISED = 13.2


def _ticks(body, clock, n):
    for _ in range(n):
        body.tick()
        clock.advance(31)


def _run(tmp_path, realized=None, then=None, community=None, body_home=None):
    """The item-3 mission, then (optionally) one signed REALIZATION of its answer and a further step ``then(apply,
    row)``. Returns what memory holds."""
    home, key, body_id = body_home or make_body(tmp_path)[:3]
    drop(home, signed(key, body_id, "MISSION", plan_in_words(text=PLAN, auto_attach=True)), name="a-plan.json")
    params = {"problem_id": "t:remember", "compile": {"geometry": GEOMETRY, "data": PROGRAMME}}
    spec = mission("m:remember", checks=[{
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
        drop(home, signed(key, body_id, "MISSION", spec), name="b-remember.json")
        _ticks(body, clock, 6)
        assert body.engine.book.missions["m:remember"].status == "ACHIEVED"
        journal = body.journal
        before = {"awaiting": settlement.awaiting_realization(journal),
                  "outcomes": settlement.measured_outcomes(journal)}
        reply = None
        if community is not None:
            community(body, clock, next(r for r in before["awaiting"] if r.get("kind") == "objective")["receipt"])
        if realized is not None:
            row = next(r for r in before["awaiting"] if r.get("kind") == "objective")
            reply = body.apply(signed(key, body_id, "REALIZATION",
                                      {"receipt": row["receipt"], "realized": realized,
                                       "source": "sensor_observation"}))
            if then is not None:
                then(lambda kind, b: body.apply(signed(key, body_id, kind, b)), row, journal)
        return {**before, "reply": reply, "after_awaiting": settlement.awaiting_realization(journal),
                "after": settlement.measured_outcomes(journal), "counts": compiler._settled_counts(journal),
                "competence": settlement.competence(journal)}


def test_the_attached_engines_conditional_answer_is_offered_for_realization_and_unscored_until_then(tmp_path):
    memory = _run(tmp_path)
    [row] = [r for r in memory["awaiting"] if r.get("kind") == "objective"]
    assert row["method"] == "acquired.lp.optimize.scipy" and row["answer"].startswith("conditional")
    assert (row["objective"], row["sense"], row["promised"]) == ("objective", "max", pytest.approx(PROMISED))
    assert row["authority_created"] is False and row["report_with"].startswith("greg realize")
    assert memory["outcomes"] == [] and memory["competence"] == {}     # the certificate alone scores nothing


def test_a_kept_promise_is_remembered_as_what_worked(tmp_path):
    memory = _run(tmp_path, realized=13.0)              # within 5% of 13.2
    assert memory["reply"]["result"]["met"] is True
    [outcome] = memory["after"]
    assert outcome["method"] == "acquired.lp.optimize.scipy" and outcome["correct"] is True
    assert outcome["world"]["state"] == "reported" and outcome["certificate_correct"] is True
    assert memory["counts"]["acquired.lp.optimize.scipy"] == (1, 1)
    assert not [r for r in memory["after_awaiting"] if r.get("kind") == "objective"]


def test_a_broken_promise_is_remembered_as_what_failed(tmp_path):
    memory = _run(tmp_path, realized=10.0)              # short of 13.2 by more than the declared tolerance
    assert memory["reply"]["result"]["met"] is False
    [outcome] = memory["after"]
    assert outcome["correct"] is False and outcome["certificate_correct"] is True and outcome["world"]["met"] is False
    assert memory["counts"]["acquired.lp.optimize.scipy"] == (1, 0)   # what the inhibition rule reads


def test_conflicting_reports_score_nothing_until_a_signed_resolution_accepts_one(tmp_path):
    seen = {}

    def dispute_then_resolve(apply, row, journal):
        apply("REALIZATION", {"receipt": row["receipt"], "realized": 9.0, "source": "founder_reported"})
        seen["disputed"] = settlement.measured_outcomes(journal)
        seen["investigation"] = [r for r in settlement.awaiting_realization(journal)
                                 if r.get("kind") == "objective_conflict"]
        facts = [e for e in journal.replay("cognition.realization") if e.payload.get("receipt") == row["receipt"]]
        accept = next(e.event_id for e in facts if e.payload["source"] == "sensor_observation")
        apply("REALIZATION", {"receipt": row["receipt"], "resolves": [e.event_id for e in facts], "accept": accept,
                              "note": "the meter reading is the record; the founder's figure was an estimate"})

    memory = _run(tmp_path, realized=13.0, then=dispute_then_resolve)
    assert seen["disputed"] == []                       # a live conflict is scored as neither
    assert [r["world_state"] for r in seen["investigation"]] == ["disputed"]   # offered as work, not hidden
    [outcome] = memory["after"]
    assert outcome["world"]["state"] == "adjudicated" and outcome["correct"] is True
    assert memory["counts"]["acquired.lp.optimize.scipy"] == (1, 1)


def test_a_community_challenge_to_the_attached_engines_answer_is_bound_to_it_and_teaches_nothing(tmp_path):
    """Found when this branch met the community outcome claims (the line at 321f3aac): the answer is listed under its
    claim identity, but only constructed answers' receipts were mapped to one, so a claim citing this answer was
    dropped as unbound."""
    from greg.body import drop_intake
    home, key, body_id, _ = make_body(tmp_path)
    seen = {}

    def say(body, clock, receipt):
        for who in ("ana", "ben"):
            drop_intake(home, source=f"forum:{who}", channel="community",
                        content=f"{who} here. On {receipt}, objective was 4.")
        _ticks(body, clock, 3)
        seen["claims"] = settlement.community_outcome_claims(body.journal)

    memory = _run(tmp_path, body_home=(home, key, body_id), community=say)
    assert seen["claims"]["unbound_items"] == 0
    [row] = seen["claims"]["claims"]
    assert row["claimed_met"] is False and row["support_sources"] == 2 and "challenge" in row
    assert memory["after"] == [] and memory["competence"] == {}     # talk is not a realization


def _question(tmp_path, *reports):
    """``compiled_question``, GREG's own template, asks for ANSWERED. A high-consequence answer is WORLD_UNVERIFIED, so
    that check never passes and the mission closes unmet. Returns what each signed report of the objective settled."""
    home, key, body_id = make_body(tmp_path)[:3]
    drop(home, signed(key, body_id, "MISSION", plan_in_words(text=PLAN, auto_attach=True)), name="a-plan.json")
    spec = compiled_question(problem_id="remember", data=PROGRAMME, geometry=GEOMETRY)
    clock, seen = Clock(), []
    with Body(home, clock=clock) as body:
        body.boot()
        _ticks(body, clock, 3)
        drop(home, signed(key, body_id, "MISSION", spec), name="b-question.json")
        _ticks(body, clock, 8)
        assert body.engine.book.missions[spec["mission_id"]].status != "ACHIEVED"
        journal = body.journal
        assert settlement.measured_outcomes(journal) == []            # unreported: nothing, not a failure
        [row] = [r for r in settlement.awaiting_realization(journal) if r.get("kind") == "objective"]
        assert row["promised"] == pytest.approx(PROMISED)
        for realized, source in reports:
            reply = body.apply(signed(key, body_id, "REALIZATION",
                                      {"receipt": row["receipt"], "realized": realized, "source": source}))
            _ticks(body, clock, 2)
            seen.append({"met": reply["result"]["met"], "outcomes": settlement.measured_outcomes(journal),
                         "awaiting": settlement.awaiting_realization(journal),
                         "dispositions": [e.payload["disposition"]
                                          for e in journal.replay("capability.disposition_proposed")]})
    return seen


def test_a_kept_promise_is_right_though_the_missions_check_asked_for_another_state(tmp_path):
    """Found by the outside review of #498: the exact promised value was recorded as ``correct: False`` and the founder
    was asked to REPAIR the engine, because the mission's own check had asked for ANSWERED."""
    [kept] = _question(tmp_path, (PROMISED, "sensor_observation"))
    assert kept["met"] is True
    [outcome] = kept["outcomes"]
    assert outcome["correct"] is True and outcome["world"]["met"] is True
    assert outcome["realizable"] is True and outcome["check_passed"] is False                           # the check's own verdict stays on the record
    assert kept["dispositions"] == ["RETAIN"]


def test_a_broken_promise_is_wrong_and_a_dispute_is_neither_whatever_the_check_asked(tmp_path):
    broken, disputed = _question(tmp_path, (10.0, "sensor_observation"), (PROMISED, "founder_reported"))
    [outcome] = broken["outcomes"]
    assert outcome["correct"] is False and outcome["world"]["met"] is False
    assert broken["dispositions"] == ["REPAIR"]
    assert disputed["outcomes"] == []
    [conflict] = [r for r in disputed["awaiting"] if r.get("kind") == "objective_conflict"]
    assert conflict["scored_as"].startswith("neither")


@pytest.mark.parametrize("reported", [True, False])
def test_a_conditional_answer_the_founder_rejected_teaches_nothing(tmp_path, reported):
    """The founder rejects the closure that rests on the answer: a world report on it, made before, is withheld, and
    an answer not yet reported is no longer offered, since no report could settle it."""
    seen = {}

    def reject(body, clock, receipt):
        if reported:
            body.apply(signed(*seen["who"], "REALIZATION", {"receipt": receipt, "realized": 13.0,
                                                            "source": "sensor_observation"}))
            [before] = settlement.measured_outcomes(body.journal)
            assert before["correct"] is True
        [closure] = [e for e in body.journal.replay("mission.achieved") if e.payload["mission_id"] == "m:remember"]
        assert body.apply(signed(*seen["who"], "CRITIQUE", {
            "target_event_id": closure.event_id, "verdict": "reject", "evidence_type": "founder_judgment",
            "text": "the programme left out a cost"}))["status"] == "APPLIED"
        _ticks(body, clock, 2)

    home, key, body_id = make_body(tmp_path)[:3]
    seen["who"] = (key, body_id)
    memory = _run(tmp_path, body_home=(home, key, body_id), community=reject)
    assert memory["after"] == [] and memory["competence"] == {} and memory["counts"] == {}
    assert not [r for r in memory["after_awaiting"] if r.get("claim")]
