"""S43.A4 and S45.A3, unit S45-A: a correction after delivery holds what would consume the corrected output,
settlement keeps the outcomes it contaminates out of competence, and a correction watch re-reads delivered claims.

Each body test runs real signed missions on a real in-process body (tests/greg_fixtures.py); each fails on the code
before this change (the step re-ran on the rejected output, the competence ledger kept crediting it, and there was no
way to re-read a delivered claim's sources at a cadence).
"""
from __future__ import annotations

import pytest

from datetime import timedelta
import json

from greg import asks, corrections
from greg.body import Body
from greg.cognition import settlement
from greg.missions import active_constraint
from tests.greg_fixtures import Clock, drop, make_body, mission, note_check, signed, workspace, write_strategy


def ticks(body, clock, n, seconds=61):
    out = []
    for _ in range(n):
        out.append(body.tick())
        clock.advance(seconds)
    return out


def correction_asks(body, kind="EVIDENCE_CORRECTION"):
    return [r for r in asks.open_requests(body.journal.replay()) if r["kind"] == kind]


def copier(home, src, mid="m:copier"):
    """A standing mission: a document must say alpha, and a copy step hands the reading on to the workspace."""
    out = workspace(home, mid) / "out.txt"
    copy = write_strategy("copy", "out.txt", "", ["d"], requires=["c"])
    del copy["params"]["content"]
    copy["bind"] = [{"param": "content", "from": {"check_id": "c", "field": "text"}, "type": "string"}]
    return mission(mid, checks=[note_check("c", src, "alpha"), note_check("d", out, "alpha")], strategies=[copy],
                   capabilities=["fs.read", "fs.write"], closure={"kind": "infinite", "cadence_seconds": 60}), out


def held_and_rejected(tmp_path):
    docs = tmp_path / "docs"
    docs.mkdir()
    src = docs / "src.txt"
    src.write_text("alpha v1")
    (tmp_path / "body").mkdir()
    home, key, body_id, _ = make_body(tmp_path / "body", read_roots=[docs])
    spec, out = copier(home, src)
    drop(home, signed(key, body_id, "MISSION", spec))
    clock = Clock()
    body = Body(home, clock=clock).open()
    body.boot()
    ticks(body, clock, 4)
    [hold] = body.journal.replay("mission.held")[-1:]
    assert out.read_text() == "alpha v1"
    # the founder rejects what the standing mission delivered: the reading it rests on is impugned
    body.apply(signed(key, body_id, "CRITIQUE", {"target_event_id": hold.event_id, "verdict": "reject",
                                                 "evidence_type": "founder_judgment",
                                                 "text": "that document is not the source of truth"}, now=clock.now))
    ticks(body, clock, 1)
    return body, key, body_id, clock, src, out


def copy_runs(body):
    return [e.payload for e in body.journal.replay("mission.action")
            if e.payload["action_id"] == "copy" and e.payload["status"] == "DONE"]


