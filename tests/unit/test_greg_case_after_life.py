"""Case after-life (WU-07; directive asks S43.A2 and S46.A1).

A closed business case counted its signed price once. Money can still go back: a refund, a chargeback, a
chargeback won back. ``greg/business_loop.after_life`` re-reads the statement the case's ``paid`` check signed
and nets every later posting carrying the case reference; ``greg/venture_books.books`` runs the waterfall on
revenue net of those reversals, and states no surplus while any case's after-life is undecided.
"""
from __future__ import annotations

from decimal import Decimal
import os

import pytest

from greg import business_loop, venture_books
from greg.body import Body
from tests.greg_fixtures import Clock, drop, make_body, signed
from tests.unit.test_greg_venture_books import HEADER, RESERVES, TAXES, case, run_case, tick

REF = "CASE-AUDITS-CASE-01"


def life(tmp_path, rows: str, *, header: str = HEADER, **extra) -> dict:
    statement = tmp_path / "statement.csv"
    statement.write_text(header + rows)
    return business_loop.after_life({"path": str(statement), "amount": "300.00", "currency": "USD",
                                     "reference": REF, **extra})


PAID = f"2026-10-02,Pay {REF},300.00,USD\n"


def test_a_case_with_no_later_posting_keeps_its_price(tmp_path):
    kept = life(tmp_path, PAID + "2026-10-03,Pay CASE-OTHER-01,999.00,USD\n")
    assert (kept["state"], kept["net"], kept["refunded"], kept["charged_back"]) == ("RETAINED", "300.00", "0", "0")
    assert kept["payment_row"] == 2 and len(kept["sha256"]) == 64


def test_a_partial_refund_is_netted_and_a_full_refund_terminates_the_case(tmp_path):
    part = life(tmp_path, PAID + f"2026-10-09,Refund {REF},-100.00,USD\n")
    assert (part["state"], part["net"], part["refunded"]) == ("PARTIALLY_RETAINED", "200.00", "100.00")
    whole = life(tmp_path, PAID + f"2026-10-09,Refund {REF},-120.00,USD\n2026-10-10,Refund {REF},(180.00),USD\n")
    assert (whole["state"], whole["net"], whole["refunded"]) == ("TERMINATED", "0.00", "300.00")


def test_a_chargeback_is_netted_and_a_won_dispute_restores_no_more_than_was_taken(tmp_path):
    lost = life(tmp_path, PAID + f"2026-10-20,Chargeback {REF},-300.00,USD\n2026-10-20,Dispute fee {REF},-15.00,USD\n")
    assert (lost["state"], lost["net"], lost["charged_back"]) == ("TERMINATED", "-15.00", "315.00")
    won = life(tmp_path, PAID + f"2026-10-20,Chargeback {REF},-300.00,USD\n"
                                f"2026-11-02,Dispute won {REF},300.00,USD\n2026-11-03,Dispute won {REF},50.00,USD\n")
    assert (won["state"], won["net"], won["charged_back"]) == ("RETAINED", "300.00", "0.00")


def test_a_signed_kind_column_marks_a_dispute(tmp_path):
    marked = life(tmp_path, f"2026-10-02,Pay {REF},300.00,USD,charge\n2026-10-20,{REF},-300.00,USD,dispute\n",
                  header="date,description,amount,currency,type\n", columns={"kind": "type"})
    assert (marked["state"], marked["charged_back"], marked["refunded"]) == ("TERMINATED", "300.00", "0")


def test_extra_money_under_the_reference_is_never_revenue(tmp_path):
    tip = life(tmp_path, PAID + f"2026-10-04,Tip {REF},25.00,USD\n")
    assert tip["state"] == "RETAINED" and tip["net"] == "300.00" and tip["unreconciled"][0]["amount"] == "25.00"


def test_another_case_whose_reference_begins_with_this_one_is_never_netted_against_it(tmp_path):
    longer = f"{REF}0"                                   # CASE-AUDITS-CASE-010 contains CASE-AUDITS-CASE-01
    kept = life(tmp_path, PAID + f"2026-10-03,Pay {longer},400.00,USD\n2026-10-09,Refund {longer},-300.00,USD\n"
                                 f"2026-10-10,Chargeback {longer},-100.00,USD\n")
    assert (kept["state"], kept["net"], kept["refunded"], kept["charged_back"]) == ("RETAINED", "300.00", "0", "0")
    assert kept["rows_read"] == 4 and not kept["unreconciled"]


