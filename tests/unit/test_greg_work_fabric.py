"""Directive section 41, ask S41.A2: "GREG routes tasks, context, dependencies and handoffs across several people with
roles and working hours" (``* task routing; * context; * dependencies; * handoffs;``).

A real Body (canonical journal, Gate, mission engine) runs a mission whose two steps only people may do, the second
requiring the first's deliverable. With the founder's roster on the ledger, each step is routed to someone whose role
covers it, preferring who works now, then whose working window opens first; the handoff carries the step's context,
and the second carries its dependency on the first person's work and where that work sits. Working hours decide when a
handoff is put in front of its person, never whether it exists. The founder's ask stands unchanged and GREG contacts no
one.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from greg import asks
from greg.body import Body, Layout
from greg.missions import RosterError, route_step, validate_mission, validate_roster, work_queue
from greg.templates import human_work
from tests.greg_fixtures import Clock, drop, make_body, signed

MONDAY_3PM_UTC = datetime(2026, 12, 14, 15, 0, tzinfo=timezone.utc)
ALWAYS = {"tz": "UTC", "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"], "start": "00:00", "end": "23:59"}
ROSTER = {"people": [
    {"person_id": "bea", "name": "Bea Photographer", "roles": ["human.photograph_*"], "hours": ALWAYS},
    {"person_id": "dan", "name": "Dan Weekend", "roles": ["human.*"],
     "hours": {"tz": "UTC", "days": ["sat", "sun"], "start": "09:00", "end": "17:00"}},
    {"person_id": "carl", "name": "Carl Counsel", "roles": ["professional.legal_*"],
     "hours": {"tz": "America/New_York", "days": ["mon", "tue", "wed", "thu", "fri"], "start": "13:00", "end": "17:00"}},
    {"person_id": "eve", "name": "Eve Counsel", "roles": ["professional.*"],
     "hours": {"tz": "Asia/Tokyo", "days": ["mon", "tue", "wed", "thu", "fri"], "start": "09:00", "end": "17:00"}},
]}


def run(home, clock, ticks):
    with Body(home, clock=clock) as body:
        for _ in range(ticks):
            body.tick()
            clock.advance(1)


def events(home, kind):
    with Body(home) as body:
        return [e.payload for e in body.journal.replay(kind)]


def queue(home, now, person_id=None):
    with Body(home) as body:
        return work_queue(body.journal, now, person_id)


def set_roster(home, roster=ROSTER):
    with Body(home) as body:
        return body.engine.set_roster(roster, "test-roster-command")


def two_person_mission(home) -> dict:
    """A photo only a person takes, then a legal review that needs the photo: two people, one dependency."""
    spec = human_work(function="human.photograph_meter", purpose="Have the meter photographed, then reviewed",
                      deliverable="meter.jpg", workspace_root=Layout(home).workspace)
    folder = Path(spec["success_checks"][0]["sensor"]["params"]["path"]).parent
    spec["success_checks"][0]["check_id"] = "photo_present"
    spec["strategies"][0].update({"action_id": "photograph", "advances": ["photo_present"]})
    spec["success_checks"].append({"check_id": "review_present", "description": "review.pdf is placed by counsel",
                                   "sensor": {"capability": "fs.read", "params": {"path": str(folder / "review.pdf")},
                                              "target": "fs:review.pdf"},
                                   "predicate": {"op": "equals", "field": "exists", "value": True}})
    spec["strategies"].append({"action_id": "review", "function": "professional.legal_review",
                               "target": "person:professional.legal_review", "requires": ["photo_present"],
                               "advances": ["review_present"], "rationale": "counsel reviews the photographed meter"})
    return validate_mission(spec)


def deliver(path: str, data: bytes):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(data)


def test_steps_route_by_role_and_hours_and_the_handoff_carries_context_and_the_cross_person_dependency(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    set_roster(home)
    spec = two_person_mission(home)
    drop(home, signed(key, body_id, "MISSION", spec, now=MONDAY_3PM_UTC))
    clock = Clock(MONDAY_3PM_UTC)
    run(home, clock, 3)

    # task routing: the photo goes to Bea, who holds the role and works now; Dan holds it too but only on weekends
    [photo] = events(home, "work.handoff_routed")
    [ask] = [r for r in events(home, "decision.requested") if r["kind"] == "HUMAN_WORK"]
    asks.validate(ask)                                              # the founder's ask is unchanged and still stands
    assert photo["request_id"] == ask["request_id"] and photo["action_id"] == "photograph"
    assert photo["person"]["person_id"] == "bea" and photo["role"] == "human.photograph_*"
    assert [c["person_id"] for c in photo["considered"]] == ["bea", "dan"]
    assert photo["considered"][1]["on_hours"] is False and photo["considered"][1]["available_from"] == \
        "2026-12-19T09:00:00Z"                                      # Dan's next window: Saturday 09:00 UTC
    # context: what the work is for and where its deliverable is observed
    [watched] = photo["context"]["deliverable_observed_by"]
    assert photo["context"]["rationale"] == "Have the meter photographed, then reviewed"
    assert photo["context"]["function"] == "human.photograph_meter" and photo["context"]["mission_effect"]
    assert watched["check_id"] == "photo_present" and watched["params"]["path"].endswith("meter.jpg")
    assert photo["handoff_from"] == ["founder"] and photo["depends_on"] == []
    assert photo["contact"].startswith("none; GREG contacts no one")
    [row] = queue(home, clock.now, "bea")
    assert row["state"] == "READY" and photo["unblocks"] == ["review"]
    # overdue-blocker detection: Bea's photo holds up the review; open past the founder's threshold, it is flagged
    with Body(home) as body:
        assert not work_queue(body.journal, clock.now, overdue_after=timedelta(hours=2))[0]["overdue_blocker"]
        late = work_queue(body.journal, clock.now + timedelta(hours=3), overdue_after=timedelta(hours=2))
    assert late[0]["overdue_blocker"] is True and late[0]["state"] == "READY"
    assert queue(home, clock.now, "carl") == []                    # nothing is routed before its dependency is met

    deliver(watched["params"]["path"], b"jpeg")                    # Bea's work arrives
    clock.advance(4000)
    run(home, clock, 6)

    # handoff with a dependency: the review needs Bea's photo; it goes to Carl, whose window opens first
    routed = {h["action_id"]: h for h in events(home, "work.handoff_routed")}
    review = routed["review"]
    assert review["person"]["person_id"] == "carl"
    assert [c["person_id"] for c in review["considered"]] == ["carl", "eve"]
    assert not any(c["on_hours"] for c in review["considered"])   # 11:07 in New York, past 01:00 in Tokyo
    assert review["available_from"] == "2026-12-14T18:00:00Z"     # Carl's 13:00 in New York beats Eve's 09:00 JST
    [dep] = review["depends_on"]
    assert dep == {"action_id": "photograph", "request_id": photo["request_id"], "person_id": "bea",
                   "name": "Bea Photographer", "cross_person": True,
                   "deliverable_observed_by": photo["context"]["deliverable_observed_by"]}
    assert review["handoff_from"] == ["bea"]

    # working hours: the review exists but is not put in front of Carl until his hours
    [bea_row] = queue(home, clock.now, "bea")
    assert bea_row["state"] == "DELIVERED"
    [carl_row] = queue(home, clock.now, "carl")
    assert carl_row["state"] == "OFF_HOURS" and carl_row["ready_at"] == "2026-12-14T18:00:00Z"
    [carl_row] = queue(home, datetime(2026, 12, 14, 18, 30, tzinfo=timezone.utc), "carl")
    assert carl_row["state"] == "READY" and review["unblocks"] == []
    with Body(home) as body:                                      # a step nothing waits on is never an overdue blocker
        [late] = work_queue(body.journal, clock.now + timedelta(days=3), "carl", overdue_after=timedelta(hours=1))
    assert late["overdue_blocker"] is False

    deliver(review["context"]["deliverable_observed_by"][0]["params"]["path"], b"%PDF-1.4 counsel\n")
    clock.advance(4000)
    run(home, clock, 6)
    assert [r["state"] for r in queue(home, clock.now)] == ["DELIVERED", "DELIVERED"]
    assert events(home, "mission.achieved") and not events(home, "mission.action")   # GREG did neither step itself


def test_a_step_no_one_on_the_roster_can_do_is_recorded_unrouted_and_the_founders_ask_stands(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    set_roster(home, {"people": [ROSTER["people"][0]]})           # only Bea, who takes photos
    spec = validate_mission(human_work(function="professional.tax_return", purpose="File this year's return",
                                       deliverable="return.pdf", workspace_root=Layout(home).workspace))
    drop(home, signed(key, body_id, "MISSION", spec, now=MONDAY_3PM_UTC))
    clock = Clock(MONDAY_3PM_UTC)
    run(home, clock, 3)
    [ask] = [r for r in events(home, "decision.requested") if r["kind"] == "HUMAN_WORK"]
    [gap] = events(home, "work.handoff_unrouted")
    assert gap["request_id"] == ask["request_id"] and "no one on the roster" in gap["why"]
    assert not events(home, "work.handoff_routed")
    run(home, clock, 3)
    assert len(events(home, "work.handoff_unrouted")) == 1        # recorded once, like the ask


def test_without_a_roster_nothing_is_routed_and_the_ask_is_as_before(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    drop(home, signed(key, body_id, "MISSION", two_person_mission(home), now=MONDAY_3PM_UTC))
    run(home, Clock(MONDAY_3PM_UTC), 3)
    assert [r["kind"] for r in events(home, "decision.requested")] == ["HUMAN_WORK"]
    assert not events(home, "work.handoff_routed") and not events(home, "work.handoff_unrouted")


def test_routing_prefers_who_works_now_then_the_earliest_window_then_the_lighter_load():
    roster = validate_roster({"people": [
        {"person_id": "a", "name": "A", "roles": ["human.*"], "hours": ALWAYS},
        {"person_id": "b", "name": "B", "roles": ["human.*"], "hours": ALWAYS},
        {"person_id": "c", "name": "C", "roles": ["human.x"],
         "hours": {"tz": "UTC", "days": ["tue"], "start": "09:00", "end": "10:00"}}]})
    person, considered = route_step(roster, "human.x", MONDAY_3PM_UTC, {"a": 2, "b": 1})
    assert person["person_id"] == "b" and [c["person_id"] for c in considered] == ["b", "a", "c"]
    person, _ = route_step(roster, "human.y", MONDAY_3PM_UTC, {})
    assert person["person_id"] == "a"
    assert route_step(roster, "professional.legal_review", MONDAY_3PM_UTC, {}) == (None, [])


@pytest.mark.parametrize("change, why", [
    ({"roles": ["fs.read"]}, "not a pattern over human"),
    ({"roles": ["human*"]}, "not a pattern over human"),
    ({"roles": ["*"]}, "not a pattern over human"),
    ({"hours": {**ALWAYS, "tz": "Mars/Olympus"}}, "unknown time zone"),
    ({"hours": {**ALWAYS, "start": "17:00", "end": "09:00"}}, "start is before end"),
    ({"hours": {**ALWAYS, "days": ["someday"]}}, "distinct days"),
    ({"hours": {**ALWAYS, "start": "9am"}}, "HH:MM"),
    ({"person_id": "has space"}, "unique id"),
])
def test_a_roster_that_could_mislead_routing_is_refused(change, why):
    with pytest.raises(RosterError, match=why):
        validate_roster({"people": [{**ROSTER["people"][0], **change}]})
    with pytest.raises(RosterError, match="unique id"):
        validate_roster({"people": [ROSTER["people"][0], ROSTER["people"][0]]})
    with pytest.raises(RosterError, match="at least one person"):
        validate_roster({"people": []})


def test_a_closed_handoff_is_never_put_in_front_of_anyone_and_only_an_observed_deliverable_is_delivered(tmp_path):
    """Review finding: a handoff whose mission was abandoned stayed READY (and was flagged an overdue blocker), and any
    withdrawal of its ask read as DELIVERED. Now an ended mission's handoff is ENDED, and a withdrawal with the
    deliverable unobserved (a restore, a revocation, a sensor read again) is WITHDRAWN, never DELIVERED."""
    home, key, body_id, _ = make_body(tmp_path)
    set_roster(home)
    first = two_person_mission(home)
    drop(home, signed(key, body_id, "MISSION", first, now=MONDAY_3PM_UTC))
    clock = Clock(MONDAY_3PM_UTC)
    run(home, clock, 3)
    [photo] = events(home, "work.handoff_routed")
    drop(home, signed(key, body_id, "LIFECYCLE", {"mission_id": first["mission_id"], "state": "ABANDONED",
                                                    "reason": "no longer needed"}, now=clock.now))
    run(home, clock, 3)
    with Body(home) as body:
        [row] = work_queue(body.journal, clock.now + timedelta(hours=3), "bea", overdue_after=timedelta(hours=2))
    assert row["request_id"] == photo["request_id"]
    assert row["state"] == "ENDED" and row["overdue_blocker"] is False

    # an ask withdrawn for a reason other than the deliverable (here, as a restore withdraws one) is not delivered
    (tmp_path / "second").mkdir()
    home2, key2, body_id2, _ = make_body(tmp_path / "second")
    set_roster(home2)
    drop(home2, signed(key2, body_id2, "MISSION", two_person_mission(home2), now=MONDAY_3PM_UTC))
    clock2 = Clock(MONDAY_3PM_UTC)
    run(home2, clock2, 3)
    [photo2] = events(home2, "work.handoff_routed")
    with Body(home2) as body:
        body.journal.record("decision.withdrawn", {"request_id": photo2["request_id"],
                                                   "mission_id": photo2["mission_id"], "why": "restored from a backup",
                                                   "at": "2026-12-14T15:05:00Z"},
                            key=[photo2["request_id"], "withdrawn", "test-restore"])
        [row2] = work_queue(body.journal, clock2.now, "bea")
    assert row2["state"] == "WITHDRAWN"
