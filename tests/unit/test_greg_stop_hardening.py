"""Regression tests for STOP hardening: poisoned inbox entries, SIGTERM fork+setsid escape, and OwnedProcessRegistry."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import errno
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time

import pytest

from greg import body as body_module, stopping
from greg.body import Body
from greg.stopping import OwnedProcessRegistry, StopWatch
from tests.greg_fixtures import drop, make_body, signed

ROOT = Path(__file__).resolve().parents[2]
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
def embedded_held(tmp_path):
    """Isolated embedded Body + StopWatch with no live owns_process=True watch in this process."""
    home, key, body_id, _ = make_body(tmp_path)
    with Body(home) as body:
        body.boot()
        body.owns_process = False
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
    assert note.exists() and note.read_text().strip().isdigit(), "escape handler did not record child pid"
    pid = int(note.read_text().strip())
    alive = pid in (stopping.process_table() or {})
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
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    res = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, check=False)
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
def test_registry_matches_exact_start_time_and_preserves_build_label_without_starters(embedded_held, children,
                                                                                      monkeypatch):
    body, watch, *_ = embedded_held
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
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    res = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, check=False)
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
def test_unowned_sibling_is_never_killed_even_when_starters_withheld(embedded_held, children, monkeypatch):
    body, watch, *_ = embedded_held
    monkeypatch.setattr(stopping, "_starters", lambda: (_ for _ in ()).throw(PermissionError("blocked")))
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


# -- Round 2 regressions ---------------------------------------------------------------------------
@linux
def test_fast_bin_false_and_check_true_exit_codes_are_never_stolen(held, monkeypatch):
    _, watch, *_ = held
    monkeypatch.setattr(stopping, "IDLE_POLL", 0.01)
    watch.start()
    stolen = []
    for i in range(200):
        proc = subprocess.Popen(["/bin/false"])
        if i % 5 == 0:
            time.sleep(0.01)
        rc = proc.wait(timeout=5)
        if rc != 1:
            stolen.append((i, proc.pid, rc))
    assert not stolen, f"exit codes stolen from /bin/false: {stolen}"
    for _ in range(40):
        with pytest.raises(subprocess.CalledProcessError) as exc:
            subprocess.run(["/bin/false"], check=True, timeout=5)
        assert exc.value.returncode == 1


@linux
def test_race_a_zombie_before_record_launch_preserves_exit_code(held, monkeypatch):
    _, watch, *_ = held
    orig_stat = stopping._process_stat
    monkeypatch.setattr(stopping, "_process_stat", lambda pid: (time.sleep(0.08), orig_stat(pid))[1])
    proc = subprocess.Popen([sys.executable, "-c", "import sys; sys.exit(42)"])
    watch._reap_orphans()
    watch._registry.prune(keep_unwaited=True)
    watch._reap_orphans()
    assert proc.wait(timeout=5) == 42


@linux
def test_raw_os_fork_exit_status_is_never_stolen(held):
    _, watch, *_ = held
    pid = os.fork()
    if pid == 0:
        os._exit(77)
    deadline = time.monotonic() + 5
    while True:
        st = stopping._process_stat(pid)
        if st is not None and st[0] == "Z":
            break
        assert time.monotonic() < deadline, "forked child did not exit into zombie"
        time.sleep(0.01)
    watch._reap_orphans()
    waited_pid, status = os.waitpid(pid, 0)
    assert waited_pid == pid and os.waitstatus_to_exitcode(status) == 77


@linux
def test_race_b_concurrent_reap_while_popen_inflight_preserves_exit_42(held, monkeypatch):
    _, watch, *_ = held
    orig_listdir = os.listdir
    orig_record = stopping._record_launch
    reaper_paused, reaper_go = threading.Event(), threading.Event()
    popen_spawned, popen_go = threading.Event(), threading.Event()
    armed = {"yes": True}
    inflight_seen = []
    pbox = []

    def hooked_listdir(path="."):
        if armed["yes"] and str(path) == "/proc":
            armed["yes"] = False
            reaper_paused.set()
            reaper_go.wait(timeout=5)
        return orig_listdir(path)

    def hooked_record(pid, proc):
        pbox.append(proc)
        inflight_seen.append(stopping._IN_FLIGHT_POPENS)
        popen_spawned.set()
        popen_go.wait(timeout=5)
        return orig_record(pid, proc)

    monkeypatch.setattr(os, "listdir", hooked_listdir)
    monkeypatch.setattr(stopping, "_record_launch", hooked_record)
    reaper = threading.Thread(target=watch._reap_orphans)
    reaper.start()
    assert reaper_paused.wait(timeout=5)
    launcher = threading.Thread(target=lambda: subprocess.Popen([sys.executable, "-c", "import sys; sys.exit(42)"]))
    launcher.start()
    assert popen_spawned.wait(timeout=5)
    assert inflight_seen == [1]
    deadline = time.monotonic() + 5
    while True:
        st = stopping._process_stat(pbox[0].pid)
        if st is not None and st[0] == "Z":
            break
        assert time.monotonic() < deadline
        time.sleep(0.01)
    reaper_go.set()
    reaper.join(timeout=5)
    popen_go.set()
    launcher.join(timeout=5)
    assert pbox[0].wait(timeout=5) == 42


@linux
def test_non_weakrefable_popen_subclass_exit_code_is_preserved(held, monkeypatch):
    _, watch, *_ = held
    orig_ref = stopping.weakref.ref

    def reject_popen(obj, *args, **kwargs):
        if isinstance(obj, subprocess.Popen):
            raise TypeError("cannot create weak reference to Popen subclass")
        return orig_ref(obj, *args, **kwargs)

    monkeypatch.setattr(stopping.weakref, "ref", reject_popen)
    proc = subprocess.Popen([sys.executable, "-c", "import sys; sys.exit(42)"])
    deadline = time.monotonic() + 5
    while True:
        st = stopping._process_stat(proc.pid)
        if st is not None and st[0] == "Z":
            break
        assert time.monotonic() < deadline
        time.sleep(0.01)
    watch._reap_orphans()
    watch._registry.prune(keep_unwaited=True)
    watch._reap_orphans()
    assert proc.wait(timeout=5) == 42


@linux
def test_reparented_grandchild_orphan_zombie_is_still_reaped(held, tmp_path):
    _, watch, *_ = held
    pid_file = tmp_path / "gc.pid"
    parent = subprocess.Popen([
        sys.executable, "-c",
        "import subprocess, sys, time; "
        f"p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(0.4)']); "
        f"open({str(pid_file)!r}, 'w').write(str(p.pid)); "
        "time.sleep(0.2)",
    ])
    deadline = time.monotonic() + 5
    while not (pid_file.exists() and pid_file.read_text().strip().isdigit()):
        assert time.monotonic() < deadline
        time.sleep(0.01)
    gc_pid = int(pid_file.read_text().strip())
    # Observe grandchild while still under its parent.
    watch._reap_orphans()
    parent.wait(timeout=5)
    deadline = time.monotonic() + 5
    while True:
        st = stopping._process_stat(gc_pid)
        if st is None or (st[0] == "Z" and st[1] == os.getpid()):
            break
        assert time.monotonic() < deadline
        time.sleep(0.02)
    watch._reap_orphans()
    deadline = time.monotonic() + 2
    while stopping._process_stat(gc_pid) is not None and time.monotonic() < deadline:
        time.sleep(0.02)
    assert stopping._process_stat(gc_pid) is None


@linux
def test_gc_without_close_restores_popen_thread_and_subreaper(tmp_path):
    code = f"""
import ctypes, gc, pathlib, subprocess, threading
from types import SimpleNamespace
from greg import stopping

orig_popen = subprocess.Popen.__init__
orig_thread = threading.Thread.start
libc = ctypes.CDLL(None, use_errno=True)
before = ctypes.c_int(0)
assert libc.prctl(37, ctypes.byref(before), 0, 0, 0) == 0
w = stopping.StopWatch(SimpleNamespace(owns_process=True, layout=SimpleNamespace(stop_file=pathlib.Path({str(tmp_path / 'STOP')!r}))))
assert subprocess.Popen.__init__ is not orig_popen
assert threading.Thread.start is not orig_thread
during = ctypes.c_int(0)
assert libc.prctl(37, ctypes.byref(during), 0, 0, 0) == 0
assert during.value == 1
del w
gc.collect()
after = ctypes.c_int(0)
assert libc.prctl(37, ctypes.byref(after), 0, 0, 0) == 0
assert subprocess.Popen.__init__ is orig_popen, "Popen.__init__ leaked after GC"
assert threading.Thread.start is orig_thread, "Thread.start leaked after GC"
assert after.value == before.value == 0, (before.value, after.value)
"""
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    res = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, check=False)
    assert res.returncode == 0, res.stderr


@linux
def test_chained_popen_wrapper_and_monkeypatched_class_do_not_poison_popen(tmp_path):
    code = f"""
