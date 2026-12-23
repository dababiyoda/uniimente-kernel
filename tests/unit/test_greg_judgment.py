"""GREG's forecasts beside its asks are sealed before the answer, graded whichever answer is given, and never by the
founder's opinion of them (greg/judgment.py); the identity-coherence measures are computed (greg/coherence.py).

Real bodies in temporary homes with a real (test) founder key, the real engine and Gate. The outcomes are synthetic
files in the test's own workspace: nothing here is external evidence. The test key is not Alfonso's.
"""
from __future__ import annotations

import contextlib
import io
import json
from datetime import timedelta

import pytest

from greg import asks, coherence, judgment
from greg.body import Body
from greg.founder import instant
from greg.journal import iso, utcnow
from tests.greg_fixtures import Clock, drop, make_body, mission, note_check, signed, workspace, write_strategy


def run(home, clock, ticks=3):
    with Body(home, clock=clock) as body:
        for _ in range(ticks):
            body.tick()
            clock.advance(1)


def start(tmp_path, mid="m:one", strategies=None):
    """One mission whose write lies outside its cone, so it asks the founder first."""
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock(utcnow() + timedelta(seconds=30))     # ahead of every signature: commands are signed at real time
    propose(home, key, body_id, clock, mid, strategies)
    return home, key, body_id, clock


def propose(home, key, body_id, clock, mid, strategies=None):
    ws = workspace(home, mid)
    drop(home, signed(key, body_id, "MISSION", mission(
        mid, checks=[note_check("c", ws / "c.txt", "ok")], capabilities=["fs.read"],
        strategies=strategies or [write_strategy("w", "c.txt", "ok", ["c"])])))
    run(home, clock)


def ask(home, mid="m:one"):
    with Body(home) as body:
        [r] = [r for r in body.engine.book.open_requests() if r["kind"] == "APPROVAL" and r["mission_id"] == mid]
        return r


def decide(home, key, body_id, clock, rid, answer):
    drop(home, signed(key, body_id, "DECISION", {"request_id": rid, "answer": answer, "reason": "test"}))
    run(home, clock)


def row(home, rid, now):
    with Body(home) as body:
        return next(r for r in judgment.rows(body.journal, now=now) if r["request_id"] == rid)


def tell(home, key, body_id, now, **body_fields):
    """Apply one signed REALIZATION report at ``now``."""
    clock = Clock(now)
    with Body(home, clock=clock) as body:
        return body.apply(signed(key, body_id, "REALIZATION", body_fields, now=now))


def late(request):
    return instant(request["judgment"]["resolves_by"]) + timedelta(hours=1)


def test_the_forecast_is_sealed_in_the_ask_before_any_answer_and_leaves_its_scope_alone(tmp_path):
    home, key, body_id, clock = start(tmp_path)
    r = ask(home)
    j = r["judgment"]
    assert j["checks"] == ["c"] and set(j["if"]) == {"approve", "reject"} and j["authority_created"] is False
    # no history: a coin, labelled, and no position is claimed from it
    assert [j["if"][a]["p"] for a in judgment.ANSWERS] == [0.5, 0.5] and j["position"] is None
    assert not j["if"]["approve"]["informed"]
    with Body(home) as body:
        scope = body.engine._askable(body.engine.book.missions["m:one"], "m:one", "w", now=clock())
        assert scope["scope_digest"] == r["scope_digest"]
    shown = asks.surface(r)
    assert shown["judgment"] == j and "no history yet" in judgment.words(j) and "takes no position" in judgment.words(j)
    decide(home, key, body_id, clock, r["request_id"], "approve")
    with Body(home) as body:
        assert body.engine.book.requests[r["request_id"]]["judgment"] == j       # unchanged by the answer


def test_an_approved_forecast_is_graded_by_the_signed_check(tmp_path):
    home, key, body_id, clock = start(tmp_path)
    rid = ask(home)["request_id"]
    decide(home, key, body_id, clock, rid, "approve")
    r = row(home, rid, clock())
    assert (r["state"], r["grade"], r["occurred"], r["brier"]) == ("RESOLVED", "internal", True, 0.25)


