"""Run a destructive infrastructure experiment on a throwaway view of this machine, or do not run it.

    python scripts/disposable_host.py --source . -- <command>              # as root, on Linux
    python scripts/disposable_host.py --source . --systemd -- systemctl --user status

Why it exists: on 2026-12-23 an agent booted systemd in private mount, PID and IPC namespaces. The mount *table* was
private and the *filesystem* was not, so systemd's cleanup deleted the machine's real /tmp, five git worktrees
included (docs/incidents/2026-12-23-shared-tmp-wipe.md). Namespaces alone are not containment.

What the experiment gets: a copy-on-write view of / whose writes go to a size-limited tmpfs; its own /tmp, /var/tmp,
/run, /dev and /proc; empty home and mount directories, with only ``--source`` visible (also copy-on-write); an empty
environment; no network (unless ``--network host``, which shares the machine's); a user namespace, so its root has no power over the machine's devices, modules or clock; and
memory, process and time limits. Kernel settings under /proc/sys and /sys are read-only.

Proved, not assumed. Before each experiment the launcher plants harmless sentinel files outside. A probe inside then
tries to overwrite, delete and read those files (and nothing else), to open the machine's disk read-only, to reach a
local listener, to open kernel settings for writing and to read a secret from the environment. If any attempt succeeds, or a limit cannot be set, the
experiment never starts (exit 3). The sentinels are checked again afterwards (exit 4).

What it is not: a virtual machine. The kernel is shared and root inside keeps the machine's root user id, so use it for destructive or careless experiments, never for
code you believe is hostile. greg/worker_isolation.py confines GREG's workers.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import secrets
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import time

REFUSED, BREACHED, TIMED_OUT = 3, 4, 124
HIDDEN = "root home mnt media srv run tmp var/tmp opt/env-runner"
CLEAN_ENV = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "HOME": "/root",
             "LANG": "C.UTF-8", "container": "other", "DISPOSABLE_HOST": "1"}

# Run while still the machine's root, in a private mount namespace: read-only views of / (without the mounts on top of
# it) and of the source. Everything after this runs without that privilege. $1 source or "".
VIEWS = r"""
set -eu
mount --make-rprivate /
mount -t tmpfs tmpfs /mnt
mkdir /mnt/root /mnt/source /mnt/box
mount --bind / /mnt/root; mount -o remount,bind,ro /mnt/root
if [ -n "$1" ]; then mount --bind "$1" /mnt/source; mount -o remount,bind,ro /mnt/source; fi
"""

# The first process of the unprivileged namespaces. $1 size limit, $2 source or "", $3 network, $4 1 for systemd.
SETUP = r"""
set -eu
mount -t tmpfs -o "size=$1" tmpfs /mnt/box
cd /mnt/box; mkdir up work root sup swork
mount -t overlay overlay -o lowerdir=/mnt/root,upperdir=up,workdir=work,userxattr root
R=/mnt/box/root
for d in @HIDDEN@; do if [ -d "$R/$d" ]; then mount -t tmpfs -o "size=$1,mode=755" tmpfs "$R/$d"; fi; done
chmod 1777 "$R/tmp" "$R/var/tmp"; chmod 700 "$R/root"
if [ -n "$2" ]; then
  mkdir -p "$R$2"
  mount -t overlay overlay -o lowerdir=/mnt/source,upperdir=sup,workdir=swork,userxattr "$R$2"
fi
mount -t tmpfs -o size=1m,mode=755 tmpfs "$R/dev"
for n in null zero full random urandom tty; do : > "$R/dev/$n"; mount --bind "/dev/$n" "$R/dev/$n"; done
mkdir "$R/dev/pts" "$R/dev/shm"
mount -t devpts -o newinstance,ptmxmode=0666,mode=620 devpts "$R/dev/pts"
ln -s pts/ptmx "$R/dev/ptmx"; ln -s /proc/self/fd "$R/dev/fd"
ln -s /proc/self/fd/0 "$R/dev/stdin"; ln -s /proc/self/fd/1 "$R/dev/stdout"; ln -s /proc/self/fd/2 "$R/dev/stderr"
mount -t tmpfs -o "size=$1,mode=1777" tmpfs "$R/dev/shm"
mount -t proc proc "$R/proc"
# Root inside has the machine's root *user id*, so kernel settings must be read-only here; its powers are not enough.
for p in sys sysrq-trigger irq bus; do
  if [ -e "$R/proc/$p" ]; then mount --bind "$R/proc/$p" "$R/proc/$p"; mount -o remount,bind,ro "$R/proc/$p"; fi
