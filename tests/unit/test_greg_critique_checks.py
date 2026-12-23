"""S30.A2: a critique may name a signed success check, and its regression closes only fail-before, pass-after.

Real in-process Body, ledger, Gate and Ed25519 commands (per-test keys, not Alfonso's) under a test clock. The check
is one the criticized mission already runs; the critique never adds a sensor and nothing in its text is executed.
"""
import pytest

from greg import improvement
from greg.body import Body
from greg.tribunal import morning_report
from tests.greg_fixtures import (Clock, drop, make_body, mission, note_check, signed, workspace, write_strategy)

MID = "m:crit"
LOOSE = {"op": "not_contains", "field": "text", "value": "TODO"}


class World:
    """A standing mission whose first strategy writes ``first`` and whose second writes ``second``."""

    def __init__(self, tmp_path, *, first="bad", second="good", want="good"):
        self.home, self.key, self.body_id, _ = make_body(tmp_path)
        self.file, self.clock = workspace(self.home, MID) / "c.txt", Clock()
        self.submit("MISSION", mission(
            MID, checks=[note_check("c", self.file, want)],
            strategies=[write_strategy("sloppy", "c.txt", first, ["c"]),
                        write_strategy("careful", "c.txt", second, ["c"])],
            capabilities=["fs.read", "fs.write"], closure={"kind": "infinite", "cadence_seconds": 60}))

    def submit(self, kind, body):
        env = signed(self.key, self.body_id, kind, body, now=self.clock())
        drop(self.home, env)
        return env

    def run(self, ticks=1, seconds=1.0):
        with Body(self.home, clock=self.clock) as body:
            for _ in range(ticks):
                body.tick()
                self.clock.advance(seconds)

    def events(self, prefix):
        with Body(self.home) as body:
            return body.journal.replay(prefix)

    def action(self, aid):
        return next(e for e in self.events("mission.action") if e.payload["action_id"] == aid)

    def critique(self, target, check, **extra):
        self.submit("CRITIQUE", {"target_event_id": target.event_id, "verdict": "reject",
                                 "evidence_type": "founder_judgment", "text": "this result was wrong",
                                 "regression": {"description": "never again", "check": check}, **extra})

    def report(self):
        with Body(self.home) as body:
            return morning_report(body.journal, body.engine)

    def row(self):
        [row] = self.report()["regression_checks"]
        return row


def kinds(world):
    return [e.type.removeprefix("greg.critique.") for e in world.events("critique.regression_")]


def test_a_named_check_closes_only_after_failing_on_the_criticized_result_and_passing_later(tmp_path):
    w = World(tmp_path)
    w.run(ticks=1)                                              # sloppy wrote "bad"; nothing has read it yet
    target = w.action("sloppy")
    with Body(w.home) as body:
        before = body.journal.event_hash(target.event_id)
    w.critique(target, {"check_id": "c"}, exclude_strategy=True)
    w.run(ticks=6)                                              # the check fails on it; then careful's result passes
    assert kinds(w) == ["regression_baseline", "regression_closed"]
    [baseline], [closed] = w.events("critique.regression_baseline"), w.events("critique.regression_closed")
    readings = [e for e in w.events("mission.observed") if e.payload["check_id"] == "c"]
    by_id = {e.event_id: e for e in readings}
    failed, passed = (by_id[closed.payload["proof"][k]["event_id"]] for k in ("failed_before", "passed_after"))
    assert baseline.payload["failed"] and baseline.payload["event_id"] == failed.event_id
    assert not failed.payload["passed"] and passed.payload["passed"]
    order = [e.event_id for e in w.events("mission.")]
    assert order.index(target.event_id) < order.index(failed.event_id) < order.index(w.action("careful").event_id) \
        < order.index(passed.event_id)
    with Body(w.home) as body:                                  # the historical bad result is untouched
        assert body.journal.event_hash(target.event_id) == before
        assert body.ledger.verify_chain()[0]
    assert w.row()["state"] == "PASSED_AFTER" and w.report()["q11_change"] == []


def test_it_stays_open_while_the_check_still_fails_and_a_later_failure_reopens_it(tmp_path):
    w = World(tmp_path, second="still bad")
    w.run(ticks=1)
    w.critique(w.action("sloppy"), {"check_id": "c"})
    w.run(ticks=4)
    assert kinds(w) == ["regression_baseline"] and w.row()["state"] == "FAILED_BEFORE"
    assert [r["description"] for r in w.report()["q11_change"]] == ["never again"]
    w.file.write_text("good now")                               # the world is right again: the next reading passes
    w.clock.advance(3600)
    w.run(ticks=3)
    assert kinds(w) == ["regression_baseline", "regression_closed"]
    w.file.write_text("drifted")
    w.clock.advance(3600)
    w.run(ticks=2)
    assert kinds(w) == ["regression_baseline", "regression_closed", "regression_reopened"]
    assert w.row()["state"] == "FAILS_AGAIN" and w.report()["q11_change"]


