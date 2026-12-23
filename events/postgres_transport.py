"""PostgreSQL outbox/inbox store for controlled deployments (FBO §4.9).

Same `EventTransport` contract and same semantics as the SQLite store; the
shared suite runs both. The caller supplies `connect`, a function returning a
psycopg 3 connection, so credentials never pass through this module and the
kernel gains no hard dependency. Nothing in the repository configures one:
pointing this at a real server is a deployment decision.
"""
from __future__ import annotations

from typing import Callable

from events.spine import Event
from events.transport import (DEFAULT_MAX_ATTEMPTS, DeadLetter, _check_consumer,
                              _decode, _encode)

__all__ = ["PostgresTransport", "SCHEMA"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS uniimente_events (
    seq       BIGSERIAL PRIMARY KEY,
    event_id  TEXT NOT NULL UNIQUE,
    body      TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS uniimente_acks (
    consumer  TEXT NOT NULL,
    event_id  TEXT NOT NULL REFERENCES uniimente_events(event_id),
    PRIMARY KEY (consumer, event_id)
);
CREATE TABLE IF NOT EXISTS uniimente_failures (
    consumer  TEXT NOT NULL,
    event_id  TEXT NOT NULL REFERENCES uniimente_events(event_id),
    attempt   INTEGER NOT NULL,
    reason    TEXT NOT NULL,
    PRIMARY KEY (consumer, event_id, attempt)
);
"""


class PostgresTransport:
    def __init__(self, connect: Callable, *, max_attempts: int = DEFAULT_MAX_ATTEMPTS):
        self._connect = connect          # psycopg: `with` commits and closes
        self.max_attempts = max_attempts
        with self._connect() as db:
            # Concurrent CREATE ... IF NOT EXISTS can still collide; serialise it.
            db.execute("SELECT pg_advisory_xact_lock(hashtext('uniimente_transport'))")
            db.execute(SCHEMA)

    def publish(self, event: Event) -> bool:
        event.validate()
        with self._connect() as db:
            return db.execute(
                "INSERT INTO uniimente_events(event_id, body) VALUES (%s, %s) "
                "ON CONFLICT (event_id) DO NOTHING",
                (event.event_id, _encode(event))).rowcount == 1

    def poll(self, consumer: str, limit: int = 100) -> list[Event]:
        """Selected by acknowledgement, not by a sequence cursor: two publishers
        can commit out of sequence order, and a cursor would skip the later one."""
        _check_consumer(consumer)
        with self._connect() as db:
            rows = db.execute(
                """SELECT e.body FROM uniimente_events e
                   WHERE NOT EXISTS (SELECT 1 FROM uniimente_acks a
                                     WHERE a.consumer=%s AND a.event_id=e.event_id)
                     AND (SELECT COUNT(*) FROM uniimente_failures f
                          WHERE f.consumer=%s AND f.event_id=e.event_id) < %s
                   ORDER BY e.seq LIMIT %s""",
                (consumer, consumer, self.max_attempts, limit)).fetchall()
        return [_decode(body) for (body,) in rows]

    @staticmethod
    def _lock_known(db, verb: str, event_id: str) -> None:
        # Locks the event row, so two consumers failing at once number their
        # attempts in turn instead of colliding.
        if db.execute("SELECT 1 FROM uniimente_events WHERE event_id=%s FOR UPDATE",
                      (event_id,)).fetchone() is None:
            raise KeyError(f"cannot {verb} unknown event {event_id!r}")

    def ack(self, consumer: str, event_id: str) -> None:
        _check_consumer(consumer)
        with self._connect() as db:
            self._lock_known(db, "ack", event_id)
            db.execute("INSERT INTO uniimente_acks VALUES (%s, %s) ON CONFLICT DO NOTHING",
                       (consumer, event_id))

    def nack(self, consumer: str, event_id: str, reason: str) -> None:
        _check_consumer(consumer)
        with self._connect() as db:
            self._lock_known(db, "nack", event_id)
            db.execute(
                """INSERT INTO uniimente_failures
                   SELECT %s, %s, COUNT(*) + 1, %s FROM uniimente_failures
                   WHERE consumer=%s AND event_id=%s""",
                (consumer, event_id, reason, consumer, event_id))

    def dead_letters(self, consumer: str) -> list[DeadLetter]:
        with self._connect() as db:
            rows = db.execute(
                """SELECT f.event_id, array_agg(f.reason ORDER BY f.attempt)
                   FROM uniimente_failures f JOIN uniimente_events e USING (event_id)
                   WHERE f.consumer=%s AND NOT EXISTS
                         (SELECT 1 FROM uniimente_acks a
                          WHERE a.consumer=f.consumer AND a.event_id=f.event_id)
                   GROUP BY f.event_id, e.seq HAVING COUNT(*) >= %s ORDER BY e.seq""",
                (consumer, self.max_attempts)).fetchall()
        return [DeadLetter(event_id=eid, reasons=list(reasons)) for eid, reasons in rows]
