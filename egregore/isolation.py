"""Namespace isolation for running an untrusted capability's acceptance tests.

Capability qualification (``egregore.acquisition.AcquisitionLadder.qualify``) used to run a candidate's tests as a
plain subprocess inside this repository and said so ("not an isolation boundary"). The residual deficit was an
isolation boundary; the acquire-before-invent route is commodity Linux: util-linux ``unshare``, ``mount``,
``pivot_root`` and ``setpriv``, the same kernel mechanisms bubblewrap and container runtimes use. Nothing here is a new
sandbox technology. (bubblewrap itself is the stronger acquisition where a host has it; this host does not.)

Inside the boundary (each property is checked from inside by ``tests/unit/test_goal_gravity_isolation.py``):

* **Its own user, network, PID, mount, IPC, UTS and cgroup namespaces.** The network namespace holds only a loopback
  interface that is down; SysV IPC objects and the hostname are private.
* **A minimal read-only root.** The candidate does not see the host's filesystem. A fresh tmpfs becomes ``/`` and only
  what the run needs is bound into it read-only: the system directories (``/usr`` and the ``/bin``, ``/lib`` links or
  directories), a few ``/etc`` files the dynamic linker and libc read, the interpreter's tree and the working copy.
  ``/run``, ``/var``, ``/home``, ``/root``, ``/sys`` and host socket paths do not exist inside. ``/tmp`` and
  ``/dev/shm`` are private tmpfs mounts that vanish with it; ``/dev`` holds only null, zero, full, random and urandom.
  ``/proc`` is the namespace's own, with the paths container runtimes mask made read-only or hidden.
* **No capabilities.** The candidate starts through ``setpriv`` with the capability bounding set cleared and
  ``no_new_privs`` set, so it cannot remount, unmount or create devices, and mounts it might copy into a namespace of
  its own stay locked by the kernel. When the caller is root the candidate also runs as host uid 65534, never as root.
* **A trusted PID 1.** The setup process stays PID 1, forks the candidate and is not dumpable; when the supervising
  call dies or times out, PID 1 is killed and the kernel ends every process in the namespace. Survivors are checked
  for from the host after a timeout.
* **Resource limits** per process (CPU seconds, address space, file size, open files, no core dumps) and a process
  count when the candidate runs as its own uid. There is no aggregate memory bound (that needs a delegated cgroup).
* **A scrubbed environment and no inherited stdin**: only locale, ``PATH``, a private ``HOME``/``TMPDIR`` and bytecode
  suppression; stdin is ``/dev/null`` and the run is a new session.
* **A private report channel.** The profile of what was applied and the candidate's exit status reach the caller on a
  pipe only PID 1 holds, so the candidate cannot forge them. A test report the candidate's own process writes is
  passed on as that process's report, not as independent evidence.

What it is not: the SR001 independent isolated verification facility, a microVM, a seccomp filter, or a defence against
kernel exploits; a socket placed inside a bound directory is reachable. Where user namespaces are unavailable (some
hosts restrict them), :func:`probe` says so and the caller either refuses or runs unisolated with that fact recorded;
it is never silently downgraded. Every run returns a profile of what was actually applied, which the qualification
record carries, and :func:`label` describes only that.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from typing import Any, NamedTuple, Sequence

UNISOLATED_LABEL = "subprocess with a timeout inside this repository; not an isolation boundary"
SETUP_FAILED = 97
CANDIDATE_UID_WHEN_ROOT = 65534
REPORT_LIMIT = 256 * 1024
SYSTEM_PATHS = ("/usr", "/bin", "/sbin", "/lib", "/lib32", "/lib64", "/libx32")
ETC_FILES = ("/etc/passwd", "/etc/group", "/etc/nsswitch.conf", "/etc/hosts", "/etc/localtime", "/etc/ld.so.cache",
             "/etc/ld.so.conf")
ETC_DIRS = ("/etc/alternatives",)   # Debian's interpreter links (/usr/bin/python3 -> /etc/alternatives/python3)
# The paths container runtimes (runc's default spec) make read-only or hide in /proc.
PROC_READONLY = ("bus", "fs", "irq", "sys", "sysrq-trigger")
PROC_HIDDEN = ("acpi", "asound", "kcore", "keys", "latency_stats", "sched_debug", "scsi", "timer_list", "timer_stats")
ALLOWED_WRITABLE = ("/tmp", "/dev/shm", "/proc", "/dev/null", "/dev/zero", "/dev/full", "/dev/random", "/dev/urandom")
NAMESPACES = ("user", "network", "pid", "mount", "ipc", "uts", "cgroup")

# The root caller's user namespace is mapped by a helper in the parent namespace, so the setup keeps host root (it
# must read every path it binds) while the candidate runs as an unprivileged host uid.
LAUNCHER = r'''
import ctypes, os, sys
uid, target = int(sys.argv[1]), sys.argv[2:]
libc = ctypes.CDLL(None, use_errno=True)
r, w = os.pipe()
helper = os.fork()
if helper == 0:
    os.close(w)
    if os.read(r, 1) != b"u":
        os._exit(1)
    try:
        for name in ("uid_map", "gid_map"):
            with open("/proc/%d/%s" % (os.getppid(), name), "w") as fh:
                fh.write("0 0 1\n%d %d 1\n" % (uid, uid))
    except OSError:
        os._exit(1)
    os._exit(0)
os.close(r)
ok = libc.unshare(0x10000000) == 0          # CLONE_NEWUSER
os.write(w, b"u" if ok else b"n"); os.close(w)
_, status = os.waitpid(helper, 0)
if not ok or status != 0:
    sys.stderr.write("isolation setup failed: the user namespace could not be mapped\n"); sys.exit(97)
os.execv(target[0], target)
'''

BOOTSTRAP = r'''
import ctypes, json, os, re, resource, stat, subprocess, sys
spec = json.loads(sys.argv[1]); cmd = sys.argv[2:]
channel = spec["channel"]
os.set_inheritable(channel, False)
libc = ctypes.CDLL(None, use_errno=True)
libc.prctl(4, 0, 0, 0, 0)                    # PR_SET_DUMPABLE 0: the candidate cannot read PID 1's memory or fds
def send(**kw):
    os.write(channel, (json.dumps(kw, sort_keys=True) + "\n").encode())
def fail(message):
    send(setup_failed=message); sys.exit(97)
def mount(*args):
    return subprocess.run([spec["mount"], "--no-canonicalize", *args], capture_output=True).returncode == 0
def unescape(field):
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), field)
NR = "/tmp"                                   # staging: a tmpfs over /tmp becomes the new root
def at(path):
    return NR + path
if not mount("--make-rprivate", "/"):
    fail("mounts could not be made private")
held = {}
for path in spec["binds"]:
    try:
        held[path] = os.open(path, os.O_PATH)
    except OSError:
        pass
links = {p: os.readlink(p) for p in spec["links"] if os.path.islink(p)}
if not mount("-t", "tmpfs", "-o", "mode=0755,size=8m,nosuid,nodev", "isolation-root", NR):
    fail("the new root could not be created")
# The private /tmp comes first: a bound path that lives under the host's /tmp (an interpreter or working copy) is
# then bound read-only inside it instead of being hidden by it.
os.makedirs(at("/tmp"))
if not mount("-t", "tmpfs", "-o", "mode=1777,size=%dm,nosuid,nodev" % spec["tmp_mb"], "isolation-tmp", at("/tmp")):
    fail("private tmpfs at /tmp")
bound = []
for path, fd in sorted(held.items()):
    source, target = "/proc/%d/fd/%d" % (os.getpid(), fd), at(path)   # the mount helper is another process
    if os.path.isdir(source):
        os.makedirs(target, exist_ok=True)
    else:
        os.makedirs(os.path.dirname(target), exist_ok=True); open(target, "a").close()
    if not (mount("--bind", source, target) and mount("-o", "remount,bind,ro,nosuid,nodev", target)):
        fail("could not bind %s read-only" % path)
    bound.append(path)
for path, dest in links.items():
    os.symlink(dest, at(path))
os.makedirs(at("/dev"))
if not mount("-t", "tmpfs", "-o", "mode=0755,size=64k,nosuid,noexec", "isolation-dev", at("/dev")):
    fail("private /dev")
for name in ("null", "zero", "full", "random", "urandom"):
    open(at("/dev/" + name), "a").close()
    if not mount("--bind", "/dev/" + name, at("/dev/" + name)):
        fail("device %s" % name)
for name, dest in (("fd", "/proc/self/fd"), ("stdin", "/proc/self/fd/0"), ("stdout", "/proc/self/fd/1"),
                   ("stderr", "/proc/self/fd/2")):
    os.symlink(dest, at("/dev/" + name))
os.makedirs(at("/dev/shm"))
if not mount("-t", "tmpfs", "-o", "mode=1777,size=16m,nosuid,nodev", "isolation-shm", at("/dev/shm")):
    fail("private tmpfs at /dev/shm")
os.makedirs(at("/proc"))
if not mount("-t", "proc", "-o", "nosuid,nodev,noexec", "proc", at("/proc")):
    fail("private /proc")
proc_readonly, proc_hidden = [], []
for name in spec["proc_readonly"]:
    path = at("/proc/" + name)
    if os.path.lexists(path):
        if not (mount("--bind", path, path) and mount("-o", "remount,bind,ro,nosuid,nodev,noexec", path)):
            fail("could not make /proc/%s read-only" % name)
        proc_readonly.append(name)
for name in spec["proc_hidden"]:
    path = at("/proc/" + name)
    if os.path.isdir(path):
        ok = mount("-t", "tmpfs", "-o", "ro,size=4k,nosuid,nodev,noexec", "isolation-mask", path)
    elif os.path.exists(path):
        ok = mount("--bind", at("/dev/null"), path)
    else:
        continue
    if not ok:
        fail("could not hide /proc/%s" % name)
    proc_hidden.append(name)
os.makedirs(at("/.oldroot"))
if not (mount("-o", "remount,bind,ro,nosuid,noexec", at("/dev")) and mount("-o", "remount,bind,ro,nosuid,nodev", NR)):
    fail("the new root could not be made read-only")
os.chdir(NR)
if subprocess.run([spec["pivot_root"], ".", ".oldroot"], capture_output=True).returncode != 0:
    fail("pivot_root failed")
os.chdir("/")
if libc.umount2(b"/.oldroot", 2) != 0:        # MNT_DETACH
    fail("the host root could not be detached")
writable_left, mounts = [], 0
for line in open("/proc/self/mountinfo"):
    parts = line.split()
    point, options = unescape(parts[4]), parts[5].split(",")
    mounts += 1
    if "rw" not in options:
        continue
    if point.startswith("/proc/"):
        if point[len("/proc/"):].split("/")[0] in spec["proc_readonly"]:
            writable_left.append(point)
    elif point not in spec["allowed_writable"]:
        writable_left.append(point)
profile = {"root": "minimal", "root_readonly": True, "binds_readonly": bound, "links": sorted(links),
           "private_tmpfs": ["/dev/shm", "/tmp"], "proc_readonly": proc_readonly, "proc_hidden": proc_hidden,
           "writable_left": sorted(set(writable_left)), "mounts": mounts, "namespaces": spec["namespaces"],
           "pid_namespace": os.readlink("/proc/self/ns/pid"), "candidate_uid": spec["uid"],
           "host_uid_mapped": spec["host_uid"], "capabilities": "bounding set cleared; no_new_privs",
           "rlimits": spec["rlimits"], "stdin": "/dev/null"}
send(profile=profile)
pid = os.fork()
if pid == 0:
    try:
        os.chdir(spec["cwd"])
        for name, value in spec["rlimits"].items():
            resource.setrlimit(getattr(resource, name), (value, value))
        argv = [spec["setpriv"]]
        if spec["uid"] != 0:
            argv += ["--reuid=%d" % spec["uid"], "--regid=%d" % spec["uid"], "--clear-groups"]
        argv += ["--no-new-privs", "--bounding-set=-all", "--inh-caps=-all", "--ambient-caps=-all", "--", *cmd]
        os.execve(spec["setpriv"], argv, spec["env"])
    except BaseException as exc:
        os.write(2, ("isolation setup failed: %s\n" % exc).encode())
    os._exit(97)
code = None
while True:
    try:
        child, status = os.waitpid(-1, 0)
    except ChildProcessError:
        break
    if child == pid:
        code = os.waitstatus_to_exitcode(status)
        break
report = truncated = None
if spec["report"]:
    try:
        fd = os.open(spec["report"], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            st = os.fstat(fd)
            if stat.S_ISREG(st.st_mode) and st.st_uid == spec["uid"]:
                data = os.read(fd, spec["report_limit"] + 1)
                report = data[:spec["report_limit"]].decode("utf-8", "replace")
                truncated = len(data) > spec["report_limit"]
        finally:
            os.close(fd)
    except OSError:
        pass
send(exit=code, report=report, report_truncated=truncated)
sys.exit(0)                                   # PID 1 exits; the kernel ends anything left in the namespace
'''

DEFAULT_RLIMITS = {"RLIMIT_AS": 3 * 1024 ** 3, "RLIMIT_FSIZE": 64 * 1024 ** 2, "RLIMIT_NOFILE": 1024, "RLIMIT_CORE": 0}
NPROC_WHEN_OWN_UID = 512
_PROBE: dict[str, Any] = {}


class Run(NamedTuple):
    code: int
    output: str
    profile: dict[str, Any] | None
    report: str | None


def _tools() -> dict[str, str] | None:
    search = os.pathsep.join([os.environ.get("PATH", ""), "/usr/sbin", "/sbin", "/usr/bin", "/bin"])
    found = {name: shutil.which(name, path=search) for name in ("unshare", "mount", "pivot_root", "setpriv")}
    if any(v is None for v in found.values()):
        return None
    return {k: os.path.realpath(v) for k, v in found.items()}


def _environment() -> dict[str, str]:
    env = {k: os.environ[k] for k in ("PATH", "LANG", "LC_ALL") if k in os.environ}
    env.update({"HOME": "/tmp", "TMPDIR": "/tmp", "PYTHONDONTWRITEBYTECODE": "1"})
    return env


def _binds(cwd: str, setpriv: str) -> list[str]:
    wanted = [p for p in SYSTEM_PATHS if os.path.isdir(p) and not os.path.islink(p)]
    wanted += [p for p in ETC_FILES if os.path.isfile(p)] + [p for p in ETC_DIRS if os.path.isdir(p)]
    wanted += [os.path.realpath(p) for p in (sys.prefix, sys.base_prefix, sys.exec_prefix,
                                             os.path.dirname(os.path.realpath(sys.executable)),
                                             os.path.dirname(setpriv), cwd)]
    out: list[str] = []
    for path in sorted(set(wanted), key=lambda p: (p.count("/"), p)):
        if path == "/" or not os.path.exists(path):
            continue
        if not any(path == b or path.startswith(b.rstrip("/") + "/") for b in out):
            out.append(path)
    return sorted(out)


def _in_namespace(pid_namespace: str) -> list[int]:
    found = []
    for entry in os.listdir("/proc"):
        if entry.isdigit():
            try:
                if os.readlink(f"/proc/{entry}/ns/pid") == pid_namespace:
                    found.append(int(entry))
            except OSError:
                continue
    return found


def _kill_survivors(pid_namespace: str | None, grace_seconds: float = 3.0) -> int:
    """After a timeout: give the kernel a moment to end the namespace (PID 1 was killed), then SIGKILL anything still
    in it and return how many there were. Zero is the expected answer."""
    if not pid_namespace:
        return 0
    deadline = time.monotonic() + grace_seconds
    while _in_namespace(pid_namespace) and time.monotonic() < deadline:
        time.sleep(0.05)
    left = _in_namespace(pid_namespace)
    for pid in left:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    return len(left)


def run_isolated(cmd: Sequence[str], *, cwd: str, timeout_seconds: int, tmp_mb: int = 256,
                 rlimits: dict[str, int] | None = None, report_path: str | None = None) -> Run:
    """Run ``cmd`` inside the boundary. ``profile`` is ``None`` when the boundary could not be set up (the command did
    not run). Exit code ``-1`` means the timeout killed it. ``report`` is the file at ``report_path`` (inside the
    boundary's private ``/tmp``) as the candidate's process left it, read by PID 1 after the candidate exited."""
    tools = _tools()
    if tools is None:
        return Run(SETUP_FAILED, "isolation unavailable: util-linux unshare, mount, pivot_root or setpriv is not "
                                 "installed", None, None)
    cwd = os.path.realpath(cwd)
    if cwd == "/":
        return Run(SETUP_FAILED, "isolation refused: the working directory may not be the host root", None, None)
    if report_path is not None and not (report_path.startswith("/tmp/") and ".." not in report_path):
        raise ValueError("report_path must be a path in the boundary's private /tmp")
    root_caller = os.geteuid() == 0
    uid = CANDIDATE_UID_WHEN_ROOT if root_caller else 0
    limits = dict(DEFAULT_RLIMITS, **(rlimits or {}))
    limits["RLIMIT_CPU"] = int(timeout_seconds) + 5
    if root_caller:
        limits.setdefault("RLIMIT_NPROC", NPROC_WHEN_OWN_UID)
    read_fd, write_fd = os.pipe()
    spec = {"cwd": cwd, "env": _environment(), "tmp_mb": int(tmp_mb), "rlimits": limits,
            "binds": _binds(cwd, tools["setpriv"]), "links": [p for p in SYSTEM_PATHS if os.path.islink(p)],
            "proc_readonly": list(PROC_READONLY), "proc_hidden": list(PROC_HIDDEN),
            "allowed_writable": list(ALLOWED_WRITABLE), "namespaces": list(NAMESPACES), "uid": uid,
            "host_uid": CANDIDATE_UID_WHEN_ROOT if root_caller else os.geteuid(), "setpriv": tools["setpriv"],
            "pivot_root": tools["pivot_root"], "mount": tools["mount"], "channel": write_fd, "report": report_path,
            "report_limit": REPORT_LIMIT}
    namespaces = ["--net", "--pid", "--fork", "--kill-child", "--mount", "--mount-proc", "--ipc", "--uts", "--cgroup"]
    if root_caller:
        prefix = [sys.executable, "-I", "-c", LAUNCHER, str(uid), tools["unshare"], *namespaces, "--"]
    else:
        prefix = [tools["unshare"], "--user", "--map-root-user", *namespaces, "--"]
    argv = [*prefix, sys.executable, "-I", "-c", BOOTSTRAP, json.dumps(spec), *cmd]
    messages: list[dict] = []

    def drain() -> None:
        with os.fdopen(read_fd, "rb") as fh:
            data = fh.read()
        for line in data.decode("utf-8", "replace").splitlines():
            try:
                messages.append(json.loads(line))
            except ValueError:
                pass
    reader = threading.Thread(target=drain, daemon=True)
    reader.start()
    timed_out = False
    try:
        proc = subprocess.Popen(argv, cwd=cwd, env=_environment(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, pass_fds=(write_fd,), start_new_session=True)
    finally:
        os.close(write_fd)
    try:
        stdout, stderr = proc.communicate(timeout=timeout_seconds)
    except subprocess.TimeoutExpired:
        timed_out = True
        proc.kill()
        stdout, stderr = proc.communicate()
    reader.join(timeout=10)
    profile = next((m["profile"] for m in messages if "profile" in m), None)
    finish = next((m for m in messages if "exit" in m), None)
    failure = next((m["setup_failed"] for m in messages if "setup_failed" in m), None)
    output = (stdout or "") + (stderr or "")
    if failure:
        output += f"\nisolation setup failed: {failure}"
    if timed_out:
        survivors = _kill_survivors(profile.get("pid_namespace") if profile else None)
        if profile is not None:
            profile = {**profile, "survivors_killed_after_timeout": survivors}
        return Run(-1, output + f"\ntimeout after {timeout_seconds}s", profile, None)
    if profile is None or failure:
        return Run(SETUP_FAILED, output, None, None)
    if finish is None or finish["exit"] is None:
        return Run(SETUP_FAILED, output + "\nthe boundary ended without the candidate's exit status", profile, None)
    if finish.get("report_truncated"):
        profile = {**profile, "report_truncated": True}
    return Run(int(finish["exit"]), output, profile, finish.get("report"))


def label(profile: dict[str, Any] | None) -> str:
    """What a profile shows was applied, and nothing more."""
    if not profile:
        return UNISOLATED_LABEL
    uid = (f"candidate as host uid {profile['host_uid_mapped']}" if profile.get("candidate_uid") != 0
           else f"candidate as namespace root mapped to host uid {profile['host_uid_mapped']}")
    limits = ", ".join(sorted(k.replace("RLIMIT_", "").lower() for k in profile.get("rlimits", {})))
    return ("namespace-isolated (util-linux): " + ", ".join(profile.get("namespaces", [])) + " namespaces; minimal "
            "read-only root (system directories, interpreter, working copy), private /tmp and /dev/shm, masked /proc; "
            f"capabilities dropped and no_new_privs; {uid}; per-process rlimits ({limits}); no aggregate memory "
            "bound; scrubbed environment, stdin /dev/null. Test outcomes are reported by the process that ran the "
            "candidate's code. Not the SR001 isolated verification facility, not a microVM, no seccomp filter")


def acceptable(profile: dict[str, Any] | None) -> bool:
    """A run may carry the namespace label only if the profile shows the minimal read-only root with nothing left
    writable beyond the private mounts."""
    return bool(profile and profile.get("root") == "minimal" and profile.get("root_readonly")
                and profile.get("writable_left") == [] and set(profile.get("namespaces", [])) == set(NAMESPACES))


def probe() -> dict[str, Any]:
    """Whether the boundary can be set up on this host, with the reason when it cannot. Cached per process."""
    if not _PROBE:
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        run = run_isolated([sys.executable, "-I", "-c", "pass"], cwd=repo, timeout_seconds=30)
        ok = run.code == 0 and acceptable(run.profile)
        reason = None
        if not ok:
            if run.profile is not None and run.profile.get("writable_left"):
                reason = f"mounts left writable: {run.profile['writable_left']}"
            else:
                reason = run.output.strip().splitlines()[-1] if run.output.strip() else f"exit {run.code}"
        _PROBE.update({"available": ok, "profile": run.profile, "reason": reason})
    return dict(_PROBE)
