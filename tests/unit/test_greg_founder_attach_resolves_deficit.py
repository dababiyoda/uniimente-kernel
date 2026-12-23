"""A founder attach that clears a deficit records ``deficit.resolved`` (board #96 packet G1, section 11 behaviour 5).

Genesis recorded a deficit's resolution only on its own auto-attach (``Genesis._attach``, completed after a crash by
``_finish_attaches``). A capability formed for cognition, or anything outside a mission's auto_attach scope, waits
for the founder's signed CAPABILITY_ATTACH. That attach resumed the mission, since ``Genesis.resolve`` and
``serving()`` see an attached capability. But nothing recorded that the deficit was resolved: the deficit stayed
open for good, and the closure never counted as formed by Genesis (``greg/path.py`` genesis_closure).

Acceptance (the packet): "A founder attach that clears a deficit records ``deficit.resolved`` with the
original-mission resume, exactly once across restart."
"""
from __future__ import annotations

import pytest

pytest.importorskip("scipy")
pytest.importorskip("ortools")

from greg import genesis as G  # noqa: E402
from greg.body import Body  # noqa: E402
from greg.cognition import assignment as A  # noqa: E402
from tests.greg_fixtures import Clock, drop, make_body, signed  # noqa: E402
from tests.unit.test_greg_cognition_genesis import COSTS, SCIPY, compile_mission, index  # noqa: E402,F401

GEOMETRY = {"geometry": "optimization", "subgeometry": "assignment"}


def resolutions(body):
    return [e.payload for e in body.journal.replay("deficit.resolved")]


def deficits(body):
    return {e.payload["mission_id"]: e.payload["deficit_id"] for e in body.journal.replay("deficit.opened")}


def seq_of(body, kind):
    seq = {r.payload.get("event_id"): r.seq for r in body.ledger.by_type("event")}
    return [seq[e.event_id] for e in body.journal.replay(kind)]


def run(body, clock, n):
    for _ in range(n):
        body.tick()
        clock.advance(31)


def blocked_body(tmp_path, *missions):
    home, key, body_id, _ = make_body(tmp_path)
    for mission_id, data in missions:
        drop(home, signed(key, body_id, "MISSION", compile_mission(mission_id, GEOMETRY, data)))
    return home, key, body_id


def test_a_founder_attach_resolves_the_deficit_once_before_the_original_mission_closes(tmp_path, index):
    home, key, body_id = blocked_body(tmp_path, ("m:assign", {"costs": COSTS}))
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        run(body, clock, 3)
        assert body.registry.state[SCIPY] == "VERIFIED"                    # formed for cognition: GREG never attaches
        assert resolutions(body) == []
        body.apply(signed(key, body_id, "CAPABILITY_ATTACH", {"capability_id": SCIPY}))
        [resolved] = resolutions(body)                                      # recorded with the attach, not later
        assert resolved["deficit_id"] == deficits(body)["m:assign"]
        assert resolved["capability_id"] == SCIPY and resolved["mission_id"] == "m:assign"
        assert resolved["resume"] == "original mission" and resolved["by"] == "founder command"
        [attach] = [e for e in body.journal.replay("capability.state")
                    if e.payload["capability_id"] == SCIPY and e.payload["state"] == "ATTACHED"]
        assert resolved["command_digest"] == attach.payload["command_digest"]
        [accepted] = [e.payload for e in body.journal.replay("command.accepted")
                      if e.payload["digest"] == attach.payload["command_digest"]]
        assert resolved["at"] == accepted["accepted_at"]                  # the Body's clock at the attach, the clock
        assert "completed_at_restart" not in resolved                     # its deficit opened on
        run(body, clock, 3)
        assert body.engine.book.missions["m:assign"].status == "ACHIEVED"
        assert len(resolutions(body)) == 1
        [resolved_at] = seq_of(body, "deficit.resolved")
        [achieved_at] = seq_of(body, "mission.achieved")
        assert resolved_at < achieved_at                                   # the deficit closed, then the mission
    with Body(home, clock=clock) as body:                                  # restart: nothing re-recorded
        body.boot()
        run(body, clock, 2)
        assert len(resolutions(body)) == 1


def test_one_attach_resolves_every_open_deficit_it_was_offered_for(tmp_path, index):
    home, key, body_id = blocked_body(tmp_path, ("m:first", {"costs": COSTS}),
                                      ("m:second", {"costs": [[0.5, 2.25], [1.75, 0.125]], "maximize": True}))
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        run(body, clock, 3)
        body.apply(signed(key, body_id, "CAPABILITY_ATTACH", {"capability_id": SCIPY}))
        run(body, clock, 3)
        assert {m: body.engine.book.missions[m].status for m in ("m:first", "m:second")} == \
            {"m:first": "ACHIEVED", "m:second": "ACHIEVED"}
        assert sorted((r["mission_id"], r["deficit_id"], r["capability_id"]) for r in resolutions(body)) == \
            sorted((m, d, SCIPY) for m, d in deficits(body).items())


