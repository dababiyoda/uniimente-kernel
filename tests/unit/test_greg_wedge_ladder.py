"""Directive section 63: each venture's position on SERVICE -> PROCESS -> PROOF -> TRUST -> DEFAULT -> INFRASTRUCTURE,
and its participant-friction trend, derived from the body ledger (greg/venture_books.py wedge_ladder).

The rungs are ledger proxies, stated in each row. DEFAULT and INFRASTRUCTURE need outside parties, so no ledger
record can show them: they are reported as unrecordable and never met."""
from __future__ import annotations

from datetime import datetime, timezone

from greg import sop, venture_books
from greg.body import Body
from greg.venture_books import RUNGS, friction_trend, ladder
from tests.greg_fixtures import Clock, drop, make_body, signed
from tests.unit.test_greg_venture_books import case, run_case, tick


def c(mid, buyer=None, interventions=2, hours=1.0):
    return {"mission_id": mid, "buyer": buyer, "interventions": interventions, "hours_to_close": hours}


def proc(pid="sop-a", runs=("r1", "r2"), failures=0):
    return {"procedure_id": pid, "verified_runs": list(runs), "quality_failures": failures}


def one(facts) -> dict:
    [row] = ladder({"v": facts})
    return row


def test_no_closed_case_is_below_the_ladder():
    row = one({"cases": []})
    assert row["position"] is None and row["next_rung"] == "SERVICE" and row["evidence_level"] == "NONE"


def test_each_rung_is_reached_only_on_its_own_evidence_and_every_rung_below():
    assert one({"cases": [c("m1")]})["position"] == "SERVICE"
    assert one({"cases": [c("m1")], "procedures": [proc(runs=())]})["position"] == "PROCESS"
    assert one({"cases": [c("m1")], "procedures": [proc()]})["position"] == "PROOF"
    full = one({"cases": [c("m1", "Acme"), c("m2", "Acme")], "procedures": [proc()]})
    assert full["position"] == "TRUST" and full["next_rung"] == "DEFAULT"
    assert full["rungs"]["TRUST"]["evidence"] == ["m1 then m2"]


def test_a_rung_above_an_unmet_one_is_not_reached_whatever_its_own_evidence():
    row = one({"cases": [c("m1", "Acme"), c("m2", "Acme")]})          # a repeat buyer, but no ratified procedure
    assert row["rungs"]["TRUST"]["met"] is True and row["position"] == "SERVICE"


def test_proof_needs_two_verified_runs_and_no_failed_run():
    assert one({"cases": [c("m1")], "procedures": [proc(runs=("r1",))]})["position"] == "PROCESS"
    assert one({"cases": [c("m1")], "procedures": [proc(failures=1)]})["position"] == "PROCESS"


def test_a_returning_buyer_is_the_same_name_however_it_was_spaced_or_cased():
    row = one({"cases": [c("m1", "Acme  Leasing"), c("m2", " acme leasing "), c("m3", None), c("m4", "  ")],
               "procedures": [proc()]})
    assert row["rungs"]["TRUST"]["evidence"] == ["m1 then m2"]
    distinct = one({"cases": [c("m1", "Acme"), c("m2", "Other"), c("m3", None), c("m4", None)],
                    "procedures": [proc()]})
    assert distinct["rungs"]["TRUST"]["met"] is False and distinct["position"] == "PROOF"


def test_default_and_infrastructure_are_unrecordable_and_never_met():
    row = one({"cases": [c("m1", "A"), c("m2", "A")], "procedures": [proc()]})
    for name in ("DEFAULT", "INFRASTRUCTURE"):
        assert row["rungs"][name]["met"] is False and row["rungs"][name]["recordable"] is False
    assert all(row["rungs"][n]["recordable"] for n in RUNGS[:4])
    assert all(row["rungs"][n]["rule"] for n in RUNGS)


def test_a_case_below_the_founder_tier_makes_the_position_structural_only():
    row = one({"cases": [c("m1")], "structural_only": ["m1"]})
    assert row["evidence_level"] == "STRUCTURAL_CANDIDATE" and row["not_founder_tier"] == ["m1"]
    assert one({"cases": [c("m1")]})["evidence_level"] == "FOUNDER_TIER"


