"""Worker patches pass a static screen and a dependency inspection before acceptance (S35.A2; unit D35-A).

Before this, a worker's patch that its acceptance tests passed was ACCEPTED even when it carried a Python file that
does not parse (no test imported it), a new third-party dependency, or a new network or process reach.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from greg import patch_screen
from tests.unit.test_greg_workers import GOOD, acceptance_envelope, run_mission  # noqa: F401 (autouse fixture)


def verdicts(observed):
    return [o["detail"] for o in observed if o["check_id"] == "work_accepted"]


def appraisal(home) -> dict:
    """The work order's independent appraisal, re-run as the mission's sensor runs it, for its findings."""
    import json
    from greg import workers
    from greg.body import Body, Layout
    from greg.capabilities import BUILTINS, InvocationContext
    config = json.loads(Layout(home).config.read_text())
    with Body(home) as body:
        ctx = InvocationContext(workspace=Layout(home).workspace / "m_work-add-sub",
                                read_roots=tuple(Path(r) for r in config["read_roots"]), secrets=None,
                                manifest=BUILTINS["worker.appraise"][0], journal=body.journal,
                                mission_id="m:work-add-sub")
        return workers.appraise({"order": "add-sub"}, ctx)


def test_a_clean_patch_is_still_accepted(tmp_path, monkeypatch):
    _, _, _, events, observed = run_mission(tmp_path, monkeypatch, GOOD)
    assert "greg.mission.achieved" in events


def test_a_python_file_that_does_not_parse_is_rejected_even_when_no_test_imports_it(tmp_path, monkeypatch):
    edits = {**GOOD, "pkg/helper.py": "def broken(:\n    return 1\n"}
    home, _, _, events, observed = run_mission(tmp_path, monkeypatch, edits)
    assert "greg.mission.achieved" not in events
    assert any("'REJECTED'" in d for d in verdicts(observed)), verdicts(observed)
    result = appraisal(home)
    assert result["verdict"] == "REJECTED"
    assert any("pkg/helper.py does not parse" in f for f in result["findings"]), result["findings"]


def test_a_new_dependency_waits_for_the_founder(tmp_path, monkeypatch):
    edits = {**GOOD, "requirements.txt": "left-pad==1.0\n"}
    home, _, _, events, observed = run_mission(tmp_path, monkeypatch, edits,
                                               allowed=("pkg/*", "tests/*", "requirements.txt"))
    assert "greg.mission.achieved" not in events
    assert any("NEEDS_FOUNDER_DECISION" in d for d in verdicts(observed)), verdicts(observed)
    result = appraisal(home)
    assert result["verdict"] == "NEEDS_FOUNDER_DECISION"
    assert any("left-pad==1.0" in f for f in result["findings"]), result["findings"]
    assert result["static_screen"]["dependencies"][0]["added"] == ["left-pad==1.0"]


def test_a_new_network_reach_waits_for_the_founder(tmp_path, monkeypatch):
    edits = {**GOOD, "pkg/calc.py": "import urllib.request\n\n" + GOOD["pkg/calc.py"]}
    home, _, _, events, observed = run_mission(tmp_path, monkeypatch, edits)
    assert "greg.mission.achieved" not in events
    assert any("NEEDS_FOUNDER_DECISION" in d for d in verdicts(observed)), verdicts(observed)
    result = appraisal(home)
    assert result["verdict"] == "NEEDS_FOUNDER_DECISION"
    assert any("network:urllib" in f for f in result["findings"]), result["findings"]


# The screen alone, on bytes.

def _screen(new: dict, base: dict) -> dict:
    return patch_screen.screen(sorted(new), lambda p: new.get(p), lambda p: base.get(p))


def test_reach_already_in_the_base_is_not_new():
    base = {"pkg/a.py": b"import subprocess\n"}
    new = {"pkg/a.py": b"import subprocess\n\nX = 1\n"}
    assert _screen(new, base)["reach"] == []


@pytest.mark.parametrize("source, expected", [
    (b"import socket\n", "network:socket"),
    (b"from http.client import HTTPSConnection\n", "network:http"),
    (b"import os\nos.system('x')\n", "process:os.system()"),
    (b"import subprocess as sp\n", "process:subprocess"),
    (b"eval('1')\n", "dynamic:eval()"),
    (b"__import__('os')\n", "dynamic:__import__()"),
])
def test_each_kind_of_new_reach_is_named(source, expected):
    assert _screen({"pkg/a.py": source}, {})["reach"] == [{"path": "pkg/a.py", "new": [expected]}]


def test_dependency_lines_added_and_removed_are_listed_and_comments_ignored():
    base = {"requirements.txt": b"# pinned\nalpha==1\nbeta==2\n"}
    new = {"requirements.txt": b"# pinned, refreshed\nalpha==1\ngamma==3\n"}
    [dep] = _screen(new, base)["dependencies"]
    assert dep == {"path": "requirements.txt", "added": ["gamma==3"], "removed": ["beta==2"], "state": "changed"}


def test_a_comment_only_change_to_a_dependency_file_is_not_a_dependency_change():
    assert _screen({"requirements.txt": b"# a\nalpha==1\n"}, {"requirements.txt": b"# b\nalpha==1\n"})["dependencies"] == []


@pytest.mark.parametrize("path", ["pyproject.toml", "sub/package.json", "Cargo.lock", ".gitmodules", "x.pth",
                                  "requirements-dev.txt"])
def test_dependency_files_are_recognized(path):
    assert patch_screen.dependency_file(path)


def test_a_deleted_dependency_file_is_reported():
    [dep] = _screen({"go.mod": None}, {"go.mod": b"module x\n"})["dependencies"]
    assert dep["state"] == "deleted"


def test_undecodable_python_is_a_syntax_finding():
    [item] = _screen({"pkg/a.py": b"\xff\xfe\x00"}, {})["syntax"]
    assert item["path"] == "pkg/a.py"


def test_findings_say_which_way_the_verdict_goes():
    result = {"syntax": [{"path": "a.py", "error": "SyntaxError at line 1"}], "dependencies": [], "reach": []}
    sentences, reject, founder = patch_screen.findings(result)
    assert reject and not founder and "a.py does not parse" in sentences[0]
    result = {"syntax": [], "dependencies": [], "reach": [{"path": "a.py", "new": ["network:socket"]}]}
    assert patch_screen.findings(result)[1:] == (False, True)
