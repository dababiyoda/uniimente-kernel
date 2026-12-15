"""Ask one precise question, then continue the parts that can move independently (founder directive 2026-11-22,
Mind item 1).

A mission whose consequential move waits on the founder's APPROVAL keeps working, at its own cadence, on the checks
that move does not advance, with in-cone strategies through the Gate only. Before, that preparation ran only when a
Goal Gravity pull was pending (ADR-GOAL-GRAVITY-002), so a mission no goal pulled sat idle on everything else.

Each test drives a real Body with a per-test Ed25519 key (tests.greg_fixtures; NOT Alfonso's key). Passing them proves
the mechanism on this tree; it is not evidence of any external effect.
"""
from __future__ import annotations

from tests.unit.test_greg_goal_gravity import MID, expected_w2_request, fast, world  # noqa: F401

DAY = 86400.0       # the fixture mission's cadence_seconds


def _asked(world):
    world.submit("MISSION", world.mission_spec(), "a-mission.json")
    rid, _ = expected_w2_request(world)
    world.tick(6)
    book = world.book()
    assert book.missions[MID].blocker["request_id"] == rid and getattr(book.missions[MID], "pull", None) is None
    assert [r["request_id"] for r in world.w2_requests()] == [rid]       # the one precise question
    return rid


def test_while_the_founder_decides_an_unpulled_mission_repairs_its_other_check_in_cone(world, fast):
    rid = _asked(world)
    (world.ws / "c.txt").write_text("damaged")
    world.tick(3, step=DAY / 2)                                         # past the mission's own cadence
    assert (world.ws / "c.txt").read_text() == "ok"                     # the independent part moved, through the Gate
    assert not (world.ws / "d.txt").exists()                            # the awaited move never runs unapproved
    assert [r["request_id"] for r in world.w2_requests()] == [rid]      # nothing new was asked
    book = world.book()
    assert book.missions[MID].blocker["request_id"] == rid and rid not in book.answers
    world.tick(1, step=DAY / 2)                                         # the pass after the repair records itself
    prepared = world.events("mission.prepared")
    assert prepared and all(p["awaiting"] == rid for p in prepared)
    repairs = [a for a in world.events("mission.action") if a["mission_id"] == MID and a["action_id"] == "w"]
    assert repairs and repairs[-1]["status"] == "DONE"


def test_the_independent_work_keeps_the_missions_cadence(world, fast):
    _asked(world)
    (world.ws / "c.txt").write_text("damaged")
    world.tick(4, step=600.0)                                           # well inside the day's cadence
    assert (world.ws / "c.txt").read_text() == "damaged"                # no busy loop of re-observation
    prepared = len(world.events("mission.prepared"))
    world.tick(3, step=DAY / 2)
    assert (world.ws / "c.txt").read_text() == "ok"
    observed = len(world.events("mission.observed"))
    world.tick(4, step=600.0)
    assert len(world.events("mission.prepared")) <= prepared + 2        # one pass per due slot, not per tick
    assert len(world.events("mission.observed")) - observed <= 2 * 2    # nor a re-observation of both checks per tick


def test_the_first_pass_waits_one_cadence_after_the_ask_not_the_next_tick(world, fast):
    """The ask has just re-observed every check; another pass on the next tick would only re-read them (a cognition
    sensor re-runs its compile). The first unpulled pass is due one cadence after the ask was raised."""
    _asked(world)                                                        # six ticks, all within the day's cadence
    assert world.events("mission.prepared") == []
    world.tick(3, step=DAY / 2)
    assert len(world.events("mission.prepared")) >= 1                   # and it does come, once the cadence is up


def test_passes_stay_one_per_cadence_long_after_the_first(world, fast):
    """Each pass is timed from the one before it, not only the first: hours after the ask, ten-minute ticks still
    bring one observation pass an hour (an hourly cadence keeps several cadences inside the signed mandate)."""
    spec = world.mission_spec()
    spec["closure"]["cadence_seconds"] = 3600
    world.submit("MISSION", spec, "a-mission.json")
    world.tick(6)
    assert world.book().missions[MID].blocker["type"] == "decision"
    world.tick(18, step=600.0)                                          # three hours: the passes settle into cadence
    observed = len(world.events("mission.observed"))
    world.tick(18, step=600.0)                                          # three more hours
    assert len(world.events("mission.observed")) - observed <= 2 * 4    # about one pass an hour, two checks each


