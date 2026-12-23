"""When the founder attaches a method, exactly the step that lacked it runs again, once (Mind item 3, 2026-11-22).

An outside review of the merge of this branch with the integration line (issue #96, comment 8006244035) reproduced an
approved outside act running twice: releasing one step opened every check that could not be read, a finished contact's
among them. Each scenario it reported is a test here, on a real Body with a per-test founder key. ``test.contact`` is a
test double: it contacts no one.
"""
from __future__ import annotations

import pytest

pytest.importorskip("scipy")
pytest.importorskip("ortools")

from greg.body import Body
from tests.greg_fixtures import (
    Clock,
    drop,
    make_body,
    mission,
    note_check,
    signed,
    workspace,
)
from tests.integration.test_greg_compensation import CONTACT
from tests.integration.test_greg_mind_layers_one_mission import (
    OPENED,
    QUORUM,
    SENSED,
    TRACK,
    _asks,
    _attach,
    _strategy,
    _ticks,
)

COGNITION = ["cognition.solve", "pipeline.inspect"]
TARGETS = ("cognition:*", "pipeline:*", "fs:*", "workspace:*", "test-contact:*")
CHAIN = ("cognition.basal_kalman", "cognition.queue_erlang")


def _spec(checks, strategies, extra=(), ceiling="internal_write"):
    return mission("m:layers", checks=checks, strategies=strategies, capabilities=[*COGNITION, *extra],
                   targets=TARGETS, ceiling=ceiling)


def _runs(body, aid):
    return [e.payload for e in body.journal.replay("mission.action")
            if e.payload["mission_id"] == "m:layers" and e.payload["action_id"] == aid]


def _unreadable(path):
    path.unlink()
    path.mkdir()          # reading it is now an error, not a failing check


@pytest.mark.parametrize("late", [False, True], ids=["attached-at-once", "attached-after-the-sensor-question"])
def test_attaching_a_method_never_repeats_an_outside_act_that_already_ran(tmp_path, late):
    home, key, body_id, _ = make_body(tmp_path)
    reply = workspace(home, "m:layers") / "reply.txt"
    calls = []

    def contact(params, ctx):
        calls.append(params)
        reply.parent.mkdir(parents=True, exist_ok=True)
        reply.write_text("reply")
        return {"sent": False}

    spec = _spec([note_check("replied", reply, "reply"), OPENED],
                 [{"action_id": "contact", "capability": "test.contact", "params": {"to": "nobody"},
                   "target": "test-contact:nobody", "advances": ["replied"], "rationale": "test double contact"},
                  _strategy("agree", QUORUM, "open")], extra=("fs.read", "test.contact"), ceiling="external_contact")
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.registry.register(CONTACT, contact, state="ATTACHED")
        body.boot()
        drop(home, signed(key, body_id, "MISSION", spec), name="m.json")
        _ticks(body, clock, 3)
        assert len(calls) == 1 and len(_runs(body, "agree")) == 1
        _unreadable(reply)
        if late:
            _ticks(body, clock, 8)
        _attach(home, key, body_id, "cognition.collective", 0)
        _ticks(body, clock, 8)
        assert len(calls) == 1, "the finished contact ran again because another step was released"
        assert len(_runs(body, "agree")) == 2            # the released step did run


