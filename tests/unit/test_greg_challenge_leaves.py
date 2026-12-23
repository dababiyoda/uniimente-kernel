"""GREG challenges its best answer one number at a time (founder directive of 2026-11-22, Mind item 3).

Item 3: "...recruit the right model or solver, challenge its best answer...". The compiler's sensitivity operator
is the challenge a high-consequence answer receives: it re-runs the chosen method on perturbed inputs.

Reproduced on the integration line at 6cc647ac: it scaled a whole top-level input by +10%. On a max-flow request
that scaled every capacity at once, every number in the answer moved, and the receipt said only
``fragile_inputs: ["edges"]`` with ``max_relative_change: null``. A uniform scale is a change of units; it cannot
say which capacity the cut rests on.

Now each run moves one numeric leaf, leaves that appear in the answer first, and the receipt separates a changed
decision (another cut, another choice) from a changed value, naming the leaf. Untested leaves are listed as
untested, never as robust.
"""
from __future__ import annotations

import pytest

from cortex.evaluation.composition_lift import run_v2 as R
from greg.cognition import compiler
from greg.cognition.cortex import reason, registry_view

GEOMETRY = {"geometry": "optimization", "graph_structure": True, "consequence_class": "financial",
            "deterministic_or_stochastic": "stochastic"}
# Two disjoint paths. Max flow 25: the cut is s-a (20) and b-t (5). Raising s-a by 10% (to 22) makes a-t (21)
# the bottleneck on the first path, so the cut moves: the decision hinges on s-a. b-t is cut; raising it to 6
# moves only the value. a-t and s-b are not cut, so their numbers are not in the answer and are tried last.
EDGES = [["s", "a", 20], ["a", "t", 21], ["s", "b", 30], ["b", "t", 5]]


@pytest.fixture
def registry(tmp_path, monkeypatch):
    monkeypatch.setattr(compiler, "EVIDENCE_INDEX", tmp_path / "index.json")
    r = registry_view()
    for cid in R.EVAL_ATTACH:
        r.set_state(cid, "ATTACHED")
    return r


def _challenge(registry, edges=EDGES):
    r = reason({"problem_id": "t:challenge", "compile": {"geometry": GEOMETRY,
                "data": {"edges": edges, "source": "s", "sink": "t"}}}, registry=registry)
    assert r["state"] == "WORLD_UNVERIFIED" and r["method_or_composition_selected"] == "cognition.flow_maxflow"
    return r


def test_the_challenge_names_the_capacity_the_cut_rests_on(registry):
    r = _challenge(registry)
    sens = r["sensitivity"]
    assert "edges" not in sens["inputs"], "the challenge no longer scales every capacity at once"
    assert sens["decision_hinges_on"] == ["edges[0][2]"]
    row = sens["inputs"]["edges[0][2]"]
    assert (row["from"], row["to"], row["decision_changed"]) == (20, 22, True)
    assert any(d.startswith("challenge: the decision changes when edges[0][2] alone moves") for d in r["dissent"])


def test_a_number_that_moves_only_the_value_is_not_called_a_decision_change(registry):
    sens = _challenge(registry)["sensitivity"]
    row = sens["inputs"]["edges[3][2]"]
    assert row["answer_changed"] is True and row["decision_changed"] is False
    assert "edges[3][2]" in sens["fragile_inputs"] and "edges[3][2]" not in sens["decision_hinges_on"]


def test_numbers_in_the_answer_are_challenged_first_and_the_rest_are_untested_not_robust(registry):
    edges = EDGES + [["s", "c", 1], ["c", "t", 1], ["s", "d", 1], ["d", "t", 1]]
    r = _challenge(registry, edges)
    sens = r["sensitivity"]
    assert sens["numeric_inputs"] == 8 and len(sens["inputs"]) == compiler.SENSITIVITY_RUNS == 4
    assert {"edges[0][2]", "edges[3][2]"} <= set(sens["inputs"])          # the cut capacities ran
    assert len(sens["not_run"]) == 4 and all("beyond" in v for v in sens["not_run"].values())
    assert any("4 of 8 numeric inputs are beyond the operator's 4 runs" in d for d in r["dissent"])
    assert len(r["intermediate_receipts"]) == 1 + len(sens["inputs"])


def test_one_leaf_moves_and_no_other(registry):
    data = {"edges": EDGES, "source": "s", "sink": "t", "w": {"k": [1, 2.5, True]}}
    assert [p for p, _ in compiler._leaves(data)] == ["edges[0][2]", "edges[1][2]", "edges[2][2]", "edges[3][2]",
                                                      "w.k[0]", "w.k[1]"]
    moved = compiler._with_leaf(data, "w.k[1]", 9.0)
    assert moved["w"]["k"] == [1, 9.0, True] and moved["edges"] == EDGES


def test_the_skeleton_keeps_what_was_decided_and_blanks_how_much():
    a = {"cut_edges": [["s", "a", 20]], "value": 25}
    assert compiler._skeleton(a) == compiler._skeleton({"cut_edges": [["s", "a", 22]], "value": 26})
    assert compiler._skeleton(a) != compiler._skeleton({"cut_edges": [["a", "t", 21]], "value": 26})


def test_a_quantity_that_drops_to_zero_is_a_changed_decision_not_a_changed_value():
    # a plan is numbers: making 3.5 x and 1 y, then 4.62 x and none of y, drops y from the plan
    plan = {"solution": {"x": 3.5, "y": 1.0}, "objective": 12.5}
    assert compiler._skeleton(plan) == compiler._skeleton({"solution": {"x": 3.85, "y": 0.65}, "objective": 12.85})
    assert compiler._skeleton(plan) != compiler._skeleton({"solution": {"x": 4.5, "y": 0.0}, "objective": 13.5})


def test_a_rerun_that_abstains_is_not_counted_as_answered():
    """The plan's words say how many re-runs answered; one that returned no answer tested nothing."""
    from types import SimpleNamespace
    budget = SimpleNamespace(allot=lambda *a, **k: 1.0, done=lambda *a, **k: None, stops=list)
    receipt = {"dissent": [], "resource_use": {"stages": 0}}

    def rerun(path, varied, limit):
        if path == "b":
            return {"abstention_state": "INFEASIBLE", "output": None}
        return {"abstention_state": "NONE", "output": {"total": varied["a"] + varied["b"]}}

    report = compiler._perturbation_runs({"a": 2.0, "b": 3.0}, {"total": 5.0}, budget, receipt, rerun)
    assert report["inputs"]["b"]["state"] == "INFEASIBLE" and len(report["inputs"]) == 2
    assert report["answered"] == 1
