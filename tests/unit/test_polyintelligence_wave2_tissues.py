"""Unit tests for Wave 2 Slice A Feature #14: VOI metabolism & dynamic DAG tissues."""
from __future__ import annotations

import pytest

from cortex import routing as cortex_routing
from greg.cognition import budget, composition, cortex
from greg.cognition.contracts import CognitionError


def test_cortex_routing_max_composition_remains_frozen_at_2():
    assert cortex_routing.MAX_COMPOSITION == 2


def test_evaluate_voi_skip_run_and_protect_required_verification():
    cheap = budget.CognitiveCost(cpu_seconds=0.1, latency_ms=10.0, monetary_cost_usd=0.0)
    run_res = budget.evaluate_voi(0.5, cheap, remaining_seconds=5.0)
    assert run_res["run"] is True and run_res["authority_created"] is False

    skip_evsi = budget.evaluate_voi(0.001, cheap, remaining_seconds=5.0)
    assert skip_evsi["run"] is False and "EVSI" in skip_evsi["reason"]

    slow = budget.CognitiveCost(cpu_seconds=0.1, latency_ms=900.0, monetary_cost_usd=0.0)
    skip_reserve = budget.evaluate_voi(10.0, slow, remaining_seconds=1.0, verification_reserve_seconds=0.25)
    assert skip_reserve["run"] is False and "verification_reserve_seconds" in skip_reserve["reason"]

    # Mandatory verification is NEVER VOI-gated away, even at EVSI=0 and tight remaining time!
    req_ver = budget.evaluate_voi(0.0, slow, remaining_seconds=0.1, verification_reserve_seconds=0.25, required=True)
    assert req_ver["run"] is True and req_ver["required"] is True and req_ver["reserve_warning"] is True


def test_tissue_dag_cycle_and_bound_validation():
    n1 = composition.TissueNode("a", "scan", lambda ctx: {"ok": True})
    n2 = composition.TissueNode("b", "solve", lambda ctx: {"ok": True})
    n3 = composition.TissueNode("c", "verify", lambda ctx: {"ok": True})

    with pytest.raises(CognitionError, match="cycle"):
        composition.TissueDAG("cyc2", (n1, n2), (("a", "b"), ("b", "a")))
    with pytest.raises(CognitionError, match="cycle"):
        composition.TissueDAG("cyc3", (n1, n2, n3), (("a", "b"), ("b", "c"), ("c", "a")))
    with pytest.raises(CognitionError, match="self-loop"):
        composition.TissueDAG("self", (n1,), (("a", "a"),))
    with pytest.raises(CognitionError, match="1..12"):
        too_many = tuple(composition.TissueNode(f"n{i}", "s", lambda ctx: {}) for i in range(composition.MAX_TISSUE_NODES + 1))
        composition.TissueDAG("big", too_many, ())


def test_four_node_tissue_dag_voi_skip_and_dissent_preservation():
    calls = []

    def make_fn(name, out_dict):
        def _fn(ctx):
            calls.append(name)
            return out_dict
        return _fn

    dag = composition.TissueDAG(
        "tissue-4stage",
        (
            composition.TissueNode("scan", "pattern", make_fn("scan", {"claim_value": "A", "epistemic_state": "SUPPORTED"})),
            composition.TissueNode("challenger", "alt", make_fn("challenger", {"claim_value": "B", "epistemic_state": "CONTRADICTED"})),
            composition.TissueNode(
                "expensive_opt", "opt", make_fn("expensive_opt", {"claim_value": "C"}),
                requires_voi=True, expected_evsi=0.0001,
                estimated_cost={"cpu_seconds": 1.0, "latency_ms": 500.0, "monetary_cost_usd": 0.5},
            ),
            composition.TissueNode(
                "verify", "verifier", make_fn("verify", {"verdict": "STRUCTURALLY_VERIFIED"}),
                inputs=("scan",), required_verification=True, expected_evsi=0.0,
            ),
        ),
        edges=(("scan", "challenger"), ("scan", "expensive_opt"), ("scan", "verify"), ("challenger", "verify")),
    )
    receipt = composition.run_tissue(dag, {"x": 1}, registry=cortex.registry_view())
    assert receipt["schema"] == "greg-tissue-receipt/0.1"
    assert receipt["authority_created"] is False
    assert receipt["execution_authority"] == "none"
    assert receipt["node_count"] == 4
    assert "expensive_opt" not in calls
    assert [s["node_id"] for s in receipt["skipped_by_voi"]] == ["expensive_opt"]
    assert "verify" in calls  # required verification never skipped!
    assert receipt["state"] == "ANSWERED_WITH_DISSENT"
    fields = {d["field"] for d in receipt["dissent"]}
    assert "claim_value" in fields and "epistemic_state" in fields
    assert all(d["resolution"] == "preserved_no_averaging" for d in receipt["dissent"])
    assert receipt["receipt_id"].startswith("sha256:")


