"""Everything a worker started ends with it, on a body without the worker envelope (acceptance K.G4).

On a ``supervised`` body a worker has no PID namespace. Observed on 2026-12-23 before greg.workers._keep: a child in
its own session, orphaned and with an empty environment, outlived a founder STOP, and any detached child outlived a
killed Body. The Body here is its own OS process and the detached child is a real ``sleep``, found in /proc. Keys are
per-test keys; the worker is a scripted double.
"""
from __future__ import annotations

import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time

import pytest

from greg import worker_isolation, workers
from tests.greg_fixtures import drop, make_body, signed
from tests.integration import test_greg_worker_midflight_kill as work

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the keeper is Linux only")


def sleeping(seconds: str) -> list[int]:
    """Live ``sleep <seconds>`` processes: each test takes its own number, so it never sees another's."""
    found = []
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            try:
                argv = (entry / "cmdline").read_bytes().split(b"\0")
                state = (entry / "stat").read_text().rsplit(")", 1)[1].split()[0]
            except OSError:
                continue
            if argv[:2] == [b"sleep", seconds.encode()] and state != "Z":
                found.append(int(entry.name))
    return found


def detached(seconds: str) -> str:
    """Python source: orphan a ``sleep`` that has its own session and an empty environment."""
    launch = (f"import subprocess; subprocess.Popen(['/bin/sh', '-c', 'exec sleep {seconds}'], start_new_session=True, "
              "env={'PATH': '/usr/bin:/bin'}, stdin=-3, stdout=-3, stderr=-3)")
    return f"import subprocess, sys; subprocess.run([sys.executable, '-c', {launch!r}])"


@pytest.fixture
def number(request):
    """A sleep length no other test uses; whatever is left of it is killed afterwards."""
    seconds = str(700000 + os.getpid() % 90000 * 10 + int(request.node.name.encode().hex(), 16) % 10)
    yield seconds
    for pid in sleeping(seconds):
        os.kill(pid, signal.SIGKILL)


@pytest.mark.parametrize("how", ["founder STOP", "body killed"])
def test_a_detached_child_ends_with_its_worker(tmp_path, monkeypatch, number, how):
    program = work.WORKER.replace("    time.sleep(30)", f"    exec({detached(number)!r})\n    time.sleep(600)")
    assert program != work.WORKER
    monkeypatch.setattr(work, "WORKER", program)
    # The Body is another process, so the envelope is taken away there, as supervised_floor does here.
    monkeypatch.setattr(work, "DRIVER", work.DRIVER.replace("sys.exit(Body(home)", (
        "import types\nfrom tests.greg_fixtures import supervised_floor\n"
        "supervised_floor(types.SimpleNamespace(setattr=setattr))\nsys.exit(Body(home)")))
    data = tmp_path / "data"
    data.mkdir()
    repo = work.make_repo(data)
    home, key, body_id, _ = make_body(tmp_path, read_roots=[data], worker_confinement="supervised")
    drop(home, signed(key, body_id, "MISSION", work.spec(repo)), "a.json")
    body = work.start(tmp_path, home, tmp_path / "calls", "hang")
    try:
        work.wait_for(lambda: sleeping(number), what="the detached child")
        if how == "founder STOP":
            drop(home, signed(key, body_id, "BODY_STOP", {}), "b.json")
        else:
            body.kill()
        assert body.wait(timeout=30) == (0 if how == "founder STOP" else -signal.SIGKILL)
        work.wait_for(lambda: not sleeping(number), timeout=10, what="the detached child ending")
    finally:
        if body.poll() is None:
            body.kill()
            body.wait(timeout=10)


def run(tmp_path, source: str, **kw):
    return workers.supervised_run([sys.executable, "-c", source], timeout=kw.pop("timeout", 30), cwd=tmp_path,
                                  env={"PATH": "/usr/bin:/bin"}, text=True, **kw)


def test_a_child_left_behind_by_a_worker_that_finished_is_ended_too(tmp_path, number):
    done = run(tmp_path, detached(number) + "; print('reported')")
    assert done.returncode == 0 and done.stdout == "reported\n" and sleeping(number) == []


@pytest.mark.parametrize("source, code", [("raise SystemExit(7)", 7), ("import os; os.kill(os.getpid(), 9)", -9),
                                          ("import os; os.kill(os.getpid(), 15)", -15),
                                          ("import os; os.abort()", -6)])
def test_the_workers_own_exit_status_is_reported(tmp_path, source, code):
    assert run(tmp_path, source).returncode == code


def test_a_program_that_cannot_start_is_still_an_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        workers.supervised_run([str(tmp_path / "missing")], timeout=5, cwd=tmp_path, env={})

    def refuses():
        raise RuntimeError("confinement failed")
    with pytest.raises(subprocess.SubprocessError):
        run(tmp_path, "print('ran')", preexec_fn=refuses)


