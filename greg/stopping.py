"""STOP from its arrival to the confirmed end of everything it stops (acceptance gap K.G3).

An acknowledged STOP is not a stopped Body. The founder directive of 2026-12-15, section XV, wants STOP enforced in
under 60 seconds and measured. ``Body.run`` starts one ``StopWatch``, a thread that never holds the turn lock and
never writes the ledger. It does three things:

- **It hears a STOP the turn cannot read.** The turn reads the inbox, and a turn inside an adapter that polls nothing
  (an organ or a tool under ``subprocess.run``) reads it only when that adapter returns. A BODY_STOP file the turn has
  left waiting for TURN_SECONDS is verified here with the Body's own verifier over a read-only view of the retained
  history (``Body._authenticate_stop``). Nothing else is ever read here, and the turn still accepts and records the
  command itself before the Body says it stopped.
- **It ends what does not end itself.** From the STOP on it follows every process the Body started, with its
  descendants (a child that left its process group included). A process gets OWN_STOP_SECONDS to be ended by its own
  supervisor (``greg.workers.supervised_run`` needs a fraction of one), then SIGTERM, then SIGKILL. A dispatch whose
  process was ended here has an unknown outcome (``guard``): UNCERTAIN, reconciled by the existing rules, never done
  and never a fault of the capability. If the turn itself does not return, the Body's process exits at
  FORCED_EXIT_SECONDS; the restart settles the open dispatch as it does after a kill.
  A process can answer SIGTERM with a copy of itself that copies itself again and exits, so that no scan meets the
  same process twice. A Body that owns its process therefore kills every descendant it still has once the time to
  terminate is over, whether it was followed or not (``_sweep``), and confirms the end only after CLEAN_SCANS scans in
  a row found none and no new dead one either (``_scan``).
  A thread of the Body that still runs could also start its child again. From the moment ``finish`` or the forced exit
  begins, such a Body therefore refuses every new ``subprocess.Popen`` (``StopInterrupted``), and no scan is clean while
  a launch that began earlier has not returned. When ``finish`` ends, other threads may launch again; those the Body
  left running, and what they start, stay refused, also after ``close`` (``_close_launches``, ``_reopen_launches``).
- **It measures.** ``finish`` returns, per boundary, the seconds from the STOP's arrival until the processes were gone
  from the process table, and names whatever is not confirmed. The Body keeps that in ``body.stopped``; ``last_stop``
  is what ``greg status`` shows.

Limits, stated: processes are observed through Linux /proc; elsewhere no child's end is confirmed and the record says
so. For a Body that owns its process (``owns_process=True``), Linux ``PR_SET_CHILD_SUBREAPER`` keeps children that
fork and detach on SIGTERM visible as descendants/children of the Body, and STOP-killed orphan zombies are reaped
once confirmed gone. Unseen fast-parent reparented grandchildren (parent lifetime < IDLE_POLL) outside STOP cannot
be distinguished in Linux userspace from unwaited ``os.fork()`` children without risking exit-code theft, so they
are not blindly reaped. An embedded Body (``owns_process=False``) never mutates the host program's process-wide
subreaper flag, so a child that detaches to PID 1 on SIGTERM is outside what an embedded watch can adopt, and an
embedded watch never sweeps its host's children; ``ThreadPoolExecutor``s created inside ``guard()`` should be shut down
before ``guard()`` returns (otherwise their reused worker threads retain the earlier guard's label), and pre-existing
host pools are outside embedded ``owns_process=False`` attribution. A process that had already detached completely
before the STOP is handled by the OS envelope of a confined worker (or by ``greg.workers._keep`` on Linux supervised
workers). A sweep is a race against a process that does nothing but copy itself: one that is not won within
CONFIRM_SECONDS is reported as not confirmed. Only ``subprocess.Popen`` is refused: a Body thread that calls
``os.fork`` or ``os.posix_spawn`` itself can still start a process after the end was confirmed (greg's own code has no
such thread).

A Body that owns its process also reports its STOP as not confirmed, although nothing it started survives:

- when the process had a live child before the watch began (``sh -c 'helper & exec greg run'``): that child is named as
  older than this watch and is never ended;
- on Linux where the process could not become a child subreaper: a child that detached could not have been seen;
- when /proc could not be read, for example because no file descriptor is free. Then nothing can be signalled either
  (``pidfd_open`` needs one), so what runs may still run.
"""
from __future__ import annotations

import contextlib
import ctypes
import errno
import json
import os
from pathlib import Path
import signal
import stat
import subprocess
import sys
import threading
import time
import weakref

from greg.capabilities import CapabilityError

LIMIT_SECONDS = 60            # the directive's bound, recorded beside every measurement
TURN_SECONDS = 1.0            # a signed STOP the turn left unread this long is authenticated by the watch
OWN_STOP_SECONDS = 5.0        # what a running process gets to be stopped by its own supervisor
TERMINATE_SECONDS = 2.0       # between SIGTERM and SIGKILL
CONFIRM_SECONDS = 3.0         # after SIGKILL, before a process still in the table is reported as not confirmed
FORCED_EXIT_SECONDS = 45.0    # the Body's own process ends here when its turn does not return
IDLE_POLL, POLL = 0.2, 0.05
CLEAN_SCANS = 3               # scans in a row, POLL apart, that find no descendant left before an end is confirmed


class StopInterrupted(RuntimeError):
    """A STOP ended this dispatch's process: its outcome is unknown (the Gate asks for a reconciliation)."""


def process_table() -> dict[int, tuple] | None:
    """pid -> (parent, session, start time, name) of every live process; None where /proc cannot be read."""
    if not sys.platform.startswith("linux"):
        return None
    table = {}
    try:
        names = os.listdir("/proc")
    except OSError as exc:
        if exc.errno in (errno.EMFILE, errno.ENFILE):
            raise
        return None
    for name in names:
        if name.isdigit():
            try:
                head, tail = Path(f"/proc/{name}/stat").read_text(errors="replace").rsplit(")", 1)
            except (OSError, ValueError, IndexError) as exc:
                if getattr(exc, "errno", None) in (errno.EMFILE, errno.ENFILE):
                    raise                                  # it runs, and this process cannot open its entry
                continue                                   # it ended while the table was read
            fields = tail.split()
            try:
                # A zombie runs nothing, unless only its first thread has ended and others still run.
                if fields[0] not in ("Z", "X") or int(fields[17]) > 1:
                    table[int(name)] = (int(fields[1]), int(fields[3]), fields[19], head.split("(", 1)[1])
            except (ValueError, IndexError):
                continue
    return table


def _starters() -> dict[int, int]:
    """child pid -> the thread of this process that started it (Linux keeps that per thread)."""
    out = {}
    for task in Path("/proc/self/task").iterdir():
        try:
            out.update(dict.fromkeys(map(int, (task / "children").read_text().split()), int(task.name)))
        except (OSError, ValueError):
            continue
    return out


_SIGNAL_STATE = threading.local()


def _signal(pid: int, started: str, signum: int) -> bool:
    """Signal exactly this process: the pid is held open and its start time read again, so a reused pid is not hit."""
    _SIGNAL_STATE.fd_exhausted = False
    try:
        fd = os.pidfd_open(pid)
    except OSError as exc:
        _SIGNAL_STATE.fd_exhausted = _is_fd_exhausted(exc)
        return False
    try:
        if Path(f"/proc/{pid}/stat").read_text(errors="replace").rsplit(")", 1)[1].split()[19] == started:
            signal.pidfd_send_signal(fd, signum)
            return True
        return False
    except OSError as exc:
        _SIGNAL_STATE.fd_exhausted = _is_fd_exhausted(exc)
        return False
    except (ValueError, IndexError):
        return False
    finally:
        os.close(fd)


_PR_SET_CHILD_SUBREAPER = 36
_PR_GET_CHILD_SUBREAPER = 37
_PRUNE_THRESHOLD = 32
MAX_INBOX_BYTES = 1024 * 1024
_OWNED_THREAD_PREFIXES = ("greg-dispatch ", "greg-build ", "team-")
_TRANSIENT_ERRNOS = frozenset({
    errno.EMFILE, errno.ENFILE, errno.EINTR, errno.EAGAIN, errno.EWOULDBLOCK, errno.EIO, errno.ENOMEM, errno.EBUSY,
})

# Global lock ordering (always acquire in strictly ascending order; never reverse):
#   1. watch._lock
#   2. watch._labels_lock
#   3. watch._registry._lock
#   4. _REGISTRY_LOCK
# weakref.finalize callbacks never acquire watch._lock or watch._labels_lock.
_REGISTRY_LOCK = threading.RLock()
_OWNER_PID: int | None = None
_ACTIVE_WATCHES: weakref.WeakSet["StopWatch"] = weakref.WeakSet()
_PATCHED_POPEN_WRAPPERS: dict[type, list[tuple[object, object]]] = {}
_PATCHED_THREAD_WRAPPERS: dict[type, list[tuple[object, object]]] = {}
_IN_FLIGHT_POPENS = 0
_CLOSING: weakref.WeakSet["StopWatch"] = weakref.WeakSet()             # their Body is ending: nothing may launch
_LEFT_RUNNING: weakref.WeakSet[threading.Thread] = weakref.WeakSet()   # a stopped Body's threads: never launch again
_SUBREAPER_ORIG: int | None = None
_EMERGENCY_FD_COUNT = 6


def _is_fd_exhausted(exc: OSError) -> bool:
    return exc.errno in (errno.EMFILE, errno.ENFILE)


