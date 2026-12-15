"""Namespace isolation for running an untrusted capability's acceptance tests.

Capability qualification (``egregore.acquisition.AcquisitionLadder.qualify``) used to run a candidate's tests as a
plain subprocess inside this repository and said so ("not an isolation boundary"). The residual deficit was an
isolation boundary; the acquire-before-invent route is commodity Linux: util-linux ``unshare`` with user, network,
PID and mount namespaces, plus kernel resource limits. Nothing here is a new sandbox technology.

Inside the boundary:

* **No network.** A new network namespace holds only a loopback interface that is down.
* **A read-only machine.** The root filesystem and every other writable mount are bind-remounted read-only; the
  candidate gets private tmpfs mounts at ``/tmp`` and ``/dev/shm`` that vanish with it. The repository, other
  checkouts, the ledger and the home directory cannot be written.
* **Its own PID namespace** with ``/proc`` remounted, so it cannot see or signal host processes; ``--kill-child``
  ends the whole namespace if the supervising call dies or times out.
* **Resource limits**: CPU seconds, address space, file size, open files, no core dumps.
* **A scrubbed environment**: only locale, ``PATH``, a private ``HOME``/``TMPDIR`` and bytecode suppression.

What it is not: the SR001 independent isolated verification facility, a microVM, or a defence against kernel
exploits. Where user namespaces are unavailable (some hosts restrict them), :func:`probe` says so and the caller
either refuses or runs unisolated with that fact recorded; it is never silently downgraded. Every run returns a
profile of what was actually applied, which the qualification record carries.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from typing import Any, Sequence

ISOLATION_LABEL = ("namespace-isolated: user, network (no interfaces up), PID and mount namespaces; read-only root and "
                   "mounts, private tmpfs /tmp and /dev/shm; rlimits on CPU, address space, file size, open files; "
                   "scrubbed environment. Not the SR001 isolated verification facility, not a microVM")
UNISOLATED_LABEL = "subprocess with a timeout inside this repository; not an isolation boundary"
SETUP_FAILED = 97
PROFILE_MARK = "ISOLATION_PROFILE "

BOOTSTRAP = r'''
import json, os, resource, subprocess, sys
spec = json.loads(sys.argv[1])
cmd = sys.argv[2:]
def mount(*args):
    return subprocess.run(["mount", *args], capture_output=True).returncode == 0
profile = {"root_readonly": False, "remounted_readonly": [], "writable_left": [], "tmpfs": [], "rlimits": {}}
if not (mount("--rbind", "/", "/") and mount("-o", "remount,bind,ro", "/")):
    sys.stderr.write("isolation setup failed: root could not be made read-only\n"); sys.exit(97)
profile["root_readonly"] = True
for line in open("/proc/self/mountinfo"):
    parts = line.split()
    point, options = parts[4].replace("\\040", " "), parts[5].split(",")
    if point == "/" or point == "/proc" or point.startswith(("/proc/", "/sys", "/dev/pts")):
        continue
    if "rw" in options:
        if mount("-o", "remount,bind,ro", point):
            profile["remounted_readonly"].append(point)
        else:
            profile["writable_left"].append(point)
# Paths the run needs that live under a directory about to be replaced (an interpreter or working copy under /tmp)
# are held open, then bound back read-only into the private tmpfs.
held = {path: os.open(path, os.O_PATH) for path in spec["keep"] if os.path.exists(path)}
for point, size in (("/tmp", spec["tmp_mb"]), ("/dev/shm", 16)):
    if os.path.isdir(point):
        if not mount("-t", "tmpfs", "-o", "size=%dm,mode=1777" % size, "tmpfs", point):
            sys.stderr.write("isolation setup failed: private tmpfs at %s\n" % point); sys.exit(97)
        profile["tmpfs"].append(point)
profile["kept_readonly"] = []
for path, fd in held.items():
    os.makedirs(path, exist_ok=True)
    if not (mount("--no-canonicalize", "--rbind", "/proc/%d/fd/%d" % (os.getpid(), fd), path) and mount("-o", "remount,bind,ro", path)):
        sys.stderr.write("isolation setup failed: could not keep %s read-only\n" % path); sys.exit(97)
    profile["kept_readonly"].append(path)
profile["remounted_readonly"] = sorted(set(profile["remounted_readonly"]))
profile["writable_left"] = sorted(set(p for p in profile["writable_left"] if p not in profile["tmpfs"]))
for name, value in spec["rlimits"].items():
    limit = getattr(resource, name)
    resource.setrlimit(limit, (value, value))
    profile["rlimits"][name] = value
profile["pid"] = os.getpid()
sys.stderr.write("ISOLATION_PROFILE " + json.dumps(profile, sort_keys=True) + "\n")
sys.stderr.flush()
os.chdir(spec["cwd"])
os.execvpe(cmd[0], cmd, spec["env"])
'''

DEFAULT_RLIMITS = {"RLIMIT_AS": 3 * 1024 ** 3, "RLIMIT_FSIZE": 64 * 1024 ** 2, "RLIMIT_NOFILE": 1024, "RLIMIT_CORE": 0}
_PROBE: dict[str, Any] = {}


def _unshare() -> list[str] | None:
    path = shutil.which("unshare")
    if path is None:
        return None
    return [path, "--user", "--map-root-user", "--net", "--pid", "--fork", "--kill-child", "--mount", "--mount-proc", "--"]


def _environment() -> dict[str, str]:
    env = {k: os.environ[k] for k in ("PATH", "LANG", "LC_ALL") if k in os.environ}
    env.update({"HOME": "/tmp", "TMPDIR": "/tmp", "PYTHONDONTWRITEBYTECODE": "1"})
    return env


def run_isolated(cmd: Sequence[str], *, cwd: str, timeout_seconds: int, tmp_mb: int = 256,
                 rlimits: dict[str, int] | None = None) -> tuple[int, str, dict[str, Any] | None]:
    """Run ``cmd`` inside the boundary. Returns ``(exit_code, output, profile)``; ``profile`` is ``None`` when the
    boundary could not be set up (the command did not run). Exit code ``-1`` means the timeout killed it."""
    prefix = _unshare()
    if prefix is None:
        return SETUP_FAILED, "isolation unavailable: util-linux unshare is not installed", None
    limits = dict(DEFAULT_RLIMITS, **(rlimits or {}))
    limits["RLIMIT_CPU"] = int(timeout_seconds) + 5
    shadowed = ("/tmp/", "/dev/shm/")
    keep = sorted({os.path.realpath(p) for p in (sys.prefix, os.path.dirname(os.path.realpath(sys.executable)), cwd)
                   if os.path.realpath(p).startswith(shadowed)})
    spec = {"cwd": cwd, "env": _environment(), "tmp_mb": int(tmp_mb), "rlimits": limits, "keep": keep}
    argv = [*prefix, sys.executable, "-I", "-c", BOOTSTRAP, json.dumps(spec), *cmd]
    try:
        run = subprocess.run(argv, cwd=cwd, env=_environment(), capture_output=True, text=True, timeout=timeout_seconds)
        code, stdout, stderr = run.returncode, run.stdout, run.stderr
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err = exc.stderr.decode() if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        code, stdout, stderr = -1, out, err + f"\ntimeout after {timeout_seconds}s"
    profile, kept = None, []
    for line in stderr.splitlines():
        if line.startswith(PROFILE_MARK) and profile is None:
            profile = json.loads(line[len(PROFILE_MARK):])
        else:
            kept.append(line)
    return code, stdout + "\n".join(kept), profile


def probe() -> dict[str, Any]:
    """Whether the boundary can be set up on this host, with the reason when it cannot. Cached per process."""
    if not _PROBE:
        code, out, profile = run_isolated([sys.executable, "-I", "-c", "pass"], cwd=os.getcwd(), timeout_seconds=30)
        ok = code == 0 and profile is not None and profile["root_readonly"]
        _PROBE.update({"available": ok, "profile": profile,
                       "reason": None if ok else (out.strip().splitlines()[-1] if out.strip() else f"exit {code}")})
    return dict(_PROBE)
