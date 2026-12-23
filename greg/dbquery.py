"""``db.query``: one read-only SELECT over a SQLite file the founder named (directive of 2026-10-28, section 2:
databases).

The founder's file is never opened by SQLite. Its bytes, and those of its write-ahead log when it has one, are copied
into a private directory while they are digested, and the query runs on the copy. So nothing is created or locked beside
the founder's file, the digests are of exactly the bytes that answered, and rows committed only to the log are read, not
silently missed (``immutable=1`` on the original would skip them). Files that changed during the copy, and a rollback
journal that says a transaction is under way or was interrupted, are refused: neither holds one committed state.

On the copy: a read-only connection, an authorizer that allows reading only, one statement, bound arguments, and limits
on rows, bytes, time, memory and the size of one value. An answer a limit cut says so (``complete: false``,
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
import resource
import sqlite3
import stat
import sys
import tempfile
import time

from greg.capabilities import MAX_READ_BYTES, CapabilityError, InvocationContext, _inside

MAGIC = b"SQLite format 3\x00"
JOURNAL_MAGIC = bytes.fromhex("d9d505f920a163d7")   # in a journal's header only while it could still be rolled back
CHUNK_BYTES = 1024 * 1024
MAX_FILE_BYTES = 256 * 1024 ** 2     # the database and its write-ahead log together
MAX_SQL_CHARS = 16 * 1024
MAX_ARGS = 100
MAX_ROWS = 500                       # under the 1000 items a receipt keeps of a list
MAX_SECONDS = 20.0
MAX_VALUE_BYTES = 4 * 1024 ** 2      # one value, or one row, inside SQLite
MEMORY_BYTES = 256 * 1024 ** 2       # growth of this process's peak memory while the query runs
PROGRESS_OPS = 1000
READING = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_RECURSIVE}
NOT_READING = {"load_extension", "fts3_tokenizer"}
# A statement that asks for rows, after any comments. EXPLAIN and PRAGMA are not questions about the data.
SELECTS = re.compile(r"(?:\s|--[^\n]*(?:\n|\Z)|/\*.*?\*/)*(?:select|with|values)\b", re.IGNORECASE | re.DOTALL)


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


def _connect(copy: Path, logged: bool) -> sqlite3.Connection:
    # immutable skips the log, so it is only for a copy without one
    conn = sqlite3.connect(f"{copy.as_uri()}?mode=ro" + ("" if logged else "&immutable=1"), uri=True,
                           isolation_level=None)
    try:
        conn.execute("PRAGMA temp_store=MEMORY")       # sorting writes no file; its memory is watched below
        conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_VALUE_BYTES)
        conn.text_factory = _text
    except BaseException:
        conn.close()
        raise
    return conn


def _only_reading(action, first, second, database, source) -> int:
    if action in READING or (action == sqlite3.SQLITE_FUNCTION and str(second).lower() not in NOT_READING):
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def _peak_memory() -> int:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak if sys.platform == "darwin" else peak * 1024


def _text(data: bytes):
    try:
        return data.decode()
    except UnicodeDecodeError as exc:       # never decoded with replacements: that is not what the file holds
        return {"type": "text", "unreadable": f"not valid UTF-8 at byte {exc.start}", "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest()}


def _value(value):
    if isinstance(value, bytes):
        return {"type": "blob", "bytes": len(value), "sha256": hashlib.sha256(value).hexdigest()}
    if isinstance(value, float) and not math.isfinite(value):
        return {"non_finite": "NaN" if value != value else "Infinity" if value > 0 else "-Infinity"}
    return value                            # the marker above is the one receipts use (greg.authority.bounded)


def _ask(conn, sql: str, args: list, *, max_rows: int, max_bytes: int, seconds: float, deadline: float) -> dict:
    """The rows, whole ones only, and the limit that cut them, if one did."""
    ceiling, stopped = _peak_memory() + MEMORY_BYTES, []

    def watch():
        if time.monotonic() > deadline:
            stopped.append(f"time limit: {seconds:g} seconds")
        elif _peak_memory() > ceiling:
            stopped.append(f"memory limit: {MEMORY_BYTES} bytes")
        return bool(stopped)

    out, rows, size = {}, [], 0
    conn.set_authorizer(_only_reading)
    conn.set_progress_handler(watch, PROGRESS_OPS)
    try:
        cursor = conn.execute(sql, args)
        names = [column[0] for column in cursor.description or ()]
        if len(set(names)) != len(names):
            raise CapabilityError("db.query: two columns have one name; name each with AS")
        out["columns"] = names
        for raw in cursor:
            row = {name: _value(value) for name, value in zip(names, raw)}
            size += len(json.dumps(row))
            if len(rows) == max_rows:
                stopped.append(f"row limit: the first {max_rows} rows")
            elif size > max_bytes:
                stopped.append(f"byte limit: the first {len(rows)} rows, under {max_bytes} bytes")
            if stopped:
                break
            rows.append(row)
    except (sqlite3.Error, sqlite3.Warning, UnicodeDecodeError) as exc:
        if getattr(exc, "sqlite_errorcode", None) == sqlite3.SQLITE_AUTH:
            raise CapabilityError(f"db.query only reads: SQLite refused the statement ({exc})") from None
        if not stopped:
            raise CapabilityError(f"db.query: {exc}") from None
    if stopped:
        return {**out, "rows": rows, "complete": False, "stopped": stopped[0]}
    return {**out, "rows": rows, "row_count": len(rows), "complete": True}


def db_query(params, ctx: InvocationContext) -> dict:
    roots = tuple(ctx.read_roots) + (ctx.workspace,)
    path = _inside(Path(params["path"]), roots)
    sql, args = _question(params)
    max_rows = _whole(params, "max_rows", 100, MAX_ROWS)
    max_bytes = _whole(params, "max_bytes", MAX_READ_BYTES, MAX_READ_BYTES)
    seconds = params.get("max_seconds", MAX_SECONDS)
    if type(seconds) not in (int, float) or not 0 < seconds <= MAX_SECONDS:
        raise CapabilityError(f"db.query: max_seconds must be a number over 0 and at most {MAX_SECONDS:g}")
    if not path.exists():        # absence is a measurement of the world, as for fs.read
        return {"path": str(path), "exists": False}
    deadline = time.monotonic() + seconds
    with tempfile.TemporaryDirectory(prefix="greg-db-") as folder:
        read = {"path": str(path), "exists": True, "trust": "untrusted-external-data",
                **_snapshot(path, roots, Path(folder), deadline)}
        conn = _connect(Path(folder) / "snapshot.db", bool(read["wal_bytes"]))
        try:
            answer = _ask(conn, sql, args, max_rows=max_rows, max_bytes=max_bytes, seconds=seconds, deadline=deadline)
        finally:
            conn.close()
    if not answer["complete"]:
        read["decided"] = sorted([*read, "stopped"] + ["columns"] * ("columns" in answer))
    return {**read, **answer}
