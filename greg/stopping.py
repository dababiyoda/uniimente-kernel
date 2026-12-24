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
- **It measures.** ``finish`` returns, per boundary, the seconds from the STOP's arrival until the processes were gone
  from the process table, and names whatever is not confirmed. The Body keeps that in ``body.stopped``; ``last_stop``
  is what ``greg status`` shows.

Limits, stated: processes are observed through Linux /proc; elsewhere no child's end is confirmed and the record says
so. For a Body that owns its process (``owns_process=True``), Linux ``PR_SET_CHILD_SUBREAPER`` keeps children that
fork and detach on SIGTERM visible as descendants/children of the Body, and STOP-killed orphan zombies are reaped
once confirmed gone. Unseen fast-parent reparented grandchildren (parent lifetime < IDLE_POLL) outside STOP cannot
be distinguished in Linux userspace from unwaited ``os.fork()`` children without risking exit-code theft, so they
are not blindly reaped. An embedded Body (``owns_process=False``) never mutates the host program's process-wide
subreaper flag, so a child that detaches to PID 1 on SIGTERM is outside what an embedded watch can adopt;
``ThreadPoolExecutor``s created inside ``guard()`` should be shut down before ``guard()`` returns (otherwise their
reused worker threads retain the earlier guard's label), and pre-existing host pools are outside embedded
``owns_process=False`` attribution. A process that had already detached completely before the STOP is handled by
the OS envelope of a confined worker (or by ``greg.workers._keep`` on Linux supervised workers).
"""
from __future__ import annotations

import ctypes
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


class StopInterrupted(RuntimeError):
    """A STOP ended this dispatch's process: its outcome is unknown (the Gate asks for a reconciliation)."""


def process_table() -> dict[int, tuple] | None:
    """pid -> (parent, session, start time, name) of every live process; None where /proc cannot be read."""
    if not sys.platform.startswith("linux"):
        return None
    table = {}
    try:
        names = os.listdir("/proc")
    except OSError:
        return None
    for name in names:
        if name.isdigit():
            try:
                head, tail = Path(f"/proc/{name}/stat").read_text(errors="replace").rsplit(")", 1)
            except (OSError, ValueError, IndexError):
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


def _signal(pid: int, started: str, signum: int) -> bool:
    """Signal exactly this process: the pid is held open and its start time read again, so a reused pid is not hit."""
    try:
        fd = os.pidfd_open(pid)
    except OSError:
        return False
    try:
        if Path(f"/proc/{pid}/stat").read_text(errors="replace").rsplit(")", 1)[1].split()[19] == started:
            signal.pidfd_send_signal(fd, signum)
            return True
        return False
    except (OSError, ValueError, IndexError):
        return False
    finally:
        os.close(fd)


_PR_SET_CHILD_SUBREAPER = 36
_PR_GET_CHILD_SUBREAPER = 37
_PRUNE_THRESHOLD = 32
MAX_INBOX_BYTES = 1024 * 1024
_OWNED_THREAD_PREFIXES = ("greg-dispatch ", "greg-build ", "team-")

_REGISTRY_LOCK = threading.RLock()
_ACTIVE_WATCHES: weakref.WeakSet["StopWatch"] = weakref.WeakSet()
_PATCHED_POPEN_WRAPPERS: dict[type, list[tuple[object, object]]] = {}
_PATCHED_THREAD_WRAPPERS: dict[type, list[tuple[object, object]]] = {}
_IN_FLIGHT_POPENS = 0
_SUBREAPER_ORIG: int | None = None


def _process_stat(pid: int) -> tuple[str, int, int, str] | None:
    """(state, ppid, num_threads, start_time) from /proc/<pid>/stat, or None if unavailable or exited."""
    try:
        tail = Path(f"/proc/{pid}/stat").read_text(errors="replace").rsplit(")", 1)[1]
        fields = tail.split()
        return fields[0], int(fields[1]), int(fields[17]), fields[19]
    except (OSError, ValueError, IndexError):
        return None


def _open_regular_inbox_file(path: Path) -> tuple[int, os.stat_result] | None:
    """Open an inbox entry without following symlinks or blocking on FIFOs, requiring a bounded regular file."""
    flags = os.O_RDONLY
    if hasattr(os, "O_NONBLOCK"):
        flags |= os.O_NONBLOCK
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        fd = os.open(path, flags)
    except OSError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_INBOX_BYTES:
            os.close(fd)
            return None
    except OSError:
        os.close(fd)
        return None
    return fd, info


def read_inbox_text(path: Path, max_bytes: int = MAX_INBOX_BYTES) -> str | None:
    """Read UTF-8 text from a regular, non-symlink inbox file up to ``max_bytes`` without blocking."""
    opened = _open_regular_inbox_file(path)
    if opened is None:
        return None
    fd, info = opened
    try:
        if info.st_size > max_bytes:
            return None
        chunks = []
        total = 0
        while True:
            chunk = os.read(fd, min(65536, max_bytes + 1 - total))
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                return None
            chunks.append(chunk)
        return b"".join(chunks).decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    finally:
        os.close(fd)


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

    def get(self, child: tuple[int, str]) -> _OwnedProcess | None:
        with self._lock:
            return self._entries.get(child)

    def has_pid(self, child: tuple[int, str]) -> bool:
        with self._lock:
            return child in self._entries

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
            st = _process_stat(pid)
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
                st = _process_stat(key[0])
                if st is None or st[3] != key[1]:
                    gone_abandoned.append(key)
            for key in gone_abandoned:
                self._abandoned.discard(key)
        self._next_prune = max(_PRUNE_THRESHOLD, len(self._entries) * 2)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._entries.clear()
            self._abandoned.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)