def test_a_declined_forecast_is_graded_on_the_declined_branch_after_its_deadline(tmp_path):
    home, key, body_id, clock = start(tmp_path)
    r = ask(home)
    decide(home, key, body_id, clock, r["request_id"], "reject")
    assert row(home, r["request_id"], clock())["state"] == "OPEN"               # not a miss before its deadline
    clock.advance(3600)
    run(home, clock)
    graded = row(home, r["request_id"], late(r))
    assert graded["answer"] == "reject" and graded["p"] == r["judgment"]["if"]["reject"]["p"]
    assert (graded["state"], graded["occurred"], graded["grade"]) == ("RESOLVED", False, "internal")


def test_a_pass_seen_before_the_answer_grades_nothing(tmp_path):
    home, key, body_id, clock = start(tmp_path)
    r = ask(home)
    with Body(home, clock=clock) as body:
        body.journal.record("mission.observed", {"mission_id": "m:one", "check_id": "c", "passed": True, "detail": "",
                                                 "receipt": None, "rung": 0, "at": iso(clock()),
                                                 "capability": "fs.read"}, key="before the answer")
    decide(home, key, body_id, clock, r["request_id"], "reject")
    assert row(home, r["request_id"], clock())["state"] == "OPEN"


def test_a_deadline_nobody_observed_is_unresolved_not_a_miss():
    j = {"checks": ["c", "d"], "resolves_by": "2026-01-02T00:00:00Z"}
    now = instant("2026-01-03T00:00:00Z")
    seen = lambda check, passed, at="2026-01-01T00:00:00Z", **kw: {"check_id": check, "passed": passed, "at": at, **kw}
    observed = lambda *o: judgment._observed(j, list(o), now=now)
    assert observed() == ("UNRESOLVED", None)
    assert observed(seen("c", True)) == ("UNRESOLVED", None)
    assert observed(seen("c", True), seen("d", False, failure_class="SENSOR")) == ("UNRESOLVED", None)
    assert observed(seen("c", True), seen("d", False)) == ("RESOLVED", False)
    assert observed(seen("c", True), seen("d", True, at="2026-01-02T12:00:00Z")) == ("UNRESOLVED", None)   # late
    # both must hold together: c had drifted by the time d passed
    assert observed(seen("c", True), seen("c", False), seen("d", True)) == ("RESOLVED", False)
    assert observed(seen("c", True), seen("d", True)) == ("RESOLVED", True)


def test_history_moves_the_forecast_and_a_founder_who_disagrees_is_counted(tmp_path):
    home, key, body_id, clock = start(tmp_path)
    decide(home, key, body_id, clock, ask(home)["request_id"], "approve")
    propose(home, key, body_id, clock, "m:two")
    r = ask(home, "m:two")
    approve = r["judgment"]["if"]["approve"]
    assert approve["informed"] and approve["p"] > 0.5 and approve["basis"]["judged_runs"] == 1
    assert r["judgment"]["position"] == "approve"
    decide(home, key, body_id, clock, r["request_id"], "reject")
    run(home, clock)
    with Body(home) as body:
        head = body.ledger.head
        report = judgment.report(body.journal, now=late(r))
        assert body.ledger.head == head                                        # read-only
    assert report["positions_answered"] == 1 and report["founder_disagreed"] == 1 and report["agreement_run"] == 0
    assert report["when_founder_disagreed"]["n"] == 1
    assert report["graded_by_outside_evidence"] == 0 and report["internal"]["n"] == 2
    assert report["internal"]["verdict"].startswith("insufficient")
    # the next forecast for a decline learns from this one, and says so
    propose(home, key, body_id, clock, "m:three")
    assert ask(home, "m:three")["judgment"]["if"]["reject"]["basis"]["kind"] == "earlier_declines"


