"""P6 v7 (F9): the runner's own logic on development data only. No held-out run exists or is read here."""
import hashlib
import json

import pytest

pytest.importorskip("ortools")

from cortex.evaluation.composition_lift import run_v7 as R  # noqa: E402
from cortex.evaluation.composition_lift.vpl_metrics import validate_preregistration  # noqa: E402
from cortex.evaluation.data import build_ci_jobs as B  # noqa: E402


def run(run_id, created, jobs):
    return {"run_id": run_id, "created_at": created, "attempt": 1, "event": "push", "head_sha": "0" * 40,
            "jobs": [{"name": n, "conclusion": "success", "started_at": "2026-12-01T00:00:00Z",
                      "completed_at": f"2026-12-01T00:{m:02d}:{s:02d}Z"} for n, (m, s) in jobs.items()]}


def test_the_preregistration_is_complete_and_names_the_committed_dev_extract():
    doc = json.loads(R.PREREG.read_text())
    assert validate_preregistration(doc) == []
    assert doc["data_provenance"]["sha256"] == R._sha(R.DEV)
    assert doc["n_heldout"] == len(R.RUNNER_COUNTS) * R.N_HELDOUT_RUNS
    # unset only while the quantile selection runs; the freeze needs it
    assert doc["static_arm"]["quantile"] in R.QUANTILES or (doc["static_arm"]["quantile"] is None and not R.MANIFEST.exists())


def test_the_dev_extract_is_the_builders_settled_window():
    doc = B.load(R.DEV)
    assert doc["schema"] == B.SCHEMA and doc["workflow_id"] == B.WORKFLOW_ID
    assert doc["window"] == {"start": "2026-11-05T00:00:00Z", "end": "2026-12-14T00:00:00Z"}
    assert all(doc["window"]["start"] <= r["created_at"] < doc["window"]["end"] for r in doc["runs"])
    assert B.encode(doc) == R.DEV.read_bytes()                       # the bytes are the deterministic encoding


def test_items_read_only_earlier_runs_as_history():
    prior = [run(1, "2026-12-01T00:00:00Z", {"a": (1, 0), "b": (2, 0)})]
    later = [run(2, "2026-12-02T00:00:00Z", {"a": (3, 0), "b": (4, 0)}),
             run(3, "2026-12-03T00:00:00Z", {"a": (5, 0), "b": (6, 0)})]
    items = R.items_from(later, prior)
    assert [i["id"] for i in items] == ["2/K2", "2/K3", "3/K2", "3/K3"]
    first, second = items[0], items[2]
    assert first["history"] == {"a": [60], "b": [120]} and first["realized"] == {"a": 180, "b": 240}
    assert second["history"] == {"a": [60, 180], "b": [120, 240]}
    assert R.items_from(later, prior, first=1) == items[:2]


def test_an_unusable_run_is_neither_an_item_nor_history():
    bad = run(9, "2026-12-01T00:00:00Z", {"a": (1, 0), "b": (2, 0)})
    bad["jobs"][0]["conclusion"] = "cancelled"
    assert not R.usable(bad)
    items = R.items_from([run(2, "2026-12-02T00:00:00Z", {"a": (3, 0), "b": (4, 0)})], [bad])
    assert items[0]["history"] == {"a": [], "b": []}


def test_plans_are_scored_by_realized_makespan_and_checked():
    item = {"id": "x", "k": 2, "jobs": ["a", "b", "c"], "realized": {"a": 10, "b": 7, "c": 5},
            "history": {"a": [9] * 30, "b": [8] * 30, "c": [5] * 30}, "run_id": 1, "created_at": "t"}
    assert R.realized_makespan([["a"], ["b", "c"]], item) == 12
    assert R.valid([["a"], ["b", "c"]], item)
    assert not R.valid([["a"], ["b"]], item)                          # a job is missing
    assert not R.valid([["a"], ["b"], ["c"]], item)                   # more runners than K
    assert not R.valid([["a", "a"], ["b", "c"]], item)                # a job twice
    assert R.lpt({"a": 9, "b": 8, "c": 5}, 2) == [["a"], ["b", "c"]]
    assert R.round_robin(["a", "b", "c"], 2) == [["a", "c"], ["b"]]
    assert R.hindsight(item) == 12