def _open_emergency_fds(count: int = _EMERGENCY_FD_COUNT) -> list[int]:
    """Reserve a few low-numbered descriptors so STOP can still read inbox/proc and pidfd_open under EMFILE."""
    fds: list[int] = []
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0)
    for _ in range(count):
        try:
            fds.append(os.open(os.devnull, flags))
        except OSError:
            break
    return fds


def _close_emergency_fds(holder: list[int]) -> None:
    while holder:
        fd = holder.pop()
        try:
            os.close(fd)
        except OSError:
            pass


def _process_stat_strict(pid: int) -> tuple[str, int, int, str] | None:
    """(state, ppid, num_threads, start_time) from /proc/<pid>/stat.

    Returns None only when the process is definitively gone (ENOENT/ESRCH).
    Re-raises any other OSError (e.g. EMFILE/ENFILE) and ValueError/IndexError so callers never mistake
    an unreadable entry for an exited process.
    """
    try:
        tail = Path(f"/proc/{pid}/stat").read_text(errors="replace").rsplit(")", 1)[1]
    except OSError as exc:
        if exc.errno in (errno.ENOENT, errno.ESRCH):
            return None
        raise
    fields = tail.split()
    return fields[0], int(fields[1]), int(fields[17]), fields[19]


def _process_stat(pid: int) -> tuple[str, int, int, str] | None:
    """(state, ppid, num_threads, start_time) from /proc/<pid>/stat, or None if unavailable or exited."""
    try:
        return _process_stat_strict(pid)
    except (OSError, ValueError, IndexError):
        return None


def _status_path(stop_file: Path) -> Path:
    return stop_file.with_name(stop_file.name + ".status")


def _open_status_fd(stop_file: Path) -> int | None:
    if not stop_file.parent.is_dir():
        return None
    target = _status_path(stop_file)
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_RDWR | nofollow, 0o600)
    except FileExistsError:
        try:
            return os.open(target, os.O_RDWR | nofollow)
        except OSError:
            return None
    except OSError:
        return None
    # Newly created placeholder: record explicit idle state so a 0-byte file always means truncation/damage.
    try:
        os.write(fd, b'{"state": "idle"}')
    except OSError:
        pass
    return fd


def _close_status_holder(holder: list[int | None]) -> None:
    fd = holder[0]
    if fd is not None:
        holder[0] = None
        try:
            os.close(fd)
        except OSError:
            pass


def _write_status_fd(holder: list[int | None], payload: dict) -> bool:
    """Overwrite the pre-opened STOP.status fd without allocating any new file descriptor (works under EMFILE)."""
    fd = holder[0]
    if fd is None:
        return False
    raw = json.dumps(payload).encode("utf-8")
    try:
        os.lseek(fd, 0, os.SEEK_SET)
        os.ftruncate(fd, 0)
        view = memoryview(raw)
        written = 0
        while written < len(view):
            n = os.write(fd, view[written:])
            if n <= 0:
                return False
            written += n
        return True
    except OSError:
        return False


def atomic_write_json(target: Path, payload: dict) -> None:
    """Atomically write JSON via a unique O_CREAT|O_EXCL|O_NOFOLLOW temp file beside ``target``."""
    raw = json.dumps(payload).encode("utf-8")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    for _ in range(8):
        tmp = target.with_name(f".{target.name}.{os.getpid()}.{os.urandom(6).hex()}.tmp")
        try:
            fd = os.open(tmp, flags, 0o600)
        except FileExistsError:
            continue
        break
    else:
        raise OSError(errno.EEXIST, f"could not create unique temp file beside {target}")
    try:
        view = memoryview(raw)
        written = 0
        while written < len(view):
            n = os.write(fd, view[written:])
            if n <= 0:
                raise OSError(errno.EIO, "short write")
            written += n
    except BaseException:
        os.close(fd)
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    os.close(fd)
    os.replace(tmp, target)


def _read_regular_text(path: Path, max_bytes: int = MAX_INBOX_BYTES) -> tuple[str, str | None, os.stat_result | None]:
    """Read UTF-8 text from a bounded regular non-symlink file.

    Returns ``("missing", None, None)``, ``("damaged", None, None)``, ``("empty", None, stat_result)``,
    or ``("ok", text, stat_result)``.
    """
    flags = os.O_RDONLY
    if hasattr(os, "O_NONBLOCK"):
        flags |= os.O_NONBLOCK
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        if exc.errno in (errno.ENOENT, errno.ENOTDIR):
            return "missing", None, None
        return "damaged", None, None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > max_bytes:
            return "damaged", None, None
        if info.st_size == 0:
            return "empty", None, info
        chunks = []
        total = 0
        while True:
            chunk = os.read(fd, min(65536, max_bytes - total + 1))
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                return "damaged", None, None
            chunks.append(chunk)
        return "ok", b"".join(chunks).decode("utf-8"), info
    except (OSError, UnicodeDecodeError):
        return "damaged", None, None
    finally:
        os.close(fd)


def merge_stop_file_enforcement(stop_file: Path, enforced: dict, *, preserve_signed: bool = True,
                                create: bool = False, default_reason: str | None = None) -> None:
    """Attach ``enforcement`` to ``stop_file`` without following symlinks or overwriting a founder's reason."""
    try:
        state, raw, _info = _read_regular_text(stop_file)
        if state == "missing":
            if not create:
                return
            kept: dict = {"reason": default_reason if default_reason is not None else enforced.get("cause")}
        elif state == "damaged":
            try:
                lst = stop_file.lstat()
            except OSError:
                return
            if not stat.S_ISREG(lst.st_mode):
                return
            kept = {"reason": default_reason if default_reason is not None else enforced.get("cause")}
        else:
            raw = raw or ""
            try:
                parsed = json.loads(raw)
            except ValueError:
                parsed = None
            if isinstance(parsed, dict):
                if preserve_signed and "command_digest" in parsed:
                    return
                kept = dict(parsed)
                if not kept.get("reason"):
                    kept["reason"] = default_reason if default_reason is not None else enforced.get("cause")
            elif raw.strip():
                kept = {"reason": raw.strip()}
            else:
                kept = {"reason": default_reason if default_reason is not None else enforced.get("cause")}
        atomic_write_json(stop_file, {**kept, "enforcement": enforced})
    except OSError:
        pass


def write_stop_status(stop_file: Path, payload: dict) -> bool:
    """Atomically write STOP.status beside ``stop_file``; never creates ``stop_file`` itself."""
    target = _status_path(stop_file)
    try:
        atomic_write_json(target, payload)
        return True
    except OSError:
        return False


def _open_regular_inbox_file_status(path: Path) -> tuple[int | None, os.stat_result | None, bool]:
    """Open an inbox entry without following symlinks or blocking on FIFOs.

    Returns ``(fd, stat_result, False)`` on success, ``(None, None, False)`` when the entry is
    definitively invalid (symlink, non-regular, oversized), and ``(None, None, True)`` on a transient
    OSError such as EMFILE/ENFILE/EINTR/ENOENT.
    """
    flags = os.O_RDONLY
    if hasattr(os, "O_NONBLOCK"):
        flags |= os.O_NONBLOCK
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        transient = exc.errno in _TRANSIENT_ERRNOS or exc.errno == errno.ENOENT
        return None, None, transient
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_INBOX_BYTES:
            os.close(fd)
            return None, None, False
    except OSError as exc:
        os.close(fd)
        return None, None, exc.errno in _TRANSIENT_ERRNOS
    return fd, info, False


def _open_regular_inbox_file(path: Path) -> tuple[int, os.stat_result] | None:
    """Open an inbox entry without following symlinks or blocking on FIFOs, requiring a bounded regular file."""
    fd, info, _transient = _open_regular_inbox_file_status(path)
    if fd is None or info is None:
        return None
    return fd, info


def read_inbox_text_status(path: Path, max_bytes: int = MAX_INBOX_BYTES) -> tuple[str | None, bool]:
    """Read UTF-8 text from a regular, non-symlink inbox file up to ``max_bytes`` without blocking.

    Returns ``(text, False)`` on success, ``(None, False)`` when definitively invalid/oversized/undecodable,
    and ``(None, True)`` on a transient OSError (e.g. EMFILE/ENFILE/EINTR) so callers retry instead of refusing.
    """
    fd, info, transient = _open_regular_inbox_file_status(path)
    if fd is None or info is None:
        return None, transient
    try:
        if info.st_size > max_bytes:
            return None, False
        chunks = []
        total = 0
        while True:
            chunk = os.read(fd, min(65536, max_bytes + 1 - total))
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                return None, False
            chunks.append(chunk)
        return b"".join(chunks).decode("utf-8"), False
    except OSError as exc:
        return None, exc.errno in _TRANSIENT_ERRNOS
    except UnicodeDecodeError:
        return None, False
    finally:
        os.close(fd)


def read_inbox_text(path: Path, max_bytes: int = MAX_INBOX_BYTES) -> str | None:
    """Read UTF-8 text from a regular, non-symlink inbox file up to ``max_bytes`` without blocking."""
    text, _transient = read_inbox_text_status(path, max_bytes=max_bytes)
    return text


def _set_child_subreaper(enabled: int) -> int | None:
    """Set Linux PR_SET_CHILD_SUBREAPER and return its previous value, or None if unsupported/failed."""
    if not sys.platform.startswith("linux"):
        return None
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        previous = ctypes.c_int(0)
        if libc.prctl(_PR_GET_CHILD_SUBREAPER, ctypes.byref(previous), 0, 0, 0) != 0:
            return None
        if libc.prctl(_PR_SET_CHILD_SUBREAPER, enabled, 0, 0, 0) != 0:
            return None
        return previous.value
    except OSError:
        return None


