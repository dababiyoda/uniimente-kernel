"""``db.query``: one read-only SELECT over a SQLite file the founder named (directive of 2026-10-28, section 2:
databases).

The founder's file is never opened by SQLite. Its bytes, and those of its write-ahead log when it has one, are copied
into a private directory while they are digested, and the query runs on the copy. So nothing is created or locked beside
the founder's file, the digests are of exactly the bytes that answered, and rows committed only to the log are read, not
silently missed (``immutable=1`` on the original would skip them). Files that changed during the copy, and a rollback
journal that says a transaction is under way or was interrupted, are refused: neither holds one committed state.

On the copy, in a child process without network that is killed when it outlasts its time (greg/dbquery_worker.py): a
read-only connection, an authorizer that allows reading only, one statement, bound arguments, and limits on rows, bytes,
time, memory and the size of one value. An answer a limit cut says so (``complete: false``,
``stopped``) and then decides only what more rows could not undo (greg.missions.judge). Rows are data someone else may
have written: they are returned with ``trust`` and never read as instructions.
"""
from __future__ import annotations

import errno
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time

from greg.capabilities import MAX_READ_BYTES, CapabilityError, InvocationContext, _inside, _looked_at, run_isolated
from greg.workers import WorkerError

MAGIC = b"SQLite format 3\x00"
JOURNAL_MAGIC = bytes.fromhex("d9d505f920a163d7")   # in a journal's header only while it could still be rolled back
CHUNK_BYTES = 1024 * 1024
MAX_FILE_BYTES = 256 * 1024 ** 2     # the database and its write-ahead log together
MAX_SQL_CHARS = 16 * 1024
MAX_ARGS = 100
MAX_ROWS = 500                       # under the 1000 items a receipt keeps of a list
MAX_SECONDS = 20.0
GRACE_SECONDS = 2.0                  # for the child to start, and to stop itself at its limit, before it is killed
WORKER = Path(__file__).with_name("dbquery_worker.py")
# A statement that asks for rows, after any comments. EXPLAIN and PRAGMA are not questions about the data. A comment is
# read one way only: with ``/\*.*?\*/`` each further comment doubled the time a refusal took.
SELECTS = re.compile(r"(?:\s|--[^\n]*(?:\n|\Z)|/\*(?:[^*]|\*(?!/))*\*/)*(?:select|with|values)\b", re.IGNORECASE)


def _whole(params, name: str, default: int, most: int) -> int:
    value = params.get(name, default)
    if type(value) is not int or not 0 < value <= most:
        raise CapabilityError(f"db.query: {name} must be a whole number from 1 to {most}")
    return value


def _question(params) -> tuple[str, list]:
    sql, args = params.get("sql"), params.get("args", [])
    if not isinstance(sql, str) or len(sql) > MAX_SQL_CHARS or not SELECTS.match(sql):
        raise CapabilityError(f"db.query: sql must be one SELECT of at most {MAX_SQL_CHARS} characters")
    if not isinstance(args, list) or len(args) > MAX_ARGS:
        raise CapabilityError(f"db.query: args must be a list of at most {MAX_ARGS} values, one for each ?")
    for value in args:
        # SQLite has no booleans and stores NaN as NULL, so either would ask a question other than the signed one
        if not (value is None or type(value) is str or (type(value) is int and -2 ** 63 <= value < 2 ** 63)
                or (type(value) is float and math.isfinite(value))):
            raise CapabilityError(f"db.query: argument {value!r:.60} is not text, null, a 64-bit whole number or a "
                                  "finite number")
    return sql, args


def _open(path: Path) -> int:
    try:   # a FIFO swapped in never blocks; a link swapped in after the roots were checked is not followed
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise CapabilityError(f"{path.name} is a link; the file it names is not followed") from None
        raise
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise CapabilityError(f"{path.name} is not a regular file")
    return fd


def _copy(source: Path, copy: Path, room: int, deadline: float) -> tuple[int, str, bytes]:
    """Copy ``source``, at most ``room`` bytes: its size, digest and first bytes."""
    digest, size, head = hashlib.sha256(), 0, b""
    with open(_open(source), "rb") as stream, copy.open("xb") as out:
        while chunk := stream.read(CHUNK_BYTES):
            head, size = head or chunk[:16], size + len(chunk)
            if size > room:
                raise CapabilityError(f"db.query reads a database of at most {MAX_FILE_BYTES} bytes, its write-ahead "
                                      "log included")
            if time.monotonic() > deadline:
                raise CapabilityError(f"db.query: time limit reached while copying {source.name}",
                                      failure_class="budget_exceeded")
            digest.update(chunk)
            out.write(chunk)
    return size, digest.hexdigest(), head


