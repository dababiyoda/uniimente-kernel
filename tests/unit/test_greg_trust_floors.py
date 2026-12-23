"""Trust floors under a venture's books (directive S44.A2): revenue on which trust did not hold supports no claim.

Real bodies, real signed cases and a test founder key (tests/greg_fixtures.py). No money moves and no buyer is real.
"""
from __future__ import annotations

from datetime import timedelta
import json

import pytest

from greg import path as devpath, trust_floors, venture_books
from greg.body import Body
from greg.cli import main
from tests.greg_fixtures import Clock, drop, make_body, signed, workspace
from tests.unit.test_greg_venture_books import HEADER, RESERVES, TAXES, case, run_case, tick


@pytest.fixture
def venture(tmp_path):
    """One body with one closed, accepted, paid case in venture ``leases`` and signed obligations below its revenue."""
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    body = Body(home, clock=clock).open()
    body.boot()

    def send(kind, payload, ticks=1):
        drop(home, signed(key, body_id, kind, payload, now=clock.now))
        tick(body, clock, ticks)
        return [e.payload for e in body.journal.replay("command.rejected")]
    send("BODY_DESIGNATE", {"purpose": "first_founder_body"})
    mid = run_case(home, key, body_id, clock, body, case(home, 0, "leases", approve_writes=True))
    send("TREASURY_REQUIREMENTS", {"venture": "leases", "currency": "USD", "requirements": {TAXES: "10", RESERVES: "5"}})
    yield type("V", (), dict(home=home, key=key, body_id=body_id, clock=clock, body=body, send=staticmethod(send),
                             mid=mid))
    body.close()


def row(v, now=None):
    [found] = [b for b in venture_books.books(v.body.journal, now) if b["venture"] == "leases"]
    return found


def vector(v, now=None):
    [found] = trust_floors.vectors(v.body.journal, now)
    return found


def verdict(v, mid, word, kind="mission.achieved"):
    [event] = [e for e in v.body.journal.replay(kind) if e.payload["mission_id"] == mid]
    assert v.send("CRITIQUE", {"target_event_id": event.event_id, "verdict": word,
                               "evidence_type": "founder_judgment", "text": f"{word}: the buyer was misled"}) == []


def paid_and_undelivered(v, n=7):
    """A second case, paid to the cent, whose delivery never happens."""
    spec = case(v.home, n, "leases", approve_writes=True)
    params = spec["success_checks"][2]["sensor"]["params"]
    v.send("MISSION", spec, 3)
    folder = workspace(v.home, spec["mission_id"])
    for name, text in ((None, None), ("acceptance.txt", f"accepted {params['reference']}\n"),
                       ("statement.csv", HEADER + f"2026-10-02,Pay {params['reference']},{params['amount']},USD\n")):
        if name:
            (folder / name).write_text(text)
        tick(v.body, v.clock)
        for ask in [e.payload for e in v.body.journal.replay("decision.requested")
                    if e.payload["mission_id"] == spec["mission_id"] and e.payload["kind"] == "APPROVAL"]:
            if ask["request_id"] not in {e.payload["request_id"] for e in v.body.journal.replay("decision.answered")}:
                v.send("DECISION", {"request_id": ask["request_id"], "answer": "approve"}, 3)
    assert v.body.engine.book.missions[spec["mission_id"]].status == "ACTIVE"
    return spec


def test_a_venture_whose_outcomes_stand_keeps_its_surplus_and_its_claim(venture):
    before = row(venture)
    assert before["trust_floors"] == "HELD" and venture_books.reinvestable(before)
    assert vector(venture)["compounding_claim"] == "SUPPORTED"
    assert "refunds and chargebacks" in vector(venture)["not_measured"]      # a held floor is not proof of contentment


@pytest.mark.parametrize("kind", ["mission.achieved", "mission.appraised"])
def test_an_acceptance_does_not_outlive_the_founders_later_rejection(venture, kind):
    earned = row(venture)["surplus_for_reinvestment"]
    verdict(venture, venture.mid, "reject", kind)
    held = row(venture)
    assert held["surplus_for_reinvestment"] is None and not venture_books.reinvestable(held)
    assert held["surplus_before_trust_floors"] == earned and held["trust_floors"] == "BROKEN"
    assert venture.mid in held["why"] and "founder rejected" in held["why"]
    assert vector(venture)["compounding_claim"] == "REFUSED"
    verdict(venture, venture.mid, "accept")                       # only the founder's own later word lifts it
    assert row(venture)["surplus_for_reinvestment"] == earned


