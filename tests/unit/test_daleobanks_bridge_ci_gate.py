"""Acceptance E.G4: the in-tree DALEOBANKS bridge tests run against the real organ in CI, and cannot pass by skipping.

The gap record said the bridge tests always skip, because their skip condition looked only for ``../DALEOBANKS/.venv``.
Since 8278f47f the test reads UNIIMENTE_DALEOBANKS_ROOT/UNIIMENTE_DALEOBANKS_PYTHON, and since eb795c7d CI job 8 checks
out DALEOBANKS at a pinned commit, builds its interpreter from the organ's own requirements and runs the file. This pins
that wiring, and that under UNIIMENTE_REQUIRE_ORGANS=1 (which job 8 sets) a missing interpreter fails instead of
skipping: job 8 only counts its skips, so a skip there would be a silent pass.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys

import yaml

ROOT = Path(__file__).resolve().parents[2]
BRIDGE = "tests/unit/test_greg_daleobanks_bridge.py"


def _job_running_the_bridge():
    jobs = yaml.safe_load((ROOT / ".github/workflows/canonical-ci.yml").read_text())["jobs"]
    found = [(name, job, step) for name, job in jobs.items() for step in job.get("steps", [])
             if BRIDGE in str(step.get("run", ""))]
    assert found, f"no CI job runs {BRIDGE}"
    return found


def test_a_ci_job_runs_the_bridge_tests_against_a_pinned_daleobanks_with_its_own_interpreter():
    for _name, job, step in _job_running_the_bridge():
        env = step.get("env", {})
        assert env.get("UNIIMENTE_REQUIRE_ORGANS") == "1"
        root, python = env.get("UNIIMENTE_DALEOBANKS_ROOT", ""), env.get("UNIIMENTE_DALEOBANKS_PYTHON", "")
        assert root.endswith("/organs/daleobanks") and python.endswith("/organs/daleobanks-venv/bin/python")
        checkouts = [s["with"] for s in job["steps"] if str(s.get("uses", "")).startswith("actions/checkout")
                     and (s.get("with") or {}).get("repository") == "dababiyoda/DALEOBANKS"]
        assert [c["path"] for c in checkouts] == ["organs/daleobanks"]
        assert re.fullmatch(r"[0-9a-f]{40}", checkouts[0]["ref"]), "the organ is pinned to one commit"
        builds = " ".join(str(s.get("run", "")) for s in job["steps"])
        assert "python -m venv organs/daleobanks-venv" in builds
        assert "organs/daleobanks-venv/bin/pip install -q -r organs/daleobanks/requirements.txt" in builds


def test_without_the_organ_interpreter_the_bridge_tests_fail_under_the_ci_gate_and_skip_otherwise(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("UNIIMENTE_")}
    env.update(UNIIMENTE_DALEOBANKS_ROOT=str(tmp_path / "no-organ"),
               UNIIMENTE_DALEOBANKS_PYTHON=str(tmp_path / "no-organ/.venv/bin/python"), PYTHONDONTWRITEBYTECODE="1")

    def run(required: bool):
        return subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rs", BRIDGE],
                              cwd=ROOT, env={**env, **({"UNIIMENTE_REQUIRE_ORGANS": "1"} if required else {})},
                              capture_output=True, text=True, timeout=300)
    gated, local = run(True), run(False)
    # Under the gate every test that needs the real organ fails (none skips); the stand-in tests, which need no
    # organ, still run and pass (the line's real_organ fixture, merged at 053f07b2).
    assert gated.returncode != 0 and " skipped" not in gated.stdout, gated.stdout
    assert " error" in gated.stdout or " failed" in gated.stdout, gated.stdout
    assert "no DALEOBANKS interpreter at" in gated.stdout
    assert local.returncode == 0 and " skipped" in local.stdout and " failed" not in local.stdout, local.stdout
