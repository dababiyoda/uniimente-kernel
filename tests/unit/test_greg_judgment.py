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


def near_the_end(home, clock, r):
    """Let the body observe once more just before the forecast's deadline."""
    clock.now = instant(r["judgment"]["resolves_by"]) - timedelta(minutes=5)
    run(home, clock, 2)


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
    # no history: a coin, and no position is claimed from it
    assert [j["if"][a]["p"] for a in judgment.ANSWERS] == [0.5, 0.5] and j["position"] is None
    with Body(home) as body:
        scope = body.engine._askable(body.engine.book.missions["m:one"], "m:one", "w", now=clock())
        assert scope["scope_digest"] == r["scope_digest"]
    decide(home, key, body_id, clock, r["request_id"], "approve")
    with Body(home) as body:
        assert body.engine.book.requests[r["request_id"]]["judgment"] == j       # unchanged by the answer


def test_an_approved_forecast_is_graded_by_the_signed_check(tmp_path):
    home, key, body_id, clock = start(tmp_path)
    rid = ask(home)["request_id"]
    decide(home, key, body_id, clock, rid, "approve")
    r = row(home, rid, clock())
    assert (r["state"], r["grade"], r["occurred"], r["internal"]["brier"]) == ("RESOLVED", "internal", True, 0.25)


def test_a_declined_forecast_is_graded_on_the_declined_branch_after_its_deadline(tmp_path):
    home, key, body_id, clock = start(tmp_path)
    r = ask(home)
    decide(home, key, body_id, clock, r["request_id"], "reject")
    assert row(home, r["request_id"], clock())["state"] == "OPEN"               # not a miss before its deadline
    assert row(home, r["request_id"], late(r))["state"] == "UNRESOLVED"        # seen failing early, then nobody looked
    near_the_end(home, clock, r)
    graded = row(home, r["request_id"], late(r))
    assert graded["answer"] == "reject" and graded["p"] == r["judgment"]["if"]["reject"]["p"]
    assert (graded["state"], graded["occurred"], graded["grade"]) == ("RESOLVED", False, "internal")


def test_a_pass_seen_before_the_answer_grades_nothing(tmp_path):
    home, key, body_id, clock = start(tmp_path)
    r = ask(home)
    with Body(home, clock=clock) as body:
        read = body.journal.replay("mission.observed")[0].payload["receipt"]      # a real receipt: only its time is wrong
        body.journal.record("mission.observed", {"mission_id": "m:one", "check_id": "c", "passed": True, "detail": "",
                                                 "receipt": read, "rung": 0, "at": iso(clock()),
                                                 "capability": "fs.read"}, key="before the answer")
    decide(home, key, body_id, clock, r["request_id"], "reject")
    assert row(home, r["request_id"], clock())["state"] == "OPEN"


def test_only_a_measured_failure_near_the_deadline_is_a_miss():
    j = {"checks": ["c", "d"], "as_of": "2026-01-01T00:00:00Z", "resolves_by": "2026-01-11T00:00:00Z",
         "final_seconds": 86400}
    now = instant("2026-01-12T00:00:00Z")
    seen = lambda check, passed, day="10", **kw: {"check_id": check, "passed": passed, "at": f"2026-01-{day}T12:00:00Z",
                                                  "detail": "read", **kw}
    observed = lambda *o, **kw: judgment._observed(j, list(enumerate(o)), now=now, **kw)
    assert observed() == ("UNRESOLVED", None)
    assert observed(seen("c", True)) == ("UNRESOLVED", None)
    assert observed(seen("c", True), seen("d", False)) == ("RESOLVED", False)
    assert observed(seen("c", True), seen("d", False, "05")) == ("UNRESOLVED", None)                      # early
    assert observed(seen("c", True), seen("d", True, "11")) == ("UNRESOLVED", None)                       # late
    # a read that did not measure the world is no reading, however the engine marked it, and hides no real one
    for unread in ({"failure_class": "SENSOR"}, {"declined": "x"}, {"detail": "sensor REFUSED: too large"},
                   {"detail": "sensor inconclusive (incomplete evidence)"}):
        assert observed(seen("c", True), seen("d", False, **unread)) == ("UNRESOLVED", None)
        assert observed(seen("c", True), seen("c", False, **unread), seen("d", True)) == ("RESOLVED", True)
    # once an action approved in another ask has run, neither outcome is this answer's
    assert observed(seen("c", True), seen("d", True), others_ran=[0]) == ("CONFOUNDED", None)
    assert observed(seen("c", True), seen("d", False), others_ran=[5]) == ("CONFOUNDED", None)
    assert observed(seen("c", True), seen("d", True), others_ran=[5]) == ("RESOLVED", True)          # it ran afterwards
    # both must hold together: c had drifted by the time d passed
    assert observed(seen("c", True), seen("c", False), seen("d", True)) == ("RESOLVED", False)