def _is_dead(st: tuple[str, int, int, str]) -> bool:
    return st[0] in ("Z", "X") and st[2] <= 1          # a zombie leader whose other threads run is alive


def _adopted() -> list[int]:
    """This process's children on its first thread, newest first: where Linux puts every orphan a subreaper adopts."""
    try:
        with open(f"/proc/self/task/{os.getpid()}/children", "rb") as handle:
            return [int(pid) for pid in reversed(handle.read().split())]
    except (OSError, ValueError):
        return []


class _OwnedProcess:
    __slots__ = ("pid", "start_time", "thread_id", "label", "proc_ref", "weakrefable")

    def __init__(self, pid: int, start_time: str, thread_id: int, label: dict, proc_ref, weakrefable: bool):
        self.pid = pid
        self.start_time = start_time
        self.thread_id = thread_id
        self.label = label
        self.proc_ref = proc_ref
        self.weakrefable = weakrefable


class OwnedProcessRegistry:
    """Launch-time ownership records for direct subprocesses started by a StopWatch's Body."""

    def __init__(self, *, track_abandoned: bool = False) -> None:
        self._lock = threading.RLock()
        self._entries: dict[tuple[int, str], _OwnedProcess] = {}
        self._abandoned: set[tuple[int, str]] = set()
        self._unobserved: dict[int, tuple[int, dict, object, bool]] = {}
        self._track_abandoned = track_abandoned
        self._next_prune = _PRUNE_THRESHOLD
        self._closed = False

    def register(self, pid: int, start_time: str, thread_id: int, label: dict,
                 *, proc=None) -> _OwnedProcess | None:
        key = (pid, start_time)
        with self._lock:
            if self._closed:
                return None
            existing = self._entries.get(key)
            if existing is not None:
                return existing
            if proc is None:
                proc_ref, weakrefable = None, False
            else:
                try:
                    proc_ref, weakrefable = weakref.ref(proc), True
                except TypeError:
                    proc_ref, weakrefable = None, False
            entry = _OwnedProcess(
                pid=pid, start_time=start_time, thread_id=thread_id, label=label,
                proc_ref=proc_ref, weakrefable=weakrefable,
            )
            self._entries[key] = entry
            if len(self._entries) >= self._next_prune:
                self._prune_unlocked(keep_unwaited=True)
            return entry

    def register_unobserved(self, pid: int, thread_id: int, label: dict, *, proc=None) -> None:
        """Record a launched child whose start_time could not be read (e.g. EMFILE) so STOP cannot confirm blindly."""
        with self._lock:
            if self._closed:
                return
            if proc is None:
                proc_ref, weakrefable = None, False
            else:
                try:
                    proc_ref, weakrefable = weakref.ref(proc), True
                except TypeError:
                    proc_ref, weakrefable = None, False
            self._unobserved[pid] = (thread_id, label, proc_ref, weakrefable)

    def has_unobserved(self) -> bool:
        with self._lock:
            return bool(self._unobserved)

    def get(self, child: tuple[int, str]) -> _OwnedProcess | None:
        with self._lock:
            return self._entries.get(child)

    def has_pid(self, child: tuple[int, str]) -> bool:
        with self._lock:
            return child in self._entries

    def pids(self) -> set[int]:
        with self._lock:
            return {pid for pid, _ in self._entries}

    def reap_state(self, child: tuple[int, str]) -> str:
        """Return 'abandoned' for GC'd weakrefable Popen zombies, 'active' for tracked entries, or 'absent'."""
        with self._lock:
            if child in self._abandoned:
                return "abandoned"
            entry = self._entries.get(child)
            if entry is None:
                return "absent"
            if entry.weakrefable and entry.proc_ref() is None:
                return "abandoned"
            return "active"

    def abandoned_snapshot(self) -> set[tuple[int, str]]:
        with self._lock:
            return set(self._abandoned)

    def discard_abandoned(self, child: tuple[int, str]) -> None:
        with self._lock:
            self._abandoned.discard(child)

    def prune(self, *, keep_unwaited: bool = True) -> None:
        with self._lock:
            self._prune_unlocked(keep_unwaited=keep_unwaited)

    def _prune_unlocked(self, *, keep_unwaited: bool) -> None:
        if not sys.platform.startswith("linux"):
            return
        dead: list[tuple[int, str]] = []
        for key, entry in self._entries.items():
            pid, start_time = key
            try:
                st = _process_stat_strict(pid)
            except (OSError, ValueError, IndexError):
                continue    # unreadable (e.g. EMFILE/ENFILE): never drop a child not confirmed gone
            completely_gone = st is None or st[3] != start_time
            live = not completely_gone and not (st[0] in ("Z", "X") and st[2] <= 1)
            if completely_gone:
                dead.append(key)
            elif not live and not keep_unwaited:
                dead.append(key)
            elif not live and keep_unwaited and entry.weakrefable:
                proc = entry.proc_ref()
                if proc is None:
                    if self._track_abandoned:
                        self._abandoned.add(key)
                    dead.append(key)
                elif proc.returncode is not None:
                    dead.append(key)
        for key in dead:
            self._entries.pop(key, None)
        if self._abandoned:
            gone_abandoned = []
            for key in self._abandoned:
                try:
                    st = _process_stat_strict(key[0])
                except (OSError, ValueError, IndexError):
                    continue
                if st is None or st[3] != key[1]:
                    gone_abandoned.append(key)
            for key in gone_abandoned:
                self._abandoned.discard(key)
        if self._unobserved:
            done_unobserved = []
            for pid, (_, _, proc_ref, weakrefable) in self._unobserved.items():
                if weakrefable:
                    proc = proc_ref()
                    if proc is not None and proc.returncode is not None:
                        done_unobserved.append(pid)
            for pid in done_unobserved:
                self._unobserved.pop(pid, None)
        self._next_prune = max(_PRUNE_THRESHOLD, len(self._entries) * 2)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._entries.clear()
            self._abandoned.clear()
            self._unobserved.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)


def _record_launch(pid: int, proc) -> None:
    with _REGISTRY_LOCK:
        watches = list(_ACTIVE_WATCHES)
    if not watches:
        return
    tid = threading.get_native_id()
    # Read _process_stat_strict rather than skipping zombies so fast children are still registered before wait(),
    # while unreadable /proc (e.g. EMFILE/ENFILE) records an unobserved launch instead of dropping the child.
    try:
        info = _process_stat_strict(pid)
    except (OSError, ValueError, IndexError):
        for watch in watches:
            if watch._detached:
                continue
            if watch.owns_process or tid in watch._own_threads():
                try:
                    watch._registry.register_unobserved(pid, tid, watch._label(tid), proc=proc)
                except Exception:
                    with watch._lock:
                        watch.observed = False
        return
    if info is None:
        return
    start_time = info[3]
    for watch in watches:
        if watch._detached:
            continue
        if watch.owns_process or tid in watch._own_threads():
            try:
                # Preserve the exact label dict reference from guard() so ended_by_stop propagates back.
                watch._registry.register(pid, start_time, tid, watch._label(tid), proc=proc)
            except Exception:
                with watch._lock:
                    watch._unattributed.add((pid, start_time))


def _close_launches(watch: "StopWatch") -> None:
    """From here on no thread launches anything. The STOP path itself launches nothing."""
    main = threading.main_thread()
    me = threading.current_thread()
    # Snapshot threads alive during finish() under watch._lock before adding to _CLOSING (lock order: 1 -> 4).
    with watch._lock:
        for thread in threading.enumerate():
            if thread is main or thread is me or thread is watch._thread:
                continue
            if thread.native_id is not None and thread.native_id == watch._loop_thread:
                continue
            watch._sleeping_at_stop.add(thread)
        with _REGISTRY_LOCK:
            _CLOSING.add(watch)


def _reopen_launches(watch: "StopWatch") -> None:
    """This Body has ended: the program may launch again, but not the threads the Body left running."""
    main = threading.main_thread()
    me = threading.current_thread()
    # Strict ascending lock order: watch._lock (1) -> watch._labels_lock (2) -> _REGISTRY_LOCK (4).
    with watch._lock:
        sleeping = set(watch._sleeping_at_stop)
        with watch._labels_lock:
            left = watch._left_threads_unlocked()
            left.extend(t for t in sleeping if t is not main and t is not me and t is not watch._thread
                        and not (t.native_id is not None and t.native_id == watch._loop_thread))
            with _REGISTRY_LOCK:
                _LEFT_RUNNING.update(left)
                _CLOSING.discard(watch)


def _launch_refused() -> bool:
    """Whether a STOP refuses the calling thread's launch (caller holds _REGISTRY_LOCK)."""
    me = threading.current_thread()
    if _CLOSING and me is not threading.main_thread():
        _LEFT_RUNNING.add(me)                 # it tried while the Body ended: it is one of the Body's
    return bool(_CLOSING) or me in _LEFT_RUNNING


