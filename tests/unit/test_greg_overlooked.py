"""GREG notices what its answer overlooked (founder directive of 2026-11-22, Mind item 3).

Item 3: "…turn a plain-English goal into a plan, notice what it overlooked…". For a high-consequence request the
Competency Compiler's plan sets requirements (independent verification, fresh evidence, a tail bound, an inversion…)
and copies them into the receipt. Reproduced at #434's head c7457e4e: nothing checked them against the answer. A
financial, stochastic max-flow request listed "tail bound: report the worst-case/high quantile…" and returned no
quantile, and the receipt did not say so.

Now each requirement is audited against a named receipt field: met, unmet, deferred (the Gate's or the founder's by
design) or unchecked (no rule reads it, never called met). Unmet requirements are listed as overlooked and named in
the dissent. The answer's state is unchanged.
"""
from __future__ import annotations

import pytest

from cortex.evaluation.composition_lift import run_v2 as R
from greg.cognition import compiler
from greg.cognition.cortex import reason, registry_view
from tests.unit.test_greg_challenge_leaves import EDGES, GEOMETRY


@pytest.fixture
def registry(tmp_path, monkeypatch):
    monkeypatch.setattr(compiler, "EVIDENCE_INDEX", tmp_path / "index.json")
    r = registry_view()
    for cid in R.EVAL_ATTACH:
        r.set_state(cid, "ATTACHED")
    return r


def _compile(registry, edges=EDGES, geometry=GEOMETRY):
    return reason({"problem_id": "t:overlooked", "compile": {"geometry": geometry,
                   "data": {"edges": edges, "source": "s", "sink": "t"}}}, registry=registry)


def _audit(r):
    return {a["requirement"].split(":")[0]: a for a in r["requirements_audit"]}


def test_a_missing_tail_bound_and_missing_world_evidence_are_named_as_overlooked(registry):
    r = _compile(registry)
    assert r["state"] == "WORLD_UNVERIFIED"                                   # the state is unchanged
    audit = _audit(r)
    assert audit["tail bound"]["status"] == "unmet" and audit["tail bound"]["field"] == "result"
    assert audit["fresh external evidence for every world assumption"]["status"] == "unmet"
    world = "fresh external evidence for every world assumption"
    assert {o.split(":")[0] for o in r["overlooked"]} == {"tail bound", world}
    [line] = [d for d in r["dissent"] if d.startswith("overlooked:")]
    assert "tail bound (no worst-case or high-quantile figure in the answer)" in line


def test_what_the_answer_did_deliver_is_met_and_authority_stays_with_the_gate(registry):
    audit = _audit(_compile(registry))
    assert audit["independent verification by a second method or evidence source"]["status"] == "met"
    assert audit["inversion"]["status"] == "met" and "edges[0][2]" in audit["inversion"]["why"]
    assert audit["legitimate authority through the existing Kernel Gate before any effect"]["status"] == "deferred"


def test_an_inversion_with_no_hinge_is_overlooked_not_assumed(registry):
    # one path only: raising either capacity by 10% leaves the same edge cut, so no condition is found
    r = _compile(registry, edges=[["s", "a", 5], ["a", "t", 50]])
    assert r["sensitivity"]["decision_hinges_on"] == []
    assert _audit(r)["inversion"]["status"] == "unmet"
    assert any(o.startswith("inversion") for o in r["overlooked"])


def test_a_requirement_no_rule_reads_is_unchecked_never_met():
    receipt = {"requirements": ["premises: an unfamiliar rule"], "result": {"x": 1}, "state": "ANSWERED"}
    [row] = compiler._audit_requirements(receipt)
    assert row["status"] == "unchecked" and row["field"] is None


def test_a_reported_worst_case_meets_the_tail_bound():
    receipt = {"requirements": ["tail bound: report the worst-case"], "result": {"plan": [1], "p95_cost": 3},
               "state": "WORLD_UNVERIFIED"}
    assert compiler._audit_requirements(receipt)[0]["status"] == "met"


def test_an_abstention_audits_nothing(registry):
    r = _compile(registry, geometry={**GEOMETRY, "latency_budget": 0.0001})
    assert r["result"] is None and r["requirements_audit"] == [] and r["overlooked"] == []