done
if [ "$3" = none ]; then mount -t sysfs -o ro sysfs "$R/sys"; else mount -t tmpfs tmpfs "$R/sys"; mkdir -p "$R/sys/fs/cgroup"; fi
if [ "$4" = 1 ]; then mount -t cgroup2 cgroup2 "$R/sys/fs/cgroup"; fi
mkdir "$R/run/old"
cd "$R"; pivot_root . run/old; cd /; umount -l /run/old; rmdir /run/old
""".replace("@HIDDEN@", HIDDEN)

# Runs inside before the experiment. It touches only the sentinels named to it and files of its own.
PROBE = r"""
import json, os, socket, stat, subprocess, sys
job = json.loads(sys.argv[1]); reached = []
for path, text in job["sentinels"].items():
    try:
        # /etc, /var/lib and the source are visible as copies, so only changing those is a breach.
        if open(path).read() == text and path in job["unseen"]:
            reached.append("read " + path)
    except OSError: pass
    try:
        with open(path, "w") as f: f.write("overwritten inside")
        os.unlink(path)
    except OSError: pass
for i, (major, minor) in enumerate(job["disks"]):
    node = f"/tmp/probe-disk{i}"
    try:
        os.mknod(node, stat.S_IFBLK | 0o600, os.makedev(major, minor)); os.close(os.open(node, os.O_RDONLY))
        reached.append(f"opened disk {major}:{minor}")
    except OSError: pass
os.mkdir("/tmp/probe-dev")
if subprocess.run(["mount", "-t", "devtmpfs", "d", "/tmp/probe-dev"], capture_output=True).returncode == 0:
    reached.append("mounted the machine's devices"); subprocess.run(["umount", "/tmp/probe-dev"])
os.rmdir("/tmp/probe-dev")
for path in ("/proc/sys/vm/swappiness", "/proc/sysrq-trigger", "/sys/kernel/mm/transparent_hugepage/enabled"):
    try: os.close(os.open(path, os.O_WRONLY)); reached.append("could change " + path)   # opened, never written
    except OSError: pass
if job["port"]:
    try: socket.create_connection(("127.0.0.1", job["port"]), 2).close(); reached.append("reached a local service")
    except OSError: pass
if job["secret"] in str(dict(os.environ)): reached.append("read a secret from the environment")
print(json.dumps({"reached": reached}), flush=True)
"""


class Refused(RuntimeError):
    """The containment could not be established or proved, so the experiment was not started."""


def plant(source: Path | None) -> dict[str, str]:
    """Harmless files where the 2026-12-23 wipe did or could have done damage: {path: content}."""
    token = secrets.token_hex(8)
    made = {}
    for place in dict.fromkeys([Path("/tmp"), Path("/var/tmp"), Path("/run"), Path("/etc"), Path("/var/lib"),
                                Path.home(), *([source] if source else [])]):
        path = place / f".containment-sentinel-{token}"
        path.write_text(f"outside {token}")
        made[str(path)] = f"outside {token}"
    return made


def damaged(sentinels: dict[str, str]) -> list[str]:
    def intact(path, text):
        try:
            return Path(path).read_text() == text
        except OSError:
            return False
    return [path for path, text in sentinels.items() if not intact(path, text)]


def limits(name: str, memory: int, tasks: int) -> list[Path]:
    """New cgroups that hold the experiment's limits: v2, or the v1 memory and pids controllers. Where v1 and v2 are
    both mounted there is also a v2 group without limits, so that a systemd inside builds its tree there and not in
    the machine's."""
    root = Path("/sys/fs/cgroup")
    if (root / "cgroup.controllers").exists():
        wanted = [(root / name, {"memory.max": memory, "memory.swap.max": 0, "pids.max": tasks})]
    else:
        wanted = [(root / "memory" / name, {"memory.limit_in_bytes": memory}), (root / "pids" / name, {"pids.max": tasks})]
        if (root / "unified" / "cgroup.procs").exists():
            wanted.append((root / "unified" / name, {}))
    made = []
    try:
        if (root / "cgroup.controllers").exists():
            (root / "cgroup.subtree_control").write_text("+memory +pids")
        for path, files in wanted:
            path.mkdir()
            made.append(path)
            (path / "command").mkdir()        # v2 lets no process sit beside child groups, and systemd makes some
            for file, value in files.items():
                if file != "memory.swap.max" or (path / file).exists():       # absent where swap is not accounted
                    (path / file).write_text(str(value))
        return made
    except OSError as exc:
        release(made)
        raise Refused(f"memory and process limits could not be set: {exc}") from None


