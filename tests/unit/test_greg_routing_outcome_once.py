"""One routing outcome per receipted execution (found while building Mission G on a real Body, G.G5).

Several strategies may advance one check in signed order, each moving it part of the way (a counter one step moves
and a later step finishes). Each step is blamed "executed but ... still failing" while the check fails, and the
blame's wording follows the latest observation. The routing loop recorded that blame under the execution's fact
identity on every tick; the second, differently worded record raised EventError out of Body.tick, which stopped a
`greg run` Body. The first blame recorded for an execution now stands, and the mission closes.
"""
from __future__ import annotations

from greg.body import Body
from tests.greg_fixtures import Clock, drop, make_body, mission, note_check, signed, workspace, write_strategy


def test_steps_that_each_move_one_check_part_way_close_without_stopping_the_tick(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    ws = workspace(home, "m:steps")
    check = note_check("all", ws / "n.txt", "abc")
    check["predicate"] = {"op": "equals", "field": "text", "value": "abc"}
    strategies = [write_strategy(f"s{i}", "n.txt", text, ["all"]) for i, text in enumerate(("a", "ab", "abc"))]
    drop(home, signed(key, body_id, "MISSION", mission("m:steps", checks=[check], strategies=strategies,
                                                       capabilities=["fs.read", "fs.write"],
                                                       targets=("fs:*", "workspace:*"))))
    clock = Clock()
    with Body(home, clock=clock) as body:
        for _ in range(12):
            body.tick()                      # raised EventError at the second blamed step before the fix
            clock.advance(30)
        outcomes = [e.payload for e in body.journal.replay("routing.outcome") if e.payload["mission_id"] == "m:steps"]
        assert body.appraise("m:steps")["verdict"] == "VERIFIED"
    assert (ws / "n.txt").read_text() == "abc"
    assert sorted(o["action_id"] for o in outcomes) == ["s0", "s1"]       # one each, the first wording kept
    assert len({(o["action_id"], o["receipt"]) for o in outcomes}) == len(outcomes)