def _record_launch(pid: int, proc) -> None:
    with _REGISTRY_LOCK:
        watches = list(_ACTIVE_WATCHES)
    if not watches:
        return
    # Read _process_stat rather than skipping zombies so fast children are still registered before wait().
    info = _process_stat(pid)
    if info is None:
        return
    start_time = info[3]
    tid = threading.get_native_id()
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


def _make_tracked_popen_init(orig):
    def _tracked_popen_init(self, *args, **kwargs):
        global _IN_FLIGHT_POPENS
        with _REGISTRY_LOCK:
            _IN_FLIGHT_POPENS += 1
        try:
            orig(self, *args, **kwargs)
            pid = getattr(self, "pid", None)
            if isinstance(pid, int) and pid > 0:
                try:
                    _record_launch(pid, self)
                except Exception:
                    # Never lose the caller's Popen handle after the child has already spawned.
                    try:
                        info = _process_stat(pid)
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
        # Preserve Thread.start()'s exact RuntimeError before reading self.name.
        if not getattr(self, "_initialized", False):
            return orig(self, *args, **kwargs)
        with _REGISTRY_LOCK:
            watches = list(_ACTIVE_WATCHES)
        added: list[tuple[StopWatch, bool, dict | None, bool]] = []
        if watches:
            name = self.name
            is_build_or_dispatch = name.startswith(("greg-build ", "greg-dispatch "))
            is_team = name.startswith("team-")
            if not is_build_or_dispatch:
                creator = threading.current_thread()
                creator_tid = threading.get_native_id()
                for watch in watches:
                    if watch._detached:
                        continue
                    inherited = watch._inherited_thread_label(creator, creator_tid)
                    if inherited is None:
                        continue
                    label, from_guard = inherited
                    if is_team and not from_guard:
                        continue
                    was_new, prev_label, prev_from_guard = watch._record_spawned_thread(
                        self, label, from_guard=from_guard
                    )
                    if was_new:
                        added.append((watch, was_new, prev_label, prev_from_guard))
        try:
            return orig(self, *args, **kwargs)
        except BaseException:
            for watch, was_new, prev_label, prev_from_guard in added:
                watch._rollback_spawned_thread(self, was_new, prev_label, prev_from_guard)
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
    global _SUBREAPER_ORIG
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
        if not active:
            _restore_class_wrappers(_PATCHED_POPEN_WRAPPERS, "__init__")
            _restore_class_wrappers(_PATCHED_THREAD_WRAPPERS, "start")
        if not any(w.owns_process and w._subreaper_active for w in active):
            if _SUBREAPER_ORIG == 0:
                _set_child_subreaper(0)
            _SUBREAPER_ORIG = None


