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

from greg import worker_isolation as isolation, workers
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


def test_a_confined_worker_runs_under_the_keeper(tmp_path, monkeypatch):
    """Two protections that were written apart: the envelope killed any worker whose parent was not the body, and the
    keeper (greg.workers._keep) is that parent. Together they killed every confined worker at its start."""
    monkeypatch.setattr(isolation, "_backend", lambda **_: ("landlock", 3, None, []))
    (tmp_path / "clone").mkdir()
    envelope = isolation.prepare_worker([sys.executable], tmp_path / "clone", 30, "codex", reviewed=True,
                                        source_env={"PATH": "/usr/bin:/bin"}, config_files={})
    monkeypatch.setattr(isolation, "_install_landlock", lambda *_: None)      # the launch, not the kernel's grants
    done = workers.supervised_run([sys.executable, "-c", "print('ran')"], cwd=tmp_path / "clone", timeout=30, text=True,
                                  env=envelope["env"], preexec_fn=envelope["preexec_fn"])
    assert (done.returncode, done.stdout) == (0, "ran\n"), done.stderr


def test_a_worker_whose_body_is_gone_still_never_starts():
    child = ("import sys\n"
             "sys.path.insert(0, sys.argv[1])\n"
             "from greg.worker_isolation import _started_by\n"
             "print(_started_by(int(sys.argv[2])))\n")
    root = str(Path(isolation.__file__).resolve().parents[1])
    argv = [sys.executable, "-c", child, root]
    middle = "import subprocess, sys; sys.exit(subprocess.run(sys.argv[1:]).returncode)"

    def says(*command):
        return subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip()
    body = str(os.getpid())
    assert says(*argv, body) == "True"                                                    # started by the body
    assert says(sys.executable, "-c", middle, *argv, body) == "True"                      # by its keeper
    assert says(sys.executable, "-c", middle, sys.executable, "-c", middle, *argv, body) == "False"    # deeper
    assert says(*argv, "999999999") == "False"   # another body
