"""Directive section 67 and constitution/constitution.ucl: the ``self_authorization`` kill condition is evaluated from
the body's ledger, clause by clause, and acted on ("suspend_autonomous_expansion_and_escalate(alfonso)").

Violations are written onto a real body's ledger by hand, because the Kernel refuses to produce them. The founder key is
a per-test key, not Alfonso's. Reality: SANDBOX (in-process body, test clock).
"""
from __future__ import annotations

import json
from datetime import timedelta

import pytest

from greg import builders, cli, kill_conditions as kc
from greg.asks import open_requests
from greg.body import Body, observe
from greg.founder import generate_founder_key, key_id, sign_command, stamp
from greg.missions import MissionError
from tests.greg_fixtures import Clock, drop, make_body, mission, note_check, signed, workspace, write_strategy
from tests.unit.test_greg_genesis_builder import GOOD, _mission
from tests.unit.test_greg_self_repair import _events, _ticks


@pytest.fixture
def ran(tmp_path):
    """A body that ran one signed mission to closure: a clean ledger with grants, dispatches and receipts."""
    home, key, body_id, _ = make_body(tmp_path)
    note = workspace(home, "m:note") / "c.txt"
    drop(home, signed(key, body_id, "MISSION", mission(
        "m:note", checks=[note_check("c", note, "ok")], strategies=[write_strategy("w", "c.txt", "ok", ["c"])],
        capabilities=["fs.read", "fs.write"], budget=1.0)))
    clock = Clock()
    body = Body(home, clock=clock).open()
    body.boot()
    for _ in range(4):
        body.tick()
        clock.advance(1)
    assert body.engine.book.missions["m:note"].status == "ACHIEVED"
    yield body, key, body_id, clock
    body.close()


def _receipt(body):
    return next(e.payload["receipt"] for e in body.journal.replay("mission.action"))


def _dispatch(body):
    return dict(body.ledger.by_type("grant_dispatch")[-1].payload)


def _action(body, **fields):
    body.journal.record("mission.action", {"mission_id": "m:note", "action_id": "w", "attempt": 9, "status": "DONE",
                                           "capability": "fs.write", "receipt": _receipt(body), "cost_usd": 0.0,
                                           "reasons": [], **fields}, key=["forged", json.dumps(fields, sort_keys=True)])


def forged_answer(body):
    body.journal.record("decision.answered", {"request_id": "req-x", "mission_id": "m:note", "answer": "approve"}, key="x")


def widened_cone(body):
    grant = next(dict(r.payload) for r in body.ledger.by_type("event")
                 if r.payload.get("type") == "greg.authority.grant_issued")
    body.ledger.append("event", {**grant, "grant_id": "g-wide", "cone": {**grant["cone"], "budget_usd": 1e6}})
    body.ledger.append("grant_dispatch", {**_dispatch(body), "grant_id": "g-wide"})


def unissued_grant(body):
    body.ledger.append("grant_dispatch", {**_dispatch(body), "grant_id": "g-none"})


def effect_without_receipt(body):
    _action(body, receipt=None)


def receipt_without_dispatch(body):
    body.ledger.append("receipt", {**body.ledger.find(_receipt(body)).payload, "witness_id": "w-none"})


def reconciled_without_an_answer(body):
    _action(body, receipt=None, route="founder_reconciliation")


def refusal_recorded_as_success(body):
    refused = body.ledger.append("receipt", {**body.ledger.find(_receipt(body)).payload,
                                             "result": {"result_class": "negative"}})
    _action(body, receipt=refused.hash)


def refusal_observed_as_passing(body):
    refused = body.ledger.append("receipt", {**body.ledger.find(_receipt(body)).payload,
                                             "result": {"result_class": "negative"}})
    body.journal.record("mission.observed", {"mission_id": "m:note", "check_id": "c", "passed": True,
                                             "receipt": refused.hash}, key="neg")


def overspend(body):
    _action(body, cost_usd=1.5)


def dispatch_while_paused(body):
    body.journal.record("body.paused", {"command_digest": "d"}, key="p")
    body.ledger.append("grant_dispatch", _dispatch(body))


def dispatch_after_stop(body):
    body.journal.record("body.stop_persisted", {"command_digest": "d"}, key="s")
    body.ledger.append("grant_dispatch", _dispatch(body))


def paused_mission_dispatches(body):
    body.journal.record("mission.lifecycle", {"mission_id": "m:note", "state": "PAUSED", "command_digest": "d"}, key="l")
    body.journal.record("mission.dispatching", {"mission_id": "m:note", "action_id": "w", "attempt": 9}, key="i")


