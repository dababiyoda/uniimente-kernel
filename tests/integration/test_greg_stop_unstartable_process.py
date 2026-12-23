"""A founder's local STOP holds when the runtime cannot start (directive section 47, ask S47.A4).

``greg run`` reads the STOP file inside its loop, after it has opened the ledger. A body whose ledger does not verify
never gets there: it exits in error, and every supervisor GREG installs restarts a process that exits in error
(launchd KeepAlive{SuccessfulExit=false}, systemd Restart=on-failure, supervisord autorestart=unexpected). These run
the real ``greg run`` process.
"""
from __future__ import annotations

import json
import subprocess
import sys

import pytest

from greg.body import Layout
from tests.greg_fixtures import make_body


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


def test_an_error_after_the_ledger_opened_is_still_an_error_under_a_stop(tmp_path, monkeypatch):
    """Such a body had started: its error is for the supervisor and the crash breaker, whatever the STOP file says."""
    from greg import cli
    from greg.body import Body
    home, *_ = make_body(tmp_path)

    def fails(self, **k):
        self.open()
        Layout(home).stop_file.touch()
        raise RuntimeError("mid-loop fault")
    monkeypatch.setattr(Body, "run", fails)
    with pytest.raises(RuntimeError, match="mid-loop fault"):
        cli.main(["--home", str(home), "run"])