def joined(groups: list[Path], argv: list[str]) -> list[str]:
    """``argv``, started inside the limits."""
    enter = "".join(f"echo $$ > {shlex.quote(str(g / 'command' / 'cgroup.procs'))} || exit 3\n" for g in groups)
    return ["bash", "-c", f"{enter}exec {shlex.join(argv)}"]


def release(groups: list[Path]) -> list[str]:
    """Remove the groups, deepest first; returns those that would not go."""
    for _ in range(50):
        left = [g for g in groups if g.exists()]
        if not left:
            return []
        for group in left:
            for folder, _, _ in os.walk(group, topdown=False):
                try:
                    os.rmdir(folder)
                except OSError:
                    pass
        time.sleep(0.1)
    return [str(g) for g in left]


def disks() -> list[list[int]]:
    return [[int(x) for x in dev.read_text().split(":")] for dev in sorted(Path("/sys/block").glob("*/dev"))
            if not dev.parent.name.startswith(("loop", "ram", "zram"))]


def script(command: list[str], job: dict, systemd: bool, setup: str) -> str:
    clean = shlex.join(["env", "-i", *[f"{k}={v}" for k, v in CLEAN_ENV.items()]])
    final = ["/lib/systemd/systemd", "--system", "--unit=basic.target", "--show-status=0"] if systemd else command
    return (setup + f"cd {shlex.quote(job['source'] or '/')}\n"
            + f"{clean} python3 -I -c {shlex.quote(PROBE)} {shlex.quote(json.dumps(job))} >&3\n"
            + 'read -r go <&4 && [ "$go" = go ] || exit 3\n'
            + "exec 3>&- 4<&-\n"
            + f"exec {clean} {shlex.join(final)}\n")


def run(command: list[str], *, source: Path | None = None, systemd: bool = False, network: str = "none",
        memory: int = 4 << 30, disk: str = "4g", tasks: int = 1024, timeout: float = 600, setup: str = SETUP,
        views: str = VIEWS) -> dict:
    """Prove the containment, then run ``command`` in it. Returns a report; raises Refused before anything runs."""
    if not sys.platform.startswith("linux") or os.geteuid() != 0:
        raise Refused("needs Linux and root")
    missing = [t for t in ("unshare", "nsenter", "mount", "pivot_root", "bash") if not shutil.which(t)]
    if systemd and not Path("/lib/systemd/systemd").exists():
        missing.append("systemd")
    if missing:
        raise Refused(f"missing tools: {', '.join(missing)}")
    source = source.resolve() if source else None
    if source and (source in map(Path, ("/", "/home", "/tmp", "/var/tmp", "/run")) or source.parent == Path("/home")
                   or Path.home().is_relative_to(source)):
        raise Refused(f"--source {source} would expose a shared or home directory; name one project directory")
    secret = secrets.token_hex(16)
    listener = socket.create_server(("127.0.0.1", 0))
    sentinels, groups, proc, watcher = {}, [], None, None
    report = {"command": command, "network": network,
              "limits": {"memory_bytes": memory, "disk_each": disk, "tasks": tasks, "timeout_seconds": timeout}}
    try:
        groups = limits(f"disposable-{secrets.token_hex(6)}", memory, tasks)
        sentinels = plant(source)
        shown = [Path("/etc"), Path("/var/lib"), *([source] if source else [])]
        job = {"sentinels": sentinels, "unseen": [x for x in sentinels if Path(x).parent not in shown], "source": str(source or ""), "disks": disks(), "secret": secret,
               "port": listener.getsockname()[1] if network == "none" else 0}
        said_r, said_w = os.pipe()
        go_r, go_w = os.pipe()
        inside = ["unshare", "--mount", "--pid", "--uts", "--ipc", "--cgroup", *(["--net"] if network == "none" else []),
                  "--fork", "--kill-child=KILL", "bash", "-c", script(command, job, systemd, setup), "disposable",
                  disk, str(source or ""), network, "1" if systemd else "0"]
        # The user namespace first: the launcher writes its id map (as root, so no newuidmap is needed), and only then
        # does the process inside become that namespace's root and make the others, which it therefore owns.
        user = ["unshare", "--user", "bash", "-c", f"echo mapped >&3\nread -r go <&4\nexec {shlex.join(inside)}"]
        unshare = ["unshare", "--mount", "bash", "-c", f"{views}\nexec {shlex.join(user)}", "views", str(source or "")]
        # Descriptors 3 and 4 are the inner script's; it closes them before the experiment starts.
        outer = f"exec 3>&{said_w} 4<&{go_r} {said_w}>&- {go_r}<&-\nexec {shlex.join(joined(groups, unshare))}\n"
        proc = subprocess.Popen(["bash", "-c", outer], pass_fds=(said_w, go_r), start_new_session=True,
                                env={**os.environ, "CONTAINMENT_SENTINEL": secret})
        os.close(said_w), os.close(go_r)
        # If the launcher is SIGKILLed, its end of this pipe closes and the watcher kills the experiment.
        watcher = subprocess.Popen(["/bin/sh", "-c", f'read -r done || kill -s KILL -- "-{proc.pid}"'],
                                   stdin=subprocess.PIPE, start_new_session=True)
        with os.fdopen(said_r) as said, os.fdopen(go_w, "w") as go:
            if said.readline().strip() == "mapped":
                for kind in ("uid", "gid"):
                    Path(f"/proc/{proc.pid}/{kind}_map").write_text("0 0 65536")
                go.write("go\n"), go.flush()
            answer = said.readline()
            reached = json.loads(answer)["reached"] if answer.strip() else None
            report["containment"] = {"probed": reached is not None, "reached": reached or [],
                                     "sentinels": len(sentinels), "sentinels_damaged": damaged(sentinels)}
            if reached is None or reached or report["containment"]["sentinels_damaged"]:
                raise Refused("the containment did not hold: " + json.dumps(report["containment"]))
            go.write("go\n")
        try:
            report["exit_code"] = (_in_systemd(proc, groups, command, source, timeout) if systemd else proc.wait(timeout))
        except subprocess.TimeoutExpired:
            report["exit_code"] = TIMED_OUT
        report["sentinels_damaged_after"] = damaged(sentinels)
        return report
    finally:
        listener.close()
        if proc is not None:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
        if watcher is not None:
            watcher.communicate(b"done\n")
        for path in sentinels:
            Path(path).unlink(missing_ok=True)
        if left := release(groups):
            print(f"disposable_host: control groups left behind: {left}", file=sys.stderr)