def test_an_arm_that_decides_nothing_or_a_wrong_plan_is_costed_at_the_fallback(monkeypatch):
    item = {"id": "x", "k": 2, "jobs": ["a", "b", "c"], "realized": {"a": 10, "b": 7, "c": 5},
            "history": {"a": [9] * 30, "b": [8] * 30, "c": [5] * 30}, "run_id": 1, "created_at": "t"}
    monkeypatch.setitem(R.RUNNERS, "routed", lambda i, q: {"state": "STAGE_ABSTAINED", "plan": None})
    monkeypatch.setitem(R.RUNNERS, "static", lambda i, q: {"state": "ANSWERED", "plan": [["a"], ["b"]]})
    row = R.run_item(item, 0.5, arms=("routed", "static", "lpt_median"))
    assert row["arms"]["routed"]["outcome"] == "fallback" and row["arms"]["static"]["outcome"] == "wrong"
    assert row["arms"]["routed"]["makespan"] == row["arms"]["static"]["makespan"] == row["fallback_makespan"] == \
        row["arms"]["lpt_median"]["makespan"]


def test_the_rule_needs_every_condition():
    def row(routed, best, other):
        arms = {"routed": {"makespan": routed, "outcome": "decided", "seconds": 1.0},
                "forecast_only": {"makespan": other, "outcome": "decided", "seconds": 0.5},
                "pack_only": {"makespan": best, "outcome": "decided", "seconds": 0.5}}
        return {"run_id": 1, "k": 2, "hindsight": min(routed, best), "arms": arms}
    wins = [row(90, 100, 200) for _ in range(10)]
    s = R.summarize(wins, 0.5)
    assert s["best_constituent"] == "pack_only" and s["lift"] is True
    assert R.summarize([row(90, 100, 200) for _ in range(3)], 0.5)["conditions"]["SIGN_TEST"] is False
    losing = R.summarize([row(110, 100, 200) for _ in range(10)], 0.5)
    assert losing["lift"] is False and losing["conditions"]["LOWER_TOTAL_THAN_BEST_CONSTITUENT"] is False


def test_the_heldout_gate_refuses_a_changed_frozen_file(tmp_path, monkeypatch):
    manifest = tmp_path / "freeze.json"
    frozen = R.current_inputs()
    frozen["files"]["greg/cognition/composition.py"] = "0" * 64
    manifest.write_text(json.dumps(frozen))
    monkeypatch.setattr(R, "MANIFEST", manifest)
    assert any("composition.py changed" in p for p in R.heldout_gate())


def test_the_heldout_verdict_recomputes_from_its_retained_rows_and_extracts():
    doc = json.loads((R.ROOT / "docs/evidence/greg-composition-lift/2026-12-15-v7/results-v7.json").read_text())
    summary = R.summarize(doc["rows"], doc["summary"]["static_quantile"])
    assert json.loads(json.dumps(summary)) == doc["summary"] and summary["lift"] is False
    assert (R._sha(R.HELDOUT), R._sha(R.BRIDGE)) == (doc["heldout_extract_sha256"], doc["bridge_extract_sha256"])


def test_the_index_record_restates_the_frozen_report_exactly():
    """The record was added after the run so the evidence index can place it. It may add no figure of its own."""
    folder = R.ROOT / "docs/evidence/greg-composition-lift/2026-12-15-v7"
    raw = (folder / "results-v7.json").read_bytes()
    doc, record = json.loads(raw), json.loads((folder / "index-record-v7.json").read_text())
    assert record["of"].endswith("2026-12-15-v7/results-v7.json") and record["added_after_run"] is True
    assert record["of_sha256"] == "sha256:" + hashlib.sha256(raw).hexdigest()
    assert record["freeze_commit"] == doc["freeze_commit"] and record["limits"]
    assert record["heldout"] == [{"item_id": row["id"], "family": "F9"} for row in doc["rows"]]
    frozen, indexed = doc["summary"], record["summary"]["F9"]
    rule = frozen["routed_vs_best_constituent"]
    assert set(record["summary"]) == {"F9"} and indexed == {
        "n": frozen["items"], "lift": frozen["lift"], "best_constituent": frozen["best_constituent"],
        "routed_wins": rule["wins"], "routed_losses": rule["losses"], "sign_test_p_one_sided": rule["p_one_sided"],
        "conditions": frozen["conditions"],
        "versus": {{"static": "static_composition"}.get(arm, arm): {k: v[k] for k in ("wins", "losses", "ties")}
                   for arm, v in frozen["reported_not_rule"].items()}}
    # it cannot claim to have finished before the window it scored had closed
    assert record["finished_at"][:19] > doc["heldout_window"]["end"][:19]
