"""The stop watch (greg.stopping, acceptance gap K.G3): what it hears, what it ends, and what it refuses to claim.

The seconds themselves are measured on real `greg run` processes in tests/integration/test_greg_stop_latency_process.py.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

import pytest

from greg import background, body as body_module, stopping
from greg.body import Body, observe, status
from greg.capabilities import BUILTINS, CapabilityError
from greg.founder import generate_founder_key, load_founder_key
from greg.journal import iso
from greg.stopping import StopInterrupted, StopWatch
from tests.greg_fixtures import drop, make_body, mission, note_check, signed, workspace, write_strategy

linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="processes are observed through /proc")
SLEEPER = [sys.executable, "-c", "import time; time.sleep(600)"]


@pytest.fixture
def held(tmp_path):
    """A booted body whose turn reads no inbox, and its watch, not started: each test drives it."""
    home, key, body_id, _ = make_body(tmp_path)
    with Body(home) as body:
        body.boot()
        body.owns_process = True
        body.stop_watch = StopWatch(body)
        yield body, body.stop_watch, key, body_id


@pytest.fixture
def children():
    started = []

    def start(argv=SLEEPER, **kw):
        started.append(subprocess.Popen(argv, **kw))
        return started[-1]
    yield start
    for child in started:
        child.kill()
        child.wait()


def heard(watch, monkeypatch) -> bool:
    monkeypatch.setattr(stopping, "TURN_SECONDS", -1.0)         # the turn has had its chance: read every file now
    watch._read_waiting_stop()
    return watch.body.stop_requested


def test_a_stop_the_turn_cannot_read_is_heard_only_when_the_body_would_accept_it(held, tmp_path, monkeypatch):
    body, watch, key, body_id = held
    generate_founder_key(tmp_path / "other.pem", None)
    stranger = load_founder_key(tmp_path / "other.pem", None)
    past = datetime.now(timezone.utc) - timedelta(days=3)
    altered = {**signed(key, body_id, "BODY_STOP", {}), "body": {"altered": True}}
    spent = signed(key, body_id, "BODY_STOP", {})
    body.journal.record("command.accepted", {"kind": "BODY_STOP", "digest": "sha256:x", "nonce": spent["nonce"]},
                        key="an earlier use of this nonce")
    for name, envelope in (("not this founder", signed(stranger, body_id, "BODY_STOP", {})),
                           ("another body", signed(key, "greg-body-other", "BODY_STOP", {})),
                           ("expired", signed(key, body_id, "BODY_STOP", {}, now=past, ttl=timedelta(hours=1))),
                           ("altered", altered), ("replayed", spent),
                           ("another command", signed(key, body_id, "BODY_PAUSE", {})), ("not a command", ["STOP"])):
        path = body.layout.inbox / "refused.json"
        path.write_text(json.dumps(envelope))
        assert not heard(watch, monkeypatch), name
        assert len(watch._refused) == 1, name                       # it was read, not passed over
        watch._refused.clear()
        assert watch.arrived is None and path.exists(), name        # left for the turn, which rejects it on the record
        path.unlink()
    drop(body.layout.home, signed(key, body_id, "BODY_STOP", {}))
    assert heard(watch, monkeypatch) and watch.authenticated and watch.cause == "signed founder BODY_STOP"


def test_a_stop_signed_before_a_restore_is_not_heard(held, monkeypatch):
    body, watch, key, body_id = held
    drop(body.layout.home, signed(key, body_id, "BODY_STOP", {}))
    body.journal.record("body.restored", {"restored_at": iso(datetime.now(timezone.utc) + timedelta(seconds=5)),
                                          "restore_id": "r"}, key="r")
    assert not heard(watch, monkeypatch) and watch._refused


def test_the_turn_is_given_its_chance_to_read_the_inbox_first(held):
    body, watch, key, body_id = held
    drop(body.layout.home, signed(key, body_id, "BODY_STOP", {}))
    watch._read_waiting_stop()
    assert not body.stop_requested and watch._waiting and not watch._refused


@linux
def test_only_a_process_that_is_gone_is_confirmed(held, children, monkeypatch):
    body, watch, *_ = held
    child = children()
    body.stop_requested = True
    assert body._stop_flag()
    watch.loop_ended()
    monkeypatch.setattr(stopping, "_signal", lambda *a: None)       # a process nothing can end
    monkeypatch.setattr(stopping, "TERMINATE_SECONDS", 0.2)
    monkeypatch.setattr(stopping, "CONFIRM_SECONDS", 0.2)
    record = watch.finish()
    assert child.poll() is None
    assert record["confirmed"] is False and record["not_confirmed"] == [f"body child (pid {child.pid})"]
    [row] = [r for r in record["boundaries"] if r.get("pid") == child.pid]
    assert row["seconds"] is None and row["confirmed"] is False


@linux
def test_a_process_whose_first_thread_has_ended_still_runs_and_is_ended(held, children):
    body, watch, *_ = held
    child = children([sys.executable, "-c", "import ctypes, threading, time\n"
                      "threading.Thread(target=time.sleep, args=(600,)).start()\n"
                      "print('up', flush=True)\nctypes.CDLL(None).syscall(60, 0)"
                      if os.uname().machine == "x86_64" else "print('up', flush=True); import time; time.sleep(600)"],
                     stdout=subprocess.PIPE)
    assert child.stdout.readline()
    time.sleep(0.2)
    assert child.pid in stopping.process_table()
    body.stop_requested = True
    body._stop_flag()
    watch.loop_ended()
    assert watch.finish()["confirmed"] is True
    assert child.wait(timeout=10) < 0


@linux
def test_a_dispatch_thread_that_still_runs_cannot_start_its_child_again(held, children):
    body, watch, *_ = held
    over, started = threading.Event(), []

    def work():
        while not over.is_set():
            try:
                started.append(children())
                started[-1].wait()
            except StopInterrupted:
                pass
            over.wait(0.3)
    thread = threading.Thread(target=work, name="greg-dispatch m:again act#1", daemon=True)
    thread.start()
    while not started:
        time.sleep(0.01)
    body.stop_requested = True
    watch.loop_ended()
    record = watch.finish()
    time.sleep(1)
    left = [child.pid for child in started if child.poll() is None]
    over.set()
    for child in started:
        child.kill()
    thread.join(10)
    assert not left and record["confirmed"] is True, (left, record)


@linux
@pytest.mark.parametrize("owns_process", [True, False])
def test_a_process_that_ignores_sigterm_is_killed(held, children, monkeypatch, owns_process):
    body, *_ = held
    body.owns_process = owns_process          # False: no sweep of every descendant stands behind the first SIGKILL
    watch = body.stop_watch = StopWatch(body)
    monkeypatch.setattr(stopping, "TERMINATE_SECONDS", 0.3)
    child = children([sys.executable, "-c", "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                      "print('up', flush=True); time.sleep(600)"], stdout=subprocess.PIPE)
    assert child.stdout.readline()
    body.stop_requested = True
    body._stop_flag()
    watch.loop_ended()
    record = watch.finish()
    [row] = [r for r in record["boundaries"] if r.get("pid") == child.pid]
    assert record["confirmed"] and row["how"] == "killed" and child.wait(timeout=10) == -9


@linux
def test_work_that_puts_things_in_order_after_the_stop_keeps_its_time(held, children):
    """The commands that record an interrupted dispatch start after the STOP; they are neither cut short nor reported."""
    body, watch, *_ = held
    body.stop_requested = True
    body._stop_flag()
    child = children([sys.executable, "-c", "import time; time.sleep(0.5)"])
    while child.poll() is None:
        with watch._lock:
            watch._observe()
            watch._end_running(stopping.OWN_STOP_SECONDS)
        time.sleep(0.02)
    assert child.returncode == 0
    watch.loop_ended()
    assert [r["boundary"] for r in watch.finish()["boundaries"]] == ["body loop"]


@linux
def test_a_body_inside_another_program_ends_only_what_it_started(held, children):
    body, _, *_ = held
    body.owns_process = False
    program = threading.Thread(target=lambda: (started.append(children()), done.wait()))
    started, done = [], threading.Event()
    watch = body.stop_watch = StopWatch(body)
    program.start()
    while not started:
        time.sleep(0.01)
    own = children()                      # started by the body's own loop thread, which is this one
    body.stop_requested = True
    body._stop_flag()
    watch.loop_ended()
    record = watch.finish()
    done.set()
    program.join()
    assert own.wait(timeout=10) < 0 and started[0].poll() is None
    assert [r["pid"] for r in record["boundaries"] if "pid" in r] == [own.pid]


def test_without_a_process_table_no_child_is_claimed_as_ended(held, monkeypatch):
    body, watch, *_ = held
    monkeypatch.setattr(stopping, "process_table", lambda: None)
    body.stop_requested = True
    body._stop_flag()
    watch.loop_ended()
    record = watch.finish()
    assert record["confirmed"] is False and "no /proc" in record["not_confirmed"][0]


def test_a_dispatch_whose_process_the_stop_ended_has_an_unknown_outcome(held):
    _, watch, *_ = held

    def cut_off(result):
        def adapter(params, ctx):
            watch._labels[threading.get_native_id()]["ended_by_stop"] = True
            if isinstance(result, Exception):
                raise result
            return result
        return adapter
    failed = CapabilityError("exit -15", failure_class="executor_error")
    for result in (failed, {"status": "COMPLETED"}, {"path": "memo.md"}):
        with pytest.raises(StopInterrupted):
            watch.guard(cut_off(result), repeatable=False, boundary="organs.exchange")({}, None)
    with pytest.raises(CapabilityError) as seen:                 # a free observation: nothing seen, nobody's fault
        watch.guard(cut_off(failed), repeatable=True, boundary="fs.read")({}, None)
    assert seen.value.failure_class == "transient"
    kept = {"status": "UNCERTAIN", "order": "o"}
    assert watch.guard(cut_off(kept), repeatable=False, boundary="worker.commission")({}, None) is kept
    # An adapter no STOP touched keeps its own answer and its own failure.
    assert watch.guard(lambda p, c: "done", repeatable=False, boundary="x")({}, None) == "done"
    with pytest.raises(CapabilityError) as own:
        watch.guard(lambda p, c: (_ for _ in ()).throw(failed), repeatable=False, boundary="x")({}, None)
    assert own.value is failed and not watch._labels


def test_an_accepted_stop_with_no_measured_end_is_shown_as_not_confirmed(held):
    body, watch, key, body_id = held
    assert status(body.layout.home)["last_stop"] is None
    drop(body.layout.home, signed(key, body_id, "BODY_STOP", {}))
    body.tick()
    last = status(body.layout.home)["last_stop"]
    assert last["confirmed"] is False and last["not_confirmed"]


def test_an_appraisal_the_stop_cut_off_spends_no_attempt(held, monkeypatch):
    body, watch, *_ = held

    def cut_off(mid, **kw):
        body.stop_requested = True
        return {"mission_id": mid, "head": "h", "verdict": "UNAVAILABLE", "checks": {}, "findings": ["exited -15"],
                "appraiser": "separate process"}
    monkeypatch.setattr(body, "appraise", cut_off)
    body._appraise_closure("m:x", None, body.clock())
    assert not body.journal.replay("mission.appraisal_unavailable") and not body.journal.replay("mission.appraised")


def stop_a_running_body(tmp_path, monkeypatch, adapter):
    """Run the main loop on a thread, stop it by a signed BODY_STOP once ``adapter`` (in fs.write's place) has started
    its child; the child's pid and the retained history."""
    home, key, body_id, _ = make_body(tmp_path)
    child = tmp_path / "child"
    monkeypatch.setattr(stopping, "TURN_SECONDS", 0.2)
    monkeypatch.setattr(stopping, "OWN_STOP_SECONDS", 0.5)
    body = Body(home)
    monkeypatch.setitem(BUILTINS, "fs.write", (BUILTINS["fs.write"][0], lambda p, ctx: adapter(body, child)))
    drop(home, signed(key, body_id, "MISSION", mission(
        "m:held", checks=[note_check("note", workspace(home, "m:held") / "n.txt", "never")],
        strategies=[write_strategy("write", "n.txt", "never", ["note"])], capabilities=["fs.read", "fs.write"])))
    loop = threading.Thread(target=body.run, kwargs={"tick_seconds": 0.1}, daemon=True)
    loop.start()
    deadline = time.monotonic() + 60
    while not (child.exists() and child.read_text()) and time.monotonic() < deadline:
        time.sleep(0.02)
    drop(home, signed(key, body_id, "BODY_STOP", {}))
    loop.join(60)
    assert not loop.is_alive(), "the stop did not end the main loop"
    with observe(home) as journal:
        history = {kind: [e.payload for e in journal.replay(kind)] for kind in
                   ("command.accepted", "mission.action", "body.stop_persisted", "body.stopped")}
    assert [c["kind"] for c in history["command.accepted"]] == ["MISSION", "BODY_STOP"]
    assert history["body.stop_persisted"] and (home / "STOP").exists()
    last = status(home)["last_stop"]
    assert last["confirmed"] is True and last["cause"] == "signed founder BODY_STOP"
    pid = int(child.read_text())
    assert pid not in stopping.process_table()
    return pid, history, last


def run_child(note):
    child = subprocess.Popen(SLEEPER)
    note.write_text(str(child.pid))
    child.wait()
    raise CapabilityError(f"the child exited {child.returncode}", failure_class="executor_error")


@linux
def test_a_child_inside_the_turn_is_ended_and_its_dispatch_is_left_uncertain(tmp_path, monkeypatch):
    pid, history, last = stop_a_running_body(tmp_path, monkeypatch, lambda body, note: run_child(note))
    [row] = [r for r in last["boundaries"] if r.get("pid") == pid]
    assert (row["boundary"], row["mission_id"], row["action_id"], row["how"]) == ("fs.write", "m:held", "write",
                                                                                  "terminated")
    assert [a["status"] for a in history["mission.action"]] == ["UNCERTAIN"]


@linux
def test_a_build_call_left_running_is_ended_and_still_named_unfinished(tmp_path, monkeypatch):
    def adapter(body, note):
        body.engine.builds.start(mission_id="m:held", function="f", deficit_id="d", build=1, attempt=0,
                                 call=lambda: run_child(note))
        return {"path": "n.txt"}
    pid, history, last = stop_a_running_body(tmp_path, monkeypatch, adapter)
    [row] = [r for r in last["boundaries"] if r.get("pid") == pid]
    assert (row["boundary"], row["mission_id"]) == ("genesis.build", "m:held")
    assert history["body.stopped"][-1]["builds_unfinished"]


@linux
def test_a_turn_that_never_returns_ends_with_the_process_and_only_its_absence_is_confirmed(held, children, monkeypatch):
    body, watch, key, body_id = held
    child = children()
    drop(body.layout.home, signed(key, body_id, "BODY_STOP", {}))
    assert heard(watch, monkeypatch)
    codes = []
    monkeypatch.setattr(stopping.os, "_exit", codes.append)
    watch._force_exit()
    assert codes == [0] and child.wait(timeout=10) == -9
    last = status(body.layout.home)["last_stop"]                  # this process is still here, and that is what it says
    assert last["forced_exit"] and last["confirmed"] is False and last["not_confirmed"] == ["body loop"]
    kept = json.loads(body.layout.stop_file.read_text())
    kept["enforcement"]["body_process"][1] = "0"                  # as read once that process is gone
    body.layout.stop_file.write_text(json.dumps(kept))
    last = status(body.layout.home)["last_stop"]
    assert last["confirmed"] is True and last["seconds"] is not None


def test_every_bound_fits_inside_the_directives_sixty_seconds():
    orderly = (body_module.STOP_JOIN_SECONDS + background.KILL_GRACE_SECONDS + stopping.TERMINATE_SECONDS
               + stopping.CONFIRM_SECONDS)
    assert orderly < stopping.FORCED_EXIT_SECONDS < stopping.LIMIT_SECONDS == 60
    assert stopping.TURN_SECONDS + stopping.OWN_STOP_SECONDS + stopping.TERMINATE_SECONDS < orderly


def test_empty_local_stop_file_exits_cleanly_and_confirms_stopped(tmp_path):
    """End-to-end regression (#578): greg stop --local writes an empty STOP file; greg run must exit 0 and confirm."""
    home = tmp_path / "body"
    env = {**os.environ, "PYTHONSAFEPATH": "1", "PYTHONPATH": str(Path(__file__).resolve().parents[2])}

    def greg(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, "-P", "-m", "greg", "--home", str(home), *args],
                              capture_output=True, text=True, timeout=60, env=env)

    assert greg("init").returncode == 0
    proc = subprocess.Popen([sys.executable, "-P", "-m", "greg", "--home", str(home), "run"],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
    try:
        hb = body_module.Layout(home).heartbeat
        stop_file = body_module.Layout(home).stop_file
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                out, err = proc.communicate(timeout=5)
                raise AssertionError(f"greg run exited early ({proc.returncode}): {out}\n{err}")
            if hb.exists():
                try:
                    if json.loads(hb.read_text()).get("state") == "RUNNING":
                        break
                except ValueError:
                    pass
            time.sleep(0.05)
        else:
            raise AssertionError("heartbeat did not reach RUNNING within 30s")

        stop_res = greg("stop", "--local")
        assert stop_res.returncode == 0, stop_res.stderr
        assert stop_file.stat().st_size == 0
        out, err = proc.communicate(timeout=30)
        assert proc.returncode == 0, f"greg run exited {proc.returncode}:\n{out}\n{err}"
        assert "AssertionError" not in err

        merged = json.loads(stop_file.read_text())
        assert merged["reason"] and merged["enforcement"]["confirmed"] is True, merged
        hb_data = json.loads(hb.read_text())
        assert hb_data["state"] == "STOPPED", hb_data
        st_res = greg("status")
        assert st_res.returncode == 0, st_res.stderr
        st = json.loads(st_res.stdout)
        assert st["background"]["state"] == "STOPPED", st["background"]
        assert st["presence"]["state"] == "STOPPED", st["presence"]
        assert st["last_stop"]["confirmed"] is True, st["last_stop"]
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)