def _states(paths) -> list:
    """What tells one state of each file from another; None for a file that is not there."""
    found = []
    for path in paths:
        try:
            s = os.lstat(path)
        except FileNotFoundError:
            found.append(None)
        else:
            found.append((s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns))
    return found


def _snapshot(path: Path, roots, folder: Path, deadline: float) -> dict:
    """Copy one committed state of the database at ``path`` into ``folder``, and say which."""
    wal, journal = (path.with_name(path.name + end) for end in ("-wal", "-journal"))
    files = (path, wal, journal)
    before = _states(files)
    for beside, state in zip(files[1:], before[1:]):
        if state is not None:
            _inside(beside, roots)              # a read root can be the one file: its log is then outside it
    if before[2] is not None:
        with open(_open(journal), "rb") as stream:
            if stream.read(len(JOURNAL_MAGIC)) == JOURNAL_MAGIC:
                raise CapabilityError(f"{journal.name}: a transaction on {path.name} is under way or was interrupted, "
                                      "so the file holds no committed state; the application that owns it must finish "
                                      "or recover it", failure_class="transient")
    size, digest, head = _copy(path, folder / "snapshot.db", MAX_FILE_BYTES, deadline)
    if head != MAGIC:
        raise CapabilityError(f"{path.name} is not a SQLite database: it does not begin with SQLite's header")
    out = {"size": size, "sha256": digest, "wal_bytes": 0, "snapshot": "the file; it had no write-ahead log"}
    if before[1] is not None:
        logged, log_digest, _ = _copy(wal, folder / "snapshot.db-wal", MAX_FILE_BYTES - size, deadline)
        if logged:
            out |= {"wal_bytes": logged, "wal_sha256": log_digest,
                    "snapshot": "the file and what was committed in its write-ahead log"}
        else:
            (folder / "snapshot.db-wal").unlink()
    if _states(files) != before:
        raise CapabilityError(f"{path.name} changed while it was read; it is read again at the next observation",
                              failure_class="transient")
    return out


def _ask(folder: Path, request: dict, ctx: InvocationContext) -> dict:
    """The answer of a child process over the copy. SQLite looks at no limit inside one function call, so a child that
    outlasts its time is killed and the answer is cut by the time limit, with no rows."""
    try:
        done = run_isolated([sys.executable, "-I", "-S", str(WORKER)], cwd=folder, input_bytes=json.dumps(request).encode(),
                            timeout=max(request["remaining"], 0) + GRACE_SECONDS, stop_check=ctx.stop_check)
    except subprocess.TimeoutExpired:
        return {"rows": [], "complete": False, "stopped": f"time limit: {request['seconds']:g} seconds"}
    except WorkerError as exc:
        raise CapabilityError(f"db.query: founder STOP or its supervisor ended the read: {exc}",
                              failure_class="transient") from None
    if done.returncode:
        raise CapabilityError(f"db.query: the process reading the database stopped (exit {done.returncode}); no answer")
    answer = json.loads(done.stdout)
    if "refused" in answer:
        raise CapabilityError(answer["refused"])
    return answer


def db_query(params, ctx: InvocationContext) -> dict:
    roots = tuple(ctx.read_roots) + (ctx.workspace,)
    path = _inside(Path(params["path"]), roots)
    sql, args = _question(params)
    max_rows = _whole(params, "max_rows", 100, MAX_ROWS)
    max_bytes = _whole(params, "max_bytes", MAX_READ_BYTES, MAX_READ_BYTES)
    seconds = params.get("max_seconds", MAX_SECONDS)
    if type(seconds) not in (int, float) or not 0 < seconds <= MAX_SECONDS:
        raise CapabilityError(f"db.query: max_seconds must be a number over 0 and at most {MAX_SECONDS:g}")
    if not _looked_at(path, Path.exists):        # absence is a measurement of the world, as for fs.read
        return {"path": str(path), "exists": False}
    deadline = time.monotonic() + seconds
    with tempfile.TemporaryDirectory(prefix="greg-db-") as folder:
        read = {"path": str(path), "exists": True, "trust": "untrusted-external-data",
                **_snapshot(path, roots, Path(folder), deadline)}
        answer = _ask(Path(folder), {"copy": str(Path(folder).resolve() / "snapshot.db"), "logged": bool(read["wal_bytes"]),
                                     "sql": sql, "args": args, "max_rows": max_rows, "max_bytes": max_bytes,
                                     "seconds": seconds, "remaining": deadline - time.monotonic()}, ctx)
    if not answer["complete"]:
        read["decided"] = sorted([*read, "stopped"] + ["columns"] * ("columns" in answer))
    return {**read, **answer}