@pytest.mark.parametrize("sibling", [f"{REF}-B", f"{REF}/2", f"A-{REF}"])
def test_a_sibling_cases_refund_is_never_netted_against_this_case(tmp_path, sibling):
    kept = life(tmp_path, PAID + f"2026-10-09,Refund {sibling},-300.00,USD\n")
    assert (kept["state"], kept["net"]) == ("RETAINED", "300.00")


@pytest.mark.parametrize("rows, why", [
    (PAID + f"2026-10-09,Refund {REF},-100.00,EUR\n", "nothing nets across currencies"),
    (PAID + PAID, "must still match exactly once"),
    (f"2026-10-09,Refund {REF},-100.00,USD\n", "must still match exactly once"),
])
def test_an_after_life_that_cannot_be_netted_is_undecided_not_guessed(tmp_path, rows, why):
    undecided = life(tmp_path, rows)
    assert undecided["state"] == "UNDECIDED" and undecided["net"] is None and why in undecided["why"]


def test_a_missing_or_unreadable_statement_is_undecided(tmp_path):
    gone = business_loop.after_life({"path": str(tmp_path / "gone.csv"), "amount": "300.00", "currency": "USD",
                                     "reference": REF})
    assert gone["state"] == "UNDECIDED" and "no longer there" in gone["why"]
    columns = life(tmp_path, PAID, columns={"kind": "type"})
    assert columns["state"] == "UNDECIDED" and "lacks the signed columns" in columns["why"]


# -- the body: verified revenue is net of each case's after-life before the waterfall runs -----------------

def test_the_waterfall_runs_on_revenue_net_of_refunds_and_chargebacks(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    body = Body(home, clock=clock).open()
    body.boot()
    try:
        drop(home, signed(key, body_id, "BODY_DESIGNATE", {"purpose": "first_founder_body"}, now=clock.now))
        tick(body, clock, 1)
        mids = [run_case(home, key, body_id, clock, body,
                         case(home, n, "audits", approve_writes=True))
                for n in (1, 2)]
        drop(home, signed(key, body_id, "TREASURY_REQUIREMENTS", {"venture": "audits", "currency": "USD",
                                                                  "requirements": {TAXES: "120", RESERVES: "80"}},
                          now=clock.now))
        tick(body, clock, 1)
        specs = {e.payload["mission_id"]: e.payload["spec"] for e in body.journal.replay("mission.registered")}
        paid = {m: specs[m]["success_checks"][2]["sensor"]["params"] for m in mids}
        prices = {m: Decimal(paid[m]["amount"]) for m in mids}           # 250 and 300

        def books():
            [row] = [b for b in venture_books.books(body.journal) if b["venture"] == "audits"]
            return row

        before = books()
        assert before["verified_revenue"] == before["gross_revenue"] == "550.00"
        assert before["surplus_for_reinvestment"] == "350.00" and before["reversed"] == "0.00"
        assert {v["state"] for v in before["after_life"].values()} == {"RETAINED"}

        first, second = mids
        with open(paid[first]["path"], "a") as f:                   # the first buyer is refunded in full
            f.write(f"2026-10-09,Refund {paid[first]['reference']},-{prices[first]},USD\n")
        with open(paid[second]["path"], "a") as f:                  # the second disputes part of the charge
            f.write(f"2026-10-20,Chargeback {paid[second]['reference']},-150.00,USD\n")
        netted = books()
        assert netted["gross_revenue"] == "550.00" and netted["verified_revenue"] == "150.00"
        assert netted["reversed"] == "400.00" and netted["after_life"][first]["state"] == "TERMINATED"
        assert netted["after_life"][second]["state"] == "PARTIALLY_RETAINED"
        assert netted["surplus_for_reinvestment"] == "0.00"          # obligations and reserves come first
        assert netted["protected_shortfall"] == {RESERVES: "50.00"}
        assert not venture_books.reinvestable(netted)

        os.remove(paid[second]["path"])                              # a statement that is gone decides nothing
        gone = books()
        assert gone["verified_revenue"] is None and gone["surplus_for_reinvestment"] is None
        assert gone["undecided_cases"] == [second] and "undecided" in gone["why"]
        assert not [r for r in body.journal.ledger.by_type("event") if r.payload.get("type", "").startswith("treasury.")]
    finally:
        body.close()
