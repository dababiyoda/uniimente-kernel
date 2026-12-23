"""A queryable, disposable view of the ledger (FBO §4.6 materialized views).

SQLite with indexes, filled from the chain. The ledger stays the only record:
the view can be deleted at any time, and one that disagrees with the chain is
rebuilt, never trusted.
"""
from __future__ import annotations

import json
import sqlite3

__all__ = ["LedgerView"]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS records (
    seq INTEGER PRIMARY KEY, hash TEXT NOT NULL, ts TEXT NOT NULL,
    record_type TEXT NOT NULL, event_type TEXT, action_id TEXT, payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS by_type   ON records(record_type, event_type);
CREATE INDEX IF NOT EXISTS by_action ON records(action_id);
"""


class LedgerView:
    def __init__(self, path: str = ":memory:"):
        self._db = sqlite3.connect(path)
        self._db.executescript(_SCHEMA)

    def close(self) -> None:
        self._db.close()

    def refresh(self, ledger) -> dict:
        """Add new records. Returns {"added": n, "rebuilt": bool}."""
        held = self._db.execute("SELECT seq, hash FROM records ORDER BY seq").fetchall()
        rebuilt = held != [(r.seq, r.hash) for r in ledger.records[:len(held)]]
        with self._db:
            if rebuilt:
                self._db.execute("DELETE FROM records")
                held = []
            new = ledger.records[len(held):]
            self._db.executemany(
                "INSERT INTO records VALUES (?,?,?,?,?,?,?)",
                [(r.seq, r.hash, r.ts_utc, r.record_type, r.payload.get("type"),
                  r.payload.get("action_id"), json.dumps(r.payload, sort_keys=True))
                 for r in new])
        return {"added": len(new), "rebuilt": rebuilt}

    def query(self, sql: str, params: tuple = ()) -> list[tuple]:
        """Read-only SQL over `records`."""
        self._db.execute("PRAGMA query_only=ON")
        try:
            return self._db.execute(sql, params).fetchall()
        finally:
            self._db.execute("PRAGMA query_only=OFF")
