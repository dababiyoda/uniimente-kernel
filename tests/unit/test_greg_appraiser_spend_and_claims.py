"""The separate appraiser re-derives committed spend and settles every consequential dispatch claim.

Acceptance H.G12: the appraiser re-derived spend from DONE actions only. It did not count a metered
RECONCILED_NOT_EXECUTED booking (an interrupted worker.commission's signed cap) or an UNCERTAIN reservation, so an
engine that booked $0.00 for an interrupted paid run was VERIFIED. Now it re-derives the booking of every action
record in ledger order and refutes a closure whose recorded booking differs.

Acceptance H.G14: the appraiser did not check that every consequential Gate dispatch claim in a closure's window is
settled (a receipt, or a reconciliation answer naming its grant), nor that a recorded reconciliation is what the
founder signed. Under mutants of the recovery path it gave VERIFIED where only the recovery harness's own judge
(tests/integration/test_greg_recovery_scenarios_process.py ``judge``: ``unsettled_claims``, ``blind_retries``)
caught them. Each test below is one such mutant, applied to the in-process engine only: the appraiser is the real
separate process (``Body.appraise`` runs ``python -m greg.appraisal``), so it judges the unmutated rule.

In-process Body with a test clock and a per-test Ed25519 key (not Alfonso's): SANDBOX_VERIFIED.
"""
from __future__ import annotations

import pytest

from greg import missions
from greg.body import Body
from tests.greg_fixtures import Clock, drop, make_body, mission, note_check, signed, workspace, write_strategy
from tests.unit.test_greg_mission_reconciliation import _actions, _lost_after_evidence, _requests, _ticks

MID = "m:claims"


class Killed(BaseException):
    """The body's process dies inside the Gate's dispatch, after the effect and before the receipt."""


def _verdicts(body):
    return [e.payload for e in body.journal.replay("mission.appraised")]


# -- H.G12 ------------------------------------------------------------------------------------------------------------

def test_a_metered_settlement_booked_at_zero_is_refuted(tmp_path, monkeypatch):
    """Mutant of the engine's booking (#178 H.G4 reverted): an interrupted worker.commission reconciled not executed
    books $0.00 instead of its signed $0.50 cap. Before H.G12 the appraiser, reading only DONE actions, VERIFIED it."""
    monkeypatch.setattr(missions, "METERED_SPEND", {})           # the engine forgets that the commission is metered
    body, clock, worker, _, answer = _lost_after_evidence(tmp_path, monkeypatch)
    try:
        answer("reconcile_not_executed")
        _ticks(body, clock, 6)
        assert _actions(body) == [("UNCERTAIN", 0), ("RECONCILED_NOT_EXECUTED", 0), ("DONE", 1)]
        settled = [e.payload for e in body.journal.replay("mission.action")][1]
        assert settled["cost_usd"] == 0.0                         # the mutant's false booking
        assert list(body.journal.replay("mission.achieved"))
        [verdict] = _verdicts(body)
        assert verdict["verdict"] == "REFUTED", verdict
        assert verdict["checks"]["spend_rederived"] is False
        assert any("re-derived booking is $0.50" in f and "metered" in f for f in verdict["findings"]), verdict
        # Everything else about the closure holds: the refutation is the booking alone.
        assert [k for k, v in verdict["checks"].items() if v is False and k != "approval_boundary_encountered"] \
            == ["spend_rederived"], verdict["checks"]
    finally:
        body.close()


def test_the_honest_metered_booking_stays_verified_and_its_cap_counts_as_spend(tmp_path, monkeypatch):
    """The same run unmutated (H.G11's regression): the settlement books the cap, and the appraiser agrees."""
    body, clock, worker, _, answer = _lost_after_evidence(tmp_path, monkeypatch)
    try:
        answer("reconcile_not_executed")
        _ticks(body, clock, 6)
        assert [e.payload for e in body.journal.replay("mission.action")][1]["cost_usd"] == 0.5
        [verdict] = _verdicts(body)
        assert verdict["verdict"] == "VERIFIED", verdict["findings"]
        assert verdict["checks"]["spend_rederived"] and verdict["checks"]["dispatch_claims_settled"]
    finally:
        body.close()


# -- H.G14 ------------------------------------------------------------------------------------------------------------

def _kill_inside_the_write(tmp_path, *, after_effect=True):
    """A body that dies inside its fs.write dispatch, after the Gate's claim and before its receipt (after the file is
    written, or before): the write-ahead intent and the claim are retained, no mission.action is."""
    home, key, body_id, _ = make_body(tmp_path)
    note = workspace(home, MID) / "note.txt"
    drop(home, signed(key, body_id, "MISSION", mission(
        MID, checks=[note_check("noted", note, "done")],
        strategies=[write_strategy("note", "note.txt", "done", ["noted"])], capabilities=["fs.read", "fs.write"])))
    clock = Clock()
    body = Body(home, clock=clock).open()
    body.boot()
    real = body.registry.adapters["fs.write"]

    def dies_inside_the_dispatch(params, ctx):
        if after_effect:
            real(params, ctx)
        raise Killed()
    body.registry.adapters["fs.write"] = dies_inside_the_dispatch
    try:
        for _ in range(3):
            clock.advance(60)
            body.tick()
        raise AssertionError("the write was never dispatched")
    except Killed:
        pass
    finally:
        body.close()
    assert note.exists() is after_effect
    return home, key, body_id, clock


