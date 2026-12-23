"""A founder's local STOP holds when the runtime cannot start (directive section 47, ask S47.A4).

``greg run`` reads the STOP file inside its loop, after it has opened the ledger. A body whose ledger does not verify
never gets there: it exits in error, and every supervisor GREG installs restarts a process that exits in error
(launchd KeepAlive{SuccessfulExit=false}, systemd Restart=on-failure, supervisord autorestart=unexpected). These run
the real ``greg run`` process, twice under a real supervisord.
"""
from __future__ import annotations

import contextlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time

import pytest

from greg.body import Layout
from tests.greg_fixtures import drop, make_body, mission, note_check, signed, workspace, write_strategy

ROOT = Path(__file__).resolve().parents[2]


def greg(home, *args):
    return subprocess.run([sys.executable, "-m", "greg", "--home", str(home), *args], capture_output=True, text=True,
                          timeout=120)


@pytest.fixture
def broken(tmp_path):
    home, *_ = make_body(tmp_path)
    ledger = Layout(home).ledger
    lines = ledger.read_text().splitlines(True)
    record = json.loads(lines[1])
    record["ts_utc"] = "2020-01-01T00:00:00Z"
    ledger.write_text("".join([lines[0], json.dumps(record) + "\n", *lines[2:]]))
    return home


def test_a_stop_ends_a_body_that_cannot_open_its_ledger(broken):
    before = Layout(broken).ledger.read_bytes()
    crashed = greg(broken, "run", "--max-ticks", "1")
    assert crashed.returncode not in (0, 2) and "failed verification" in crashed.stderr    # no STOP: still an error
    assert greg(broken, "stop", "--local").returncode == 0
    for _ in range(2):                                              # as the supervisor would start it again
        stopped = greg(broken, "run", "--max-ticks", "1")
        assert stopped.returncode == 0, stopped.stderr[-500:]       # a clean exit: no supervisor restarts it
        assert "stopped (STOP file)" in stopped.stderr and "failed verification" in stopped.stderr
        assert "black-start" in stopped.stderr and "Traceback" not in stopped.stderr
    assert Layout(broken).ledger.read_bytes() == before             # the broken history is evidence: left as it is
    assert greg(broken, "start", "--local").returncode == 0                    # the STOP lifted, the fault shows again
    assert greg(broken, "run", "--max-ticks", "1").returncode not in (0, 2)


def _no_witness(home):
    Layout(home).witness_key.unlink()


def _no_read_roots(home):
    config = json.loads(Layout(home).config.read_text())
    del config["read_roots"]
    Layout(home).config.write_text(json.dumps(config))


def _no_config(home):
    Layout(home).config.unlink()


def _half_a_config(home):
    Layout(home).config.write_text(Layout(home).config.read_text()[:40])


def _empty_history(home):
    Layout(home).ledger.write_text("")


def _absent_builder(home):
    return ("--builder", "claude-code")


@pytest.mark.parametrize("break_it", [_no_witness, _no_read_roots, _no_config, _half_a_config, _empty_history,
                                      _absent_builder])
def test_a_stop_holds_whatever_keeps_the_body_from_starting(tmp_path, monkeypatch, break_it):
    """Some of these fail before the ledger is open and some after it: neither is a reason to disregard a STOP."""
    monkeypatch.setenv("PATH", "/usr/bin:/bin")                     # no Claude Code CLI
    home, *_ = make_body(tmp_path)
    extra = break_it(home) or ()
    failed = greg(home, "run", "--max-ticks", "1", *extra)
    if failed.returncode == 0:
        pytest.skip("this host's body starts all the same")
    Layout(home).stop_file.touch()
    stopped = greg(home, "run", "--max-ticks", "1", *extra)
    assert stopped.returncode == 0, stopped.stderr[-600:]
    assert "stopped (STOP file)" in stopped.stderr and "Traceback" not in stopped.stderr


def test_a_stop_holds_when_an_installed_dependency_is_broken(tmp_path):
    """An upgrade can leave a package GREG imports unusable: the command line itself then fails to load."""
    home, *_ = make_body(tmp_path)
    (tmp_path / "broken" / "cryptography").mkdir(parents=True)
    (tmp_path / "broken" / "cryptography" / "__init__.py").write_text("raise ImportError('broken install')\n")
    env = {**os.environ, "PYTHONPATH": f"{tmp_path / 'broken'}:{ROOT}"}

    def run(*args):
        return subprocess.run([sys.executable, "-m", "greg", *args], capture_output=True, text=True, timeout=60,
                              env=env, cwd=tmp_path)
    assert run("--home", str(home), "run").returncode == 1
    Layout(home).stop_file.touch()
    for where in (("--home", str(home)), (f"--home={home}",)):
        assert run(*where, "run").returncode == 0
        assert run(*where, "status").returncode == 1                # only the body's own process is stopped