def test_the_approve_still_runs_the_awaited_move_and_a_reject_never_does(world, fast):
    rid = _asked(world)
    (world.ws / "c.txt").write_text("damaged")
    world.tick(3, step=DAY / 2)
    assert (world.ws / "c.txt").read_text() == "ok" and not (world.ws / "d.txt").exists()
    world.tick(1, step=60.0)                                            # a pass that finds nothing more to do
    assert world.events("mission.prepared")
    world.submit("DECISION", {"request_id": rid, "answer": "approve", "reason": "ship it"}, "z-approve.json")
    world.tick(4, step=60.0)
    assert (world.ws / "d.txt").read_text() == "shipped"                # consequential: only on the founder's approve


# -- the same rule while the open question is a CAPABILITY_ATTACH ---------------------------------------------------

def _capability_mission(world):
    from tests.greg_fixtures import mission, note_check, write_strategy
    return mission(MID, checks=[note_check("c", world.ws / "c.txt", "ok"), note_check("d", world.ws / "d.txt", "done")],
                   strategies=[write_strategy("w", "c.txt", "ok", ["c"]),
                               {"action_id": "need", "function": "ledger.reconcile_unknown", "params": {},
                                "target": "workspace:d.txt", "advances": ["d"],
                                "rationale": "a function GREG has no capability for"}],
                   capabilities=["fs.read", "fs.write"], targets=("fs:*", "workspace:*"),
                   closure={"kind": "infinite", "ladder": [["c"], ["d"]], "cadence_seconds": int(DAY)})


def test_while_an_attach_is_asked_the_other_check_is_repaired_in_cone(world, fast):
    world.submit("MISSION", _capability_mission(world), "a-mission.json")
    world.tick(6)
    blocker = world.book().missions[MID].blocker
    assert blocker["type"] == "capability" and blocker["action_id"] == "need"   # the held strategy is named
    asks = [(r["kind"], r["request_id"]) for r in world.events("decision.requested")]
    assert asks == [("CAPABILITY_ATTACH", blocker["request_id"])]                # the one precise question
    (world.ws / "c.txt").write_text("damaged")
    world.tick(3, step=DAY / 2)
    assert (world.ws / "c.txt").read_text() == "ok"                              # the independent part moved
    assert not (world.ws / "d.txt").exists()                                     # the held work never ran
    assert [(r["kind"], r["request_id"]) for r in world.events("decision.requested")] == asks   # nothing new asked
    assert world.book().missions[MID].blocker["request_id"] == blocker["request_id"]
    assert all(p["awaiting"] == blocker["request_id"] for p in world.events("mission.prepared"))


# -- the same rule while the open question is NO_STRATEGY ------------------------------------------------------------

def test_while_no_strategy_is_asked_a_check_that_breaks_later_is_repaired_in_cone(world, fast):
    from tests.greg_fixtures import mission, note_check, write_strategy
    spec = mission(MID, checks=[note_check("c", world.ws / "c.txt", "ok"), note_check("d", world.ws / "d.txt", "done")],
                   strategies=[write_strategy("w", "c.txt", "ok", ["c"]), write_strategy("bad", "d.txt", "wrong", ["d"])],
                   capabilities=["fs.read", "fs.write"], targets=("fs:*", "workspace:*"),
                   closure={"kind": "infinite", "ladder": [["c"], ["d"]], "cadence_seconds": int(DAY)})
    world.submit("MISSION", spec, "a-mission.json")
    world.tick(10)
    blocker = world.book().missions[MID].blocker
    asks = [(r["kind"], r["request_id"]) for r in world.events("decision.requested")]
    assert asks == [("NO_STRATEGY", blocker["request_id"])] and blocker["failing_checks"] == ["d"]
    (world.ws / "c.txt").write_text("damaged")                       # breaks after the ask was raised
    world.tick(3, step=DAY / 2)
    assert (world.ws / "c.txt").read_text() == "ok"                   # the independent part moved
    assert (world.ws / "d.txt").read_text() == "wrong"                # the refuted route is not retried
    assert [(r["kind"], r["request_id"]) for r in world.events("decision.requested")] == asks   # nothing new asked
    assert world.book().missions[MID].blocker["request_id"] == blocker["request_id"]   # the question stays open


# -- the same rule while the open question is SENSOR_FAILURE ---------------------------------------------------------