def test_tissue_respects_registry_usable():
    reg = cortex.registry_view()
    reg.set_state("cognition.estimation", "VERIFIED")  # withheld
    dag = composition.TissueDAG(
        "tissue-unusable",
        (
            composition.TissueNode("est", "solver", "estimate", capability_id="cognition.estimation"),
            composition.TissueNode("calc", "solver", "calculate", capability_id="cognition.exact"),
        ),
        edges=(("est", "calc"),),
    )
    receipt = composition.run_tissue(dag, {"calc": {"expression": "3 + 4"}}, registry=reg)
    assert [s["node_id"] for s in receipt["skipped_unusable"]] == ["est"]
    assert receipt["per_node_outputs"]["calc"]["output"]["exact"] == "7"


def test_declarative_three_node_tissue_via_cortex_reason_poly():
    reg = cortex.registry_view()
    receipt = cortex.reason_poly({
        "problem_id": "t3",
        "tissue": {
            "tissue_id": "calc-chain-3",
            "nodes": [
                {"node_id": "n1", "stage_kind": "exact", "operation": "calculate"},
                {"node_id": "n2", "stage_kind": "exact", "operation": "calculate"},
                {"node_id": "n3", "stage_kind": "exact", "operation": "calculate", "required_verification": True},
            ],
            "edges": [["n1", "n2"], ["n2", "n3"]],
            "payload": {
                "n1": {"expression": "2 + 2"},
                "n2": {"expression": "3 * 5"},
                "n3": {"expression": "10 - 3"},
            },
        },
    }, registry=reg)
    assert receipt["node_count"] == 3
    assert receipt["authority_created"] is False
    assert receipt["per_node_outputs"]["n1"]["output"]["exact"] == "4"
    assert receipt["per_node_outputs"]["n2"]["output"]["exact"] == "15"
    assert receipt["per_node_outputs"]["n3"]["output"]["exact"] == "7"


def test_evaluate_tissue_promotion_gate():
    promoted = composition.evaluate_tissue_promotion(
        "t-good",
        [0.92, 0.90, 0.88, 0.91, 0.89, 0.93],
        {
            "m1": [0.80, 0.81, 0.79, 0.82, 0.80, 0.81],
            "m2": [0.85, 0.84, 0.83, 0.86, 0.84, 0.85],
        },
        tissue_violations=0,
        constituent_violations={"m1": 0, "m2": 1},
    )
    assert promoted["status"] == "PROMOTED_CANARY"
    assert promoted["comparisons"]["m1"]["sign_p"] <= 0.05
    assert promoted["comparisons"]["m2"]["sign_p"] <= 0.05
    assert promoted["authority_ceiling"] == "NONE"
    assert promoted["authority_created"] is False

    # Loses to one constituent -> REJECTED.
    rejected_loss = composition.evaluate_tissue_promotion(
        "t-bad",
        [0.84, 0.83, 0.82, 0.84, 0.83, 0.82],
        {
            "m1": [0.70, 0.71, 0.69, 0.72, 0.70, 0.71],
            "m2": [0.85, 0.84, 0.83, 0.86, 0.84, 0.85],
        },
    )
    assert rejected_loss["status"] == "REJECTED"

    # Higher violations -> REJECTED.
    rejected_viol = composition.evaluate_tissue_promotion(
        "t-viol",
        [0.95, 0.95, 0.95, 0.95, 0.95, 0.95],
        {"m1": [0.70, 0.70, 0.70, 0.70, 0.70, 0.70]},
        tissue_violations=1,
        constituent_violations={"m1": 0},
    )
    assert rejected_viol["status"] == "REJECTED"

    # Omitted or empty constituent_violations with tissue_violations > 0 -> fail-closed REJECTED.
    assert composition.evaluate_tissue_promotion(
        "t-viol-none",
        [0.95, 0.95, 0.95, 0.95, 0.95, 0.95],
        {"m1": [0.70, 0.70, 0.70, 0.70, 0.70, 0.70]},
        tissue_violations=5,
        constituent_violations=None,
    )["status"] == "REJECTED"
    assert composition.evaluate_tissue_promotion(
        "t-viol-empty",
        [0.95, 0.95, 0.95, 0.95, 0.95, 0.95],
        {"m1": [0.70, 0.70, 0.70, 0.70, 0.70, 0.70]},
        tissue_violations=1,
        constituent_violations={},
    )["status"] == "REJECTED"
    assert composition.evaluate_tissue_promotion(
        "t-viol-bool",
        [0.95, 0.95, 0.95, 0.95, 0.95, 0.95],
        {"m1": [0.70, 0.70, 0.70, 0.70, 0.70, 0.70]},
        tissue_violations=True,  # type: ignore[arg-type]
    )["status"] == "REJECTED"

    # Underpowered / tied sign test (sign_p = 1.0 > alpha = 0.05) -> REJECTED.
    underpowered = composition.evaluate_tissue_promotion(
        "t-n1", [0.51], {"a": [0.50]}, alpha=0.05,
    )
    assert underpowered["status"] == "REJECTED"
    assert underpowered["comparisons"]["a"]["sign_p"] == 1.0
    assert underpowered["comparisons"]["a"]["beats"] is False

    tied = composition.evaluate_tissue_promotion(
        "t-tie", [1.0, 0.0], {"a": [0.0, 0.5]}, alpha=0.05,
    )
    assert tied["status"] == "REJECTED"
    assert tied["comparisons"]["a"]["sign_p"] == 1.0
    assert tied["comparisons"]["a"]["beats"] is False

    # Empty held-out -> REJECTED.
    assert composition.evaluate_tissue_promotion("t-empty", [], {"m1": []})["status"] == "REJECTED"


