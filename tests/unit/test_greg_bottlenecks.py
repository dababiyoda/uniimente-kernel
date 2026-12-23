"""Directive sections 60 and 62: GREG measures what keeps its missions waiting and asks about it.

Section 60: "Mature GREG may legitimately say: ... Building this adapter costs approximately X. ... A human employee
is currently the bottleneck." Section 62: "What recurring bottleneck blocks the core mission? Then compare: internal
process; software; external provider; partnership; service; company; nonprofit; shared infrastructure; institution.
Do not create legal entities because organizational complexity feels sophisticated."

Every test here fails on a tree without ``greg/bottlenecks.py`` (the module, the two ask kinds and the body loop's
call are all new).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from events.spine import EventSpine
from greg import asks, bottlenecks
from greg.body import Body
from greg.journal import Journal, iso
from provenance.ledger import EvidenceLedger
from tests.greg_fixtures import Clock, make_body

T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)


def journal() -> Journal:
    return Journal(EventSpine(EvidenceLedger("bottleneck-fixture")), actor="spiffe://uniimente.internal/t")


def ask(j, rid, mission_id, *, at, kind="HUMAN_WORK", resource="human_worker"):
    message = asks.resource_request(
        request_id=rid, kind=kind, resource=resource, mission_id=mission_id,
        why_now="the mission needs a deliverable a person makes",
        recommendation="assign the work", evidence={"step": rid},
        options=[{"option": "assign it", "cost": "a person's time", "expected_effect": "the work is done"},
                 {"option": "do nothing", "cost": "none", "expected_effect": "the mission waits"}],
        expected_effect="the mission continues", uncertainty="how long the work takes",
        authority_requested={"spend": "none requested"},
        consequence_of_no_response="the mission keeps waiting", created_at=iso(at))
    if resource is None:
        message.pop("resource")
    return asks.record(j, message)


def withdraw(j, rid, mission_id, *, at):
    j.record("decision.withdrawn", {"request_id": rid, "mission_id": mission_id, "why": "work observed",
                                    "evidence": [], "at": iso(at)}, key=[rid, "withdrawn"])


def achieved(j, mission_id, *, at):
    j.record("mission.achieved", {"mission_id": mission_id, "evidence": [], "at": iso(at)},
             key=[mission_id, "achieved"])


def mine(j, kind=None):
    return [e.payload for e in j.replay("decision.requested")
            if e.payload["kind"] in (kind and (kind,) or bottlenecks.OWN_KINDS)]


def human_wait(j, n, *, start, hours=3, prefix="m"):
    """``n`` missions each held ``hours`` on a person's work, closed when the work was observed."""
    for i in range(n):
        mid, rid = f"{prefix}{i}", f"req-{prefix}{i}"
        ask(j, rid, mid, at=start)
        withdraw(j, rid, mid, at=start + timedelta(hours=hours))


def test_waiting_is_attributed_to_its_cause_from_ask_to_close():
    j = journal()
    human_wait(j, 2, start=T0)                                                   # 2 x 3 h on a person
    ask(j, "req-d", "m9", at=T0, kind="NO_STRATEGY", resource=None)              # a decision, ended with its mission
    achieved(j, "m9", at=T0 + timedelta(hours=1))
    table = bottlenecks.attribute(j, T0 + timedelta(hours=10))
    assert list(table) == ["human:human_worker", "decision:NO_STRATEGY"]
    assert table["human:human_worker"] == {"seconds": 21600.0, "missions": ["m0", "m1"], "asks": 2}
    assert table["decision:NO_STRATEGY"]["seconds"] == 3600.0


def test_an_open_ask_waits_until_now_and_asks_without_a_mission_are_not_counted():
    j = journal()
    ask(j, "req-open", "m0", at=T0)
    ask(j, "req-free", None, at=T0, kind="COMPUTE", resource="compute")
    table = bottlenecks.attribute(j, T0 + timedelta(hours=5))
    assert table == {"human:human_worker": {"seconds": 18000.0, "missions": ["m0"], "asks": 1}}


def test_a_person_as_the_largest_cause_raises_one_human_bottleneck_ask_with_its_options():
    j = journal()
    human_wait(j, 2, start=T0)
    shown = bottlenecks.recommend(j, now=T0 + timedelta(hours=4))
    [request] = mine(j, bottlenecks.HUMAN_BOTTLENECK)
    assert [s["kind"] for s in shown] == [bottlenecks.HUMAN_BOTTLENECK]
    assert request["resource"] == "human_worker" and request["mission_id"] is None
    assert request["evidence"]["cause"] == "human:human_worker"
    costs = {o["option"].split(" (")[0]: o["cost"] for o in request["options"]}
    assert costs["build automation for the part software can do"].startswith("unpriced")
    assert any(c.startswith("none") for c in costs.values())
    assert "hire" in request["authority_requested"] and "spend" in request["authority_requested"]
    assert not list(j.replay("ask.wording_withheld"))                          # passes the section 60 screen
    assert asks.ANSWER_ONLY_RECORDS[bottlenecks.HUMAN_BOTTLENECK]
    assert bottlenecks.recommend(j, now=T0 + timedelta(hours=5)) == []          # one open ask per cause