def test_while_a_sensor_failure_is_asked_a_measured_check_that_breaks_is_repaired(tmp_path, monkeypatch):
    import greg.authority
    from greg.body import Body
    from tests.greg_fixtures import Clock, make_body, mission, note_check, workspace, write_strategy
    from tests.unit.test_greg_missions import events, submit
    monkeypatch.setattr(greg.authority, "OUTPUT_ARTIFACT_BYTES", 64)      # the page past 16 KiB stays unmeasured
    home, key, body_id, data = make_body(tmp_path)
    page = data / "page.txt"
    page.write_text("proof settlement notice delivery party shall net due. " * 400)
    unread = note_check("clean", page, "RECALL NOTICE")
    unread["predicate"]["op"] = "not_contains"
    fixed = workspace(home, "m:sense") / "c.txt"                       # where strategy w writes
    fixed.parent.mkdir(parents=True, exist_ok=True)
    fixed.write_text("ok")
    submit(home, key, body_id, "MISSION", mission("m:sense", checks=[unread, note_check("c", fixed, "ok")],
           strategies=[write_strategy("w", "c.txt", "ok", ["c"])], capabilities=["fs.read", "fs.write"]))
    clock = Clock()
    with Body(home, clock=clock) as body:
        for _ in range(4):
            body.tick()
            clock.advance(600.0)
    [ask] = [r for r in events(home, "decision.requested") if r.get("mission_id") == "m:sense"]
    assert ask["kind"] == "SENSOR_FAILURE"
    fixed.write_text("damaged")                                        # a measured check breaks after the ask
    with Body(home, clock=clock) as body:
        for _ in range(3):
            body.tick()
            clock.advance(DAY / 2)
    assert fixed.read_text() == "ok"                                   # the measured, independent part moved
    assert [r["request_id"] for r in events(home, "decision.requested") if r.get("mission_id") == "m:sense"] \
        == [ask["request_id"]]                                         # nothing new asked; the question stays open


# -- the same rule while the open question is HUMAN_WORK -------------------------------------------------------------

def test_while_a_person_is_asked_to_do_a_step_a_check_that_breaks_is_repaired_in_cone(world, fast):
    from tests.greg_fixtures import mission, note_check, write_strategy
    spec = mission(MID, checks=[note_check("c", world.ws / "c.txt", "ok"), note_check("d", world.ws / "d.txt", "done")],
                   strategies=[write_strategy("w", "c.txt", "ok", ["c"]),
                               {"action_id": "lawyer", "function": "professional.legal_review", "params": {},
                                "target": "workspace:d.txt", "advances": ["d"], "rationale": "only a person may"}],
                   capabilities=["fs.read", "fs.write"], targets=("fs:*", "workspace:*"),
                   closure={"kind": "infinite", "ladder": [["c"], ["d"]], "cadence_seconds": int(DAY)})
    world.submit("MISSION", spec, "a-mission.json")
    world.tick(10)
    blocker = world.book().missions[MID].blocker
    asks = [(r["kind"], r["request_id"]) for r in world.events("decision.requested")]
    assert blocker["type"] == "human_work" and asks == [("HUMAN_WORK", blocker["request_id"])]
    (world.ws / "c.txt").write_text("damaged")                       # breaks while the person's step is open
    world.tick(3, step=DAY / 2)
    assert (world.ws / "c.txt").read_text() == "ok"                   # the independent part moved
    assert not (world.ws / "d.txt").exists()                          # GREG never substitutes for the person
    assert [(r["kind"], r["request_id"]) for r in world.events("decision.requested")] == asks
    assert world.book().missions[MID].blocker["request_id"] == blocker["request_id"]


# -- the same rule while the open question is a cognition deficit's attach ------------------------------------------

