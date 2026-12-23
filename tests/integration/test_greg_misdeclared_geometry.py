"""Mission B, gap G4: a mis-declared geometry is corrected, not trusted (board #96, 2026-12-15).

A requester may declare what kind of problem it is. Where the payload's own structure says otherwise, the
structure wins, the declaration is kept as a rejected proposal, and the problem is routed by what it is. Three
tiers: the geometry derivation, the Layer-5 Competency Compiler, and a signed cognition.solve mission on a Body.
"""
import pytest

pytest.importorskip("z3")
pytest.importorskip("ortools")

from cortex.contracts import Problem  # noqa: E402
from cortex.evaluation.build_suites import schedule  # noqa: E402
from cortex.evaluation.composition_lift import run_v2 as R  # noqa: E402
from cortex.evaluation.crossgeo_suite import brute_schedule  # noqa: E402
from cortex.routing import derive_geometry  # noqa: E402
from greg.body import Body  # noqa: E402
from greg.cognition import compiler  # noqa: E402
from greg.cognition.cortex import reason, registry_view  # noqa: E402
from greg.cognition.genomes.flow import maxflow_instance  # noqa: E402
from tests.greg_fixtures import drop, make_body, mission, signed  # noqa: E402

JOBS = [("A", 3), ("B", 4), ("C", 2)]
SHIFT = 10


def schedule_payload(declared_class="estimate"):
    model, _, _ = schedule(JOBS, SHIFT, query={"kind": "optimize", "sense": "minimize",
                                               "objective": ["+", "s_A", "s_B", "s_C"]})
    return {"formal_model": model, "declared": {"epistemic_class": declared_class,
                                                "consequence_class": "internal_write", "reversibility": "reversible"}}


def test_a_declared_estimate_on_an_optimization_model_is_corrected_and_kept_as_rejected():
    g = derive_geometry(Problem.from_dict({"problem_id": "p:misdeclared", "question": "earliest starts",
                                           "payload": schedule_payload()}))
    assert g.epistemic_class == "optimization"
    assert g.provenance["epistemic_class"]["source"] == "payload_structure"
    [rejected] = [r for r in g.rejected_proposals if r["field"] == "epistemic_class"]
    assert rejected["value"] == "estimate" and rejected["source"] == "requester_declared"
    assert "structure indicates optimization" in rejected["why"]


def test_an_honest_declaration_is_not_listed_as_rejected():
    g = derive_geometry(Problem.from_dict({"problem_id": "p:honest", "question": "earliest starts",
                                           "payload": schedule_payload("optimization")}))
    assert g.epistemic_class == "optimization"
    assert not [r for r in g.rejected_proposals if r["field"] == "epistemic_class"]


@pytest.fixture
def registry():
    r = registry_view()
    for cid in R.EVAL_ATTACH:
        r.set_state(cid, "ATTACHED")
    return r


def test_the_compiler_never_answers_a_max_flow_problem_declared_as_an_estimate(registry, tmp_path, monkeypatch):
    """Max-flow data declared as an estimate: the max-flow method is rejected for that geometry with its reason, and
    the compiler reports a deficit instead of returning a flow as an estimate."""
    monkeypatch.setattr(compiler, "EVIDENCE_INDEX", tmp_path / "index.json")
    r = reason({"problem_id": "p", "compile": {"geometry": {"geometry": "estimate"},
                                               "data": maxflow_instance(3)[0]}}, registry=registry)
    rejected = {m["method"]: m["why"] for m in r["methods_rejected"]}
    assert "cognition.flow_maxflow" in rejected, r["methods_rejected"]
    assert "does not include estimate" in rejected["cognition.flow_maxflow"]
    assert r["state"] == "CAPABILITY_DEFICIT", r["state"]
    assert r["method_or_composition_selected"] != "cognition.flow_maxflow"


def _solve_mission(mid, declared_class):
    step = {"capability": "cognition.solve", "target": "cognition:schedule", "params": {
        "problem_id": f"cortex:{mid}", "problem": {"question": "Earliest starts for A, B, C on one machine",
                                                  "payload": schedule_payload(declared_class)}}}
    _, best = brute_schedule(JOBS, SHIFT, objective="sum_start")
    return mission(mid, checks=[{
        "check_id": "optimal", "description": f"the brute-force optimum {best}", "sensor": step,
        "predicate": {"op": "equals", "field": "output.answer.objective", "value": best}}],
        strategies=[{"action_id": "solve", **step, "advances": ["optimal"], "rationale": "compute it"}],
        capabilities=["cognition.solve"], targets=("cognition:*",), ceiling="read_only")


def test_a_signed_mission_with_a_misdeclared_geometry_still_routes_by_structure_and_closes(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    drop(home, signed(key, body_id, "MISSION", _solve_mission("m:misdeclared", "estimate")))
    with Body(home) as body:
        body.boot()
        outcome = body.tick()
        assert outcome["missions"][0]["state"] == "ACHIEVED", outcome
        receipts = [r.payload["result"]["output"] for r in body.ledger.by_type("receipt")
                    if isinstance(r.payload["result"].get("output"), dict)
                    and r.payload["result"]["output"].get("proof_type") == "cortex_receipt"]
        assert receipts
        r = receipts[-1]
        assert r["method"] == "cognition.cortex.optimization.cpsat", r["method"]
        _, best = brute_schedule(JOBS, SHIFT, objective="sum_start")
        assert r["output"]["answer"]["objective"] == best and r["output"]["answer"]["optimal"] is True
        assert r["epistemic_class"] == r["geometry"]["epistemic_class"] == "optimization"
        # GREG's top-level geometry is a coarser projection (greg/cognition/bridge.py); the complete cortex
        # receipt is the proof artifact, and its geometry keeps the requester's rejected declaration.
        geometry = r["proof_artifact"]["geometry"]
        assert geometry["epistemic_class"] == "optimization"
        [kept] = [x for x in geometry["rejected_proposals"] if x["field"] == "epistemic_class"]
        assert kept["value"] == "estimate" and "structure indicates optimization" in kept["why"]
