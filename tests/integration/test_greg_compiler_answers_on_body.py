"""Mission B, gap G5: the Layer-5 Competency Compiler answers inside a Body mission (board #96, 2026-12-15).

Until now only the compiler's deficit-to-Genesis path ran on a Body. Here a founder attaches the admitted max-flow
genome, signs a mission whose cognition.solve params compile a max-flow problem, and the Body closes it on the
compiler's ANSWERED receipt: the exact flow value, an optimality certificate, the bottleneck transformation, the
existing Kernel Gate as the only authority, an independent appraisal, and one settlement across a restart.
"""
from __future__ import annotations

import pytest

pytest.importorskip("networkx")
pytest.importorskip("scipy")

from greg.body import Body  # noqa: E402
from greg.cognition.genomes.flow import maxflow_instance  # noqa: E402
from greg.cognition.settlement import competence  # noqa: E402
from tests.greg_fixtures import Clock, drop, make_body, mission, signed  # noqa: E402

METHOD = "cognition.flow_maxflow"


def compile_mission():
    data, truth = maxflow_instance(3)
    params = {"problem_id": "b:compile", "compile": {"geometry": {"geometry": "optimization",
                                                                  "graph_structure": True}, "data": data}}
    step = {"capability": "cognition.solve", "target": "cognition:b-compile", "params": params}
    spec = mission("m:b-compile", checks=[
        {"check_id": "answered", "description": "the compiler answered", "sensor": step,
         "predicate": {"op": "equals", "field": "state", "value": "ANSWERED"}},
        {"check_id": "exact", "description": f"the exact max flow {truth['value']}", "sensor": step,
         "predicate": {"op": "equals", "field": "result.value", "value": truth["value"]}}],
        strategies=[{"action_id": "compile", **step, "advances": ["answered", "exact"],
                     "rationale": "compile the problem's geometry to a competent method"}],
        capabilities=["cognition.solve"], targets=("cognition:*",), ceiling="read_only")
    return spec, truth


def compile_receipts(body):
    return [r.payload["result"]["output"] for r in body.ledger.by_type("receipt")
            if isinstance(r.payload["result"].get("output"), dict)
            and str(r.payload["result"]["output"].get("schema", "")).startswith("greg-competency-compilation/")]


def test_the_compiler_answers_a_signed_mission_on_a_body_and_settles_once(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    spec, truth = compile_mission()
    drop(home, signed(key, body_id, "CAPABILITY_ATTACH", {"capability_id": METHOD}), "a-attach.json")
    drop(home, signed(key, body_id, "MISSION", spec), "b-mission.json")
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        states = []
        for _ in range(4):
            states.append(body.tick()["missions"][0]["state"])
            clock.advance(31)
            if states[-1] == "ACHIEVED":
                break
        assert states[-1] == "ACHIEVED", states
        r = compile_receipts(body)[-1]
        assert r["state"] == "ANSWERED"
        assert r["method_or_composition_selected"] == METHOD
        assert r["result"]["value"] == truth["value"]
        assert r["confidence_type"] == "optimality_certificate"
        assert r["verification_method"]
        assert any(t["operator_id"] == "bottleneck" for t in r["transformations"]), r["transformations"]
        assert r["authority_state"] == "EXISTING_KERNEL_GATE_REQUIRED" and r["authority_created"] is False
        appraised = [e.payload for e in body.journal.replay("mission.appraised")
                     if e.payload["mission_id"] == spec["mission_id"]]
        assert appraised and appraised[-1]["verdict"] == "VERIFIED", appraised
        settled = len(body.journal.replay("cognition.settled"))
        rows = competence(body.journal)
        # A claim is a signed check (greg/cognition/settlement.py): both checks read the one ANSWERED receipt, so
        # the method is credited once per check, each citing that same receipt.
        claims = [e.payload for e in body.journal.replay("cognition.settled")]
        assert sorted(c["check_id"] for c in claims) == ["answered", "exact"], claims
        assert len({c["receipt"] for c in claims}) == 1 and {c["method"] for c in claims} == {METHOD}
        assert settled == 2 and rows, (settled, rows)
        count = len(body.ledger.by_type("receipt"))
    with Body(home, clock=clock) as body:          # restart: replay, no new action, no second settlement
        body.boot()
        body.tick()
        assert len(body.ledger.by_type("receipt")) == count
        assert len(body.journal.replay("cognition.settled")) == settled
        assert competence(body.journal) == rows