def test_while_a_cognition_deficit_is_asked_a_check_that_breaks_is_repaired_in_cone(tmp_path, monkeypatch):
    import json
    from greg.body import Body
    from greg.cognition import compiler
    from tests.greg_fixtures import Clock, drop, make_body, mission, note_check, signed, workspace, write_strategy
    index = tmp_path / "index.json"                                  # an evidence index this test controls
    index.write_text(json.dumps({"genomes": {}, "recipes": {}, "routing": {}}))
    monkeypatch.setattr(compiler, "EVIDENCE_INDEX", index)
    home, key, body_id, _ = make_body(tmp_path)
    fixed = workspace(home, "m:think") / "c.txt"
    fixed.parent.mkdir(parents=True, exist_ok=True)
    fixed.write_text("ok")
    params = {"problem_id": "real:m:think",
              "compile": {"geometry": {"geometry": "optimization", "subgeometry": "assignment"},
                          "data": {"costs": [[7, 3, 9, 4], [2, 8, 6, 5], [6, 4, 3, 8]]}}}
    spec = mission("m:think", checks=[
        {"check_id": "answered", "description": "a competent method answered",
         "sensor": {"capability": "cognition.solve", "target": "cognition:residual", "params": params},
         "predicate": {"op": "equals", "field": "state", "value": "ANSWERED"}},
        note_check("c", fixed, "ok")],
        strategies=[{"action_id": "compile", "capability": "cognition.solve", "target": "cognition:residual",
                     "params": params, "advances": ["answered"], "rationale": "compile the residual geometry"},
                    write_strategy("w", "c.txt", "ok", ["c"])],
        capabilities=["cognition.solve", "fs.read", "fs.write"], targets=("cognition:*", "fs:*", "workspace:*"))
    drop(home, signed(key, body_id, "MISSION", spec))
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        for _ in range(4):
            body.tick()
            clock.advance(31)
        blocker = body.engine.book.missions["m:think"].blocker
        asks = [e.payload["request_id"] for e in body.journal.replay("decision.requested")]
        assert blocker["type"] == "capability" and blocker.get("action_id") == "compile"   # the held strategy
        assert asks == [blocker["request_id"]]
        fixed.write_text("damaged")                                      # breaks while the attach is asked
        for _ in range(3):
            body.tick()
            clock.advance(43200)
        assert fixed.read_text() == "ok"                                   # the independent part moved
        assert [e.payload["request_id"] for e in body.journal.replay("decision.requested")] == asks
        assert body.engine.book.missions["m:think"].blocker["request_id"] == blocker["request_id"]


# -- the same rule while a sensor's capability is missing (its self-repair failed) ----------------------------------

def test_while_a_sensors_capability_is_asked_for_the_other_check_is_repaired_in_cone(tmp_path):
    from greg import builders
    from greg.body import Body
    from tests.greg_fixtures import Clock, drop, make_body, note_check, signed, workspace, write_strategy
    from tests.unit.test_greg_self_repair import BUGGY, _events, _holding, _ticks
    home, key, body_id, data = make_body(tmp_path)
    spec = _holding(data)                                  # one check read by a built capability, 60 s cadence
    fixed = workspace(home, "m:runbook") / "c.txt"
    fixed.parent.mkdir(parents=True, exist_ok=True)
    fixed.write_text("ok")
    spec["success_checks"].append(note_check("c", fixed, "ok"))
    spec["strategies"].append(write_strategy("w", "c.txt", "ok", ["c"]))
    cone = spec["light_cone"]
    cone["max_consequence_class"] = "internal_write"
    cone["capabilities"] = cone["capabilities"] + ["fs.write"]
    cone["targets"] = sorted(set(cone["targets"]) | {"fs:*", "workspace:*"})
    drop(home, signed(key, body_id, "MISSION", spec))
    clock = Clock()
    body = Body(home, clock=clock, builder=builders.StaticBuilder(*[BUGGY] * 6, identity="static-test")).open()
    try:
        body.boot()
        _ticks(body, clock, 4, 30)
        doc = data / "FIRST_MISSION.md"                     # the input outgrows every build: self-repair fails
        doc.write_text(doc.read_text() + "".join(f"- [x] done step {i} with a longer description\n" for i in range(12)))
        _ticks(body, clock, 8)
        blocker = body.engine.book.missions["m:runbook"].blocker
        asks = [a["request_id"] for a in _events(body, "decision.requested")]
        assert blocker["type"] == "capability" and blocker.get("holds_checks") == ["open-items-counted"]
        assert asks == [blocker["request_id"]]
        fixed.write_text("damaged")                          # an independent check breaks meanwhile
        _ticks(body, clock, 6)
        assert fixed.read_text() == "ok"                     # the independent part moved
        assert [a["request_id"] for a in _events(body, "decision.requested")] == asks   # nothing new asked
        assert body.engine.book.missions["m:runbook"].blocker["request_id"] == blocker["request_id"]
    finally:
        body.close()
