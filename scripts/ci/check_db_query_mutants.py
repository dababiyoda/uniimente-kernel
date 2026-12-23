"""Each safeguard of db.query (greg/dbquery.py, greg/dbquery_worker.py) must fail its unit tests when removed.

    python scripts/ci/check_db_query_mutants.py

Mutants are applied in a scratch copy of the repository, never to the working tree. A mutant is caught only when
tests/unit/test_greg_db_query.py reports a FAILED test. Exit status 1 if any mutant survives or no longer applies.
"""
from pathlib import Path

from mutation_harness import run  # scripts/ci/mutation_harness.py: the shared loop

ROOT = Path(__file__).resolve().parents[2]
QUERY = "greg/dbquery.py"
WORKER = "greg/dbquery_worker.py"
APPRAISAL = "greg/appraisal.py"
CORRECTIONS = "greg/corrections.py"
TESTS = "tests/unit/test_greg_db_query.py"
MUTANTS = [
    # which file, and which state of it
    (QUERY, "a path outside the roots is read", 'path = _inside(Path(params["path"]), roots)',
     'path = Path(params["path"]).resolve()'),
    (QUERY, "a link swapped in is followed", "os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW", "os.O_RDONLY | os.O_NONBLOCK"),
    (QUERY, "a FIFO is read as a file", "if not stat.S_ISREG(os.fstat(fd).st_mode):", "if False:"),
    (QUERY, "a log outside the roots is read", "            _inside(beside, roots)", "            pass"),
    (QUERY, "a file that is no database reaches SQLite", "if head != MAGIC:", "if False:"),
    (QUERY, "a missing file is a failed read", "if not _looked_at(path, Path.exists):", "if False:"),
    (QUERY, "an unfinished transaction is read", "== JOURNAL_MAGIC:", "== b'':"),
    (QUERY, "a finished journal is refused", "== JOURNAL_MAGIC:", "!= b'':"),
    (QUERY, "a file changed during the copy is answered from", "if _states(files) != before:", "if False:"),
    (QUERY, "a change during the copy counts against the capability",
     'at the next observation",\n                              failure_class="transient")', 'at the next observation")'),
    (QUERY, "the write-ahead log is not copied", "if before[1] is not None:\n        logged",
     "if False:\n        logged"),
    (WORKER, "the copied log is skipped", '("" if logged else "&immutable=1")', '"&immutable=1"'),
    (QUERY, "the snapshot does not say the log was read", '"snapshot": "the file and what was committed in its write-ahead log"',
     '"snapshot": "the file"'),
    (QUERY, "the size ceiling is ignored", "if size > room:", "if False:"),
    (QUERY, "the copy ignores the time limit", "            if time.monotonic() > deadline:\n                raise",
     "            if False:\n                raise"),
    (QUERY, "a further comment doubles the time of a refusal", r"/\*(?:[^*]|\*(?!/))*\*/)*(?:select", r"/\*[\s\S]*?\*/)*(?:select"),
    # the process SQLite runs in
    (QUERY, "a read that outlasts its time is not killed", 'timeout=max(request["remaining"], 0) + GRACE_SECONDS',
     "timeout=600"),
    (QUERY, "founder STOP does not reach the read", "stop_check=ctx.stop_check", "stop_check=None"),
    (QUERY, "a stopped read is not transient", 'read: {exc}",\n                              failure_class="transient")',
     'read: {exc}")'),
    (QUERY, "a dead reader answers", "    if done.returncode:", "    if False:"),
    (QUERY, "a refusal is an answer", '    if "refused" in answer:', "    if False:"),
    (WORKER, "text SQLite cannot take ends the reader", "sqlite3.Warning, ValueError, MemoryError)",
     "sqlite3.Warning, MemoryError)"),
    # only reading
    (QUERY, "a statement that is no SELECT is run", " or not SELECTS.match(sql)", ""),
    (QUERY, "sql of any length is run", " or len(sql) > MAX_SQL_CHARS", ""),
    (WORKER, "the authorizer is not installed", "    conn.set_authorizer(_only_reading)\n", ""),
    (WORKER, "the authorizer allows everything", "    return sqlite3.SQLITE_DENY", "    return sqlite3.SQLITE_OK"),
    (WORKER, "an extension may be loaded", " and str(second).lower() not in NOT_READING", ""),
    (WORKER, "the connection can write", "?mode=ro", "?mode=rw"),
    (WORKER, "sorting writes files", "temp_store=MEMORY", "temp_store=FILE"),
    # arguments
    (QUERY, "a boolean or an object is bound", "or (type(value) is int and -2 ** 63",
     "or (isinstance(value, int) and -2 ** 63"),
    (QUERY, "a number over 64 bits is bound", "-2 ** 63 <= value < 2 ** 63", "True"),
    (QUERY, "NaN is bound as NULL", "type(value) is float and math.isfinite(value)", "type(value) is float"),
    (QUERY, "args of any shape are taken", "if not isinstance(args, list) or len(args) > MAX_ARGS:", "if False:"),
    # limits, stated
    (QUERY, "a limit may be a boolean, zero or huge", "if type(value) is not int or not 0 < value <= most:", "if False:"),
    (QUERY, "a time limit may be NaN, a boolean or huge",
     "if type(seconds) not in (int, float) or not 0 < seconds <= MAX_SECONDS:", "if False:"),
    (WORKER, "the row limit is ignored", "if len(rows) == max_rows:", "if False:"),
    (WORKER, "the byte limit is ignored", "elif size > max_bytes:", "elif False:"),
    (WORKER, "the time limit is ignored", "        if time.monotonic() > deadline:\n            stopped",
     "        if False:\n            stopped"),
    (WORKER, "the memory limit is ignored", "elif _peak_memory() > ceiling:", "elif False:"),
    (WORKER, "one value may be any size", "        conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_VALUE_BYTES)\n", ""),
    (WORKER, "a cut answer is called complete", '"rows": rows, "complete": False,', '"rows": rows, "complete": True,'),
    (WORKER, "a cut answer states a row count", '"rows": rows, "complete": False,',
     '"rows": rows, "row_count": len(rows), "complete": False,'),
    (QUERY, "a cut answer vouches for nothing it read whole", '    if not answer["complete"]:', "    if False:"),
    # what a row says
    (WORKER, "a blob is not described", "if isinstance(value, bytes):", "if False:"),
    (WORKER, "an infinity is returned as a number", "if isinstance(value, float) and not math.isfinite(value):", "if False:"),
    (WORKER, "unreadable text is not described", "        conn.text_factory = _text\n", ""),
    (WORKER, "two columns of one name lose one", "if len(set(names)) != len(names):", "if False:"),
    (QUERY, "rows are not marked untrusted", '"trust": "untrusted-external-data",', '"trust": "local",'),
    (QUERY, "the private copy is kept", 'tempfile.TemporaryDirectory(prefix="greg-db-")',
     '__import__("contextlib").nullcontext(tempfile.mkdtemp(prefix="greg-db-"))'),
    # the callers
    (APPRAISAL, "the appraiser does not read the database again", '                "db.query"}', '                }'),
    (CORRECTIONS, "the log is not named", '        if "wal_bytes" in output:', "        if False:"),
    (CORRECTIONS, "a change in the log alone is not seen", " or _log_moved(src, other):", ":"),
    (CORRECTIONS, "an instrument that never saw the log contradicts it", '"log" in src and "log" in other and src["log"] != other["log"]',
     'src.get("log") != other.get("log")'),
    (CORRECTIONS, "another log's rows are a failed replication", ' and not _log_moved(src, later["source"])):', "):"),
    (CORRECTIONS, "a reading blind to the log confirms its rows",
     '\n                    and x["source"].get("log") == r["source"].get("log")]', "]"),
]


def main() -> int:
    return run(MUTANTS, TESTS, prefix="db-query-mutants-", root=ROOT)


if __name__ == "__main__":
    raise SystemExit(main())