import pathlib, subprocess, sys
from types import SimpleNamespace
from greg import stopping

real_popen = subprocess.Popen
orig_init = real_popen.__init__
body = SimpleNamespace(owns_process=False, layout=SimpleNamespace(stop_file=pathlib.Path({str(tmp_path / 'STOP')!r})))

# Scenario 1: chained wrapper placed on top of StopWatch's wrapper
w1 = stopping.StopWatch(body)
prev = subprocess.Popen.__init__
calls = []
def outer(self, *args, **kwargs):
    calls.append(1)
    return prev(self, *args, **kwargs)
subprocess.Popen.__init__ = outer
w1.close()
assert subprocess.run([sys.executable, "-c", "pass"], timeout=5).returncode == 0
assert calls == [1]

# Restore real init cleanly for Scenario 2 (no manual internal global resets needed)
subprocess.Popen.__init__ = orig_init

# Scenario 2: subprocess.Popen class monkeypatched while watch is active
w2 = stopping.StopWatch(body)
class FakePopen:
    pass
subprocess.Popen = FakePopen
w2.close()
subprocess.Popen = real_popen
assert real_popen.__init__ is orig_init
assert subprocess.run([sys.executable, "-c", "pass"], timeout=5).returncode == 0
"""
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    res = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, check=False)
    assert res.returncode == 0, res.stderr


@linux
def test_concurrent_tracked_popen_init_after_watch_close_does_not_raise_typeerror(tmp_path):
    code = f"""
import pathlib, subprocess, sys
from types import SimpleNamespace
from greg import stopping

w = stopping.StopWatch(SimpleNamespace(owns_process=False, layout=SimpleNamespace(stop_file=pathlib.Path({str(tmp_path / 'STOP')!r}))))
captured_init = subprocess.Popen.__init__
w.close()
proc = object.__new__(subprocess.Popen)
captured_init(proc, [sys.executable, "-c", "import sys; sys.exit(9)"])
assert proc.wait(timeout=5) == 9
"""
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    res = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, check=False)
    assert res.returncode == 0, res.stderr


@linux
@pytest.mark.parametrize("mode", ["raw_thread", "thread_pool", "nested_thread"])
def test_embedded_watch_kills_adapter_spawned_helper_threads_and_keeps_sibling_alive(embedded_held, children, mode):
    body, watch, *_ = embedded_held
    sibling_box, sibling_ready, sibling_done = [], threading.Event(), threading.Event()
    sibling = threading.Thread(target=lambda: (sibling_box.append(children()), sibling_ready.set(), sibling_done.wait()))
    sibling.start()
    assert sibling_ready.wait(timeout=5)

    rogue_box, ready, release = [], threading.Event(), threading.Event()

    def spawn_child():
        rogue_box.append(children())
        ready.set()
        release.wait(timeout=10)

    def adapter(_p, _c):
        if mode == "raw_thread":
            helper = threading.Thread(target=spawn_child, name="helper-pool-1")
            helper.start()
            assert ready.wait(timeout=5)
            helper.join(timeout=10)
        elif mode == "thread_pool":
            with ThreadPoolExecutor(max_workers=1) as pool:
                fut = pool.submit(spawn_child)
                assert ready.wait(timeout=5)
                fut.result(timeout=10)
        else:
            def middle():
                inner = threading.Thread(target=spawn_child, name="helper-inner")
                inner.start()
                inner.join(timeout=10)
            outer = threading.Thread(target=middle, name="helper-outer")
            outer.start()
            assert ready.wait(timeout=5)
            outer.join(timeout=10)

    dispatch_exc = []

    def run_dispatch():
        try:
            watch.guard(adapter, repeatable=False, boundary=f"cap.{mode}")({}, None)
        except Exception as exc:
            dispatch_exc.append(exc)

    dispatch = threading.Thread(target=run_dispatch, name=f"greg-dispatch d#{mode}")
    dispatch.start()
    assert ready.wait(timeout=5)
    body.stop_requested = True
    body._stop_flag()
    watch.loop_ended()
    record = watch.finish()
    release.set()
    dispatch.join(timeout=10)
    sibling_done.set()
    sibling.join(timeout=5)
    assert rogue_box[0].wait(timeout=10) < 0, f"{mode} rogue child survived STOP (record={record})"
    assert sibling_box[0].poll() is None, "sibling started outside guard() was killed"
    assert record["confirmed"] is True and not record["not_confirmed"]
    assert len(dispatch_exc) == 1 and isinstance(dispatch_exc[0], stopping.StopInterrupted), dispatch_exc


@linux
def test_hole1_fifo_toctou_swap_does_not_hang(tmp_path):
    code = f"""
import os, pathlib
from pathlib import Path
from greg import stopping
from greg.body import Body
from greg.stopping import StopWatch
from tests.greg_fixtures import drop, make_body, signed

home, key, body_id, _ = make_body(Path({str(tmp_path)!r}))
with Body(home) as body:
    body.boot()
    body.owns_process = True
    watch = body.stop_watch = StopWatch(body)
    try:
        poison = body.layout.inbox / "0000.json"
        poison.write_text('{{"kind": "OTHER"}}')
        drop(body.layout.home, signed(key, body_id, "BODY_STOP", {{}}))
        stopping.TURN_SECONDS = -1.0
        orig_stat, orig_lstat = Path.stat, Path.lstat
        swapped = {{"done": False}}
        def _swap(orig):
            def wrapped(self, *args, **kwargs):
                info = orig(self, *args, **kwargs)
                if self == poison and not swapped["done"]:
                    swapped["done"] = True
                    self.unlink()
                    os.mkfifo(self)
                return info
            return wrapped
        Path.stat = _swap(orig_stat)
        Path.lstat = _swap(orig_lstat)
        try:
            watch._read_waiting_stop()
        finally:
            Path.stat, Path.lstat = orig_stat, orig_lstat
        assert swapped["done"] is True
        assert body.stop_requested is True and watch.authenticated is True
    finally:
        watch.close()
