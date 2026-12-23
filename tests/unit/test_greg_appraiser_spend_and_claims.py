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
