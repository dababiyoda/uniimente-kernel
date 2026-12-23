"""The founder's second achievement, measured: a different, later mission is cheaper because an earlier one formed a capability.

Mission A asks for a function GREG does not have. Capability Genesis builds it (one wrong candidate is refused,
the second passes the founder-frozen held-out vectors), attaches it and A closes. The body restarts. Mission B is
a different mission (another document, another check) that needs the same function: it closes with no deficit and
no builder call, and ``greg.compounding`` prices what A paid that B did not. The counterfactual is run, not
assumed: B alone on a body that never formed the capability opens the deficit and calls the builder. Negative
controls cover a rerun of A's procedure, a B registered before the capability existed, a B that formed its own,
and a quarantined capability. Test keys: the result is a structural candidate, never the founder's tier.
"""
from __future__ import annotations

import json
from datetime import datetime

from greg import builders, compounding, tribunal
from greg.body import Body
from tests.greg_fixtures import Clock, drop, make_body, mission, signed
from tests.unit.test_greg_genesis_builder import CONTRACT, FUNCTION, GOOD, WRONG, _mission as mission_a


def mission_b(data, mid="m:release", doc="RELEASE.md", check_id="release-blockers-counted", expected=2):
    path = data / doc
    path.write_text("# Release\n- [ ] sign notes\n- [x] tag\n+ [ ] publish checksums\n")
    check = {"check_id": check_id, "description": "the release blockers still open are known",
             "sensor": {"function": FUNCTION, "params": {"path": str(path)}, "target": f"fs:{doc}"},
             "predicate": {"op": "equals", "field": "unchecked", "value": expected}}
    spec = mission(mid, checks=[check], strategies=[], ceiling="read_only", budget=1.0,
                   capabilities=["fs.read", f"built.{FUNCTION}.*"], auto_attach=True)
    spec["capability_specs"] = [dict(CONTRACT)]
    return spec


def run(home, builder, ticks=4):
    clock = Clock()
    body = Body(home, clock=clock, builder=builder).open()
    body.boot()
    for _ in range(ticks):
        clock.advance(30)
        body.tick()
    return body


def states(body):
    return {m["mission_id"]: m["state"] for m in body.tick()["missions"]}


def test_a_different_later_mission_reuses_the_formed_capability_and_pays_none_of_its_acquisition(tmp_path):
    home, key, body_id, data = make_body(tmp_path)
    drop(home, signed(key, body_id, "MISSION", mission_a(data)))
    first = builders.StaticBuilder(WRONG, GOOD, identity="static-test")
    body = run(home, first)
    assert states(body)["m:runbook"] == "ACHIEVED" and len(first.calls) == 2
    body.close()

    drop(home, signed(key, body_id, "MISSION", mission_b(data)))
    second = builders.StaticBuilder(GOOD, identity="static-test")     # would build; must not be called
    body = run(home, second)
    assert states(body)["m:release"] == "ACHIEVED"
    assert second.calls == []
    j = body.journal
    assert not [e for e in j.replay("deficit.opened") if e.payload["mission_id"] == "m:release"]

    measured = compounding.retained_reuse(j)
    [reuse] = measured["reuses"]
    assert (reuse["formed_in"], reuse["reused_in"], reuse["function"]) == ("m:runbook", "m:release", FUNCTION)
    assert reuse["capability_id"].startswith(f"built.{FUNCTION}.")
    assert reuse["avoided"]["builder_calls"] == 2 and reuse["avoided"]["verifications"] == 2
    assert reuse["avoided"]["build_cost_known"] is True
    assert reuse["avoided"]["blocked_seconds"] is not None
    assert reuse["paid_in_reuse"] == {"builder_calls": 0, "build_cost_usd": 0.0, "verifications": 0,
                                      "blocked_seconds": 0.0, "deficits_opened": 0}
    assert measured["refused"] == [] and measured["compounding"] is True

    tiered = compounding.capability_compounding(j)
    assert tiered["structurally_met"] is True and tiered["met"] is False          # test keys: never founder tier
    assert tiered["evidence_level"] == "STRUCTURAL_CANDIDATE" and tiered["structural_value"] == 1

    report = tribunal.morning_report(j)
    assert [r["reused_in"] for r in report["q9_learned"]["capabilities_reused"]] == ["m:release"]
    body.close()


