"""SG-B30: metaconsensus keeps each answer in its epistemic jurisdiction and never majority-votes truth."""
from __future__ import annotations

from greg.cognition.cortex import reason, registry_view
from greg.cognition.verification import metaconsensus


def _r(expr, pid="q"):
    return reason({"problem_id": pid, "operation": "calculate", "data": {"expression": expr}}, registry=registry_view())


def test_a_legal_or_normative_receipt_sends_the_whole_set_to_human_review():
    a = _r("1+1")
    legal = {**_r("2+2", "q-legal"), "epistemic_class": "legal"}
    out = metaconsensus([a, legal])
    assert out["state"] == "HUMAN_REVIEW_REQUIRED" and set(out["jurisdictions"]) == {a["epistemic_class"], "legal"}
    assert out["authority_created"] is False


def test_three_agreeing_answers_do_not_outvote_one_dissent_on_the_same_question():
    agree = [_r("1+1") for _ in range(3)]
    dissent = {**_r("1+2"), "problem_id": "q"}
    out = metaconsensus([*agree, dissent])
    assert out["state"] == "CONFLICT" and out["conflicting_questions"] == [{"problem_id": "q", "epistemic_class": agree[0]["epistemic_class"]}]


def test_different_questions_never_dominate_each_other():
    out = metaconsensus([_r("1+1", "q1"), _r("5*5", "q2")])
    assert out["state"] == "RECOMMENDATION_ONLY"
    assert all(q["dominance"] == "not inferred across different questions or classes" for q in out["questions"])