def _cleanup_watch_resources(registry: OwnedProcessRegistry) -> None:
    registry.close()
    _maybe_restore_globals()


def _detach_watch(watch: "StopWatch") -> None:
    with _REGISTRY_LOCK:
        if watch._detached:
            return
        watch._detached = True
        watch._subreaper_active = False
        _ACTIVE_WATCHES.discard(watch)
    watch._registry.close()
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
        self._labels_lock = threading.RLock()
        self._labels: dict[int, dict] = {}    # thread -> the dispatch whose adapter it runs
        self._owned_spawned_threads: weakref.WeakSet[threading.Thread] = weakref.WeakSet()
        self._spawned_labels: weakref.WeakKeyDictionary[threading.Thread, dict] = weakref.WeakKeyDictionary()
        self._guard_spawned_threads: weakref.WeakSet[threading.Thread] = weakref.WeakSet()
        self._rows: dict[tuple, dict] = {}    # (pid, start time) of a child the Body started -> its row
        self._refused: set = set()
        self._waiting: dict = {}
        self._lock = threading.RLock()
        self._closed = threading.Event()
        table = process_table() or {}
        self._before = {(pid, p[2]) for pid, p in table.items() if p[0] == os.getpid()}
        self._thread = threading.Thread(target=self._watch, name="greg-stop", daemon=True)
        _attach_watch(self)
        self._finalizer = weakref.finalize(self, _cleanup_watch_resources, self._registry)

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
                with self._lock:
                    self._observe()
                    self._end_running(OWN_STOP_SECONDS)
                    self._reap_orphans()
            except Exception:                 # an unreadable file or table is read again at the next poll
                continue

    def _read_waiting_stop(self) -> None:
        try:
            paths = sorted(self.body.layout.inbox.glob("*.json"))
        except OSError:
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
                if self.body._authenticate_stop(path):
                    self.authenticated = True
                    self.notice(info.st_ctime, "signed founder BODY_STOP")
                    self.body.stop_requested = True
                    return
                self._refused.add(seen)       # not a STOP, or not a valid one: the turn reads it and says why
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

    def _own_threads(self) -> set[int]:
        with self._labels_lock:
            label_tids = tuple(self._labels)
            spawned_tids = tuple(
                t.native_id for t in list(self._owned_spawned_threads)
                if t.is_alive() and t.native_id is not None
            )
        return {
            self._loop_thread,
            *label_tids,
            *spawned_tids,
            *(t.native_id for t in threading.enumerate()
              if t.native_id is not None and t.name.startswith(_OWNED_THREAD_PREFIXES)),
        }

    def _observe(self) -> None:
        """Follow every process the Body started and its descendants; note when each is gone (caller holds the lock)."""
        table, now = process_table(), time.monotonic()
        if table is None:
            self.observed = False
            return
        try:
            starters = _starters()
        except (OSError, ValueError):
            starters = {}
        own = None if self.owns_process else self._own_threads()
        children: dict[int, list[int]] = {}
        for pid, (parent, *_) in table.items():
            children.setdefault(parent, []).append(pid)
        me = os.getpid()
        if self.owns_process:
            todo = list(children.get(me, ()))
            seen_pids = set(todo)
            while todo:
                parent_pid = todo.pop()
                for child_pid in children.get(parent_pid, ()):
                    if child_pid in seen_pids:
                        continue
                    seen_pids.add(child_pid)
                    self._seen_descendants.add((child_pid, table[child_pid][2]))
                    todo.append(child_pid)
        for pid in children.get(me, ()):
            child = (pid, table[pid][2])
            if child in self._before or child in self._rows:
                continue
            entry = self._registry.get(child)
            if entry is not None:
                self._unattributed.discard(child)
                self._rows[child] = {"label": entry.label, "program": table[pid][3], "at_stop": False,
                                     "processes": {}}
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
        discovered: set[tuple[int, str]] = set()
        todo = list(children_by_ppid.get(me, ()))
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
            if ident in self._before or state == "active":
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
                process["term"], process["how"], signum = now, "terminated", signal.SIGTERM
            elif now - process["term"] >= TERMINATE_SECONDS:
                process["how"], signum = "killed", signal.SIGKILL
            else:
                continue
            row["label"]["ended_by_stop"] = True          # before the signal: its adapter may return at once
            ident = (pid, started)
            if _signal(pid, started, signum):
                if (self.owns_process and ident not in self._before
                        and not self._registry.has_pid(ident)
                        and ident not in self._unattributed):
                    self._signalled_orphans.add(ident)

    # -- the end -------------------------------------------------------------------
    def loop_ended(self) -> None:
        """The main loop is over: from here on nothing is dispatched."""
        self.loop_end = time.monotonic()

    def finish(self) -> dict:
        """End what still runs, wait for it to be gone, and return the measurement. No dispatch is left to protect."""
        self.notice()
        deadline = time.monotonic() + TERMINATE_SECONDS + CONFIRM_SECONDS
        confirmed_empty = False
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
                if time.monotonic() >= deadline:
                    self._reap_orphans()
                    self._registry.prune(keep_unwaited=True)
                    self.finished = True
                    return self.record()
                if not live:
                    if not self.observed or (confirmed_empty and not added):
                        self._reap_orphans()
                        self._registry.prune(keep_unwaited=True)
                        self.finished = True
                        return self.record()
                    # Fresh confirmation /proc scan started strictly after seeing all tracked processes gone
                    # (Linux exit_notify() reparents children before marking the parent EXIT_ZOMBIE).
                    confirmed_empty = True
                    continue
                confirmed_empty = False
                self._end_running(0.0)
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
        if self._unattributed:
            missing.append("child process ownership could not be established")
        if not self.observed:
            missing.append("child processes: this platform has no /proc to observe them in")
        return {"cause": self.cause, "accepted_after_seconds": since(self.accepted), "limit_seconds": LIMIT_SECONDS,
                "seconds": max((r["seconds"] for r in rows if r["seconds"] is not None), default=None),
                "confirmed": not missing, "not_confirmed": missing, "boundaries": rows}

    def _force_exit(self) -> None:
        """The turn did not return: end every child, leave the measurement in the STOP file and exit as a deliberate
        stop. No ledger record is written over a turn that may hold it; ``last_stop`` reads the file."""
        try:
            with self._lock:
                self._observe()
                for _, (pid, started), _ in self._live():
                    _signal(pid, started, signal.SIGKILL)
                time.sleep(2 * POLL)
                self._observe()
                me = process_table() or {}
                record = {**self.record(), "forced_exit": True, "body_process": [os.getpid(), (
                    me.get(os.getpid()) or (None, None, None))[2]], "exited_after_seconds":
                    round(time.monotonic() - self.arrived, 3)}
            path = self.body.layout.stop_file
            if self.cause != "signal":        # a founder's or a local STOP lasts; a signal leaves nothing behind
                try:
                    kept = json.loads(path.read_text())
                except (OSError, ValueError):
                    kept = {"reason": self.cause}
                tmp = path.with_suffix(".tmp")
                tmp.write_text(json.dumps({**kept, "enforcement": record}))
                tmp.replace(path)
        finally:
            os._exit(0)


