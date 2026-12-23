"""Three limits the 2026-12-23 exercise trace found in the Competency Compiler: a high-consequence claim that could
never be answered, a sensitivity check listed but not run, and an assumed duration the receipt did not mention."""
import pytest

pytest.importorskip("z3")
pytest.importorskip("ortools")

from cortex.evaluation.composition_lift import run_v2 as R  # noqa: E402
from greg.cognition import compiler  # noqa: E402
from greg.cognition.cortex import reason, registry_view  # noqa: E402

BUDGET = [{"coefficients": {"x": 1, "y": 1}, "op": "<=", "rhs": 10}]
SILENT = "sensitivity: asked for and not run on this route"


@pytest.fixture(autouse=True)
def no_index(tmp_path, monkeypatch):
    monkeypatch.setattr(compiler, "EVIDENCE_INDEX", tmp_path / "index.json")


def compile_(data, **geometry):
    registry = registry_view()
    for capability in R.EVAL_ATTACH:                 # the composition's stages, attached in this test's view only
        registry.set_state(capability, "ATTACHED")
    return reason({"problem_id": "limits", "compile": {"geometry": geometry, "data": data}}, registry=registry)


def claim(bound, **flags):
    return compile_({"claim": {"variables": {"x": [0, 10], "y": [0, 10]}, "constraints": BUDGET,
                               "property": {"coefficients": {"x": 1, "y": 1}, "op": "<=", "rhs": bound}}, **flags},
                    geometry="deductive", consequence_class="irreversible")


@pytest.mark.parametrize("bound,verdict", [(10, "HOLDS_WITHIN_MODEL"), (5, "REFUTED")])
def test_a_high_consequence_claim_with_a_complete_model_gets_a_conditional_verdict(bound, verdict):
    r = claim(bound, formalization_complete=True)
    assert r["state"] == "WORLD_UNVERIFIED" and r["result"]["claim"] == verdict     # conditional, never ANSWERED
    assert r["result"].get("premises", "SATISFIABLE") == "SATISFIABLE" and r["authority_created"] is False


def test_a_high_consequence_claim_without_that_statement_is_still_refused():
    assert claim(10)["state"] == claim(10, formalization_complete=False)["state"] == "FORMALIZATION_INCOMPLETE"


def test_a_route_that_does_not_run_the_sensitivity_check_says_so():
    risky = {"consequence_class": "financial", "deterministic_or_stochastic": "stochastic"}
    composed = compile_({**R.f2r(3)["payload"], "formalization_complete": True}, geometry="optimization", **risky)
    assert composed["method_or_composition_selected"] == "composition:identify_then_optimize"
    assert composed["state"] == "WORLD_UNVERIFIED" and "sensitivity" not in composed
    assert any(d.startswith(SILENT) for d in composed["dissent"])
    calm = compile_(R.f2r(3)["payload"], geometry="optimization")
    assert calm["state"] == "ANSWERED" and not any(d.startswith(SILENT) for d in calm["dissent"])


def test_backcasting_names_the_steps_whose_duration_it_assumed():
    plan = {"goal": "ship", "requires": {"ship": ["test"], "test": ["build"], "build": []}}
    partial = compiler.backcasting({**plan, "durations": {"build": 3}})["analysis"]
    assert partial["critical_path_length"] == 5 and partial["assumed_unit_duration"] == ["test", "ship"]
    for durations in ({}, {"build": 3, "test": 1, "ship": 1}):                      # step counts, or all declared
        assert "assumed_unit_duration" not in compiler.backcasting({**plan, "durations": durations})["analysis"]
