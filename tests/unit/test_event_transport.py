"""The organ-neutral transport (FBO §4.9), attacked against every store at once.

Each test runs on InMemoryTransport AND SQLiteTransport. Two implementations
behind one interface are only interchangeable if they agree on every case, so
the cases are written once and the stores are the parameter.
"""
from __future__ import annotations

import ast
import inspect
import multiprocessing
import os
import threading

import pytest

from events import transport as transport_module
from events.spine import Event, EventError
from events.postgres_transport import PostgresTransport
from events.transport import (EventTransport, InMemoryTransport,
                              SQLiteTransport)

PEER = "spiffe://uniimente.internal/organ/daleobanks"


def _event(event_id: str | None = None, **kw) -> Event:
    base = dict(type="bridge.opportunity_signal_received", source=PEER,
                actor=PEER, payload={"packet_id": "OPP-1", "n": [1, 2]},
                legal_principal="Alfonso Lopez", causal_parent="parent-1",
                policy_version="1.0.0")
    base.update(kw)
    event = Event(**base)
    if event_id:
        event.event_id = event_id
    return event


@pytest.fixture(params=["memory", "sqlite", "postgres"])
def store(request, tmp_path):
    if request.param == "postgres":
        return PostgresTransport(request.getfixturevalue("postgres"), max_attempts=3)
    if request.param == "memory":
        return InMemoryTransport(max_attempts=3)
    return SQLiteTransport(str(tmp_path / "transport.db"), max_attempts=3)


# ------------------------------------------------------------------- contract
def test_both_stores_satisfy_the_interface(store):
    assert isinstance(store, EventTransport)


def test_the_event_comes_out_exactly_as_it_went_in(store):
    """The contract stays the institution's; a store may not reshape it."""
    sent = _event()
    store.publish(sent)
    (got,) = store.poll("wmi")
    assert got == sent
    assert got is not sent, "a consumer must not share mutable state with the store"


def test_an_invalid_event_is_refused_at_the_door(store):
    with pytest.raises(EventError):
        store.publish(_event(legal_principal="UNIIMENTE"))
    assert store.poll("wmi") == []


# -------------------------------------------------------------- idempotency
def test_publish_is_idempotent_by_event_id(store):
    assert store.publish(_event("E-1")) is True
    assert store.publish(_event("E-1")) is False
    assert [e.event_id for e in store.poll("wmi")] == ["E-1"]


def test_order_is_publication_order(store):
    for i in range(5):
        store.publish(_event(f"E-{i}"))
    assert [e.event_id for e in store.poll("wmi")] == [f"E-{i}" for i in range(5)]


# ---------------------------------------------------------- per-consumer acks
def test_an_acked_event_is_not_redelivered_to_that_consumer(store):
    store.publish(_event("E-1"))
    store.ack("wmi", "E-1")
    assert store.poll("wmi") == []


def test_consumers_are_independent(store):
    """One organ taking an event does not take it from another."""
    store.publish(_event("E-1"))
    store.ack("wmi", "E-1")
    assert [e.event_id for e in store.poll("daleobanks")] == ["E-1"]


def test_acking_an_unknown_event_is_an_error_not_a_noop(store):
    with pytest.raises(KeyError):
        store.ack("wmi", "never-published")


def test_an_anonymous_consumer_is_refused(store):
    with pytest.raises(ValueError, match="must be named"):
        store.poll("  ")


# ------------------------------------------------------------- dead letters
def test_a_failed_event_is_redelivered_until_max_attempts(store):
    store.publish(_event("E-1"))
    for attempt in range(2):
        store.nack("wmi", "E-1", f"failure {attempt}")
        assert [e.event_id for e in store.poll("wmi")] == ["E-1"]
    store.nack("wmi", "E-1", "failure 2")
    assert store.poll("wmi") == []


def test_a_dead_letter_keeps_every_reason(store):
    """Negative evidence is kept, not summarised into a count."""
    store.publish(_event("E-1"))
    for why in ("timeout", "schema rejected", "peer refused"):
        store.nack("wmi", "E-1", why)
    (dead,) = store.dead_letters("wmi")
    assert dead["event_id"] == "E-1"
    assert dead["reasons"] == ["timeout", "schema rejected", "peer refused"]


def test_an_ack_after_failures_clears_the_dead_letter(store):
    store.publish(_event("E-1"))
    for _ in range(3):
        store.nack("wmi", "E-1", "x")
    store.ack("wmi", "E-1")
    assert store.dead_letters("wmi") == []


# ----------------------------------------------------------------- durability
def test_sqlite_survives_a_restart(tmp_path):
    path = str(tmp_path / "t.db")
    first = SQLiteTransport(path)
    first.publish(_event("E-1"))
    first.publish(_event("E-2"))
    first.ack("wmi", "E-1")
    del first

    second = SQLiteTransport(path)
    assert [e.event_id for e in second.poll("wmi")] == ["E-2"]
    assert second.publish(_event("E-1")) is False, "idempotency survives restart"


def _publish_same(path: str) -> None:
    SQLiteTransport(path).publish(_event("RACE"))


def test_two_processes_publishing_the_same_event_store_it_once(tmp_path):
    """Idempotency at the storage layer, not in one process's memory."""
    path = str(tmp_path / "t.db")
    SQLiteTransport(path)
    ctx = multiprocessing.get_context("spawn")
    procs = [ctx.Process(target=_publish_same, args=(path,)) for _ in range(4)]
    for p in procs:
        p.start()
    for p in procs:
        p.join(30)
        assert p.exitcode == 0
    assert [e.event_id for e in SQLiteTransport(path).poll("wmi")] == ["RACE"]


# ------------------------------------------------------------- no reach out
def test_the_transport_opens_no_socket_and_grants_nothing():
    tree = ast.parse(inspect.getsource(transport_module))
    imported = {n.module.split(".")[0] for n in ast.walk(tree)
                if isinstance(n, ast.ImportFrom) and n.module}
    imported |= {a.name.split(".")[0] for n in ast.walk(tree)
                 if isinstance(n, ast.Import) for a in n.names}
    for forbidden in ("socket", "http", "urllib", "requests", "httpx", "asyncio",
                      "policy", "authority", "capabilities", "capital"):
        assert forbidden not in imported, forbidden


def test_the_interface_declares_no_authority_surface():
    members = set(EventTransport.__dict__) - set(object.__dict__)
    assert {"publish", "poll", "ack", "nack", "dead_letters"} <= members
    for name in members:
        assert not any(w in name for w in ("grant", "approve", "authorize", "execute")), name


def test_failures_from_many_connections_are_all_counted(store):
    """nack reads a count and writes the next number; that must be one step."""
    store.max_attempts = 100
    store.publish(_event("e1"))
    threads = [threading.Thread(target=store.nack, args=("c", "e1", f"r{i}"))
               for i in range(12)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    store.max_attempts = 12
    assert sorted(store.dead_letters("c")[0]["reasons"]) == sorted(f"r{i}" for i in range(12))


def test_postgres_survives_reconnection(postgres):
    PostgresTransport(postgres).publish(_event("e1"))
    again = PostgresTransport(postgres)
    assert [e.event_id for e in again.poll("c")] == ["e1"]
    assert again.publish(_event("e1")) is False