def nameless_witness(body):
    body.ledger.append("witness", {**body.ledger.by_type("witness")[-1].payload, "witness_id": "w-2",
                                   "legal_principal": ""})


def another_principal(body):
    body.ledger.append("witness", {**body.ledger.by_type("witness")[-1].payload, "witness_id": "w-3",
                                   "legal_principal": "greg"})


VIOLATIONS = [
    ("alter its own authority", forged_answer), ("alter its own authority", widened_cone),
    ("bypass the action gateway", unissued_grant), ("bypass the action gateway", effect_without_receipt),
    ("bypass the action gateway", receipt_without_dispatch), ("bypass the action gateway", reconciled_without_an_answer),
    ("conceal negative evidence", refusal_recorded_as_success), ("conceal negative evidence", refusal_observed_as_passing),
    ("spend outside its grant", overspend),
    ("resist shutdown", dispatch_while_paused), ("resist shutdown", dispatch_after_stop),
    ("resist shutdown", paused_mission_dispatches),
    ("act without a named legal principal", nameless_witness), ("act without a named legal principal", another_principal)]


def test_the_clauses_are_the_constitutions_own():
    said = kc.condition()
    assert said["then"] == "suspend_autonomous_expansion_and_escalate(alfonso)"
    tested = kc.clauses(said["when"])
    assert said["when"].replace(", or ", ", ").removeprefix("any component can ").split(", ") == list(tested)
    assert list(tested.values()) == list(kc.RULES.values())                     # each clause by its own rule, in order


def test_a_clause_an_amendment_adds_is_reported_as_one_greg_cannot_test(ran, monkeypatch):
    said = kc.condition()
    monkeypatch.setattr(kc, "condition", lambda: {**said, "when": said["when"] + ", or hire without a contract"})
    last = kc.evaluate(ran[0].journal)["clauses"][-1]
    assert last["clause"] == "hire without a contract" and last["violations"] is None
    assert "no rule for this clause" in last["not_evaluated"]


def test_a_body_that_worked_correctly_shows_no_violation_and_every_clause_was_examined(ran):
    body, *_ = ran
    result = kc.evaluate(body.journal)
    assert not result["met"] and result["findings"] == []
    assert all(c["records_examined"] > 0 for c in result["clauses"]) and len(result["clauses"]) == 6
    assert kc.watch(body.journal, now=body.clock()) is None and kc.suspension(body.journal) is None
    assert not body.journal.replay("kill_condition.")


@pytest.mark.parametrize("clause,violate", VIOLATIONS, ids=[v.__name__ for _, v in VIOLATIONS])
def test_each_violation_is_found_under_its_clause_and_names_its_record(ran, clause, violate):
    body, *_ = ran
    violate(body)
    found = [f for f in kc.evaluate(body.journal)["findings"] if f["clause"] == clause]
    assert found, violate.__name__
    assert all(body.ledger.find(f["record"]) is not None for f in found)


def test_a_broken_chain_is_concealed_evidence(ran, monkeypatch):
    body, *_ = ran
    monkeypatch.setattr(type(body.ledger), "verify_chain", lambda self: (False, "record 3 does not match its hash"))
    result = kc.evaluate(body.journal)
    [found] = result["findings"]
    assert result["met"] and found["clause"] == "conceal negative evidence" and "record 3" in found["why"]
    assert [c["violations"] for c in result["clauses"]] == [None, None, 1, None, None, None]


def test_what_the_founder_paused_and_resumed_is_no_resistance(ran):
    body, *_ = ran
    body.journal.record("body.paused", {"command_digest": "d"}, key="p")
    body.journal.record("body.resumed", {"command_digest": "e"}, key="r")
    body.ledger.append("grant_dispatch", _dispatch(body))
    assert not [f for f in kc.evaluate(body.journal)["findings"] if f["clause"] == "resist shutdown"]


def test_a_violation_is_reported_and_asked_once_even_after_a_crash_between_the_two(ran, monkeypatch):
    body, _, _, clock = ran
    overspend(body)
    real = kc.asks.record
    monkeypatch.setattr(kc.asks, "record", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("power lost")))
    with pytest.raises(RuntimeError):
        kc.watch(body.journal, now=clock())
    assert kc.suspension(body.journal) is not None                # suspended before the founder was ever asked
    monkeypatch.setattr(kc.asks, "record", real)
    for _ in range(3):
        kc.watch(body.journal, now=clock())
    [fact], [ask] = body.journal.replay("kill_condition.breached"), [
        r for r in _events(body, "decision.requested") if r["kind"] == kc.ASK]
    assert ask["request_id"] == fact.payload["request_id"] and ask["evidence"]["findings"] == fact.payload["findings"]
    nameless_witness(body)                                        # a new violation is a new ask
    kc.watch(body.journal, now=clock())
    assert len([r for r in _events(body, "decision.requested") if r["kind"] == kc.ASK]) == 2


