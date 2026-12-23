"""Organ-neutral event transport (FBO §4.9): one interface, swappable stores.

    "Create an organ-neutral event transport interface with local and production
    implementations (in-memory for unit tests; SQLite/file-backed for local
    durability; PostgreSQL outbox/inbox for controlled deployments; optional
    mature broker adapter at scale). Keep the institutional event contract
    independent of the broker."

Before 2026-12-15 the interface itself did not exist — only the ledger-backed
`EventSpine`, which is the institution's *record* of events, not a way for one
organ to hand an event to another and know it was taken. This module is that
missing piece. It is deliberately small:

    publish(event)                 idempotent by event_id
    poll(consumer, limit)          what this consumer has not yet acknowledged
    ack(consumer, event_id)        taken; never redelivered to this consumer
    nack(consumer, event_id, why)  failed; redelivered until max_attempts,
                                   then dead-lettered with the reason kept

Built here: `InMemoryTransport` and `SQLiteTransport`. `events/postgres_transport.py`
adds the PostgreSQL outbox/inbox. **Not built**, and the gap register says so: a
broker adapter. It implements this same Protocol if one is ever needed.

## The contract stays the institution's

A transport carries `events.spine.Event` and nothing else, and it calls
`Event.validate()` before accepting one. A store cannot widen the contract,
drop a field, or rename one: what goes in is what comes out, compared field
for field in the tests. "No message may become authority merely because it came
from a trusted repository" (§4.8) — so nothing here interprets an event, and a
consumer revalidates what it polls.

## What this does not do

It moves facts. It grants nothing, decides nothing, and opens no socket: the
SQLite store is a local file. Delivery to an external party still has exactly
one path, the Consequence Gate.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import closing, contextmanager
from dataclasses import asdict
from typing import Protocol, runtime_checkable

from events.spine import Event

__all__ = ["EventTransport", "InMemoryTransport", "SQLiteTransport",
           "DeadLetter", "DEFAULT_MAX_ATTEMPTS"]

DEFAULT_MAX_ATTEMPTS = 5


class DeadLetter(dict):
    """One event a consumer could not take, with every reason it gave."""


@runtime_checkable
class EventTransport(Protocol):
    def publish(self, event: Event) -> bool: ...
    def poll(self, consumer: str, limit: int = 100) -> list[Event]: ...
    def ack(self, consumer: str, event_id: str) -> None: ...
    def nack(self, consumer: str, event_id: str, reason: str) -> None: ...
    def dead_letters(self, consumer: str) -> list[DeadLetter]: ...


def _encode(event: Event) -> str:
    return json.dumps(asdict(event), sort_keys=True, separators=(",", ":"))


def _decode(blob: str) -> Event:
    return Event(**json.loads(blob))


def _check_consumer(consumer: str) -> None:
    if not consumer or not consumer.strip():
        raise ValueError("a consumer must be named; an anonymous ack is unauditable")


class InMemoryTransport:
    """The unit-test store. Same semantics as SQLite, no durability."""

    def __init__(self, *, max_attempts: int = DEFAULT_MAX_ATTEMPTS):
        self.max_attempts = max_attempts
        self._log: list[Event] = []
        self._ids: set[str] = set()
        self._acked: dict[str, set[str]] = {}
        self._failures: dict[tuple[str, str], list[str]] = {}

    def publish(self, event: Event) -> bool:
        event.validate()
        if event.event_id in self._ids:
            return False
        self._ids.add(event.event_id)
        self._log.append(_decode(_encode(event)))
        return True

    def _settled(self, consumer: str, event_id: str) -> bool:
        return (event_id in self._acked.get(consumer, set())
                or len(self._failures.get((consumer, event_id), ())) >= self.max_attempts)

    def poll(self, consumer: str, limit: int = 100) -> list[Event]:
        _check_consumer(consumer)
        return [_decode(_encode(e)) for e in self._log
                if not self._settled(consumer, e.event_id)][:limit]

    def ack(self, consumer: str, event_id: str) -> None:
        _check_consumer(consumer)
        if event_id not in self._ids:
            raise KeyError(f"cannot ack unknown event {event_id!r}")
        self._acked.setdefault(consumer, set()).add(event_id)

    def nack(self, consumer: str, event_id: str, reason: str) -> None:
        _check_consumer(consumer)
        if event_id not in self._ids:
            raise KeyError(f"cannot nack unknown event {event_id!r}")
        self._failures.setdefault((consumer, event_id), []).append(reason)

    def dead_letters(self, consumer: str) -> list[DeadLetter]:
        return [DeadLetter(event_id=eid, reasons=list(r))
                for (c, eid), r in self._failures.items()
                if c == consumer and len(r) >= self.max_attempts
                and eid not in self._acked.get(consumer, set())]


class SQLiteTransport:
    """File-backed and durable. Every operation is one transaction.

    The JSONL ledger appends without a transaction, so two processes writing at
    once can interleave lines; SQLite serialises writers, and a crash mid-publish
    leaves either the whole event or none of it. Publish is idempotent at the
    storage layer (event_id is the primary key), not merely in process memory —
    the property `EventSpine._seen_ids` lacked until it was rebuilt from the
    ledger in August.
    """

    _SCHEMA = """
    CREATE TABLE IF NOT EXISTS events (
        seq       INTEGER PRIMARY KEY AUTOINCREMENT,
        event_id  TEXT NOT NULL UNIQUE,
        body      TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS acks (
        consumer  TEXT NOT NULL,
        event_id  TEXT NOT NULL,
        PRIMARY KEY (consumer, event_id)
    );
    CREATE TABLE IF NOT EXISTS failures (
        consumer  TEXT NOT NULL,
        event_id  TEXT NOT NULL,
        attempt   INTEGER NOT NULL,
        reason    TEXT NOT NULL,
        PRIMARY KEY (consumer, event_id, attempt)
    );
    """

    def __init__(self, path: str, *, max_attempts: int = DEFAULT_MAX_ATTEMPTS):
        self.path = path
        self.max_attempts = max_attempts
        self._lock = threading.Lock()
        with closing(sqlite3.connect(path, timeout=30)) as db:
            db.executescript(self._SCHEMA)     # executescript commits by itself

    @contextmanager
    def _connect(self):
        """One transaction, then the file handle is closed. sqlite3's own
        context manager commits but leaves the connection open, and with
        autocommit it opened no transaction, so nack's count and insert could
        interleave with another process."""
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except BaseException:
                db.execute("ROLLBACK")
                raise
            db.execute("COMMIT")
        finally:
            db.close()

    def _known(self, db, event_id: str) -> bool:
        return db.execute("SELECT 1 FROM events WHERE event_id=?",
                          (event_id,)).fetchone() is not None

    def publish(self, event: Event) -> bool:
        event.validate()
        with self._lock, self._connect() as db:
            cur = db.execute("INSERT OR IGNORE INTO events(event_id, body) VALUES (?, ?)",
                             (event.event_id, _encode(event)))
            return cur.rowcount == 1

    def poll(self, consumer: str, limit: int = 100) -> list[Event]:
        _check_consumer(consumer)
        with self._connect() as db:
            rows = db.execute(
                """SELECT e.body FROM events e
                   WHERE NOT EXISTS (SELECT 1 FROM acks a
                                     WHERE a.consumer=? AND a.event_id=e.event_id)
                     AND (SELECT COUNT(*) FROM failures f
                          WHERE f.consumer=? AND f.event_id=e.event_id) < ?
                   ORDER BY e.seq LIMIT ?""",
                (consumer, consumer, self.max_attempts, limit)).fetchall()
        return [_decode(body) for (body,) in rows]

    def ack(self, consumer: str, event_id: str) -> None:
        _check_consumer(consumer)
        with self._lock, self._connect() as db:
            if not self._known(db, event_id):
                raise KeyError(f"cannot ack unknown event {event_id!r}")
            db.execute("INSERT OR IGNORE INTO acks VALUES (?, ?)", (consumer, event_id))

    def nack(self, consumer: str, event_id: str, reason: str) -> None:
        _check_consumer(consumer)
        with self._lock, self._connect() as db:
            if not self._known(db, event_id):
                raise KeyError(f"cannot nack unknown event {event_id!r}")
            (n,) = db.execute("SELECT COUNT(*) FROM failures WHERE consumer=? AND event_id=?",
                              (consumer, event_id)).fetchone()
            db.execute("INSERT INTO failures VALUES (?, ?, ?, ?)",
                       (consumer, event_id, n + 1, reason))

    def dead_letters(self, consumer: str) -> list[DeadLetter]:
        with self._connect() as db:
            rows = db.execute(
                """SELECT event_id, GROUP_CONCAT(reason, char(31)) FROM failures
                   WHERE consumer=? AND event_id NOT IN
                         (SELECT event_id FROM acks WHERE consumer=?)
                   GROUP BY event_id HAVING COUNT(*) >= ? ORDER BY MIN(rowid)""",
                (consumer, consumer, self.max_attempts)).fetchall()
        return [DeadLetter(event_id=eid, reasons=reasons.split(chr(31)))
                for eid, reasons in rows]
