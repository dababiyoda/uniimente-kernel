"""Directive section 73: the forty-item final report is computed from evidence, and an item that cannot be computed
is marked instead of written in (acceptance/final_report.py, `python -m acceptance final-report`)."""
from __future__ import annotations

import copy
import json
import re
import subprocess
from pathlib import Path

import pytest

from acceptance import ROOT, directive
from acceptance import final_report as fr

SOURCE = ROOT / directive.SOURCE


@pytest.fixture(scope="module")
def triple():
    return directive.defaults()


def _git_head() -> str | None:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True,
                                       stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


needs_git = pytest.mark.skipif(_git_head() is None, reason="needs the repository's git history")


@pytest.fixture(scope="module")
def head():
    return _git_head() or "f" * 40


def _ci(sha: str, *runs: tuple[str, str, str]) -> dict:
    return {"check_runs": [{"head_sha": sha, "name": n, "status": st, "conclusion": c} for n, st, c in runs]}


def _section_73_items() -> list[str]:
    text = SOURCE.read_text(encoding="utf-8")
    start = text.index("73. REQUIRED FINAL REPORT")
    block = text[start:text.index("Never inflate completeness.", start)]
    return [m.group(2).strip() for m in re.finditer(r"^(\d{1,2})\. (.+)$", block, re.M)
            if not m.group(2).startswith("REQUIRED FINAL REPORT")]


def test_the_report_carries_section_73s_forty_items_in_order(triple):
    assert list(fr.ITEMS) == _section_73_items() and len(fr.ITEMS) == 40
    rep = fr.final_report(*triple)
    assert [i["title"] for i in rep["items"]] == list(fr.ITEMS)
    assert [i["n"] for i in rep["items"]] == list(range(1, 41))
    assert fr.report_problems(rep) == []


def test_an_item_without_its_input_is_not_recorded_and_carries_no_value(triple):
    rep = fr.final_report(*triple)
    rows = {i["n"]: i for i in rep["items"]}
    for n in (31, 32, 33):                       # no --since, no recorded run, no CI record
        assert rows[n]["basis"] == "NOT_RECORDED" and rows[n]["value"] is None and rows[n]["reason"]
    assert rep["summary"]["report_complete"] is False


def test_every_computed_item_names_its_sources(triple):
    rep = fr.final_report(*triple)
    assert all(i["sources"] for i in rep["items"] if i["basis"] == "COMPUTED")


@needs_git
def test_the_report_is_complete_only_when_all_forty_are_computed(triple, head):
    outcomes = {"tests/unit/test_final_report.py::x": {"outcome": "passed", "reason": ""}}
    ci = _ci(head, ("Canonical CI", "completed", "success"))
    rep = fr.final_report(*triple, outcomes=outcomes, since="HEAD", ci=ci, head=head)
    assert rep["summary"]["by_basis"] == {"COMPUTED": 40, "NOT_RECORDED": 0, "PROSE_ONLY": 0}
    assert rep["summary"]["report_complete"] is True
    assert fr.report_problems(rep) == []


@needs_git
def test_a_complete_report_never_says_the_prompt_is_built_unless_the_directive_report_does(triple, head):
    ci = _ci(head, ("Canonical CI", "completed", "success"))
    rep = fr.final_report(*triple, outcomes={}, since="HEAD", ci=ci, head=head)
    drep = directive.directive_report(*triple, {})
    assert rep["summary"]["prompt_completely_built"] == drep["summary"]["prompt_completely_built"]
    assert rep["summary"]["every_section_done"] == drep["summary"]["every_section_done"]
    reality = rep["items"][4]
    assert reality["value"]["prompt_completely_built"] == drep["summary"]["prompt_completely_built"]


def test_a_ci_record_of_another_commit_says_nothing_about_this_one(triple, head):
    rep = fr.final_report(*triple, ci=_ci("0" * 40, ("Canonical CI", "completed", "success")), head=head)
    ci = rep["items"][32]
    assert ci["basis"] == "NOT_RECORDED" and "not this tree's commit" in ci["reason"] and ci["value"] is None
    mixed = _ci(head, ("a", "completed", "success"))
    mixed["check_runs"].append({"head_sha": "1" * 40, "name": "b", "status": "completed", "conclusion": "success"})
    assert fr.final_report(*triple, ci=mixed, head=head)["items"][32]["basis"] == "NOT_RECORDED"


def test_a_failing_or_pending_check_is_named_and_the_run_is_not_green(triple, head):
    ci = _ci(head, ("unit", "completed", "success"), ("job 10b", "completed", "failure"), ("slow", "in_progress", None))
    value = fr.final_report(*triple, ci=ci, head=head)["items"][32]["value"]
    assert value["failing"] == ["job 10b"] and value["pending"] == ["slow"] and value["all_green"] is False
    waiting = _ci(head, ("unit", "completed", "success"), ("slow", "in_progress", None))
    assert fr.final_report(*triple, ci=waiting, head=head)["items"][32]["value"]["all_green"] is False
    green = _ci(head, ("unit", "completed", "success"))
    assert fr.final_report(*triple, ci=green, head=head)["items"][32]["value"]["all_green"] is True


