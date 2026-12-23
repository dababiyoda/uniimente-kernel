"""greg/black_start.py in-process (acceptance H.G13). The real-process scenario is
tests/integration/test_greg_recovery_scenarios_process.py::test_black_start_environment."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace

import pytest

from greg import black_start
from greg.founder import generate_founder_key, stamp
from tests.greg_fixtures import make_body


def test_a_checkout_whose_constitution_is_not_the_ratified_one_escalates(tmp_path, monkeypatch):
    """The ledger and body.json agree with each other, but the constitution this checkout compiles is another one:
    stage 2's constitution_hash_matches_ratified_version fails, so the outcome is to escalate, exit 3."""
    home, *_ = make_body(tmp_path)
    import compiler.ucl_compiler as ucl
    monkeypatch.setattr(ucl, "compile_constitution",
                        lambda root: SimpleNamespace(constitution_hash="sha256:" + "1" * 64))
    report = black_start.assess(home)
    assert report["integrity"]["chain_verified"] and not report["integrity"]["constitution_matches"]
    assert report["outcome"] == black_start.ESCALATE and black_start.exit_code(report) == 3
    assert "constitution this checkout compiles" in black_start.notification(report)["text"]


def test_a_body_that_never_ran_is_shown_down_with_nothing_to_revoke(tmp_path):
    home, *_ = make_body(tmp_path)
    report = black_start.assess(home)
    assert report["outcome"] == "shown_down" and black_start.exit_code(report) == 0
    assert report["shutdown"]["why"] == "the body never ran a main loop"
    assert report["credentials"]["device_delegations"] == [] and report["credentials"]["nodes"] == []
    assert len(report["credentials"]["founder_keys"]) == 1


def test_an_expired_delegation_is_still_listed_for_revocation(tmp_path):
    """Expiry is enforced at verification, on a clock a recovered copy may not trust: the core lists it anyway."""
    from greg.body import Body
    from tests.greg_fixtures import signed
    now = datetime.now(timezone.utc)
    home, key, body_id, _ = make_body(tmp_path)
    phone = generate_founder_key(tmp_path / "phone.pem", None)
    with Body(home) as body:
        body.apply(signed(key, body_id, "DEVICE_ENROLL", {"public_key": phone, "label": "old phone",
                                                          "kinds": ["DECISION"],
                                                          "expires_at": stamp(now + timedelta(days=1))}))
    listed = black_start.assess(home, now=now + timedelta(days=60))["credentials"]["device_delegations"]
    assert [d["label"] for d in listed] == ["old phone"]


def test_not_a_body_home_is_refused(tmp_path):
    with pytest.raises(black_start.BlackStartError, match="not a body home"):
        black_start.assess(tmp_path)


def test_the_notification_never_lands_in_the_home(tmp_path):
    home, *_ = make_body(tmp_path)
    report = black_start.assess(home)
    for inside in (home / "n.json", home / "inbox" / "n.json"):
        with pytest.raises(black_start.BlackStartError, match="outside the assessed home"):
            black_start.write_notification(report, inside)
    written = black_start.write_notification(report, tmp_path / "n.json")
    assert json.loads(written.read_text())["reality_status"] == black_start.NOT_SENT
    with pytest.raises(FileExistsError):
        black_start.write_notification(report, written)


# -- what is still owed (directive S47.A4) -----------------------------------------------------------------------------

SENT = ("w", "fs.write", True, None)          # the Gate dispatched it; the body died before a receipt


def _owing_body(tmp_path, dispatched=(SENT,)):
    """A body stopped with one mission waiting on Alfonso, two ended, and ``dispatched`` begun but never recorded."""
    from greg.body import Body
    from tests.greg_fixtures import Clock, drop, mission, note_check, signed, workspace, write_strategy
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        done = workspace(home, "m:done") / "n.txt"
        drop(home, signed(key, body_id, "MISSION", mission(
            "m:done", checks=[note_check("n", done, "finished")], strategies=[write_strategy("w", "n.txt", "finished",
            ["n"]), {"action_id": "look", "capability": "fs.list", "target": "workspace:.", "params": {"path": "."},
                     "cost_usd": 0.0, "advances": ["n"], "rationale": "a free read"}],
            capabilities=["fs.read", "fs.write", "fs.list"]), now=clock.now))
        asks = workspace(home, "m:asks") / "n.txt"
        drop(home, signed(key, body_id, "MISSION", mission("m:asks", checks=[note_check("n", asks, "never")],
                                                           strategies=[], capabilities=["fs.read"]),
                          now=clock.now))
        for _ in range(4):
            clock.advance(30)
            body.tick()
        drop(home, signed(key, body_id, "MISSION", mission(
            "m:ended", checks=[note_check("n", workspace(home, "m:ended") / "n.txt", "x")], strategies=[],
            capabilities=["fs.read"]), now=clock.now))
        clock.advance(30)
        body.tick()
        [ask] = [e.payload for e in body.journal.replay("decision.requested") if e.payload["mission_id"] == "m:ended"]
        drop(home, signed(key, body_id, "DECISION", {"request_id": ask["request_id"], "answer": "reject"}, now=clock.now))
        clock.advance(30)
        body.tick()
        drop(home, signed(key, body_id, "LIFECYCLE", {"mission_id": "m:ended", "state": "ABANDONED"}, now=clock.now))
        clock.advance(30)
        body.tick()
        status = {mid: m.status for mid, m in body.engine.book.missions.items()}
        for action, capability, claimed, result in dispatched:
            proposal = f"p-{action}-{capability}"
            body.journal.record("mission.dispatching", {"mission_id": "m:done", "action_id": action, "attempt": 7,
                                                        "capability": capability, "scope_digest": "s",
                                                        "proposal_id": proposal}, key=[proposal])
            if claimed:          # what policy/consequence_gate.py appends when it dispatches, and when it has a receipt
                body.ledger.append("grant_dispatch", {"proposal_id": proposal, "grant_id": "g-" + proposal})
            if result:
                body.ledger.append("receipt", {"grant_id": "g-" + proposal, "result": {"result_class": result}})
    assert status == {"m:done": "ACHIEVED", "m:asks": "ACTIVE", "m:ended": "ABANDONED"}
    return home