def test_the_counterfactual_body_without_the_capability_pays_the_acquisition_itself(tmp_path):
    home, key, body_id, data = make_body(tmp_path)
    drop(home, signed(key, body_id, "MISSION", mission_b(data)))
    builder = builders.StaticBuilder(WRONG, GOOD, identity="static-test")
    body = run(home, builder)
    assert states(body)["m:release"] == "ACHIEVED"
    assert len(builder.calls) == 2                                       # the same detour A paid
    assert [e.payload["mission_id"] for e in body.journal.replay("deficit.opened")] == ["m:release"]
    measured = compounding.retained_reuse(body.journal)
    assert measured["reuses"] == [] and measured["compounding"] is False
    assert [f["mission_id"] for f in measured["formed"]] == ["m:release"]
    body.close()


def test_the_same_problem_asked_again_is_not_a_different_mission(tmp_path):
    home, key, body_id, data = make_body(tmp_path)
    drop(home, signed(key, body_id, "MISSION", mission_a(data)))
    body = run(home, builders.StaticBuilder(WRONG, GOOD, identity="static-test"))
    body.close()
    again = mission_a(data)
    again["mission_id"] = "m:runbook-again"
    drop(home, signed(key, body_id, "MISSION", again))
    body = run(home, builders.StaticBuilder(GOOD, identity="static-test"))
    assert states(body)["m:runbook-again"] == "ACHIEVED"
    measured = compounding.retained_reuse(body.journal)
    assert measured["reuses"] == []
    [refused] = measured["refused"]
    assert refused["reused_in"] == "m:runbook-again"
    assert refused["why_not"] == ["the same problem asked again (a replay), not a different mission"]
    body.close()


def test_a_mission_registered_before_the_capability_existed_is_not_credited(tmp_path):
    home, key, body_id, data = make_body(tmp_path)
    drop(home, signed(key, body_id, "MISSION", mission_a(data)))
    drop(home, signed(key, body_id, "MISSION", mission_b(data)))
    body = run(home, builders.StaticBuilder(WRONG, GOOD, identity="static-test"), ticks=6)
    assert set(states(body).values()) == {"ACHIEVED"}
    measured = compounding.retained_reuse(body.journal)
    assert measured["reuses"] == []
    [refused] = measured["refused"]                  # whichever mission formed it, the other was already waiting
    assert refused["why_not"] == ["registered before the capability was formed"]
    body.close()


def test_a_quarantined_capability_is_rebuilt_and_its_later_use_is_not_credited_to_a(tmp_path):
    home, key, body_id, data = make_body(tmp_path)
    drop(home, signed(key, body_id, "MISSION", mission_a(data)))
    body = run(home, builders.StaticBuilder(WRONG, GOOD, identity="static-test"))
    digest = [e.payload for e in body.journal.replay("genesis.built")][-1]["source_sha256"]
    body.close()
    stored = home / "capabilities" / "built" / f"{digest}.py"
    stored.write_text(stored.read_text() + "\nimport os\n")             # tampered: the body quarantines it
    drop(home, signed(key, body_id, "MISSION", mission_b(data)))
    rebuild = builders.StaticBuilder(GOOD, identity="static-test-2")
    body = run(home, rebuild)
    j = body.journal
    assert any(e.payload.get("state") == "QUARANTINED" for e in j.replay("capability.state"))
    measured = compounding.retained_reuse(j)
    assert len(rebuild.calls) == 1 and measured["reuses"] == [], json.dumps(measured["reuses"])
    # B formed the function again itself (same content, same id), so its use belongs to that formation, not A's
    assert sorted(f["mission_id"] for f in measured["formed"]) == ["m:release", "m:runbook"]
    assert measured["refused"] == []
    body.close()


# -- the Mind's path: constructions the founder attaches, answered through cognition.solve (#213's harness) --------

import pytest  # noqa: E402

from scripts import greg_transfer_eval as transfer  # noqa: E402

NAMESPACE = "compounding-test-2026-11-05"        # never the pre-registered experiment's spent namespace


@pytest.fixture(scope="module")
def tasks():
    return transfer.instances(NAMESPACE, {"replay": 1, "same_family": 1, "cross_family": 1, "unrelated": 1})