def test_friction_is_a_trend_only_over_four_or_more_cases():
    assert friction_trend([c("m1"), c("m2"), c("m3")])["trend"] is None
    falling = friction_trend([c("a", interventions=6, hours=9), c("b", interventions=6, hours=8),
                              c("c", interventions=4, hours=8), c("d", interventions=3, hours=9)])
    assert falling["interventions"] == {"earliest_half": 6.0, "latest_half": 3.5, "trend": "falling"}
    assert falling["hours_to_close"]["trend"] == "flat"
    rising = friction_trend([c(m, interventions=i) for m, i in (("a", 1), ("b", 1), ("c", 2), ("d", 5))])
    assert rising["trend"]["interventions"] == "rising"


def test_an_unknown_figure_states_no_trend_for_it():
    rows = [c("a"), c("b"), c("c"), c("d", hours=None)]
    out = friction_trend(rows)
    assert out["hours_to_close"]["trend"] is None and out["interventions"]["trend"] == "flat"


def test_a_venture_climbs_the_ladder_on_a_running_body(tmp_path):
    """Real cases on an in-process Body: three closed cases put the venture at SERVICE; a ratified procedure taught
    by them, PROCESS; two verified runs of it, one for a returning buyer, PROOF and TRUST. Every closure is signed
    with a test key, so the position is a structural candidate only."""
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    body = Body(home, clock=clock).open()
    body.boot()
    try:
        drop(home, signed(key, body_id, "BODY_DESIGNATE", {"purpose": "first_founder_body"}, now=clock.now))
        tick(body, clock, 1)
        assert venture_books.wedge_ladder(body.journal) == []
        taught = [run_case(home, key, body_id, clock, body, case(home, n, "leases", approve_writes=True))
                  for n in range(3)]
        [row] = venture_books.wedge_ladder(body.journal)
        assert (row["venture"], row["position"], row["next_rung"]) == ("leases", "SERVICE", "PROCESS")
        assert row["rungs"]["SERVICE"]["evidence"] == taught
        assert row["evidence_level"] == "STRUCTURAL_CANDIDATE" and set(row["not_founder_tier"]) == set(taught)

        [proposal] = [e.payload for e in body.journal.replay("sop.proposed")]
        drop(home, signed(key, body_id, "SOP_RATIFY", {"procedure_id": proposal["procedure_id"],
                                                       "pre_approve": ["draft-offer", "record-settlement"]},
                          now=clock.now))
        tick(body, clock, 1)
        [row] = venture_books.wedge_ladder(body.journal)
        assert row["position"] == "PROCESS" and row["rungs"]["PROCESS"]["evidence"] == [proposal["procedure_id"]]

        record = sop.ratified(body.journal)[proposal["procedure_id"]]["record"]
        runs = []
        for n, buyer in ((3, "Buyer leases 0"), (4, "A new tenant")):        # the first buyer comes back
            spec = sop.instantiate(record, {"reference": f"CASE-LEASE-{n:02d}", "buyer": buyer,
                                            "offer": f"a lease review {n}", "price": "300.00",
                                            "acceptance": "review within 5 business days"},
                                   venture="leases", now=datetime.now(timezone.utc))
            runs.append(run_case(home, key, body_id, clock, body, spec))
        [row] = venture_books.wedge_ladder(body.journal)
        assert row["position"] == "TRUST" and row["next_rung"] == "DEFAULT"
        assert row["rungs"]["PROOF"]["evidence"] == [f"{proposal['procedure_id']}: 2 verified runs"]
        assert row["rungs"]["TRUST"]["evidence"] == [f"{taught[0]} then {runs[0]}"]
        friction = row["friction"]
        assert friction["cases"] == 5 and friction["interventions"]["trend"] == "falling"
        assert friction["interventions"]["earliest_half"] > friction["interventions"]["latest_half"]
        assert body.journal.ledger.verify_chain()[0] is True
    finally:
        body.close()