def test_a_rejected_output_holds_the_step_that_would_consume_it_until_the_founder_reconfirms(tmp_path):
    body, key, body_id, clock, src, out = held_and_rejected(tmp_path)
    try:
        made = [e.payload for e in body.journal.replay("evidence.correction")]
        assert {x["class"] for x in made} == {"FOUNDER_REJECTED"} and {x["root"]["check_id"] for x in made} == {"c", "d"}
        [c] = [x for x in made if x["root"]["check_id"] == "c"]       # the reading the copy step consumes
        assert correction_asks(body, "CORRECTED_INPUT") == []        # no step has needed the input yet: nothing to ask
        done = len(copy_runs(body))
        out.unlink()                                     # the workspace copy is lost: the step would run again
        ticks(body, clock, 3)
        m = body.engine.book.missions["m:copier"]
        assert len(copy_runs(body)) == done              # never re-run on the rejected output
        assert m.blocker["type"] == "correction" and m.blocker["cause_id"] == c["cause_id"]
        [ask] = correction_asks(body, "CORRECTED_INPUT")
        assert m.blocker["action_id"] == "copy" and m.blocker["request_id"] == ask["request_id"]
        assert ask["evidence"]["step"] == "copy" and ask["evidence"]["cause_id"] == c["cause_id"]
        constraint = active_constraint(m, body.engine.book)
        assert constraint["blocker"]["kind"] == "CORRECTED_INPUT" and constraint["blocker"]["cause_class"] == \
            "FOUNDER_REJECTED"
        assert not out.exists()
        from greg import blockers
        for engine in (body.engine, None):           # the running engine, and the read-only projection
            [typed] = blockers.open_blockers(body.journal, engine=engine, mission_id="m:copier")
            assert typed["kind"] == "correction" and c["cause_id"] in typed["blocker"]
            assert ask["request_id"] in typed["next_move"]
        body.apply(signed(key, body_id, "DECISION", {"request_id": ask["request_id"], "answer": "approve"},
                          now=clock.now))
        ticks(body, clock, 3)
        assert len(copy_runs(body)) == done + 1 and out.read_text() == "alpha v1"
        lifted = [e.payload for e in body.journal.replay("mission.unblocked")
                  if (e.payload.get("resolved") or {}).get("type") == "correction"]
        assert lifted and "the founder approved this step" in lifted[-1]["why"]
        assert body.journal.replay("evidence.invalidated")      # history kept, nothing undone
    finally:
        body.close()


def test_a_reject_keeps_the_step_held_until_its_input_is_produced_again(tmp_path):
    body, key, body_id, clock, src, out = held_and_rejected(tmp_path)
    try:
        done = len(copy_runs(body))
        out.unlink()
        ticks(body, clock, 2)
        [ask] = correction_asks(body, "CORRECTED_INPUT")
        body.apply(signed(key, body_id, "DECISION", {"request_id": ask["request_id"], "answer": "reject"},
                          now=clock.now))
        ticks(body, clock, 3)
        assert correction_asks(body, "CORRECTED_INPUT") == []        # answered once, never asked again
        assert len(copy_runs(body)) == done and body.engine.book.missions["m:copier"].blocker["type"] == "correction"
        src.write_text("alpha v2")                       # a new source: the step's input is produced again
        ticks(body, clock, 4)
        assert len(copy_runs(body)) == done + 1 and out.read_text() == "alpha v2"
        assert body.engine.book.missions["m:copier"].blocker is None
    finally:
        body.close()


def test_a_revoked_phones_approve_releases_nothing_and_the_step_is_asked_again(tmp_path):
    """Outside review of #445: a phone's approve still released the step after the founder revoked the phone."""
    from greg.founder import generate_founder_key, load_founder_key
    body, key, body_id, clock, src, out = held_and_rejected(tmp_path)
    try:
        public = generate_founder_key(tmp_path / "phone.pem", None)
        phone = load_founder_key(tmp_path / "phone.pem", None)
        body.apply(signed(key, body_id, "DEVICE_ENROLL", {
            "public_key": public, "label": "phone", "kinds": ["DECISION"],
            "expires_at": (clock.now + timedelta(days=30)).isoformat().replace("+00:00", "Z")},
                          now=clock.now))
        done = len(copy_runs(body))
        out.unlink()
        ticks(body, clock, 2)
        [ask] = correction_asks(body, "CORRECTED_INPUT")
        body.apply(signed(phone, body_id, "DECISION", {"request_id": ask["request_id"], "answer": "approve"},
                          now=clock.now))
        kid = [e.payload for e in body.journal.replay("device.enrolled")][-1]["device_key_id"]
        body.apply(signed(key, body_id, "DEVICE_REVOKE", {"device_key_id": kid}, now=clock.now))
        assert ask["request_id"] in body.engine.book.voided
        ticks(body, clock, 4)
        assert len(copy_runs(body)) == done and not out.exists()
        [again] = correction_asks(body, "CORRECTED_INPUT")
        assert again["request_id"] != ask["request_id"]
        body.apply(signed(key, body_id, "DECISION", {"request_id": again["request_id"], "answer": "approve"},
                          now=clock.now))
        ticks(body, clock, 3)
        assert len(copy_runs(body)) == done + 1
    finally:
        body.close()


