"""Section 40's remaining meters in the SOP trend (ask S40.A3; unit S40-B).

Before this, the trend measured founder interventions, model calls and model cost per verified outcome only. It now
also reports worker calls, the dispatch failure rate and recovery events per outcome, for the runs that taught a
procedure and the runs from it. Human minutes are not recorded anywhere, and the report says so.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from greg import sop
from greg.body import Body
from tests.greg_fixtures import make_body
from tests.unit.test_greg_sop_compounding import closure, note_mission, taught_and_ratified


def _action(j, mid, aid, attempt, status, capability="worker.commission"):
    j.record("mission.action", {"mission_id": mid, "action_id": aid, "attempt": attempt, "status": status,
                                "reasons": [], "receipt": None, "capability": capability, "route": "builtin",
                                "cost_usd": 0.0, "scope_digest": "s", "at": "t"}, key=[mid, aid, attempt, status])


def test_the_trend_reports_worker_calls_failure_rate_and_recovery_per_outcome(tmp_path):
    home, *_ = make_body(tmp_path)
    with Body(home) as body:
        j = body.journal
        # The runs that teach the procedure: each also commissioned a worker that failed once, then succeeded,
        # and one of them was interrupted mid-dispatch and its completion was unknown before it was settled.
        for n in range(3):
            mid = f"m:note-{n}"
            _action(j, mid, "work", 0, "REFUSED")
            _action(j, mid, "work", 1, "DONE")
            _action(j, mid, "ask", 0, "NEEDS_DECISION")           # an ask for approval is not an attempt
        _action(j, "m:note-0", "work", 2, "UNCERTAIN")
        j.record("mission.dispatch_interrupted", {"mission_id": "m:note-0", "action_id": "work", "attempt": 2},
                 key=["m:note-0", "work", 2, "interrupted"])
        _action(j, "m:note-0", "work", 2, "RECONCILED_NOT_EXECUTED")
        proposal, record = taught_and_ratified(j, home)
        for n in range(3):          # the runs from the SOP: one fs.write each (from closure), no worker
            spec = sop.instantiate(record, {"text": f"sop run {n}"},
                                   now=datetime.now(timezone.utc) + timedelta(seconds=n))
            closure(j, spec, approvals=())
        [entry] = sop.trend(j)["procedures"]
    before, after = entry["baseline"], entry["sop_runs"]
    # Baseline per run: fs.write DONE + worker REFUSED + worker DONE (+ UNCERTAIN on run 0) = 3 or 4 attempts.
    assert before["worker_calls_per_outcome"] == round(7 / 3, 4)            # 2 + 2 + 3 worker attempts
    assert before["failure_rate"] == round(4 / 10, 4)                        # 3 REFUSED + 1 UNCERTAIN of 10
    assert before["recovery_events_per_outcome"] == 1.0                     # UNCERTAIN, interrupted, reconciled
    assert after["worker_calls_per_outcome"] == 0.0 and after["failure_rate"] == 0.0
    assert after["recovery_events_per_outcome"] == 0.0
    for summary in (before, after):
        assert summary["human_minutes_per_outcome"] is None and "not recorded" in summary["human_minutes"]
    row = before["missions"][0]
    assert (row["attempts"], row["worker_calls"], row["failed_attempts"], row["recovery_events"]) == (4, 3, 2, 3)
    # The new meters are reported beside the verdict; they do not change what decides compounding.
    assert entry["compounding"] is True, entry.get("why_not")


def test_an_empty_side_reports_no_rates_rather_than_zero(tmp_path):
    home, *_ = make_body(tmp_path)
    with Body(home) as body:
        j = body.journal
        for n in range(3):
            closure(j, note_mission(home, f"m:note-{n}", f"done {n}"))
        [proposal] = sop.propose(j)
        sop.ratify(j, {"procedure_id": proposal["procedure_id"], "pre_approve": ["w"]}, "sha256:ratify")
        [entry] = sop.trend(j)["procedures"]
    after = entry["sop_runs"]
    assert after["verified_outcomes"] == 0
    assert after["failure_rate"] is None and after["worker_calls_per_outcome"] is None
    assert after["recovery_events_per_outcome"] is None