def test_a_body_killed_between_the_attach_and_its_resolution_completes_it_once_on_restart(tmp_path, index,
                                                                                         monkeypatch):
    home, key, body_id = blocked_body(tmp_path, ("m:assign", {"costs": COSTS}))
    clock = Clock()
    with monkeypatch.context() as crash:
        # the attach is durable, the body dies before Genesis hears it
        crash.setattr(G.Genesis, "founder_attached", lambda self, capability_id, now=None: [])
        with Body(home, clock=clock) as body:
            body.boot()
            run(body, clock, 3)
            body.apply(signed(key, body_id, "CAPABILITY_ATTACH", {"capability_id": SCIPY}))
            assert body.registry.state[SCIPY] == "ATTACHED" and resolutions(body) == []
    with Body(home, clock=clock) as body:
        body.boot()
        [resolved] = resolutions(body)                                     # completed at restore, before any tick
        assert resolved["mission_id"] == "m:assign" and resolved["capability_id"] == SCIPY
        assert resolved["resume"] == "original mission" and resolved["completed_at_restart"]
        [attach] = [e for e in body.journal.replay("capability.state")
                    if e.payload["capability_id"] == SCIPY and e.payload["state"] == "ATTACHED"]
        assert resolved["at"] == attach.occurred_at                       # dated when the attach happened
        run(body, clock, 3)
        assert body.engine.book.missions["m:assign"].status == "ACHIEVED"
    with Body(home, clock=clock) as body:
        body.boot()
        run(body, clock, 1)
        assert len(resolutions(body)) == 1


def test_an_attach_that_does_not_serve_the_deficit_resolves_nothing(tmp_path, index):
    home, key, body_id = blocked_body(tmp_path, ("m:assign", {"costs": COSTS}))
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        run(body, clock, 3)
        other = next(cid for cid, state in body.registry.state.items()
                     if state == "VERIFIED" and cid != SCIPY and body.registry.manifests[cid].function != A.FUNCTION)
        body.apply(signed(key, body_id, "CAPABILITY_ATTACH", {"capability_id": other}))
        assert resolutions(body) == []                                     # not a candidate for this deficit
        body.apply(signed(key, body_id, "CAPABILITY_ATTACH", {"capability_id": SCIPY}))
        body.apply(signed(key, body_id, "CAPABILITY_DETACH", {"capability_id": SCIPY}))
        assert len(resolutions(body)) == 1                                 # a later detach unrecords nothing


def test_a_founder_attach_of_a_capability_that_cannot_run_resolves_nothing(tmp_path, index, monkeypatch):
    home, key, body_id = blocked_body(tmp_path, ("m:assign", {"costs": COSTS}))
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        run(body, clock, 3)
        manifest = body.registry.manifests[SCIPY]
        monkeypatch.setattr(type(manifest), "available", lambda self: (False, "the package was removed"))
        body.apply(signed(key, body_id, "CAPABILITY_ATTACH", {"capability_id": SCIPY}))
        assert body.registry.state[SCIPY] == "ATTACHED" and resolutions(body) == []


def test_a_need_served_otherwise_is_not_credited_to_an_attach_genesis_never_formed_for_it(tmp_path, index,
                                                                                         monkeypatch):
    """Something else serves the need, and the founder attaches a capability Genesis never verified, offered or
    awaited for this deficit: no resolution names it, so path and compounding never count it as formed."""
    home, key, body_id = blocked_body(tmp_path, ("m:assign", {"costs": COSTS}))
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        run(body, clock, 3)
        other = next(cid for cid, state in body.registry.state.items()
                     if state == "VERIFIED" and cid != SCIPY and body.registry.manifests[cid].function != A.FUNCTION)
        monkeypatch.setattr(G.Genesis, "serving", lambda self, mission_id, function: other)
        body.apply(signed(key, body_id, "CAPABILITY_ATTACH", {"capability_id": other}))
        assert body.registry.state[other] == "ATTACHED" and resolutions(body) == []


def test_an_attached_candidate_that_cannot_run_is_not_named_even_when_the_need_is_served(tmp_path, index,
                                                                                         monkeypatch):
    """The founder attaches the formed candidate, it cannot run, and another method serves the need: the
    resolution would name a capability that serves nothing, so none is recorded."""
    home, key, body_id = blocked_body(tmp_path, ("m:assign", {"costs": COSTS}))
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        run(body, clock, 3)
        manifest = body.registry.manifests[SCIPY]
        monkeypatch.setattr(type(manifest), "available", lambda self: (False, "the package was removed"))
        monkeypatch.setattr(G.Genesis, "serving", lambda self, mission_id, function: "some.other.method")
        body.apply(signed(key, body_id, "CAPABILITY_ATTACH", {"capability_id": SCIPY}))
        assert body.registry.state[SCIPY] == "ATTACHED" and resolutions(body) == []


def test_an_attach_that_leaves_the_need_unserved_resolves_nothing(tmp_path, index, monkeypatch):
    """The candidate is attached and can run, yet the need is not served (for a cognition residual: the compile
    already tried it without a certified answer). The deficit stays open."""
    home, key, body_id = blocked_body(tmp_path, ("m:assign", {"costs": COSTS}))
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        run(body, clock, 3)
        monkeypatch.setattr(G.Genesis, "serving", lambda self, mission_id, function: None)
        body.apply(signed(key, body_id, "CAPABILITY_ATTACH", {"capability_id": SCIPY}))
        assert body.registry.state[SCIPY] == "ATTACHED" and resolutions(body) == []


@pytest.mark.parametrize("end", ["ABANDONED", "SUPERSEDED"])
def test_an_attach_after_the_founder_ended_the_mission_claims_no_resume(tmp_path, index, end):
    """The founder ended the mission, then attached the capability it had waited for: there is no original mission
    to resume, so no resolution says one resumes, live or at restart."""
    home, key, body_id = blocked_body(tmp_path, ("m:assign", {"costs": COSTS}))
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        run(body, clock, 3)
        body.apply(signed(key, body_id, "LIFECYCLE", {"mission_id": "m:assign", "state": end}))
        body.apply(signed(key, body_id, "CAPABILITY_ATTACH", {"capability_id": SCIPY}))
        assert body.registry.state[SCIPY] == "ATTACHED" and resolutions(body) == []
    with Body(home, clock=clock) as body:
        body.boot()
        assert resolutions(body) == []