def test_a_later_mission_held_on_rejected_content_is_asked_about_and_only_its_own_step_is_released(tmp_path):
    """Outside review of #445: such a mission was blocked with no ask that could ever release it."""
    body, key, body_id, clock, src, out = held_and_rejected(tmp_path)
    try:
        spec, second = copier(body.layout.home, src, "m:second")
        body.apply(signed(key, body_id, "MISSION", spec, now=clock.now))
        ticks(body, clock, 4)
        asked = {r["mission_id"]: r for r in correction_asks(body, "CORRECTED_INPUT")}
        assert "m:second" in asked and not second.exists()
        out.unlink()
        ticks(body, clock, 3)
        body.apply(signed(key, body_id, "DECISION", {"request_id": asked["m:second"]["request_id"],
                                                     "answer": "approve"}, now=clock.now))
        ticks(body, clock, 4)
        assert second.read_text() == "alpha v1" and not out.exists()     # the other mission's step is still held
        src.write_text("alpha v2")                       # its input is produced again: its own ask is withdrawn
        ticks(body, clock, 4)
        assert out.read_text() == "alpha v2" and correction_asks(body, "CORRECTED_INPUT") == []
    finally:
        body.close()


def test_every_held_step_is_asked_about_and_each_ask_ends_with_its_mission(tmp_path):
    """Second review of #445: only the first of two held steps was asked about, so a reject of it stranded the other,
    and an ask stayed open after the founder abandoned its mission."""
    import copy
    body, key, body_id, clock, src, out = held_and_rejected(tmp_path)
    try:
        spec, second = copier(body.layout.home, src, "m:two")
        other = second.parent / "other.txt"
        twin = copy.deepcopy(spec["strategies"][0])
        twin.update(action_id="twin", advances=["e"], target="workspace:other.txt")
        twin["params"]["relative_path"] = "other.txt"
        spec["strategies"].append(twin)
        spec["success_checks"].append(note_check("e", other, "alpha"))
        body.apply(signed(key, body_id, "MISSION", spec, now=clock.now))
        ticks(body, clock, 4)

        def open_steps():
            return {r["evidence"]["step"]: r["request_id"] for r in correction_asks(body, "CORRECTED_INPUT")
                    if r["mission_id"] == "m:two"}
        asked = open_steps()
        assert set(asked) == {"copy", "twin"}
        body.apply(signed(key, body_id, "DECISION", {"request_id": asked["copy"], "answer": "reject"}, now=clock.now))
        ticks(body, clock, 3)
        assert open_steps() == {"twin": asked["twin"]} and not other.exists()
        body.apply(signed(key, body_id, "DECISION", {"request_id": asked["twin"], "answer": "approve"}, now=clock.now))
        ticks(body, clock, 4)
        assert other.read_text() == "alpha v1" and not second.exists()       # the rejected step is still held
        assert body.engine.book.missions["m:two"].blocker["action_id"] == "copy"
        from greg import blockers
        assert blockers.open_blockers(body.journal, engine=None, mission_id="m:two")
        # a third mission, held and then abandoned: its question is withdrawn with it
        spec, third = copier(body.layout.home, src, "m:three")
        body.apply(signed(key, body_id, "MISSION", spec, now=clock.now))
        ticks(body, clock, 4)
        assert [r for r in correction_asks(body, "CORRECTED_INPUT") if r["mission_id"] == "m:three"]
        body.apply(signed(key, body_id, "LIFECYCLE", {"mission_id": "m:three", "state": "ABANDONED", "reason": "no"},
                          now=clock.now))
        assert not [r for r in correction_asks(body, "CORRECTED_INPUT") if r["mission_id"] == "m:three"]
    finally:
        body.close()


