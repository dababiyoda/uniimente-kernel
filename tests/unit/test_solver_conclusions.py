"""What the formal engines may conclude (founder directive 2026-12-23, section 6): nothing follows from constraints that
contradict each other, a rounded value is shown as rounded, and input is refused rather than reshaped."""
import time
from types import SimpleNamespace

import pytest

pytest.importorskip("z3")
pytest.importorskip("ortools")

from cortex.contracts import ResourceLimits
from cortex.organs import cpsat, formal, formal_eval
from cortex.routing import Cortex
from greg.cognition import verification
from greg.cognition.genomes import formal_b

BOTH = pytest.mark.parametrize("engine", [formal.FormalOrgan, cpsat.CpSatOrgan])
SEVEN = {"kind": "entailment", "property": ["=", "x", 7]}
CONTRADICTION = [[">", "x", 5], ["<", "x", 3]]


def model(sort, lo, hi, constraints, query=None, **more):
    return {"requirement": "r", "variables": [{"name": "x", "sort": sort, "lo": lo, "hi": hi}],
            "obligations": [{"id": "o", "text": "t"}],
            "constraints": [{"id": f"c{i}", "covers": ["o"], "expr": e} for i, e in enumerate(constraints)],
            "query": query or {"kind": "feasibility"}, **more}


def run(engine, m, calls=64):
    return engine().run(SimpleNamespace(payload={"formal_model": m}),
                        SimpleNamespace(resource_limits=ResourceLimits(max_solver_calls=calls)),
                        SimpleNamespace(max_latency_s=20))


@BOTH
def test_contradictory_constraints_guarantee_nothing(engine):
    r = run(engine, model("int", 0, 10, CONTRADICTION, SEVEN))
    assert (r.state, r.answer) == ("CONTESTED", None)
    assert r.proof["solver"]["premise_consistency"] == "contradictory"
    assert any("contradict each other (core ['c0', 'c1'])" in n for n in r.notes)


def test_two_engines_do_not_confirm_a_guarantee_that_is_empty():
    receipt = Cortex().run({"problem_id": "p", "question": "does it follow?",
                            "payload": {"formal_model": model("int", 0, 10, CONTRADICTION, SEVEN)}})
    assert receipt["disposition"]["kind"] == "handoff" and receipt["outcome"]["reasons"] == ["CONTRADICTION"]
    assert "contradict each other" in receipt["accountability"]["strongest_counterargument"]["detail"]
    assert "confirmed_by" not in str(receipt)


@BOTH
def test_a_real_guarantee_says_how_its_premises_were_shown_to_hold(engine):
    m = model("int", 0, 10, [[">=", "x", 7], ["<=", "x", 7]], SEVEN)
    r = run(engine, m)
    assert r.state == "OK" and r.answer["entailed"] is True
    assert r.proof["solver"]["premise_consistency"] in ("SAT", "OPTIMAL", "FEASIBLE")
    spent = r.expenditure.solver_calls
    seen = run(engine, {**m, "witnesses": {"satisfying": [{"x": 7}]}})
    assert seen.proof["solver"]["premise_consistency"] == "a satisfying witness"
    short = run(engine, m, calls=spent - 1)               # one solve short: the guarantee stands, with its doubt
    assert short.answer["entailed"] is True
    assert short.proof["solver"]["premise_consistency"] == "not established"
    assert any("not established (solver-call budget)" in n for n in short.notes)


@BOTH
@pytest.mark.parametrize("sort,lo,hi", [("int", 5, 3), ("int", 0.5, 0.9), ("int", float("nan"), 3), ("int", "0", 3)])
def test_a_range_that_holds_no_value_is_refused_as_input(engine, sort, lo, hi):
    r = run(engine, model(sort, lo, hi, [[">=", "x", 0]]))
    assert (r.state, r.answer) == ("MALFORMED_INPUT", None) and "x: " in r.notes[0]


def test_fractional_limits_of_a_whole_number_are_not_widened():
    lowest = {"kind": "optimize", "sense": "minimize", "objective": "x"}
    for engine in (formal.FormalOrgan, cpsat.CpSatOrgan):
        r = run(engine, model("int", 0.5, 4.5, [[">=", "x", 0]], lowest))
        assert r.state == "OK" and r.answer["objective"] == 1


