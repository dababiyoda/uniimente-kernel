"""WU-12 on an in-process Body: a founder critique that names a check closes only fail-before, pass-after (S30.A2), and
a founder-signed review moves the morning window and nothing else (S30.A3; the running process is
tests/integration/test_greg_morning_review_process.py).

Per-test keys, not Alfonso's. Reality: SANDBOX_VERIFIED."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from greg import improvement, tribunal
from greg.body import Body
from greg.founder import COMMAND_KINDS, DEVICE_KINDS
from tests.greg_fixtures import drop, make_body, mission, note_check, signed
from tests.unit.test_greg_missions import Clock

MID = "m:watch"


class Rig:
    def __init__(self, tmp_path):
        self.home, self.key, self.body_id, data = make_body(tmp_path)
        self.file = data / "brief.txt"
        self.clock = Clock()
        self.body = Body(self.home, clock=self.clock).open()
        self.body.boot()

    def send(self, kind, body):
        drop(self.home, signed(self.key, self.body_id, kind, body, now=self.clock.now))
        return self.turn()

    def turn(self):
        self.clock.advance(4000)
        return self.body.tick()

    def events(self, kind):
        return self.body.journal.replay(kind)

    def say(self, text):
        self.file.write_text(text)
        self.turn()

    def watch(self, text="wrong"):
        self.file.write_text(text)
        self.send("MISSION", mission(MID, checks=[note_check("right", self.file, "correct")], strategies=[],
                                     capabilities=["fs.read"], ceiling="read_only",
                                     closure={"kind": "infinite", "cadence_seconds": 3600}))
        return self.events("mission.observed")[0].event_id

    def criticize(self, target, **extra):
        self.send("CRITIQUE", {"target_event_id": target, "verdict": "reject", "evidence_type": "objective_failure",
                               "text": "the brief said the wrong thing", "regression": "the brief says correct",
                               "regression_check": {"mission_id": MID, "check_id": "right"}, **extra})
        return self.events("critique.recorded")[-1].payload if self.events("critique.recorded") else None

    def open_in_report(self):
        return tribunal.morning_report(self.body.journal, self.body.engine)["q11_change"]


@pytest.fixture
def rig(tmp_path):
    r = Rig(tmp_path)
    yield r
    r.body.close()


def test_a_named_check_closes_the_regression_only_after_failing_and_reopens_when_it_fails_again(rig):
    target = rig.watch("wrong")
    history = rig.body.journal.event_hash(target)
    record = rig.criticize(target)
    assert record["regression"]["close_condition"]["kind"] == "check_fail_before_pass_after"
    rig.turn()
    assert not rig.events("critique.regression_closed")                    # still failing: still open
    [row] = rig.open_in_report()
    assert row["check"]["failed"] and "has not passed since" in row["check"]["why_open"]
    rig.say("correct")
    [closed] = [e.payload for e in rig.events("critique.regression_closed")]
    observed = {e.event_id: e.payload["passed"] for e in rig.events("mission.observed")}
    assert observed[closed["proof"]["failed_before"]["event_id"]] is False
    assert observed[closed["proof"]["passed_after"]["event_id"]] is True and closed["authority_changed"] is False
    assert rig.open_in_report() == []
    rig.turn()
    assert len(rig.events("critique.regression_closed")) == 1              # recorded once, not on every tick
    rig.say("wrong again")
    assert len(rig.events("critique.regression_reopened")) == 1 and rig.open_in_report()
    rig.say("correct once more")
    assert len(rig.events("critique.regression_closed")) == 2 and rig.open_in_report() == []
    assert rig.body.journal.event_hash(target) == history                  # the criticized result is still there


def test_a_check_that_never_failed_proves_nothing_and_leaves_the_regression_open(rig):
    rig.criticize(rig.watch("correct"))
    rig.turn()
    assert not rig.events("critique.regression_closed")
    assert "never measured a failure since" in rig.open_in_report()[0]["check"]["why_open"]


@pytest.mark.parametrize("unread", [{"failure_class": "timeout"}, {"declined": "deficit"},
                                    {"detail": "sensor inconclusive (capability fault): x"}])
def test_a_reading_that_decided_nothing_is_not_the_failure(rig, unread):
    rig.criticize(rig.watch("correct"))
    rig.body.journal.record("mission.observed", {"mission_id": MID, "check_id": "right", "passed": False,
                                                 "detail": "", "receipt": None, "at": "2026-01-01T00:00:00Z", **unread},
                            key="unread")
    rig.turn()                                                             # a pass after it
    assert rig.events("mission.observed")[-1].payload["passed"] is True
    assert not rig.events("critique.regression_closed")


def test_a_pass_recorded_before_the_critique_does_not_close_it(rig):
    target = rig.watch("wrong")
    rig.say("correct")
    rig.file.write_text("correct")
    before = len(rig.events("mission.observed"))
    # applied in the same turn as nothing else: only the observations after the critique may close it
    drop(rig.home, signed(rig.key, rig.body_id, "CRITIQUE", {
        "target_event_id": target, "verdict": "reject", "evidence_type": "objective_failure", "text": "t",
        "regression": "r", "regression_check": {"mission_id": MID, "check_id": "right"}}, now=rig.clock.now))
    rig.body.tick()                                                        # no cadence elapsed: no new reading
    assert len(rig.events("mission.observed")) == before
    assert rig.events("critique.recorded") and not rig.events("critique.regression_closed")
    rig.turn()
    assert len(rig.events("critique.regression_closed")) == 1


@pytest.mark.parametrize("named, extra, why", [
    ({"mission_id": "m:nowhere", "check_id": "right"}, {}, "no registered mission"),
    ({"mission_id": MID, "check_id": "other"}, {}, "has no check"),
    ({"mission_id": MID}, {}, "exactly mission_id and check_id"),
    ({"mission_id": MID, "check_id": "right"}, {"regression": ""}, "needs a regression description"),
])
def test_a_check_that_cannot_decide_is_refused_and_records_no_critique(rig, named, extra, why):
    rig.criticize(rig.watch("wrong"), regression_check=named, **extra)
    assert not rig.events("critique.recorded")
    assert why in str(rig.events("command.rejected")[-1].payload)


def test_a_finished_mission_observes_nothing_more_so_its_check_is_refused(rig):
    target = rig.watch("wrong")
    rig.send("LIFECYCLE", {"mission_id": MID, "state": "ABANDONED", "reason": "done"})
    assert rig.criticize(target) is None
    assert "observes nothing more" in str(rig.events("command.rejected")[-1].payload)


def test_a_critique_of_later_work_does_not_inherit_a_failure_already_fixed(rig):
    """Found in review by another session: reading [fail, pass, ...], then a critique of the finished work, closed on
    the next pass although nothing had changed."""
    rig.watch("wrong")
    rig.say("correct")
    rig.criticize(rig.events("mission.observed")[-1].event_id)
    rig.turn()
    assert not rig.events("critique.regression_closed")
    assert "never measured a failure since" in rig.open_in_report()[0]["check"]["why_open"]
    rig.say("wrong")                                                       # now it does show it ...
    rig.say("correct")                                                     # ... and is fixed
    assert len(rig.events("critique.regression_closed")) == 1


def test_a_check_that_compares_with_no_number_is_refused_because_it_can_only_fail():
    def named(value):
        check = {"check_id": "c", "predicate": {"op": "gte", "field": "size", "value": value}}
        book = SimpleNamespace(missions={"m": SimpleNamespace(mission_id="m", status="ACTIVE",
                                                              spec={"success_checks": [check]})})
        return improvement.check_close_condition(book, {"mission_id": "m", "check_id": "c"})
    assert named(3)["check_id"] == "c"
    for value in ("many", True, None):
        with pytest.raises(improvement.ImprovementError, match="not a number"):
            named(value)


def test_a_refused_strategy_exclusion_leaves_no_critique_behind(rig):
    rig.watch("wrong")
    unbound = next(e for e in rig.body.journal.replay() if not e.payload.get("mission_id"))
    assert rig.criticize(unbound.event_id, exclude_strategy="w") is None
    assert "mission-bound" in str(rig.events("command.rejected")[-1].payload) and not rig.events("critique.recorded")


def test_marking_a_report_reviewed_never_marks_what_arrived_after_it_was_made(rig):
    rig.watch("wrong")
    report = tribunal.morning_report(rig.body.journal, rig.body.engine)
    late = rig.body.journal.record("mission.observed", {"mission_id": MID, "check_id": "right", "passed": False,
                                                        "detail": "", "receipt": None, "at": "2026-01-01T00:00:00Z"},
                                   key="late")
    tribunal.mark_reviewed(rig.body.journal, report)
    following = tribunal.morning_report(rig.body.journal, rig.body.engine)["window"]
    assert following["after_event"] == report["window"]["through_event"] != late.event_id
    assert following["events"] >= 2                                        # the late reading and the review itself


# -- the signed review -------------------------------------------------------------------------------------

def review(rig, through=None, **changes):
    through = through or tribunal.morning_report(rig.body.journal, rig.body.engine)["window"]["through_event"]
    body = {"through_event": through, "through_event_hash": rig.body.journal.event_hash(through), **changes}
    rig.send("TRIBUNAL_REVIEWED", body)
    return through


def test_only_the_founder_key_signs_a_review():
    assert "TRIBUNAL_REVIEWED" in COMMAND_KINDS and "TRIBUNAL_REVIEWED" not in DEVICE_KINDS


def test_a_signed_review_moves_the_window_and_closes_nothing_else(rig):
    rig.criticize(rig.watch("wrong"))
    through = review(rig, note="read it")
    [record] = [e.payload for e in rig.events("tribunal.reported")]
    assert record["through_event"] == through and record["signed"] is True and record["note"] == "read it"
    report = tribunal.morning_report(rig.body.journal, rig.body.engine)
    assert report["window"]["after_event"] == through
    assert report["q11_change"]                                            # an open regression survives a review
    assert rig.body.engine.book.missions[MID].status != "ACHIEVED"


def test_what_happened_after_the_report_was_read_stays_in_the_next_one(rig):
    rig.watch("wrong")
    through = tribunal.morning_report(rig.body.journal, rig.body.engine)["window"]["through_event"]
    rig.say("correct")                                                     # recorded after the founder read
    unread = rig.events("mission.observed")[-1].event_id
    review(rig, through)
    events, start = tribunal._window(rig.body.journal)
    assert start == through and unread in {e.event_id for e in events}


@pytest.mark.parametrize("case, why", [("hash", "another ledger"), ("unknown", "retained event"),
                                       ("extra", "exactly through_event"), ("back", "never moves back")])
def test_a_review_that_does_not_fit_this_ledger_is_refused(rig, case, why):
    first = rig.watch("wrong")
    if case == "back":
        review(rig)
        review(rig, first)
        assert len(rig.events("tribunal.reported")) == 1
    else:
        changes = {"hash": {"through_event_hash": "sha256:" + "0" * 64}, "extra": {"approve": "all"},
                   "unknown": {"through_event": "evt-nowhere"}}[case]
        review(rig, first, **changes)
        assert not rig.events("tribunal.reported")
    assert why in str(rig.events("command.rejected")[-1].payload)