def test_a_held_step_never_keeps_another_signed_way_from_running(tmp_path):
    """Last review of #445: a strategy that became runnable after the block never ran, even once the ask was rejected."""
    import copy
    body, key, body_id, clock, src, out = held_and_rejected(tmp_path)
    try:
        spec, second = copier(body.layout.home, src, "m:alt")
        ready = second.parent / "ready.txt"
        alt = copy.deepcopy(spec["strategies"][0])
        alt.pop("bind")
        alt.update(action_id="alt", requires=["ready"])
        alt["params"]["content"] = "alpha by the other way"
        spec["strategies"].append(alt)
        spec["success_checks"].append(note_check("ready", ready, "yes"))
        body.apply(signed(key, body_id, "MISSION", spec, now=clock.now))
        ticks(body, clock, 4)
        assert body.engine.book.missions["m:alt"].blocker["action_id"] == "copy" and not second.exists()
        ready.parent.mkdir(parents=True, exist_ok=True)
        ready.write_text("yes")
        ticks(body, clock, 4)
        assert second.read_text() == "alpha by the other way"
        assert [r for r in correction_asks(body, "CORRECTED_INPUT") if r["mission_id"] == "m:alt"] == []
    finally:
        body.close()


@pytest.mark.parametrize("why", ["a later rung", "a reading that could not decide"])
def test_a_check_this_pass_does_not_pursue_never_wakes_a_held_step(tmp_path, monkeypatch, why):
    """Review of #445: it counted as another way although this rung never selects it, so the mission blocked and
    unblocked on every reading."""
    import copy
    body, key, body_id, clock, src, out = held_and_rejected(tmp_path)
    try:
        spec, second = copier(body.layout.home, src, "m:rungs")
        later = copy.deepcopy(spec["strategies"][0])
        later.pop("bind")
        later.update(action_id="later", advances=["later"], requires=[])
        later["params"].update(path="later.txt", content="later")
        spec["strategies"].append(later)
        first = [c["check_id"] for c in spec["success_checks"]]
        spec["success_checks"].append(note_check("later", second.parent / "later.txt", "later"))
        if why == "a later rung":
            spec["closure"]["ladder"] = [first, ["later"]]
        else:
            from greg.missions import MissionEngine
            observe = MissionEngine._observe

            def undecided(self, m, now):
                out = observe(self, m, now)
                self.inconclusive |= {"later"} if m.mission_id == "m:rungs" else set()
                return out
            monkeypatch.setattr(MissionEngine, "_observe", undecided)
        body.apply(signed(key, body_id, "MISSION", spec, now=clock.now))
        ticks(body, clock, 16)
        facts = [t for t in ("mission.blocked", "mission.unblocked")
                 for e in body.journal.replay(t) if e.payload.get("mission_id") == "m:rungs"]
        assert facts == ["mission.blocked"]
        assert len([r for r in correction_asks(body, "CORRECTED_INPUT") if r["mission_id"] == "m:rungs"]) == 1
    finally:
        body.close()


def test_consumption_hold_reads_recorded_facts_only_and_an_approve_covers_one_step_and_cause():
    from tests.unit.test_greg_evidence_corrections import NOW, World, file_read
    w = World()
    w.mission("m:a", ("a", "fs.read", {"path": "/docs/a.txt"}, {"op": "contains", "field": "text", "value": "a"}))
    ra = w.read("m:a", "a", file_read("/docs/a.txt", "a v1"))
    w.achieve("m:a", ra)
    w.record("critique.recorded", {"target_event_id": w.journal.replay("mission.achieved")[0].event_id,
                                   "verdict": "reject"}, key=["crit"])
    w.tick(NOW)
    [c] = [e.payload for e in w.journal.replay("evidence.correction")]
    assert c["content"][1:] == ["path:/docs/a.txt", file_read("/docs/a.txt", "a v1")["sha256"]]
    def held(receipts, **kw):
        return corrections.consumption_hold(w.journal, receipts, **{"mission_id": "m:b", "step": "s", **kw})
    hold = held([ra])
    assert hold["cause_id"] == c["cause_id"] and hold["receipt"] == ra
    again = w.read("m:a", "a", file_read("/docs/a.txt", "a v1"))      # the same rejected content, read again
    assert held([again])["by"] == "the same content"
    moved = w.read("m:a", "a", file_read("/docs/a.txt", "a v2"))
    assert held([moved]) is None
    approved = {hold["scope_digest"]}
    assert held([ra], approved=approved) is None and held([again], approved=approved) is None
    assert held([ra], step="other", approved=approved) and held([ra], mission_id="m:c", approved=approved)
    assert held([ra], role="check", approved=approved)      # one id may name an action and a check
    assert "request_id" not in c   # no step consumes it: recorded quietly
    events = len(w.journal.replay())
    held([ra, again])
    assert len(w.journal.replay()) == events             # a read: nothing recorded