def _make_tracked_popen_init(orig):
    def _tracked_popen_init(self, *args, **kwargs):
        global _IN_FLIGHT_POPENS
        # In a forked child (including CPython's fork_exec preexec_fn calling find_library -> Popen),
        # parent locks may be held by vanished threads: never touch parent locks or registries.
        if _OWNER_PID is not None and os.getpid() != _OWNER_PID:
            return orig(self, *args, **kwargs)
        with _REGISTRY_LOCK:                  # one step: a launch is refused, or every later scan waits for it
            refused = _launch_refused()
            if not refused:
                _IN_FLIGHT_POPENS += 1
            watches = list(_ACTIVE_WATCHES)
        if refused:
            for watch in watches:             # what the adapter reports now was cut off, as in guard()
                watch._mark_cut_off(threading.get_native_id())
            raise StopInterrupted("founder STOP: this body is ending and starts no new process")
        try:
            orig(self, *args, **kwargs)
            pid = getattr(self, "pid", None)
            if isinstance(pid, int) and pid > 0:
                for watch in watches:
                    if not watch._detached and watch.owns_process:
                        watch._launched_any = True
                try:
                    _record_launch(pid, self)
                except Exception:
                    # Never lose the caller's Popen handle after the child has already spawned.
                    try:
                        info = _process_stat_strict(pid)
                    except Exception:
                        info = None
                    ident = (pid, info[3]) if info is not None else None
                    with _REGISTRY_LOCK:
                        watches = list(_ACTIVE_WATCHES)
                    for watch in watches:
                        if not watch._detached:
                            with watch._lock:
                                if ident is not None:
                                    watch._unattributed.add(ident)
                                else:
                                    watch.observed = False
        finally:
            with _REGISTRY_LOCK:
                _IN_FLIGHT_POPENS = max(0, _IN_FLIGHT_POPENS - 1)
    return _tracked_popen_init


def _make_tracked_thread_start(orig):
    def _tracked_thread_start(self, *args, **kwargs):
        if _OWNER_PID is not None and os.getpid() != _OWNER_PID:
            return orig(self, *args, **kwargs)
        # Preserve Thread.start()'s exact RuntimeError before reading self.name.
        if not getattr(self, "_initialized", False):
            return orig(self, *args, **kwargs)
        with _REGISTRY_LOCK:
            watches = list(_ACTIVE_WATCHES)
            closing_owned = any(w.owns_process for w in _CLOSING)
        added: list[tuple[StopWatch, bool, dict | None, bool]] = []
        tracked_only: list[StopWatch] = []
        if watches:
            name = self.name
            is_build_or_dispatch = name.startswith(("greg-build ", "greg-dispatch "))
            is_team = name.startswith("team-")
            creator = threading.current_thread()
            creator_tid = threading.get_native_id()
            for watch in watches:
                if watch._detached:
                    continue
                inherited = watch._inherited_thread_label(creator, creator_tid)
                if is_build_or_dispatch or is_team or inherited is not None:
                    with watch._labels_lock:
                        watch._tracked_threads.add(self)
                    tracked_only.append(watch)
                if is_build_or_dispatch or inherited is None:
                    continue
                label, from_guard = inherited
                if is_team and not from_guard:
                    continue
                was_new, prev_label, prev_from_guard = watch._record_spawned_thread(
                    self, label, from_guard=from_guard
                )
                if was_new:
                    added.append((watch, was_new, prev_label, prev_from_guard))
        with _REGISTRY_LOCK:                  # after it was recorded: a stop ending now sees one or the other
            if threading.current_thread() in _LEFT_RUNNING or (closing_owned and self is not threading.main_thread()):
                _LEFT_RUNNING.add(self)
        try:
            return orig(self, *args, **kwargs)
        except BaseException:
            for watch, was_new, prev_label, prev_from_guard in added:
                watch._rollback_spawned_thread(self, was_new, prev_label, prev_from_guard)
            for watch in tracked_only:
                with watch._labels_lock:
                    watch._tracked_threads.discard(self)
            raise
    return _tracked_thread_start


def _install_class_wrapper(registry: dict[type, list[tuple[object, object]]],
                           cls: type, attr: str, factory) -> None:
    entries = registry.get(cls, ())
    cur = getattr(cls, attr)
    for orig, wrapper in entries:
        if cur is wrapper:
            return
        if cur is orig:
            setattr(cls, attr, wrapper)
            return
    if any(cur is wrapper for class_entries in registry.values() for _, wrapper in class_entries):
        return
    wrapper = factory(cur)
    setattr(cls, attr, wrapper)
    registry.setdefault(cls, []).append((cur, wrapper))


def _restore_class_wrappers(registry: dict[type, list[tuple[object, object]]], attr: str) -> None:
    for cls, entries in list(registry.items()):
        for idx in range(len(entries) - 1, -1, -1):
            orig, wrapper = entries[idx]
            if cls.__dict__.get(attr) is wrapper:
                setattr(cls, attr, orig)
                entries.pop(idx)
        if not entries:
            registry.pop(cls, None)


def _attach_watch(watch: "StopWatch") -> None:
    global _SUBREAPER_ORIG, _OWNER_PID, _REGISTRY_LOCK, _IN_FLIGHT_POPENS
    me_pid = os.getpid()
    if _OWNER_PID is not None and _OWNER_PID != me_pid:
        _REGISTRY_LOCK = threading.RLock()
        _ACTIVE_WATCHES.clear()
        _CLOSING.clear()
        _LEFT_RUNNING.clear()
        _IN_FLIGHT_POPENS = 0
        _SUBREAPER_ORIG = None
    _OWNER_PID = me_pid
    with _REGISTRY_LOCK:
        _ACTIVE_WATCHES.add(watch)
        _install_class_wrapper(_PATCHED_POPEN_WRAPPERS, subprocess.Popen, "__init__", _make_tracked_popen_init)
        _install_class_wrapper(_PATCHED_THREAD_WRAPPERS, threading.Thread, "start", _make_tracked_thread_start)
        if watch.owns_process and sys.platform.startswith("linux"):
            prev = _set_child_subreaper(1)
            if prev is not None:
                if _SUBREAPER_ORIG is None:
                    _SUBREAPER_ORIG = prev
                watch._subreaper_active = True


def _maybe_restore_globals() -> None:
    global _SUBREAPER_ORIG
    with _REGISTRY_LOCK:
        # Materialize WeakSet: weakref.finalize runs before WeakSet removes a GC'd watch (LIFO).
        active = list(_ACTIVE_WATCHES)
        if not active and not any(t.is_alive() for t in list(_LEFT_RUNNING)):     # else the wrappers still refuse them
            _restore_class_wrappers(_PATCHED_POPEN_WRAPPERS, "__init__")
            _restore_class_wrappers(_PATCHED_THREAD_WRAPPERS, "start")
        if not any(w.owns_process and w._subreaper_active for w in active):
            if _SUBREAPER_ORIG == 0:
                _set_child_subreaper(0)
            _SUBREAPER_ORIG = None


def _cleanup_watch_resources(registry: OwnedProcessRegistry, status_holder: list[int | None],
                             emergency_holder: list[int]) -> None:
    # Never acquire watch._lock or watch._labels_lock inside a weakref.finalize callback.
    registry.close()
    _close_status_holder(status_holder)
    _close_emergency_fds(emergency_holder)
    _maybe_restore_globals()


def _detach_watch(watch: "StopWatch") -> None:
    with _REGISTRY_LOCK:
        if watch._detached:
            return
        watch._detached = True
        watch._subreaper_active = False
        _ACTIVE_WATCHES.discard(watch)
        _CLOSING.discard(watch)
    watch._registry.close()
    _close_status_holder(watch._status_holder)
    with watch._emergency_lock:
        _close_emergency_fds(watch._emergency_fds)
    _maybe_restore_globals()