def test_w2_iter2_tissue_dissent_cortex_receipt_shape_and_same_digest():
    same_digest = "sha256:sameinput"
    dag = composition.TissueDAG(
        "tissue-cortex-dissent",
        (
            composition.TissueNode(
                "r1", "solver",
                lambda _ctx: {
                    "input_digest": same_digest,
                    "abstention_state": "NONE",
                    "evaluator_result": {"verdict": "STRUCTURALLY_VERIFIED"},
                    "output": {"exact": "2"},
                },
            ),
            composition.TissueNode(
                "r2", "challenger",
                lambda _ctx: {
                    "input_digest": same_digest,
                    "abstention_state": "REFUTED",
                    "evaluator_result": {"verdict": "REFUTED"},
                    "output": {"exact": "4"},
                },
            ),
        ),
    )
    rec = composition.run_tissue(dag, {}, registry=cortex.registry_view())
    assert rec["state"] == "ANSWERED_WITH_DISSENT"
    fields = {d["field"] for d in rec["dissent"]}
    assert {"abstention_state", "evaluator_result.verdict", "output"} <= fields
    assert all(d["resolution"] == "preserved_no_averaging" for d in rec["dissent"])

    # Different subproblems (different input_digest) must NOT trigger false output dissent.
    dag_diff = composition.TissueDAG(
        "tissue-distinct-subproblems",
        (
            composition.TissueNode(
                "a", "solver",
                lambda _ctx: {
                    "input_digest": "sha256:sub1",
                    "abstention_state": "NONE",
                    "evaluator_result": {"verdict": "STRUCTURALLY_VERIFIED"},
                    "output": {"exact": "2"},
                },
            ),
            composition.TissueNode(
                "b", "solver",
                lambda _ctx: {
                    "input_digest": "sha256:sub2",
                    "abstention_state": "NONE",
                    "evaluator_result": {"verdict": "STRUCTURALLY_VERIFIED"},
                    "output": {"exact": "4"},
                },
            ),
        ),
    )
    rec_diff = composition.run_tissue(dag_diff, {}, registry=cortex.registry_view())
    assert rec_diff["state"] == "ANSWERED"
    assert rec_diff["dissent"] == []


def test_w2_iter3_promotion_partial_violations_and_dissent_none():
    scores_t = [0.92, 0.90, 0.88, 0.91, 0.89, 0.93]
    scores_c = {
        "a": [0.80, 0.81, 0.79, 0.82, 0.80, 0.81],
        "b": [0.85, 0.84, 0.83, 0.86, 0.84, 0.85],
    }
    # Partial constituent_violations omitting 'b' must NOT promote tissue_violations=1.
    partial = composition.evaluate_tissue_promotion(
        "t-partial", scores_t, scores_c, tissue_violations=1, constituent_violations={"a": 2},
    )
    assert partial["status"] == "REJECTED"
    assert "b" in partial["reason"]

    # Non-mapping constituent_violations (list) must return REJECTED cleanly (no AttributeError).
    bad_list = composition.evaluate_tissue_promotion(
        "t-list", scores_t, scores_c, tissue_violations=0, constituent_violations=[5],  # type: ignore[arg-type]
    )
    assert bad_list["status"] == "REJECTED"
    bad_empty_list = composition.evaluate_tissue_promotion(
        "t-elist", scores_t, scores_c, tissue_violations=0, constituent_violations=[],  # type: ignore[arg-type]
    )
    assert bad_empty_list["status"] == "REJECTED"

    # _collect_tissue_dissent detects None vs 0 / 4 and verdict="REFUTED" vs None.
    same_digest = "sha256:nonedissent"
    dag_none = composition.TissueDAG(
        "tissue-none-dissent",
        (
            composition.TissueNode(
                "n1", "solver",
                lambda _ctx: {
                    "input_digest": same_digest,
                    "output": None,
                    "evaluator_result": {"verdict": None},
                },
            ),
            composition.TissueNode(
                "n2", "challenger",
                lambda _ctx: {
                    "input_digest": same_digest,
                    "output": 0,
                    "evaluator_result": {"verdict": "REFUTED"},
                },
            ),
        ),
    )
    rec = composition.run_tissue(dag_none, {}, registry=cortex.registry_view())
    assert rec["state"] == "ANSWERED_WITH_DISSENT"
    fields = {d["field"] for d in rec["dissent"]}
    assert {"output", "evaluator_result.verdict"} <= fields


