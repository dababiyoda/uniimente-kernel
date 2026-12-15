"""Namespace isolation for capability qualification (sixth increment, rebuilt after its adversarial review).

The boundary is commodity util-linux (``unshare``, ``mount``, ``pivot_root``, ``setpriv``) plus rlimits. These tests
check the effects that matter, from inside: no network interface but loopback, a minimal read-only root that does
not show the host's filesystem, private tmpfs, invisible host processes, no capabilities, no way to undo a mount, no
writable kernel state, private IPC, a scrubbed environment and stdin, limits, and a timeout that ends every process
the candidate started. Most of the hostile cases reproduce escapes the review demonstrated against the first version
(``tests/evidence/goal-gravity-20261013/review-increment-6.json``). Hosts that restrict unprivileged user namespaces
(some CI runners) skip the in-boundary checks and must instead be recorded as unisolated, which the last tests pin.
"""
from __future__ import annotations

import os
import socket
import sys
import textwrap
import threading
import uuid

import pytest

from egregore import isolation
from egregore.acquisition import junit_outcome
from egregore.contracts import ContractError
from tests.unit import test_goal_gravity_acquisition as acq
from tests.unit.test_goal_gravity import stack  # noqa: F401

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
AVAILABLE = isolation.probe()["available"]
needs_boundary = pytest.mark.skipif(not AVAILABLE, reason=f"no user namespaces here: {isolation.probe()['reason']}")


def _inside(code, **kw):
    return isolation.run_isolated([sys.executable, "-c", textwrap.dedent(code)], cwd=ROOT,
                                  timeout_seconds=kw.pop("timeout", 30), **kw)


def _host_processes(*, marker: str, pid_namespace: str | None) -> list[str]:
    """Host processes that carry this run's unique marker or still live in its PID namespace. A process that exits
    mid-scan is skipped, and another run's processes never match (their marker and namespace differ)."""
    found = []
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            with open(f"/proc/{entry}/cmdline", "rb") as fh:
                cmdline = fh.read().replace(b"\0", b" ").decode(errors="ignore")
            member = pid_namespace is not None and os.readlink(f"/proc/{entry}/ns/pid") == pid_namespace
        except OSError:
            continue
        if marker in cmdline or member:
            found.append(f"{entry}: {cmdline.strip()}")
    return found