# -- settlement --------------------------------------------------------------------------------------------------

def test_a_founder_rejected_outcome_is_withheld_from_competence_and_its_reobservation_earns_nothing(tmp_path):
    from tests.unit.test_greg_failure_closure import blackbox, run
    body, key, body_id, clock = run(tmp_path, [blackbox("m:okay", 3, 1e6)], ticks=7)
    try:
        [outcome] = settlement.measured_outcomes(body.journal)
        assert outcome["correct"] is True
        settlement.reconcile(body.journal)
        [achieved] = body.journal.replay("mission.achieved")
        body.apply(signed(key, body_id, "CRITIQUE", {"target_event_id": achieved.event_id, "verdict": "reject",
                                                     "evidence_type": "founder_judgment",
                                                     "text": "that answer does not hold"}, now=clock.now))
        body.tick()                                      # propagate, then settle, in the body's own order
        [c] = [e.payload for e in body.journal.replay("evidence.correction")]
        assert c["class"] == "FOUNDER_REJECTED" and c["content"][1] is None      # a computation on its signed input
        assert settlement.measured_outcomes(body.journal) == []
        latest = body.journal.replay("cognition.settled")[-1].payload
        assert latest["invalidated"] is True and latest["contained_by"]["cause_id"] == c["cause_id"]
        assert "withheld" in latest["reason"]
        assert settlement.competence(body.journal) == {}
        settled = len(body.journal.replay("cognition.settled"))
        for _ in range(3):                               # the same signed computation, re-observed: still withheld
            body.tick()
            clock.advance(31)
        assert settlement.measured_outcomes(body.journal) == []
        assert len(body.journal.replay("cognition.settled")) == settled              # and settled once
    finally:
        body.close()


# -- the correction watch ----------------------------------------------------------------------------------------

def read_mission(mid, path, text):
    return mission(mid, checks=[note_check("c", path, text)], strategies=[], capabilities=["fs.read"],
                   targets=("fs:*",), ceiling="read_only")


