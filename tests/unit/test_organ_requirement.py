"""A real-organ test cannot pass CI by skipping (acceptance G.G6, L.G2; tests/organ_requirement.py)."""
from __future__ import annotations

from pathlib import Path
import re
import shlex

import pytest
import yaml

from tests.organ_requirement import ENTRY, SWITCHES, require_organs

ROOT = Path(__file__).resolve().parents[2]
NAMES = ("GREG_TEST_RAILSCOUT", "GREG_TEST_WMI")


@pytest.fixture(autouse=True)
def _unset(monkeypatch):
    for name in (*ENTRY, *SWITCHES):
        monkeypatch.delenv(name, raising=False)


def _checkout(root: Path, name: str) -> Path:
    entry = root / ENTRY[name]
    entry.parent.mkdir(parents=True)
    entry.write_text("")
    return root


@pytest.mark.parametrize("switch", SWITCHES)
def test_an_absent_checkout_skips_unless_the_organs_are_required(tmp_path, monkeypatch, switch):
    monkeypatch.setenv("GREG_TEST_WMI", str(_checkout(tmp_path / "wmi", "GREG_TEST_WMI")))
    with pytest.raises(pytest.skip.Exception, match="GREG_TEST_RAILSCOUT"):
        require_organs(*NAMES)
    monkeypatch.setenv(switch, "1")
    with pytest.raises(pytest.fail.Exception, match="may not be skipped: set GREG_TEST_RAILSCOUT to"):
        require_organs(*NAMES)
    monkeypatch.setenv("GREG_TEST_RAILSCOUT", str(_checkout(tmp_path / "rs", "GREG_TEST_RAILSCOUT")))
    assert require_organs(*NAMES) == ((tmp_path / "rs").resolve(), (tmp_path / "wmi").resolve())


def test_a_name_set_to_something_else_fails_even_when_the_organs_are_optional(tmp_path, monkeypatch):
    """RAILSCOUT's main has no railscout/ package: a skip would hide that the wrong revision was checked out."""
    monkeypatch.setenv("GREG_TEST_RAILSCOUT", str(tmp_path))
    with pytest.raises(pytest.fail.Exception, match="has no railscout/appraise.py"):
        require_organs("GREG_TEST_RAILSCOUT")


def _job8():
    workflow = yaml.safe_load((ROOT / ".github/workflows/canonical-ci.yml").read_text(encoding="utf-8"))
    return workflow["jobs"]["one_machine"]["steps"]


def _pins(steps) -> dict:
    return {s["with"]["repository"]: s["with"] for s in steps
            if str(s.get("uses", "")).startswith("actions/checkout") and (s.get("with") or {}).get("repository")}


def test_job_8_runs_the_signed_missions_over_all_three_real_organs_and_refuses_a_skip():
    steps, pins = _job8(), _pins(_job8())
    assert re.fullmatch(r"[0-9a-f]{40}", pins["dababiyoda/RAILSCOUT"]["ref"]), "pinned by commit"
    [step] = [s for s in steps if (s.get("env") or {}).get("GREG_TEST_RAILSCOUT")]
    env = step["env"]
    for name, repository in (("GREG_TEST_RAILSCOUT", "RAILSCOUT"), ("GREG_TEST_WMI", "WealthMachineIntelligence"),
                             ("GREG_TEST_DALEOBANKS", "DALEOBANKS")):
        assert env[name].endswith("/" + pins[f"dababiyoda/{repository}"]["path"]), name
    assert env["UNIIMENTE_REQUIRE_ORGANS"] == env["GREG_REQUIRE_SUPERVISOR"] == "1"
    pytest_command, count = [shlex.split(line) for line in step["run"].splitlines()]
    cross = "tests/integration/test_greg_cross_organ_mission.py::"
    assert {"tests/unit/test_greg_ventures.py::test_real_organs", cross + "test_signed_venture_mission_over_real_organs",
            cross + "test_supervised_venture_mission_is_reconciled_after_a_kill_inside_its_dispatch",
            "tests/integration/test_greg_daleobanks_venture_mission.py"} <= set(pytest_command)
    assert f"--junitxml={count[-1]}" in pytest_command and "sys.exit(1 if n else 0)" in count[2]
    assert not step.get("continue-on-error") and not step.get("if")


def test_both_workflows_run_the_same_organ_revisions():
    consumer = yaml.safe_load((ROOT / ".github/workflows/railscout-consumer.yml").read_text(encoding="utf-8"))
    pins, mine = _pins(_job8()), _pins(consumer["jobs"]["railscout_consumer"]["steps"])
    assert {r: w["ref"] for r, w in mine.items()} == {r: pins[r]["ref"] for r in mine}
