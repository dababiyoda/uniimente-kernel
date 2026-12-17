"""A body killed while Genesis searches for a function a compile action's receipt named missing resumes the search.

``_act`` records the compile action's DONE outcome, and only then runs Capability Genesis for the function its
receipt says is missing (directive 2026-10-07 section 24). Before this change, a body stopped anywhere in that
search restarted with the action spent, nothing formed and no blocker. The strategy was excluded as ineffective,
and the founder was asked NO_STRATEGY ("founder revises mission") about a mission GREG had not finished working on.
Found in the review of #381 (board 7722007102).

Rule kept: the search re-runs from the retained receipt, under the same mission, only while nothing after that
action has answered it (a block, this function's deficit resolved, or a capability for it attached). A construction
that qualified before the kill but was never registered is qualified again through the engine attached now. That
run is recorded as its own evidence, then the construction is registered. The founder key is a per-test Ed25519 key.
"""
from __future__ import annotations

import pytest

pytest.importorskip("networkx")

from greg.body import Body  # noqa: E402
from greg.journal import Journal  # noqa: E402
from greg.templates import compiled_question  # noqa: E402
from tests.greg_fixtures import Clock, drop, make_body, signed  # noqa: E402
from tests.unit.test_greg_recombine import PORTFOLIO, ticks  # noqa: E402


class Killed(BaseException):
    """The process dies: nothing after this point runs."""


def _portfolio(tmp_path, allow_construction=True):
    home, key, body_id, _ = make_body(tmp_path)
    spec = compiled_question(problem_id="portfolio-1", data=PORTFOLIO, allow_construction=allow_construction,
                             objective="which offers to take")
    drop(home, signed(key, body_id, "MISSION", spec))
    return home


def _kill_at(monkeypatch, at):
    real = Journal.record

    def record(self, kind, payload, *a, **kw):
        if at == "deficit" and kind == "deficit.opened":
            raise Killed()
        if at == "registration" and kind == "capability.registered" \
                and (payload.get("origin") or {}).get("kind") == "composed":
            raise Killed()
        if at == "engine" and kind == "genesis.verified" and payload["capability_id"].startswith("acquired."):
            raise Killed()
        return real(self, kind, payload, *a, **kw)

    monkeypatch.setattr(Journal, "record", record)
    return real


def _crash_then_restart(tmp_path, monkeypatch, at, n=6):
    home = _portfolio(tmp_path)
    clock = Clock()
    real = _kill_at(monkeypatch, at)
    with pytest.raises(Killed):
        with Body(home, clock=clock) as body:
            body.boot()
            ticks(body, clock, n)
    monkeypatch.setattr(Journal, "record", real)
    body = Body(home, clock=clock)
    body.__enter__()
    body.boot()
    return body, clock


def _asks(body):
    return [e.payload["kind"] for e in body.journal.replay("decision.requested")]


def test_control_without_a_kill_the_mission_is_answered_by_the_construction(tmp_path):
    home = _portfolio(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        states = [s["state"] for s in ticks(body, clock, 4)]
        assert "ACHIEVED" in states and "NO_STRATEGY" not in _asks(body)
        assert not body.journal.replay("mission.resumed_formation")       # nothing to resume on a live body


@pytest.mark.parametrize("at", ["deficit", "engine", "registration"])
def test_a_kill_inside_the_search_resumes_it_on_restart_and_the_founder_is_not_asked_for_a_new_strategy(
        tmp_path, monkeypatch, at):
    body, clock = _crash_then_restart(tmp_path, monkeypatch, at)
    try:
        states = [s["state"] for s in ticks(body, clock, 6)]
        assert "ACHIEVED" in states, (states, _asks(body))
        assert "NO_STRATEGY" not in _asks(body)
        [resumed] = [e.payload for e in body.journal.replay("mission.resumed_formation")]
        assert resumed["function"] == "selection.closure" and resumed["action_id"] == "compile"
        routes = [(e.payload["route"], e.payload["result"]) for e in body.journal.replay("genesis.route")]
        assert not [r for r in routes if r[0] in ("builder", "founder")], routes
    finally:
        body.__exit__(None, None, None)


def test_a_construction_qualified_before_the_kill_is_qualified_again_and_both_runs_are_kept(tmp_path, monkeypatch):
    body, clock = _crash_then_restart(tmp_path, monkeypatch, "registration")
    try:
        ticks(body, clock, 3)
        runs = [e.payload for e in body.journal.replay("genesis.verified")
                if e.payload["capability_id"].startswith("composed.")]
        assert [r["passed"] for r in runs] == [True, True]
        assert "requalified" not in runs[0] and "requalified" in runs[1]
        [registered] = [e.payload for e in body.journal.replay("capability.registered")
                        if (e.payload.get("origin") or {}).get("kind") == "composed"]
        assert registered["manifest"]["capability_id"] == runs[0]["capability_id"]
        assert body.registry.state[registered["manifest"]["capability_id"]] == "ATTACHED"
    finally:
        body.__exit__(None, None, None)


def test_a_search_that_ended_in_a_block_is_not_resumed(tmp_path, monkeypatch):
    """Without the signed ``allow_construction`` Genesis blocks the mission on the founder's attach. The founder's
    answer, not a restart, moves it: nothing is resumed."""
    home = _portfolio(tmp_path, allow_construction=False)
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        ticks(body, clock, 3)
        assert body.journal.replay("mission.blocked")
    with Body(home, clock=clock) as body:
        body.boot()
        ticks(body, clock, 3)
        assert not body.journal.replay("mission.resumed_formation")