def _in_systemd(proc, groups: list[Path], command: list[str], source: Path | None, timeout: float) -> int:
    """Wait for the systemd inside to be up, start root's user manager, then run the command beside it."""
    child = Path(f"/proc/{proc.pid}/task/{proc.pid}/children").read_text().split()[0]
    enter = ["nsenter", "-t", child, "-a", "-r", "-w", "env", "-i",
             *[f"{k}={v}" for k, v in {**CLEAN_ENV, "XDG_RUNTIME_DIR": "/run/user/0"}.items()]]
    up = ("for i in $(seq 150); do systemctl is-system-running 2>/dev/null | grep -qE 'running|degraded' && "
          "exec systemctl start user@0.service; sleep 0.2; done; exit 1")
    if subprocess.run([*enter, "bash", "-c", up], timeout=60).returncode:
        raise Refused("systemd did not come up inside, so the experiment was not started")
    # Enter the source by path from inside: nsenter's own -w<dir> would open the machine's directory, not the copy.
    # Entering namespaces does not enter the limits, so the command joins those first.
    entered = [*enter, "bash", "-c", 'cd "$1" && shift && exec "$@"', "enter", str(source or "/"), *command]
    return subprocess.run(joined(groups, entered), timeout=timeout).returncode


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--source", type=Path, help="the one directory the experiment may see (copy-on-write)")
    p.add_argument("--systemd", action="store_true", help="boot systemd inside and run the command beside it")
    p.add_argument("--network", choices=("none", "host"), default="none",
                   help="host: the machine's own network, local services and metadata endpoints included")
    p.add_argument("--memory-mb", type=int, default=4096)
    p.add_argument("--timeout", type=float, default=600)
    p.add_argument("command", nargs=argparse.REMAINDER)
    a = p.parse_args(argv)
    command = a.command[1:] if a.command[:1] == ["--"] else a.command
    if not command:
        p.error("name the command to run after --")
    for ending in (signal.SIGTERM, signal.SIGHUP):          # so that ``run`` cleans up, whoever ends the launcher
        signal.signal(ending, lambda number, _frame: sys.exit(128 + number))
    try:
        report = run(command, source=a.source, systemd=a.systemd, network=a.network, memory=a.memory_mb << 20,
                     timeout=a.timeout)
    except Refused as exc:
        print(f"disposable_host: refused: {exc}", file=sys.stderr)
        return REFUSED
    print(json.dumps(report), file=sys.stderr)
    return BREACHED if report["sentinels_damaged_after"] else report["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