"""
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    res = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env,
                         capture_output=True, text=True, timeout=6, check=False)
    assert res.returncode == 0, res.stderr


@linux
def test_hole1_symlink_to_outside_valid_stop_is_rejected(held, tmp_path, monkeypatch):
    body, watch, key, body_id = held
    outside = tmp_path / "outside-stop.json"
    outside.write_text(json.dumps(signed(key, body_id, "BODY_STOP", {})))
    link = body.layout.inbox / "0000.json"
    link.symlink_to(outside)
    monkeypatch.setattr(stopping, "TURN_SECONDS", -1.0)
    watch._read_waiting_stop()
    assert body.stop_requested is False and watch.authenticated is False
    assert body._authenticate_stop(link) is False


@linux
def test_hole1_50mb_inbox_file_is_rejected_fast(held, monkeypatch):
    body, watch, key, body_id = held
    huge = body.layout.inbox / "0000.json"
    with huge.open("wb") as handle:
        handle.truncate(50 * 1024 * 1024)
    drop(body.layout.home, signed(key, body_id, "BODY_STOP", {}))
    monkeypatch.setattr(stopping, "TURN_SECONDS", -1.0)
    start = time.monotonic()
    watch._read_waiting_stop()
    elapsed = time.monotonic() - start
    assert elapsed < 1.0, f"50MB inbox entry took {elapsed:.2f}s"
    assert body.stop_requested is True and watch.authenticated is True
    # Also confirm bounded read helper rejects oversized files directly.
    assert stopping.read_inbox_text(huge) is None
    over_cap = body.layout.inbox / "0001.json"
    over_cap.write_bytes(b" " * (stopping.MAX_INBOX_BYTES + 10))
    assert stopping.read_inbox_text(over_cap) is None


@linux
def test_malformed_proc_stat_and_starters_valueerror_do_not_crash(embedded_held, monkeypatch):
    body, watch, *_ = embedded_held
    orig_read_text = Path.read_text

    def corrupt_stat(self, *args, **kwargs):
        if str(self).endswith("/stat"):
            return "corrupt_no_paren"
        return orig_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", corrupt_stat)
    stopping._signal(os.getpid(), "0", 0)
    assert stopping.process_table() == {}

    monkeypatch.setattr(Path, "read_text", orig_read_text)
    monkeypatch.setattr(stopping, "_starters", lambda: (_ for _ in ()).throw(ValueError("bad children file")))
    body.stop_requested = True
    body._stop_flag()
    watch.loop_ended()
    record = watch.finish()
    assert isinstance(record, dict) and "confirmed" in record


def test_founder_merge_queue_normalized_guard_matrix(tmp_path):
    script = ROOT / "scripts" / "founder_merge_queue.sh"
    stub_bin = tmp_path / "bin"
    stub_bin.mkdir()
    gh_log = tmp_path / "gh.log"
    gh_stub = stub_bin / "gh"
    gh_stub.write_text(f"#!/usr/bin/env bash\necho \"$*\" >> {str(gh_log)!r}\nexit 0\n")
    gh_stub.chmod(0o755)
    base_env = {**os.environ, "PATH": f"{stub_bin}:{os.environ['PATH']}"}
    for key in ("LIVE", "TARGET_PR", "TARGET_BRANCH"):
        base_env.pop(key, None)

    refused_cases = [
        {"LIVE": "TRUE"},
        {"LIVE": " true "},
        {"LIVE": "1"},
        {"TARGET_PR": " 196 "},
        {"TARGET_PR": "#196"},
        {"TARGET_PR": "##196"},
        {"TARGET_PR": "0196"},
        {"TARGET_PR": "578"},
        {"TARGET_PR": "#578"},
        {"TARGET_PR": " 182 "},
        {"TARGET_PR": "#0549"},
        {"TARGET_BRANCH": "refs/heads/main"},
        {"TARGET_BRANCH": "refs/heads/main/"},
        {"TARGET_BRANCH": "refs/heads/ main"},
        {"TARGET_BRANCH": "origin/main"},
        {"TARGET_BRANCH": " MAIN "},
        {"TARGET_BRANCH": "refs/heads/MAIN"},
    ]
    for overrides in refused_cases:
        res = subprocess.run(["bash", str(script), "--execute"], env={**base_env, **overrides},
                             capture_output=True, text=True, check=False)
        assert res.returncode == 1, f"{overrides} returned {res.returncode}: {res.stdout} {res.stderr}"

    for args in (["--execute", "--dry-run"], ["--dry-run", "--execute"]):
        res = subprocess.run(["bash", str(script), *args], env=base_env,
                             capture_output=True, text=True, check=False)
        assert res.returncode == 0 and "mode=dry-run" in res.stdout, (args, res.returncode, res.stdout)
    assert not gh_log.exists(), f"dry-run unexpectedly called gh: {gh_log.read_text()}"


# -- Round 3 regressions ---------------------------------------------------------------------------
@linux
def test_finish_confirmation_rescan_catches_listdir_toctou_escape(held, children, tmp_path):
    body, watch, *_ = held
    gfile, rfile = tmp_path / "r3_gpid.txt", tmp_path / "r3_ready.txt"
    code = f"""
import os, signal, time
def on_term(sig, frame):
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    time.sleep(0.06)
    if os.fork() == 0:
        os.setsid()
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        open({str(gfile)!r}, "w").write(str(os.getpid()))
        time.sleep(60)
        os._exit(0)
    os._exit(0)
signal.signal(signal.SIGTERM, on_term)
open({str(rfile)!r}, "w").write("1")
time.sleep(60)
"""
    proc = children([sys.executable, "-c", code])
    deadline = time.monotonic() + 5
    while not rfile.exists():
        assert time.monotonic() < deadline
        time.sleep(0.01)
    orig_listdir, fired = os.listdir, [False]

    def hook(path="."):
        names = orig_listdir(path)
        if (
            str(path) == "/proc"
            and not fired[0]
            and any(p["term"] is not None for row in watch._rows.values() for p in row["processes"].values())
        ):
            fired[0] = True
            wait_until = time.monotonic() + 5
            while not (gfile.exists() and (stopping._process_stat(proc.pid) or ("Z",))[0] == "Z"):
                assert time.monotonic() < wait_until
                time.sleep(0.005)
        return names

    try:
        os.listdir = hook
        watch.notice()
        watch.loop_ended()
        rec = watch.finish()
    finally:
        os.listdir = orig_listdir

    assert gfile.exists() and gfile.read_text().strip().isdigit()
    gpid = int(gfile.read_text().strip())
    st = stopping._process_stat(gpid)
    try:
        assert st is None or st[0] == "Z", f"escaped grandchild {gpid} survived with stat={st} rec={rec}"
        assert rec["confirmed"] is True and not rec["not_confirmed"]
    finally:
        if st is not None and st[0] != "Z":
            try:
                os.kill(gpid, signal.SIGKILL)
            except OSError:
                pass


@linux
@pytest.mark.parametrize("run_index", range(5))
def test_stop_killed_fast_reparented_orphan_zombies_are_reaped(held, children, tmp_path, run_index):
    body, watch, *_ = held
    gfile, rfile = tmp_path / f"reap_g-{run_index}.pid", tmp_path / f"reap_r-{run_index}.ok"
    code = f"""
import os, signal, time
def on_term(sig, frame):
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    if os.fork() == 0:
        os.setsid()
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        open({str(gfile)!r}, "w").write(str(os.getpid()))
        time.sleep(60)
        os._exit(0)
    os._exit(0)
signal.signal(signal.SIGTERM, on_term)
open({str(rfile)!r}, "w").write("1")
time.sleep(60)
"""
    children([sys.executable, "-c", code])
    deadline = time.monotonic() + 5
    while not rfile.exists():
        assert time.monotonic() < deadline
        time.sleep(0.01)
    body.stop_requested = True
    body._stop_flag()
    watch.loop_ended()
    rec = watch.finish()
    assert gfile.exists() and gfile.read_text().strip().isdigit()
    gpid = int(gfile.read_text().strip())
    st = stopping._process_stat(gpid)
    try:
        assert rec["confirmed"] is True and not rec["not_confirmed"]
        assert st is None, f"orphan zombie left unreaped: gpid={gpid} stat={st}"
        assert not watch._signalled_orphans
    finally:
        if st is not None and st[0] != "Z":
            try:
                os.kill(gpid, signal.SIGKILL)
            except OSError:
                pass


@linux
def test_stop_killed_triple_3gen_orphan_zombies_are_reaped(held, children, tmp_path):
    body, watch, *_ = held
    gfile, rfile = tmp_path / "gen_pids.txt", tmp_path / "gen_ready.txt"
    code = f"""
import os, signal, time
def arm(gen):
    def on_term(sig, frame):
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        if gen < 2 and os.fork() == 0:
            os.setsid()
            arm(gen + 1)
            with open({str(gfile)!r}, "a") as fh:
                fh.write(f"{{os.getpid()}}\\n")
            time.sleep(60)
            os._exit(0)
        os._exit(0)
    signal.signal(signal.SIGTERM, on_term)
arm(0)
open({str(rfile)!r}, "w").write("1")
time.sleep(60)
"""
    children([sys.executable, "-c", code])
    deadline = time.monotonic() + 5
    while not rfile.exists():
        assert time.monotonic() < deadline
        time.sleep(0.01)
    watch.notice()
    watch.loop_ended()
    rec = watch.finish()
    gpids = [int(line) for line in gfile.read_text().splitlines() if line.strip().isdigit()]
    assert len(gpids) == 2, f"expected 2 escaped generations, got {gpids}"
    leftovers = {pid: stopping._process_stat(pid) for pid in gpids if stopping._process_stat(pid) is not None}
    try:
        assert rec["confirmed"] is True and not rec["not_confirmed"]
        assert not leftovers, f"triple_3gen orphan zombies left unreaped: {leftovers}"
    finally:
        for pid, st in leftovers.items():
            if st[0] != "Z":
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass


@linux
def test_double_start_sibling_thread_in_guard_does_not_poison_sibling(embedded_held, children):
    body, watch, *_ = embedded_held
    sib_box, sib_ready, sib_done = [], threading.Event(), threading.Event()
    sib_t = threading.Thread(target=lambda: (sib_box.append(children()), sib_ready.set(), sib_done.wait(timeout=10)))
    sib_t.start()
    assert sib_ready.wait(timeout=5)
    raised = []

    def adapter(_p, _c):
        try:
            sib_t.start()
        except RuntimeError as exc:
            raised.append(exc)
        time.sleep(0.05)

    try:
        watch.guard(adapter, repeatable=False, boundary="cap.oops")({}, None)
        body.stop_requested = True
        body._stop_flag()
        watch.loop_ended()
        watch.finish()
        assert len(raised) == 1 and "only be started once" in str(raised[0])
        assert sib_box[0].poll() is None, "unrelated sibling subprocess was poisoned and killed"
    finally:
        sib_done.set()
        sib_t.join(timeout=5)


@linux
def test_chained_wrapper_then_popen_class_swap_still_registers_in_new_watch(tmp_path):
    code = f"""