def test_the_build_option_is_priced_from_this_bodys_own_build_history():
    j = journal()
    for did, cost, hours in (("d1", 2.0, 2), ("d2", 4.0, 4)):
        j.record("deficit.opened", {"deficit_id": did, "mission_id": "x", "function": "f", "at": iso(T0)},
                 key=[did, "opened"])
        j.record("genesis.built", {"deficit_id": did, "cost_usd": cost}, key=[did, "built"])
        j.record("deficit.resolved", {"deficit_id": did, "at": iso(T0 + timedelta(hours=hours))},
                 key=[did, "resolved"])
    history = bottlenecks.build_history(j)
    assert history == {"builds": 2, "priced": 2, "timed": 2, "median_cost_usd": 3.0, "median_seconds": 10800.0}
    human_wait(j, 2, start=T0)
    bottlenecks.recommend(j, now=T0 + timedelta(hours=4))
    [request] = mine(j, bottlenecks.HUMAN_BOTTLENECK)
    build = next(o for o in request["options"] if o["option"].startswith("build automation"))
    assert build["cost"].startswith("approximately $3.00 per capability (median of 2 build(s)")
    assert "3.0 h median" in build["cost"]


def test_no_ask_below_the_declared_thresholds():
    j = journal()
    human_wait(j, 1, start=T0, hours=5)                         # one mission only
    assert bottlenecks.recommend(j, now=T0 + timedelta(hours=6)) == []
    j2 = journal()
    human_wait(j2, 3, start=T0, hours=0.1)                      # three missions, 18 minutes in all
    assert bottlenecks.recommend(j2, now=T0 + timedelta(hours=6)) == []


def test_no_human_ask_when_a_person_is_not_the_largest_cause():
    j = journal()
    human_wait(j, 2, start=T0, hours=1)
    for i in range(2):
        ask(j, f"req-c{i}", f"c{i}", at=T0, kind="COMPUTE", resource="compute")
        withdraw(j, f"req-c{i}", f"c{i}", at=T0 + timedelta(hours=5))
    shown = bottlenecks.recommend(j, now=T0 + timedelta(hours=6))
    assert bottlenecks.HUMAN_BOTTLENECK not in [s["kind"] for s in shown]


def test_a_cause_blocking_three_missions_starts_with_the_cheapest_form_and_never_forms_an_entity():
    j = journal()
    human_wait(j, 3, start=T0)
    bottlenecks.recommend(j, now=T0 + timedelta(hours=4))
    [request] = mine(j, bottlenecks.RECURRING_BOTTLENECK)
    assert [o["option"].split(":")[0] for o in request["options"]] == [
        "internal process", "software", "external provider", "partnership", "service", "company", "nonprofit",
        "shared infrastructure", "institution", "do nothing"]
    assert request["recommendation"].endswith("internal process")
    assert request["evidence"]["recommended_step"] == 0
    assert "never forms" in request["authority_requested"]["legal_entity"]
    assert asks.ANSWER_ONLY_RECORDS[bottlenecks.RECURRING_BOTTLENECK]


def test_the_next_form_is_recommended_only_after_the_last_ask_closed_and_the_cause_recurred():
    j = journal()
    human_wait(j, 3, start=T0)
    bottlenecks.recommend(j, now=T0 + timedelta(hours=4))
    first = {r["kind"]: r for r in mine(j)}
    # Closed by the founder's process: until it closes, nothing new is asked.
    assert bottlenecks.recommend(j, now=T0 + timedelta(hours=40)) == []
    for request in first.values():
        withdraw(j, request["request_id"], None, at=T0 + timedelta(hours=5))
    # Closed, but nothing has recurred since: still nothing.
    assert bottlenecks.recommend(j, now=T0 + timedelta(hours=6)) == []
    # The same cause blocks three later missions: the recommendation moves one form on.
    human_wait(j, 3, start=T0 + timedelta(hours=7), prefix="n")
    bottlenecks.recommend(j, now=T0 + timedelta(hours=11))
    second = [r for r in mine(j, bottlenecks.RECURRING_BOTTLENECK) if r["request_id"]
              != first[bottlenecks.RECURRING_BOTTLENECK]["request_id"]]
    assert len(second) == 1 and second[0]["recommendation"].endswith("software")
    assert second[0]["evidence"]["recommended_step"] == 1
    assert second[0]["evidence"]["attribution"]["missions"] == ["n0", "n1", "n2"]


def test_its_own_asks_are_never_counted_as_a_cause():
    j = journal()
    human_wait(j, 3, start=T0)
    bottlenecks.recommend(j, now=T0 + timedelta(hours=4))
    assert set(bottlenecks.attribute(j, T0 + timedelta(days=30))) == {"human:human_worker"}


def test_the_body_loop_raises_the_ask_on_a_telemetry_turn(tmp_path, monkeypatch):
    home, key, body_id, data = make_body(tmp_path)
    clock = Clock(T0 + timedelta(hours=4))
    with Body(home, clock=clock) as b:
        human_wait(b.journal, 2, start=T0)
    # An awake goal keeps the turn active; a body with nothing live measures nothing (directive section 29).
    monkeypatch.setattr(Body, "tick", lambda self: {"missions": [], "gravity": {}})
    Body(home, clock=clock).run(tick_seconds=0, max_ticks=1, telemetry_every=2)   # the first active turn
    with Body(home, clock=clock) as b:
        kinds = [e.payload["kind"] for e in b.journal.replay("decision.requested")]
    assert bottlenecks.HUMAN_BOTTLENECK in kinds