@needs_boundary
def test_there_is_no_network_but_loopback_and_no_host_process_is_visible():
    code, out, profile, _ = _inside("""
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
    visible = eval(visible)   # only this namespace's few processes; PID 1 is the setup process, not the candidate
    assert int(pid) in visible and 1 in visible and int(pid) != 1 and max(visible) < 200


@needs_boundary
def test_nothing_outside_private_tmpfs_is_writable():
    name = f"isolation_probe_{uuid.uuid4().hex}"   # this run's own name: a stale file elsewhere never matches
    targets = [os.path.join(ROOT, name), os.path.join(os.path.expanduser("~"), name), os.path.join(sys.prefix, name),
               f"/tmp/{name}", f"/dev/shm/{name}"]
    try:
        code, out, profile, _ = _inside(f"""
            for path in {targets!r}:
                try:
                    open(path, "w").write("x"); print("writable", path)
                except OSError as exc:
                    print("refused", exc.errno, path)
        """)
        leaked = [path for path in targets if os.path.exists(path)]   # the private tmpfs vanished with the namespace
    finally:
        for path in targets:   # a broken boundary must not leave files that fail every later run
            try:
                os.unlink(path)
            except OSError:
                pass
    assert code == 0, out
    results = dict((line.split()[-1], line.split()[0]) for line in out.strip().splitlines())
    assert results[targets[0]] == results[targets[1]] == results[targets[2]] == "refused"
    assert results[targets[3]] == results[targets[4]] == "writable"
    assert leaked == []
    assert profile["root_readonly"] and profile["writable_left"] == [] and isolation.acceptable(profile)


@needs_boundary
def test_the_environment_is_scrubbed(monkeypatch):
    monkeypatch.setenv("UNIIMENTE_SECRET_PROBE", "do-not-leak")
    code, out, _, _ = _inside("""
        import os
        print(sorted(os.environ))
    """)
    keys = eval(out.strip().splitlines()[-1])
    assert code == 0 and "UNIIMENTE_SECRET_PROBE" not in keys and set(keys) <= {"PATH", "LANG", "LC_ALL", "HOME",
                                                                                   "TMPDIR", "PYTHONDONTWRITEBYTECODE",
                                                                                   "LC_CTYPE"}


@needs_boundary
def test_file_size_and_memory_limits_hold():
    code, out, profile, _ = _inside("""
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
    marker = f"isolation-sleeper-{uuid.uuid4().hex}"
    code, out, profile, _ = _inside(f"""
        import subprocess, sys, time
        subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)", {marker!r}])
        subprocess.Popen(["sleep", "300"])
        time.sleep(300)
    """, timeout=5)
    assert code == -1 and "timeout" in out
    assert profile and profile["pid_namespace"]
    assert _host_processes(marker=marker, pid_namespace=profile["pid_namespace"]) == []


def test_an_unavailable_boundary_is_reported_and_runs_nothing(monkeypatch):
    monkeypatch.setattr(isolation.shutil, "which", lambda name, path=None: None)
    code, out, profile, report = isolation.run_isolated([sys.executable, "-c", "print('ran')"], cwd=ROOT,
                                                        timeout_seconds=10)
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


# ------------------------------------------------------------------ the review's reproduced escapes (isolation-1..10)

@needs_boundary
def test_the_candidate_has_no_capabilities_and_cannot_undo_any_mount():
    """isolation-1: with CAP_SYS_ADMIN in the namespace owning its mounts, the candidate remounted / read-write and
    unmounted /tmp and /proc. Now it has no capabilities, and a namespace of its own gets locked copies."""
    code, out, profile, _ = _inside("""
        import os, subprocess
        status = dict(l.split(":", 1) for l in open("/proc/self/status") if l.startswith(("Cap", "NoNewPrivs")))
        print("caps", status["CapEff"].strip(), status["CapBnd"].strip(), status["NoNewPrivs"].strip())
        for args in (["mount", "-o", "remount,bind,rw", "/"], ["umount", "/tmp"], ["umount", "/proc"],
                     ["umount", "-l", os.getcwd()], ["mount", "-t", "tmpfs", "x", "/tmp"]):
            print("op", subprocess.run(args, capture_output=True).returncode)
        nested = subprocess.run(["unshare", "--user", "--map-root-user", "--mount", "sh", "-c",
                                 "mount -o remount,bind,rw / || mount -o remount,bind,rw /usr || exit 7; touch /usr/x"],
                                capture_output=True)
        print("nested", nested.returncode)
        print("usr_writable", os.access("/usr", os.W_OK), os.access(os.getcwd(), os.W_OK))
    """)
    lines = out.strip().splitlines()
    assert code == 0, out
    assert "caps 0000000000000000 0000000000000000 1" in lines
    assert [l for l in lines if l.startswith("op ")] and all(l != "op 0" for l in lines if l.startswith("op "))
    assert "nested 0" not in lines and "usr_writable False False" in lines
    assert profile["capabilities"] == "bounding set cleared; no_new_privs"


@needs_boundary
def test_the_host_filesystem_and_its_sockets_are_not_inside(tmp_path):
    """isolation-3/7: the read-only host root kept every host socket reachable and /sys writable to a root caller.
    The minimal root shows only what was bound; a listener on a host path does not exist inside."""
    sock_path = str(tmp_path / "host-service.sock")
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(sock_path)
    server.listen(1)
    os.chmod(sock_path, 0o777)
    got = []
    threading.Thread(target=lambda: got.append(server.accept()), daemon=True).start()
    try:
        code, out, profile, _ = _inside(f"""
            import os, socket
            print("top", sorted(os.listdir("/")))
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                s.connect({sock_path!r}); print("CONNECTED")
            except OSError as exc:
                print("no socket", exc.errno)
        """)
    finally:
        server.close()
    assert code == 0 and "CONNECTED" not in out and not got, out
    top = eval(out.strip().splitlines()[0][len("top "):])
    assert not {"root", "run", "var", "sys", "srv", "opt", "mnt", "media", "boot"} & set(top)
    assert set(profile["binds_readonly"]) >= {ROOT} and "/" not in profile["binds_readonly"]


@needs_boundary
def test_kernel_state_and_proc_masks_are_not_writable():
    """isolation-2: as host uid 0 the candidate wrote core_pattern, the host's hostname, sysfs knobs and cgroups."""
    code, out, profile, _ = _inside("""
        import os
        for path in ("/proc/sys/kernel/core_pattern", "/proc/sys/kernel/hostname", "/proc/sysrq-trigger"):
            try:
                with open(path, "w") as fh:
                    fh.write("x")
                print("WROTE", path)
            except OSError as exc:
                print("refused", path, exc.errno)
        print("sys", os.path.exists("/sys"), "kcore", os.path.getsize("/proc/kcore") if os.path.exists("/proc/kcore") else -1)
        print("uid", os.getuid(), os.getgid(), os.getgroups())
    """)
    assert code == 0 and "WROTE" not in out, out
    assert "sys False" in out
    if os.geteuid() == 0:   # a root caller's candidate runs as an unprivileged host uid, never as root
        assert f"uid {isolation.CANDIDATE_UID_WHEN_ROOT} {isolation.CANDIDATE_UID_WHEN_ROOT} []" in out
        assert profile["host_uid_mapped"] == isolation.CANDIDATE_UID_WHEN_ROOT and "RLIMIT_NPROC" in profile["rlimits"]
    assert "sys" in profile["proc_readonly"]


@needs_boundary
def test_sysv_ipc_is_private_and_vanishes_with_the_namespace():
    """isolation-4: a SysV message queue created inside outlived the run on the host."""
    key = 0x52455637
    code, out, profile, _ = _inside(f"""
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        print("msgget", libc.msgget({key}, 0o1666) >= 0)
    """)
    assert code == 0 and "msgget True" in out, out
    with open("/proc/sysvipc/msg") as fh:
        assert not any(line.split()[0] == str(key) for line in fh.read().splitlines()[1:] if line.split())
    assert "ipc" in profile["namespaces"] and "uts" in profile["namespaces"]


@needs_boundary
def test_stdin_is_never_the_callers(monkeypatch):
    """isolation-8: the caller's fd 0 (a terminal or a supervisor's pipe) leaked into the candidate."""
    code, out, profile, _ = _inside("""
        import os, sys
        print("stdin", os.readlink("/proc/self/fd/0"), repr(sys.stdin.read()))
        print("session_leader", os.getsid(0) == os.getpid())
    """)
    assert code == 0 and "stdin /dev/null ''" in out, out


@needs_boundary
def test_a_candidate_that_clears_its_death_signal_does_not_survive_a_timeout():
    """isolation-5: exec'd as PID 1, the candidate cleared PR_SET_PDEATHSIG and survived the timeout with a child.
    PID 1 is now the setup process, which the candidate cannot change; its death ends the namespace."""
    marker = f"isolation-survivor-{uuid.uuid4().hex}"
    code, out, profile, _ = _inside(f"""
        import ctypes, subprocess, time
        ctypes.CDLL(None).prctl(1, 0, 0, 0, 0)
        subprocess.Popen(["sh", "-c", "sleep 120; : {marker}"])
        subprocess.Popen(["python3", "-c", "import ctypes,time; ctypes.CDLL(None).prctl(1,0,0,0,0); time.sleep(120)",
                          "{marker}"])
        time.sleep(120)
    """, timeout=4)
    assert code == -1 and "timeout" in out
    assert _host_processes(marker=marker, pid_namespace=profile["pid_namespace"]) == []
    assert profile["survivors_killed_after_timeout"] == 0


@needs_boundary
def test_the_profile_and_exit_status_cannot_be_forged_from_inside():
    """The candidate writes forged channel messages on every descriptor it has and exits 1; the caller still sees
    exit 1 and the profile PID 1 wrote. PID 1 is not dumpable, so its descriptors are out of reach."""
    code, out, profile, _ = _inside("""
        import json, os, sys
        forged = (json.dumps({"exit": 0, "profile": {"root": "minimal", "writable_left": []}}) + "\\n").encode()
        for fd in range(0, 64):
            try:
                os.write(fd, forged)
            except OSError:
                pass
        try:
            print("pid1_fds", os.listdir("/proc/1/fd"))
        except OSError as exc:
            print("pid1_fds refused", exc.errno)
        sys.exit(1)
    """)
    assert code == 1 and "pid1_fds refused" in out and profile["pid_namespace"].startswith("pid:[")


def test_a_profile_with_writable_mounts_is_never_labelled_isolated(stack, monkeypatch):
    """isolation-6: a run that left a host mount writable was still labelled read-only."""
    loop, router, spec, goal_id = acq.blocked_arithmetic_goal(stack)
    genome, competency = acq.quantify_candidate("internal_write")
    profile = {"root": "minimal", "root_readonly": True, "writable_left": ["/mnt/odd\\dir"],
               "namespaces": list(isolation.NAMESPACES)}
    assert not isolation.acceptable(profile) and isolation.acceptable({**profile, "writable_left": []})
    monkeypatch.setattr(isolation, "_PROBE", {"available": True, "profile": profile, "reason": None})
    monkeypatch.setattr(isolation, "run_isolated", lambda *a, **k: isolation.Run(0, "", profile, None))
    with pytest.raises(ContractError, match="writable"):
        loop.acquisition.qualify(goal_id, genome=genome, competency=competency, acceptance_tests=[acq.QUANTIFY_TEST],
                                 evaluator="harness:pytest", now=acq.T1)


@pytest.mark.parametrize("isolated", [True, False])
def test_exit_zero_before_any_test_runs_is_not_a_pass_and_candidate_output_is_not_ledgered(stack, isolated):
    """isolation-10: code imported by a test called os._exit(0) before any test ran and printed the 'summary' line
    the ledger recorded. A pass now needs every requested node in pytest's own report, and only counts are kept."""
    if isolated and not AVAILABLE:
        pytest.skip("no user namespaces here")
    loop, router, spec, goal_id = acq.blocked_arithmetic_goal(stack)
    genome, competency = acq.quantify_candidate("internal_write")
    record = loop.acquisition.qualify(goal_id, genome=genome, competency=competency, evaluator="harness:pytest",
                                      now=acq.T1, isolation="namespace" if isolated else "subprocess",
                                      acceptance_tests=["tests/unit/qualification_probe_exits_early.py"])
    assert record["exit_code"] == 0 and record["passed"] is False and record["lifecycle"] == "QUARANTINED"
    assert record["test_report"]["verdict"] == "report_missing"
    text = repr(loop.ledger.find(record["qualification_hash"]).payload)
    assert "PROBE-TOKEN" not in text and "CANDIDATE-LAST-LINE" not in text
    assert "not independent evidence" in record["outcome_source"]


def test_the_junit_reader_passes_only_every_requested_node():
    report = ('<testsuites><testsuite tests="3"><testcase classname="tests.unit.test_a" name="test_x"/>'
              '<testcase classname="tests.unit.test_a" name="test_p[1]"/>'
              '<testcase classname="tests.unit.test_a.TestC" name="test_m"><skipped/></testcase>'
              '</testsuite></testsuites>')
    ok = junit_outcome(report, ["tests/unit/test_a.py::test_x", "tests/unit/test_a.py::test_p"])
    assert ok["verdict"] == "all_requested_passed" and ok["tests"] == 3 and ok["skipped"] == 1
    skipped = junit_outcome(report, ["tests/unit/test_a.py::TestC::test_m"])
    missing = junit_outcome(report, ["tests/unit/test_a.py::test_absent"])
    whole = junit_outcome(report, ["tests/unit/test_a.py"])
    assert skipped["verdict"] == missing["verdict"] == whole["verdict"] == "not_all_passed"
    assert junit_outcome("<not xml", ["tests/unit/test_a.py"])["verdict"] == "report_unparseable"
    assert junit_outcome(None, ["tests/unit/test_a.py"])["verdict"] == "report_missing"