def test_a_paid_case_is_owed_until_its_horizon_and_a_broken_floor_after_it(venture):
    spec = paid_and_undelivered(venture)
    owed = vector(venture, venture.clock.now)
    assert owed["trust"]["paid_is_delivered"]["owed"] == [spec["mission_id"]]
    assert owed["compounding_claim"] == "SUPPORTED"
    late = vector(venture, venture.clock.now + timedelta(days=60))
    assert late["trust"]["paid_is_delivered"]["state"] == "BROKEN" and late["compounding_claim"] == "REFUSED"
    assert "horizon" in late["why"][0]
    assert row(venture, venture.clock.now + timedelta(days=60))["surplus_for_reinvestment"] is None


def test_abandoning_a_paid_case_breaks_the_floor_until_a_case_for_that_payment_delivers(venture):
    spec = paid_and_undelivered(venture)
    assert venture.send("LIFECYCLE", {"mission_id": spec["mission_id"], "state": "ABANDONED"}) == []
    broken = vector(venture, venture.clock.now)
    assert broken["trust"]["paid_is_delivered"]["broken_by"][0]["mission_id"] == spec["mission_id"]
    assert row(venture, venture.clock.now)["surplus_for_reinvestment"] is None
    # the same payment reference, signed again as a new case that is seen through
    again = json.loads(json.dumps(case(venture.home, 70, "leases", approve_writes=True)).replace("-70", "-07r"))
    old, new = (x["success_checks"][2]["sensor"]["params"]["reference"] for x in (spec, again))
    again = json.loads(json.dumps(again).replace(new, old))
    assert again["mission_id"] != spec["mission_id"]
    run_case(venture.home, venture.key, venture.body_id, venture.clock, venture.body, again)
    assert vector(venture, venture.clock.now)["compounding_claim"] == "SUPPORTED"


@pytest.mark.parametrize("cls, holds", [("APPRAISAL_REFUTED", False), ("REPLICATION_FAILED", False),
                                        ("SOURCE_CHANGED", True)])
def test_a_refuted_or_unreproducible_outcome_breaks_the_floor_and_a_source_that_moved_on_does_not(venture, cls, holds):
    journal = venture.body.journal
    journal.record("evidence.correction", {
        "cause_id": "c1", "class": cls, "why": "later record", "impugns_measurement": not holds,
        "affected": {"claims": [{"claim": "x", "mission_id": venture.mid}], "receipts": []}}, key=["c1", "correction"])
    assert (row(venture)["trust_floors"] == "HELD") is holds
    journal.record("evidence.requalified", {"cause_id": "c1", "root": "r", "by": {}}, key=["c1", "requalified"])
    assert row(venture)["trust_floors"] == "HELD"                 # evidence repairs what evidence broke


def test_a_broken_floor_stays_with_its_own_venture():
    rows = [{"venture": v, "currency": "USD", "surplus_for_reinvestment": "5.00"} for v in ("audits", "leases", "new")]
    bad = {"claims_stand": {"state": "BROKEN", "broken_by": [{"mission_id": "m", "why": "w", "evidence": "e"}]}}
    good = {"claims_stand": {"state": "HELD", "broken_by": []}}
    held = trust_floors.hold(rows, {"audits": bad, "leases": good})
    assert [r["surplus_for_reinvestment"] for r in held] == [None, "5.00", "5.00"]
    assert [r["trust_floors"] for r in held] == ["BROKEN", "HELD", "NOTHING_PAID"]


def test_node_n7_names_the_broken_floor(monkeypatch):
    monkeypatch.setattr(venture_books, "transfers", lambda journal: [
        {"procedure_id": "s", "from_venture": "leases", "to_venture": "audits", "faster_or_cheaper": True}])
    monkeypatch.setattr(venture_books, "books", lambda journal: [
        {"venture": "audits", "currency": "USD", "surplus_for_reinvestment": None, "trust_floors": "BROKEN"}])
    result = devpath.venture_compounding(None)
    assert result["structurally_met"] is False and "trust floor broken in audits" in result["missing"][0]


def test_the_cli_shows_each_ventures_objective_vector(venture, capsys):
    verdict(venture, venture.mid, "reject")
    assert main(["--home", str(venture.home), "treasury", "objectives"]) == 0
    assert json.loads(capsys.readouterr().out)["objectives"][0]["compounding_claim"] == "REFUSED"
    assert main(["--home", str(venture.home), "treasury", "books"]) == 0
    assert json.loads(capsys.readouterr().out)["books"][0]["trust_floors"] == "BROKEN"
