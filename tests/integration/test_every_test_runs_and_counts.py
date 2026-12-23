"""Jobs 1 and 9 of canonical-ci.yml run every test once between them, and a failure in job 9 turns it red.

Job 9 is the only run of tests/unit on a change, through verifier/v2/verify.py. These tests are in tests/integration, so
job 1 runs them: a job 9 that no longer reports failures could not report its own. The check on job 1 is in
tests/unit/test_superseded_runs.py, which job 9 runs, for the same reason."""
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = yaml.safe_load((ROOT / ".github/workflows/canonical-ci.yml").read_text(encoding="utf-8"))
UNIT, REST = WORKFLOW["jobs"]["verifier"], WORKFLOW["jobs"]["tests"]


def _runs(job):
    return [step["run"] for step in job["steps"] if "run" in step]


def test_jobs_1_and_9_together_run_every_test_once():
    assert "python -m pytest -q --ignore=tests/unit" in _runs(REST)
    assert _runs(UNIT)[-1] == "python verifier/v2/verify.py"
    assert '"-m", "pytest", "tests/unit", "-v"]' in (ROOT / "verifier/v2/verify.py").read_text(encoding="utf-8")


@pytest.mark.parametrize("job", [REST, UNIT], ids=["job 1", "job 9"])
def test_neither_job_can_be_left_out_or_pass_without_its_tests(job):
    assert not {"if", "needs", "continue-on-error"} & set(job)
    for step in job["steps"]:
        assert "continue-on-error" not in step, step
        assert "if" not in step or "pytest" not in step.get("run", "") and "verify.py" not in step.get("run", ""), step
    for scope in (WORKFLOW, job, *job["steps"]):
        assert not {"PYTEST_ADDOPTS", "PYTEST_PLUGINS"} & set(scope.get("env") or {})
    assert not any("PYTEST_ADDOPTS" in run for run in _runs(job))


def test_job_9_has_what_the_unit_tests_need():
    checkout = next(step for step in UNIT["steps"] if step.get("uses", "").startswith("actions/checkout"))
    assert checkout["with"]["fetch-depth"] == 0, "some tests read the history"
    assert UNIT["timeout-minutes"] >= 180, "it has taken 112 minutes"
    assert "pip install -r requirements-dev.txt -r requirements-cognition.txt" in _runs(UNIT)
    assert any("install -y -q bubblewrap" in run for run in _runs(UNIT))
    [isolation] = [step for step in UNIT["steps"] if "test_greg_worker_isolation.py" in step.get("run", "")]
    assert isolation["env"] == {"GREG_REQUIRE_WORKER_ISOLATION": "1"}, "a skip there is a failure"


def test_no_unit_test_file_is_hidden_from_pytest():
    """A conftest, an option in pyproject.toml or a renamed test can take a file out of every run without a red mark."""
    asked = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    listed = subprocess.run([sys.executable, "-m", "pytest", "tests/unit", "--collect-only", "-q", "-rs",
                             "-p", "no:cacheprovider"],
                            cwd=ROOT, env=asked, capture_output=True, text=True, timeout=600)
    assert listed.returncode == 0, listed.stdout[-2000:]
    collected = {line.split("::")[0] for line in listed.stdout.splitlines() if "::" in line}
    # On a machine without the cognition packages some files skip themselves, and say so. CI installs those packages.
    collected |= set(re.findall(r"^SKIPPED \[\d+\] (\S+?):\d+: could not import ", listed.stdout, re.M))
    on_disk = {str(p.relative_to(ROOT)) for p in (ROOT / "tests/unit").rglob("test_*.py")}
    assert on_disk - collected == set()


def _tree(tmp_path, body):
    """The verifier alone, with one small unit-test file. Its other checks fail there; V2 is read by its own line."""
    shutil.copytree(ROOT / "verifier", tmp_path / "verifier", ignore=shutil.ignore_patterns("runs"))
    (tmp_path / "tests/unit").mkdir(parents=True)
    (tmp_path / "tests/unit/test_few.py").write_text(body, encoding="utf-8")


@pytest.mark.parametrize("verdict, body", [
    ("PASS", "def test_a():\n    pass\n\ndef test_b():\n    pass\n"),
    ("FAIL", "def test_a():\n    pass\n\ndef test_b():\n    assert 0\n"),
    ("FAIL", "import no_such_module\n"),
    ("FAIL", "x = 1\n"),
    ("FAIL", "import os\n\ndef test_a():\n    os._exit(0)\n\ndef test_b():\n    assert 0\n"),
    ("FAIL", "import pytest\n\ndef test_a():\n    pass\n\ndef test_b():\n    pytest.exit('x', returncode=0)\n\n"
             "def test_c():\n    assert 0\n"),
    ("FAIL", "import atexit, os\n\natexit.register(os._exit, 0)\n\ndef test_a():\n    pass\n\ndef test_b():\n    assert 0\n"),
], ids=["all pass", "one fails", "import error", "no tests", "process ended with 0", "pytest ended with 0", "exit code lost"])
def test_v2_passes_only_when_every_unit_test_ran_and_passed(tmp_path, verdict, body):
    _tree(tmp_path, body)
    done = subprocess.run([sys.executable, "verifier/v2/verify.py"], cwd=tmp_path, capture_output=True, text=True,
                          timeout=60)
    [line] = [line for line in done.stdout.splitlines() if line.startswith(("PASS V2:", "FAIL V2:"))]
    assert line.startswith(verdict), done.stdout
    assert done.returncode == 1, "any failed check, V2 or another, exits 1"


def test_the_verifier_exits_0_only_without_a_failed_check(tmp_path):
    """The real tree with its unit tests replaced by one, so V2 is the only check that can fail."""
    tree = tmp_path / "tree"
    shutil.copytree(ROOT, tree, ignore=lambda folder, names: {
        n for n in names if n in {".git", "__pycache__", "runs"} or folder == str(ROOT) and n in {"tests", "docs"}})
    (tree / "tests/unit").mkdir(parents=True)
    (tree / "tests/unit/test_few.py").write_text("def test_a():\n    pass\n", encoding="utf-8")

    def verify():
        done = subprocess.run([sys.executable, "verifier/v2/verify.py"], cwd=tree, capture_output=True, text=True,
                              timeout=60)
        return done.returncode, [line for line in done.stdout.splitlines() if line.startswith("FAIL ")]
    assert verify() == (0, [])
    (tree / "tests/unit/test_few.py").write_text("def test_a():\n    assert 0\n", encoding="utf-8")
    code, failed = verify()
    assert code == 1 and len(failed) == 1 and failed[0].startswith("FAIL V2:")


def test_v2_shows_failures_and_progress_while_it_runs(tmp_path):
    """A run cut off at its time limit has then still named its failures and how far it got."""
    _tree(tmp_path, "import time\n\ndef test_good():\n    pass\n\ndef test_bad():\n    assert 0\n\n"
                    "def test_slow():\n    time.sleep(60)\n")
    run = subprocess.Popen([sys.executable, "verifier/v2/verify.py"], cwd=tmp_path, stdout=subprocess.PIPE, text=True,
                           start_new_session=True)
    try:
        seen = []
        for line in run.stdout:             # ends only at the failure's line, or if the run stops
            seen.append(line)
            if "test_bad FAILED" in line:
                break
        assert "test_bad FAILED" in seen[-1] and run.poll() is None
        assert "V2 at 33%\n" in seen
        assert not any("test_good" in line for line in seen), "a test that passed is not named"
    finally:
        os.killpg(run.pid, signal.SIGKILL)
        run.wait()