def mind_body(tmp_path, tier, problem):
    from tests.greg_fixtures import Clock
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    first = transfer.run_mission(home, key, body_id, transfer.task_spec("construction", 0, transfer.CONSTRUCTION,
                                                                        "compounding"), clock)
    second = transfer.run_mission(home, key, body_id, transfer.task_spec(tier, 0, problem, "compounding"), clock)
    return home, clock, first, second


@pytest.mark.parametrize("tier, reused", [
    ("same_family", {"assignment.staffing", "graph.max_flow"}),   # the construction and the engine under it
    ("cross_family", {"graph.max_flow"}),                         # B formed the matching itself; it reused the engine
    ("unrelated", set()),                                         # the negative control: nothing applies
])
def test_the_minds_founder_attached_constructions_are_seen_when_a_later_mission_reuses_them(tmp_path, tasks, tier,
                                                                                          reused):
    home, clock, first, second = mind_body(tmp_path, tier, tasks[tier][0])
    assert first["appraisal"] == second["appraisal"] == "VERIFIED"
    with Body(home, clock=clock) as body:
        measured = compounding.retained_reuse(body.journal)
    construction, task = first["mission_id"], second["mission_id"]
    formed_by_a = {f["function"] for f in measured["formed"] if f["mission_id"] == construction}
    assert formed_by_a == {"assignment.staffing", "graph.max_flow"}
    assert all(f["acquisition"]["founder_attach"] for f in measured["formed"])     # no resolution: the founder attached
    credited = [r for r in measured["reuses"] if (r["formed_in"], r["reused_in"]) == (construction, task)]
    assert {r["function"] for r in credited} == reused
    assert all(r["relation"] == "different procedure" or tier == "same_family" for r in credited)
    if tier == "cross_family":
        assert {f["function"] for f in measured["formed"] if f["mission_id"] == task} == {"assignment.matching"}


def test_a_founder_attached_formation_is_priced_on_the_bodys_own_clock(tmp_path):
    """Packet C1 (#96, 2026-12-15): ``blocked_seconds`` read 0.0 for a formation the founder attached. The deficit's
    start is the Body's clock (``deficit.opened``'s ``at``); the attach's end was the record's emission time, the
    host clock. Under a Body clock ahead of the host clock, as in every test harness that advances it, the span came
    out negative and was clamped to 0.0. Now the end is the Body's own acceptance time for the founder's signed
    attach, so the span is the time the mission actually waited on the Body's clock."""
    home, key, body_id, data = make_body(tmp_path)
    drop(home, signed(key, body_id, "MISSION", mission_a(data, auto_attach=False)))
    clock = Clock()
    body = Body(home, clock=clock, builder=builders.StaticBuilder(WRONG, GOOD, identity="static-test")).open()
    body.boot()
    for _ in range(4):
        clock.advance(30)
        body.tick()
    j = body.journal
    [opened] = [e.payload for e in j.replay("deficit.opened") if e.payload["mission_id"] == "m:runbook"]
    [waiting] = [e.payload for e in j.replay("deficit.awaiting_attach")]
    [cid] = [c for c, m in body.registry.manifests.items() if c.startswith(f"built.{FUNCTION}.")
             and body.registry.state[c] == "VERIFIED"]
    assert waiting["deficit_id"] == opened["deficit_id"] and not j.replay("deficit.resolved")

    clock.advance(3600)                                  # the founder attaches an hour later, by the Body's clock
    drop(home, signed(key, body_id, "CAPABILITY_ATTACH", {"capability_id": cid}))
    for _ in range(3):
        body.tick()
        clock.advance(30)
    assert states(body)["m:runbook"] == "ACHIEVED"
    [accepted] = [e.payload for e in j.replay("command.accepted") if e.payload["kind"] == "CAPABILITY_ATTACH"]
    body.close()

    drop(home, signed(key, body_id, "MISSION", mission_b(data)))
    body = run(home, builders.StaticBuilder(GOOD, identity="static-test"))
    assert states(body)["m:release"] == "ACHIEVED"
    [reuse] = compounding.retained_reuse(body.journal)["reuses"]
    expected = (datetime.fromisoformat(accepted["accepted_at"].replace("Z", "+00:00"))
                - datetime.fromisoformat(opened["at"].replace("Z", "+00:00"))).total_seconds()
    assert expected >= 3600
    assert reuse["avoided"]["founder_attach"] is True
    assert reuse["avoided"]["blocked_seconds"] == round(expected, 3)
    body.close()