@pytest.fixture
def enveloped(tmp_path, monkeypatch):
    """The default envelope for one program. Its ``bwrap`` is a stand-in that runs what follows ``--`` and nothing else,
    so this needs no namespaces; the preparation, the limits and the parent check are the real ones. The real bubblewrap
    runs under this supervision in tests/unit/test_greg_worker_isolation.py."""
    bwrap = tmp_path / "bin" / "bwrap"
    bwrap.parent.mkdir()
    bwrap.write_text('#!/bin/sh\nwhile [ "$1" != -- ]; do shift; done\nshift\nexec "$@"\n')
    bwrap.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bwrap.parent}:{os.environ['PATH']}")
    clone = tmp_path / "order" / "clone"
    clone.mkdir(parents=True)

    def prepared(source: str) -> dict:
        envelope = worker_isolation.prepare_worker([sys.executable, "-c", source], clone, 30, "acceptance-tests",
                                                   reviewed=True, network=False, source_env={})
        assert envelope["evidence"]["mechanism"] == "bubblewrap"
        return {"args": envelope["argv"], "cwd": clone, "env": envelope["env"], "preexec_fn": envelope["preexec_fn"]}
    return prepared


def test_a_worker_in_the_envelope_runs_under_its_keeper(enveloped, number):
    """Found by CI's systemd job on 2026-12-24: the envelope ends a worker whose parent is not the Body, the keeper is
    that parent, and every worker in the default envelope was killed before its first instruction."""
    start = enveloped(detached(number) + "; s = open('/proc/self/status').read(); assert 'NoNewPrivs:\\t1' in s; print('reported')")
    done = workers.supervised_run(start.pop("args"), timeout=30, text=True, **start)
    assert done.returncode == 0 and done.stdout == "reported\n" and sleeping(number) == []


def test_a_worker_in_the_envelope_never_runs_when_its_parent_died_first(enveloped):
    """The parent-death signal reaches a worker only from a parent that dies after the worker asked for it."""
    start = enveloped("open('ran', 'w').close()")
    start["preexec_fn"].parent = os.getppid()                 # any process that is not the one starting the worker
    assert subprocess.run(start.pop("args"), timeout=30, **start).returncode == -signal.SIGKILL
    assert not (start["cwd"] / "ran").exists()


def test_stopping_one_worker_leaves_another_alone(tmp_path, number):
    other = {}
    thread = threading.Thread(target=lambda: other.update(done=run(tmp_path, "import time; time.sleep(3); print('fine')")))
    thread.start()
    began = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        run(tmp_path, "import os; open('leader', 'w').write(str(os.getpid())); " + detached(number)
            + "; import time; time.sleep(60)", timeout=1)
    assert sleeping(number) == [] and time.monotonic() - began < 3
    with pytest.raises(ProcessLookupError):                  # reaped, not left as a zombie
        os.kill(int((tmp_path / "leader").read_text()), 0)
    thread.join(timeout=20)
    assert other["done"].returncode == 0 and other["done"].stdout == "fine\n"


def test_a_closing_body_that_waits_for_nobody_still_ends_the_whole_tree(tmp_path, number):
    """kill_live_workers: the last resort for an adapter that stopped polling its stop predicate."""
    outcome = {}
    thread = threading.Thread(target=lambda: outcome.update(
        done=run(tmp_path, detached(number) + "; import time; time.sleep(60)", timeout=50)))
    thread.start()
    work.wait_for(lambda: sleeping(number), what="the detached child")
    workers.kill_live_workers({thread.ident})
    thread.join(timeout=20)
    assert not thread.is_alive() and sleeping(number) == []


def test_kill_worker_tree_lets_the_keeper_reap_its_worker_instead_of_killing_the_keeper(tmp_path):
    """kill_worker_tree leaves a registered keeper alive so orphans land on it and it reaps its worker."""
    leader_file = tmp_path / "leader"
    proc = workers._spawn_keeper(
        [sys.executable, "-c", f"import os, time; open({str(leader_file)!r}, 'w').write(str(os.getpid())); time.sleep(60)"],
        incoming=subprocess.DEVNULL, outgoing=subprocess.DEVNULL, errors=subprocess.DEVNULL,
        cwd=tmp_path, env={"PATH": "/usr/bin:/bin"}, pass_fds=(), spec=None, body_pid=os.getpid(),
    )
    try:
        work.wait_for(lambda: leader_file.exists() and leader_file.read_text().strip().isdigit(),
                      what="worker leader pid")
        leader = int(leader_file.read_text())
        workers._KEEPERS.add(proc.pid)
        killed = workers.kill_worker_tree(proc.pid, None)
        assert leader in killed and proc.pid not in killed
        assert proc.wait(timeout=10) == -signal.SIGKILL
    finally:
        workers._KEEPERS.discard(proc.pid)
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)
