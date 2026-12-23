"""`greg run` stands by while another process holds the ledger writer (H.G7, the supervisor).

A killed supervisor leaves its Body running as an orphan that holds the writer lock; the supervisor started again
starts a second `greg run`. That second process used to exit at once on WriterConflict, so the supervisor backed off
and gave up. Now Body.run waits, writing nothing, boots the moment the lock is free, and ends the wait cleanly on a
STOP or SIGTERM. Opening a Body anywhere else still refuses a second writer at once.

Real-process evidence: tests/integration/test_greg_supervisor_kill_process.py.
"""
import threading
import time

import pytest

from greg import body as body_module
from greg.body import Body
from provenance.ledger import WriterConflict
from tests.greg_fixtures import make_body


def booted(home):
    with Body(home) as body:
        return [e.payload for e in body.journal.replay("body.booted")]


def ledger_lines(home):
    return (home / "ledger.jsonl").read_bytes().count(b"\n")


def run_in_thread(home, **kwargs):
    result = {}

    def target():
        try:
            result["code"] = Body(home).run(tick_seconds=0.05, **kwargs)
        except BaseException as exc:   # the old behaviour: WriterConflict out of run()
            result["error"] = exc
    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    return thread, result


@pytest.fixture(autouse=True)
def fast_standby(monkeypatch):
    monkeypatch.setattr(body_module, "STANDBY_POLL_SECONDS", 0.1, raising=False)


def test_run_stands_by_while_another_process_writes_then_boots_once_the_writer_is_gone(tmp_path, capsys):
    home, *_ = make_body(tmp_path)
    holder = Body(home).open()          # the orphan: the one writer
    lines = ledger_lines(home)
    thread, result = run_in_thread(home, max_ticks=1)
    time.sleep(1.0)
    assert "error" not in result, f"run() gave up instead of standing by: {result.get('error')!r}"
    assert thread.is_alive(), "the standby is still waiting"
    assert ledger_lines(home) == lines, "the standby writes nothing while another process is the writer"
    holder.close()                      # the orphan dies; the lock goes with it
    thread.join(timeout=30)
    assert not thread.is_alive() and result == {"code": 0}
    boots = booted(home)
    assert len(boots) == 1 and boots[0]["main_loop"] is True
    assert capsys.readouterr().err.count("standing by to take over") == 1   # said once, not once per retry


@pytest.mark.parametrize("how", ["stop file", "signal"])
def test_a_stop_ends_the_standby_with_exit_zero_and_records_nothing(tmp_path, how):
    home, *_ = make_body(tmp_path)
    holder = Body(home).open()
    try:
        lines = ledger_lines(home)
        runner = Body(home)
        result = {}
        thread = threading.Thread(target=lambda: result.update(code=runner.run(tick_seconds=0.05)), daemon=True)
        thread.start()
        time.sleep(0.5)
        assert thread.is_alive()
        if how == "stop file":
            runner.layout.stop_file.write_text("stop")
        else:
            runner.stop_requested = True    # what the SIGTERM handler sets
        thread.join(timeout=10)
        assert not thread.is_alive() and result == {"code": 0}
        assert ledger_lines(home) == lines and runner.ledger is None
    finally:
        holder.close()
    assert booted(home) == [], "a stopped standby never booted"


def test_opening_a_body_outside_the_main_loop_still_refuses_a_second_writer_at_once(tmp_path):
    home, *_ = make_body(tmp_path)
    with Body(home):
        started = time.monotonic()
        with pytest.raises(WriterConflict):
            Body(home).open()
        assert time.monotonic() - started < 1.0