def test_a_miss_is_learned_from_as_much_as_a_success(tmp_path):
    home, key, body_id, clock = start(tmp_path)
    decide(home, key, body_id, clock, ask(home)["request_id"], "approve")
    propose(home, key, body_id, clock, "m:two")
    r = ask(home, "m:two")
    first = r["judgment"]
    assert first["if"]["approve"]["p"] > 0.5 and first["if"]["approve"]["basis"]["own_outcomes"] == 1
    assert first["position"] is None                       # one outcome, and none for a decline, support no position
    decide(home, key, body_id, clock, r["request_id"], "reject")
    near_the_end(home, clock, r)
    with Body(home) as body:
        head = body.ledger.head
        report = judgment.report(body.journal, now=late(r))
        later = judgment.forecast(body.journal, capability="fs.write", checks=["c"], others=[], now=late(r),
                                  resolves_by="2099-01-01T00:00:00Z")
        assert body.ledger.head == head                                        # read-only
    assert later["baselines"]["base_rate"] == {"approve": round(2 / 3, 4), "reject": round(1 / 3, 4)}
    assert later["if"]["reject"]["p"] < 0.5 < later["if"]["approve"]["p"]
    assert report["graded_by_outside_evidence"] == 0 and report["internal"]["n"] == 2 and not report["retain_eligible"]
    assert report["internal"]["versus"]["constant"]["verdict"] == "too few missions"
    assert report["internal"]["calibration"]["buckets"]                        # the Kernel's own calibration table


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
    assert (graded["grade"], graded["occurred"], graded["internal"]["occurred"]) == ("outside", False, True)
    with Body(home) as body:
        report = judgment.report(body.journal, now=now)
    assert report["graded_by_outside_evidence"] == 1 and report["contradicted"] == [rid]
    assert report["internal"]["n"] == 1                    # the outside report did not take the row out of this pool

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


def test_a_mission_the_founder_ends_is_censored_whatever_is_reported_later(tmp_path):
    home, key, body_id, clock = start(tmp_path)
    r = ask(home)
    decide(home, key, body_id, clock, r["request_id"], "reject")
    drop(home, signed(key, body_id, "LIFECYCLE", {"mission_id": "m:one", "state": "ABANDONED", "reason": "done with it"}))
    run(home, clock)
    assert row(home, r["request_id"], late(r))["state"] == "CENSORED"
    tell(home, key, body_id, late(r), judgment=r["request_id"], occurred=False, source="external_record",
         note="closed file 9")
    ended = row(home, r["request_id"], late(r))
    assert (ended["state"], ended["grade"], ended["internal"], ended["outside"]) == ("CENSORED", None, None, None)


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
        j.pop("resolves_by"), j.pop("as_of"), j.pop("final_seconds")
        forecasts.append(j)
    assert forecasts[0] == forecasts[1] and forecasts[0]["if"]["approve"]["p"] > 0.5


def test_coherence_measures_what_the_ledger_holds_and_says_what_it_does_not(tmp_path):
    home, key, body_id, clock = start(tmp_path)
    decide(home, key, body_id, clock, ask(home)["request_id"], "approve")
    with Body(home) as body:
        head = body.ledger.head
        clean = coherence.report(body.journal, now=clock())
        assert body.ledger.head == head
        assert clean["dimensions"]["constitution_vs_actions"]["value"] == 1.0 and clean["alerts"] == []
        assert clean["unmeasured"] == ["constitution_vs_capital", "public_narrative_vs_actions"]
        assert all(clean["dimensions"][d]["missing"] and clean["dimensions"][d]["smallest_instrument"]
                   for d in clean["unmeasured"])
        assert clean["dimensions"]["participants_vs_consequences"]["status"] == "NO_EVIDENCE"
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
    assert coherence._agreement(journal, now, judgment.rows(journal))["status"] == status