def test_a_chain_that_is_the_only_work_resumes_once_its_methods_are_attached(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        drop(home, signed(key, body_id, "MISSION", _spec([SENSED], [_strategy("sense", TRACK, "sensed")])), name="m.json")
        _ticks(body, clock, 3)
        for n, cid in enumerate(CHAIN):
            _attach(home, key, body_id, cid, n)
        _ticks(body, clock, 8)
        assert body.engine.book.missions["m:layers"].status == "ACHIEVED" and len(_runs(body, "sense")) == 2
        assert not _asks(body, "SENSOR_FAILURE") and not _asks(body, "NO_STRATEGY")


def test_a_chain_that_still_falls_short_ran_once_without_its_methods_and_once_with_them(tmp_path):
    short = {**SENSED, "predicate": {"op": "equals", "field": "value", "value": -1}}       # no staffing answer is -1
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        drop(home, signed(key, body_id, "MISSION", _spec([short], [_strategy("sense", TRACK, "sensed")])), name="m.json")
        _ticks(body, clock, 3)
        for n, cid in enumerate(CHAIN):
            _attach(home, key, body_id, cid, n)
        _ticks(body, clock, 12)
        assert len(_runs(body, "sense")) == 2


def test_a_body_stopped_between_the_release_and_the_unblock_finishes_the_release(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        drop(home, signed(key, body_id, "MISSION", _spec([OPENED], [_strategy("agree", QUORUM, "open")])), name="m.json")
        _ticks(body, clock, 8)
        assert body.engine.book.missions["m:layers"].blocker is not None
        _attach(home, key, body_id, "cognition.collective", 0)
        record = body.journal.record

        def stop_after_release(kind, *args, **kwargs):
            if kind == "decision.withdrawn":
                raise KeyboardInterrupt
            return record(kind, *args, **kwargs)

        body.journal.record = stop_after_release
        with pytest.raises(KeyboardInterrupt):
            _ticks(body, clock, 2)
        body.journal.record = record
        assert len(list(body.journal.replay("mission.retry_attached"))) == 1
    with Body(home, clock=clock) as body:
        body.boot()
        _ticks(body, clock, 6)
        assert body.engine.book.missions["m:layers"].status == "ACHIEVED" and len(_runs(body, "agree")) == 2


def test_declining_a_chains_methods_lets_the_mission_try_its_other_strategies(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    note = workspace(home, "m:layers") / "note.txt"
    write = {"action_id": "write", "capability": "fs.write", "params": {"relative_path": "note.txt", "content": "ok"},
             "target": "workspace:note.txt", "advances": ["noted"], "rationale": "independent work"}
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        drop(home, signed(key, body_id, "MISSION", _spec(
            [SENSED, note_check("noted", note, "ok")],
            [{**_strategy("sense", TRACK, "sensed"), "advances": ["sensed", "noted"]}, write],     # tried first
            extra=("fs.read", "fs.write"))), name="m.json")
        _ticks(body, clock, 3)
        [ask] = _asks(body, "CAPABILITY_ATTACH")
        assert body.engine.book.missions["m:layers"].blocker["type"] == "capability" and not note.exists()
        drop(home, signed(key, body_id, "DECISION", {"request_id": ask["request_id"], "answer": "reject",
                                                     "reason": "not these methods"}), name="r.json")
        _ticks(body, clock, 6)
        assert note.read_text() == "ok" and len(_runs(body, "sense")) == 1
        assert (body.engine.book.missions["m:layers"].blocker or {}).get("type") != "capability"
        for n, cid in enumerate(CHAIN):          # attached for something else later: the declined step stays declined
            _attach(home, key, body_id, cid, n)
        _ticks(body, clock, 6)
        assert len(_runs(body, "sense")) == 1


def test_a_released_step_that_cannot_run_yet_leaves_a_broken_sensor_reported_as_one(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    gate = workspace(home, "m:layers") / "gate.txt"
    gate.parent.mkdir(parents=True, exist_ok=True)
    gate.write_text("go")
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        drop(home, signed(key, body_id, "MISSION", _spec(
            [note_check("gate", gate, "go"), OPENED], [{**_strategy("agree", QUORUM, "open"), "requires": ["gate"]}],
            extra=("fs.read",))), name="m.json")
        _ticks(body, clock, 2)
        assert len(_runs(body, "agree")) == 1
        _unreadable(gate)
        _attach(home, key, body_id, "cognition.collective", 0)
        _ticks(body, clock, 10)
        assert len(_runs(body, "agree")) == 1 and not _asks(body, "NO_STRATEGY")
        assert len(_asks(body, "SENSOR_FAILURE")) == 1


def test_the_released_step_runs_before_any_other_route_to_the_same_check(tmp_path):
    """A competing route that opens at the same moment (its precondition now passes) does not take the turn."""
    home, key, body_id, _ = make_body(tmp_path)
    gate = workspace(home, "m:layers") / "gate.txt"
    gate.parent.mkdir(parents=True, exist_ok=True)
    gate.write_text("wait")
    other = {**_strategy("other", {**QUORUM, "problem_id": "t:other"}, "open"), "requires": ["gate"]}
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        drop(home, signed(key, body_id, "MISSION", _spec(
            [note_check("gate", gate, "go"), OPENED], [other, _strategy("agree", QUORUM, "open")],
            extra=("fs.read",))), name="m.json")
        _ticks(body, clock, 1)
        assert len(_runs(body, "agree")) == 1 and not _runs(body, "other")
        _ticks(body, clock, 1)
        gate.write_text("go")
        _attach(home, key, body_id, "cognition.collective", 0)
        _ticks(body, clock, 6)
        assert (len(_runs(body, "agree")), len(_runs(body, "other"))) == (2, 0)
        assert body.engine.book.missions["m:layers"].status == "ACHIEVED"
