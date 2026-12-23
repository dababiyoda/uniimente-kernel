"""Flow control over any `EventTransport` (FBO §4.8).

Backpressure, a circuit breaker and reconciliation. Dead-lettering is the
transport's own. No threads and no timers: `drain` does one pass when called.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable

from events.spine import Event
from events.transport import EventTransport

__all__ = ["Backpressure", "Consumer", "publish_bounded", "reconcile",
           "Reconciliation"]


class Backpressure(RuntimeError):
    """The consumer is too far behind. Nothing was published; try later."""


def publish_bounded(transport: EventTransport, event: Event, *, consumer: str,
                    max_backlog: int) -> bool:
    """Publish unless `consumer` already has `max_backlog` events waiting.

    The bound is checked, then the event is written, so publishers racing each
    other can overshoot by one each. It limits growth; it is not a quota.
    """
    if len(transport.poll(consumer, limit=max_backlog)) >= max_backlog:
        raise Backpressure(f"{consumer} has {max_backlog} or more events waiting")
    return transport.publish(event)


class Consumer:
    """Delivers to one handler and stops when that handler is down.

    Without the breaker an outage spends every event's attempts and
    dead-letters the queue. Here `threshold` consecutive failures open the
    circuit; nothing is delivered until `cooldown_seconds` pass, then one event
    probes, and a success closes it. State is per process.
    """

    def __init__(self, transport: EventTransport, name: str,
                 handler: Callable[[Event], object], *, threshold: int = 3,
                 cooldown_seconds: float = 30.0,
                 clock: Callable[[], float] = time.monotonic):
        if threshold < 1:
            raise ValueError("threshold must be at least 1")
        self.transport, self.name, self.handler = transport, name, handler
        self.threshold, self.cooldown_seconds = threshold, cooldown_seconds
        self._clock = clock
        self._failures = 0
        self._opened_at: float | None = None

    @property
    def state(self) -> str:
        if self._opened_at is None:
            return "CLOSED"
        waited = self._clock() - self._opened_at
        return "HALF_OPEN" if waited >= self.cooldown_seconds else "OPEN"

    def drain(self, limit: int = 100) -> int:
        """One pass. Returns how many events the handler took."""
        state = self.state
        if state == "OPEN":
            return 0
        taken = 0
        for event in self.transport.poll(self.name, 1 if state == "HALF_OPEN" else limit):
            try:
                self.handler(event)
            except Exception as exc:          # the reason is kept with the event
                self.transport.nack(self.name, event.event_id,
                                    f"{type(exc).__name__}: {exc}")
                self._failures += 1
                if state == "HALF_OPEN" or self._failures >= self.threshold:
                    self._opened_at = self._clock()
                    break
            else:
                self.transport.ack(self.name, event.event_id)
                self._failures, self._opened_at = 0, None
                taken += 1
        return taken


@dataclass(frozen=True)
class Reconciliation:
    missing: tuple[str, ...]        # in the ledger, absent from the transport
    unrecorded: tuple[str, ...]     # in the transport, absent from the ledger
    differing: tuple[str, ...]      # same id, different content
    republished: tuple[str, ...]

    @property
    def clean(self) -> bool:
        return not (self.missing or self.unrecorded or self.differing)


def reconcile(recorded: list[Event], transport: EventTransport, *,
              repair: bool = False, limit: int = 1_000_000) -> Reconciliation:
    """Compare what the institution recorded with what the transport holds.

    The ledger is the record, so the only repair is to publish what is missing.
    Events the ledger does not know, or knows differently, are reported and left
    alone: adopting one would let a transport write institutional history.
    """
    held = {e.event_id: e for e in transport.poll("kernel.reconciler", limit)}
    known = {e.event_id: e for e in recorded}
    missing = tuple(i for i in known if i not in held)
    done = tuple(i for i in missing if repair and transport.publish(known[i]))
    return Reconciliation(
        missing=missing,
        unrecorded=tuple(i for i in held if i not in known),
        differing=tuple(i for i in known if i in held and held[i] != known[i]),
        republished=done)
