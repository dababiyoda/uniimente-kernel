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
so. A process that had already detached completely before the STOP (its parent gone, in a session of its own) is not
the Body's descendant any more: the OS envelope of a confined worker ends it, supervision alone does not see it.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import signal
import sys
import threading
import time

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
    for name in os.listdir("/proc"):
        if name.isdigit():
            try:
                head, tail = Path(f"/proc/{name}/stat").read_text(errors="replace").rsplit(")", 1)
            except (OSError, ValueError):
                continue                                   # it ended while the table was read
            fields = tail.split()
            # A zombie runs nothing, unless only its first thread has ended and others still run.
            if fields[0] not in ("Z", "X") or int(fields[17]) > 1:
                table[int(name)] = (int(fields[1]), int(fields[3]), fields[19], head.split("(", 1)[1])
    return table


def _starters() -> dict[int, int]:
    """child pid -> the thread of this process that started it (Linux keeps that per thread)."""
    out = {}
    for task in Path("/proc/self/task").iterdir():
        try:
            out.update(dict.fromkeys(map(int, (task / "children").read_text().split()), int(task.name)))
        except OSError:
            continue
    return out


def _signal(pid: int, started: str, signum: int) -> None:
    """Signal exactly this process: the pid is held open and its start time read again, so a reused pid is not hit."""
    try:
        fd = os.pidfd_open(pid)
    except OSError:
        return
    try:
        if Path(f"/proc/{pid}/stat").read_text(errors="replace").rsplit(")", 1)[1].split()[19] == started:
            signal.pidfd_send_signal(fd, signum)
    except OSError:
        pass
    finally:
        os.close(fd)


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
        self._labels: dict[int, dict] = {}    # thread -> the dispatch whose adapter it runs
        self._rows: dict[tuple, dict] = {}    # (pid, start time) of a child the Body started -> its row
        self._refused: set = set()
        self._waiting: dict = {}
        self._lock = threading.RLock()
        self._closed = threading.Event()
        table = process_table() or {}
        self._before = {(pid, p[2]) for pid, p in table.items() if p[0] == os.getpid()}
        self._thread = threading.Thread(target=self._watch, name="greg-stop", daemon=True)

    def start(self) -> "StopWatch":
        self._thread.start()
        return self

    def close(self) -> None:
        """End the watch. A body that fails while it stops still ends what it started."""
        if self.arrived is not None and not self.finished:
            self.finish()
        self._closed.set()
        self._thread.join(LIMIT_SECONDS)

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
                    if not self.body._stop_flag():            # it notices a STOP file or a signal itself
                        self._read_waiting_stop()
                    continue
                if self.owns_process and not self.finished \
                        and time.monotonic() - self.arrived >= FORCED_EXIT_SECONDS:
                    self._force_exit()
                with self._lock:
                    self._observe()
                    self._end_running(OWN_STOP_SECONDS)
            except Exception:                 # an unreadable file or table is read again at the next poll
                continue

    def _read_waiting_stop(self) -> None:
        for path in sorted(self.body.layout.inbox.glob("*.json")):
            info = path.stat()
            seen = (path.name, info.st_ino, info.st_mtime_ns)
            if seen in self._refused or time.monotonic() - self._waiting.setdefault(seen, time.monotonic()) \
                    < TURN_SECONDS:
                continue
            if self.body._authenticate_stop(path):
                self.authenticated = True
                self.notice(info.st_ctime, "signed founder BODY_STOP")
                self.body.stop_requested = True
                return
            self._refused.add(seen)           # not a STOP, or not a valid one: the turn reads it and says why

    # -- what runs -----------------------------------------------------------------
    def guard(self, adapter, *, repeatable: bool, **label):
        """``adapter`` with its thread labelled while it runs, and with an unknown outcome when a STOP had to end its
        process: whatever it then reports was cut off. A worker's own UNCERTAIN report stands (it keeps its receipt).
        ``repeatable``: read-only and free, so a cut-off run is simply no observation."""
        def run(params, ctx):
            me, mine = threading.get_native_id(), dict(label)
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
                if outer is None:
                    self._labels.pop(me, None)
                else:
                    self._labels[me] = outer
            why = "founder STOP ended this capability's process before it finished"
            if repeatable:                    # nothing was measured, and nothing can have changed: the host's stop
                raise CapabilityError(why, failure_class="transient")
            raise StopInterrupted(why)
        return run

    def _label(self, thread: int | None) -> dict:
        if thread in self._labels:
            return self._labels[thread]
        name = next((t.name for t in threading.enumerate() if t.native_id == thread), "")
        if name.startswith("greg-build "):
            return {"boundary": "genesis.build", "mission_id": name.split(" ")[1]}
        return {"boundary": "worker.team" if name.startswith("team-") else "body child"}

    def _own_threads(self) -> set[int]:
        return {self._loop_thread, *self._labels, *(t.native_id for t in threading.enumerate()
                                                    if t.name.startswith(("greg-dispatch ", "greg-build ", "team-")))}

    def _observe(self) -> None:
        """Follow every process the Body started and its descendants; note when each is gone (caller holds the lock)."""
        table, now = process_table(), time.monotonic()
        if table is None:
            self.observed = False
            return
        starters = _starters()
        own = None if self.owns_process else self._own_threads()
        children: dict[int, list[int]] = {}
        for pid, (parent, *_) in table.items():
            children.setdefault(parent, []).append(pid)
        for pid in children.get(os.getpid(), ()):
            child = (pid, table[pid][2])
            if child in self._before or child in self._rows or (own is not None and starters.get(pid) not in own):
                continue
            self._rows[child] = {"label": self._label(starters.get(pid)), "program": table[pid][3], "at_stop": False,
                                 "processes": {}}
        for (root, started), row in self._rows.items():
            known = row["processes"]
            todo = [pid for pid, start in [(root, started), *known] if table.get(pid, (0, 0, None))[2] == start]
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
            _signal(pid, started, signum)

    # -- the end -------------------------------------------------------------------
    def loop_ended(self) -> None:
        """The main loop is over: from here on nothing is dispatched."""
        self.loop_end = time.monotonic()

    def finish(self) -> dict:
        """End what still runs, wait for it to be gone, and return the measurement. No dispatch is left to protect."""
        self.notice()
        deadline = time.monotonic() + TERMINATE_SECONDS + CONFIRM_SECONDS
        while True:
            with self._lock:
                self._observe()
                if not self._live() or time.monotonic() >= deadline:
                    self.finished = True
                    return self.record()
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