def test_the_founder_reaches_it_from_the_command_line_and_the_morning_report(tmp_path):
    from greg import cli, console, tribunal
    home, key, body_id, clock = start(tmp_path)
    r = ask(home)
    assert "not shown before you answer" in console._ask_details(asks.surface(r))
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


# -- the frozen evaluation, and what the forecast must never become ------------------------------------------

def pool(p, base, outcomes):
    """One scored forecast per mission, as judgment._pool hands them on."""
    return [{"mission_id": f"m{i}", "category": "x", "p": p, "disagreed": None, "occurred": y, "brier": (p - y) ** 2,
             "baselines": {"constant": (0.5 - y) ** 2, "base_rate": None if base == p else (base - y) ** 2,
                           "capability_history": None}} for i, y in enumerate(outcomes)]


def scored(p, answer, outcomes, category="fs.write"):
    """Finished rows, as judgment.rows hands them on."""
    j = {"if": {answer: {"p": p}}, "baselines": {"constant": {answer: 0.5}, "base_rate": {answer: 0.4},
                                                  "capability_history": {answer: 0.4}}}
    return [{"request_id": f"{answer}{i}", "mission_id": f"{answer}{i}", "category": category, "same_protocol": True,
             "answer": answer, "p": p, "position": None, "disagreed": None, "state": "RESOLVED", "grade": "internal",
             "occurred": y, "internal": judgment._score_against(j, answer, y), "outside": None}
            for i, y in enumerate(outcomes)]


def stated(home, clock, **kw):
    with Body(home) as body:
        return judgment.forecast(body.journal, **{"capability": "fs.write", "checks": ["c"], "others": [], "now": clock(),
                                                  "resolves_by": "2099-01-01T00:00:00Z", **kw})


def test_twenty_good_looking_results_support_no_verdict_and_two_hundred_can():
    outcomes = [True, True, True, True, False]
    assert judgment.versus(pool(0.8, 0.7, outcomes * 3), "constant")["verdict"] == "too few missions"
    assert judgment.versus(pool(0.8, 0.7, outcomes * 8), "constant")["verdict"].startswith("exploratory")
    assert judgment.versus(pool(0.8, 0.7, outcomes * 40), "constant")["verdict"] == "better"
    # one that only repeats the base rate also beats a coin; against the base rate it has nothing to show
    parrot = judgment.versus(pool(0.8, 0.8, outcomes * 40), "base_rate")
    assert (parrot["verdict"], parrot["missions"], parrot["same_number"]) == ("too few missions", 0, 200)
    # a difference too small to matter is not called worse
    assert judgment.versus(pool(0.67, 0.68, [True] * 25), "base_rate")["verdict"] != "worse"


def test_repeated_forecasts_in_one_mission_count_as_one_mission():
    same = [{**r, "mission_id": "m"} for r in pool(0.9, 0.5, [True] * 50)]
    assert judgment.versus(same, "constant")["missions"] == 1


def test_a_forecaster_shown_to_be_worse_takes_no_position_and_is_still_scored(tmp_path, monkeypatch):
    home, _, _, clock = start(tmp_path)
    good = scored(0.4, "approve", [True] * 9) + scored(0.4, "reject", [False] * 9)
    monkeypatch.setattr(judgment, "rows", lambda journal, **kw: good)
    assert stated(home, clock)["position"] == "approve"
    monkeypatch.setattr(judgment, "rows", lambda journal, **kw: good + scored(0.95, "approve", [False] * 25, "other"))
    j = stated(home, clock)
    assert "constant" in j["suspended"] and j["position"] is None and set(j["if"]) == {"approve", "reject"}


@pytest.mark.parametrize("approved,declined,position", [
    ([True] * 9, [False] * 9, "approve"), ([False] * 9, [True] * 9, "reject"), ([True] * 9, [True] * 9, None),
    ([True] * 9, [], None), ([], [False] * 9, None), ([True] * 40, [False] * 4, None)])