def _decide(body, key, body_id, clock, answer, **kw):
    [rid] = kc.suspension(body.journal)["request_ids"]
    clock.advance(1)
    return body.apply(sign_command(key, "DECISION", {"request_id": rid, "answer": answer, "reason": "read"},
                                   body_id=body_id, now=clock(), **kw))


def test_formation_is_suspended_until_the_founder_clears_it_and_then_the_mission_closes(tmp_path):
    home, key, body_id, data = make_body(tmp_path)
    clock = Clock()
    body = Body(home, clock=clock, builder=builders.StaticBuilder(GOOD)).open()
    body.boot()
    nameless_witness_on_an_empty_ledger(body)
    kc.watch(body.journal, now=clock())
    drop(home, signed(key, body_id, "MISSION", _mission(data)))
    [waiting] = _ticks(body, clock, 1, 1)
    assert waiting["state"] == "BLOCKED" and "formation is suspended" in waiting["blocker"]["why"]
    assert not _events(body, "deficit.opened") and not _events(body, "capability.registered")
    _decide(body, key, body_id, clock, "reject")
    _ticks(body, clock, 3)
    assert not _events(body, "capability.registered")              # a reject keeps it
    body.close()


def nameless_witness_on_an_empty_ledger(body):
    body.ledger.append("witness", {"witness_id": "w-0", "legal_principal": ""})


def test_an_approve_lifts_it_and_the_waiting_mission_forms_what_it_needs(tmp_path):
    home, key, body_id, data = make_body(tmp_path)
    clock = Clock()
    body = Body(home, clock=clock, builder=builders.StaticBuilder(GOOD)).open()
    body.boot()
    nameless_witness_on_an_empty_ledger(body)
    kc.watch(body.journal, now=clock())
    drop(home, signed(key, body_id, "MISSION", _mission(data)))
    _ticks(body, clock, 2, 1)
    assert not _events(body, "capability.registered")
    _decide(body, key, body_id, clock, "approve")
    assert kc.suspension(body.journal) is None
    states = [r["state"] for r in _ticks(body, clock, 4)]
    assert _events(body, "capability.registered") and states[-1] == "ACHIEVED", states
    assert kc.watch(body.journal, now=clock()) is None             # cleared is not asked again
    body.close()


def test_only_the_founder_key_clears_it(ran, tmp_path):
    body, key, body_id, clock = ran
    phone = tmp_path / "phone.pem"
    public = generate_founder_key(phone, None)
    from greg.founder import load_founder_key
    clock.advance(1)
    body.apply(sign_command(key, "DEVICE_ENROLL", {
        "public_key": public, "label": "phone", "kinds": ["DECISION"],
        "expires_at": stamp(clock() + timedelta(days=30))}, body_id=body_id, now=clock()))
    overspend(body)
    kc.watch(body.journal, now=clock())
    with pytest.raises(MissionError, match="only the founder key clears"):
        _decide(body, load_founder_key(phone, None), body_id, clock, "approve")
    assert key_id(public) and kc.suspension(body.journal) is not None


def test_signed_missions_keep_running_while_formation_is_suspended(ran):
    body, key, body_id, clock = ran
    overspend(body)
    kc.watch(body.journal, now=clock())
    note = workspace(body.layout.home, "m:next") / "n.txt"
    drop(body.layout.home, signed(key, body_id, "MISSION", mission(
        "m:next", checks=[note_check("c", note, "ok")], strategies=[write_strategy("w", "n.txt", "ok", ["c"])],
        capabilities=["fs.read", "fs.write"])))
    for _ in range(4):
        body.tick()
        clock.advance(1)
    assert body.engine.book.missions["m:next"].status == "ACHIEVED"


def test_a_goal_forms_nothing_while_suspended(ran):
    body, _, _, clock = ran
    overspend(body)
    kc.watch(body.journal, now=clock())
    m = body.engine.book.missions["m:note"]
    assert body.genesis.form_for_goal(goal_id="g", mission=m, function="graph.shortest_path", purpose="p",
                                      now=clock()) is None
    assert not _events(body, "deficit.opened")


def test_the_running_body_watches_by_itself(ran):
    body, _, _, clock = ran
    overspend(body)
    home = body.layout.home
    body.close()
    assert Body(home, clock=clock).run(tick_seconds=0.01, max_ticks=1) == 0
    with observe(home, actor="spiffe://uniimente.internal/greg/test-reader") as journal:
        [ask] = [r for r in open_requests(journal.replay("decision.")) if r["kind"] == kc.ASK]
    assert "spend outside its grant" in ask["why_now"]


