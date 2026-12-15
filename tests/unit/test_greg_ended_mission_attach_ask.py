"""A mission the founder ended stops asking him to attach a capability for it.

Reproduced on the line head ``df4414ec``: a mission blocked on a cognition deficit asks the founder to attach the
capability Genesis formed. The founder then signs LIFECYCLE ABANDONED (or SUPERSEDED), and ``status()`` still shows
an open CAPABILITY_ATTACH decision for the ended mission, and ``attach_waiting`` still names its capability.
``MissionEngine.lifecycle`` withdrew none of the mission's asks, and ``body._attach_waiting`` left out only achieved
missions.

Only the ended mission's own attach asks are withdrawn. Compensation and approval asks of an ended mission stay
(revoked-device policy: each compensation waits for an approval of its own). A body-level shared ask (``mission_id``
null) stays, because other missions may wait on it.
"""
from __future__ import annotations

import pytest

pytest.importorskip("scipy")
pytest.importorskip("ortools")

from greg.body import Body, status  # noqa: E402
from tests.greg_fixtures import Clock, drop, make_body, signed  # noqa: E402
from tests.unit.test_greg_cognition_genesis import COSTS, SCIPY, compile_mission, index  # noqa: E402,F401

GEOMETRY = {"geometry": "optimization", "subgeometry": "assignment"}


def run(body, clock, n):
    for _ in range(n):
        body.tick()
        clock.advance(31)


def attach_asks(st, mission_id):
    return [r for r in st["decisions_required"]
            if r.get("kind") == "CAPABILITY_ATTACH" and r.get("mission_id") == mission_id]


def waiting_for(st, mission_id):
    return [w for w in st["attach_waiting"] if w["mission_id"] == mission_id]


def blocked(tmp_path, *mission_ids):
    home, key, body_id, _ = make_body(tmp_path)
    for mission_id in mission_ids:
        drop(home, signed(key, body_id, "MISSION", compile_mission(mission_id, GEOMETRY, {"costs": COSTS})))
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        run(body, clock, 3)
    for mission_id in mission_ids:                                         # the reproduction's starting point
        st = status(home)
        assert attach_asks(st, mission_id) and [w["capability_id"] for w in waiting_for(st, mission_id)] == [SCIPY]
    return home, key, body_id, clock


@pytest.mark.parametrize("end", ["ABANDONED", "SUPERSEDED"])
def test_ending_a_mission_withdraws_its_attach_ask_once_and_clears_its_attach_waiting(tmp_path, index, end):
    home, key, body_id, clock = blocked(tmp_path, "m:ended")
    with Body(home, clock=clock) as body:
        body.boot()
        [ask] = [r for r in body.engine.book.open_requests() if r["kind"] == "CAPABILITY_ATTACH"]
        body.apply(signed(key, body_id, "LIFECYCLE", {"mission_id": "m:ended", "state": end}))
        [withdrawn] = [e.payload for e in body.journal.replay("decision.withdrawn")
                       if e.payload["request_id"] == ask["request_id"]]
        assert withdrawn["mission_id"] == "m:ended" and end in withdrawn["why"]
        assert withdrawn["evidence"]["command_digest"]
        run(body, clock, 2)
    st = status(home)
    assert attach_asks(st, "m:ended") == [] and waiting_for(st, "m:ended") == []
    with Body(home, clock=clock) as body:                                  # restart: nothing re-recorded or reopened
        body.boot()
        run(body, clock, 1)
        assert len([e for e in body.journal.replay("decision.withdrawn")
                    if e.payload["request_id"] == ask["request_id"]]) == 1
    assert attach_asks(status(home), "m:ended") == []


def test_a_paused_mission_keeps_its_attach_ask(tmp_path, index):
    home, key, body_id, clock = blocked(tmp_path, "m:paused")
    with Body(home, clock=clock) as body:
        body.boot()
        body.apply(signed(key, body_id, "LIFECYCLE", {"mission_id": "m:paused", "state": "PAUSED"}))
    st = status(home)
    assert attach_asks(st, "m:paused") and waiting_for(st, "m:paused")    # a pause can be resumed: the need stands


