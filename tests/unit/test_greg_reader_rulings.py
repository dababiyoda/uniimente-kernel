"""A reader's reliability is learned from settled disputes, not only from whether it measured.

Before this change a dispute's readers were ranked by ``observation_record`` alone: a reading counted as good when it
measured the world, even after a founder-signed resolution rejected the report made from it. Now a report counts for
or against the reader whose observation receipt the founder named in the signed REALIZATION's note: a rejected report
counts against it (``routing.reliability``'s ``refuted``), an accepted one is recorded as upheld, and a later
resolution that reverses the ruling reverses the count. Attribution is read only from the signed body's note and only
when it names exactly one reader. Nothing is granted: the order stays a route. Values are synthetic test inputs.
"""
from __future__ import annotations

from greg.cognition import settlement
from tests.unit.test_greg_dispute_evidence_acquisition import conflict, observer, register
from tests.unit.test_greg_outcome_resolution import facts, report, resolve, sign, signed_commands  # noqa: F401
from tests.unit.test_greg_pending_construction_realization import answer, appraise, observe, pending

A, B = "world.a-reader", "world.b-reader"


def reading(journal, cid):
    """One observation by ``cid`` that measured; returns its receipt (long, as a ledger hash is)."""
    receipt = f"{cid}-{len(journal.events):04d}".ljust(64, "0")
    journal.record("mission.observed", {"mission_id": "m:verify-dispute-x", "check_id": "observed", "capability": cid,
                                        "passed": True, "detail": "read the ledger", "receipt": receipt})
    return receipt


def two_readers_disagree():
    """Reader A reports 1 (unmet), reader B reports 2 (met) for the same answer (promise 2)."""
    journal, receipt = pending()
    appraise(journal, "VERIFIED")
    for cid in (A, B):
        register(journal, observer(cid), "ATTACHED")
    ra, rb = reading(journal, A), reading(journal, B)
    report(journal, receipt, 1, "external_record", note=f"reader receipt {ra}")
    report(journal, receipt, 2, "external_record", note=f"reader receipt {rb}")
    return journal, receipt


def order(journal):
    return [o["capability_id"] for o in settlement._observers(journal, "profit")]


def test_a_reading_a_resolution_rejected_counts_against_its_reader():
    journal, receipt = two_readers_disagree()
    assert order(journal) == [A, B]                       # tied on measurement: capability id decides
    assert settlement.reader_rulings(journal) == {}       # nothing ruled yet
    ids = facts(journal)
    resolve(journal, receipt, list(ids.values()), ids["external_record:2"])
    rulings = settlement.reader_rulings(journal)
    assert (rulings[A]["refuted"], rulings[A]["upheld"]) == (1, 0)
    assert (rulings[B]["refuted"], rulings[B]["upheld"]) == (0, 1)
    assert rulings[A]["reports"] == [{"event": ids["external_record:1"], "realized": 1, "ruling": "rejected"}]
    readers = settlement._observers(journal, "profit")
    assert [o["capability_id"] for o in readers] == [B, A]
    assert readers[1]["record"]["refuted_by_resolution"] == 1 and readers[1]["record"]["reliability"] < 0.5
    assert readers[0]["record"]["upheld_by_resolution"] == 1


def test_a_later_resolution_that_reverses_the_ruling_reverses_the_count():
    journal, receipt = two_readers_disagree()
    ids = facts(journal)
    resolve(journal, receipt, list(ids.values()), ids["external_record:2"], issued_at="2026-10-28T13:00:00Z")
    resolve(journal, receipt, list(ids.values()), ids["external_record:1"], digest="sha256:r2",
            note="the ledger export B read was a draft", issued_at="2026-10-28T14:00:00Z")
    rulings = settlement.reader_rulings(journal)
    assert (rulings[A]["refuted"], rulings[A]["upheld"]) == (0, 1)
    assert (rulings[B]["refuted"], rulings[B]["upheld"]) == (1, 0)
    assert order(journal) == [A, B]


def test_an_invalidation_counts_against_every_reader_it_rejects():
    journal, receipt = two_readers_disagree()
    resolve(journal, receipt, list(facts(journal).values()), None, note="both read the wrong period")
    rulings = settlement.reader_rulings(journal)
    assert rulings[A]["refuted"] == rulings[B]["refuted"] == 1


def test_attribution_comes_only_from_the_signed_note_and_only_for_one_reader():
    journal, receipt = pending()
    appraise(journal, "VERIFIED")
    for cid in (A, B):
        register(journal, observer(cid), "ATTACHED")
    ra, rb = reading(journal, A), reading(journal, B)
    # the recorded fact names A's receipt, but the founder signed a body whose note does not
    payload = settlement.record_realization(journal, receipt=receipt, realized=1, source="external_record",
                                            note=f"reader receipt {ra}", command_digest="sha256:unsigned-note")
    sign(journal, "sha256:unsigned-note", {"receipt": receipt, "realized": 1, "source": "external_record",
                                           "note": "ledger export"})
    report(journal, receipt, 2, "external_record", note=f"readers {ra} and {rb}")     # names two readers
    resolve(journal, receipt, list(facts(journal).values()), None, note="neither is the period asked")
    assert payload["kind"] == "objective"
    assert settlement.reader_rulings(journal) == {}
    assert order(journal) == [A, B]


def test_a_reader_refuted_on_one_answer_is_not_the_one_prepared_for_the_next_dispute():
    journal, receipt = two_readers_disagree()
    ids = facts(journal)
    resolve(journal, receipt, list(ids.values()), ids["external_record:2"])
    other = answer(journal, recorded="again")              # the same answer on a later receipt
    observe(journal, other)
    report(journal, other, 1.5, "sensor_observation")      # a new independent value that disagrees on the verdict
    row = conflict(journal)
    task = row["prepared_verification"]
    assert task["observer"]["capability_id"] == B
    assert task["mission"]["success_checks"][0]["sensor"]["capability"] == B
    [alt] = task["alternatives"]
    assert alt["capability_id"] == A and alt["refuted_by_resolution"] == 1
    assert "founder-signed REALIZATION" in task["attribution"] and "grants nothing" in task["founder_may_choose"]
