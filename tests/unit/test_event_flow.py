"""Backpressure, breaker and reconciliation over the durable store."""
import pytest

from events.flow import Backpressure, Consumer, publish_bounded, reconcile
from events.spine import Event
from events.transport import SQLiteTransport


def _event(event_id, **payload):
    e = Event(type="bridge.thing_happened", source="spiffe://uniimente.internal/organ/x",
              actor="a", payload=payload, legal_principal="Alfonso Lopez",
              causal_parent=None, policy_version="1.0.0")
    e.event_id = event_id
    return e


@pytest.fixture
def store(tmp_path):
    return SQLiteTransport(str(tmp_path / "t.db"), max_attempts=3)


def test_a_full_backlog_refuses_the_next_event(store):
    for i in range(3):
        publish_bounded(store, _event(f"e{i}"), consumer="c", max_backlog=3)
    with pytest.raises(Backpressure):
        publish_bounded(store, _event("e3"), consumer="c", max_backlog=3)
    assert len(store.poll("c")) == 3
    store.ack("c", "e0")
    assert publish_bounded(store, _event("e3"), consumer="c", max_backlog=3)


def test_an_outage_does_not_dead_letter_the_queue(store):
    now, up = [0.0], [False]

    def handler(event):
        if not up[0]:
            raise ConnectionError("down")

    for i in range(10):
        store.publish(_event(f"e{i}"))
    c = Consumer(store, "c", handler, threshold=2, cooldown_seconds=10, clock=lambda: now[0])
    for _ in range(50):
        assert c.drain() == 0
    assert c.state == "OPEN" and store.dead_letters("c") == []

    now[0] = 10.0
    assert c.state == "HALF_OPEN" and c.drain() == 0     # one probe fails
    assert c.state == "OPEN"

    now[0], up[0] = 20.0, True
    assert c.drain() == 1 and c.state == "CLOSED"
    assert c.drain() == 9 and store.poll("c") == []


def test_one_poisoned_event_does_not_stop_the_rest(store):
    for i in range(4):
        store.publish(_event(f"e{i}"))

    def handler(event):
        if event.event_id == "e1":
            raise ValueError("poison")

    c = Consumer(store, "c", handler, threshold=2)
    assert c.drain() == 3
    c.drain(), c.drain()
    assert [d["event_id"] for d in store.dead_letters("c")] == ["e1"]


def test_reconcile_republishes_the_missing_and_adopts_nothing(store):
    recorded = [_event("a", n=1), _event("b", n=1)]
    store.publish(_event("b", n=2))        # altered in transit
    store.publish(_event("ghost"))         # never recorded
    report = reconcile(recorded, store)
    assert (report.missing, report.differing, report.unrecorded) == (("a",), ("b",), ("ghost",))
    assert report.republished == () and not report.clean

    assert reconcile(recorded, store, repair=True).republished == ("a",)
    after = reconcile(recorded, store)
    assert after.missing == () and after.differing == ("b",) and after.unrecorded == ("ghost",)
