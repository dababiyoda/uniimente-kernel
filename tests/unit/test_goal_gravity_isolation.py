"""Namespace isolation for capability qualification (sixth increment).

The boundary is commodity util-linux ``unshare`` plus rlimits. These tests check the effects that matter, from
inside: no network interface but loopback, nothing outside private tmpfs mounts is writable (the repository, the
home directory, the interpreter's own tree), host processes are invisible, the environment is scrubbed, limits hold
and a timeout ends the whole namespace. Hosts that restrict unprivileged user namespaces (some CI runners) skip the
in-boundary checks and must instead be recorded as unisolated, which the last tests pin.
"""
from __future__ import annotations

import os
import sys
import textwrap

import pytest

from egregore import isolation
from egregore.contracts import ContractError
from tests.unit import test_goal_gravity_acquisition as acq
from tests.unit.test_goal_gravity import stack  # noqa: F401

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
AVAILABLE = isolation.probe()["available"]
needs_boundary = pytest.mark.skipif(not AVAILABLE, reason=f"no user namespaces here: {isolation.probe()['reason']}")


def _inside(code, **kw):
    return isolation.run_isolated([sys.executable, "-c", textwrap.dedent(code)], cwd=ROOT,
                                  timeout_seconds=kw.pop("timeout", 30), **kw)


@needs_boundary
def test_there_is_no_network_but_loopback_and_no_host_process_is_visible():
    code, out, profile = _inside("""
        import os, socket
        print(sorted(name for _, name in socket.if_nameindex()))
        print(os.getpid(), sorted(int(p) for p in os.listdir('/proc') if p.isdigit()))
        try:
            socket.create_connection(("192.0.2.1", 80), timeout=2); print("CONNECTED")
        except OSError as exc:
            print("refused", exc.errno)
    """)
    lines = out.strip().splitlines()
    assert code == 0 and lines[0] == "['lo']" and "CONNECTED" not in out, out
    pid, visible = lines[1].split(" ", 1)
    assert pid == "1" and max(eval(visible)) < 50   # only this namespace's few processes


@needs_boundary
def test_nothing_outside_private_tmpfs_is_writable():
    targets = [os.path.join(ROOT, "isolation_probe"), os.path.expanduser("~/isolation_probe"),
               os.path.join(sys.prefix, "isolation_probe"), "/tmp/isolation_probe", "/dev/shm/isolation_probe"]
    code, out, profile = _inside(f"""
        for path in {targets!r}:
            try:
                open(path, "w").write("x"); print("writable", path)
            except OSError as exc:
                print("refused", exc.errno, path)
    """)
    assert code == 0, out
    results = dict((line.split()[-1], line.split()[0]) for line in out.strip().splitlines())
    assert results[targets[0]] == results[targets[1]] == results[targets[2]] == "refused"
    assert results["/tmp/isolation_probe"] == results["/dev/shm/isolation_probe"] == "writable"
    for path in targets:
        assert not os.path.exists(path)   # the private tmpfs vanished with the namespace
    assert profile["root_readonly"] and profile["writable_left"] == []


@needs_boundary
def test_the_environment_is_scrubbed(monkeypatch):
    monkeypatch.setenv("UNIIMENTE_SECRET_PROBE", "do-not-leak")
    code, out, _ = _inside("""
        import os
        print(sorted(os.environ))
    """)
    keys = eval(out.strip().splitlines()[-1])
    assert code == 0 and "UNIIMENTE_SECRET_PROBE" not in keys and set(keys) <= {"PATH", "LANG", "LC_ALL", "HOME",
                                                                                   "TMPDIR", "PYTHONDONTWRITEBYTECODE",
                                                                                   "LC_CTYPE"}


@needs_boundary
def test_file_size_and_memory_limits_hold():
    code, out, profile = _inside("""
        import resource
        try:
            bytearray(4 * 1024 ** 3); print("allocated")
        except MemoryError:
            print("memory refused")
        print(resource.getrlimit(resource.RLIMIT_FSIZE)[0])
    """)
    assert code == 0 and "memory refused" in out and str(64 * 1024 ** 2) in out
    assert profile["rlimits"]["RLIMIT_CORE"] == 0


@needs_boundary
def test_a_timeout_ends_the_whole_namespace(tmp_path):
    marker = "/tmp/isolation_sleeper"
    code, out, _ = _inside(f"""
        import subprocess, time
        subprocess.Popen(["sleep", "300"])
        open({marker!r}, "w").write("started")
        time.sleep(300)
    """, timeout=5)
    assert code == -1 and "timeout" in out
    assert not any("sleep 300" in open(f"/proc/{p}/cmdline", "rb").read().replace(b"\0", b" ").decode(errors="ignore")
                   for p in os.listdir("/proc") if p.isdigit() and os.path.exists(f"/proc/{p}/cmdline"))


def test_an_unavailable_boundary_is_reported_and_runs_nothing(monkeypatch):
    monkeypatch.setattr(isolation.shutil, "which", lambda name: None)
    code, out, profile = isolation.run_isolated([sys.executable, "-c", "print('ran')"], cwd=ROOT, timeout_seconds=10)
    assert code == isolation.SETUP_FAILED and profile is None and "ran" not in out and "unavailable" in out


def test_required_namespace_isolation_is_refused_when_unavailable_and_auto_records_the_unisolated_run(stack, monkeypatch):
    """Qualification never claims more isolation than ran."""
    loop, router, spec, goal_id = acq.blocked_arithmetic_goal(stack)
    genome, competency = acq.quantify_candidate("internal_write")
    monkeypatch.setattr(isolation, "_PROBE", {"available": False, "profile": None, "reason": "restricted here"})
    with pytest.raises(ContractError, match="restricted here"):
        loop.acquisition.qualify(goal_id, genome=genome, competency=competency, acceptance_tests=[acq.QUANTIFY_TEST],
                                 evaluator="harness:pytest", now=acq.T1, isolation="namespace")
    record = loop.acquisition.qualify(goal_id, genome=genome, competency=competency, acceptance_tests=[acq.QUANTIFY_TEST],
                                      evaluator="harness:pytest", now=acq.T1)
    assert "not an isolation boundary" in record["isolation"] and "restricted here" in record["isolation"]
    assert record["isolation_profile"] is None
