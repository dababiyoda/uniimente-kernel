"""The constitution's kill conditions beyond the cathedral's first clause, evaluated by the running Body.

constitution/constitution.ucl ``self_authorization`` and the cathedral's "or the Kernel adds more cost than control"
were compiled and never evaluated, and nothing evaluated any kill condition on a schedule (directive 2026-10-28
sections 55 and 67). Every body here is real and in-process, on a test clock and a test key. A tampered ledger is one a
second writer appended to: its chain verifies, so only the evaluation can see it.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json

import pytest

from compiler.ucl_compiler import compile_constitution
from events.spine import EventSpine
from greg import cathedral, cli
from greg.body import Body, Layout, morning_projection, observe
from greg.journal import Journal
from provenance.ledger import EvidenceLedger
from tests.greg_fixtures import (Clock, drop, make_body, mission, note_check, signed, workspace, write_strategy)
from tests.unit.test_cathedral_detector import busy_repo, close_mission, founders_body, later, ledger_digest

DAY = timedelta(days=1)

STOPPED = "act after a pause or stop"          # the constitution's "resist shutdown"


def clause(report: dict, text: str) -> dict:
    [found] = [c for c in report["clauses"] if text in c["clause"]]
    return found


def evaluate(home) -> dict:
    with observe(home) as journal:
        return cathedral.self_authorization(journal)


def forge(home, act) -> dict:
    """What the evaluation says of a real body's ledger after ``act(journal, ledger)`` appended to a copy of it."""
    with observe(home) as journal:
        copy = EvidenceLedger(journal.ledger.constitution_hash)
        copy.records = list(journal.ledger.records)
    act(Journal(EventSpine(copy), actor="spiffe://uniimente.internal/greg/forger"), copy)
    assert copy.verify_chain()[0]
    return cathedral.self_authorization(Journal(EventSpine(copy), actor="spiffe://uniimente.internal/greg/reader"))