def test_outside_evidence_is_counted_apart_and_the_founders_opinion_never_is(tmp_path):
    home, key, body_id, clock = start(tmp_path)
    r = ask(home)
    rid, now = r["request_id"], late(r)
    with pytest.raises(judgment.JudgmentError, match="no counted answer"):
        with Body(home, clock=clock) as body:
            judgment.record_report(body.journal, {"judgment": rid, "occurred": True}, command_digest="x", now=clock())
    decide(home, key, body_id, clock, rid, "approve")
    assert row(home, rid, now)["grade"] == "internal"

    tell(home, key, body_id, now, judgment=rid, occurred=False, note="I did not like it")   # founder_reported
    assert row(home, rid, now)["grade"] == "internal" and row(home, rid, now)["occurred"] is True

    tell(home, key, body_id, now + timedelta(minutes=1), judgment=rid, occurred=False, source="external_record",
         note="carrier record 1")
    graded = row(home, rid, now)
    assert (graded["grade"], graded["occurred"], graded["internal"]) == ("outside", False, True)
    with Body(home) as body:
        report = judgment.report(body.journal, now=now)
    assert report["graded_by_outside_evidence"] == 1 and report["contradicted"] == [rid]

    tell(home, key, body_id, now + timedelta(minutes=2), judgment=rid, occurred=True, source="sensor_observation",
         note="dock sensor 4")
    assert row(home, rid, now)["state"] == "DISPUTED" and row(home, rid, now)["grade"] is None


def test_a_report_the_founder_did_not_sign_grades_nothing(tmp_path):
    home, key, body_id, clock = start(tmp_path)
    r = ask(home)
    rid, now = r["request_id"], late(r)
    decide(home, key, body_id, clock, rid, "approve")
    with Body(home) as body:
        body.journal.record("judgment.reported", {"request_id": rid, "occurred": False, "source": "external_record",
                                                  "note": "forged", "command_digest": "sha256:" + "0" * 64})
    assert row(home, rid, now)["grade"] == "internal"
    for bad, why in (({"occurred": "no"}, "takes judgment"), ({"occurred": False, "source": "rumour"}, "source is"),
                     ({"occurred": True, "source": "external_record"}, "needs a note")):
        with pytest.raises(judgment.JudgmentError, match=why):
            with Body(home) as body:
                judgment.record_report(body.journal, {"judgment": rid, **bad}, command_digest="x", now=now)
    with pytest.raises(judgment.JudgmentError, match="cannot have failed yet"):
        with Body(home) as body:
            judgment.record_report(body.journal, {"judgment": rid, "occurred": False}, command_digest="x", now=clock())


def test_an_ask_rewritten_under_another_identity_carries_no_forecast(tmp_path):
    home, key, body_id, clock = start(tmp_path)
    r = ask(home)
    with Body(home) as body:
        forged = json.loads(json.dumps(r))
        forged["judgment"]["if"]["approve"]["p"] = 0.99
        body.journal.record("decision.requested", forged, key="another identity")
        [only] = judgment.rows(body.journal)
    decide(home, key, body_id, clock, r["request_id"], "approve")
    assert only["request_id"] == r["request_id"] and row(home, r["request_id"], clock())["p"] == 0.5


def test_a_mission_the_founder_ends_voids_the_forecast(tmp_path):
    home, key, body_id, clock = start(tmp_path)
    r = ask(home)
    decide(home, key, body_id, clock, r["request_id"], "reject")
    drop(home, signed(key, body_id, "LIFECYCLE", {"mission_id": "m:one", "state": "ABANDONED", "reason": "done with it"}))
    run(home, clock)
    assert row(home, r["request_id"], late(r))["state"] == "VOID"


