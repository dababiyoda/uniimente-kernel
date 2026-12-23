"""Mission K (founder shutdown), K1, K3 and K4 at the real-process tier: STOP during a turn, a kill, and a spent STOP.

The Body is its own OS process (``python -m greg run``, unmodified). The turn is held open without patching it: the
first mission's sensor is ``git.inspect`` on a repository whose ``.git/config`` is a FIFO, so the ``git`` the sensor
runs blocks on opening it. A non-blocking open of the FIFO for writing succeeds only once a reader has it open, so
the test knows the Body is inside the sensor call; it then delivers the founder's signed BODY_STOP and only after
that lets the sensor return. Everything the Body does next happened after the founder's STOP reached it.

Every key is a per-test Ed25519 key, not Alfonso's. What is measured here is what STOP admits, not how long it takes.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

import pytest

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from greg.body import Body, Layout, observe
from greg.founder import sign_command
from tests.greg_fixtures import drop, make_body, mission, note_check, workspace, write_strategy

ROOT = Path(__file__).resolve().parents[2]
ENV = {**os.environ, "PYTHONPATH": str(ROOT)}
FIRST, SECOND = "m:first", "m:second"


def start(home: Path, log: Path, *args: str) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-m", "greg", "--home", str(home), "run", "--tick-seconds", "0.1", *args],
                            cwd=ROOT, env=ENV, stdout=log.open("a"), stderr=subprocess.STDOUT)


def end(body: subprocess.Popen, sig=signal.SIGTERM) -> int:
    if body.poll() is None:
        body.send_signal(sig)
    try:
        return body.wait(timeout=30)
    except subprocess.TimeoutExpired:
        body.kill()
        return body.wait(timeout=10)


def events(home: Path, prefix: str) -> list[dict]:
    with observe(home, actor="spiffe://uniimente.internal/greg/stop-process-test") as journal:
        return [e.payload for e in journal.replay(prefix)]


def admitted(home: Path) -> int:
    """How many acts the Gate has dispatched, sensors included: one ``grant_dispatch`` record each."""
    with observe(home, actor="spiffe://uniimente.internal/greg/stop-process-test") as journal:
        return len(journal.ledger.by_type("grant_dispatch"))


def wait_for(predicate, *, timeout=30, what="condition"):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            value = predicate()
        except (FileNotFoundError, json.JSONDecodeError, ValueError, KeyError):
            value = None
        if value:
            return value
        time.sleep(0.1)
    raise AssertionError(f"timed out waiting for {what}")


class HeldRepository:
    """A git repository whose configuration is a FIFO until ``release``: a ``git`` that reads it waits."""

    def __init__(self, path: Path):
        self.path, self.config = path, path / ".git" / "config"
        subprocess.run(["git", "init", "-q", str(path)], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                        "--allow-empty", "-m", "base"], check=True, capture_output=True)
        self.real = self.config.read_bytes()
        self.config.unlink()
        os.mkfifo(self.config)
        self.writer = None

    def held(self) -> bool:
        try:
            self.writer = os.open(self.config, os.O_WRONLY | os.O_NONBLOCK)
        except OSError:           # ENXIO: nothing is reading it
            return False
        return True

    def release(self) -> None:
        """Later reads find the real configuration; the reader that is waiting gets the same bytes now."""
        regular = self.config.with_name("config.regular")
        regular.write_bytes(self.real)
        regular.replace(self.config)
        os.set_blocking(self.writer, True)
        os.write(self.writer, self.real)
        os.close(self.writer)
        self.writer = None


@pytest.fixture
def world(tmp_path):
    home, key, body_id, data = make_body(tmp_path)
    repo = HeldRepository(data / "repo")
    notes = {mid: workspace(home, mid) / "n.txt" for mid in (FIRST, SECOND)}
    inspect = {"check_id": "read", "description": "the repository is read",
               "sensor": {"capability": "git.inspect", "params": {"path": str(repo.path)}, "target": "fs:repo"},
               "predicate": {"op": "equals", "field": "dirty", "value": False}}
    first = mission(FIRST, checks=[inspect, note_check("n", notes[FIRST], FIRST)], priority=90,
                    strategies=[write_strategy("w", "n.txt", FIRST, ["n"])],
                    capabilities=["fs.read", "fs.write", "git.inspect"], targets=("fs:*", "workspace:n.txt"))
    second = mission(SECOND, checks=[note_check("n", notes[SECOND], SECOND)], priority=10,
                     strategies=[write_strategy("w", "n.txt", SECOND, ["n"])], capabilities=["fs.read", "fs.write"],
                     targets=("fs:*", "workspace:n.txt"))
    for name, spec in (("a-first.json", first), ("b-second.json", second)):
        drop(home, sign_command(key, "MISSION", spec, body_id=body_id), name)
    return home, key, body_id, repo, notes, tmp_path / "body.log"


def wrote_nothing(home: Path, notes: dict) -> bool:
    return not any(n.exists() for n in notes.values()) and events(home, "mission.dispatching") == [] \
        and events(home, "mission.action") == []


def test_a_stop_delivered_inside_a_turn_admits_no_further_dispatch_and_a_spent_stop_or_resume_is_inert(world):
    home, key, body_id, repo, notes, log = world
    stop_file = Layout(home).stop_file
    body = start(home, log)
    try:
        wait_for(repo.held, what="the Body inside the first mission's sensor")
        assert admitted(home) == 1                             # the held sensor, admitted before the STOP
        intruder = sign_command(Ed25519PrivateKey.generate(), "BODY_STOP", {}, body_id=body_id)
        founder_stop = sign_command(key, "BODY_STOP", {"reason": "stop now"}, body_id=body_id)
        drop(home, intruder, "c-forged-stop.json")             # refused as data; the founder's own stop still counts
        drop(home, founder_stop, "d-stop.json")
        repo.release()
        assert body.wait(timeout=60) == 0, "a founder stop is a clean exit: no supervisor restarts it"
    finally:
        end(body)
    assert admitted(home) == 1 and wrote_nothing(home, notes), "after the STOP nothing more was dispatched, sensors included"
    assert stop_file.exists() and len(events(home, "body.stop_persisted")) == 1
    assert [s["reason"] for s in events(home, "body.stopped")] == ["founder BODY_STOP or signal"]
    assert [r["file"] for r in events(home, "command.rejected")] == ["c-forged-stop.json"]

    # A restart (what a supervisor or a reboot does) runs no mission: the stop stands until a human clears it.
    for _ in range(2):
        again = start(home, log)
        assert again.wait(timeout=60) == 0
    assert admitted(home) == 1 and wrote_nothing(home, notes)
    assert [s["reason"] for s in events(home, "body.stopped")][1:] == ["local STOP file"] * 2

    # A human clears it at the machine. The founder's spent STOP, dropped again, stops nothing: the work runs.
    drop(home, founder_stop, "e-stop-replayed.json")
    body = start(home, log, "--clear-stop")
    try:
        wait_for(lambda: len(events(home, "mission.achieved")) == 2, what="both missions closing after the clear")
        assert (home / "inbox" / "processed" / "e-stop-replayed.json").exists()
        assert body.poll() is None and not stop_file.exists() and len(events(home, "body.stop_persisted")) == 1

        # The same for a spent RESUME: a later pause holds against it, across a SIGKILL as well.
        resume = sign_command(key, "BODY_RESUME", {"reason": "carry on"}, body_id=body_id)
        for n, env in enumerate((sign_command(key, "BODY_PAUSE", {"n": 1}, body_id=body_id), resume,
                                 sign_command(key, "BODY_PAUSE", {"n": 2}, body_id=body_id))):
            drop(home, env, f"f{n}.json")
            wait_for(lambda: (home / "inbox" / "processed" / f"f{n}.json").exists(), what=f"command f{n}")
        third = mission("m:third", checks=[note_check("n", workspace(home, "m:third") / "n.txt", "third")],
                        strategies=[write_strategy("w", "n.txt", "third", ["n"])],
                        capabilities=["fs.read", "fs.write"], targets=("fs:*", "workspace:n.txt"))
        third = sign_command(key, "MISSION", third, body_id=body_id)
        drop(home, third, "g-third.json")
        drop(home, resume, "h-resume-replayed.json")
        wait_for(lambda: (home / "inbox" / "processed" / "h-resume-replayed.json").exists(), what="the spent resume read")
        before = admitted(home)
        time.sleep(1.5)
        assert admitted(home) == before and not (workspace(home, "m:third") / "n.txt").exists()
    finally:
        end(body, signal.SIGKILL)
    drop(home, resume, "i-resume-replayed.json")
    body = start(home, log)
    try:
        wait_for(lambda: (home / "inbox" / "processed" / "i-resume-replayed.json").exists(), what="the spent resume, restarted")
        time.sleep(1.5)
        assert admitted(home) == before and not (workspace(home, "m:third") / "n.txt").exists(), "still paused"
        drop(home, sign_command(key, "BODY_RESUME", {"reason": "carry on"}, body_id=body_id), "j-resume.json")
        wait_for(lambda: len(events(home, "mission.achieved")) == 3, what="the third mission after a fresh resume")
        # A spent MISSION envelope dropped again registers and runs nothing twice.
        drop(home, third, "k-third-replayed.json")
        wait_for(lambda: (home / "inbox" / "processed" / "k-third-replayed.json").exists(), what="the spent mission read")
        time.sleep(1.0)
    finally:
        end(body)
    with Body(home) as b:
        assert b.ledger.verify_chain()[0]
    done = sorted((a["mission_id"], a["action_id"]) for a in events(home, "mission.action") if a["status"] == "DONE")
    assert done == [(FIRST, "w"), (SECOND, "w"), ("m:third", "w")]
    assert len(events(home, "body.resumed")) == 2 and len(events(home, "body.paused")) == 2
    assert len(events(home, "mission.registered")) == 3


def test_a_stop_waiting_when_the_body_is_killed_stops_the_restart_and_an_os_signal_is_no_founder_stop(world):
    home, key, body_id, repo, notes, log = world
    stop_file = Layout(home).stop_file
    body = start(home, log)
    try:
        wait_for(repo.held, what="the Body inside the first mission's sensor")
        drop(home, sign_command(key, "BODY_STOP", {"reason": "stop now"}, body_id=body_id), "c-stop.json")
    finally:
        assert end(body, signal.SIGKILL) == -signal.SIGKILL    # killed before it could read the STOP
    repo.release()
    assert not stop_file.exists() and events(home, "body.stop_persisted") == []
    acts = admitted(home)
    for reason in ("founder BODY_STOP or signal", "local STOP file"):
        again = start(home, log)
        assert again.wait(timeout=60) == 0
        assert events(home, "body.stopped")[-1]["reason"] == reason
        assert stop_file.exists() and admitted(home) == acts and wrote_nothing(home, notes)

    # A SIGTERM (an OS shutdown) also exits cleanly, but is no founder stop: the next start works on its own.
    drop(home, sign_command(key, "BODY_PAUSE", {"reason": "hold"}, body_id=body_id), "d-pause.json")
    body = start(home, log, "--clear-stop")
    try:
        wait_for(lambda: events(home, "body.paused"), what="the pause")
    finally:
        assert end(body, signal.SIGTERM) == 0
    assert not stop_file.exists() and wrote_nothing(home, notes)
    drop(home, sign_command(key, "BODY_RESUME", {"reason": "carry on"}, body_id=body_id), "e-resume.json")
    body = start(home, log)                                    # no --clear-stop: there is nothing to clear
    try:
        wait_for(lambda: len(events(home, "mission.achieved")) == 2, what="both missions after the OS restart")
    finally:
        end(body)
    with Body(home) as b:
        assert b.ledger.verify_chain()[0]
    done = sorted(a["mission_id"] for a in events(home, "mission.action") if a["status"] == "DONE")
    assert done == [FIRST, SECOND]