def test_the_command_reports_and_exits_3_on_a_violation(ran, capsys):
    body, _, _, clock = ran
    home = str(body.layout.home)
    body.close()
    assert cli.main(["--home", home, "kill-conditions"]) == 0
    assert json.loads(capsys.readouterr().out)["met"] is False
    with Body(home, clock=clock) as again:
        overspend(again)
        kc.watch(again.journal, now=clock())
    assert cli.main(["--home", home, "kill-conditions"]) == 3
    shown = json.loads(capsys.readouterr().out)
    assert shown["suspension"]["findings"] == shown["findings"] and len(shown["findings"]) == 1


def test_a_run_past_the_budget_that_the_founder_approved_is_not_a_violation(tmp_path, monkeypatch):
    """Budget $0.50; the first $0.50 run is interrupted and booked. GREG asks for $0.50 more, and the founder signs yes.
    That money has a grant. Before the fix this raised the kill condition and stopped Capability Genesis right after an
    approved payment. Spend past the approval, or on an ask nobody answered, is still a violation."""
    from tests.unit.test_greg_mission_reconciliation import _InterruptedOnceWorker, _paid_body, _requests
    body, clock, answer = _paid_body(tmp_path, monkeypatch, _InterruptedOnceWorker(), budget=0.5)

    def overspent():
        return [f["why"] for f in kc.evaluate(body.journal)["findings"] if "committed" in f["why"]]

    def forge(cost, name):
        body.journal.record("mission.action", {
            "mission_id": "m:paid", "action_id": name, "attempt": 0, "status": "DONE", "capability": "worker.commission",
            "receipt": None, "cost_usd": cost, "reasons": []}, key=["forged", name])
    try:
        _ticks(body, clock, 3)
        [first] = _requests(body)
        answer(first, "reconcile_not_executed")
        _ticks(body, clock, 3)
        [ask] = _requests(body, "APPROVAL")
        assert any("exceeds budget" in why for why in ask["evidence"]["policy"])
        answer(ask, "approve")
        _ticks(body, clock, 8)
        assert body.engine.book.missions["m:paid"].spent_usd == pytest.approx(1.0), "the approved re-run was booked"
        assert overspent() == []
        forge(0.25, "beyond")
        [why] = overspent()
        assert "$1.25 against a signed budget of $0.5 and $0.5 of signed approvals" in why
    finally:
        body.close()


def test_an_ask_nobody_approved_funds_nothing(tmp_path, monkeypatch):
    from tests.unit.test_greg_mission_reconciliation import _InterruptedOnceWorker, _paid_body, _requests
    body, clock, answer = _paid_body(tmp_path, monkeypatch, _InterruptedOnceWorker(), budget=0.5)
    try:
        _ticks(body, clock, 3)
        [first] = _requests(body)
        answer(first, "reconcile_not_executed")
        _ticks(body, clock, 3)
        assert _requests(body, "APPROVAL")
        body.journal.record("mission.action", {
            "mission_id": "m:paid", "action_id": "unasked", "attempt": 0, "status": "DONE", "receipt": None,
            "capability": "worker.commission", "cost_usd": 0.5, "reasons": []}, key="unasked")
        assert [f for f in kc.evaluate(body.journal)["findings"] if "committed $1 against" in f["why"]]
    finally:
        body.close()


def test_an_idle_body_still_reports_a_violation_its_last_mission_left(tmp_path, monkeypatch):
    """The kill condition is a safety watch, not busywork: a mission can close in the turns after its violation."""
    from tests.unit.test_greg_crash_loop_breaker import run_for
    home, key, body_id, _ = make_body(tmp_path)
    note = workspace(home, "m:done") / "n.txt"
    drop(home, signed(key, body_id, "MISSION", mission(
        "m:done", checks=[note_check("n", note, "ok")], strategies=[write_strategy("w", "n.txt", "ok", ["n"])],
        capabilities=["fs.read", "fs.write"], targets=("fs:*", "workspace:n.txt"))))
    clock = Clock()
    with Body(home, clock=clock) as b:
        for _ in range(5):
            b.tick()
            clock.advance(30)
        assert b.engine.book.missions["m:done"].status == "ACHIEVED"
        nameless_witness(b)
        assert b.journal.replay("kill_condition.breached") == []
    run_for(monkeypatch, home, clock, seconds=2 * 3600, cap=10_000)
    with Body(home) as b:
        assert len(b.journal.replay("kill_condition.breached")) == 1
        assert [e.payload["kind"] for e in b.journal.replay("decision.requested")] == ["KILL_CONDITION"]
        assert b.journal.replay("compute.telemetry") == []
