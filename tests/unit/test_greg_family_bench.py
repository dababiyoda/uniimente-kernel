"""P5 native benchmark per family: the recorded run, and proof the benchmark rejects wrong answers."""
from __future__ import annotations

import json
import random

import pytest

pytest.importorskip("z3")
pytest.importorskip("ortools")

from greg.cognition import family_bench as fb  # noqa: E402
from greg.cognition.benchmark import perturbations  # noqa: E402
from greg.cognition.cortex import reason, registry_view  # noqa: E402

EVIDENCE = fb.ROOT / "tests" / "evidence" / "greg-family-bench-2026-12-15" / "results.json"


def first_answered(family):
    rng = random.Random(f"{fb.SEED}:{family}")
    for i in range(fb.N):
        op, data, expected = fb.FAMILIES[family][0](rng, i)
        if "abstain" not in expected and not (family == "collective" and not expected["crossed"]):
            return op, data, expected
    raise AssertionError(f"no answered case for {family}")


def test_the_recorded_run_answered_every_family_correctly_within_declared_limits():
    result = json.loads(EVIDENCE.read_text())
    assert result["all_correct"] and set(result["families"]) == set(fb.FAMILIES) == set(fb.LIMITS)
    for family, row in result["families"].items():
        assert row["correct"] == row["n"] == fb.N and row["failures"] == [], family
        assert row["declared_limits"] == fb.LIMITS[family]


def test_generation_is_seeded_and_reproducible():
    for family, (gen, _) in fb.FAMILIES.items():
        a = [gen(random.Random(f"{fb.SEED}:{family}"), i)[1] for i in range(3)]
        b = [gen(random.Random(f"{fb.SEED}:{family}"), i)[1] for i in range(3)]
        assert a == b, family


@pytest.mark.parametrize("family", sorted(fb.FAMILIES))
def test_a_corrupted_answer_is_judged_wrong_in_every_family(family):
    op, data, expected = first_answered(family)
    receipt = reason({"problem_id": f"teeth:{family}", "operation": op, "data": data}, registry=registry_view())
    assert fb.judge(family, expected, receipt), family
    accepted = [path for path, corrupted in perturbations(receipt["output"])
                if fb.judge(family, expected, {**receipt, "output": corrupted})]
    assert accepted == [], (family, accepted)
    assert not fb.judge(family, expected, {**receipt, "abstention_state": "ABSTAIN"})
    assert not fb.judge(family, expected, {**receipt, "evaluator_result": {"verdict": "REFUTED"}})


def test_an_expected_abstention_must_be_the_right_one():
    rng = random.Random(f"{fb.SEED}:causal")
    case = next(fb.FAMILIES["causal"][0](rng, i) for i in range(fb.N) if i % 3 == 0)
    receipt = reason({"problem_id": "teeth:abstain", "operation": case[0], "data": case[1]}, registry=registry_view())
    assert fb.judge("causal", case[2], receipt)
    assert not fb.judge("causal", case[2], {**receipt, "abstention_state": "NONE"})


def test_a_feasible_but_suboptimal_assignment_under_a_correct_claimed_optimum_is_wrong():
    rng = random.Random(f"{fb.SEED}:optimization")
    for i in range(fb.N):
        op, data, exp = fb.FAMILIES["optimization"][0](rng, i)
        if exp["best"] is None:
            continue
        names = list(exp["variables"])
        points = [p for p in fb._points(exp["variables"]) if fb._ok(p, exp["constraints"])]
        worse = [p for p in points if sum(exp["objective"][n] * p[n] for n in names) != exp["best"]]
        if worse:
            out = {"solver_status": "OPTIMAL", "objective_value": exp["best"], "solution": worse[0]}
            assert not fb.FAMILIES["optimization"][1](out, exp)
            best = next(p for p in points if p not in worse)
            assert fb.FAMILIES["optimization"][1]({**out, "solution": best}, exp)
            return
    raise AssertionError("no feasible problem with a suboptimal point")
