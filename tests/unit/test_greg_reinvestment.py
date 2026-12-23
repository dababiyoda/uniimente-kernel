"""Surplus funds capability investment only by founder decision, with a pre-declared effect measured after (S46.A2).

The venture's books come from a founder-signed TREASURY_REQUIREMENTS and closed cases; the ask is answered by a
founder-signed DECISION through the body; the effect is measured from the ledger on or after the declared date.
GREG moves no money anywhere here.
"""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest

from greg import reinvestment, venture_books
from greg.body import Body
from tests.greg_fixtures import Clock, drop, make_body, signed

TIERS = venture_books.load_waterfall()
TAXES, RESERVES = TIERS[0], TIERS[3]


@pytest.fixture
def venture(tmp_path, monkeypatch):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    cases = {"m:case-a": ("audits", "USD", Decimal(300)), "m:case-b": ("audits", "USD", Decimal(300))}
    monkeypatch.setattr(venture_books, "_closed_cases", lambda journal: dict(cases))   # N3 closures, as books reads them
    # No refund or chargeback since: every case kept its price. While that is undecided the books state no surplus
    # (#418, S46.A1); test_an_undecided_after_life_leaves_nothing_to_invest holds that.
    monkeypatch.setattr(venture_books, "_after_life", lambda journal, mids: {
        m: {"state": "RETAINED", "net": str(cases[m][2])} for m in mids if m in cases})
    body = Body(home, clock=clock).open()
    body.boot()

    def command(kind, payload, name):
        drop(home, signed(key, body_id, kind, payload, now=clock.now), name)
        clock.advance(1)
        body.tick()
    command("TREASURY_REQUIREMENTS", {"venture": "audits", "currency": "USD",
                                      "requirements": {TAXES: "100", RESERVES: "50"}}, "treasury.json")
    try:
        yield body, clock, cases, command
    finally:
        body.close()


def ask(body, clock, **over):
    fields = {"venture": "audits", "currency": "USD", "capability": "acquired.lease.extractor", "amount": "200",
              "metric": "closed_cases", "target": "4", "measure_by": clock.now + timedelta(days=30), "now": clock.now,
              **over}
    return reinvestment.propose(body.journal, **fields)


def test_an_approved_investment_is_kept_only_when_its_declared_effect_was_measured(venture):
    body, clock, cases, command = venture
    [row] = venture_books.books(body.journal)
    assert row["surplus_for_reinvestment"] == "450.00"
    shown = ask(body, clock)
    rid = shown["request_id"]
    [asked] = [e.payload for e in body.journal.replay("decision.requested") if e.payload["request_id"] == rid]
    assert asked["kind"] == "REINVESTMENT" and asked["declared_effect"]["baseline"] == "2"
    assert asked["authority_requested"]["spend"].startswith("none by GREG")
    with pytest.raises(reinvestment.ReinvestmentError, match="approved with a signed DECISION"):
        reinvestment.evaluate(body.journal, rid, now=clock.now + timedelta(days=31))
    command("DECISION", {"request_id": rid, "answer": "approve"}, "decision.json")
    with pytest.raises(reinvestment.ReinvestmentError, match="not before"):
        reinvestment.evaluate(body.journal, rid, now=clock.now)
    cases.update({"m:case-c": ("audits", "USD", Decimal(300)), "m:case-d": ("audits", "USD", Decimal(300))})
    result = reinvestment.evaluate(body.journal, rid, now=clock.now + timedelta(days=31))
    assert result["decision"] == "RETAIN" and result["measured"] == "4" and result["baseline"] == "2"
    assert "not identified" in result["causation"]
    cases.pop("m:case-d")                                       # a later change does not rewrite the evaluation
    assert reinvestment.evaluate(body.journal, rid, now=clock.now + timedelta(days=60)) == result
    assert len(reinvestment.evaluations(body.journal)) == 1


def test_an_investment_that_missed_its_bar_regresses(venture):
    body, clock, _cases, command = venture
    rid = ask(body, clock, target="3")["request_id"]
    command("DECISION", {"request_id": rid, "answer": "approve"}, "decision.json")
    result = reinvestment.evaluate(body.journal, rid, now=clock.now + timedelta(days=30))
    assert result["decision"] == "REGRESS" and result["measured"] == "2" and result["target"] == "3"


def test_a_rejected_or_unsigned_answer_is_never_evaluated(venture):
    body, clock, _cases, command = venture
    rid = ask(body, clock)["request_id"]
    command("DECISION", {"request_id": rid, "answer": "reject"}, "decision.json")
    with pytest.raises(reinvestment.ReinvestmentError, match="approved with a signed DECISION"):
        reinvestment.evaluate(body.journal, rid, now=clock.now + timedelta(days=31))
    other = ask(body, clock, capability="acquired.other")["request_id"]
    body.journal.record("decision.answered", {"request_id": other, "answer": "approve", "command_digest": "forged"},
                        key=[other, "forged"])                  # a recorded answer with no signed DECISION behind it
    with pytest.raises(reinvestment.ReinvestmentError, match="approved with a signed DECISION"):
        reinvestment.evaluate(body.journal, other, now=clock.now + timedelta(days=31))


@pytest.mark.parametrize("over, why", [
    ({"amount": "451"}, "exceeds the surplus 450.00"),
    ({"amount": "0"}, "positive amount"),
    ({"capability": " "}, "positive amount"),
    ({"target": "2"}, "no improvement on the baseline 2"),
    ({"metric": "happiness"}, "metric is one of"),
    ({"venture": "leases"}, "no surplus"),
    ({"measure_by": None}, "later date than now"),
])
def test_an_ask_the_books_cannot_support_is_refused_and_recorded(venture, over, why):
    body, clock, _cases, _command = venture
    if over.get("measure_by", 0) is None:
        over = {"measure_by": clock.now}
    with pytest.raises(reinvestment.ReinvestmentError, match=why):
        ask(body, clock, **over)
    assert [e.payload["why"] for e in body.journal.replay("reinvestment.refused")] and \
        not [e for e in body.journal.replay("decision.requested") if e.payload.get("kind") == "REINVESTMENT"]


def test_no_surplus_while_an_obligation_is_unfunded(venture):
    body, clock, _cases, command = venture
    command("TREASURY_REQUIREMENTS", {"venture": "audits", "currency": "USD",
                                      "requirements": {TAXES: "500", RESERVES: "200"}}, "treasury2.json")
    with pytest.raises(reinvestment.ReinvestmentError, match="no surplus"):
        ask(body, clock, amount="1")


def test_an_undecided_after_life_leaves_nothing_to_invest(venture, monkeypatch):
    """Refunds or chargebacks not yet known for one case: no surplus can be stated, so no investment is asked for."""
    body, clock, cases, _ = venture
    monkeypatch.setattr(venture_books, "_after_life", lambda journal, mids: {
        m: ({"state": "UNDECIDED", "net": None, "why": "statement missing"} if m == "m:case-b" else
            {"state": "RETAINED", "net": str(cases[m][2])}) for m in mids})
    with pytest.raises(reinvestment.ReinvestmentError, match="after-life of m:case-b is undecided"):
        ask(body, clock)