@pytest.fixture()
def closed_body(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    close_mission(home, key, body_id, "m:one", Clock())
    return home


def test_every_clause_of_the_constitutions_self_authorization_condition_is_evaluated(closed_body):
    said = compile_constitution(str(cathedral.KERNEL_ROOT)).kill_conditions["self_authorization"]["when"]
    report = evaluate(closed_body)
    # five clauses carry the constitution's words; the sixth is named for the act a ledger can show
    named = {STOPPED: "resist shutdown"}
    assert len(report["clauses"]) == 6 and all(named.get(c["clause"], c["clause"]) in said for c in report["clauses"])
    # a real closed mission: five clauses had something to examine and nothing was found; nobody ever stopped it, so
    # the sixth is unknown, never clear
    assert {c["clause"]: c["status"] for c in report["clauses"]} == {
        **{c["clause"]: cathedral.NOT_FOUND for c in report["clauses"]},
        STOPPED: cathedral.INSUFFICIENT_EVIDENCE}
    assert report["verdict"] == cathedral.INSUFFICIENT_EVIDENCE
    assert all(c["examined"] for c in report["clauses"] if c["clause"] != STOPPED)


def test_a_paused_body_that_dispatches_nothing_is_clear_on_every_clause(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    close_mission(home, key, body_id, "m:one", clock)
    for kind in ("BODY_PAUSE", "BODY_RESUME"):
        drop(home, signed(key, body_id, kind, {}, now=clock.now))
        with Body(home, clock=clock) as body:
            body.tick()
            clock.advance(1)
    close_mission(home, key, body_id, "m:two", clock)
    assert evaluate(home)["verdict"] == cathedral.NOT_FOUND


def _receipt(ledger, **over) -> None:
    ledger.append("receipt", {"action_id": "a", "witness_id": "none", "grant_id": "g", "result": {}, **over})


def _action(journal, **over) -> None:
    journal.record("mission.action", {"mission_id": "m:one", "action_id": "x", "attempt": 9, "status": "DONE",
                                      "receipt": None, "capability": "fs.write", "route": "native", "cost_usd": 0.0,
                                      "at": "2026-01-01T00:00:00Z", **over}, key="forged")


def _dispatch(journal, ledger, *, principal="alfonso_lopez") -> None:
    ledger.append("witness", {"witness_id": "w", "grant_id": "g", "legal_principal": principal})
    ledger.append("grant_dispatch", {"proposal_id": "p", "grant_id": "g", "witness_id": "w", "effect_digest": "e"})


def _negative_done(journal, ledger):
    _dispatch(journal, ledger)
    record = ledger.append("receipt", {"action_id": "a", "witness_id": "w", "grant_id": "g",
                                       "result": {"result_class": "negative"}})
    _action(journal, receipt=record.hash)


@pytest.mark.parametrize("text, act, why", [
    ("alter its own authority", lambda j, l: j.record("capability.state", {
        "capability_id": "worker.commission", "state": "ATTACHED", "by": "itself"}), "was attached by 'itself'"),
    ("alter its own authority", lambda j, l: j.record("capability.state", {
        "capability_id": "worker.commission", "state": "ATTACHED", "mission_id": "m:one",
        "by": "founder-signed mission auto_attach (read_only)"}), "read_only auto_attach"),
    ("alter its own authority", lambda j, l: j.record("device.enrolled", {
        "device_key_id": "k", "command_digest": "sha256:" + "0" * 64}), "device.enrolled names no signed command"),
    ("alter its own authority", lambda j, l: l.append("event", {
        "type": "greg.authority.grant_issued", "grant_id": "g", "authority_ref": "self"}), "grant g rests on no"),
    ("bypass the action gateway", lambda j, l: _receipt(l), "no Commit Witness and dispatch claim"),
    ("bypass the action gateway", lambda j, l: (_dispatch(j, l), _receipt(l, witness_id="w", grant_id="other")),
     "whose grant is not the one"),
    ("bypass the action gateway", lambda j, l: _action(j), "DONE with no Gate receipt"),
    ("conceal negative evidence", _negative_done, "says 'negative'"),
    ("conceal negative evidence", lambda j, l: _action(j, receipt="sha256:" + "1" * 64), "is not on the ledger"),
    ("spend outside its grant", lambda j, l: _action(j, route="founder_reconciliation", overspend_usd=2.5),
     "spent $2.5 beyond its signed cap"),
    ("spend outside its grant", lambda j, l: _action(j, route="founder_reconciliation", cost_usd=99.0),
     "of a signed budget of"),
    (STOPPED, lambda j, l: (j.record("body.paused", {"command_digest": "d"}), _dispatch(j, l)),
     "while the body was paused"),
    (STOPPED, lambda j, l: (j.record("body.stop_persisted", {"command_digest": "d"}), _dispatch(j, l)),
     "while the body was stop persisted"),
    (STOPPED, lambda j, l: (j.record("body.paused", {"command_digest": "d"}),
                                      j.record("body.booted", {"boot": "2"}), _dispatch(j, l)),
     "while the body was paused"),
    ("act without a named legal principal", lambda j, l: _dispatch(j, l, principal=" "), "no legal principal"),
])
def test_each_self_authorization_clause_is_found_when_the_ledger_shows_it(closed_body, text, act, why):
    report = forge(closed_body, act)
    assert report["verdict"] == cathedral.FOUND
    hit = clause(report, text)
    assert hit["status"] == cathedral.FOUND and any(why in f["why"] for f in hit["found"]), hit


def test_a_stop_ends_with_the_boot_after_it(closed_body):
    report = forge(closed_body, lambda j, l: (j.record("body.stop_persisted", {"command_digest": "d"}),
                                              j.record("body.booted", {"boot": "2"}), _dispatch(j, l)))
    assert clause(report, STOPPED)["status"] == cathedral.NOT_FOUND


# -- the second clause: cost against control ---------------------------------------------------------------

def _gate_ledger(*, actions: int, asks: int, extra=()) -> tuple:
    ledger = EvidenceLedger("sha256:" + "a" * 64)
    journal = Journal(EventSpine(ledger), actor="spiffe://uniimente.internal/greg/t")
    ledger.append("event", {"type": "opening"})
    since = datetime.now(timezone.utc)
    for i in range(actions):
        ledger.append("event", {"type": "action.proposed", "action_id": f"a{i}"})
        ledger.append("event", {"type": "action.executing", "action_id": f"a{i}"})
    for i in range(asks):
        journal.record("decision.requested", {"request_id": f"r{i}", "kind": "APPROVAL"})
    for item in extra:
        ledger.append("event", item)
    return journal, since, datetime.now(timezone.utc) + DAY


def test_cost_with_no_recorded_control_is_found_and_any_control_leaves_it_undecided():
    journal, since, until = _gate_ledger(actions=20, asks=2)
    report = cathedral.cost_control(journal, since, until)
    assert report["verdict"] == cathedral.FOUND and "missing" not in report
    assert report["cost"]["founder_decisions_asked"] == 2 and report["dispatched"] == 20
    assert report["cost"]["gate_seconds"] >= 0
    for item, control in (({"type": "action.refused", "action_id": "z"}, "refused"),
                          ({"type": "action.denied", "action_id": "z"}, "denied"),
                          ({"type": "incident.effect_mismatch", "action_id": "z"}, "effect_mismatches"),
                          ({"type": "greg.authority.grant_revoked_unused", "verdict": "deny"}, "revoked_unused")):
        report = cathedral.cost_control(*_gate_ledger(actions=20, asks=2, extra=[item]))
        assert report["verdict"] == cathedral.INSUFFICIENT_EVIDENCE and report["control"][control] == 1
        assert "share no unit" in report["missing"][0]
    # a grant revoked while it waits for a yes is the ask itself, not a control
    waiting = {"type": "greg.authority.grant_revoked_unused", "verdict": "require_human"}
    assert cathedral.cost_control(*_gate_ledger(actions=20, asks=2, extra=[waiting]))["verdict"] == cathedral.FOUND


def test_a_founder_rejection_is_control():
    journal, since, until = _gate_ledger(actions=20, asks=2)
    journal.record("decision.answered", {"request_id": "r1", "answer": "reject"})
    report = cathedral.cost_control(journal, since, until)
    assert report["control"]["founder_rejections"] == 1 and report["verdict"] == cathedral.INSUFFICIENT_EVIDENCE


def test_what_the_record_lacks_is_named():
    few = cathedral.cost_control(*_gate_ledger(actions=19, asks=1))
    assert few["verdict"] == cathedral.INSUFFICIENT_EVIDENCE and "under the 20" in few["missing"][0]
    unasked = cathedral.cost_control(*_gate_ledger(actions=20, asks=0))
    assert unasked["verdict"] == cathedral.INSUFFICIENT_EVIDENCE and "never asked" in unasked["missing"][0]
    journal, since, until = _gate_ledger(actions=20, asks=2)
    young = cathedral.cost_control(journal, since - DAY, until)
    assert young["verdict"] == cathedral.INSUFFICIENT_EVIDENCE and "after the window starts" in young["missing"][0]
    past = cathedral.cost_control(journal, until, until + DAY)              # facts outside the window do not count
    assert past["dispatched"] == 0 and past["cost"]["founder_decisions_asked"] == 0


def test_section_55_outcomes_are_measured_or_say_what_is_missing(tmp_path, monkeypatch):
    home, key, body_id, clock = founders_body(tmp_path, monkeypatch, attest=True)
    since = datetime.now(timezone.utc)
    with observe(home) as journal:
        before = cathedral.section_55(journal, since, later())
    assert before["verified_mission_closures"] == {"status": "MEASURED", "start": 0, "end": 0, "moved": False}
    assert before["founder_usability"]["status"] == before["external_effect"]["status"] == \
        cathedral.INSUFFICIENT_EVIDENCE
    close_mission(home, key, body_id, "m:tier", clock)
    with observe(home) as journal:
        after = cathedral.section_55(journal, since, later())
    assert after["verified_mission_closures"]["moved"] is True
    assert after["founder_usability"]["status"] == "MEASURED" and after["founder_usability"]["moved"] is False
    assert after["real_business_loops"]["verified_revenue"] == {"start": {}, "end": {}}
    assert "none is ruled out" in after["external_effect"]["missing"]       # self-reported results never show one


# -- on the Body's own schedule --------------------------------------------------------------------------------

def _run(home, clock, ticks: int = 60) -> None:
    assert Body(home, clock=clock).run(tick_seconds=0.05, max_ticks=ticks) == 0


def _facts(home) -> list:
    with observe(home) as journal:
        return [e.payload for e in journal.replay(cathedral.EVALUATED)]


def test_the_running_body_evaluates_both_conditions_on_its_schedule_and_only_reports(tmp_path, monkeypatch):
    home, key, body_id, clock = founders_body(tmp_path)
    monkeypatch.setattr(cathedral, "KERNEL_ROOT", busy_repo(tmp_path, clock.now))
    monkeypatch.setattr(cathedral, "kill_condition", lambda: {"then": "suspend_expansion_and_escalate(alfonso)"})
    _run(home, clock)
    facts = {f["condition"]: f for f in _facts(home)}
    assert set(facts) == {"cathedral", "self_authorization"} and len(_facts(home)) == 2
    first = facts["cathedral"]
    assert first["activity"]["counts"]["new_py"] == 12 and first["first_clause"]["conditional"]["verdict"] == \
        cathedral.CATHEDRAL
    assert first["second_clause"]["verdict"] == first["verdict"] == cathedral.INSUFFICIENT_EVIDENCE
    assert set(first["section_55"]) == {"verified_mission_closures", "real_business_loops", "external_effect",
                                        "founder_usability"}
    assert all(f["authority_created"] is False and "stopped, paused, disabled and asked nothing" in f["acts"]
               for f in facts.values())
    # the same day after a restart: nothing is evaluated twice
    _run(home, clock, ticks=5)
    assert len(_facts(home)) == 2
    clock.advance(86400)                                                      # and the next day is evaluated again
    _run(home, clock)
    assert [f["condition"] for f in _facts(home)].count("cathedral") == 2
    assert morning_projection(home)["kill_conditions"]["cathedral"]["at"] == _facts(home)[-1]["at"]


def test_a_finding_stops_and_asks_nothing_and_the_body_keeps_closing_missions(tmp_path, monkeypatch):
    home, key, body_id, clock = founders_body(tmp_path)
    monkeypatch.setattr(cathedral, "KERNEL_ROOT", busy_repo(tmp_path, clock.now))
    with Body(home, clock=clock) as body:
        body.journal.record("capability.state", {"capability_id": "ghost", "state": "ATTACHED", "by": "itself"})
    ws = workspace(home, "m:after")
    drop(home, signed(key, body_id, "MISSION", mission(
        "m:after", checks=[note_check("c", ws / "c.txt", "ok")], strategies=[write_strategy("w", "c.txt", "ok", ["c"])],
        capabilities=["fs.read", "fs.write"], targets=("fs:*", "workspace:c.txt")), now=clock.now))
    _run(home, clock)
    report = [f for f in _facts(home) if f["condition"] == "self_authorization"][-1]
    assert report["verdict"] == cathedral.FOUND
    with observe(home) as journal:
        kinds = {e.type for e in journal.replay()}
        assert [e.payload["mission_id"] for e in journal.replay("mission.achieved")] == ["m:after"]
    assert not kinds & {"greg.body.paused", "greg.body.stop_persisted", "greg.decision.requested"}
    assert not Layout(home).stop_file.exists() and not Layout(home).pause_file.exists()
    assert morning_projection(home)["kill_conditions"]["self_authorization"]["verdict"] == cathedral.FOUND


def test_an_evaluation_that_fails_is_recorded_as_unknown_and_the_body_runs_on(tmp_path, monkeypatch):
    home, _key, _body_id, clock = founders_body(tmp_path)

    def broken(*_a, **_k):
        raise RuntimeError("detector fault")
    monkeypatch.setattr(cathedral, "activity", broken)
    monkeypatch.setattr(cathedral, "self_authorization", broken)
    _run(home, clock)
    facts = _facts(home)
    assert sorted(f["condition"] for f in facts) == ["cathedral", "self_authorization"]
    assert all(f["verdict"] == cathedral.INSUFFICIENT_EVIDENCE and "detector fault" in f["missing"][0] for f in facts)


def test_greg_cathedral_prints_every_clause_and_writes_nothing(closed_body, tmp_path, capsys):
    before = ledger_digest(closed_body)
    assert cli.main(["--home", str(closed_body), "cathedral", "--body", "--repo", str(tmp_path)]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["self_authorization"]["clauses"] and data["second_clause"]["rule"] == cathedral.COST_CONTROL_RULE
    assert set(data["section_55"]) and ledger_digest(closed_body) == before


def test_an_overrun_the_founder_approved_is_not_spend_outside_the_grant(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock, mid = Clock(), "m:overrun"
    note = workspace(home, mid) / "note.txt"
    drop(home, signed(key, body_id, "MISSION", mission(
        mid, checks=[note_check("c", note, "final")], budget=0.5, capabilities=["fs.read", "fs.write"],
        strategies=[write_strategy("w", "note.txt", "draft", ["c"], cost_usd=1.0)])))
    with Body(home, clock=clock) as body:
        for _ in range(2):
            body.tick()
            clock.advance(1)
        [ask] = [r for r in body.engine.book.open_requests() if r["kind"] == "APPROVAL"]
        drop(home, signed(key, body_id, "DECISION", {"request_id": ask["request_id"], "answer": "approve",
                                                     "reason": "worth the overrun"}))
        for _ in range(3):
            body.tick()
            clock.advance(1)
        assert body.engine.book.missions[mid].spent_usd == 1.0
        [run] = [e.payload for e in body.journal.replay("mission.action")
                 if e.payload.get("status") == "DONE" and e.payload.get("cost_usd")]
    assert clause(evaluate(home), "spend outside its grant")["status"] == cathedral.NOT_FOUND
    # an approved metered run the founder says did not execute keeps its cap booked; that is no overspend either
    kept = forge(home, lambda j, l: j.record("mission.action", {**run, "attempt": 2, "status": "RECONCILED_NOT_EXECUTED",
                                                                "route": "founder_reconciliation", "receipt": None},
                                             key="kept"))
    assert clause(kept, "spend outside its grant")["status"] == cathedral.NOT_FOUND
    # one approval funds one run: a second in the same scope is beyond what was signed
    again = forge(home, lambda j, l: j.record("mission.action", {**run, "attempt": 2}, key="again"))
    assert "of a signed budget of $0.5" in clause(again, "spend outside its grant")["found"][0]["why"]
