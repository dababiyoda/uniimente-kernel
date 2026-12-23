"""Founder directive of 2026-11-22, Mind item 3 ("challenge its best answer") and item 1 ("Ask one precise question,
then continue the parts that can move independently").

#495 gave ``plan_in_words`` a ``challenge`` argument, but the founder's own words could not reach it: the planner's
words route called ``plan_in_words(text=...)`` with no challenge, and a sentence asking for one was unread, which
stopped the plan. Now a sentence in the controlled language asks for it, naming the plan's stakes:
``Challenge it as a financial plan.`` Without stated stakes GREG asks which, instead of assuming them. A real Body;
a per-test founder key.
"""
from __future__ import annotations

import pytest

pytest.importorskip("scipy")

from greg import planner
from greg.capabilities import CapabilityRegistry
from greg.templates import plan_in_words
from tests.integration.test_greg_plan_words_challenged import _objective, _run

PLAN = ("Maximize 40 chairs + 30 tables. 2 chairs + 3 tables <= 120. 4 chairs + 2 tables at most 160. "
        "chairs between 0 and 100. tables between 0 and 100.")


def _ctx():
    return planner.PlannerContext(read_roots=(), capabilities=CapabilityRegistry().inventory(), repositories={})


def test_the_founders_words_ask_for_a_challenge_and_the_mission_runs_it(tmp_path):
    proposal = planner.template_route(PLAN + " Challenge it as a financial plan.", _ctx())
    assert proposal["status"] == "PROPOSED", proposal
    spec = proposal["spec"]
    assert [c["check_id"] for c in spec["success_checks"]] == ["certified-plan", "challenged"]
    geometry = spec["strategies"][-1]["params"]["compile"]["geometry"]
    assert geometry["consequence_class"] == "financial"
    assert any("challenge" in n for n in proposal["notes"]), proposal["notes"]
    spec["auto_attach"] = {"max_consequence_class": "read_only"}
    m, seen = _run(tmp_path, spec, attach=())
    assert m.status == "ACHIEVED", (m.status, m.blocker)
    assert seen["certified-plan"]["objective"] == pytest.approx(1800)
    assert _objective(seen["challenged"]) == pytest.approx(1800)
    assert seen["challenged"]["sensitivity"]["decision_hinges_on"]


@pytest.mark.parametrize("sentence, stakes", [
    ("Challenge it as a financial plan.", "financial"),
    ("Challenge the plan as an irreversible decision.", "irreversible"),
    ("challenge this plan as an external contact plan.", "external_contact"),
])
def test_the_sentence_names_the_stakes_and_is_the_same_mission_as_the_argument(sentence, stakes):
    from_words = plan_in_words(text=PLAN + " " + sentence)
    from_argument = plan_in_words(text=PLAN, challenge=True, stakes=stakes)
    assert from_words["mission_id"] == from_argument["mission_id"]
    assert from_words["success_checks"] == from_argument["success_checks"]
    assert from_words["founder_expression"] == PLAN + " " + sentence


def test_without_stakes_greg_asks_one_precise_question():
    proposal = planner.template_route(PLAN + " Challenge it.", _ctx())
    assert proposal["status"] == "NEEDS_INPUT", proposal
    [question] = proposal["questions"]
    assert "financial" in question and "irreversible" in question and "Challenge it as a" in question


def test_a_low_stakes_challenge_and_an_unbounded_quantity_are_refused_with_the_reason():
    low = planner.template_route(PLAN + " Challenge it as a read only plan.", _ctx())
    assert low["status"] == "NEEDS_INPUT" and "does not re-run" in low["questions"][0]
    unbounded = planner.template_route("Maximize 3 x + 2 y. x + y <= 4. Challenge it as a financial plan.", _ctx())
    assert unbounded["status"] == "NEEDS_INPUT" and "range" in unbounded["questions"][0]


def test_a_plan_that_asks_for_no_challenge_is_unchanged():
    def timeless(spec):
        return {**spec, "light_cone": {k: v for k, v in spec["light_cone"].items() if k != "horizon"}}
    assert timeless(plan_in_words(text=PLAN)) == timeless(plan_in_words(text=PLAN, challenge=False))
    assert "challenged" not in [c["check_id"] for c in plan_in_words(text=PLAN)["success_checks"]]


def test_a_challenge_sentence_given_twice_or_with_the_argument_disagreeing_is_refused():
    with pytest.raises(ValueError, match="once"):
        plan_in_words(text=PLAN + " Challenge it as a financial plan. Challenge it as an irreversible plan.")
    with pytest.raises(ValueError, match="stakes"):
        plan_in_words(text=PLAN + " Challenge it as a financial plan.", challenge=True, stakes="irreversible")


def test_a_decimal_is_not_the_end_of_a_sentence():
    """At db10f276 the reader split "4.5" into "4." and "5", so every challenged plan holding a decimal was refused."""
    plan = "Maximize 2.5 x + 1.25 y. x + y <= 4.5. x between 0 and 3.5. y between 0 and 9."
    asked = plan_in_words(text=plan + "\nChallenge it as a financial plan.")
    assert asked["mission_id"] == plan_in_words(text=plan, challenge=True)["mission_id"]
    assert asked["strategies"][0]["params"]["constraints"][0]["rhs"] == 4.5