def test_the_core_lists_what_is_still_owed_and_an_unknown_outcome_first(tmp_path):
    home = _owing_body(tmp_path)
    before = (home / "ledger.jsonl").read_bytes()
    report = black_start.assess(home)
    owed = report["obligations"]
    assert [m["mission_id"] for m in owed["missions"]] == ["m:asks"]              # an ended mission owes nothing
    assert owed["missions"][0]["waits_on"] == "NO_STRATEGY" and owed["missions"][0]["mandate_expired"] is False
    assert [(q["mission_id"], q["kind"]) for q in owed["questions"]] == [("m:asks", "NO_STRATEGY")]
    assert [(u["mission_id"], u["action_id"]) for u in owed["unknown_outcomes"]] == [("m:done", "w")]
    assert owed["settled"] is False
    text = black_start.notification(report)["text"]
    assert "1 unfinished mission(s) and 1 unanswered question(s)" in text and "m:done w" in text
    assert (home / "ledger.jsonl").read_bytes() == before


@pytest.mark.parametrize("dispatched, unknown, receipts", [
    (("w", "fs.write", False, None), [], []),                    # the Gate never dispatched it: nothing happened
    (("look", "fs.list", True, None), [], []),                   # a free read cannot have changed anything
    (("gone", "fs.list", True, None), ["gone"], []),             # not shown to be a free step of its mission: listed
    (("w", "never.registered", True, None), ["w"], []),          # not shown to be read-only: listed
    (("w", "fs.write", True, "positive"), [], [("w", "positive")]),   # its outcome is known; nobody recorded it
])
def test_the_gates_own_record_decides_what_is_unknown(tmp_path, dispatched, unknown, receipts):
    """The rule MissionEngine._recover_dispatch applies on restart, read-only (review of #507)."""
    owed = black_start.assess(_owing_body(tmp_path, (dispatched,)))["obligations"]
    assert [u["action_id"] for u in owed["unknown_outcomes"]] == unknown
    assert [(r["action_id"], r["result"]) for r in owed["receipts_not_recorded"]] == receipts
    assert all(r["receipt"].startswith("sha256:") or len(r["receipt"]) == 64 for r in owed["receipts_not_recorded"])


def test_a_read_that_costs_money_is_not_a_free_read(tmp_path, monkeypatch):
    from greg import missions
    home = _owing_body(tmp_path, (("look", "fs.list", True, None),))
    real = missions.MissionBook

    class Book(real):
        def __init__(self, journal):
            super().__init__(journal)
            next(s for s in self.missions["m:done"].spec["strategies"] if s["action_id"] == "look")["cost_usd"] = 0.5
    monkeypatch.setattr(missions, "MissionBook", Book)
    owed = black_start.assess(home)["obligations"]
    assert [u["action_id"] for u in owed["unknown_outcomes"]] == ["look"]


def test_an_inventory_that_fails_keeps_the_rest_of_the_report_and_says_so(tmp_path, monkeypatch):
    home = _owing_body(tmp_path)

    def broken(*a):
        raise KeyError("a record it cannot fold")
    monkeypatch.setattr(black_start, "_obligations", broken)
    report = black_start.assess(home)
    assert report["shutdown"] and report["credentials"] is not None and "KeyError" in report["obligations"]["unavailable"]
    text = black_start.notification(report)["text"]
    assert "could NOT be read" in text and "unknown outcome" not in text


def test_a_command_the_body_never_read_is_owed(tmp_path):
    home = _owing_body(tmp_path)
    (home / "inbox" / "late.json").write_text("{}")
    report = black_start.assess(home)
    assert report["obligations"]["commands_not_read"] == ["late.json"]
    assert "1 command file(s)" in black_start.notification(report)["text"]


def test_an_uncertain_action_is_owed_until_it_is_reconciled(tmp_path, monkeypatch):
    from greg import missions
    home = _owing_body(tmp_path)
    real = missions.MissionBook

    class Book(real):
        def __init__(self, journal):
            super().__init__(journal)
            self.missions["m:asks"].uncertain["pay"] = {"capability": "mcp.act", "reasons": ["timed out"]}
    monkeypatch.setattr(missions, "MissionBook", Book)
    first = black_start.assess(home)["obligations"]["unknown_outcomes"][0]
    assert first["action_id"] == "pay" and "timed out" in first["why"]


def test_an_expired_mandate_is_said_on_the_clock_the_core_is_given(tmp_path):
    home = _owing_body(tmp_path)
    late = black_start.assess(home, now=datetime.now(timezone.utc) + timedelta(days=90))["obligations"]
    assert late["missions"][0]["mandate_expired"] is True


def test_nothing_owed_is_said_and_unverified_history_yields_no_list(tmp_path):
    home, *_ = make_body(tmp_path)
    assert "No action has an unknown outcome" in black_start.notification(black_start.assess(home))["text"]
    from greg.body import Layout
    ledger = Layout(home).ledger
    ledger.write_bytes(ledger.read_bytes().replace(b"founder", b"foundeR", 1))
    report = black_start.assess(home)
    assert report["outcome"] == black_start.ESCALATE and report["obligations"] is None
    assert "Still owed" not in black_start.notification(report)["text"]
