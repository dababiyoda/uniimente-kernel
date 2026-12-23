"""The red-team reviewer package (tools/redteam/, gap I.G3) holds a sound threat model and reports what actually ran.

``check`` must refuse a model that names a missing test, leaves a Mission I requirement out, or has an attack class
with no test; ``run`` must read outcomes from pytest's JUnit report and never count a skipped or uncollected test as
passed. The runs here use a two-class model over a planted test file, not the real scenarios (those take minutes).
"""
from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("redteam", ROOT / "tools" / "redteam" / "redteam.py")
redteam = importlib.util.module_from_spec(spec)
spec.loader.exec_module(redteam)


def test_the_shipped_threat_model_is_sound():
    model = redteam.load()
    assert redteam.problems(model) == []
    assert len(model["attack_classes"]) == 14, "the Section 13 attack map has 14 classes"
    assert "self-test" in redteam.INDEPENDENCE and "I.G3" in redteam.INDEPENDENCE


def test_every_mission_i_requirement_is_in_the_model_and_its_tests_come_from_the_manifest():
    model = redteam.load()
    mission = next(m for m in json.loads((ROOT / "acceptance/missions.json").read_text())["missions"] if m["id"] == "I")
    assert set(model["mission_requirements"]["requirements"]) == {r["id"] for r in mission["requirements"]}
    assert redteam.requirement_nodes(model) == {r["id"]: r["tests"] for r in mission["requirements"]}
    assert "tests/" not in json.dumps(model["mission_requirements"]), "requirement tests are read, never copied"


@pytest.mark.parametrize("break_it, says", [
    (lambda m: m["attack_classes"][0]["nodes"].append("tests/unit/test_nothing_here.py::test_x"), "no such test file"),
    (lambda m: m["attack_classes"][1]["nodes"].append(m["attack_classes"][1]["nodes"][0] + "_gone"), "is not defined"),
    (lambda m: m["attack_classes"][2].update(nodes=[]), "names no test"),
    (lambda m: m["mission_requirements"]["requirements"].remove("I3"), "requirement I3 is not in the threat model"),
    (lambda m: m["mission_requirements"]["requirements"].append("I99"), "lists I99"),
    (lambda m: m["attack_classes"].append(dict(m["attack_classes"][0])), "ids repeat"),
    (lambda m: m.update(out_of_scope=[]), "no out of scope"),
    (lambda m: m.update(attack_classes=[]), "names no attack class"),
])
def test_check_refuses_a_model_a_reviewer_could_not_rely_on(break_it, says):
    model = copy.deepcopy(redteam.load())
    break_it(model)
    assert any(says in p for p in redteam.problems(model)), redteam.problems(model)


PLANTED = '''
import pytest

def test_holds():
    assert True

def test_breaks():
    assert False

def test_cannot_run_here():
    pytest.skip("no facility")

@pytest.mark.parametrize("n", [1, 2])
def test_each(n):
    assert n == 1
'''


def test_run_reports_each_outcome_and_never_counts_a_skip_as_a_pass(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    (root / "tests").mkdir(parents=True)
    (root / "tests" / "test_planted.py").write_text(PLANTED)
    (root / "acceptance").mkdir()
    (root / "acceptance" / "missions.json").write_text(json.dumps({"missions": [
        {"id": "I", "requirements": [{"id": "I1", "tests": ["tests/test_planted.py::test_holds"]}]}]}))
    f = "tests/test_planted.py::"
    model = {"attack_classes": [
        {"id": "held", "name": "held", "nodes": [f + "test_holds"]},
        {"id": "mixed", "name": "mixed", "nodes": [f + "test_cannot_run_here", f + "test_each", f + "test_breaks",
                                                   f + "test_absent"]}],
        "mission_requirements": {"mission": "I", "requirements": ["I1"]}}
    report = redteam.run(model, tmp_path / "out", root=root)
    nodes = {k: v for c in report["attack_classes"] for k, v in c["nodes"].items()}
    assert nodes == {f + "test_holds": "PASSED", f + "test_cannot_run_here": "SKIPPED", f + "test_each": "FAILED",
                     f + "test_breaks": "FAILED", f + "test_absent": "NOT_COLLECTED"}
    assert [c["outcome"] for c in report["attack_classes"]] == ["PASSED", "FAILED"]
    assert report["requirements"] == {"I1": {"outcome": "PASSED", "nodes": {f + "test_holds": "PASSED"}}}
    assert report["counts"]["SKIPPED"] == 1 and report["counts"]["PASSED"] == 1
    assert set(report["test_files"]) == {"tests/test_planted.py"} and report["test_files"]["tests/test_planted.py"].startswith("sha256:") \
        and len(report["test_files"]["tests/test_planted.py"]) == 71
    assert {"head", "clean_tree", "environment", "threat_model_sha256", "independence"} <= set(report)
    assert json.loads((tmp_path / "out" / "report.json").read_text()) == report


def test_a_class_whose_only_test_skipped_is_skipped_not_passed():
    assert redteam.rollup("tests/a.py::test_x", {"tests/a.py::test_x": "SKIPPED"}) == "SKIPPED"
    assert redteam.rollup("tests/a.py::test_x", {"tests/a.py::test_x[1]": "PASSED", "tests/a.py::test_x[2]": "SKIPPED"}) \
        == "SKIPPED"
    assert redteam.rollup("tests/a.py::test_x", {}) == "NOT_COLLECTED"
