"""The mind-exercise trace: run live once, and the committed copy claims only what its receipts show."""
from __future__ import annotations

import copy
import json
from pathlib import Path
import sys

import pytest

for _dep in ("scipy", "networkx", "ortools", "z3", "yaml"):
    pytest.importorskip(_dep)
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts")]

import build_mind_coverage_delta as coverage  # noqa: E402
import greg_mind_exercise_trace as X  # noqa: E402


@pytest.fixture(scope="module")
def live():
    return X.run()


@pytest.fixture(scope="module")
def committed():
    return json.loads((X.OUT / "trace.json").read_text())


def test_the_missions_close_verified_and_exercise_the_same_items(live, committed):
    events = live["steps"][-1]["events"]
    assert {e["mission_id"]: e["verdict"] for e in events["mission.appraised"]} == {
        m: "VERIFIED" for m in (X.MAIN, X.VIEWS, X.POLICY)}
    assert X.verify(live) == (True, "chain intact")
    assert set(live["exercised"]) == set(committed["exercised"])


def test_independent_recomputations_agree(live, committed):
    for trace in (live, committed):
        checks = [k for s in trace["steps"] for k in s.get("independent", {})]
        assert set(checks) - {"answer"} == set(X.INDEPENDENT) and checks.count("answer") == 4
        assert trace["reproducible_facts"]["disagreements"] == []


def test_no_external_target_and_no_authority(live, committed):
    for trace in (live, committed):
        gate = trace["steps"][-1]["gate"]
        assert gate["external_targets"] == [] and gate["receipts_without_grant_and_witness"] == []
        assert gate["grant_ceilings"] == ["read_only"]
        assert all(s["receipt"]["authority_created"] is False for s in trace["steps"] if "receipt" in s)


def test_every_claim_of_the_committed_trace_resolves_and_tampering_fails(committed):
    assert X.verify(committed) == (True, "chain intact")
    steps = {s["name"]: s for s in committed["steps"]}
    for item, e in committed["exercised"].items():
        step = steps[e["step"]]
        assert (step["ledger_seq"], step["ledger_hash"]) == (e["ledger_seq"], e["ledger_hash"]) and step["witness_id"]
        assert X.T.sha(X.resolve(step["receipt"], e["path"])) == e["value_digest"], item
    edited = copy.deepcopy(committed)
    edited["steps"][0]["receipt"]["state"] = "REFUTED"
    assert not X.verify(edited)[0]
    claimed = copy.deepcopy(committed)
    claimed["exercised"]["L3.semantic"] = claimed["exercised"]["L5.reality_ledger"]
    assert not X.verify(claimed)[0]


def test_a_wrong_number_earns_no_claim(committed):
    """The analysis and its digest agree with each other but not with the recomputation."""
    trace = copy.deepcopy(committed)
    receipt = next(s for s in trace["steps"] if s["name"] == "paid-runners")["receipt"]
    analysis = receipt["operator_analyses"]["fermi_decomposition"]
    analysis["range"]["central"] *= 2
    next(t for t in receipt["transformations"] if t["operator_id"] == "fermi_decomposition")["analysis_digest"] = \
        X.T.sha(analysis)
    assert set(committed["exercised"]) - set(X.exercised(trace)) == {"MM.fermi_decomposition"}


@pytest.mark.parametrize("operator,request_name", [("feedback_loops", "duration-control"),
                                                   ("reversibility", "release-check"),
                                                   ("weakest_link_reasoning", "verifier-rate")])
def test_an_item_loses_its_claim_when_its_operator_is_removed(operator, request_name, monkeypatch):
    from greg.cognition import compiler
    monkeypatch.setattr(compiler, "OPERATORS", tuple(o for o in compiler.OPERATORS if o.operator_id != operator))
    assert f"MM.{operator}" not in X.run(only={request_name})["exercised"]


def test_the_coverage_record_is_the_rebuild_and_every_unmoved_item_says_why(committed):
    before = json.loads(coverage.OUT.with_suffix(".json").read_text())
    record = coverage.build_exercised(before, committed)
    assert coverage.OUT_EXERCISED.with_suffix(".json").read_text() == json.dumps(record, indent=1) + "\n"
    assert coverage.OUT_EXERCISED.with_suffix(".md").read_text() == coverage.markdown_exercised(record, before)
    was = {i["id"]: i["status"] for L in before["layers"].values() for i in L["items"]}
    now = {i["id"]: i["status"] for L in record["layers"].values() for i in L["items"]}
    moved = {i for i in was if was[i] != now[i]}
    assert moved == set(record["exercised"]) == set(committed["exercised"])
    assert {(was[i], now[i]) for i in moved} == {("INTEGRATED", "EXERCISED")}
    assert set(record["still_integrated"]) == set(coverage.NOT_EXERCISED) and "L3.semantic" in coverage.NOT_EXERCISED


def test_a_trace_that_does_not_verify_builds_no_record(committed):
    broken = {**committed, "trace_head": "sha256:0"}
    with pytest.raises(ValueError, match="does not verify"):
        coverage.build_exercised({"layers": {}}, broken)


def test_only_the_development_extract_is_read(tmp_path):
    with pytest.raises(SystemExit, match="not the development extract"):
        X.summarise(tmp_path / "ci_jobs_heldout.json.gz")