def last_stop(journal, stop_file: Path) -> dict | None:
    """The last STOP this body was given and how far it is confirmed, for ``greg status``; None if there was none."""
    try:
        forced = json.loads(stop_file.read_text()).get("enforcement")
    except (OSError, ValueError, AttributeError):
        forced = None
    if isinstance(forced, dict):
        pid, started = forced.pop("body_process", (0, None))
        if (process_table() or {}).get(pid, (0, 0, None))[2] != started:      # the Body's process is gone: seen now
            loop = forced["boundaries"][0]
            loop.update(seconds=forced["exited_after_seconds"], confirmed=True, how="its process exited")
            forced["not_confirmed"] = [n for n in forced["not_confirmed"] if n != "body loop"]
            forced.update(confirmed=not forced["not_confirmed"],
                          seconds=max(r["seconds"] for r in forced["boundaries"] if r["seconds"] is not None))
        return forced
    last = None
    for event in journal.replay("body."):
        if event.type == "greg.body.stop_persisted":
            last = {"at": event.payload["at"], "confirmed": False,
                    "not_confirmed": ["no measured end of this stop is recorded"]}
        elif event.type == "greg.body.stopped" and event.payload.get("stop"):
            last = {"at": event.payload["at"], **event.payload["stop"]}
    return last