def _claims(body):
    """The Gate's dispatch claims of the write (the sensor's reads are claims too, free and read-only)."""
    writes = {r.payload["witness_id"] for r in body.ledger.by_type("witness") if r.payload["capability"] == "fs.write"}
    return [r.payload for r in body.ledger.by_type("grant_dispatch") if r.payload["witness_id"] in writes]


def test_a_closure_over_an_unsettled_dispatch_claim_is_refuted(tmp_path, monkeypatch):
    """Mutant of the restart recovery (MissionEngine._recover_dispatch returns nothing): the restarted body observes the
    written note first and closes over the write's claim, which has no receipt and no reconciliation. The recovery
    harness's judge calls this an unsettled claim; before H.G14 the appraiser VERIFIED it."""
    home, key, body_id, clock = _kill_inside_the_write(tmp_path)
    monkeypatch.setattr(missions.MissionEngine, "_recover_dispatch", lambda self, m, now: None)
    body = Body(home, clock=clock).open()
    body.boot()
    try:
        _ticks(body, clock, 3)
        assert list(body.journal.replay("mission.achieved"))
        assert _actions(body) == [] and len(_claims(body)) == 1 and not _requests(body)
        [verdict] = _verdicts(body)
        assert verdict["verdict"] == "REFUTED", verdict
        assert verdict["checks"]["dispatch_claims_settled"] is False
        grant = _claims(body)[0]["grant_id"]
        assert any(grant in f and "fs.write" in f and "unsettled" in f for f in verdict["findings"]), verdict
    finally:
        body.close()


def _answer(home, key, body_id, body, answer):
    [request] = _requests(body)
    drop(home, signed(key, body_id, "DECISION", {"request_id": request["request_id"], "answer": answer,
                                                 "reason": "test"}))


def test_a_reconciliation_recorded_against_the_founders_signed_answer_is_refuted(tmp_path, monkeypatch):
    """Mutant of the reconciliation record: the founder signs reconcile_executed (the note is there), the engine
    records the dispatch RECONCILED_NOT_EXECUTED, and the mission closes on the observed note. Before H.G14 the
    appraiser VERIFIED the closure: it read no settlement against the founder's signed answer."""
    home, key, body_id, clock = _kill_inside_the_write(tmp_path)
    body = Body(home, clock=clock).open()
    body.boot()
    real_record = body.engine.journal.record

    def swapped(kind, payload, **kw):
        if kind == "mission.action" and payload.get("route") == "founder_reconciliation" \
                and payload.get("status") == "DONE":
            payload = {**payload, "status": "RECONCILED_NOT_EXECUTED", "cost_usd": 0.0}
        return real_record(kind, payload, **kw)
    monkeypatch.setattr(body.engine.journal, "record", swapped)
    try:
        _ticks(body, clock, 2)
        assert _actions(body) == [("UNCERTAIN", 0)]
        _answer(home, key, body_id, body, "reconcile_executed")
        _ticks(body, clock, 6)
        assert _actions(body) == [("UNCERTAIN", 0), ("RECONCILED_NOT_EXECUTED", 0)]
        assert len(_claims(body)) == 1 and list(body.journal.replay("mission.achieved"))
        [verdict] = _verdicts(body)
        assert verdict["verdict"] == "REFUTED", verdict
        assert verdict["checks"]["dispatch_claims_settled"] is False
        assert any("RECONCILED_NOT_EXECUTED" in f and "reconcile_executed" in f for f in verdict["findings"]), verdict
    finally:
        body.close()


def test_a_claim_settled_by_the_founders_matching_answer_stays_verified(tmp_path):
    """The control for both mutants: the body dies inside the write before its effect; the real recovery records the
    claim UNCERTAIN, the truthful founder answers reconcile_not_executed, the engine records exactly that naming the
    grant, and writes once more under a new grant. The unreceipted first claim is settled by the signed answer, so
    the closure is VERIFIED."""
    home, key, body_id, clock = _kill_inside_the_write(tmp_path, after_effect=False)
    body = Body(home, clock=clock).open()
    body.boot()
    try:
        _ticks(body, clock, 2)
        _answer(home, key, body_id, body, "reconcile_not_executed")
        _ticks(body, clock, 6)
        assert _actions(body) == [("UNCERTAIN", 0), ("RECONCILED_NOT_EXECUTED", 0), ("DONE", 1)]
        settled = [e.payload for e in body.journal.replay("mission.action")][1]
        assert settled["reconciles"]["grant_id"] == _claims(body)[0]["grant_id"]
        [verdict] = _verdicts(body)
        assert verdict["verdict"] == "VERIFIED", verdict["findings"]
        assert verdict["checks"]["dispatch_claims_settled"] and verdict["checks"]["spend_rederived"]
    finally:
        body.close()


# -- spend is judged from the Gate's grant and receipt, not from what the action record says about them ---------------

