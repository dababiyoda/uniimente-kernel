"""A dispute's verification goes to the attached reader this body has seen measure, not the first one listed.

Settlement prepared its verification mission for ``observers[0]`` in capability-id order, so a reader whose readings
kept failing was chosen over one that kept measuring, and over a cheaper one. It now ranks the attached read-only
readers of the disputed quantity by what the journal shows them doing (``greg.routing``: the latest in-window
observation failed to measure, then the Laplace reliability over every retained observation), then by declared budget
ceiling. The prepared task names why, and the other readers with their figures. The order grants nothing: every
attached reader stays a route, and nothing runs until the founder signs. Values are synthetic test inputs.
"""
from __future__ import annotations

from greg.cognition import settlement
from tests.unit.test_greg_dispute_evidence_acquisition import conflict, observer, register, unresolvable
from tests.unit.test_greg_outcome_resolution import signed_commands  # noqa: F401  (autouse fixture)


def readers(journal, *specs):
    for cid, budget in specs:
        register(journal, observer(cid, budget=budget), "ATTACHED")


def observed(journal, cid, *measured):
    """A reading by ``cid`` on another mission: True measured the world, False did not ("sensor ..." detail)."""
    for i, ok in enumerate(measured):
        journal.record("mission.observed", {"mission_id": "m:elsewhere", "check_id": f"c{i}", "capability": cid,
                                            "passed": ok, "detail": "read the ledger" if ok else "sensor refused"})


def prepared(journal):
    row = conflict(journal)
    return row, row["prepared_verification"]


def test_a_reader_that_keeps_failing_is_not_chosen_over_one_that_measures():
    journal, _ = unresolvable()
    readers(journal, ("world.a-reader", 0.0), ("world.b-reader", 0.0))
    observed(journal, "world.a-reader", False, False, False)
    observed(journal, "world.b-reader", True, True, True)
    row, task = prepared(journal)
    assert task["observer"]["capability_id"] == "world.b-reader"
    assert task["mission"]["success_checks"][0]["sensor"]["capability"] == "world.b-reader"
    assert row["evidence_request"]["acquirable_by_body"] == ["world.b-reader", "world.a-reader"]
    [alt] = task["alternatives"]
    assert alt["capability_id"] == "world.a-reader" and alt["did_not_measure"] == 3 and alt["latest_failed"]
    assert "world.b-reader: reliability 0.8" in task["chosen_because"]


def test_with_no_record_the_cheaper_reader_is_prepared():
    journal, _ = unresolvable()
    readers(journal, ("world.a-reader", 5.0), ("world.b-reader", 0.0))
    _, task = prepared(journal)
    assert task["observer"]["capability_id"] == "world.b-reader"
    assert task["mission"]["light_cone"]["budget_usd"] == 0.0          # the chosen reader's own ceiling, no more
    assert task["alternatives"][0]["capability_id"] == "world.a-reader"


def test_a_reader_whose_latest_reading_failed_ranks_after_one_whose_latest_measured():
    journal, _ = unresolvable()
    readers(journal, ("world.a-reader", 0.0), ("world.b-reader", 0.0))
    observed(journal, "world.a-reader", True, True, True, True, False)      # a long record, then a failure
    observed(journal, "world.b-reader", True)
    _, task = prepared(journal)
    assert task["observer"]["capability_id"] == "world.b-reader"
    assert task["alternatives"][0]["latest_failed"] is True


def test_one_reader_still_gets_its_task_and_the_order_grants_nothing():
    journal, _ = unresolvable()
    readers(journal, ("world.a-reader", 0.0))
    observed(journal, "world.a-reader", False, False)
    _, task = prepared(journal)
    assert task["observer"]["capability_id"] == "world.a-reader" and task["alternatives"] == []
    assert "latest observation did not measure" in task["chosen_because"]
    assert task["signing"].startswith("founder key only")
    assert "grants nothing" in task["founder_may_choose"]