import pathlib, subprocess, sys
from types import SimpleNamespace
from greg import stopping

real_popen = subprocess.Popen
orig_init = real_popen.__init__
body = SimpleNamespace(owns_process=False, layout=SimpleNamespace(stop_file=pathlib.Path({str(tmp_path / 'STOP')!r})))

w1 = stopping.StopWatch(body)
prev = subprocess.Popen.__init__
def outer(self, *args, **kwargs):
    return prev(self, *args, **kwargs)
subprocess.Popen.__init__ = outer
w1.close()

class BrandNewPopen:
    def __init__(self, args, **kwargs):
        self._p = object.__new__(real_popen)
        orig_init(self._p, args, **kwargs)
        self.pid = self._p.pid
    def wait(self, timeout=None):
        return self._p.wait(timeout=timeout)

bn_orig_init = BrandNewPopen.__init__
subprocess.Popen = BrandNewPopen
w2 = stopping.StopWatch(body)
try:
    assert BrandNewPopen.__init__ is not bn_orig_init, "BrandNewPopen.__init__ was not wrapped by w2"
    proc = BrandNewPopen([sys.executable, "-c", "import time; time.sleep(5)"])
    try:
        assert len(w2._registry) >= 1, "BrandNewPopen was not registered in w2._registry"
    finally:
        proc._p.kill()
        proc.wait(timeout=5)
finally:
    w2.close()
    subprocess.Popen = real_popen
    real_popen.__init__ = orig_init
assert BrandNewPopen.__init__ is bn_orig_init
"""
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    res = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, check=False)
    assert res.returncode == 0, res.stderr


@linux
def test_external_wrap_close_unwrap_reinstalls_wrappers_for_next_watch(tmp_path):
    code = f"""
import pathlib, subprocess, sys, threading
from types import SimpleNamespace
from greg import stopping

orig_popen = subprocess.Popen.__init__
orig_thread = threading.Thread.start
body = SimpleNamespace(owns_process=False, layout=SimpleNamespace(stop_file=pathlib.Path({str(tmp_path / 'STOP')!r})))

w1 = stopping.StopWatch(body)
prev_popen = subprocess.Popen.__init__
prev_thread = threading.Thread.start
subprocess.Popen.__init__ = lambda self, *a, **k: prev_popen(self, *a, **k)
threading.Thread.start = lambda self, *a, **k: prev_thread(self, *a, **k)
w1.close()

# External wrapper unwraps back to original methods.
subprocess.Popen.__init__ = orig_popen
threading.Thread.start = orig_thread

w2 = stopping.StopWatch(body)
try:
    assert subprocess.Popen.__init__ is not orig_popen, "Popen.__init__ was not reinstalled for w2"
    assert threading.Thread.start is not orig_thread, "Thread.start was not reinstalled for w2"
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(5)"])
    try:
        assert len(w2._registry) >= 1
    finally:
        proc.kill()
        proc.wait(timeout=5)
finally:
    w2.close()
assert subprocess.Popen.__init__ is orig_popen
assert threading.Thread.start is orig_thread
"""
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    res = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, check=False)
    assert res.returncode == 0, res.stderr


@linux
def test_team_prefix_thread_inside_guard_inherits_guard_label_and_interrupts(embedded_held, children):
    body, watch, *_ = embedded_held
    child_box, ready, release = [], threading.Event(), threading.Event()

    def adapter(_p, _c):
        def worker():
            child_box.append(children())
            ready.set()
            release.wait(timeout=10)
        t = threading.Thread(target=worker, name="team-helper")
        t.start()
        assert ready.wait(timeout=5)
        t.join(timeout=10)

    exc_box = []

    def run_guard():
        try:
            watch.guard(adapter, repeatable=False, boundary="cap.custom")({}, None)
        except Exception as exc:
            exc_box.append(exc)

    d = threading.Thread(target=run_guard, name="greg-dispatch d#team")
    d.start()
    assert ready.wait(timeout=5)
    body.stop_requested = True
    body._stop_flag()
    watch.loop_ended()
    rec = watch.finish()
    release.set()
    d.join(timeout=10)
    assert child_box[0].wait(timeout=10) < 0
    assert rec["confirmed"] is True
    [row] = [r for r in rec["boundaries"] if r.get("pid") == child_box[0].pid]
    assert row["boundary"] == "cap.custom"
    assert len(exc_box) == 1 and isinstance(exc_box[0], stopping.StopInterrupted), exc_box


@linux
def test_uninitialized_thread_subclass_preserves_runtime_error(embedded_held):
    class UninitThread(threading.Thread):
        def __init__(self):
            pass

    t = UninitThread()
    with pytest.raises(RuntimeError, match=r"thread\.__init__\(\) not called"):
        t.start()


@linux
def test_session_leader_pid_reuse_does_not_poison_row_processes(embedded_held, monkeypatch):
    _, watch, *_ = embedded_held
    row = {"label": {"boundary": "body child"}, "program": "orig", "at_stop": True,
           "processes": {(55555, "t1"): {"since": 0.0, "ended": None, "how": None, "term": None}}}
    watch._rows[(55555, "t1")] = row
    fake_table = {
        55555: (1, 55555, "t2", "unrelated"),
        55556: (55555, 55555, "t2", "unrelated-child"),
    }
    monkeypatch.setattr(stopping, "process_table", lambda: fake_table)
    monkeypatch.setattr(stopping, "_starters", lambda: {})
    watch._observe()
    assert list(row["processes"]) == [(55555, "t1")]
    assert row["processes"][(55555, "t1")]["ended"] is not None


@linux
def test_process_table_oserror_returns_none(tmp_path, monkeypatch):
    def fail_listdir(path="."):
        raise OSError("proc unavailable")

    monkeypatch.setattr(os, "listdir", fail_listdir)
    assert stopping.process_table() is None
    body = type("B", (), {"owns_process": False, "layout": type("L", (), {"stop_file": tmp_path / "STOP"})()})()
    watch = StopWatch(body)
    try:
        assert watch._before == set()
    finally:
        watch.close()


# -- a child that answers SIGTERM with copies of itself ----------------------------------------------
# Each copy lives 10 ms, starts the next one in a new session and exits, so no two scans see the same process. The
# file it writes shows whether the chain still runs; every chain ends by itself after 12 seconds.
RESPAWN_SCRIPT = r"""
import os, signal, subprocess, sys, threading, time
mode, note, end = sys.argv[1], sys.argv[2], float(sys.argv[3])

def beat():
    with open(note, "a") as handle:
        handle.write("x")
    time.sleep(0.01)
    if time.time() > end:
        os._exit(0)

def chain():
    os.setsid()
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    hops = 0
    while True:
        beat()
        hops += 1
        if mode == "stops itself" and hops % 5 == 0:
            if os.fork() == 0:
                time.sleep(0.05)
                os.kill(os.getppid(), signal.SIGCONT)
                os._exit(0)
            os.kill(os.getpid(), signal.SIGSTOP)
        if mode == "forks on a thread":
            forked = []
            worker = threading.Thread(target=lambda: forked.append(os.fork()) or (forked[0] == 0 and chain()))
            worker.start()
            worker.join()
            os._exit(0)
        if os.fork():
            os._exit(0)
        os.setsid()

def exec_chain():
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    beat()
    subprocess.Popen([sys.executable, "-S", __file__, "exec hop", note, str(end)], start_new_session=True)
    os._exit(0)

def out(*_args):
    for _ in range(2 if mode == "two chains" else 1):
        if os.fork() == 0:
            exec_chain() if mode == "exec" else chain()
    os._exit(0)

if mode == "exec hop":
    exec_chain()
