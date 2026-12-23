"""A goal pulls one mission forward at most once a minute. A pull that comes sooner is owed, not dropped.

Found on 2026-12-23 by a process test that failed about once in twenty runs: evidence that arrived within a minute of
the last pull woke the goal, the rate limit skipped the pull, and nothing read the evidence again until the mission's
own next slot, a day later. Per-test keys and a test clock; SANDBOX.
"""
from __future__ import annotations

from datetime import timedelta

from greg.goal_gravity import PULL_MIN_INTERVAL
from greg import dataplane
from tests.unit.test_greg_goal_gravity import MID, fast, world  # noqa: F401  (fixtures)

MINUTE = PULL_MIN_INTERVAL.total_seconds()


def _damage(world, body, n):
    (world.ws / "c.txt").write_text("damaged")
    dataplane.ingest(body.journal, source="feed://ops", content=f"c.txt looks broken ({n})", channel="ops")


def _ticks(world, body, n, step=1.0):
    pulled = []
    for _ in range(n):
        pulled += (body.tick().get("gravity") or {}).get("missions_pulled") or []
        world.clock.advance(step)
    return pulled


def _owed(world):
    """The goal pulls once, then breaks again within the minute: the state every test starts from."""
    gid, _ = world.start()
    world.tick(6)
    body = world.body().__enter__()
    _damage(world, body, 0)
    assert _ticks(world, body, 4) == [MID] and (world.ws / "c.txt").read_text() == "ok"
    _damage(world, body, 1)
    assert _ticks(world, body, 4) == [] and (world.ws / "c.txt").read_text() == "damaged"     # still at most one a minute
    return gid, body


def test_evidence_inside_the_minute_is_acted_on_when_the_minute_is_up_and_once(world, fast):
    _, body = _owed(world)
    try:
        _damage(world, body, 2)                                        # more evidence: still one owed pull
        _ticks(world, body, 2)
        assert len(body.journal.replay("mission.pull_deferred")) == 1
        world.clock.advance(MINUTE)
        assert _ticks(world, body, 5) == [MID] and (world.ws / "c.txt").read_text() == "ok"
        assert body.engine.book.missions[MID].owed_pull is None
        world.clock.advance(2 * MINUTE)
        assert _ticks(world, body, 4) == []                            # paid once: the repair's own readings owe nothing
        assert len(body.journal.replay("mission.pull_deferred")) == 1
        assert not body.journal.replay("goal_gravity.fault")
    finally:
        body.close()


def test_an_owed_pull_outlives_a_restart(world, fast):
    _, body = _owed(world)
    body.close()
    with world.body() as again:
        _ticks(world, again, 1)
        assert (world.ws / "c.txt").read_text() == "damaged"           # the due time is on the ledger, so it still holds
        world.clock.advance(MINUTE)
        assert MID in _ticks(world, again, 5) and (world.ws / "c.txt").read_text() == "ok"


def test_a_founder_pause_ends_an_owed_pull(world, fast):
    _, body = _owed(world)
    try:
        world.submit("LIFECYCLE", {"mission_id": MID, "state": "PAUSED", "reason": "hold"}, "p.json")
        world.clock.advance(2 * MINUTE)
        assert _ticks(world, body, 3) == [] and (world.ws / "c.txt").read_text() == "damaged"
        world.submit("LIFECYCLE", {"mission_id": MID, "state": "ACTIVE", "reason": "go on"}, "r.json")
        assert _ticks(world, body, 4) == [] and (world.ws / "c.txt").read_text() == "damaged"   # a later wake pulls afresh
        _damage(world, body, 3)
        assert _ticks(world, body, 4) == [MID] and (world.ws / "c.txt").read_text() == "ok"
    finally:
        body.close()


def test_a_revoked_goal_is_owed_nothing(world, fast):
    gid, body = _owed(world)
    try:
        world.submit("GOAL_CONTROL", {"goal_id": gid, "kind": "revoke", "reason": "no longer wanted"}, "x.json")
        world.clock.advance(2 * MINUTE)
        assert _ticks(world, body, 4) == [] and (world.ws / "c.txt").read_text() == "damaged"
        assert [r.payload["mission_id"] for r in body.journal.replay("mission.pull_released")] == [MID]
    finally:
        body.close()
