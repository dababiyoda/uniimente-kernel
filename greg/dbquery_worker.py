"""The process SQLite runs in for ``db.query`` (greg/dbquery.py), so a hostile file or one endless function call costs
a child the body can kill, never the body.

    python -I -S greg/dbquery_worker.py < request.json

Standard library only: it runs isolated and imports nothing from this repository. The request names the private copy,
the SQL, its arguments and the limits; the answer, or ``{"refused": why}``, is one JSON object on stdout.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import resource
import sqlite3
import sys
import time

MAX_VALUE_BYTES = 4 * 1024 ** 2      # one value, or one row, inside SQLite
MEMORY_BYTES = 256 * 1024 ** 2       # growth of this process's peak memory while the query runs
PROGRESS_OPS = 1000
READING = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_RECURSIVE}
NOT_READING = {"load_extension", "fts3_tokenizer"}


class Refused(Exception):
    """A question that is not answered, and why."""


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
            raise Refused("db.query: two columns have one name; name each with AS")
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
    except (sqlite3.Error, sqlite3.Warning, ValueError, MemoryError) as exc:    # ValueError: text SQLite cannot take
        if getattr(exc, "sqlite_errorcode", None) == sqlite3.SQLITE_AUTH:
            raise Refused(f"db.query only reads: SQLite refused the statement ({exc})") from None
        if not stopped:
            raise Refused(f"db.query: {exc or type(exc).__name__}") from None
    if stopped:
        return {**out, "rows": rows, "complete": False, "stopped": stopped[0]}
    return {**out, "rows": rows, "row_count": len(rows), "complete": True}


def answer(request: dict) -> dict:
    deadline = time.monotonic() + request["remaining"]
    conn = None
    try:
        conn = _connect(Path(request["copy"]), request["logged"])
        return _ask(conn, request["sql"], request["args"], max_rows=request["max_rows"], max_bytes=request["max_bytes"],
                    seconds=request["seconds"], deadline=deadline)
    except sqlite3.Error as exc:
        return {"refused": f"db.query: {exc}"}
    except Refused as exc:
        return {"refused": str(exc)}
    finally:
        if conn is not None:
            conn.close()


if __name__ == "__main__":
    json.dump(answer(json.load(sys.stdin)), sys.stdout)
