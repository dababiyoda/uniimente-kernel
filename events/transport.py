"""Organ-neutral event transport under the existing spine (Final Build Order 4.8, 4.9).

This is NOT a second event bus. ``events.spine.EventSpine`` remains the one
institutional event log; this module only carries spine ``Event`` envelopes
between processes (one spine per organ process). The receiving side hands each
message to ``EventSpine.ingest``, which revalidates the envelope and drops
duplicates, so a message never becomes authority merely because it arrived.

Commodity-first: SQLite (stdlib ``sqlite3``, WAL, one transaction per claim)
provides the durable outbox/inbox. ``MemoryTransport`` serves unit tests. A
PostgreSQL outbox or a mature broker plugs in behind the same three methods.

Delivery semantics, all ledger-independent and observable:
* ``publish`` is idempotent on ``event_id`` (a repeated publish is a no-op);
* ``consume`` is at-least-once per named consumer, with an idempotent inbox:
  an acknowledged message is never handed to that consumer again;
* a handler exception is a failed attempt; after ``max_attempts`` the message
  is dead-lettered with the error preserved, never silently dropped.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Callable, Protocol

from events.spine import Event


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _to_wire(event: Event) -> str:
    return json.dumps(asdict(event), sort_keys=True)


def _from_wire(text: str) -> Event:
    return Event(**json.loads(text)).validate()


class Transport(Protocol):
    def publish(self, event: Event, topic: str) -> bool: ...  # pragma: no cover
    def consume(self, consumer: str, topic: str, handler: Callable[[Event], None],
                *, limit: int = 100) -> dict: ...  # pragma: no cover
    def dead_letters(self, consumer: str) -> list[dict]: ...  # pragma: no cover


class SqliteTransport:
    """Durable outbox/inbox in one SQLite file; safe across processes (WAL)."""

    def __init__(self, path: str, *, max_attempts: int = 3) -> None:
        self.path = path
        self.max_attempts = max_attempts
        self._db = sqlite3.connect(path, timeout=30, isolation_level=None)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS outbox (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id TEXT UNIQUE NOT NULL, topic TEXT NOT NULL,
                body TEXT NOT NULL, published_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS inbox (
                consumer TEXT NOT NULL, event_id TEXT NOT NULL,
                state TEXT NOT NULL CHECK (state IN ('acked','dead')),
                attempts INTEGER NOT NULL, last_error TEXT, at TEXT NOT NULL,
                PRIMARY KEY (consumer, event_id));
            CREATE TABLE IF NOT EXISTS attempts (
                consumer TEXT NOT NULL, event_id TEXT NOT NULL, n INTEGER NOT NULL,
                PRIMARY KEY (consumer, event_id));
        """)

    def publish(self, event: Event, topic: str) -> bool:
        event.validate()
        cur = self._db.execute(
            "INSERT OR IGNORE INTO outbox (event_id, topic, body, published_at) VALUES (?,?,?,?)",
            (event.event_id, topic, _to_wire(event), _now()))
        return cur.rowcount == 1

    def consume(self, consumer: str, topic: str, handler: Callable[[Event], None],
                *, limit: int = 100) -> dict:
        rows = self._db.execute(
            "SELECT o.event_id, o.body FROM outbox o WHERE o.topic = ? AND NOT EXISTS "
            "(SELECT 1 FROM inbox i WHERE i.consumer = ? AND i.event_id = o.event_id) "
            "ORDER BY o.seq LIMIT ?", (topic, consumer, limit)).fetchall()
        acked = failed = dead = 0
        for event_id, body in rows:
            try:
                handler(_from_wire(body))
            except Exception as exc:  # noqa: BLE001 - every failure is recorded, none swallowed
                failed += 1
                self._db.execute("BEGIN IMMEDIATE")
                self._db.execute(
                    "INSERT INTO attempts VALUES (?,?,1) ON CONFLICT(consumer, event_id) "
                    "DO UPDATE SET n = n + 1", (consumer, event_id))
                n = self._db.execute("SELECT n FROM attempts WHERE consumer=? AND event_id=?",
                                     (consumer, event_id)).fetchone()[0]
                if n >= self.max_attempts:
                    self._db.execute("INSERT INTO inbox VALUES (?,?,'dead',?,?,?)",
                                     (consumer, event_id, n, repr(exc), _now()))
                    dead += 1
                self._db.execute("COMMIT")
                continue
            n = (self._db.execute("SELECT n FROM attempts WHERE consumer=? AND event_id=?",
                                  (consumer, event_id)).fetchone() or (0,))[0]
            self._db.execute("INSERT OR IGNORE INTO inbox VALUES (?,?,'acked',?,NULL,?)",
                             (consumer, event_id, n + 1, _now()))
            acked += 1
        return {"acked": acked, "failed_attempts": failed, "dead_lettered": dead}

    def dead_letters(self, consumer: str) -> list[dict]:
        return [{"event_id": e, "attempts": a, "error": err} for e, a, err in self._db.execute(
            "SELECT event_id, attempts, last_error FROM inbox WHERE consumer=? AND state='dead'",
            (consumer,))]

    def close(self) -> None:
        self._db.close()


class MemoryTransport(SqliteTransport):
    """Same semantics, in-memory; for unit tests only."""

    def __init__(self, *, max_attempts: int = 3) -> None:
        super().__init__(":memory:", max_attempts=max_attempts)


def relay_into_spine(transport: Transport, consumer: str, topic: str, spine) -> dict:
    """Deliver transported events into a receiving organ's spine.

    ``EventSpine.ingest`` revalidates every envelope and its inbox drops
    duplicates; transport delivery confers no authority.
    """
    return transport.consume(consumer, topic, spine.ingest)
