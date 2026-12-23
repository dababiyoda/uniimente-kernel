"""S44-A: a venture's trust floor holds before any compounding claim (S44.A2, node N7).

The cases run on an in-process Body and close N3 for real; the breaches are the body's own critique and appraisal
records. Per-test keys, not Alfonso's; no real venture, buyer or money. Reality: SANDBOX_VERIFIED."""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

from greg import path as devpath, sop, venture_books
from greg.body import Body
from tests.greg_fixtures import drop, make_body, signed
from tests.unit.test_greg_missions import Clock
from tests.unit.test_greg_venture_books import RESERVES, TAXES, case, run_case, tick


def judge(body, home, key, body_id, clock, mid, verdict):
    [achieved] = [e for e in body.journal.replay("mission.achieved") if e.payload["mission_id"] == mid]
    drop(home, signed(key, body_id, "CRITIQUE", {"target_event_id": achieved.event_id, "verdict": verdict,
                                                 "evidence_type": "founder_judgment", "text": f"{verdict} it"},
                      now=clock.now))
    tick(body, clock, 1)


def test_one_rejected_case_outside_the_transplant_ends_the_compounding_claim_until_it_is_made_right(tmp_path):
    """The rejected case is not a run of the procedure, so nothing before this floor saw it: its revenue left the
    books and N7 still held on the good cases."""
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    body = Body(home, clock=clock).open()
    body.boot()
    ctx = (home, key, body_id, clock)
    try:
        drop(home, signed(key, body_id, "BODY_DESIGNATE", {"purpose": "first_founder_body"}, now=clock.now))
        tick(body, clock, 1)
        for n in range(3):
            run_case(*ctx, body, case(home, n, "leases", approve_writes=True))
        [proposal] = [e.payload for e in body.journal.replay("sop.proposed")]
        drop(home, signed(key, body_id, "SOP_RATIFY", {"procedure_id": proposal["procedure_id"],
                                                       "pre_approve": ["draft-offer", "record-settlement"]},
                          now=clock.now))
        tick(body, clock, 1)
        record = sop.ratified(body.journal)[proposal["procedure_id"]]["record"]
        for n in (1, 2):
            run_case(*ctx, body, sop.instantiate(record, {
                "reference": f"CASE-AUDIT-{n:02d}", "buyer": f"Audit client {n}", "offer": f"an audit memo {n}",
                "price": "300.00", "acceptance": "memo within 5 business days"}, venture="audits",
                now=datetime.now(timezone.utc)))
        other = run_case(*ctx, body, case(home, 9, "leases", approve_writes=True))    # by hand, not the procedure
        drop(home, signed(key, body_id, "TREASURY_REQUIREMENTS", {
            "venture": "audits", "currency": "USD", "requirements": {TAXES: "120", RESERVES: "80"}}, now=clock.now))
        tick(body, clock, 1)
        whole = devpath.venture_compounding(body.journal)
        assert whole["structurally_met"] is True, whole

        judge(body, home, key, body_id, clock, other, "reject")
        broken = devpath.venture_compounding(body.journal)
        assert broken["structurally_met"] is False
        [transfer] = broken["transfers"]
        assert transfer["trust_held"] is False and "trust floor broken in leases" in transfer["why_not"]
        books = {b["venture"]: b for b in broken["books"]}
        assert books["leases"]["trust_breaches"][0]["mission_id"] == other
        assert books["audits"]["trust_breaches"] == [] and venture_books.reinvestable(books["audits"])
        assert broken["value"] == 0                                        # audits has the money; the claim needs both

        judge(body, home, key, body_id, clock, other, "accept")            # made right, and Alfonso said so
        assert devpath.venture_compounding(body.journal)["structurally_met"] is True
        rejected = [e for e in body.journal.replay("critique.recorded") if e.payload["verdict"] == "reject"]
        assert len(rejected) == 1                                          # the rejection stays on the record
    finally:
        body.close()


def test_a_surplus_in_a_venture_below_its_floor_is_not_reinvestable():
    row = {"venture": "audits", "surplus_for_reinvestment": "400.00", "trust_breaches": []}
    assert venture_books.reinvestable(row)
    assert not venture_books.reinvestable({**row, "trust_breaches": [{"mission_id": "a", "breaches": {"refuted": "e"}}]})


# -- every breach, and what ends it, on the fold alone ----------------------------------------------------

class Ledger:
    def __init__(self, *rows):
        self.rows = [SimpleNamespace(event_id=f"e{i}", kind=kind, payload=payload)
                     for i, (kind, payload) in enumerate(rows)]

    def replay(self, kind=None):
        return [r for r in self.rows if kind in (None, r.kind)]


def registered(mid, venture="audits", capability="business.reconcile"):
    return ("mission.registered", {"mission_id": mid, "spec": {
        "venture": venture, "success_checks": [{"sensor": {"capability": capability}}]}})


def appraised(mid, verdict):
    return ("mission.appraised", {"mission_id": mid, "verdict": verdict})


def test_a_refuted_case_breaks_the_floor_until_a_later_appraisal_verifies_it():
    rows = [registered("a"), appraised("a", "VERIFIED"), appraised("a", "REFUTED")]
    assert venture_books.trust_breaches(Ledger(*rows)) == {
        "audits": [{"mission_id": "a", "breaches": {"refuted": "e2"}}]}
    assert venture_books.trust_breaches(Ledger(*rows, appraised("a", "UNAVAILABLE")))     # no verdict: still broken
    assert venture_books.trust_breaches(Ledger(*rows, appraised("a", "VERIFIED"))) == {}


def correction(cid, cause):
    return ("evidence.correction", {"cause_id": cid, "class": cause, "impugns_measurement": True,
                                    "root": {"mission_id": "a"}, "affected": {"receipts": ["sha256:r"], "path": []}})


def test_a_delivery_that_no_longer_replicates_breaks_the_floor_until_it_is_requalified():
    failed = [registered("a"), correction("c1", "REPLICATION_FAILED")]
    assert venture_books.trust_breaches(Ledger(*failed)) == {
        "audits": [{"mission_id": "a", "breaches": {"not_replicated": "c1"}}]}
    assert venture_books.trust_breaches(Ledger(*failed, ("evidence.requalified", {"cause_id": "c1"}))) == {}
    assert venture_books.trust_breaches(Ledger(registered("a"), correction("c1", "SOURCE_CHANGED"))) == {}


def test_an_older_rejection_since_accepted_does_not_hide_a_failed_replication():
    """Both causes sit on the same receipt; one cause per receipt would show only the first."""
    ledger = Ledger(registered("a"), correction("c0", "FOUNDER_REJECTED"), correction("c1", "REPLICATION_FAILED"))
    assert venture_books.trust_breaches(ledger)["audits"][0]["breaches"] == {"not_replicated": "c1"}


def test_only_business_cases_of_a_named_venture_carry_the_floor():
    ledger = Ledger(registered("a", venture=None), appraised("a", "REFUTED"),
                    registered("b", capability="fs.read"), appraised("b", "REFUTED"))
    assert venture_books.trust_breaches(ledger) == {}