def test_a_recorded_failure_is_negative_evidence(triple):
    outcomes = {"tests/unit/a.py::t": {"outcome": "failed", "reason": "x"},
                "tests/unit/b.py::t": {"outcome": "error", "reason": "y"},
                "tests/unit/c.py::t": {"outcome": "passed", "reason": ""}}
    rows = fr.final_report(*triple, outcomes=outcomes)["items"]
    assert rows[31]["value"]["by_outcome"] == {"error": 1, "failed": 1, "passed": 1}
    assert rows[33]["value"]["failed_or_errored_nodes"] == ["tests/unit/a.py::t", "tests/unit/b.py::t"]


def test_a_status_item_is_not_recorded_when_its_section_moved(triple):
    doc = copy.deepcopy(triple[0])
    for s in doc["sections"]:
        if s["n"] == 31:
            s["heading"] = "SOMETHING ELSE"
    row = fr.final_report(doc, *triple[1:])["items"][22]           # item 23, COMPUTER-USE STATUS
    assert row["basis"] == "NOT_RECORDED" and "section 31" in row["reason"] and row["value"] is None


def test_a_subsystem_is_done_only_when_every_section_it_rests_on_is_done():
    def rep(*statuses):
        return {"sections": [{"n": n, "heading": h, "status": st, "asks": []}
                             for (n, h), st in zip(fr.STATUS_SECTIONS[21].items(), statuses)]}
    assert fr._section_status(21, rep("DONE", "DONE", "DONE"))["value"]["status"] == "DONE"
    assert fr._section_status(21, rep("DONE", "OPEN", "DONE"))["value"]["status"] == "PARTIAL"
    assert fr._section_status(21, rep("OPEN", "OPEN", "OPEN"))["value"]["status"] == "OPEN"


def test_every_status_item_rests_on_sections_that_exist(triple):
    headings = {s["n"]: s["heading"] for s in triple[0]["sections"]}
    for n, sections in fr.STATUS_SECTIONS.items():
        assert 20 <= n <= 30
        assert all(headings[k] == v for k, v in sections.items()), n
    assert sorted(fr.STATUS_SECTIONS) == list(range(20, 31))


def test_an_intent_file_that_names_no_intent_is_reported_not_dropped(tmp_path):
    (tmp_path / "docs/intent").mkdir(parents=True)
    (tmp_path / "docs/intent/INTENT-20261215-A.json").write_text(json.dumps(
        {"intent_id": "INTENT-20261215-A", "status": "active", "conflicts": ["x"]}))
    (tmp_path / "docs/intent/INTENT-20261215-B.json").write_text(json.dumps({"title": "no id"}))
    (tmp_path / "docs/intent/broken.json").write_text("{")
    records, unreadable = fr.intent_records(tmp_path)
    assert [r["id"] for r in records] == ["INTENT-20261215-A"] and records[0]["date"] == "2026-12-15"
    assert unreadable == ["docs/intent/INTENT-20261215-B.json", "docs/intent/broken.json"]


@needs_git
def test_the_change_since_a_ref_lists_files_and_the_capability_delta(triple):
    row = fr.final_report(*triple, since="HEAD~1")["items"][30]
    assert row["basis"] == "COMPUTED" and row["value"]["since"] == "HEAD~1"
    assert set(row["value"]["capability_delta"]) == {"gained", "rose", "lost", "unproven"}
    with pytest.raises(fr.ReportError):
        fr.final_report(*triple, since="no-such-ref-anywhere")


@pytest.mark.parametrize("tamper, needle", [
    (lambda r: r["summary"].update(report_complete=True), "calls the report complete"),
    (lambda r: r["items"][31].update(value={"nodes": 9}), "uncomputed item carries a value"),
    (lambda r: r["items"][32].pop("reason"), "without saying why"),
    (lambda r: r["items"].pop(7), "all forty items"),
    (lambda r: r["items"][0].update(sources=[]), "no named source"),
    (lambda r: r["summary"].update(prompt_completely_built=True), "prompt_completely_built differs"),
    (lambda r: r["items"][5].update(basis="PROSE_ONLY", value=None), "without naming the prose"),
    (lambda r: r["items"][5].update(basis="DONE"), "is not one of"),
])
def test_an_inflated_report_is_refused(triple, tamper, needle):
    rep = fr.final_report(*triple)
    tamper(rep)
    assert any(needle in p for p in fr.report_problems(rep)), fr.report_problems(rep)


def test_the_command_prints_the_report_and_marks_what_it_could_not_compute(capsys):
    from acceptance.__main__ import main
    assert main(["final-report"]) == 0
    out = capsys.readouterr().out
    assert "40. FOUNDER DECISIONS REQUIRED" in out and "[NOT RECORDED:" in out
    assert "report complete: NO" in out and "prompt completely built: NO" in out
    assert main(["final-report", "--since", "no-such-ref-anywhere"]) == 2


def test_a_report_missing_its_inputs_is_never_complete_even_when_the_rest_is_computed(triple, head):
    for missing in ("outcomes", "since", "ci"):
        kw = {"outcomes": {}, "since": "HEAD" if _git_head() else None,
              "ci": _ci(head, ("Canonical CI", "completed", "success")), "head": head}
        kw[missing] = None
        assert fr.final_report(*triple, **kw)["summary"]["report_complete"] is False, missing
