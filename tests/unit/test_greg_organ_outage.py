"""Section 11, behaviour 7: a dependency that is down is an outage, not a failed strategy.

Packet W7 of board #96 (2026-12-15). An organ that times out or cannot start is the host's problem, not evidence
against the strategy that called it. Before this change ``greg.organ_exchange`` raised an untyped CapabilityError on a
timeout, and the mission fold put every REFUSED strategy into ``m.failed`` for good: a one-off organ timeout ended
the strategy, and a mission with no other route asked the founder NO_STRATEGY about a host hiccup.

Now: the refusal is typed ``transient`` where it is raised; the mission keeps the strategy, retries it after a
growing back-off (60 s, 120 s, ... capped at an hour), runs an alternative meanwhile if one exists, and asks nothing.
A refusal that is not typed transient (the organ ran and said no) still fails the strategy as before.

Real bodies, signed commands with a per-test key (not Alfonso's), an in-process Body with a test clock. The organ is
stood in for by the capability's adapter, swapped on the body's registry, so the typed error reaches the mission
path exactly as ``greg.authority`` returns it. Reality: UNIT-TESTED (SANDBOX body).
"""
from __future__ import annotations

import subprocess
import sys

import pytest

from greg.body import Body, observe
from greg.capabilities import CapabilityError
from greg import missions
from tests.greg_fixtures import Clock, drop, make_body, mission, note_check, signed, workspace, write_strategy

TIMEOUT = "organ timed out after 90s"


def kinds(home, mid):
    with observe(home, actor="spiffe://uniimente.internal/greg/test-reader") as journal:
        return [(e.type.removeprefix("greg."), e.payload) for e in journal.replay()
                if e.payload.get("mission_id") == mid]


def quarantines(home):
    with observe(home, actor="spiffe://uniimente.internal/greg/test-reader") as journal:
        return [e.payload for e in journal.replay("capability.state")]


def actions(home, mid):
    return [p for k, p in kinds(home, mid) if k == "mission.action"]


def asks(home, mid):
    return [p for k, p in kinds(home, mid) if k == "decision.requested"]


def flaky(body, failures, *, failure_class="transient", message=TIMEOUT, only=None):
    """The fs.write adapter fails ``failures`` times as an organ outage would, then works. ``only``: fail only
    writes whose content is this (the dependency one strategy uses), pass the rest through."""
    real = body.registry.adapters["fs.write"]
    calls = {"n": 0}

    def adapter(params, ctx):
        if only is not None and params.get("content") != only:
            return real(params, ctx)
        calls["n"] += 1
        if calls["n"] <= failures:
            raise CapabilityError(message, failure_class=failure_class)
        return real(params, ctx)
    body.registry.adapters["fs.write"] = adapter
    return calls


def one_route(tmp_path, mid="m:outage"):
    home, key, body_id, _ = make_body(tmp_path)
    ws = workspace(home, mid)
    drop(home, signed(key, body_id, "MISSION", mission(
        mid, checks=[note_check("filed", ws / "f.txt", "filed")],
        strategies=[write_strategy("file", "f.txt", "filed", ["filed"])],
        capabilities=["fs.read", "fs.write"])))
    return home


def test_back_off_grows_and_is_capped():
    assert [missions.transient_delay(n) for n in (1, 2, 3, 4)] == [60, 120, 240, 480]
    assert missions.transient_delay(50) == missions.TRANSIENT_BACKOFF_CAP == 3600


