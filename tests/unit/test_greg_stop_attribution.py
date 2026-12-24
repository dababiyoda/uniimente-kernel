"""Only evidence of ownership may justify ending a process. An unidentified child leaves STOP unconfirmed."""
from types import SimpleNamespace
import os

import pytest

from greg import stopping


def drive(tmp_path, monkeypatch, *, owner, preexisting=False):
    # A fake process table and signal recorder keep this test independent of the host's procfs.
    table, signalled = {}, []
    process = (os.getpid(), 800001, "clock01", "synthetic-child")
    if preexisting:
        table[800001] = process
    monkeypatch.setattr(stopping, "process_table", lambda: dict(table))
    def starters():
        if owner == "unreadable":
            raise PermissionError("no per-thread child list")
        if owner == "missing":
            return {}
        return {800001: (-1 if owner == "other" else watch._loop_thread)}

    monkeypatch.setattr(stopping, "_starters", starters)

    def signal(pid, started, signum):
        signalled.append((pid, started))
        del table[pid]

    monkeypatch.setattr(stopping, "_signal", signal)
    body = SimpleNamespace(owns_process=False, layout=SimpleNamespace(stop_file=tmp_path / "STOP"))
    watch = stopping.StopWatch(body)
    table[800001] = process
    watch.notice()
    watch.loop_ended()
    return watch.finish(), signalled


@pytest.mark.parametrize("owner", ["missing", "unreadable"])
def test_unknown_is_not_confirmed_and_never_signalled(tmp_path, monkeypatch, owner):
    report, signals = drive(tmp_path, monkeypatch, owner=owner)
    assert not signals
    assert report["confirmed"] is False
    assert any("ownership" in reason for reason in report["not_confirmed"])


def test_known_other_thread_stays_outside_this_stop(tmp_path, monkeypatch):
    report, signals = drive(tmp_path, monkeypatch, owner="other")
    assert report["confirmed"] is True and not signals


def test_a_process_already_here_is_not_a_new_unknown(tmp_path, monkeypatch):
    report, signals = drive(tmp_path, monkeypatch, owner="missing", preexisting=True)
    assert report["confirmed"] is True and not signals


def test_proven_owner_still_reaches_the_child(tmp_path, monkeypatch):
    report, signals = drive(tmp_path, monkeypatch, owner="mine")
    assert report["confirmed"] is True and signals == [(800001, "clock01")]


@pytest.mark.parametrize("second_observation,confirmed", [
    ("same", True), ("gone", False), ("pid_reused", False),
])
def test_only_the_original_childs_attribution_clears_uncertainty(tmp_path, monkeypatch,
                                                                 second_observation, confirmed):
    table = {}
    threads = {}
    signals = []
    monkeypatch.setattr(stopping, "process_table", lambda: dict(table))
    monkeypatch.setattr(stopping, "_starters", lambda: dict(threads))
    monkeypatch.setattr(stopping, "_signal", lambda *args: signals.append(args))
    body = SimpleNamespace(owns_process=False, layout=SimpleNamespace(stop_file=tmp_path / "STOP"))
    watch = stopping.StopWatch(body)
    table[800001] = (os.getpid(), 800001, "clock01", "synthetic-child")
    watch.notice()
    if second_observation == "gone":
        table.clear()
    else:
        threads[800001] = -1
        if second_observation == "pid_reused":
            table[800001] = (os.getpid(), 800001, "clock02", "different-child")
    watch.loop_ended()
    record = watch.finish()
    assert not signals
    assert record["confirmed"] is confirmed
