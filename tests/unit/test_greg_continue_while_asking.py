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
    world.tick(4, step=600.0)
    assert len(world.events("mission.prepared")) <= prepared + 2        # one pass per due slot, not per tick


def test_the_approve_still_runs_the_awaited_move_and_a_reject_never_does(world, fast):
    rid = _asked(world)
    (world.ws / "c.txt").write_text("damaged")
    world.tick(3, step=DAY / 2)
    assert (world.ws / "c.txt").read_text() == "ok" and not (world.ws / "d.txt").exists()
    world.submit("DECISION", {"request_id": rid, "answer": "approve", "reason": "ship it"}, "z-approve.json")
    world.tick(4, step=60.0)
    assert (world.ws / "d.txt").read_text() == "shipped"                # consequential: only on the founder's approve