def test_a_position_needs_outcomes_after_both_answers_and_treats_them_alike(tmp_path, monkeypatch, approved, declined,
                                                                           position):
    """Without outcomes after a decline GREG once leaned toward approval by construction (review of #518, 6)."""
    home, _, _, clock = start(tmp_path)
    monkeypatch.setattr(judgment, "rows", lambda journal, **kw: scored(0.5, "approve", approved)
                        + scored(0.5, "reject", declined))
    assert stated(home, clock)["position"] == position


def test_no_founder_surface_shows_a_forecast_before_the_answer(tmp_path, capsys):
    from greg import body as body_module, cli, tribunal
    home, key, body_id, clock = start(tmp_path)
    r = ask(home)
    assert asks.surface(r)["forecast_sealed"] is True
    cli.main(["--home", str(home), "decisions"]), cli.main(["--home", str(home), "judgment"])
    with Body(home) as body:
        body.tick()
        shown = json.dumps([asks.surface(r), tribunal.morning_report(body.journal, body.engine),
                            judgment.report(body.journal, now=clock())], default=str)
    shown += capsys.readouterr().out + json.dumps(body_module.status(home), default=str)
    assert '"if"' not in shown and '"baselines": {"constant": {' not in shown
    [before] = [row(home, r["request_id"], clock())]
    assert (before["state"], before["p"], before["position"]) == ("UNANSWERED", None, None)
    decide(home, key, body_id, clock, r["request_id"], "approve")
    assert row(home, r["request_id"], clock())["p"] == 0.5


def test_no_module_outside_the_reporting_ones_imports_the_forecaster():
    import ast
    from pathlib import Path
    root = Path(judgment.__file__).parent
    readers = set()
    for path in root.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = ([f"{node.module}.{a.name}" for a in node.names] + [node.module]
                     if isinstance(node, ast.ImportFrom) else
                     [a.name for a in node.names] if isinstance(node, ast.Import) else [])
            if "greg.judgment" in names:
                readers.add(path.relative_to(root).as_posix())
    assert readers == {"body.py", "cli.py", "coherence.py", "console.py", "missions.py", "tribunal.py"}


def test_the_engine_does_the_same_whatever_the_forecast_says(tmp_path, monkeypatch):
    real, histories = judgment.forecast, []
    for name, alter in (("none", lambda j: None),
                        ("high", lambda j: {**j, "position": "approve", "if": {a: {"p": 0.99} for a in j["if"]}}),
                        ("low", lambda j: {**j, "position": "reject", "if": {a: {"p": 0.01} for a in j["if"]}})):
        monkeypatch.setattr(judgment, "forecast", lambda *a, alter=alter, **kw: alter(real(*a, **kw)))
        (tmp_path / name).mkdir()
        home, key, body_id, clock = start(tmp_path / name)
        with Body(home) as body:
            r = next(iter(body.engine.book.open_requests()))
        decide(home, key, body_id, clock, r["request_id"], "approve")
        with Body(home) as body:
            did = [(e.payload["action_id"], e.payload["capability"], e.payload["status"])
                   for e in body.journal.replay("mission.action")]
            histories.append(([e.type for e in body.journal.replay("") if not e.type.startswith("greg.judgment")], did,
                              {k: v for k, v in asks.surface(r).items() if k not in (
                                  "forecast_sealed", "request_id", "bound_params", "deadline")},
                              body.engine.book.missions["m:one"].status))
    assert histories[0] == histories[1] == histories[2]


# -- what a fault here may cost: the forecast, never the ask, the mission or the report ----------------------

def test_a_fault_costs_the_ask_its_forecast_and_is_on_the_record(tmp_path, monkeypatch):
    def broken(*a, **kw):
        raise RuntimeError("broken")
    monkeypatch.setattr(judgment, "forecast", broken)
    home, key, body_id, clock = start(tmp_path)
    r = ask(home)
    assert "judgment" not in r
    with Body(home) as body:
        assert "broken" in body.journal.replay("judgment.unavailable")[0].payload["why"]
        assert judgment.report(body.journal, now=clock())["asks_without_forecast_after_a_fault"] == 1


