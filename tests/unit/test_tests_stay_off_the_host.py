"""The suite does not use the home folder, credentials or keyring of whoever runs it (directive 2026-12-23).

Each case starts pytest in its own process under an invented person's environment, with this repository's conftest.py,
and has one test, and a process that test starts, report what they can see."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

import conftest

ROOT = Path(__file__).resolve().parents[2]
NAMES = ("HOME", "OPENAI_API_KEY", "GH_TOKEN", "AWS_SECRET_ACCESS_KEY", "SSH_AUTH_SOCK", "DBUS_SESSION_BUS_ADDRESS",
         "XDG_RUNTIME_DIR", "GREG_HOME")
REPORT = f'''
import json, os, subprocess, sys
AT_IMPORT = {{n: os.environ.get(n) for n in {NAMES!r}}}
SHOW = "import json, os; from pathlib import Path; print(json.dumps([{{n: os.environ.get(n) for n in {NAMES!r}}}, str(Path.home())]))"


def test_report():
    child, home = json.loads(subprocess.run([sys.executable, "-c", SHOW], capture_output=True, text=True).stdout)
    open("report.json", "w").write(json.dumps([AT_IMPORT, child, home]))
'''


def seen(tmp_path, **extra):
    """What a test module sees when it is imported, what a process it starts sees, and that process's home."""
    person, suite = tmp_path / "person", tmp_path / "suite"
    person.mkdir()
    suite.mkdir()
    (person / ".gitconfig").write_text("[user]\n\tname = Someone Real\n")
    shutil.copy(ROOT / "conftest.py", suite)
    (suite / "test_report.py").write_text(REPORT)
    env = {"PATH": os.environ["PATH"], "HOME": str(person), "OPENAI_API_KEY": "real", "GH_TOKEN": "real",
           "AWS_SECRET_ACCESS_KEY": "real", "SSH_AUTH_SOCK": "/real/agent", "DBUS_SESSION_BUS_ADDRESS": "unix:path=/real",
           "XDG_RUNTIME_DIR": "/real/run", "GREG_HOME": str(person / "body"),
           "PYTHONUSERBASE": os.environ["PYTHONUSERBASE"], **extra}
    run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=suite, env=env,
                         capture_output=True, text=True, timeout=60)
    report = suite / "report.json"
    return person, run, json.loads(report.read_text()) if report.exists() else None


def test_nothing_of_the_host_reaches_a_test_or_a_process_it_starts(tmp_path):
    person, run, (module, child, home) = seen(tmp_path)
    assert run.returncode == 0, run.stdout
    assert module == child
    assert {n for n, v in child.items() if v is not None} == {"HOME", "DBUS_SESSION_BUS_ADDRESS"}
    assert child["DBUS_SESSION_BUS_ADDRESS"] == "disabled:"
    assert home == child["HOME"] != str(person)
    assert not Path(home).exists()                                               # and nothing is left behind


@pytest.mark.parametrize("part, back", [("home", {"HOME", "XDG_RUNTIME_DIR", "GREG_HOME"}),
                                        ("credentials", {"OPENAI_API_KEY", "GH_TOKEN", "AWS_SECRET_ACCESS_KEY"}),
                                        ("agents", {"SSH_AUTH_SOCK", "DBUS_SESSION_BUS_ADDRESS"})])
def test_a_named_part_and_only_that_part_comes_back(tmp_path, part, back):
    person, run, (_, child, _) = seen(tmp_path, GREG_TESTS_USE_HOST=part)
    real = {n for n, v in child.items() if v and ("real" in v or str(person) in v)}
    assert run.returncode == 0 and real == back
    assert person.exists()


@pytest.mark.parametrize("extra", [{"GREG_TESTS_USE_HOST": "all"}, {"TMPDIR": "/nonexistent"}])
def test_when_isolation_cannot_be_set_up_no_test_runs(tmp_path, extra, monkeypatch):
    """Never a fall back to the host's own: an unknown name, or no place for the temporary home, stops the run."""
    if "TMPDIR" in extra:
        monkeypatch.setattr(conftest.tempfile, "mkdtemp", lambda **k: (_ for _ in ()).throw(OSError("no space")))
        with pytest.raises(OSError):
            conftest.keep_off_the_host({"HOME": "/home/someone"})
        return
    _, run, report = seen(tmp_path, **extra)
    assert run.returncode != 0 and report is None and "GREG_TESTS_USE_HOST names" in run.stdout + run.stderr


def test_a_run_removes_only_the_home_it_made(tmp_path):
    """A run inside another one, told to use the home it was given, leaves the outer run's temporary home alone."""
    outer = tmp_path / "greg-tests-home-outer"
    outer.mkdir()
    _, run, (_, child, _) = seen(tmp_path, GREG_TESTS_USE_HOST="home", HOME=str(outer))
    assert run.returncode == 0 and child["HOME"] == str(outer) and outer.exists()


def test_what_is_not_a_credential_is_left_alone():
    env = {"HOME": "/h", "PATH": "/bin", "COURIER_TOKEN": "x", "GIT_CONFIG_KEY_0": "k", "TOKENIZERS_PARALLELISM": "false",
           "KEYBOARD": "us", "MONKEY": "1", "GOOGLE_APPLICATION_CREDENTIALS": "/f", "SESSION_TOKEN_FILE": "/f"}
    conftest.keep_off_the_host(env, scratch="/tmp/x")
    assert {"PATH", "TOKENIZERS_PARALLELISM", "KEYBOARD", "MONKEY"} <= set(env) and env["HOME"] == "/tmp/x"
    assert not {"COURIER_TOKEN", "GIT_CONFIG_KEY_0", "GOOGLE_APPLICATION_CREDENTIALS", "SESSION_TOKEN_FILE"} & set(env)