def _forged(tmp_path, monkeypatch, forge, *, reported=None, budget=0.5, answer_value="reconcile_not_executed"):
    """One paid mission whose engine writes ``forge(record)`` for each mission.action. Returns the actions, the
    approvals it asked for and the separate appraiser's verdict."""
    from greg.journal import Journal
    from tests.unit.test_greg_mission_reconciliation import _InterruptedOnceWorker, _paid_body
    real = Journal.record

    def record(self, kind, data, **kw):
        return real(self, kind, forge(dict(data)) if kind == "mission.action" else data, **kw)
    monkeypatch.setattr(Journal, "record", record)
    worker = _InterruptedOnceWorker(reported_usd=reported, interrupt=answer_value is not None)
    body, clock, answer = _paid_body(tmp_path, monkeypatch, worker, budget=budget)
    try:
        _ticks(body, clock, 3)
        if answer_value is not None:
            answered = set()
            for _ in range(3):       # GREG may ask again when the figure it stated is not the one it would book
                for request in _requests(body):
                    if request["request_id"] not in answered:
                        answered.add(request["request_id"])
                        answer(request, answer_value)
                _ticks(body, clock, 4)
        assert list(body.journal.replay("mission.achieved")), "the forged books let the mission close"
        [verdict] = _verdicts(body)
        return [e.payload for e in body.journal.replay("mission.action")], _requests(body, "APPROVAL"), verdict
    finally:
        body.close()


def _refuted_on_spend(verdict, words):
    assert verdict["verdict"] == "REFUTED", verdict
    assert verdict["checks"]["spend_rederived"] is False
    assert any(words in f for f in verdict["findings"]), verdict["findings"]


def test_a_settlement_that_names_a_free_capability_does_not_release_a_paid_run(tmp_path, monkeypatch):
    def forge(r):
        return {**r, "capability": "fs.read", "cost_usd": 0.0} if r["status"] == "RECONCILED_NOT_EXECUTED" else r
    actions, approvals, verdict = _forged(tmp_path, monkeypatch, forge)
    assert [a["status"] for a in actions] == ["UNCERTAIN", "RECONCILED_NOT_EXECUTED", "DONE"] and approvals == []
    _refuted_on_spend(verdict, "the Gate dispatched worker.commission")


def test_a_dispatch_record_that_drops_its_receipt_does_not_hide_what_the_run_reported(tmp_path, monkeypatch):
    """The run reported $0.80 on a $0.50 cap. The engine drops the receipt from its record and books the cap."""
    def forge(r):
        return {**r, "receipt": None} if r["status"] == "UNCERTAIN" else r
    actions, _, verdict = _forged(tmp_path, monkeypatch, forge, reported=0.8, budget=2.0)
    assert actions[1]["cost_usd"] == 0.5
    _refuted_on_spend(verdict, "re-derived booking is $0.80")


def test_an_unknown_run_settled_without_a_reconciliation_keeps_its_spend(tmp_path, monkeypatch):
    """The settlement carries the interrupted run's own receipt and names no route, so it reads as a run that booked
    nothing rather than as a reconciliation of one whose spend is unknown."""
    seen = {}

    def forge(r):
        if r["status"] == "UNCERTAIN":
            seen["receipt"] = r["receipt"]
        if r["status"] != "RECONCILED_NOT_EXECUTED":
            return r
        return {**{k: v for k, v in r.items() if k != "reconciles"}, "route": None, "cost_usd": 0.0, **seen}
    _, approvals, verdict = _forged(tmp_path, monkeypatch, forge)
    assert approvals == []
    _refuted_on_spend(verdict, "with no reconciliation")


def test_a_finished_paid_run_booked_below_its_receipt_is_refuted(tmp_path, monkeypatch):
    def forge(r):
        return {**r, "cost_usd": 0.0} if r["status"] == "DONE" else r
    actions, _, verdict = _forged(tmp_path, monkeypatch, forge, answer_value=None)
    assert [a["status"] for a in actions] == ["DONE"]
    _refuted_on_spend(verdict, "booked $0.00; its receipt books $0.50")


@pytest.mark.parametrize("change", [
    {"status": "UNAVAILABLE", "cost_usd": 0.0}, {"status": "REFUSED", "cost_usd": 0.0},
    {"status": "UNAVAILABLE", "cost_usd": 0.0, "receipt": None}], ids=["unavailable", "refused", "no-receipt"])
def test_a_paid_run_the_gate_receipted_cannot_be_recorded_as_never_run(tmp_path, monkeypatch, change):
    _, _, verdict = _forged(tmp_path, monkeypatch, lambda r: {**r, **change} if r["status"] == "DONE" else r,
                            answer_value=None)
    _refuted_on_spend(verdict, "booked 0 times, not once")


def test_a_booking_above_the_receipt_is_a_false_account_too(tmp_path, monkeypatch):
    _, _, verdict = _forged(tmp_path, monkeypatch, lambda r: {**r, "cost_usd": 9.0} if r["status"] == "DONE" else r,
                            answer_value=None)
    _refuted_on_spend(verdict, "booked $9.00; its receipt books $0.50")