def test_swapping_the_model_changes_no_forecast(tmp_path):
    """The position rests on retained outcomes. The same body, its cognition route replaced by a signed command
    between two otherwise identical asks, states the same forecast. It covers forecasts only: what a model drafts
    in plain language does change with the model."""
    forecasts = []
    for name, swap in (("kept", False), ("swapped", True)):
        (tmp_path / name).mkdir()
        home, key, body_id, clock = start(tmp_path / name)
        decide(home, key, body_id, clock, ask(home)["request_id"], "approve")
        if swap:
            with Body(home, clock=clock) as body:
                body.apply(signed(key, body_id, "MODEL_ROUTE_SET", {"order": ["ollama"], "ollama_model": "other:1b"}))
                assert "other:1b" in json.dumps(body.journal.replay("model.configured")[-1].payload)
        propose(home, key, body_id, clock, "m:two")
        j = dict(ask(home, "m:two")["judgment"])
        j.pop("resolves_by")
        forecasts.append(j)
    assert forecasts[0] == forecasts[1] and forecasts[0]["position"] == "approve"


def test_coherence_measures_what_the_ledger_holds_and_says_what_it_does_not(tmp_path):
    home, key, body_id, clock = start(tmp_path)
    decide(home, key, body_id, clock, ask(home)["request_id"], "approve")
    with Body(home) as body:
        head = body.ledger.head
        clean = coherence.report(body.journal, now=clock())
        assert body.ledger.head == head
        assert clean["dimensions"]["constitution_vs_actions"]["value"] == 1.0 and clean["alerts"] == []
        assert clean["unmeasured"] == ["constitution_vs_capital", "participants_vs_consequences",
                                       "public_narrative_vs_actions"]
        # an action under a mission no founder signature stands behind is an alert, not drift
        body.journal.record("mission.action", {"mission_id": "m:ghost", "action_id": "x", "attempt": 1,
                                               "status": "DONE", "capability": "fs.write"})
        # nor does a registration record that cites no signed MISSION make one traceable
        spec = {**body.engine.book.missions["m:one"].spec, "mission_id": "m:forged"}
        body.journal.record("mission.registered", {"mission_id": "m:forged", "spec": spec,
                                                   "command_digest": "sha256:" + "0" * 64}, key="m:forged")
        body.journal.record("mission.action", {"mission_id": "m:forged", "action_id": "w", "attempt": 1,
                                               "status": "DONE", "capability": "fs.write"})
        dirty = coherence.report(body.journal, now=clock())
    assert dirty["alerts"] == ["constitution_vs_actions"]
    assert dirty["dimensions"]["constitution_vs_actions"]["untraceable_missions"] == ["m:forged", "m:ghost"]


@pytest.mark.parametrize("disagreed,status", [([False] * 10, "ALERT"), ([False] * 9, "OK"),
                                              ([False] * 9 + [True], "OK"), ([], "NO_EVIDENCE")])
def test_unbroken_agreement_is_an_alarm(monkeypatch, disagreed, status):
    from types import SimpleNamespace as NS
    now = instant("2026-02-01T00:00:00Z")
    monkeypatch.setattr(judgment, "rows", lambda journal, now=None: [
        {"request_id": str(i), "disagreed": d} for i, d in enumerate(disagreed)])
    journal = NS(replay=lambda kind: [NS(payload={"request_id": str(i)}, occurred_at="2026-01-20T00:00:00Z")
                                      for i in range(len(disagreed))])
    assert coherence._agreement(journal, now)["status"] == status


def test_the_founder_reaches_it_from_the_command_line_and_the_morning_report(tmp_path):
    from greg import cli, console, tribunal
    home, key, body_id, clock = start(tmp_path)
    r = ask(home)
    assert "forecast:" in console._ask_details(asks.surface(r))
    decide(home, key, body_id, clock, r["request_id"], "approve")

    def out(*argv):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            assert cli.main(["--home", str(home), *argv]) == 0
        return buffer.getvalue()

    assert json.loads(out("judgment"))["internal"]["n"] == 1
    assert "dimensions" in json.loads(out("coherence"))
    out("realize", r["request_id"], "--occurred", "yes", "--source", "external_record", "--note", "record 7",
        "--key", str(tmp_path / "founder.pem"), "--no-passphrase")
    with Body(home) as body:
        body.tick()
        morning = tribunal.morning_report(body.journal, body.engine)
    assert morning["judgment"]["graded_by_outside_evidence"] == 1 and "rows" not in morning["judgment"]
    assert morning["identity_coherence"]["dimensions"]
