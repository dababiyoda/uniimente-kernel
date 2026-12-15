"""No autonomous busywork: an idle body does nothing that no goal needs (directive section 29, ask S29.A4; unit S29-A).

An idle body here is a running, unpaused body with no live mission (every mission it holds is closed, or it holds
none), no founder-signed goal, and nothing in its inbox or intake. Over hours of the canonical main loop it writes
no ledger record, starts no process and opens no connection: its only output is the local heartbeat file.

Before this test the main loop counted only a paused or held body as idle. An unpaused body with nothing to do
measured compute telemetry every 20 turns (about every 10 minutes at the default tick, 144 ledger records a day),
which also made the ledger unanchored again, so a body with anchoring configured paid a timestamp-authority
round trip for each sample, and fed the compute recommender samples of no work.
"""
from __future__ import annotations

import collections
import socket
import subprocess

from greg.body import Body
from tests.greg_fixtures import Clock, make_body, mission, note_check, signed, drop, workspace, write_strategy
from tests.unit.test_greg_crash_loop_breaker import run_for

HOURS = 6 * 3600


def _records(home) -> list:
    with Body(home) as b:
        return [e.type for e in b.journal.replay("")]


def _spy(monkeypatch) -> collections.Counter:
    calls = collections.Counter()
    real_popen, real_connect = subprocess.Popen, socket.socket.connect

    def popen(*args, **kwargs):
        calls["process"] += 1
        return real_popen(*args, **kwargs)

    def connect(self, address):
        calls["connect"] += 1
        return real_connect(self, address)

    monkeypatch.setattr(subprocess, "Popen", popen)
    monkeypatch.setattr(socket.socket, "connect", connect)
    return calls


def test_an_empty_body_left_running_for_hours_records_nothing_and_starts_nothing(tmp_path, monkeypatch):
    home, _key, _body_id, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as b:
        b.tick()
    before = _records(home)
    calls = _spy(monkeypatch)
    turns, beats = run_for(monkeypatch, home, clock, seconds=HOURS, cap=10_000)
    assert len(turns) >= HOURS / 30 - 2, "the body ran its loop the whole time"
    assert set(beats) == {"RUNNING", "STOPPED"}
    new = collections.Counter(_records(home)[len(before):])
    # A run's own start and stop are the founder's to see; nothing between them is.
    allowed = {"greg.body.booted", "greg.body.stopped"}
    assert {k: n for k, n in new.items() if k not in allowed} == {}, f"an idle body wrote {dict(new)}"
    assert calls == {}, f"an idle body started processes or opened connections: {dict(calls)}"


def test_a_body_whose_only_mission_is_closed_is_idle_too(tmp_path, monkeypatch):
    home, key, body_id, _ = make_body(tmp_path)
    note = workspace(home, "m:done") / "n.txt"
    drop(home, signed(key, body_id, "MISSION", mission(
        "m:done", checks=[note_check("n", note, "ok")], strategies=[write_strategy("w", "n.txt", "ok", ["n"])],
        capabilities=["fs.read", "fs.write"], targets=("fs:*", "workspace:n.txt"))))
    clock = Clock()
    with Body(home, clock=clock) as b:
        for _ in range(5):
            b.tick()
            clock.advance(30)
        assert b.engine.book.missions["m:done"].status == "ACHIEVED"
    before = _records(home)
    run_for(monkeypatch, home, clock, seconds=HOURS, cap=10_000)
    new = collections.Counter(_records(home)[len(before):])
    assert "greg.compute.telemetry" not in new, f"a body with only a closed mission measured itself: {dict(new)}"
    assert set(new) <= {"greg.body.booted", "greg.body.stopped"}, f"a body with only a closed mission wrote {dict(new)}"


def test_a_live_mission_is_still_measured(tmp_path, monkeypatch):
    """The guard narrows idle work only: a body with a mission that is not closed keeps its telemetry."""
    home, key, body_id, _ = make_body(tmp_path)
    note = workspace(home, "m:live") / "n.txt"
    note.parent.mkdir(parents=True)
    note.write_text("ok")
    drop(home, signed(key, body_id, "MISSION", mission(
        "m:live", checks=[note_check("n", note, "ok")], strategies=[write_strategy("w", "n.txt", "ok", ["n"])],
        capabilities=["fs.read", "fs.write"], targets=("fs:*", "workspace:n.txt"),
        closure={"kind": "infinite", "cadence_seconds": 600})))
    clock = Clock()
    run_for(monkeypatch, home, clock, seconds=3600, cap=10_000)
    with Body(home) as b:
        assert b.engine.book.missions["m:live"].status not in ("ACHIEVED", "ABANDONED", "SUPERSEDED")
        assert len(b.journal.replay("compute.telemetry")) >= 1, "a live mission's body is measured"