class StopWatch:
    """One Body main loop's watch; see the module docstring."""

    def __init__(self, body):
        self.body = body
        # `greg run` owns its process. A Body run inside another program ends only what its own threads started, and
        # never that program.
        self.owns_process = body.owns_process
        self._loop_thread = threading.get_native_id()
        self.started = time.monotonic()
        self.arrived = None                   # monotonic time the STOP reached the Body; None until there is one
        self.accepted = self.loop_end = self.cause = None
        self.authenticated = False            # by the watch; the turn has yet to accept and record the command
        self.finished = False
        self.observed = True
        self._detached = False
        self._subreaper_active = False
        self._registry = OwnedProcessRegistry(track_abandoned=self.owns_process)
        self._unattributed: set[tuple[int, str]] = set()
        self._seen_descendants: set[tuple[int, str]] = set()
        self._signalled_orphans: set[tuple[int, str]] = set()
        self._unowned_adopted: set[tuple[int, str]] = set()
        self._unowned_adopted_live: set[tuple[int, str]] = set()
        self._signalled_any = False
        self._launched_any = False
        self._labels_lock = threading.RLock()
        self._labels: dict[int, dict] = {}    # thread -> the dispatch whose adapter it runs
        self._owned_spawned_threads: weakref.WeakSet[threading.Thread] = weakref.WeakSet()
        self._tracked_threads: weakref.WeakSet[threading.Thread] = weakref.WeakSet()
        self._sleeping_at_stop: weakref.WeakSet[threading.Thread] = weakref.WeakSet()
        self._spawned_labels: weakref.WeakKeyDictionary[threading.Thread, dict] = weakref.WeakKeyDictionary()
        self._guard_spawned_threads: weakref.WeakSet[threading.Thread] = weakref.WeakSet()
        self._rows: dict[tuple, dict] = {}    # (pid, start time) of a child the Body started -> its row
        self._refused: set = set()
        self._waiting: dict = {}
        self._lock = threading.RLock()
        self._closed = threading.Event()
        self._finishing = False
        self._left: set[tuple[int, str]] = set()       # descendants the last scan found alive
        self._dead: set[tuple[int, str]] = set()       # children the last scan found dead and not yet reaped
        self._foreign: set[tuple[int, str]] = set()    # alive, and older than this watch: named, never ended
        self._own_children: set[int] | None = None     # what no sweep may reap; None unless finish is on thread one
        self._clean_scans = 0
        self._unread = False                           # /proc could not be read at the last look
        stop_file = getattr(getattr(body, "layout", None), "stop_file", None)
        self._status_holder: list[int | None] = [_open_status_fd(stop_file) if isinstance(stop_file, Path) else None]
        self._emergency_lock = threading.Lock()
        self._emergency_depth = 0
        self._emergency_fds: list[int] = _open_emergency_fds()
        table = process_table() or {}
        self._before = {(pid, p[2]) for pid, p in table.items() if p[0] == os.getpid()}
        self._thread = threading.Thread(target=self._watch, name="greg-stop", daemon=True)
        _attach_watch(self)
        self._finalizer = weakref.finalize(
            self, _cleanup_watch_resources, self._registry, self._status_holder, self._emergency_fds
        )

    def _has_emergency_fds(self) -> bool:
        with self._emergency_lock:
            return bool(self._emergency_fds) or self._emergency_depth > 0

    @contextlib.contextmanager
    def _with_emergency_fds(self):
        with self._emergency_lock:
            if self._emergency_depth == 0:
                _close_emergency_fds(self._emergency_fds)
            self._emergency_depth += 1
        try:
            yield
        finally:
            with self._emergency_lock:
                self._emergency_depth -= 1
                if self._emergency_depth == 0 and not self._detached:
                    needed = _EMERGENCY_FD_COUNT - len(self._emergency_fds)
                    if needed > 0:
                        self._emergency_fds.extend(_open_emergency_fds(needed))

    def _send_signal(self, pid: int, started: str, signum: int) -> bool:
        _SIGNAL_STATE.fd_exhausted = False
        if _signal(pid, started, signum):
            return True
        if not getattr(_SIGNAL_STATE, "fd_exhausted", False) or not self._has_emergency_fds():
            return False
        with self._with_emergency_fds():
            return _signal(pid, started, signum)

    def _record_status(self, payload: dict) -> None:
        if _write_status_fd(self._status_holder, payload):
            return
        stop_file = getattr(getattr(self.body, "layout", None), "stop_file", None)
        if isinstance(stop_file, Path):
            write_stop_status(stop_file, payload)

    def start(self) -> "StopWatch":
        self._thread.start()
        return self

    def close(self) -> None:
        """End the watch. A body that fails while it stops still ends what it started."""
        try:
            if self.arrived is not None and not self.finished:
                self.finish()
            self._closed.set()
            if self._thread.is_alive():
                self._thread.join(LIMIT_SECONDS)
            self._reap_orphans()
        finally:
            _detach_watch(self)

    # -- the STOP ------------------------------------------------------------------
    def notice(self, arrived: float | None = None, cause: str | None = None) -> None:
        """The first sight of a STOP, by whichever thread sees it, before that thread acts on it: what runs now is
        listed before anything is ended. ``arrived`` is the wall-clock time its file reached the Body."""
        if self.arrived is not None:
            return
        with self._lock:
            if self.arrived is not None:
                return
            if cause is None:
                try:
                    arrived, cause = self.body.layout.stop_file.stat().st_ctime, "local STOP file"
                except OSError:
                    cause = "signal"
            now = time.monotonic()
            waited = max(0.0, time.time() - arrived) if arrived is not None else 0.0
            self.cause, self.accepted = cause, now
            # Record pending unconfirmed marker (never creates STOP file, so plain SIGTERM does not block restart).
            self._record_status({
                "state": "pending",
                "cause": self.cause,
                "boot_id": getattr(self.body, "boot_id", None),
                "confirmed": False,
                "not_confirmed": ["STOP in progress; no measured end of this stop is recorded"],
            })
            try:
                self._observe()
            except Exception:                 # nothing here may keep a STOP from being acted on
                pass
            for row in self._rows.values():
                row["at_stop"] = True
            self.arrived = max(self.started, now - waited)   # a STOP older than this process reached it at its start

    def _watch(self) -> None:
        while not self._closed.wait(IDLE_POLL if self.arrived is None else POLL):
            try:
                if self.arrived is None:
                    self._registry.prune(keep_unwaited=True)
                    self._reap_orphans()
                    if not self.body._stop_flag():            # it notices a STOP file or a signal itself
                        self._read_waiting_stop()
                    continue
                if self.owns_process and not self.finished \
                        and time.monotonic() - self.arrived >= FORCED_EXIT_SECONDS:
                    self._force_exit()
                if self._finishing:                          # that thread observes, ends and reaps
                    continue
                with self._lock:
                    self._observe()
                    self._end_running(OWN_STOP_SECONDS)
                    self._reap_orphans()
            except Exception:                 # an unreadable file or table is read again at the next poll
                continue

    def _read_waiting_stop(self, *, _reserved: bool = False) -> None:
        try:
            inbox = self.body.layout.inbox
            # os.listdir raises EMFILE/ENFILE, whereas Path.glob silently returns [].
            paths = sorted(inbox / name for name in os.listdir(inbox) if name.endswith(".json"))
        except OSError as exc:
            if _is_fd_exhausted(exc) and not _reserved and self._has_emergency_fds():
                with self._with_emergency_fds():
                    self._read_waiting_stop(_reserved=True)
            return
        for path in paths:
            try:                              # one unreadable entry must not hide the STOP behind it
                info = path.lstat()
                if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_INBOX_BYTES:
                    continue
                seen = (path.name, info.st_ino, info.st_mtime_ns)
                if seen in self._refused or time.monotonic() - self._waiting.setdefault(seen, time.monotonic()) \
                        < TURN_SECONDS:
                    continue
                verdict = self.body._authenticate_stop(path)
                if verdict is None and not _reserved and self._has_emergency_fds():
                    with self._with_emergency_fds():
                        self._read_waiting_stop(_reserved=True)
                    return
                if verdict:
                    self.authenticated = True
                    self.notice(info.st_ctime, "signed founder BODY_STOP")
                    self.body.stop_requested = True
                    return
                if verdict is False:
                    self._refused.add(seen)   # definitively not a valid STOP; None (transient OSError) retries
            except Exception:
                continue

    # -- what runs -----------------------------------------------------------------
    def guard(self, adapter, *, repeatable: bool, **label):
        """``adapter`` with its thread labelled while it runs, and with an unknown outcome when a STOP had to end its
        process: whatever it then reports was cut off. A worker's own UNCERTAIN report stands (it keeps its receipt).
        ``repeatable``: read-only and free, so a cut-off run is simply no observation."""
        def run(params, ctx):
            me, mine = threading.get_native_id(), dict(label)
            with self._labels_lock:
                outer = self._labels.get(me)
                self._labels[me] = mine
            try:
                try:
                    output = adapter(params, ctx)
                except CapabilityError:
                    if not mine.get("ended_by_stop"):
                        raise
                    output = None
                if not mine.get("ended_by_stop") or (isinstance(output, dict) and output.get("status") == "UNCERTAIN"):
                    return output
            finally:
                with self._labels_lock:
                    if outer is None:
                        self._labels.pop(me, None)
                    else:
                        self._labels[me] = outer
            why = "founder STOP ended this capability's process before it finished"
            if repeatable:                    # nothing was measured, and nothing can have changed: the host's stop
                raise CapabilityError(why, failure_class="transient")
            raise StopInterrupted(why)
        return run

    def _inherited_thread_label(self, creator: threading.Thread, creator_tid: int) -> tuple[dict, bool] | None:
        with self._labels_lock:
            label = self._labels.get(creator_tid)
            if label is not None:
                return label, True
            spawned = self._spawned_labels.get(creator)
            if spawned is not None:
                return spawned, creator in self._guard_spawned_threads
        name = creator.name
        if name.startswith("greg-build "):
            parts = name.split(" ")
            return {"boundary": "genesis.build", "mission_id": parts[1] if len(parts) > 1 else ""}, False
        if name.startswith("team-"):
            return {"boundary": "worker.team"}, False
        if name.startswith("greg-dispatch "):
            return {"boundary": "body child"}, False
        return None

    def _record_spawned_thread(self, thread: threading.Thread, label: dict,
                               *, from_guard: bool = False) -> tuple[bool, dict | None, bool]:
        with self._labels_lock:
            was_new = thread not in self._owned_spawned_threads
            prev_label = self._spawned_labels.get(thread)
            prev_from_guard = thread in self._guard_spawned_threads
            if was_new:
                self._owned_spawned_threads.add(thread)
                self._spawned_labels[thread] = label
                if from_guard:
                    self._guard_spawned_threads.add(thread)
            return was_new, prev_label, prev_from_guard

    def _rollback_spawned_thread(self, thread: threading.Thread, was_new: bool,
                                 prev_label: dict | None, prev_from_guard: bool) -> None:
        with self._labels_lock:
            if was_new:
                self._owned_spawned_threads.discard(thread)
                self._spawned_labels.pop(thread, None)
                self._guard_spawned_threads.discard(thread)
            else:
                if prev_label is None:
                    self._spawned_labels.pop(thread, None)
                else:
                    self._spawned_labels[thread] = prev_label
                if prev_from_guard:
                    self._guard_spawned_threads.add(thread)
                else:
                    self._guard_spawned_threads.discard(thread)

    def _label(self, thread: int | None) -> dict:
        with self._labels_lock:
            found = self._labels.get(thread)
            if found is not None:
                return found
            if thread is not None:
                for spawned in list(self._owned_spawned_threads):
                    if spawned.is_alive() and spawned.native_id == thread:
                        lbl = self._spawned_labels.get(spawned)
                        if lbl is not None:
                            return lbl
        name = next((t.name for t in threading.enumerate() if thread is not None and t.native_id == thread), "")
        if name.startswith("greg-build "):
            return {"boundary": "genesis.build", "mission_id": name.split(" ")[1]}
        return {"boundary": "worker.team" if name.startswith("team-") else "body child"}

    def _own_threads_unlocked(self) -> set[int]:
        label_tids = tuple(self._labels)
        spawned_tids = tuple(
            t.native_id for t in list(self._owned_spawned_threads) + list(self._tracked_threads)
            if t.is_alive() and t.native_id is not None
        )
        return {
            self._loop_thread,
            *label_tids,
            *spawned_tids,
            *(t.native_id for t in threading.enumerate()
              if t.native_id is not None and t.name.startswith(_OWNED_THREAD_PREFIXES)),
        }

    def _own_threads(self) -> set[int]:
        with self._labels_lock:
            return self._own_threads_unlocked()

    def _mark_cut_off(self, thread: int) -> None:
        with self._labels_lock:
            label = self._labels.get(thread)
            if label is not None:
                label["ended_by_stop"] = True

    def _left_threads_unlocked(self) -> list[threading.Thread]:
        """The Body's threads that still run (caller holds _labels_lock)."""
        own = self._own_threads_unlocked() - {self._loop_thread, threading.get_native_id()}
        started = list(self._owned_spawned_threads) + list(self._tracked_threads)
        return [
            t for t in started
            if t is not threading.main_thread()
            and not (t.native_id is not None and t.native_id == self._loop_thread)
        ] + [t for t in threading.enumerate() if t.native_id in own and t is not threading.main_thread()]

    def _left_threads(self) -> list[threading.Thread]:
        """The Body's threads that still run: dispatches, builds, teams and what those started."""
        with self._labels_lock:
            return self._left_threads_unlocked()

    def _observe(self, *, _reserved: bool = False) -> None:
        """Follow every process the Body started and its descendants; note when each is gone (caller holds the lock)."""
        try:
            table, now = process_table(), time.monotonic()
        except OSError as exc:                # no free descriptor, say: nothing is known, so nothing is noted as gone
            if _is_fd_exhausted(exc) and not _reserved and self._has_emergency_fds():
                with self._with_emergency_fds():
                    self._observe(_reserved=True)
                return
            self._unread, self._clean_scans = True, 0
            return
        self._unread = False
        if table is None:
            self.observed = False
            return
        try:
            starters = _starters()
        except (OSError, ValueError):
            starters = {}
        own = None if self.owns_process else self._own_threads()
        own_tids = self._own_threads() if self.owns_process else own
        children: dict[int, list[int]] = {}
        for pid, (parent, *_) in table.items():
            children.setdefault(parent, []).append(pid)
        me = os.getpid()
        if self.owns_process:
            if self._launched_any:
                todo = [pid for pid in children.get(me, ())
                        if (pid, table[pid][2]) not in self._before
                        and (pid, table[pid][2]) not in self._unowned_adopted]
            else:
                known_root_pids = self._registry.pids() | {pid for pid, _ in self._rows}
                todo = [pid for pid in children.get(me, ()) if pid in known_root_pids]
            seen_pids = set(todo)
            while todo:
                parent_pid = todo.pop()
                for child_pid in children.get(parent_pid, ()):
                    if child_pid in seen_pids:
                        continue
                    seen_pids.add(child_pid)
                    self._seen_descendants.add((child_pid, table[child_pid][2]))
                    todo.append(child_pid)
            self._unowned_adopted = {
                (p, s) for p, s in self._unowned_adopted
                if table.get(p, (0, 0, None))[2] == s
            }
        for pid in children.get(me, ()):
            child = (pid, table[pid][2])
            if child in self._before or child in self._rows:
                continue
            entry = self._registry.get(child)
            if entry is not None:
                self._unattributed.discard(child)
                self._unowned_adopted.discard(child)
                self._rows[child] = {"label": entry.label, "program": table[pid][3], "at_stop": False,
                                     "processes": {}}
                continue
            if self.owns_process:
                if child in self._seen_descendants:
                    self._unattributed.discard(child)
                    self._rows[child] = {"label": self._label(None), "program": table[pid][3], "at_stop": False,
                                         "processes": {}}
                    continue
                if child in self._unowned_adopted:
                    continue
                if pid in starters and starters[pid] != me and starters[pid] in own_tids:
                    self._unattributed.discard(child)
                    self._rows[child] = {"label": self._label(starters[pid]), "program": table[pid][3],
                                         "at_stop": False, "processes": {}}
                    continue
                if self._signalled_any and self._rows:
                    self._rows[child] = {"label": self._label(None), "program": table[pid][3], "at_stop": False,
                                         "processes": {}}
                    continue
                with _REGISTRY_LOCK:
                    launching = _IN_FLIGHT_POPENS > 0
                if launching or self._registry.has_unobserved():
                    self._unattributed.add(child)
                    continue
                if self._launched_any:
                    # A command launched by this owning Body exited after detaching a child (e.g. setsid sleep &):
                    # adopt and end it on STOP. Pre-existing operator helpers live in self._before and survive.
                    self._unattributed.discard(child)
                    self._rows[child] = {"label": self._label(None), "program": table[pid][3], "at_stop": False,
                                         "processes": {}}
                    continue
                # Orphan adopted with no launch ever performed by this watch: foreign sibling, never killed.
                self._unowned_adopted.add(child)
                continue
            # An embedded Body may see a process without knowing which thread started it.
            # Never guess ownership. Only a positive attribution for this same PID and
            # start time clears the uncertainty, even if the process later disappears.
            if own is not None and pid not in starters:
                self._unattributed.add(child)
                continue
            self._unattributed.discard(child)
            if own is not None and starters[pid] not in own:
                continue
            self._rows[child] = {"label": self._label(starters.get(pid)), "program": table[pid][3], "at_stop": False,
                                 "processes": {}}
        if self.owns_process:
            self._unowned_adopted_live = {
                ident for ident in self._unowned_adopted
                if table.get(ident[0], (0, 0, None))[2] == ident[1]
            }
        for (root, started), row in self._rows.items():
            known = row["processes"]
            todo = [pid for pid, start in [(root, started), *known] if table.get(pid, (0, 0, None))[2] == start]
            if table.get(root, (0, 0, None))[2] == started:
                todo += [pid for pid, p in table.items() if p[1] == root]      # its session, orphans included
            reached = set()
            while todo:
                pid = todo.pop()
                if pid not in reached:
                    reached.add(pid)
                    known.setdefault((pid, table[pid][2]), {"since": now, "ended": None, "how": None, "term": None})
                    todo += children.get(pid, ())
            for (pid, start), process in known.items():
                if process["ended"] is None and table.get(pid, (0, 0, None))[2] != start:
                    process["ended"] = now

    def _reap_orphans(self) -> None:
        """Reap positively proven reparented orphan zombies or GC'd Popen zombies without stealing exit codes."""
        if not (self.owns_process and self._subreaper_active and sys.platform.startswith("linux")):
            return
        if not (hasattr(os, "pidfd_open") and hasattr(os, "P_PIDFD")):
            return
        me = os.getpid()
        try:
            names = os.listdir("/proc")
        except OSError:
            return
        stats: dict[int, tuple[str, int, int, str]] = {}
        children_by_ppid: dict[int, list[int]] = {}
        for name in names:
            if not name.isdigit():
                continue
            pid = int(name)
            st = _process_stat(pid)
            if st is None:
                continue
            stats[pid] = st
            children_by_ppid.setdefault(st[1], []).append(pid)
        with self._lock:
            known_root_pids = self._registry.pids() | {pid for pid, _ in self._rows}
            unowned_snapshot = set(self._unowned_adopted)
        discovered: set[tuple[int, str]] = set()
        todo = [pid for pid in children_by_ppid.get(me, ()) if pid in known_root_pids]
        seen_pids = set(todo)
        while todo:
            parent_pid = todo.pop()
            for child_pid in children_by_ppid.get(parent_pid, ()):
                if child_pid in seen_pids:
                    continue
                seen_pids.add(child_pid)
                cst = stats.get(child_pid)
                if cst is not None:
                    discovered.add((child_pid, cst[3]))
                    todo.append(child_pid)
        with self._lock:
            self._seen_descendants = {
                (p, s) for p, s in self._seen_descendants
                if p in stats and stats[p][3] == s
            }
            self._seen_descendants.update(discovered)
            seen_descendants = set(self._seen_descendants)
            self._signalled_orphans = {
                (p, s) for p, s in self._signalled_orphans
                if p in stats and stats[p][3] == s
            }
            signalled_orphans = set(self._signalled_orphans)
            row_descendants: set[tuple[int, str]] = set()
            if self.accepted is not None:
                for root_ident, row in self._rows.items():
                    for proc_ident in row["processes"]:
                        if proc_ident != root_ident:
                            row_descendants.add(proc_ident)
        for pid, st in stats.items():
            if st[0] != "Z" or st[1] != me or st[2] > 1:
                continue
            ident = (pid, st[3])
            state = self._registry.reap_state(ident)
            if ident in self._before or ident in unowned_snapshot or state == "active":
                continue
            is_reparented_orphan = ident in seen_descendants
            is_abandoned_popen = state == "abandoned"
            is_stop_descendant = ident in row_descendants
            is_signalled_orphan = ident in signalled_orphans
            if not (is_reparented_orphan or is_abandoned_popen or is_stop_descendant or is_signalled_orphan):
                continue
            try:
                fd = os.pidfd_open(pid)
            except OSError:
                continue
            try:
                cur = _process_stat(pid)
                if cur is None or cur[0] != "Z" or cur[1] != me or cur[2] > 1 or cur[3] != st[3]:
                    continue
                if self._registry.reap_state(ident) == "active":
                    continue
                os.waitid(os.P_PIDFD, fd, os.WEXITED | os.WNOHANG)
            except (ChildProcessError, OSError):
                pass
            finally:
                os.close(fd)
            if is_abandoned_popen:
                self._registry.discard_abandoned(ident)
            with self._lock:
                self._seen_descendants.discard(ident)
                self._signalled_orphans.discard(ident)

    def _live(self):
        return [(row, ident, p) for row in self._rows.values() for ident, p in row["processes"].items()
                if p["ended"] is None]

    def _end_running(self, patience: float) -> None:
        now = time.monotonic()
        for row, (pid, started), process in self._live():
            if process["term"] is None:
                if now - process["since"] < patience:
                    continue
                process["term"], next_how, signum = now, "terminated", signal.SIGTERM
            elif now - process["term"] >= TERMINATE_SECONDS:
                next_how, signum = "killed", signal.SIGKILL
            else:
                continue
            row["label"]["ended_by_stop"] = True          # before the signal: its adapter may return at once
            self._signalled_any = True
            ident = (pid, started)
            if self._send_signal(pid, started, signum):
                process["how"] = next_how
                if (self.owns_process and ident not in self._before
                        and not self._registry.has_pid(ident)
                        and ident not in self._unattributed):
                    self._signalled_orphans.add(ident)

    # -- every descendant, followed or not (only a Body that owns its process) -------
    def _scan(self, *, _reserved: bool = False) -> None:
        """Count a scan as clean when nothing descends from this process, not even a newly dead child.

        This process adopts every orphan, so a descendant always hangs from a child of this process, and a child that
        copied itself and exited stays in the list, dead, until it is reaped. Hence the rule: a list whose members were
        all dead before it was read had no living member. One dead only now may have left a copy the list missed."""
        me, stats, children = os.getpid(), {}, {}
        with _REGISTRY_LOCK:
            launching = _IN_FLIGHT_POPENS > 0          # its child may not be listed yet
        try:
            starters = _starters()
        except (OSError, ValueError):
            starters = {}
        direct = set(starters)
        if self._own_children is not None:
            self._own_children |= {pid for pid, thread in starters.items() if thread != me}
        try:
            names = [int(name) for name in os.listdir("/proc") if name.isdigit()]
        except OSError as exc:
            if _is_fd_exhausted(exc) and not _reserved and self._has_emergency_fds():
                with self._with_emergency_fds():
                    self._scan(_reserved=True)
                return
            self._clean_scans = 0
            return
        unread = False
        for pid in {*names, *direct}:
            try:
                st = _process_stat_strict(pid)
            except OSError:
                unread = True
                continue
            except (ValueError, IndexError):
                continue
            if st is not None:
                stats[pid] = st
                children.setdefault(st[1], []).append(pid)
        if unread and not _reserved and self._has_emergency_fds():
            with self._with_emergency_fds():
                self._scan(_reserved=True)
            return
        left, dead, foreign, unowned = set(), set(), set(), set()
        moved = any(pid not in stats or stats[pid][1] != me for pid in direct)     # reaped while this was read
        todo = list(children.get(me, ()))
        while todo:
            pid = todo.pop()
            ident = (pid, stats[pid][3])
            if _is_dead(stats[pid]):
                if stats[pid][1] == me:
                    dead.add(ident)
            elif ident in self._before:
                foreign.add(ident)
            elif ident in self._unowned_adopted:
                unowned.add(ident)
            else:
                left.add(ident)
                todo += children.get(pid, ())
        clean = not (left or moved or launching or unread) and dead <= self._dead
        self._clean_scans = self._clean_scans + 1 if clean else 0
        self._left, self._dead, self._foreign = left, dead, foreign
        self._unowned_adopted_live = unowned

    def _kill(self, pid: int, started: str) -> None:
        ident = (pid, started)
        entry = self._registry.get(ident)
        if entry is not None:
            entry.label["ended_by_stop"] = True       # before the signal, as in _end_running
        targets = []
        for row in self._rows.values():
            if ident in row["processes"]:
                row["label"]["ended_by_stop"] = True
                targets.append(row["processes"][ident])
        if self._send_signal(pid, started, signal.SIGKILL):
            for proc_entry in targets:
                proc_entry["how"] = "killed"

    def _sweep(self, seconds: float) -> None:
        """SIGKILL every descendant, then, without a pause, each orphan this process adopts, for ``seconds``.

        SIGKILL and not SIGSTOP first: nothing killed can be woken by another descendant, and what it had just started
        is adopted here and met in the next round."""
        until = time.monotonic() + seconds
        for ident in self._left | {ident for _, ident, _ in self._live()}:
            self._kill(*ident)
        while time.monotonic() < until:
            self._clear_adopted(kill=True)

    def _clear_adopted(self, *, kill: bool) -> None:
        """Reap, and end first if asked, what this process adopted since ``finish`` began.

        A child new in the first thread's list is an orphan nobody waits for: that thread is in ``finish`` and starts
        nothing. The exceptions are guarded: what any thread had already started, which moves to that list when its
        thread ends, every registered Popen, and any foreign orphan classified in ``_unowned_adopted``. Those are never
        reaped, and neither is anything when ``finish`` runs on another thread. Only this thread reaps the others, so
        their pids cannot be reused before the signal; a shorter path than ``_signal`` matters here, because it has to
        overtake a process that copies itself."""
        mine = self._own_children is not None and self._subreaper_active
        unowned_pids = {pid for pid, _ in self._unowned_adopted}
        guarded = (self._own_children | self._registry.pids() | unowned_pids) if mine else set()
        for pid in _adopted():
            if pid in unowned_pids:
                continue
            if mine and pid not in guarded:
                try:
                    if kill:
                        os.kill(pid, signal.SIGKILL)
                    os.waitpid(pid, os.WNOHANG)
                except OSError:
                    continue
            elif kill:
                st = _process_stat(pid)
                if (st is not None and st[1] == os.getpid() and not _is_dead(st)
                        and (pid, st[3]) not in self._before and (pid, st[3]) not in self._unowned_adopted):
                    self._kill(pid, st[3])

    # -- the end -------------------------------------------------------------------
    def loop_ended(self) -> None:
        """The main loop is over: from here on nothing is dispatched."""
        self.loop_end = time.monotonic()

    def finish(self) -> dict:
        """End what still runs, wait for it to be gone, and return the measurement. No dispatch is left to protect."""
        self.notice()
        if self.owns_process:
            _close_launches(self)
        try:
            return self._finish()
        finally:
            if self.owns_process:
                _reopen_launches(self)

    def _finish(self) -> dict:
        begun = time.monotonic()
        deadline = begun + TERMINATE_SECONDS + CONFIRM_SECONDS
        confirmed_empty = False
        with self._lock:
            self._finishing = True
            self._clean_scans = 0
            if threading.get_native_id() == os.getpid():
                try:
                    self._own_children = {*_adopted(), *_starters()}
                except (OSError, ValueError):
                    self._own_children = None          # what must not be reaped is unknown: nothing is
        while True:
            with self._lock:
                before_procs = {
                    (root, ident)
                    for root, row in self._rows.items()
                    for ident in row["processes"]
                }
                self._observe()
                after_procs = {
                    (root, ident)
                    for root, row in self._rows.items()
                    for ident in row["processes"]
                }
                live = self._live()
                added = after_procs - before_procs
                swept = self.owns_process and self.observed
                if swept:
                    self._scan()
                if time.monotonic() >= deadline:
                    self._reap_orphans()
                    self._registry.prune(keep_unwaited=True)
                    self.finished = True
                    self._finishing = False
                    return self.record()
                if not self._unread and not live and (not swept or self._clean_scans >= CLEAN_SCANS):
                    if not self.observed or swept or (confirmed_empty and not added):
                        self._reap_orphans()
                        self._registry.prune(keep_unwaited=True)
                        self.finished = True
                        self._finishing = False
                        return self.record()
                    # Fresh confirmation /proc scan started strictly after seeing all tracked processes gone
                    # (Linux exit_notify() reparents children before marking the parent EXIT_ZOMBIE).
                    confirmed_empty = True
                    continue
                confirmed_empty = False
                self._end_running(0.0)
                if swept:
                    self._clear_adopted(kill=False)
                    if time.monotonic() - begun >= TERMINATE_SECONDS + 2 * POLL and not self._clean_scans:
                        self._sweep(POLL)
                        continue
            time.sleep(POLL)

    def record(self) -> dict:
        since = lambda at: round(max(0.0, at - self.arrived), 3)
        rows = [{"boundary": "body loop", "seconds": since(self.loop_end), "confirmed": True}
                if self.loop_end is not None else {"boundary": "body loop", "seconds": None, "confirmed": False}]
        for (pid, _), row in self._rows.items():
            processes = list(row["processes"].values())
            hows = {p["how"] for p in processes} - {None}
            if not row["at_stop"] and not hows:
                continue                      # started after the STOP to put things in order, and ended by itself
            gone = all(p["ended"] is not None for p in processes)
            rows.append({**{k: v for k, v in row["label"].items() if k != "ended_by_stop"},
                         "program": row["program"], "pid": pid, "processes": len(processes),
                         "seconds": since(max(p["ended"] for p in processes)) if gone else None, "confirmed": gone,
                         "how": "killed" if "killed" in hows else "terminated" if hows else "by its own supervisor"})
        missing = [f"{r['boundary']} (pid {r['pid']})" if "pid" in r else r["boundary"]
                   for r in rows if not r["confirmed"]]
        if self._unattributed or self._registry.has_unobserved():
            missing.append("child process ownership could not be established")
        if self.owns_process and self.observed:
            named = {pid for row in self._rows.values() for pid, p in row["processes"].items() if p["ended"] is None}
            missing += [f"descendant process (pid {pid})" for pid, start in sorted(self._left - named)]
            missing += [f"process older than this watch (pid {pid})" for pid, start in sorted(self._foreign)]
            missing += [f"unowned adopted process (pid {pid})" for pid, start in sorted(self._unowned_adopted_live)]
            if self._clean_scans < CLEAN_SCANS and not missing and not self._unread:
                missing.append("descendant processes: new ones kept appearing")
            if sys.platform.startswith("linux") and not self._subreaper_active:
                missing.append("descendant processes: this process could not adopt the ones that detach")
        if self._unread:
            missing.append("child processes: /proc could not be read")
        if not self.observed:
            missing.append("child processes: this platform has no /proc to observe them in")
        return {"cause": self.cause, "accepted_after_seconds": since(self.accepted), "limit_seconds": LIMIT_SECONDS,
                "seconds": max((r["seconds"] for r in rows if r["seconds"] is not None), default=None),
                "confirmed": not missing, "not_confirmed": missing, "boundaries": rows}

    def _force_exit(self) -> None:
        """The turn did not return: end every child, leave the measurement in STOP.status (and STOP file when
        not a plain signal) and exit as a deliberate stop. No ledger record is written over a turn that may hold it;
        ``last_stop`` reads the file."""
        _close_launches(self)                 # until the process is gone: whatever holds the turn may try again
        try:
            with self._lock:
                self._record_status({
                    "state": "forced_exit",
                    "cause": self.cause,
                    "boot_id": getattr(self.body, "boot_id", None),
                    "enforcement": {
                        "cause": self.cause,
                        "confirmed": False,
                        "not_confirmed": ["forced exit in progress"],
                        "forced_exit": True,
                    },
                })
                if self._rows:
                    self._signalled_any = True
                until = time.monotonic() + CONFIRM_SECONDS
                self._observe()
                self._clean_scans = 0
                while self.observed and self._clean_scans < CLEAN_SCANS and time.monotonic() < until:
                    self._scan()
                    if self._clean_scans:
                        time.sleep(POLL)
                    else:
                        self._sweep(POLL)
                    self._observe()
                try:
                    me = process_table() or {}
                except OSError:
                    me = {}
                record = {**self.record(), "forced_exit": True, "body_process": [os.getpid(), (
                    me.get(os.getpid()) or (None, None, None))[2]], "exited_after_seconds":
                    round(time.monotonic() - self.arrived, 3)}
            # Always persist via pre-opened fd (works under EMFILE and for SIGTERM without creating a STOP file).
            self._record_status({
                "state": "forced_exit",
                "cause": self.cause,
                "boot_id": getattr(self.body, "boot_id", None),
                "enforcement": record,
            })
            path = self.body.layout.stop_file
            if self.cause != "signal":        # a founder's or a local STOP lasts; a signal leaves nothing behind
                merge_stop_file_enforcement(path, record, preserve_signed=False, create=True,
                                            default_reason=self.cause)
        finally:
            try:
                os._exit(0)
            finally:                          # reached only where a test replaced os._exit
                _reopen_launches(self)