def test_an_error_of_a_running_body_is_still_an_error_when_a_stop_arrived_meanwhile(tmp_path, monkeypatch):
    """Its error is for the supervisor and the crash breaker. The loop's own ``finally`` has closed the ledger by the
    time the error gets out, so nothing about the body then says that it had started."""
    from greg import cli
    from greg.body import Body
    home, *_ = make_body(tmp_path)

    def fails(self):
        Layout(home).stop_file.touch()
        raise RuntimeError("mid-loop fault")
    monkeypatch.setattr(Body, "tick", fails)
    with pytest.raises(RuntimeError, match="mid-loop fault"):
        cli.main(["--home", str(home), "run"])


@pytest.mark.parametrize("damaged", [True, False])
def test_a_stopped_body_outlives_the_time_a_supervisor_takes_for_a_failed_start(tmp_path, request, monkeypatch, damaged):
    from greg import cli, service
    home = request.getfixturevalue("broken") if damaged else make_body(tmp_path)[0]
    monkeypatch.setattr(service, "START_SECONDS", 3)
    Layout(home).stop_file.touch()
    began = time.monotonic()
    assert cli.main(["--home", str(home), "run"]) == 0
    assert time.monotonic() - began > 3


@contextlib.contextmanager
def supervised(home, tmp_path):
    """The program GREG writes for supervisord, run by supervisord; yields a reader of supervisord's own log."""
    from greg import service
    from tests.integration.test_greg_body_supervised import supervisor_endpoint
    supervisord = shutil.which("supervisord")
    if supervisord is None:
        pytest.skip("supervisord (requirements-dev) not installed; no substitute supervisor is used")
    (home / "logs").mkdir(exist_ok=True)
    server, ctl = supervisor_endpoint(tmp_path)
    conf, log = tmp_path / "supervisord.conf", tmp_path / "supervisord.log"
    conf.write_text(f"[supervisord]\nnodaemon=true\nlogfile={log}\npidfile={tmp_path / 'sd.pid'}\n" + server +
                    "[rpcinterface:supervisor]\nsupervisor.rpcinterface_factory = "
                    "supervisor.rpcinterface:make_main_rpcinterface\n" + ctl +
                    service.supervisord_program(home, tick_seconds=0.3))
    supervisor = subprocess.Popen([supervisord, "-c", str(conf)], cwd=ROOT, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL)
    try:
        yield log.read_text
    finally:
        supervisor.terminate()
        supervisor.wait(timeout=20)


def _everything(home):
    """History, configuration, witness key and credentials, all damaged at once."""
    layout = Layout(home)
    layout.ledger.write_text(layout.ledger.read_text()[:200])
    layout.config.write_text("{")
    layout.secrets.write_text("{")
    layout.witness_key.unlink()


@pytest.mark.parametrize("damage", [_everything, _no_witness, None], ids=["everything", "one-key", "healthy"])
def test_a_real_supervisor_starts_a_stopped_body_once(tmp_path, damage):
    """As after the machine restarts under a STOP. supervisord calls a process that ends within ``startsecs`` a failed
    start and launches it again whatever its exit status, so a clean exit alone is not enough: a healthy body booted,
    stopped and was booted again."""
    home = make_body(tmp_path)[0]
    if damage:
        damage(home)
    assert greg(home, "stop", "--local").returncode == 0
    with supervised(home, tmp_path) as log:
        time.sleep(8)
        text = log()
    assert text.count("spawned:") == 1 and "exit status 0; expected" in text, text[-1500:]


def test_an_accident_is_recovered_from_and_a_stop_during_another_one_is_not(tmp_path):
    """The supervisor's two duties, on one body: a killed body comes back and does new work, with its credential file
    damaged meanwhile; a body killed just as the founder stops it stays down."""
    from tests.integration.test_greg_body_supervised import heartbeat, wait_for
    home, key, body_id, _ = make_body(tmp_path)

    def running(after=None):
        beat = heartbeat(home)
        return beat["state"] == "RUNNING" and beat["pid"] != after and beat
    with supervised(home, tmp_path) as log:
        first = wait_for(running, what="start")
        Layout(home).secrets.write_text("{")
        os.kill(first["pid"], signal.SIGKILL)
        second = wait_for(lambda: running(first["pid"]), what="recovery")
        note = workspace(home, "m:after") / "n.txt"
        drop(home, signed(key, body_id, "MISSION", mission(
            "m:after", checks=[note_check("n", note, "done")], strategies=[write_strategy("w", "n.txt", "done", ["n"])],
            capabilities=["fs.read", "fs.write"])))
        wait_for(lambda: note.read_text() == "done", what="work after the recovery")
        Layout(home).stop_file.touch()
        with contextlib.suppress(ProcessLookupError):
            os.kill(second["pid"], signal.SIGKILL)
        time.sleep(8)
        text = log()
    assert text.count("spawned:") <= 3 and "exit status 0; expected" in text.split("spawned:")[-1], text[-1500:]