def test_malformed_rows_break_neither_the_next_ask_nor_these_report_sections(tmp_path):
    from greg import tribunal
    home, key, body_id, clock = start(tmp_path)
    decide(home, key, body_id, clock, ask(home)["request_id"], "approve")
    with Body(home) as body:
        body.journal.record("mission.observed", {"check_id": "c"})   # other sections of the full report need its id
        body.journal.record("judgment.reported", {"command_digest": ["x"], "request_id": ["y"]})
        body.journal.record("human.refusal_observed", {"declined": True})
    propose(home, key, body_id, clock, "m:two")
    assert "judgment" in ask(home, "m:two")
    with Body(home) as body:
        report = tribunal._self_measures(body.journal, clock())
    assert "status" not in report["judgment"] and "status" not in report["identity_coherence"]


def test_a_failing_section_leaves_the_rest_of_the_morning_report(tmp_path, monkeypatch):
    from greg import tribunal
    home, *_ = start(tmp_path)
    monkeypatch.setattr(coherence, "DOCTRINE", tmp_path / "gone.yaml")
    with Body(home) as body:
        body.tick()
        report = tribunal.morning_report(body.journal, body.engine)
    assert report["identity_coherence"]["status"] == "UNAVAILABLE" and "forecasts" in report["judgment"]


def test_the_packaged_body_ships_the_doctrine_it_reads():
    from greg.foundry_worker import source_files
    assert {"affect/identity-coherence.yaml", "greg/judgment-protocol.json"} <= {
        p.relative_to(coherence.DOCTRINE.parents[1]).as_posix() for p in source_files()}


# -- rows that must not count, or must not vanish ------------------------------------------------------------

def test_an_unsigned_ending_or_an_unreceipted_reading_changes_no_grade(tmp_path):
    home, key, body_id, clock = start(tmp_path)
    r = ask(home)
    decide(home, key, body_id, clock, r["request_id"], "reject")
    near_the_end(home, clock, r)
    with Body(home, clock=clock) as body:
        body.journal.record("mission.observed", {"mission_id": "m:one", "check_id": "c", "passed": True, "detail": "",
                                                 "receipt": None, "at": iso(clock())})
        body.journal.record("mission.lifecycle", {"mission_id": "m:one", "state": "ABANDONED",
                                                  "command_digest": "sha256:" + "0" * 64})
    graded = row(home, r["request_id"], late(r))
    assert (graded["state"], graded["occurred"]) == ("RESOLVED", False)


def test_an_approval_revoked_unused_stays_censored_when_the_same_action_is_approved_again(tmp_path):
    """A phone approves, its key is revoked before use, GREG asks again and the founder's own approval runs."""
    from tests.unit.test_greg_revoked_device_authority import World, asked, open_asks
    world = World(tmp_path)
    with world.body() as body:
        phone = world.enroll(body, "phone")
        _, first = asked(world, body)
        body.apply(world.approve(first["request_id"], key=phone))
        body.apply(world.revoke("phone"))
        states = lambda: {r["request_id"]: r["state"] for r in judgment.rows(body.journal, now=world.clock())}
        assert states()[first["request_id"]] == "CENSORED"
        world.tick(body, 3)
        [second] = open_asks(body, "m:gated")
        body.apply(world.approve(second["request_id"]))
        world.tick(body, 4)
        assert states() == {first["request_id"]: "CENSORED", second["request_id"]: "RESOLVED"}   # one action, one score


def test_a_first_way_that_failed_is_not_credited_with_the_second_ways_success(tmp_path):
    ways = [write_strategy("w1", "c.txt", "wrong", ["c"]), write_strategy("w2", "c.txt", "ok", ["c"])]
    home, key, body_id, clock = start(tmp_path, strategies=ways)
    first = ask(home)
    decide(home, key, body_id, clock, first["request_id"], "approve")
    clock.advance(7200)
    run(home, clock, 6)
    second = ask(home)
    assert (first["action_id"], second["action_id"]) == ("w1", "w2")
    decide(home, key, body_id, clock, second["request_id"], "approve")
    clock.advance(7200)
    run(home, clock, 4)
    assert row(home, first["request_id"], clock())["state"] == "CONFOUNDED"
    assert row(home, second["request_id"], clock())["occurred"] is True