def _resolve_forced_body_process(forced: dict) -> dict:
    pid, started = forced.pop("body_process", (0, None))
    if started is None and pid == 0:
        return forced
    try:
        table = process_table() or {}
    except OSError:
        return forced                         # unreadable /proc: never claim the body exited
    if table.get(pid, (0, 0, None))[2] != started:      # the Body's process is gone: seen now
        loop = forced["boundaries"][0]
        loop.update(seconds=forced["exited_after_seconds"], confirmed=True, how="its process exited")
        forced["not_confirmed"] = [n for n in forced["not_confirmed"] if n != "body loop"]
        forced.update(confirmed=not forced["not_confirmed"],
                      seconds=max(r["seconds"] for r in forced["boundaries"] if r["seconds"] is not None))
    return forced


def _read_status_json(stop_file: Path) -> tuple[str, dict | None, os.stat_result | None]:
    target = _status_path(stop_file)
    state, raw, st = _read_regular_text(target)
    if state != "ok" or raw is None or st is None:
        return state, None, None
    try:
        data = json.loads(raw)
    except ValueError:
        return "damaged", None, None
    if not isinstance(data, dict) or not isinstance(data.get("state"), str):
        return "damaged", None, None
    return "ok", data, st


def last_stop(journal, stop_file: Path) -> dict | None:
    """The last STOP this body was given and how far it is confirmed, for ``greg status``; None if there was none."""
    last = None
    last_persisted_digest = None
    last_stopped_digest = None
    stopped_boots: set[str] = set()
    stopped_with_record_after: dict[str, bool] = {}
    boot_order: list[str] = []
    for event in journal.replay("body."):
        if event.type == "greg.body.booted":
            bid = event.payload.get("boot_id")
            if isinstance(bid, str):
                boot_order.append(bid)
        if event.type == "greg.body.stop_persisted":
            last_persisted_digest = event.payload.get("command_digest")
            last = {"at": event.payload["at"], "confirmed": False,
                    "not_confirmed": ["no measured end of this stop is recorded"]}
        elif event.type == "greg.body.stopped":
            bid = event.payload.get("boot_id")
            if isinstance(bid, str):
                stopped_boots.add(bid)
                if event.payload.get("stop"):
                    stopped_with_record_after[bid] = True
            if event.payload.get("stop"):
                last_stopped_digest = last_persisted_digest
                last = {"at": event.payload["at"], **event.payload["stop"]}
    try:
        stop_stat = stop_file.lstat()
        stop_exists = True
    except OSError as exc:
        stop_stat = None
        stop_exists = exc.errno not in (errno.ENOENT, errno.ENOTDIR)
    status_state, status_data, status_stat = _read_status_json(stop_file)
    if stop_exists:
        try:
            data = json.loads(stop_file.read_text()) if stat.S_ISREG(stop_stat.st_mode) else None
        except (OSError, ValueError):
            data = None
        forced = data.get("enforcement") if isinstance(data, dict) else None
        if isinstance(forced, dict):
            forced = dict(forced)
            pid, started = forced.pop("body_process", (0, None))
            if started is not None or pid != 0:
                try:
                    unreadable = False
                    if (process_table() or {}).get(pid, (0, 0, None))[2] != started:      # the Body's process is gone: seen now
                        loop = forced["boundaries"][0]
                        loop.update(seconds=forced["exited_after_seconds"], confirmed=True, how="its process exited")
                        forced["not_confirmed"] = [n for n in forced["not_confirmed"] if n != "body loop"]
                        forced.update(confirmed=not forced["not_confirmed"],
                                      seconds=max(r["seconds"] for r in forced["boundaries"] if r["seconds"] is not None))
                except OSError:
                    unreadable = True
                if unreadable:
                    return forced
            return forced
        if isinstance(data, dict) and "command_digest" in data:
            status_ok = status_state == "ok" and (status_data or {}).get("state") == "done"
            if (last is not None and last.get("confirmed") is True
                    and (data["command_digest"] != last_stopped_digest or not status_ok)):
                why = ("STOP status file missing or damaged; cannot confirm stop"
                       if data["command_digest"] == last_stopped_digest and not status_ok
                       else "STOP file present; no measured end of this stop is recorded")
                return {"at": data.get("at"), "confirmed": False, "not_confirmed": [why]}
            return last
        if (stop_stat is not None and status_data is not None and status_stat is not None
                and status_data.get("state") == "forced_exit"
                and isinstance(status_data.get("enforcement"), dict)
                and status_data["enforcement"].get("confirmed") is False
                and status_stat.st_mtime_ns >= stop_stat.st_mtime_ns):
            return _resolve_forced_body_process(dict(status_data["enforcement"]))
        return {"at": data.get("at") if isinstance(data, dict) else None, "confirmed": False,
                "not_confirmed": ["STOP file present; no measured end of this stop is recorded"]}
    if status_state in ("damaged", "empty"):
        return {"at": None, "confirmed": False,
                "not_confirmed": ["STOP status file unreadable or damaged; cannot confirm stop"]}
    if status_data is not None and status_data.get("state") in ("pending", "forced_exit"):
        s_boot = status_data.get("boot_id")
        superseded = False
        if isinstance(s_boot, str):
            if s_boot in stopped_boots:
                superseded = True
            elif s_boot in boot_order:
                idx = boot_order.index(s_boot)
                superseded = any(later in stopped_with_record_after for later in boot_order[idx + 1:])
        if not superseded:
            if status_data["state"] == "pending":
                return {"at": status_data.get("at"), "cause": status_data.get("cause"), "confirmed": False,
                        "not_confirmed": list(status_data.get("not_confirmed")
                                              or ["STOP in progress; no measured end of this stop is recorded"])}
            if isinstance(status_data.get("enforcement"), dict):
                return _resolve_forced_body_process(dict(status_data["enforcement"]))
    return last
