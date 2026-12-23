"""A request that lacks one input the founder can bound gets a bounded answer, not only an abstention.

Mind directive of 2026-11-22, item 1: "When evidence is incomplete, identify the missing fact that would change the
decision. ... calculate a range, ... or give a conditional recommendation and say what would overturn it."

Before this change a compile request lacking ``max_wait_probability`` (Erlang C staffing) or ``capacity``
(knapsack) abstained with "the request lacks [...]" and said nothing about whether the answer depends on it.
``compile.bounds`` now lets the request declare the range of the one missing input. The compiler answers on the
same path at values in that range and reports the answer on each side of every change point it finds, the value
that would overturn it, and what it did not compute. The state stays ABSTAIN: the finding is conditional and
authorizes nothing.
"""
import pytest

from greg.cognition import budget as budget_mod
from greg.cognition.contracts import CognitionError
from greg.cognition.cortex import reason, registry_view

QUEUE = {"arrival_rate": 30, "mean_service_time": 0.1, "target_wait": 0.05}
ITEMS = {"values": [10, 7, 4], "weights": [5, 4, 3]}
# Erlang C for this queue: 5 agents give P(wait > target) = 0.0868753..., 4 agents 0.3089873...
FIVE_AGENTS_P = 0.08687531992678377
FOUR_AGENTS_P = 0.30898731721209627


@pytest.fixture()
def registry():
    reg = registry_view()
    for method in ("cognition.queue_erlang", "cognition.dp_knapsack", "cognition.knapsack_bnb"):
        reg.set_state(method, "ATTACHED")        # evaluation-only founder pin, in memory
    return reg


def compile_(registry, geometry, data, bounds=None, pid="bounded"):
    body = {"geometry": {"geometry": geometry}, "data": data}
    if bounds is not None:
        body["bounds"] = bounds
    return reason({"problem_id": pid, "compile": body}, registry=registry)


def direct(registry, geometry, data):
    r = compile_(registry, geometry, data, pid="direct")
    assert r["state"] == "ANSWERED"
    return r["result"]


def test_a_missing_staffing_target_names_the_values_that_would_overturn_the_answer(registry):
    r = compile_(registry, "prediction", QUEUE, {"max_wait_probability": [0.05, 0.5]})
    assert r["state"] == "ABSTAIN" and r["result"] is None and r["authority_created"] is False
    assert r["missing_information"] == [{"method": "cognition.queue_erlang", "missing_inputs": ["max_wait_probability"]}]
    found = r["bounded_answer"]
    assert found["unknown"] == "max_wait_probability" and found["decisive_fact"] == "max_wait_probability"
    assert found["authority"].startswith("none")
    changes = found["change_points"]
    assert [(c["below"]["agents"], c["above"]["agents"]) for c in changes] == [(6, 5), (5, 4)]
    # each change lies where Erlang C says it does: the target falls below the next smaller team's wait probability
    (a, b), (c, d) = changes[0]["between"], changes[1]["between"]
    assert a < FIVE_AGENTS_P <= b and c < FOUR_AGENTS_P <= d
    assert "which side of" in found["would_overturn"] and "6" in found["conditional_recommendation"]
    # every evaluated point is the same compile path's own answer, with its receipt kept
    assert len(found["evaluated"]) == len(r["intermediate_receipts"]) <= 8
    for point in found["evaluated"]:
        assert point["result"] == direct(registry, "prediction", {**QUEUE, "max_wait_probability": point["value"]})
        assert point["receipt_id"] in r["intermediate_receipts"]


def test_the_widest_disagreement_is_narrowed_first(registry):
    """Both change points are narrowed, not only the first: the 5 -> 4 agent change lies in a short interval too."""
    found = compile_(registry, "prediction", QUEUE, {"max_wait_probability": [0.05, 0.5]})["bounded_answer"]
    widths = [c["between"][1] - c["between"][0] for c in found["change_points"]]
    assert max(widths) < 0.2


def test_a_small_integer_range_is_computed_exhaustively(registry):
    found = compile_(registry, "optimization", ITEMS, {"capacity": [4, 10]})["bounded_answer"]
    assert found["exhaustive"] is True and [p["value"] for p in found["evaluated"]] == list(range(4, 11))
    assert [c["between"] for c in found["change_points"]] == [[4, 5], [6, 7], [7, 8], [8, 9]]
    assert all(c["exact"] for c in found["change_points"])
    for c in found["change_points"]:
        assert c["below"] == direct(registry, "optimization", {**ITEMS, "capacity": c["between"][0]})
        assert c["above"] == direct(registry, "optimization", {**ITEMS, "capacity": c["between"][1]})
    assert "every integer capacity in [4, 10] was computed" in found["coverage"]


def test_a_range_the_answer_does_not_depend_on_is_a_conditional_recommendation(registry):
    found = compile_(registry, "prediction", QUEUE, {"max_wait_probability": [0.1, 0.3]})["bounded_answer"]
    assert found["decisive_fact"] is None and found["change_points"] == []
    assert len(found["evaluated"]) == 5                         # both bounds and three interior points
    assert all(p["result"]["agents"] == 5 for p in found["evaluated"])
    assert found["conditional_recommendation"].startswith("if max_wait_probability lies in [0.1, 0.3]")
    assert "no other value was computed" in found["coverage"]
    assert "outside [0.1, 0.3]" in found["would_overturn"] and "a value that was not computed" in found["would_overturn"]


def test_without_bounds_the_request_abstains_as_before(registry):
    r = compile_(registry, "prediction", QUEUE)
    assert r["state"] == "ABSTAIN" and "bounded_answer" not in r and r["intermediate_receipts"] == []


