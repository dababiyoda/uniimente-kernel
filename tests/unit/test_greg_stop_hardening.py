"""Regression tests for STOP hardening: poisoned inbox entries, SIGTERM fork+setsid escape, and OwnedProcessRegistry."""
from __future__ import annotations

import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time

import pytest

from greg import stopping
from greg.body import Body
from greg.stopping import OwnedProcessRegistry, StopWatch
from tests.greg_fixtures import drop, make_body, signed

linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux /proc and prctl required")
SLEEPER = [sys.executable, "-c", "import time; time.sleep(600)"]

ESCAPE_SCRIPT = r"""
import os, signal, sys, time
note = sys.argv[1]
def escape(*_args):
    if os.fork() == 0:
        os.setsid()
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        with open(note, "w") as handle:
            handle.write(str(os.getpid()))
        time.sleep(120)
        os._exit(0)
    os._exit(0)
signal.signal(signal.SIGTERM, escape)
print("up", flush=True)
time.sleep(600)
"""


@pytest.fixture
def held(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    with Body(home) as body:
        body.boot()
        body.owns_process = True
        watch = body.stop_watch = StopWatch(body)
        try:
            yield body, watch, key, body_id
        finally:
            watch.close()


@pytest.fixture
def children():
    started = []

    def start(argv=SLEEPER, **kw):
        proc = subprocess.Popen(argv, **kw)
        started.append(proc)
        return proc

    yield start
    for child in started:
        if child.poll() is None:
            child.kill()
        child.wait(timeout=10)


def _poison(kind: str, inbox: Path) -> None:
    target = inbox / "0000.json"
    if kind == "directory":
        target.mkdir()
    elif kind == "dangling symlink":
        target.symlink_to(inbox / "gone")
    elif kind == "deeply nested":
        target.write_text("[" * 200000)
    elif kind == "not utf8":
        target.write_bytes(b"\xff\xfe\xff")
    elif kind == "fifo":
        os.mkfifo(target)
    elif kind == "control":
        pass
    else:
        raise ValueError(kind)


@pytest.mark.parametrize("kind", ["control", "not utf8", "directory", "dangling symlink", "deeply nested", "fifo"])
def test_poisoned_inbox_entry_never_hides_a_signed_stop(held, monkeypatch, kind):
    if kind == "fifo" and not hasattr(os, "mkfifo"):
        pytest.skip("os.mkfifo unavailable")
    body, watch, key, body_id = held
    _poison(kind, body.layout.inbox)
    drop(body.layout.home, signed(key, body_id, "BODY_STOP", {}))
    monkeypatch.setattr(stopping, "TURN_SECONDS", 0.2)
    watch.start()
    deadline = time.monotonic() + 6.0
    while not body.stop_requested and time.monotonic() < deadline:
        time.sleep(0.05)
    assert body.stop_requested, f"signed STOP not heard in 6 s behind: {kind}"
    assert watch.authenticated and watch.cause == "signed founder BODY_STOP"


@linux
@pytest.mark.parametrize("run_index", range(5))
def test_sigterm_fork_setsid_escape_is_caught_when_body_owns_process(held, children, tmp_path, run_index):
    body, watch, *_ = held
    note = tmp_path / f"escaped-{run_index}.pid"
    child = children([sys.executable, "-c", ESCAPE_SCRIPT, str(note)], stdout=subprocess.PIPE)
    assert child.stdout.readline()
    body.stop_requested = True
    body._stop_flag()
    watch.loop_ended()
    record = watch.finish()
    time.sleep(0.5)
    pid = int(note.read_text()) if note.exists() and note.read_text().strip() else None
    alive = pid is not None and pid in (stopping.process_table() or {})
    if alive:
        os.kill(pid, signal.SIGKILL)
    assert not alive, f"escaped pid {pid} survived STOP (record={record})"
    assert record["confirmed"] is True


@linux
def test_embedded_watch_does_not_mutate_host_subreaper_flag(tmp_path):
    code = f"""
import ctypes, pathlib
from types import SimpleNamespace
from greg import stopping

libc = ctypes.CDLL(None, use_errno=True)
before = ctypes.c_int(0)
assert libc.prctl(37, ctypes.byref(before), 0, 0, 0) == 0
body = SimpleNamespace(owns_process=False, layout=SimpleNamespace(stop_file=pathlib.Path({str(tmp_path / 'STOP')!r})))
watch = stopping.StopWatch(body)
during = ctypes.c_int(0)
assert libc.prctl(37, ctypes.byref(during), 0, 0, 0) == 0
watch.close()
assert before.value == 0 and during.value == 0, (before.value, during.value)
"""
    res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert res.returncode == 0, res.stderr


@linux
def test_registry_ignores_failed_launch_and_prunes_short_lived_children_without_fd_leaks(held, tmp_path):
    body, watch, *_ = held
    with pytest.raises(FileNotFoundError):
        subprocess.Popen([str(tmp_path / "does-not-exist")])
    fd_dir = Path("/proc/self/fd")
    before_fds = len(list(fd_dir.iterdir()))
    for _ in range(80):
        proc = subprocess.Popen([sys.executable, "-c", "pass"])
        assert proc.wait(timeout=10) == 0
    watch._registry.prune(keep_unwaited=True)
    after_fds = len(list(fd_dir.iterdir()))
    assert len(watch._registry) == 0
    assert after_fds - before_fds <= 5


@linux
def test_registry_matches_exact_start_time_and_preserves_build_label_without_starters(held, children, monkeypatch):
    body, watch, *_ = held
    body.owns_process = False
    watch.owns_process = False
    monkeypatch.setattr(stopping, "_starters", lambda: (_ for _ in ()).throw(PermissionError("blocked")))
    spawned = []
    ready = threading.Event()

    def build_worker():
        spawned.append(children())
        ready.set()

    thread = threading.Thread(target=build_worker, name="greg-build m:build-label d#1")
    thread.start()
    assert ready.wait(timeout=5)
    thread.join(timeout=5)
    child = spawned[0]
    body.stop_requested = True
    body._stop_flag()
    watch.loop_ended()
    record = watch.finish()
    assert child.wait(timeout=10) < 0
    assert record["confirmed"] is True
    [row] = [r for r in record["boundaries"] if r.get("pid") == child.pid]
    assert (row["boundary"], row["mission_id"]) == ("genesis.build", "m:build-label")


@linux
def test_registry_never_matches_reused_pid_with_different_start_time():
    registry = OwnedProcessRegistry()
    try:
        registry.register(999999, "start-old", 1, {"boundary": "body child"})
        assert registry.get((999999, "start-old")) is not None
        assert registry.get((999999, "start-new")) is None
    finally:
        registry.close()


@linux
def test_popen_hook_restores_cleanly_after_watch_close(tmp_path):
    code = f"""
import pathlib, subprocess
from types import SimpleNamespace
from greg import stopping

orig = subprocess.Popen.__init__
body = SimpleNamespace(owns_process=False, layout=SimpleNamespace(stop_file=pathlib.Path({str(tmp_path / 'STOP')!r})))
w1 = stopping.StopWatch(body)
assert subprocess.Popen.__init__ is not orig
w2 = stopping.StopWatch(body)
w1.close()
assert subprocess.Popen.__init__ is not orig
w2.close()
assert subprocess.Popen.__init__ is orig
"""
    res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert res.returncode == 0, res.stderr


@linux
def test_orphan_reaper_does_not_steal_popen_exit_status(held, children):
    body, watch, *_ = held
    child = children([sys.executable, "-c", "import sys; sys.exit(42)"])
    deadline = time.monotonic() + 5
    while True:
        st = stopping._process_stat(child.pid)
        if st is not None and st[0] == "Z":
            break
        assert time.monotonic() < deadline, "child did not exit into zombie"
        time.sleep(0.02)
    watch._reap_orphans()
    watch._registry.prune(keep_unwaited=True)
    watch._reap_orphans()
    assert child.wait(timeout=5) == 42


@linux
def test_unowned_sibling_is_never_killed_even_when_starters_withheld(held, children, monkeypatch):
    body, _, *_ = held
    body.owns_process = False
    monkeypatch.setattr(stopping, "_starters", lambda: (_ for _ in ()).throw(PermissionError("blocked")))
    watch = body.stop_watch = StopWatch(body)
    try:
        started, done = [], threading.Event()
        sibling = threading.Thread(target=lambda: (started.append(children()), done.wait()))
        sibling.start()
        while not started:
            time.sleep(0.01)
        own = children()
        body.stop_requested = True
        body._stop_flag()
        watch.loop_ended()
        record = watch.finish()
        done.set()
        sibling.join(timeout=5)
        assert own.wait(timeout=10) < 0
        assert started[0].poll() is None
        assert [r["pid"] for r in record["boundaries"] if "pid" in r] == [own.pid]
        assert record["confirmed"] is False
        assert any("ownership" in reason for reason in record["not_confirmed"])
    finally:
        watch.close()