@BOTH
@pytest.mark.parametrize("sort,value", [("int", 2.5), ("int", True), ("bool", "false"), ("bool", 1)])
def test_a_witness_is_never_rounded_or_cast(engine, sort, value):
    m = model(sort, 0, 10, [["<=", "x", 2]] if sort == "int" else [["=", "x", True]],
              witnesses={"satisfying": [{"x": value}]})
    r = run(engine, m)
    assert r.state == "MALFORMED_INPUT" and f"witness value {value!r}" in r.notes[0]


def test_a_rounded_value_is_marked_and_its_exact_value_kept():
    third = run(formal.FormalOrgan, model("real", 0, 1, [["=", ["*", 3, "x"], 1]]))
    assert third.proof["solver"]["exact"] == {"x": "1/3"} and "shown rounded: x" in third.uncertainty
    best = run(formal.FormalOrgan, model("real", 0, 1, [["<=", ["*", 3, "x"], 1]],
                                         {"kind": "optimize", "sense": "maximize", "objective": "x"}))
    assert best.proof["solver"]["exact"] == {"x": "1/3", "objective": "1/3"}
    assert best.proof["solver"]["certificate"].endswith("> 1/3")
    root = run(formal.FormalOrgan, model("real", 0, 2, [["=", ["*", "x", "x"], 2]]))
    assert "root-obj" in root.proof["solver"]["exact"]["x"]
    counter = run(formal.FormalOrgan, model("real", 0, 1, [["=", ["*", 3, "x"], 1]],
                                            {"kind": "entailment", "property": ["=", "x", 0]}))
    assert counter.answer["entailed"] is False and counter.proof["solver"]["exact"] == {"x": "1/3"}
    tenth = run(formal.FormalOrgan, model("real", 0, 1, [["=", ["*", 10, "x"], 1]]))
    assert tenth.answer["model"] == {"x": 0.1} and "rounded" not in tenth.uncertainty


def test_the_exact_value_satisfies_what_the_rounded_one_only_nearly_does():
    m = model("real", 0, 1, [["=", ["*", 3, "x"], 1]])
    spec, r = formal.Spec(m), run(formal.FormalOrgan, m)
    assert formal_eval.check_assignment(spec, r.proof["solver"]["exact"])["holds"]


def test_numbers_an_engine_cannot_hold_are_an_answer_or_a_stated_limit_never_a_crash():
    huge = run(formal.FormalOrgan, model("real", None, None, [["=", "x", 10 ** 400]]))
    assert huge.state == "OK" and huge.answer["model"]["x"] == str(10 ** 400)
    for m in (model("int", 0, 10 ** 20, [["=", "x", 5]]), model("int", 0, 10, [["<=", "x", 10 ** 20]])):
        assert run(cpsat.CpSatOrgan, m).state == "MALFORMED_INPUT"
        assert any("64-bit" in why for why in cpsat.unsupported(m))
        assert run(formal.FormalOrgan, m).answer["feasible"] is True


@pytest.mark.parametrize("premises,goal,said", [
    ([["p"], ["~p"]], [["q"]], True), ([["p"], ["~p", "q"]], [["q"]], False), ([["p"], ["~p"]], [[]], False)])
def test_a_proof_from_contradictory_premises_is_verified_and_called_empty(premises, goal, said):
    data = {"premise_clauses": premises, "goal_clauses": goal}
    out = formal_b.prove_solve(data, {"seconds": 5})
    assert out["output"]["verdict"] == "PROVED"
    assert any("premises contradict each other" in n for n in verification.empty_proof(data, out["output"])) is said


def test_an_unanswered_consistency_question_is_said(monkeypatch):
    monkeypatch.setattr(formal_b, "_z3_entailment", lambda *a: ([None], None))
    data = {"premise_clauses": [["p"]], "goal_clauses": [["p"]]}
    [note] = verification.empty_proof(data, {"verdict": "PROVED"})
    assert "not established" in note
    monkeypatch.undo()
    assert verification.empty_proof(data, {"verdict": "PROVED"}) == []
    [late] = verification.empty_proof(data, {"verdict": "PROVED"}, deadline=time.monotonic())
    assert "not established" in late