def test_a_tighter_predicate_catches_a_result_the_signed_check_passed(tmp_path):
    """The founder's case: the check passed and the result was still bad. The predicate reads retained receipts."""
    w = World(tmp_path, first="good TODO finish")
    w.run(ticks=4)
    held = w.events("mission.setpoint") + w.events("mission.held")
    target = next(e for e in held if e.payload.get("evidence"))
    w.critique(target, {"check_id": "c", "predicate": LOOSE})
    w.run()
    assert w.row()["state"] == "FAILED_BEFORE"
    w.file.write_text("good and finished")
    w.clock.advance(61)
    w.run(ticks=2)
    assert w.row()["state"] == "PASSED_AFTER"


def test_a_check_that_did_not_fail_on_the_criticized_result_never_closes(tmp_path):
    w = World(tmp_path, first="good")
    w.run(ticks=4)
    w.critique(w.action("sloppy"), {"check_id": "c"})
    w.clock.advance(61)
    w.run(ticks=3)
    assert kinds(w) == ["regression_baseline"]
    row = w.row()
    assert row["state"] == "DID_NOT_FAIL_ON_CRITICIZED_RESULT" and row["open"] and "new critique" in row["next"]
    assert w.report()["q11_change"]                             # still an open obligation, with the reason


def test_a_reading_of_a_later_result_is_no_failure_of_the_criticized_one(tmp_path):
    w = World(tmp_path)
    w.run(ticks=6)
    careful = w.action("careful")
    w.critique(careful, {"check_id": "c"})                      # its own reading passed; sloppy's failure is not it
    w.run(ticks=2)
    assert w.row()["state"] == "DID_NOT_FAIL_ON_CRITICIZED_RESULT"


def test_a_pass_already_on_record_when_the_critique_was_signed_closes_nothing(tmp_path):
    w = World(tmp_path)
    w.run(ticks=6)                                              # sloppy failed, careful passed, both before
    w.critique(w.action("sloppy"), {"check_id": "c"})
    w.run()
    assert kinds(w) == ["regression_baseline"] and w.row()["state"] == "FAILED_BEFORE"
    w.clock.advance(61)
    w.run(ticks=2)                                              # the next standing reading is a later result
    assert w.row()["state"] == "PASSED_AFTER"


def test_an_unmeasured_reading_neither_closes_nor_fails(tmp_path):
    w = World(tmp_path)
    w.run(ticks=1)
    w.critique(w.action("sloppy"), {"check_id": "c"})
    w.run(ticks=1)
    condition = w.events("critique.recorded")[0].payload["regression"]["close_condition"]
    with Body(w.home) as body:
        reading = [e.payload for e in body.journal.replay("mission.observed")][-1]
        judge = lambda **change: improvement._check_verdict(body.journal, condition, {**reading, **change}, None)[0]
        assert judge() is reading["passed"]
        assert judge(detail="sensor UNAVAILABLE: gone") is None
        assert judge(receipt=None) is None and judge(receipt="sha256:" + "0" * 64) is None
        assert judge(passed=not reading["passed"]) is None      # a verdict its own receipt contradicts


@pytest.mark.parametrize("regression", [
    {"description": "x", "check": {"check_id": "nope"}},
    {"description": "x", "check": {"check_id": "c", "command": "touch /tmp/pwned"}},
    {"description": "x", "check": {"check_id": "c", "sensor": {"capability": "fs.read", "target": "fs:other"}}},
    {"description": "x", "check": {"check_id": "c", "predicate": {"op": "shell", "value": "id"}}},
    {"description": "x", "check": "pytest -q"},
    {"description": "x", "check": {"check_id": "c"}, "state": "CLOSED"},
    {"description": " ", "check": {"check_id": "c"}},
])
def test_a_critique_cannot_bring_its_own_sensor_command_or_state(tmp_path, regression):
    w = World(tmp_path)
    w.run(ticks=2)
    w.submit("CRITIQUE", {"target_event_id": w.action("sloppy").event_id, "verdict": "reject",
                          "evidence_type": "founder_judgment", "text": "x", "regression": regression})
    w.run()
    assert not w.events("critique.recorded")
    [rejected] = w.events("command.rejected")
    assert "CritiqueError" in rejected.payload["reason"]


def test_a_check_needs_a_result_it_can_read(tmp_path):
    w = World(tmp_path)
    w.run(ticks=1)
    w.critique(w.events("mission.registered")[0], {"check_id": "c"})
    w.run()
    assert not w.events("critique.recorded") and "criticized result" in w.events("command.rejected")[0].payload["reason"]


def test_a_free_text_regression_works_as_before(tmp_path):
    w = World(tmp_path)
    w.run(ticks=2)
    w.submit("CRITIQUE", {"target_event_id": w.action("sloppy").event_id, "verdict": "reject",
                          "evidence_type": "founder_judgment", "text": "x", "regression": "sloppy writes"})
    w.run(ticks=5)
    report = w.report()
    assert [r["description"] for r in report["q11_change"]] == ["sloppy writes"] and report["regression_checks"] == []