def test_bounds_that_do_not_name_what_is_missing_compute_nothing(registry):
    r = compile_(registry, "prediction", QUEUE, {"service_level": [0.1, 0.9]})
    assert r["state"] == "ABSTAIN" and "bounded_answer" not in r and r["intermediate_receipts"] == []
    assert any("no method lacks only that input" in a for a in r["abstentions"])


@pytest.mark.parametrize("bounds", [
    {"arrival_rate": [10, 40]},                                      # the request already states it
    {"max_wait_probability": [0.3, 0.1]},                            # low >= high
    {"max_wait_probability": [0.1, 0.1]},
    {"max_wait_probability": [True, 2]},
    {"max_wait_probability": [0.1]},
    {"max_wait_probability": [0.1, 0.3], "target_wait": [0.01, 0.1]},  # one unknown at a time
    [0.1, 0.3],
])
def test_malformed_bounds_are_refused(registry, bounds):
    with pytest.raises(CognitionError):
        compile_(registry, "prediction", QUEUE, bounds)


def test_an_exhausted_budget_is_reported_and_never_read_as_coverage(registry, monkeypatch):
    allot = budget_mod.Controller.allot
    seen = []

    def stop_the_third_bound(self, step, *, required):
        if step.startswith("bound:"):
            seen.append(step)
            if len(seen) > 2:
                self.ledger.append({"step": step, "required": required, "decision": "STOP",
                                    "reason": "BUDGET_EXHAUSTED: test"})
                return None
        return allot(self, step, required=required)

    monkeypatch.setattr(budget_mod.Controller, "allot", stop_the_third_bound)
    found = compile_(registry, "optimization", ITEMS, {"capacity": [4, 10]})["bounded_answer"]
    assert [p["value"] for p in found["evaluated"]] == [4, 5]
    assert found["not_run"] == "BUDGET_EXHAUSTED: test" and found["exhaustive"] is False
    assert found["coverage"] == "computed at capacity = [4, 5] only; no other value was computed"


# -- the domain of the unknown is the method's, never the notation of its bounds (review of #402, 7744479596) ----------

def test_whole_number_bounds_on_a_continuous_input_are_not_an_integer_range(registry):
    """[0, 2] seconds of target wait holds a band of about 0.007 to 0.05 where five agents answer. Three integers
    miss it, and the finding called them every value there is."""
    found = compile_(registry, "prediction", {"arrival_rate": 30, "mean_service_time": 0.1,
                                              "max_wait_probability": 0.2}, {"target_wait": [0, 2]})["bounded_answer"]
    assert found["domain"] == "continuous" and found["exhaustive"] is False
    assert "no other value was computed" in found["coverage"] and not any(c["exact"] for c in found["change_points"])
    assert 5 in {p["result"]["agents"] for p in found["evaluated"]}          # the band the integers miss
    assert [(c["below"]["agents"], c["above"]["agents"]) for c in found["change_points"]] == [(6, 5), (5, 4)]


def test_bounds_the_method_refuses_do_not_hide_the_answers_between_them(registry):
    found = compile_(registry, "prediction", QUEUE, {"max_wait_probability": [0, 1]})["bounded_answer"]
    assert found["domain"] == "continuous" and found["exhaustive"] is False
    assert {4, 5} <= {p["result"]["agents"] for p in found["evaluated"] if p["result"]}
    assert "the answer is the same" not in found["conditional_recommendation"]


@pytest.mark.parametrize("bounds", [[4.0, 10.0], [3.5, 10.5]])
def test_a_whole_number_input_is_computed_at_whole_numbers_however_its_bounds_are_written(registry, bounds):
    found = compile_(registry, "optimization", ITEMS, {"capacity": bounds})["bounded_answer"]
    assert found["domain"] == "integer" and found["exhaustive"] is True
    assert [p["value"] for p in found["evaluated"]] == list(range(4, 11))
    assert all(isinstance(p["value"], int) and p["state"] == "ANSWERED" for p in found["evaluated"])


def test_a_diagnostic_that_moves_with_the_input_is_not_a_change_of_answer(registry):
    """p_wait_exceeds_target moves with every target wait; the staffing answer is the number of agents."""
    found = compile_(registry, "prediction", {"arrival_rate": 30, "mean_service_time": 0.1,
                                              "max_wait_probability": 0.2}, {"target_wait": [0.1, 0.9]})["bounded_answer"]
    assert {p["result"]["agents"] for p in found["evaluated"]} == {4}
    assert found["change_points"] == [] and found["decisive_fact"] is None
    low, high = found["diagnostics"]["p_wait_exceeds_target"]
    assert low < high and "p_wait_exceeds_target" in found["conditional_recommendation"]     # said, never hidden


def test_the_diagnostics_are_outputs_their_method_declares():
    from greg.cognition.compiler import DIAGNOSTIC_OUTPUTS
    from greg.cognition.genomes import library
    genomes = library.executables()
    for method, fields in DIAGNOSTIC_OUTPUTS.items():
        assert fields < set(genomes[method.removeprefix("cognition.")].genome.output_contract)   # a decision is left


def test_a_range_with_no_answer_in_it_is_not_called_the_same_answer(registry):
    found = compile_(registry, "prediction", QUEUE, {"max_wait_probability": [1.5, 1.9]})["bounded_answer"]
    assert all(p["result"] is None for p in found["evaluated"])
    assert found["decisive_fact"] == "max_wait_probability"
    assert "no value computed" in found["conditional_recommendation"]
    assert "the answer is the same" not in found["conditional_recommendation"]