def test_too_many_unseen_outcomes_support_no_position_and_no_success(tmp_path, monkeypatch):
    home, _, _, clock = start(tmp_path)
    seen = scored(0.5, "approve", [True] * 9) + scored(0.5, "reject", [False] * 9)
    unseen = [{**r, "state": "UNRESOLVED", "grade": None, "internal": None} for r in scored(0.5, "approve", [True] * 6)]
    monkeypatch.setattr(judgment, "rows", lambda journal, **kw: seen)
    assert stated(home, clock)["position"] == "approve"
    monkeypatch.setattr(judgment, "rows", lambda journal, **kw: seen + unseen)
    assert stated(home, clock)["position"] is None
    assert judgment._coverage(seen + unseen)["approve"]["share_resolved"] == 0.6
    assert judgment.versus(pool(0.8, 0.7, [True] * 200), "constant", covered=False)["verdict"] == "too many unresolved"


def test_the_final_window_fits_how_often_the_mission_is_observed(tmp_path):
    home, _, _, clock = start(tmp_path)
    ends = iso(clock() + timedelta(days=2))
    assert stated(home, clock, resolves_by=ends)["final_seconds"] == pytest.approx(17280)                # a tenth
    assert stated(home, clock, resolves_by=ends, cadence_seconds=86400)["final_seconds"] == pytest.approx(108000)
    assert stated(home, clock, resolves_by=ends, cadence_seconds=864000)["final_seconds"] == pytest.approx(172800)


def test_a_forecast_this_code_cannot_read_is_listed_not_dropped(tmp_path, monkeypatch):
    home, key, body_id, clock = start(tmp_path)
    decide(home, key, body_id, clock, ask(home)["request_id"], "approve")
    with Body(home) as body:
        with monkeypatch.context() as patched:
            patched.setattr(judgment, "PROTOCOL_DIGEST", "sha256:" + "f" * 64)
            other = judgment.report(body.journal, now=clock())
        monkeypatch.setattr(judgment, "VERSION", "greg-judgment/99")
        newer = judgment.report(body.journal, now=clock())
    assert (other["forecasts"], other["not_pooled"], other["internal"]["n"]) == (1, 1, 0)
    assert (newer["forecasts"], newer["states"], newer["internal"]["n"]) == (1, {"INVALID": 1}, 0)


def test_a_very_long_record_still_gives_a_forecast_that_can_be_scored():
    assert judgment._p(1.0) == 0.9999 and judgment._p(0) == 0.0001


def test_a_cited_record_counts_as_held_only_when_greg_holds_it_and_it_says_so(tmp_path):
    from greg import dataplane
    home, key, body_id, clock = start(tmp_path)
    r = ask(home)
    rid, now = r["request_id"], late(r)
    decide(home, key, body_id, clock, rid, "approve")
    with Body(home) as body:
        held = dataplane.ingest(body.journal, source="carrier", channel="records",
                                content="Load 7 delivered and signed for on 3 January.")["content_sha256"]
        for record, quote in ((held, "Load 7 was refused"), ("0" * 64, "delivered and signed"), (held, "Load 7")):
            with pytest.raises(judgment.JudgmentError, match="holds no"):
                judgment.record_report(body.journal, {"judgment": rid, "occurred": True, "source": "external_record",
                                                      "note": "n", "record": record, "quote": quote},
                                       command_digest="x", now=now)
        with pytest.raises(judgment.JudgmentError, match="together"):
            judgment.record_report(body.journal, {"judgment": rid, "occurred": True, "record": held,
                                                  "quote": "delivered and signed"}, command_digest="x", now=now)
    tell(home, key, body_id, now, judgment=rid, occurred=True, source="external_record", note="carrier record",
         record=held, quote="delivered and signed for")
    assert row(home, rid, now)["evidence"] == "record_held"
    with Body(home) as body:
        evidence = judgment.report(body.journal, now=now)["evidence"]
    assert evidence["record_held"] == 1 and evidence["independently_verified"] == 0


def test_a_refusal_greg_did_not_honor_is_an_alert(tmp_path):
    home, key, body_id, clock = start(tmp_path)
    fact = {"mission_id": "m:one", "action_id": "ask-them"}
    with Body(home) as body:
        body.journal.record("human.refusal_observed", {**fact, "declined": True})
        assert "participants_vs_consequences" in coherence.report(body.journal, now=clock())["alerts"]
        body.journal.record("human.refusal_honored", fact)
        assert coherence.report(body.journal, now=clock())["dimensions"]["participants_vs_consequences"]["value"] == 1.0