def test_an_organ_timeout_is_retried_after_a_back_off_and_the_mission_closes(tmp_path):
    home = one_route(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        calls = flaky(body, 2)
        for _ in range(3):
            body.tick()
        assert calls["n"] == 1                       # waiting out the back-off: no hammering of the dependency
        clock.advance(61)
        body.tick()
        assert calls["n"] == 2
        clock.advance(61)                            # the second back-off is 120 s: not yet
        body.tick()
        assert calls["n"] == 2
        clock.advance(60)
        for _ in range(4):
            body.tick()
            clock.advance(1)
        assert calls["n"] == 3
    acts = actions(home, "m:outage")
    assert [a["status"] for a in acts] == ["REFUSED", "REFUSED", "DONE"]
    assert [a.get("failure_class") for a in acts[:2]] == ["transient", "transient"]
    assert [a["retry"]["retry_in_seconds"] for a in acts[:2]] == [60, 120]
    assert not asks(home, "m:outage")                # no NO_STRATEGY (or any other) ask about a host hiccup
    assert ("mission.achieved" in [k for k, _ in kinds(home, "m:outage")])


def test_a_long_outage_never_asks_no_strategy_and_never_fails_the_strategy(tmp_path):
    home = one_route(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        calls = flaky(body, 10 ** 6)
        for _ in range(8):
            body.tick()
            clock.advance(3601)
        assert calls["n"] == 8
        body.engine.book.rebuild()
        m = body.engine.book.missions["m:outage"]
        assert "file" not in m.failed and m.status == "ACTIVE"
    assert "deficit.opened" not in {k for k, _ in kinds(home, "m:outage")}
    assert not quarantines(home)
    assert not asks(home, "m:outage")


def test_the_retry_survives_a_restart(tmp_path):
    home = one_route(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        calls = flaky(body, 1)
        body.tick()
        assert calls["n"] == 1
    with Body(home, clock=clock) as body:            # restarted inside the back-off: the fold keeps it
        calls = flaky(body, 0)
        body.tick()
        assert calls["n"] == 0
        clock.advance(61)
        for _ in range(4):
            body.tick()
            clock.advance(1)
        assert calls["n"] == 1
    assert [a["status"] for a in actions(home, "m:outage")] == ["REFUSED", "DONE"]
    assert not asks(home, "m:outage")


def test_an_alternative_runs_while_the_dependency_is_down(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    ws = workspace(home, "m:alt")
    drop(home, signed(key, body_id, "MISSION", mission(
        "m:alt", checks=[note_check("filed", ws / "f.txt", "filed")],
        strategies=[write_strategy("first", "f.txt", "filed by the organ", ["filed"]),
                    write_strategy("second", "f.txt", "filed by hand", ["filed"])],
        capabilities=["fs.read", "fs.write"])))
    clock = Clock()
    with Body(home, clock=clock) as body:
        flaky(body, 10 ** 6, only="filed by the organ")
        for _ in range(4):
            body.tick()
            clock.advance(1)
    acts = actions(home, "m:alt")
    assert [(a["action_id"], a["status"]) for a in acts] == [("first", "REFUSED"), ("second", "DONE")]
    assert not asks(home, "m:alt")


def test_a_later_success_ends_the_outage_streak(tmp_path):
    """The fold, fed the records an outage, a success and a second outage write: the second outage starts again at
    the first back-off instead of continuing the old streak."""
    home = one_route(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        flaky(body, 1)
        body.tick()
        book = body.engine.book
        book.rebuild()
        m = book.missions["m:outage"]
        assert m.transient["file"]["streak"] == 1
        at = "2026-12-15T00:00:00+00:00"
        book.fold("mission.action", {"mission_id": "m:outage", "action_id": "file", "attempt": 1, "status": "DONE",
                                     "reasons": [], "at": at})
        assert "file" not in m.transient
        book.fold("mission.action", {"mission_id": "m:outage", "action_id": "file", "attempt": 2,
                                     "status": "REFUSED", "reasons": [TIMEOUT], "failure_class": "transient",
                                     "at": at})
        assert m.transient["file"] == {"streak": 1, "why": TIMEOUT, "retry_at": "2026-12-15T00:01:00Z"}


def test_an_outage_does_not_count_against_the_capabilitys_track_record(tmp_path):
    from greg import routing
    home = one_route(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        flaky(body, 2)
        for _ in range(6):
            body.tick()
            clock.advance(200)
    with observe(home, actor="spiffe://uniimente.internal/greg/test-reader") as journal:
        record = routing.track_record(journal)["fs.write"]
    assert (record["done"], record["failed"]) == (1, 0)


def test_a_refusal_that_is_not_transient_still_fails_the_strategy(tmp_path):
    home = one_route(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        calls = flaky(body, 10 ** 6, failure_class=None, message="organ refused: signature mismatch")
        for _ in range(3):
            body.tick()
            clock.advance(3601)
        assert calls["n"] == 1
        body.engine.book.rebuild()
        assert "file" in body.engine.book.missions["m:outage"].failed
    assert [a["kind"] for a in asks(home, "m:outage")] == ["NO_STRATEGY"]


# -- the organ adapter types the outage where it happens --------------------------------------------------------

def test_organ_timeout_and_launch_failure_are_typed_transient(tmp_path, monkeypatch):
    from greg import organ_exchange

    def hang(*a, **kw):
        raise subprocess.TimeoutExpired(cmd="organ", timeout=organ_exchange.ORGAN_TIMEOUT_SECONDS)
    monkeypatch.setattr(organ_exchange.subprocess, "run", hang)
    with pytest.raises(CapabilityError) as timed_out:
        organ_exchange._organ("pass", {}, cwd=tmp_path / "o", env={})
    assert timed_out.value.failure_class == "transient"

    def cannot_start(*a, **kw):
        raise OSError(8, "Exec format error")
    monkeypatch.setattr(organ_exchange.subprocess, "run", cannot_start)
    with pytest.raises(CapabilityError) as unlaunched:
        organ_exchange._organ("pass", {}, cwd=tmp_path / "o", env={})
    assert unlaunched.value.failure_class == "transient"


def test_an_organ_that_runs_and_refuses_is_not_transient(tmp_path):
    from greg import organ_exchange
    with pytest.raises(CapabilityError) as refused:
        organ_exchange._organ("import sys; sys.stderr.write('bad envelope\\n'); sys.exit(3)", {},
                              cwd=tmp_path / "o", env={})
    assert refused.value.failure_class is None and "bad envelope" in str(refused.value)
    assert sys.executable                            # the real interpreter ran the organ script


# ---------------------------------------------------------------- the mission path's organ exchange (greg/organs.py)
# ``organ.exchange`` (the signed bridge a mission's organ step uses) runs its stages through greg/organs.py, not
# greg/organ_exchange.py: it had the same untyped timeout.
def stage(tmp_path, code, *, timeout=30, stop_check=None):
    from pathlib import Path
    from greg import organs
    return organs._stage(Path(sys.executable), tmp_path, code, env={}, timeout=timeout, stop_check=stop_check)


def test_a_bridge_stage_that_hangs_is_a_typed_outage(tmp_path):
    with pytest.raises(CapabilityError, match="exceeded the exchange's time bound") as caught:
        stage(tmp_path, "import time; time.sleep(60)", timeout=1)
    assert caught.value.failure_class == "transient"


def test_a_bridge_stage_with_no_time_left_is_a_typed_outage(tmp_path):
    """An earlier stage used the whole bound (a slow organ): the later one never starts, for the same reason."""
    with pytest.raises(CapabilityError, match="exceeded its time bound") as caught:
        stage(tmp_path, "print('{}')", timeout=0)
    assert caught.value.failure_class == "transient"


def test_a_bridge_stage_that_ran_and_failed_or_was_stopped_is_not_an_outage(tmp_path):
    for code in ("raise SystemExit('no')", "pass"):            # it ran: a non-zero exit, then no message at all
        with pytest.raises(CapabilityError) as caught:
            stage(tmp_path, code)
        assert caught.value.failure_class is None
    with pytest.raises(CapabilityError, match="founder STOP") as caught:
        stage(tmp_path, "import time; time.sleep(60)", stop_check=iter([False] + [True] * 99).__next__)
    assert caught.value.failure_class is None