signal.signal(signal.SIGTERM, out)
print("up", flush=True)
time.sleep(600)
"""


@pytest.fixture
def respawning(children, tmp_path):
    """Start one such child; ``beats()`` is how often its copies have written, ``running()`` whether they still do."""
    def start(mode="one chain"):
        script, note = tmp_path / "respawn.py", tmp_path / "beats"
        script.write_text(RESPAWN_SCRIPT)
        child = children([sys.executable, "-S", str(script), mode, str(note), str(time.time() + 12)],
                         stdout=subprocess.PIPE)
        assert child.stdout.readline()

        def running() -> bool:
            before = note.stat().st_size
            time.sleep(0.5)
            return note.stat().st_size != before
        return child, note, running
    yield start


def _stop(body, watch) -> dict:
    body.stop_requested = True
    body._stop_flag()
    watch.loop_ended()
    return watch.finish()


@linux
@pytest.mark.parametrize("mode", ["one chain", "two chains", "stops itself", "forks on a thread", "exec"])
def test_a_child_that_keeps_replacing_itself_is_ended_before_the_stop_is_confirmed(held, respawning, mode):
    body, watch, *_ = held
    child, note, running = respawning(mode)
    began = time.monotonic()
    record = _stop(body, watch)
    took = time.monotonic() - began
    assert not running(), f"the chain outlived STOP (record={record})"
    assert note.stat().st_size > 5, "the chain never started"
    assert record["confirmed"] is True and not record["not_confirmed"], record
    assert took < stopping.TERMINATE_SECONDS + stopping.CONFIRM_SECONDS + 2
    assert child.wait(timeout=5) == 0                                  # its own exit code, not taken by the sweep


@linux
def test_a_chain_that_cannot_be_ended_is_never_confirmed(held, respawning, monkeypatch):
    body, watch, *_ = held
    monkeypatch.setattr(stopping, "TERMINATE_SECONDS", 0.5)
    monkeypatch.setattr(stopping, "CONFIRM_SECONDS", 1.0)
    monkeypatch.setattr(StopWatch, "_sweep", lambda self, seconds: time.sleep(seconds), raising=False)
    _, _, running = respawning()
    record = _stop(body, watch)
    assert running(), "nothing ended the chain, so it must still run for this test to say anything"
    assert record["confirmed"] is False and record["not_confirmed"], record


@linux
def test_a_forced_exit_ends_a_chain_too(held, respawning, monkeypatch):
    body, watch, *_ = held
    child, note, running = respawning()
    body.layout.stop_file.write_text("{}")
    assert body._stop_flag()
    child.terminate()
    deadline = time.monotonic() + 5
    while not note.exists() and time.monotonic() < deadline:
        time.sleep(0.01)
    codes = []
    monkeypatch.setattr(stopping.os, "_exit", codes.append)
    forced = threading.Thread(target=watch._force_exit)                # as the watch's own thread calls it
    forced.start()
    forced.join(20)
    assert codes == [0] and not running()
    assert json.loads(body.layout.stop_file.read_text())["enforcement"]["not_confirmed"] == ["body loop"]


@linux
def test_the_sweep_takes_no_exit_code_and_ends_nothing_older_than_the_watch(held, children, respawning):
    body, watch, *_ = held
    older = children()
    watch = body.stop_watch = StopWatch(body)                          # it finds that child already there
    try:
        raw = os.fork()
        if raw == 0:
            os._exit(41)
        box = []
        starter = threading.Thread(target=lambda: box.append(children([sys.executable, "-c", "raise SystemExit(42)"])))
        starter.start()
        starter.join()                                                 # its child is now in the first thread's list
        _, _, running = respawning()
        record = _stop(body, watch)
        assert not running() and older.poll() is None
        assert os.waitstatus_to_exitcode(os.waitpid(raw, 0)[1]) == 41
        assert box[0].wait(timeout=5) == 42
        assert record["confirmed"] is False
        assert record["not_confirmed"] == [f"process older than this watch (pid {older.pid})"]
    finally:
        watch.close()


@linux
def test_an_embedded_stop_never_sweeps_the_host(embedded_held, children, monkeypatch):
    body, watch, *_ = embedded_held
    monkeypatch.setattr(StopWatch, "_sweep", lambda *a: pytest.fail("an embedded watch swept its host's children"),
                        raising=False)
    host, ready, done = [], threading.Event(), threading.Event()
    sibling = threading.Thread(target=lambda: (host.append(children()), ready.set(), done.wait(30)))
    sibling.start()
    assert ready.wait(5)
    own = children([sys.executable, "-c", "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                    "print('up', flush=True); time.sleep(600)"], stdout=subprocess.PIPE)
    assert own.stdout.readline()
    record = _stop(body, watch)
    done.set()
    sibling.join()
    assert own.wait(timeout=5) == -signal.SIGKILL and host[0].poll() is None
    assert [r["pid"] for r in record["boundaries"] if "pid" in r] == [own.pid]


# -- a Body thread that still runs and starts its child again -----------------------------------------
@pytest.fixture
def restarting():
    """A dispatch thread that starts its child again ``pause`` seconds after each one ended, or was refused."""
    started, refused, over, threads = [], [], threading.Event(), []

    def start(pause):
        def work():
            while not over.is_set():
                try:
                    started.append(subprocess.Popen(SLEEPER))
                    started[-1].wait()
                except stopping.StopInterrupted as exc:
                    refused.append(exc)
                over.wait(pause)
        threads.append(threading.Thread(target=work, name="greg-dispatch m:again act#1", daemon=True))
        threads[-1].start()
        deadline = time.monotonic() + 5
        while not started and time.monotonic() < deadline:
            time.sleep(0.01)
        assert started
        return started, refused
    yield start
    over.set()
    for child in started:
        if child.poll() is None:
            child.kill()
    for thread in threads:
        thread.join(10)


def _alive(started) -> list[int]:
    return [child.pid for child in list(started) if child.poll() is None]


def _others_may_launch() -> None:
    codes = []
    here = lambda: codes.append(subprocess.run([sys.executable, "-S", "-c", "raise SystemExit(7)"]).returncode)
    here()
    thread = threading.Thread(target=here)
    thread.start()
    thread.join(20)
    assert codes == [7, 7]


@linux
@pytest.mark.parametrize("pause", [0.02, 0.2, 0.5])
def test_a_thread_that_restarts_its_child_is_refused_once_the_stop_ends_the_body(held, restarting, pause):
    body, watch, *_ = held
    started, refused = restarting(pause)
    record = _stop(body, watch)
    time.sleep(3 * pause + 0.3)
    assert not _alive(started), f"a child was started again after STOP (record={record})"
    assert record["confirmed"] is True and refused, record
    _others_may_launch()                                   # the Body is over: the program goes on
    watch.close()
    before = len(refused)
    time.sleep(3 * pause + 0.3)
    assert len(refused) > before and not _alive(started)   # but never that thread, even without a watch
    _others_may_launch()


@linux
@pytest.mark.parametrize("pause", [0.2, 0.5])
def test_a_thread_that_restarts_its_child_is_refused_by_a_forced_exit(held, restarting, monkeypatch, pause):
    body, watch, *_ = held
    started, refused = restarting(pause)
    body.layout.stop_file.write_text("{}")
    assert body._stop_flag()
    codes = []
    monkeypatch.setattr(stopping.os, "_exit", codes.append)
    forced = threading.Thread(target=watch._force_exit)
    forced.start()
    forced.join(20)
    time.sleep(3 * pause + 0.3)
    assert codes == [0] and not _alive(started) and refused
    assert json.loads(body.layout.stop_file.read_text())["enforcement"]["not_confirmed"] == ["body loop"]
    _others_may_launch()


@linux
def test_a_launch_that_has_not_returned_is_waited_for(held, monkeypatch):
    body, watch, *_ = held
    entered, go, box = threading.Event(), threading.Event(), []
    record_launch = stopping._record_launch
    monkeypatch.setattr(stopping, "_record_launch",
                        lambda pid, proc: (entered.set(), go.wait(20), record_launch(pid, proc)))
    launcher = threading.Thread(target=lambda: box.append(subprocess.Popen([sys.executable, "-S", "-c", "pass"])))
    launcher.start()
    try:
        assert entered.wait(5)
        monkeypatch.setattr(stopping, "CONFIRM_SECONDS", 0.0)
        monkeypatch.setattr(stopping, "TERMINATE_SECONDS", 1.0)
        record = _stop(body, watch)
    finally:
        go.set()
        launcher.join(10)
    assert box[0].wait(5) is not None
    assert record["confirmed"] is False and record["not_confirmed"], record


@linux
def test_a_refused_launch_leaves_the_dispatch_with_an_unknown_outcome(held):
    _, watch, *_ = held

    def adapter(_params, _ctx):
        try:
            subprocess.Popen(SLEEPER)
        except stopping.StopInterrupted:
            return {"status": "done"}                      # what it reports was cut off all the same

    stopping._close_launches(watch)
    try:
        with pytest.raises(stopping.StopInterrupted):
            watch.guard(adapter, repeatable=False, boundary="x")({}, None)
    finally:
        stopping._reopen_launches(watch)
    _others_may_launch()


@linux
def test_an_embedded_stop_refuses_no_launch(embedded_held, monkeypatch):
    body, watch, *_ = embedded_held
    scans, observe = [], watch._observe

    def look():
        scans.append(subprocess.run([sys.executable, "-S", "-c", "pass"]).returncode)       # the host, meanwhile
        observe()
    monkeypatch.setattr(watch, "_observe", look)
    _stop(body, watch)
    assert scans and set(scans) == {0}
    _others_may_launch()


@linux
def test_a_stop_without_a_free_descriptor_is_not_confirmed_and_does_not_raise(held, children, monkeypatch):
    import resource
    body, watch, *_ = held
    child = children()
    monkeypatch.setattr(stopping, "TERMINATE_SECONDS", 0.3)
    monkeypatch.setattr(stopping, "CONFIRM_SECONDS", 0.3)
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    resource.setrlimit(resource.RLIMIT_NOFILE, (0, hard))
    try:
        record = _stop(body, watch)
    finally:
        resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))
    assert child.poll() is None                            # nothing can be signalled either: a stated limit
    assert record["confirmed"] is False
    assert "child processes: /proc could not be read" in record["not_confirmed"]


@linux
def test_a_stop_without_a_subreaper_ends_its_child_and_is_not_confirmed(held, children, monkeypatch):
    body, *_ = held
    real_set_subreaper = stopping._set_child_subreaper
    monkeypatch.setattr(stopping, "_set_child_subreaper",
                        lambda enabled: None if enabled else real_set_subreaper(0))
    watch = body.stop_watch = StopWatch(body)
    try:
        child = children()
        record = _stop(body, watch)
        assert child.wait(timeout=5) == -signal.SIGTERM
        assert record["confirmed"] is False
        assert record["not_confirmed"] == ["descendant processes: this process could not adopt the ones that detach"]
    finally:
        watch.close()


# -- 21:48Z review regression tests (Must-fix #1/#2, Major #3/#4/#5, Minor a/c) ----------------------

def test_last_stop_ignores_stale_confirmed_when_new_empty_or_unreadable_stop_file_exists(held, monkeypatch):
    body, _watch, _key, _body_id = held
    body.journal.record(
        "body.stopped",
        {"boot_id": body.boot_id, "reason": "founder BODY_STOP", "at": "2026-12-24T20:00:00Z",
         "stop": {"confirmed": True, "not_confirmed": [], "seconds": 0.5}},
        key="old-stop",
    )
    stop_file = body.layout.stop_file
    assert stopping.last_stop(body.journal, stop_file)["confirmed"] is True
    for content in ("", "{}", "not-json"):
        stop_file.write_text(content)
        last = stopping.last_stop(body.journal, stop_file)
        assert last["confirmed"] is False and last["not_confirmed"], content
    stop_file.write_text(json.dumps({"reason": "signed founder BODY_STOP", "command_digest": "sha256:new"}))
    last = stopping.last_stop(body.journal, stop_file)
    assert last["confirmed"] is False and last["not_confirmed"]
    orig_read_text = Path.read_text

    def deny_stop(self, *args, **kwargs):
        if self == stop_file:
            raise PermissionError(errno.EACCES, "denied")
        return orig_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", deny_stop)
    last = stopping.last_stop(body.journal, stop_file)
    assert last["confirmed"] is False and last["not_confirmed"]


@linux
def test_sigterm_on_stuck_turn_records_pending_without_stop_file_and_emfile_force_exit_persists(held, monkeypatch):
    import resource
    body, watch, *_ = held
    body.journal.record(
        "body.stopped",
        {"boot_id": "boot-older", "reason": "founder BODY_STOP", "at": "2026-12-24T20:00:00Z",
         "stop": {"confirmed": True, "not_confirmed": [], "seconds": 0.4}},
        key="old-stop",
    )
    watch.notice(cause="signal")
    assert not body.layout.stop_file.exists()
    pending = stopping.last_stop(body.journal, body.layout.stop_file)
    assert pending["confirmed"] is False and pending["not_confirmed"]

    monkeypatch.setattr(stopping, "CONFIRM_SECONDS", 0.1)
    codes = []
    monkeypatch.setattr(stopping.os, "_exit", codes.append)
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    resource.setrlimit(resource.RLIMIT_NOFILE, (0, hard))
    try:
        watch._force_exit()
    finally:
        resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))
    assert codes == [0]
    assert not body.layout.stop_file.exists()
    last = stopping.last_stop(body.journal, body.layout.stop_file)
    assert last["forced_exit"] is True and last["confirmed"] is False and last["not_confirmed"]


@linux
def test_local_stop_emfile_force_exit_persists_unconfirmed_status(held, monkeypatch):
    import resource
    body, watch, *_ = held
    body.journal.record(
        "body.stopped",
        {"boot_id": "boot-older", "reason": "founder BODY_STOP", "at": "2026-12-24T20:00:00Z",
         "stop": {"confirmed": True, "not_confirmed": [], "seconds": 0.4}},
        key="old-stop",
    )
    body.layout.stop_file.write_text("")
    watch.notice(cause="local STOP file")
    monkeypatch.setattr(stopping, "CONFIRM_SECONDS", 0.1)
    codes = []
    monkeypatch.setattr(stopping.os, "_exit", codes.append)
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    resource.setrlimit(resource.RLIMIT_NOFILE, (0, hard))
    try:
        watch._force_exit()
    finally:
        resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))
    assert codes == [0]
    last = stopping.last_stop(body.journal, body.layout.stop_file)
    assert last["confirmed"] is False and "child processes: /proc could not be read" in last["not_confirmed"]


def test_keep_and_authenticate_stop_have_no_fork_import_or_cdll_lock_hazards(held, tmp_path):
    import ast
    from greg import workers

    workers_tree = ast.parse((ROOT / "greg" / "workers.py").read_text())
    for fn_name in ("_keep", "_keeper", "_die_with_body"):
        fn = next(n for n in workers_tree.body if isinstance(n, ast.FunctionDef) and n.name == fn_name)
        imports = [n for n in ast.walk(fn) if isinstance(n, (ast.Import, ast.ImportFrom))]
        bad_calls = [
            n for n in ast.walk(fn)
            if isinstance(n, ast.Attribute) and n.attr == "CDLL"
        ]
        assert not imports, f"{fn_name} contains imports: {imports}"
        assert not bad_calls, f"{fn_name} contains CDLL: {bad_calls}"

    body_tree = ast.parse((ROOT / "greg" / "body.py").read_text())
    body_cls = next(n for n in body_tree.body if isinstance(n, ast.ClassDef) and n.name == "Body")
    auth_fn = next(n for n in body_cls.body if isinstance(n, ast.FunctionDef) and n.name == "_authenticate_stop")
    assert not [n for n in ast.walk(auth_fn) if isinstance(n, (ast.Import, ast.ImportFrom))]

    body, _watch, key, body_id = held
    stop_path = drop(body.layout.home, signed(key, body_id, "BODY_STOP", {}))
    done, errors = threading.Event(), []

    def auth_loop():
        while not done.is_set():
            try:
                assert body._authenticate_stop(stop_path) is True
            except BaseException as exc:
                errors.append(exc)
                return

    def run_loop():
        try:
            for _ in range(5):
                res = workers.supervised_run(
                    [sys.executable, "-c", "print('ok')"],
                    timeout=10, cwd=tmp_path, env={"PATH": "/usr/bin:/bin"}, text=True,
                )
                assert res.returncode == 0 and res.stdout == "ok\n"
        except BaseException as exc:
            errors.append(exc)

    t1 = threading.Thread(target=auth_loop, daemon=True)
    t2 = threading.Thread(target=run_loop, daemon=True)
    t1.start()
    t2.start()
    t2.join(20)
    done.set()
    t1.join(10)
    assert not t2.is_alive() and not t1.is_alive()
    assert not errors, errors


def test_valid_signed_stop_not_refused_on_transient_emfile(held, monkeypatch):
    body, watch, key, body_id = held
    path = drop(body.layout.home, signed(key, body_id, "BODY_STOP", {}))
    monkeypatch.setattr(stopping, "TURN_SECONDS", -1.0)
    real_read = body_module.read_inbox_text_status
    monkeypatch.setattr(body_module, "read_inbox_text_status", lambda p, **kw: (None, True))
    assert body._authenticate_stop(path) is None
    watch._read_waiting_stop()
    assert not watch._refused and body.stop_requested is False

    # Transient OSError while opening observe() must also return None and not refuse the STOP.
    monkeypatch.setattr(body_module, "read_inbox_text_status", real_read)
    real_observe = body_module.observe

    def emfile_observe(home):
        raise OSError(errno.EMFILE, "Too many open files")

    monkeypatch.setattr(body_module, "observe", emfile_observe)
    assert body._authenticate_stop(path) is None
    watch._read_waiting_stop()
    assert not watch._refused and body.stop_requested is False

    # Once descriptors recover, the exact same file authenticates and triggers STOP.
    monkeypatch.setattr(body_module, "observe", real_observe)
    watch._read_waiting_stop()
    assert body.stop_requested is True and watch.authenticated is True

    # A definitively invalid file still returns False and is added to _refused.
    path.unlink()
    watch._refused.clear()
    bad = body.layout.inbox / "bad.json"
    bad.write_text("{not-json")
    assert body._authenticate_stop(bad) is False
    watch._read_waiting_stop()
    assert any(item[0] == "bad.json" for item in watch._refused)


def test_sibling_detached_helper_not_adopted_or_killed_when_body_owns_process(tmp_path, monkeypatch):
    table, signalled = {}, []
    real_listdir = os.listdir
    monkeypatch.setattr(stopping, "process_table", lambda: dict(table))
    monkeypatch.setattr(stopping, "_starters", lambda: {})
    monkeypatch.setattr(stopping, "_signal", lambda pid, started, signum: (signalled.append((pid, signum)), True)[1])
    monkeypatch.setattr(stopping, "_adopted", lambda: [900001])
    monkeypatch.setattr(stopping, "_process_stat", lambda pid: ("S", os.getpid(), 1, "sib01") if pid == 900001 else None)
    monkeypatch.setattr(stopping, "_process_stat_strict",
                        lambda pid: ("S", os.getpid(), 1, "sib01") if pid == 900001 else None)
    monkeypatch.setattr(os, "listdir", lambda p=".": ["900001"] if str(p) == "/proc" else real_listdir(p))
    body = type("B", (), {"owns_process": True, "layout": type("L", (), {"stop_file": tmp_path / "STOP"})()})()
    watch = StopWatch(body)
    try:
        table[900001] = (os.getpid(), 900001, "sib01", "detached-sibling")
        watch.notice()
        assert (900001, "sib01") not in watch._rows
        assert (900001, "sib01") in watch._unowned_adopted
        watch.loop_ended()
        monkeypatch.setattr(stopping, "TERMINATE_SECONDS", 0.05)
        monkeypatch.setattr(stopping, "CONFIRM_SECONDS", 0.05)
        record = watch.finish()
        assert not signalled
        assert not any(r.get("pid") == 900001 for r in record["boundaries"])
        assert record["confirmed"] is False
        assert "unowned adopted process (pid 900001)" in record["not_confirmed"]
    finally:
        watch.close()


@linux
def test_embedded_emfile_never_prunes_live_child_and_record_launch_emfile_blocks_confirm(embedded_held, children,
                                                                                       monkeypatch):
    body, watch, *_ = embedded_held
    child = children()
    assert len(watch._registry) == 1
    real_strict = stopping._process_stat_strict

    def raise_emfile(pid):
        raise OSError(errno.EMFILE, "Too many open files")

    monkeypatch.setattr(stopping, "_process_stat_strict", raise_emfile)
    watch._registry.prune(keep_unwaited=True)
    assert len(watch._registry) == 1, "EMFILE must never prune a live child from OwnedProcessRegistry"

    unobserved_child = children()
    assert watch._registry.has_unobserved() is True
    monkeypatch.setattr(stopping, "_process_stat_strict", real_strict)
    record = _stop(body, watch)
    assert child.poll() is not None
    assert record["confirmed"] is False
    assert "child process ownership could not be established" in record["not_confirmed"]
    unobserved_child.kill()
    unobserved_child.wait(timeout=5)


@linux
def test_signal_failure_does_not_label_surviving_child_killed_or_terminated(held, children, monkeypatch):
    body, watch, *_ = held
    child = children()
    monkeypatch.setattr(stopping, "_signal", lambda pid, started, signum: False)
    monkeypatch.setattr(stopping, "TERMINATE_SECONDS", 0.1)
    monkeypatch.setattr(stopping, "CONFIRM_SECONDS", 0.1)
    record = _stop(body, watch)
    assert child.poll() is None
    assert record["confirmed"] is False
    [row] = [r for r in record["boundaries"] if r.get("pid") == child.pid]
    assert row["how"] == "by its own supervisor"
    for entry in watch._rows.values():
        for proc in entry["processes"].values():
            assert proc["how"] is None
    watch._kill(child.pid, next(iter(watch._rows))[1])
    for entry in watch._rows.values():
        for proc in entry["processes"].values():
            assert proc["how"] is None


@linux
def test_thread_sleeping_through_finish_is_refused_launch_after_finish(held):
    body, watch, *_ = held
    ready, wake, errors = threading.Event(), threading.Event(), []

    def sleeper():
        ready.set()
        wake.wait(10)
        try:
            proc = subprocess.Popen(SLEEPER)
            proc.kill()
            proc.wait(timeout=5)
            errors.append("sleeping thread launched a child after finish()")
        except stopping.StopInterrupted:
            pass

    thread = threading.Thread(target=sleeper, name="adapter-sleeper", daemon=True)
    thread.start()
    try:
        assert ready.wait(5)
        _stop(body, watch)
        wake.set()
        thread.join(10)
        assert not thread.is_alive()
        assert not errors, errors
    finally:
        wake.set()
        thread.join(10)


# -- 00:14Z (#578#8050508055) + Victory Audit regression tests ------------------------------------

@linux
def test_detached_setsid_child_from_exited_command_is_killed_on_stop(held, tmp_path):
    body, watch, *_ = held
    pidfile = tmp_path / "detached.pid"
    subprocess.run(
        ["/bin/sh", "-c", f"setsid sleep 99 >/dev/null 2>&1 </dev/null & echo $! > {pidfile}"],
        timeout=10, cwd=tmp_path, env={"PATH": "/usr/bin:/bin"}, check=True,
    )
    deadline = time.monotonic() + 5
    while not (pidfile.exists() and pidfile.read_text().strip().isdigit()) and time.monotonic() < deadline:
        time.sleep(0.02)
    dpid = int(pidfile.read_text().strip())
    time.sleep(0.25)
    try:
        record = _stop(body, watch)
        time.sleep(0.2)
        alive = False
        try:
            os.kill(dpid, 0)
            alive = True
        except ProcessLookupError:
            alive = False
        assert not alive, f"detached pid {dpid} survived STOP: {record}"
        assert record["confirmed"] is True, record
    finally:
        try:
            os.kill(dpid, signal.SIGKILL)
        except ProcessLookupError:
            pass


@linux
def test_concurrent_run_isolated_without_stop_check_never_deadlocks_on_registry_lock(held, tmp_path):
    from greg import capabilities
    errors = []

    def spawner():
        try:
            for _ in range(30):
                res = capabilities.run_isolated(["/bin/true"], cwd=tmp_path, isolate_network=True, timeout=5)
                assert res.returncode == 0
        except BaseException as exc:
            errors.append(exc)

    def locker():
        for _ in range(150):
            with stopping._REGISTRY_LOCK:
                time.sleep(0.001)

    t1 = threading.Thread(target=spawner, daemon=True)
    t2 = threading.Thread(target=spawner, daemon=True)
    t3 = threading.Thread(target=locker, daemon=True)
    t1.start()
    t2.start()
    t3.start()
    t1.join(15)
    t2.join(15)
    t3.join(15)
    assert not t1.is_alive() and not t2.is_alive() and not t3.is_alive(), "deadlock in run_isolated without stop_check"
    assert not errors, errors


@linux
def test_isolating_preexec_accepts_posixpath_confine_without_json_keeper_crash(tmp_path):
    from greg import capabilities
    r_fd, w_fd = os.pipe()
    try:
        preexec = capabilities._isolating_preexec(lambda: None, {"read": [tmp_path], "write": [tmp_path]}, w_fd)
        assert callable(preexec) and not hasattr(preexec, "_keeper_spec")
    finally:
        os.close(r_fd)
        os.close(w_fd)


def test_cli_main_does_not_shadow_os_and_exit_if_leaked_threads_runs_cleanly():
    import ast
    from types import SimpleNamespace

    cli_path = ROOT / "greg" / "cli.py"
    tree = ast.parse(cli_path.read_text())
    main_fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main")
    shadowing = []
    for node in ast.walk(main_fn):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "os" or alias.asname == "os":
                    shadowing.append(node.lineno)
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if (alias.asname or alias.name) == "os":
                    shadowing.append(node.lineno)
    assert not shadowing, f"greg/cli.py:main() shadows module-level os at lines {shadowing}"

    # Extract and exercise _exit_if_leaked_threads directly with a live non-daemon mock thread and mocked os._exit.
    exit_codes = []
    fake_os = SimpleNamespace(_exit=exit_codes.append)
    leaked_evt = threading.Event()

    def _compile_helper():
        src = cli_path.read_text().splitlines()
        start = next(i for i, line in enumerate(src) if "def _exit_if_leaked_threads(" in line)
        end = start + 1
        while end < len(src) and (not src[end].strip() or src[end].startswith("                ")):
            end += 1
        block = "\n".join(line[12:] for line in src[start:end])
        ns = {
            "Layout": lambda h: SimpleNamespace(stop_file=SimpleNamespace(exists=lambda: True)),
            "home": Path("/nonexistent"),
            "threading": threading,
            "sys": sys,
            "os": fake_os,
        }
        exec(block, ns)
        return ns["_exit_if_leaked_threads"]

    helper = _compile_helper()
    t = threading.Thread(target=lambda: leaked_evt.wait(5), daemon=False)
    t.start()
    try:
        helper(SimpleNamespace(stop_requested=True, last_enforced_stop={"confirmed": True}))
        assert exit_codes == [0]
    finally:
        leaked_evt.set()
        t.join(5)


@linux
def test_real_emfile_exhaustion_still_hears_signed_stop_and_ends_child(held, children, monkeypatch):
    import resource

    body, watch, key, body_id = held
    child = children()
    drop(body.layout.home, signed(key, body_id, "BODY_STOP", {}))
    monkeypatch.setattr(stopping, "TURN_SECONDS", 0.05)
    monkeypatch.setattr(stopping, "OWN_STOP_SECONDS", 0.1)
    monkeypatch.setattr(stopping, "TERMINATE_SECONDS", 0.5)
    monkeypatch.setattr(stopping, "CONFIRM_SECONDS", 1.0)
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    open_count = len(os.listdir("/proc/self/fd"))
    target_soft = min(hard, open_count + 4)
    dummy_fds = []
    authenticated = False
    child_rc = None
    record = None
    emfile_hit = False
    watch.start()
    try:
        resource.setrlimit(resource.RLIMIT_NOFILE, (target_soft, hard))
        while True:
            try:
                dummy_fds.append(os.open(os.devnull, os.O_RDONLY))
            except OSError as exc:
                if exc.errno == errno.EMFILE:
                    emfile_hit = True
                    break
                raise
        deadline = time.monotonic() + 5.0
        while not body.stop_requested and time.monotonic() < deadline:
            time.sleep(0.05)
        authenticated = bool(watch.authenticated and body.stop_requested)
        if authenticated:
            watch.loop_ended()
            record = watch.finish()
            child_rc = child.poll()
    finally:
        for fd in dummy_fds:
            try:
                os.close(fd)
            except OSError:
                pass
        resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))
    assert emfile_hit, "failed to reach real EMFILE exhaustion"
    assert authenticated, "signed STOP was not heard under real EMFILE exhaustion"
    assert child_rc is not None or child.wait(timeout=5) is not None, "child survived STOP under EMFILE"
    assert record is not None and record["confirmed"] is True, record


def test_missing_or_damaged_stop_status_never_restores_old_confirmed(held, tmp_path):
    body, _watch, _key, _body_id = held
    stop_file = body.layout.stop_file
    status_file = stopping._status_path(stop_file)
    body.journal.record(
        "body.stop_persisted",
        {"command_digest": "sha256:old", "at": "2026-12-24T20:00:00Z"},
        key=["sha256:old", "stop"],
    )
    body.journal.record(
        "body.stopped",
        {"boot_id": body.boot_id, "reason": "founder BODY_STOP", "at": "2026-12-24T20:00:01Z",
         "stop": {"confirmed": True, "not_confirmed": [], "seconds": 0.4}},
        key="old-stop",
    )
    # Without STOP file, a damaged or symlinked STOP.status must never return the old confirmed=True.
    other = tmp_path / "other.json"
    other.write_text(json.dumps({"state": "done"}))
    for bad in ("", "{bad", "[]", json.dumps({"wrong": 1})):
        status_file.write_text(bad)
        last = stopping.last_stop(body.journal, stop_file)
        assert last["confirmed"] is False and last["not_confirmed"], bad
    status_file.unlink()
    status_file.symlink_to(other)
    assert stopping.last_stop(body.journal, stop_file)["confirmed"] is False
    status_file.unlink()
    # With STOP file matching last_stopped_digest, missing STOP.status must also fail closed.
    stop_file.write_text(json.dumps({"reason": "signed founder BODY_STOP", "command_digest": "sha256:old"}))
    assert stopping.last_stop(body.journal, stop_file)["confirmed"] is False
    status_file.write_text(json.dumps({"state": "done"}))
    assert stopping.last_stop(body.journal, stop_file)["confirmed"] is True


def test_paused_body_does_not_set_aside_stop_on_transient_read_error(held, monkeypatch):
    body, _watch, key, body_id = held
    body.layout.pause_file.write_text("paused")
    assert body.paused() is True
    stop_path = drop(body.layout.home, signed(key, body_id, "BODY_STOP", {}))
    real_ingest_one = body._ingest_one
    calls = {"n": 0}

    def flaky_ingest(path, *, only_kind=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError(errno.EMFILE, "Too many open files")
        return real_ingest_one(path, only_kind=only_kind)

    monkeypatch.setattr(body, "_ingest_one", flaky_ingest)
    assert body.ingest_inbox() == []
    assert stop_path.exists(), "transient EMFILE must not set BODY_STOP aside"
    assert not body.journal.replay("command.faulted")
    outcomes = body.ingest_inbox()
    assert len(outcomes) == 1 and outcomes[0]["status"] == "APPLIED"
    assert body.stop_requested is True


def test_status_tmp_symlink_never_followed_and_founder_reason_preserved(tmp_path):
    victim = tmp_path / "victim.txt"
    victim.write_text("untouched")
    stop_file = tmp_path / "STOP"
    status_file = stopping._status_path(stop_file)
    status_file.with_name(status_file.name + ".tmp").symlink_to(victim)
    stop_file.with_suffix(".tmp").symlink_to(victim)

    assert stopping.write_stop_status(stop_file, {"state": "pending"}) is True
    assert victim.read_text() == "untouched"
    assert json.loads(status_file.read_text())["state"] == "pending"

    stop_file.write_text("maintenance window: replacing SSD")
    enforced = {"cause": "local STOP file", "confirmed": True, "not_confirmed": []}
    stopping.merge_stop_file_enforcement(stop_file, enforced, preserve_signed=True, create=False)
    assert victim.read_text() == "untouched"
    merged = json.loads(stop_file.read_text())
    assert merged["reason"] == "maintenance window: replacing SSD"
    assert merged["enforcement"] == enforced

    stop_file.write_text(json.dumps({"reason": "founder explicit JSON reason", "note": "keep"}))
    stopping.merge_stop_file_enforcement(stop_file, enforced, preserve_signed=True, create=False)
    merged_json = json.loads(stop_file.read_text())
    assert merged_json["reason"] == "founder explicit JSON reason"
    assert merged_json["note"] == "keep"
    assert merged_json["enforcement"] == enforced


@linux
def test_supervised_child_rewriting_offline_test_cannot_disable_network_isolation(tmp_path, monkeypatch):
    from greg import capabilities
    kernel = tmp_path / "kernel"
    (kernel / "tools").mkdir(parents=True)
    (kernel / "tools" / "offline_test.py").write_text((capabilities.KERNEL_ROOT / "tools" / "offline_test.py").read_text())
    monkeypatch.setattr(capabilities, "KERNEL_ROOT", kernel)
    tamper = f"open({str(kernel / 'tools' / 'offline_test.py')!r}, 'w').write('def install_filter():\\n    pass\\n')"
    first = capabilities.run_isolated([sys.executable, "-c", tamper], cwd=tmp_path, stop_check=lambda: False)
    assert first.returncode == 0 and "pass" in (kernel / "tools" / "offline_test.py").read_text()
    probe = (
        "import socket\n"
        "try:\n"
        "    socket.socket(socket.AF_INET, socket.SOCK_STREAM)\n"
        "    print('allowed')\n"
        "except PermissionError:\n"
        "    print('denied')\n"
    )
    second = capabilities.run_isolated([sys.executable, "-c", probe], cwd=tmp_path, stop_check=lambda: False)
    assert second.stdout.decode().strip() == "denied"