def test_a_signed_correction_watch_rereads_delivered_claims_and_records_the_correction(tmp_path, capsys):
    from greg.missions import validate_mission
    docs = tmp_path / "docs"
    docs.mkdir()
    a, b = docs / "a.txt", docs / "b.txt"
    a.write_text("alpha v1")
    b.write_text("beta v1")
    (tmp_path / "body").mkdir()
    home, key, body_id, _ = make_body(tmp_path / "body", read_roots=[docs])
    drop(home, signed(key, body_id, "MISSION", read_mission("m:alpha", a, "alpha")))
    drop(home, signed(key, body_id, "MISSION", read_mission("m:beta", b, "beta")))
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        ticks(body, clock, 4, 31)
        draft = corrections.watch_spec(body.journal, clock.now, cadence_seconds=600)
        spec = draft["spec"]
        assert draft["signed"] is False and draft["authority_created"] is False
        assert {w["mission_id"] for w in draft["watched"]} == {"m:alpha", "m:beta"} and draft["skipped"] == []
        validate_mission(spec)
        assert spec["light_cone"]["max_consequence_class"] == "read_only" and spec["light_cone"]["budget_usd"] == 0
        assert spec["strategies"] == [] and spec["closure"] == {"kind": "infinite", "cadence_seconds": 600}
        assert "m:correction-watch" not in body.engine.book.missions     # drafted, not run
    from greg import cli
    capsys.readouterr()
    assert cli.main(["--home", str(home), "corrections", "watch", "--cadence", "600"]) in (0, None)
    printed = json.loads(capsys.readouterr().out)          # the CLI prints the same draft, read-only
    assert printed["spec"]["success_checks"] == spec["success_checks"] and printed["signed"] is False
    with Body(home, clock=clock) as body:
        body.boot()
        drop(home, signed(key, body_id, "MISSION", printed["spec"]))      # the founder signs it
        ticks(body, clock, 3, 31)
        assert not body.journal.replay("evidence.correction")      # the watch read the same bytes: nothing changed
        a.write_text("gamma")                                        # a delivered claim's source no longer says it
        ticks(body, clock, 3, 601)
        [c] = [e.payload for e in body.journal.replay("evidence.correction")]
        assert c["class"] == "SOURCE_CHANGED" and [x["mission_id"] for x in c["affected"]["claims"]] == ["m:alpha"]
        states = {x["mission_id"]: x["state"] for x in corrections.claims(body.journal, clock.now)}
        assert states["m:alpha"] == "NEEDS_REVIEW" and states["m:beta"] == "CURRENT"
        assert [r["request_id"] for r in correction_asks(body)] == [c["request_id"]]
        assert not body.journal.replay("evidence.requalified")     # the watch's re-reads keep failing on it
        a.write_text("alpha v3")       # the watch's re-read passes the same signed check again: the claim requalifies
        ticks(body, clock, 2, 601)
        [q] = [e.payload for e in body.journal.replay("evidence.requalified")]
        assert q["cause_id"] == c["cause_id"] and q["restores_permission"] is False
        assert {x["mission_id"]: x["state"] for x in corrections.claims(body.journal, clock.now)}["m:alpha"] \
            == "CURRENT"
        assert correction_asks(body) == []


def test_the_watch_draft_skips_what_it_cannot_watch_and_drafts_nothing_without_delivered_sources():
    from tests.unit.test_greg_evidence_corrections import NOW, World, file_read
    w = World()
    assert corrections.watch_spec(w.journal, NOW)["spec"] is None
    w.mission("m:a", ("a", "fs.read", {"path": "/docs/a.txt"}, {"op": "contains", "field": "text", "value": "a"}))
    w.mission("m:w", ("x", "fs.write", {"relative_path": "x"}, {"op": "exists", "field": "path"}))
    ra = w.read("m:a", "a", file_read("/docs/a.txt", "a v1"))
    rw = w.read("m:w", "x", {"path": "/ws/x", "sha256": "f" * 64}, capability="fs.write")
    w.achieve("m:a", ra)
    w.journal.record("mission.achieved", {"mission_id": "m:w", "evidence": [rw]}, key=["m:w", "achieved"])
    w.mission("m:correction-watch", ("y", "fs.read", {"path": "/docs/y.txt"}, {"op": "exists", "field": "path"}))
    ry = w.read("m:correction-watch", "y", file_read("/docs/y.txt", "y"))
    w.journal.record("mission.held", {"mission_id": "m:correction-watch", "evidence": [ry], "actions_done": 1},
                     key=["m:correction-watch", "held", 1])          # the watch's own hold is not a claim to watch
    draft = corrections.watch_spec(w.journal, NOW)
    assert "m:correction-watch" not in {x["mission_id"] for x in draft["watched"] + draft["skipped"]}
    assert [x["mission_id"] for x in draft["watched"]] == []        # the fixture's checks name no sensor target
    assert {x["why"] for x in draft["skipped"]} == {"its sensor names no target",
                                                     "its sensor is not a read-only capability"}
