"""When the selected cognition route refuses the inputs, the next competent route answers (Mind item 1, last clause).

Founder directive of 2026-11-22, item 1: "If one route fails, try the next competent route within budget."

Reproduced on the integration line at 6cc647ac: a compile request for a continuous linear programme (a fractional
coefficient) selects ``cognition.optimization``, which takes integer CP-SAT models only and answers
``MODEL_INVALID``; the compile abstained. Capability Genesis's catalogue already holds the competent route for it,
``lp.optimize`` (SciPy HiGHS or OR-Tools GLOP under GREG's own duality certificate), which a signed plan mission
forms and attaches, but the compiler consulted formed mechanisms only when no catalogued method fit at all.

Now, when the selected method refuses the inputs as outside its domain, the compiler tries the founder-attached
formed mechanism for that geometry, records the route it left and why, and answers only on GREG's certificate.
A refuted or uncertain answer is never retried on another route, and nothing is formed or attached by this path.
"""
from __future__ import annotations

import pytest

pytest.importorskip("scipy")
pytest.importorskip("ortools")

from greg.body import Body  # noqa: E402
from greg.cognition import compiler  # noqa: E402
from greg.templates import plan_in_words  # noqa: E402
from tests.greg_fixtures import Clock, drop, make_body, mission, signed  # noqa: E402

PLAN = "Maximize 40 chairs + 30 tables. 2 chairs + 3 tables <= 120. 4 chairs + 2 tables at most 160."
# max 2x + 1.25y  s.t.  1.5x + y <= 7.5,  x, y in [0, 10]: optimum x = 5, y = 0, value 10
CONTINUOUS = {"variables": {"x": [0, 10], "y": [0, 10]},
              "constraints": [{"coefficients": {"x": 1.5, "y": 1}, "op": "<=", "rhs": 7.5}],
              "objective": {"sense": "max", "coefficients": {"x": 2, "y": 1.25}}}
INTEGER = {"variables": {"x": [0, 10], "y": [0, 10]},
           "constraints": [{"coefficients": {"x": 3, "y": 2}, "op": "<=", "rhs": 12}],
           "objective": {"sense": "max", "coefficients": {"x": 2, "y": 1}}}


def _ticks(body, clock, n):
    for _ in range(n):
        body.tick()
        clock.advance(31)


def _compile_on_body(tmp_path, data, *, form=True, patch=None):
    """A real Body: optionally a signed plan mission that forms and attaches lp.optimize, then a signed mission
    whose cognition step compiles ``data``. Returns the compile receipt the cognition step produced."""
    home, key, body_id, _ = make_body(tmp_path)
    if form:
        drop(home, signed(key, body_id, "MISSION", plan_in_words(text=PLAN, auto_attach=True)), name="a-plan.json")
    params = {"problem_id": "t:route", "compile": {"geometry": {"geometry": "optimization"}, "data": data}}
    spec = mission("m:route", checks=[{
        "check_id": "answered", "description": "the programme is answered",
        "sensor": {"capability": "cognition.solve", "target": "cognition:t", "params": params},
        "predicate": {"op": "equals", "field": "state", "value": "ANSWERED"}}],
        strategies=[{"action_id": "solve", "capability": "cognition.solve", "target": "cognition:t",
                     "params": params, "advances": ["answered"], "rationale": "answer"}],
        capabilities=["cognition.solve"], targets=("cognition:*",), ceiling="internal_write")
    clock = Clock()
    with Body(home, clock=clock) as body:
        if patch:
            patch(body)
        body.boot()
        _ticks(body, clock, 3)                       # the plan mission forms and attaches lp.optimize
        drop(home, signed(key, body_id, "MISSION", spec), name="b-route.json")
        _ticks(body, clock, 3)
        receipts = [r.payload["result"]["output"] for r in body.ledger.by_type("receipt")
                    if isinstance(r.payload["result"].get("output"), dict)
                    and r.payload["result"]["output"].get("problem_id") == "t:route"]
        status = body.engine.book.missions["m:route"].status
        attached = [cid for cid, st in body.registry.state.items() if st == "ATTACHED" and "lp" in cid]
    return receipts[-1], status, attached


def test_a_continuous_programme_the_integer_route_refuses_is_answered_by_the_attached_lp_engine(tmp_path):
    r, status, attached = _compile_on_body(tmp_path, CONTINUOUS)
    assert attached, "the plan mission formed and attached an lp.optimize engine"
    assert r["state"] == "ANSWERED" and status == "ACHIEVED"
    assert r["method_or_composition_selected"] in attached
    assert r["selection_level"] == "formed_by_capability_genesis"
    [tried] = r["routes_tried"]
    assert tried["method"] == "cognition.optimization" and tried["why"][0].startswith("MODEL_INVALID")
    assert tried["receipt_id"] in r["intermediate_receipts"]          # the refused route's receipt is kept
    assert r["result"]["certified"] is True and r["result"]["objective"] == pytest.approx(10)
    assert "refused these inputs" in r["selected_receipt"]["method_selection_reason"]
    assert r["authority_created"] is False


def test_an_integer_programme_still_runs_on_the_catalogued_route(tmp_path):
    r, status, _ = _compile_on_body(tmp_path, INTEGER)
    assert r["method_or_composition_selected"] == "cognition.optimization" and "routes_tried" not in r


def test_without_an_attached_engine_the_refusal_is_recorded_and_nothing_is_formed_by_the_compile(tmp_path):
    r, status, attached = _compile_on_body(tmp_path, CONTINUOUS, form=False)
    assert attached == [] and r["state"] == "ABSTAIN" and status != "ACHIEVED"
    assert r["method_or_composition_selected"] == "cognition.optimization"
    assert r["routes_tried"][0]["why"][0].startswith("MODEL_INVALID")


@pytest.mark.parametrize("inner, expected", [
    ({"abstention_state": "ABSTAIN", "missing_information": ["MODEL_INVALID: integer required"]}, True),
    ({"abstention_state": "ABSTAIN", "missing_information": ["MODEL_INVALID: x", "UNKNOWN: solver"]}, False),
    ({"abstention_state": "REFUTED", "missing_information": ["MODEL_INVALID: x"]}, False),
    ({"abstention_state": "TIMEOUT", "missing_information": []}, False),
    ({"abstention_state": "ABSTAIN", "missing_information": []}, False),
])
def test_only_a_refusal_of_the_inputs_moves_to_another_route(inner, expected):
    assert bool(compiler._refused_input(inner)) is expected


def test_when_the_attached_engine_also_refuses_the_receipt_keeps_the_refused_route_whole(tmp_path):
    # x's bounds are inverted: the integer route and the attached LP engine both refuse the inputs. The compile
    # abstains; its receipt names the route that was selected at the level it was selected on, records the route it
    # left, and records the formed engine that ran without a certified answer (review of #408).
    bad = {**CONTINUOUS, "variables": {"x": [5, 1], "y": [0, 10]}}
    r, status, attached = _compile_on_body(tmp_path, bad)
    (tmp_path / "alone").mkdir()
    alone, _, _ = _compile_on_body(tmp_path / "alone", INTEGER, form=False)
    assert attached and r["state"] == "ABSTAIN" and status != "ACHIEVED"
    assert r["method_or_composition_selected"] == "cognition.optimization"
    assert r["selection_level"] is not None and r["selection_level"] == alone["selection_level"]
    assert r["routes_tried"][0]["why"][0].startswith("MODEL_INVALID")
    assert [cid for cid, _ in r["formed_tried"]] == attached
    assert r["selected_receipt"]["method"] == "cognition.optimization"
