"""Founder directive of 2026-11-22, Mind item 3 ("turn a plain-English goal into a plan", "Make those layers useful on
the same mission") and item 1 ("Ask one precise question").

#494 let code bind a plan's limit to a sensed count or a collective's choice; the founder's own words could not: a
sentence saying where a number comes from was unread, which stopped the plan. Now the controlled language declares it:
``agents is measured at 41, 43, 40, 42 with noise 2.`` (basal: a tracker with declared noise) and ``site is voted open
by ana (door), ben (camera) and closed by dee (phone).`` (collective: a quorum under the founder's own rule). A real
Body; a per-test founder key.
"""
from __future__ import annotations

import pytest

pytest.importorskip("scipy")

from greg import planner
from greg.capabilities import CapabilityRegistry
from greg.pipeline import BindingError, resolve
from greg.templates import plan_in_words
from tests.integration.test_greg_plan_words_challenged import _run

GOAL = "Maximize 3 day + 2 night. day + night <= agents. day at most site. "
MEASURED = "agents is measured at 41, 43, 40, 42 with noise 2. "
VOTE = "site is voted open by ana (door), ben (camera), cy (badge) and closed by dee (phone). "
RULE = "site needs 3 voters and 70% agreement. "
MEANS = "site means 4.5 when open and 0 when closed. "
ATTACH = ("cognition.basal_kalman", "cognition.collective")


def _ctx():
    return planner.PlannerContext(read_roots=(), capabilities=CapabilityRegistry().inventory(), repositories={})


def _route(text):
    return planner.template_route(text, _ctx())


def _question(text):
    proposal = _route(text)
    assert proposal["status"] == "NEEDS_INPUT", proposal
    [question] = proposal["questions"]
    return question


@pytest.mark.parametrize("vote,site", [
    (VOTE, 4.5),
    ("site is voted open by dee (phone) and closed by ana (door), ben (camera), cy (badge). ", 0)])
def test_the_founders_words_measure_vote_and_plan_on_one_mission(tmp_path, vote, site):
    proposal = _route(GOAL + MEASURED + vote + RULE + MEANS)
    assert proposal["status"] == "PROPOSED", proposal
    spec = {**proposal["spec"], "auto_attach": {"max_consequence_class": "read_only"}}
    m, seen = _run(tmp_path, spec, attach=ATTACH)
    assert m.status == "ACHIEVED", (m.status, m.blocker)
    agents, plan = seen["input-agents"]["value"], seen["certified-plan"]
    assert 39 < agents < 44
    assert plan["certified"] is True
    assert plan["objective"] == pytest.approx(3 * site + 2 * (agents - site))


def test_a_split_vote_leaves_the_plan_unsolved(tmp_path):
    split = "site is voted open by ana (door), ben (camera) and closed by cy (badge), dee (phone). "
    spec = {**_route(GOAL + MEASURED + split + RULE + MEANS)["spec"],
            "auto_attach": {"max_consequence_class": "read_only"}}
    m, seen = _run(tmp_path, spec, attach=ATTACH, ticks=8)
    assert m.status != "ACHIEVED" and "certified-plan" not in seen


def test_readings_that_contradict_their_stated_noise_leave_the_plan_unsolved(tmp_path):
    wild = "agents is measured at 41, 90, 3, 77, 12 with noise 0.5. "
    spec = {**_route("Maximize 3 day. day <= agents. " + wild)["spec"],
            "auto_attach": {"max_consequence_class": "read_only"}}
    m, seen = _run(tmp_path, spec, attach=ATTACH, ticks=8)
    assert m.status != "ACHIEVED" and "certified-plan" not in seen


def test_the_words_say_the_same_as_the_declared_inputs_and_can_be_challenged():
    spec = plan_in_words(text=GOAL + MEASURED + VOTE + RULE + MEANS + "day between 0 and 100. night between 0 and 100. "
                                                                    "Challenge it as a financial plan.")
    steps = {s["action_id"]: s for s in spec["strategies"]}
    assert set(steps) == {"in-agents", "in-site", "solve", "challenge"}
    assert steps["in-agents"]["params"]["data"]["r"] == 4.0                    # noise is a standard deviation
    vote = steps["in-site"]["params"]["data"]
    assert (vote["minimum_independent"], vote["threshold"]) == (3, 0.7)
    assert [(o["observer_id"], o["independence_group"], o["choice"]) for o in vote["observations"]][-1] == \
        ("dee", "phone", "closed")
    assert spec["light_cone"]["max_consequence_class"] == "read_only"


@pytest.mark.parametrize("text,asks", [
    (GOAL + "agents is measured at 41, 43, 40, 42. " + VOTE + RULE + MEANS, "with noise"),
    (GOAL + "agents is measured at 41, 43 with noise 2. " + VOTE + RULE + MEANS, "at least 3"),
    (GOAL + MEASURED + VOTE + MEANS, "site needs"),
    (GOAL + MEASURED + VOTE + RULE, "site means"),
    (GOAL + MEASURED + VOTE + RULE + "site means 4.5 when open. ", "closed"),
    (GOAL + MEASURED + VOTE.replace("ana (door)", "ana") + RULE + MEANS, "ana"),
    (GOAL + MEASURED + VOTE.replace("(camera)", "(door)") + RULE + MEANS, "door"),
    (GOAL + MEASURED + VOTE.replace("ben (camera)", "ana (camera)") + RULE + MEANS, "ana"),
    (GOAL + MEASURED + MEASURED + VOTE + RULE + MEANS, "once"),
    (GOAL + MEASURED + VOTE + RULE + MEANS + "spare is measured at 1, 2, 3 with noise 1. ", "no limit names"),
    (GOAL + MEASURED + RULE + MEANS, "not how it was voted"),
])
def test_what_the_words_leave_out_is_asked_never_assumed(text, asks):
    assert asks in _question(text)


def test_the_proposal_says_what_the_numbers_are():
    notes = " ".join(_route(GOAL + MEASURED + VOTE + RULE + MEANS)["notes"])
    assert "best estimate" in notes and "not a safe lower bound" in notes
    assert "independen" in notes


def test_a_plan_that_declares_nothing_is_unchanged():
    text = "Maximize 40 chairs + 30 tables. 2 chairs + 3 tables <= 120."
    assert [s["action_id"] for s in plan_in_words(text=text)["strategies"]] == ["solve"]


class _Journal:
    """One retained positive receipt whose output holds a list."""
    def __init__(self, output):
        record = type("R", (), {"record_type": "receipt", "seq": 1, "hash": "h",
                                "payload": {"result": {"result_class": "positive", "output": output}}})()
        self.event = type("E", (), {"event_id": "e", "payload": {"mission_id": "m", "action_id": "a", "status": "DONE",
                                                                 "receipt": "h"}})()
        self.ledger = type("L", (), {"find": staticmethod(lambda _h: record)})()

    def replay(self, _kind):
        return [self.event]


def test_a_handoff_reads_a_list_item_by_index_and_nothing_past_the_end():
    def read(field):
        return resolve({"$from_action": {"action_id": "a", "field": field, "type": "number"}},
                       _Journal({"positions": [1.5, 2.5]}), "m")[0]
    assert read("positions.1") == 2.5
    for bad in ("positions.2", "positions.-1", "positions.last"):
        with pytest.raises(BindingError, match="missing the declared field"):
            read(bad)