def test_ending_one_mission_leaves_another_missions_ask_open_and_its_attach_still_closes_it(tmp_path, index):
    home, key, body_id, clock = blocked(tmp_path, "m:ended", "m:kept")
    with Body(home, clock=clock) as body:
        body.boot()
        body.apply(signed(key, body_id, "LIFECYCLE", {"mission_id": "m:ended", "state": "ABANDONED"}))
    st = status(home)
    assert attach_asks(st, "m:ended") == [] and waiting_for(st, "m:ended") == []
    assert attach_asks(st, "m:kept") and [w["capability_id"] for w in waiting_for(st, "m:kept")] == [SCIPY]
    with Body(home, clock=clock) as body:
        body.boot()
        body.apply(signed(key, body_id, "CAPABILITY_ATTACH", {"capability_id": SCIPY}))
        run(body, clock, 3)
        assert body.engine.book.missions["m:kept"].status == "ACHIEVED"
        assert body.engine.book.missions["m:ended"].status == "ABANDONED"


def test_the_same_signed_end_re_applied_after_a_crash_finishes_its_withdrawal(tmp_path, index):
    """A body killed after the lifecycle record and before the withdrawal re-applies the same signed command at
    restart. That command already ended the mission, so it finishes the withdrawal instead of being refused, and
    a replay of it records the same fact."""
    home, key, body_id, clock = blocked(tmp_path, "m:ended")
    with Body(home, clock=clock) as body:
        body.boot()
        [ask] = [r for r in body.engine.book.open_requests() if r["kind"] == "CAPABILITY_ATTACH"]
        engine = body.engine
        # what the crashed body left durable: the founder's end, recorded; no withdrawal yet
        body.journal.record("mission.lifecycle", {"mission_id": "m:ended", "state": "ABANDONED", "reason": "",
                                                  "command_digest": "sha256:end"}, key="sha256:end")
        engine.book.rebuild()
        assert ask["request_id"] not in engine.book.withdrawn
        engine.lifecycle({"mission_id": "m:ended", "state": "ABANDONED"}, "sha256:end")   # the re-applied command
        assert ask["request_id"] in engine.book.withdrawn
        engine.lifecycle({"mission_id": "m:ended", "state": "ABANDONED"}, "sha256:end")   # and once more: no change
        assert len([e for e in body.journal.replay("decision.withdrawn")
                    if e.payload["request_id"] == ask["request_id"]]) == 1
        with pytest.raises(Exception, match="terminal mission"):           # any other command is still refused
            engine.lifecycle({"mission_id": "m:ended", "state": "ACTIVE"}, "sha256:other")


def test_ending_a_mission_leaves_its_open_reconciliation_for_the_founder(tmp_path):
    """Only attach asks are withdrawn. An interrupted dispatch whose completion is unknown still needs the founder's
    reconciliation after he ends the mission: what happened in the world does not stop mattering."""
    from tests.greg_fixtures import host_worker_confinement
    from tests.unit.test_greg_mission_reconciliation import _open, _requests, _spec, _ticks
    home, key, body_id, data = make_body(tmp_path, worker_confinement=host_worker_confinement())
    drop(home, signed(key, body_id, "MISSION", _spec(data, retry_safe=False, cost=0.4, budget=1.0)))
    clock, effects = Clock(), []
    body = _open(home, clock, effects, retry_safe=False)
    try:
        _ticks(body, clock, 2)
        [ask] = _requests(body)
        assert ask["request_id"] in {r["request_id"] for r in body.engine.book.open_requests()}
        body.apply(signed(key, body_id, "LIFECYCLE", {"mission_id": "m:unknown", "state": "ABANDONED"}))
        assert ask["request_id"] in {r["request_id"] for r in body.engine.book.open_requests()}
        assert ask["request_id"] not in body.engine.book.withdrawn
    finally:
        body.close()
