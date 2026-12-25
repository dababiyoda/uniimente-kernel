"""Regressions for the Founder Grading Desk and the stage ladder, plus pins that a stage stays a label.

What they rule out: a founder reject that has no effect, a stage the evidence refutes, and a founder who cannot take
a stage away. The two tests under "a stage is a label" pin what already held."""
from __future__ import annotations

import html
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import pytest

from autonomy import levels as a_levels
from foundry.systems import seed
from greg import autonomy, grading
from greg.body import Body
from greg.console import Console, _submit_graduate_form, render_grading_desk
from greg.founder import sign_command
from greg.recovery import restore_body
from tests.greg_fixtures import Clock, drop, make_body, mission, note_check, signed, workspace, write_strategy

BASE = {"capability": "fs.write", "action_class": "internal_write", "target_pattern": "workspace:*",
        "budget_band": "$0"}
KEY = autonomy.tuple_key(BASE)
A8 = {"target_stage": "MANAGE_BY_EXCEPTION", "target_a_level": 8}
EDITS = 'approve_with_edits: {"reason": "rework", "edits": "shorter"}'


def graduation(**overrides) -> dict:
    return {"subject": "organ:daleobanks", "authorized_by": "Founder Human Reviewer", "tuple": dict(BASE),
            "target_stage": "BOUNDED_AUTONOMY", "target_a_level": 6, "held_out_quality_score": 0.95,
            "quality_floor": 0.85, "zero_gate_violations": True,
            "criteria": {c: True for c in a_levels.PROMOTION_CRITERIA},
            "independent_verifier": "External Audit Team", "missing_outcome_records": 0,
            "founder_intervention_trend": "declining", "duration": "30 days", **overrides}


class World:
    """One body, its founder key and its clock; every founder act is a signed command."""

    def __init__(self, tmp_path):
        self.home, self.key, self.body_id, _ = make_body(tmp_path)
        self.clock = Clock()

    def sign(self, kind, body):
        self.clock.advance(1)
        return sign_command(self.key, kind, body, body_id=self.body_id, now=self.clock())

    def graduate(self, body, **overrides):
        return body.apply(self.sign("AUTONOMY_GRADUATE", graduation(**overrides)))

    def item(self, body, n, **overrides) -> str:
        """Queue one item; returns its event id."""
        self.clock.advance(1)
        fields = {"organ": "DALEOBANKS", "tuple_": BASE, "summary": f"item {n}", "artifact_sha256": f"sha256:{n}",
                  "producer_actor": "organ:daleobanks", "held_out": True, "now": self.clock(), **overrides}
        item = grading.submit_item(body.journal, **fields)
        return next(e.event_id for e in body.journal.replay("grading.item") if e.payload["item_id"] == item["item_id"])

    def critique(self, event_id, verdict, text="because"):
        return self.sign("CRITIQUE", {"target_event_id": event_id, "verdict": verdict,
                                      "evidence_type": "founder_judgment", "text": text})

    def grade(self, body, event_id, verdict, text="because"):
        return body.apply(self.critique(event_id, verdict, text))

    def standing_approval(self, body, mid="m:std"):
        """A mission whose fs.write approval stands; returns a function telling whether it still does."""
        ws = workspace(self.home, mid)
        body.apply(signed(self.key, self.body_id, "MISSION", mission(
            mid, checks=[note_check("c", ws / "c.txt", "ok")], strategies=[write_strategy("w1", "c.txt", "ok", ["c"])],
            capabilities=["fs.read"], closure={"kind": "infinite", "cadence_seconds": 60}), now=self.clock()))
        for _ in range(3):
            body.tick()
            self.clock.advance(1)
        self.approve(body)

    def approve(self, body):
        [ask] = [r for r in body.engine.book.open_requests() if r["kind"] == "APPROVAL"]
        body.apply(self.sign("DECISION", {"request_id": ask["request_id"], "answer": "approve", "reason": "ok"}))


def stands(body, mid="m:std") -> bool:
    body.engine.book.rebuild()
    return bool(body.engine.book.missions[mid].approved_scopes)


def stage(body, key=KEY):
    entry = autonomy.effective_graduations(body.journal).get(key)
    return entry and entry["stage"]


# -- a founder reject survives a crash at every durable step ---------------------------------------------------

STEPS = ("critique.recorded", "grading.graded", "grading.drift_detected", "autonomy.regressed", "decision.withdrawn")
_CRASH = """
import os, sys
from datetime import datetime
from pathlib import Path
from greg.body import Body
from greg.journal import Journal
from tests.greg_fixtures import Clock
real = Journal.record
def record(self, kind, *args, **kw):
    event = real(self, kind, *args, **kw)
    if kind == sys.argv[3]:
        os._exit(9)
    return event
Journal.record = record
with Body(Path(sys.argv[1]), clock=Clock(datetime.fromisoformat(sys.argv[2]))) as body:
    body.ingest_inbox()
"""


def _killed_mid_reject(tmp_path, step) -> World:
    world = World(tmp_path)
    with Body(world.home, clock=world.clock) as body:
        world.standing_approval(body)
        world.graduate(body)
        event_id = world.item(body, 1)
        assert stage(body) == "BOUNDED_AUTONOMY" and stands(body)
    drop(world.home, world.critique(event_id, "reject", "harmful output"))
    root = Path(__file__).resolve().parents[2]
    done = subprocess.run([sys.executable, "-c", _CRASH, str(world.home), world.clock().isoformat(), step],
                          cwd=root, env={**os.environ, "PYTHONPATH": str(root)}, timeout=120)
    assert done.returncode == 9, "the process was not killed at the step"
    return world


@pytest.mark.parametrize("step", STEPS)
def test_a_reject_killed_at_any_step_is_finished_when_its_file_is_read_again(tmp_path, step):
    world = _killed_mid_reject(tmp_path, step)
    world.clock.advance(5)
    with Body(world.home, clock=world.clock) as body:
        expected = ["ALREADY_APPLIED"] if step == "decision.withdrawn" else ["APPLIED"]
        assert [r["status"] for r in body.ingest_inbox()] == expected
        assert stage(body) == "SHADOW" and not stands(body)
        assert len(body.journal.replay("grading.graded")) == 1


@pytest.mark.parametrize("step", STEPS)
def test_a_reject_killed_at_any_step_is_finished_after_its_envelope_expired_and_while_paused(tmp_path, step):
    world = _killed_mid_reject(tmp_path, step)
    world.clock.advance(30 * 86400)                 # past the longest signed validity: the file itself is refused now
    with Body(world.home, clock=world.clock) as body:
        body.apply(world.sign("BODY_PAUSE", {}))
        assert body.tick()["paused"]
        assert stage(body) == "SHADOW" and not stands(body)
        assert [e.payload["actor"] for e in body.journal.replay("grading.graded")] == ["founder"]


def test_an_approval_given_after_the_demotion_stands(tmp_path):
    world = World(tmp_path)
    with Body(world.home, clock=world.clock) as body:
        world.standing_approval(body)
        world.graduate(body)
        world.grade(body, world.item(body, 1), "reject")
        assert not stands(body)
        for _ in range(3):
            world.clock.advance(61)
            body.tick()
        world.approve(body)                         # GREG asked again; the founder approved again, knowing the reject
        assert stands(body)
        demotion = body.journal.replay("autonomy.regressed")[-1].payload
        autonomy.demote_tuple(body.journal, BASE, reason=demotion["why"], evidence=demotion["evidence"],
                              now=world.clock(), book=body.engine.book, key=["demote", list(KEY),
                              demotion["evidence"]["trigger_event_id"],
                              autonomy.sha256_json("; ".join(demotion["evidence"]["reasons"]))])
        assert stands(body), "re-recording the old demotion withdrew the new approval"


# -- a name on the item never refuses the founder --------------------------------------------------------------

@pytest.mark.parametrize("names", [
    {"producer_actor": "organ:founder-outreach"},
    {"critic_actor": "Founder Style Critic", "critic_verdict": "approve", "critic_score": 0.99},
])
def test_a_producer_or_critic_named_founder_can_be_rejected_by_the_founder(tmp_path, names):
    world = World(tmp_path)
    with Body(world.home, clock=world.clock) as body:
        world.graduate(body)
        world.grade(body, world.item(body, 1, **names), "reject", "fabricated claim")
        assert stage(body) == "SHADOW"


def test_a_signed_reject_needs_no_reason(tmp_path):
    world = World(tmp_path)
    with Body(world.home, clock=world.clock) as body:
        world.graduate(body)
        world.grade(body, world.item(body, 1), "reject", "")
        assert stage(body) == "SHADOW"


# -- drift is checked on every signed grade --------------------------------------------------------------------

CRITIC = {"critic_actor": "Quality Critic", "critic_score": 0.9, "critic_verdict": "approve"}


@pytest.mark.parametrize("verdict, text, critic", [
    ("note", EDITS, {}),                                                      # rolling quality 0.70, floor 0.85
    ("accept", "ok", {**CRITIC, "critic_score": 0.1, "critic_verdict": "reject"}),    # the critic is always wrong
])
def test_quality_and_critic_drift_demote_in_a_running_body(tmp_path, verdict, text, critic):
    world = World(tmp_path)
    with Body(world.home, clock=world.clock) as body:
        world.graduate(body, **A8)
        for n in range(5):
            event_id = world.item(body, n, **critic)
            drop(world.home, world.critique(event_id, verdict, text))
            assert [r["status"] for r in body.tick()["commands"]] == ["APPLIED"]
        assert stage(body) == "SHADOW"


def test_an_old_critic_disagreement_does_not_demote_a_remediated_tuple_again(tmp_path):
    world = World(tmp_path)
    with Body(world.home, clock=world.clock) as body:
        world.graduate(body)
        for n in range(4):
            world.grade(body, world.item(body, n, **CRITIC), "accept")
        world.grade(body, world.item(body, "bad", **CRITIC), "reject")        # a false approval: demoted for it once
        assert len(body.journal.replay("grading.drift_detected")) == 1
        for n in range(5, 10):
            world.grade(body, world.item(body, n, **CRITIC), "accept")
        body.tick()
        assert len(body.journal.replay("grading.drift_detected")) == 1
        world.graduate(body)
        world.grade(body, world.item(body, 10, **CRITIC), "accept")
        assert stage(body) == "BOUNDED_AUTONOMY"


def test_a_critic_score_after_the_founder_verdict_is_refused_and_never_counted(tmp_path):
    world = World(tmp_path)
    with Body(world.home, clock=world.clock) as body:
        for n in range(5):
            world.grade(body, world.item(body, n, **CRITIC), "reject" if n < 3 else "accept")
        before = grading.critic_agreement(body.journal)
        assert before["false_approves"] == 3
        item = body.journal.replay("grading.item")[0].payload
        with pytest.raises(ValueError, match="already graded"):
            grading.record_critic_score(body.journal, item["item_id"], critic_verdict="reject", critic_score=0.0,
                                        critic_actor="Quality Critic", now=world.clock())
        body.journal.record("grading.critic_scored", {         # one written past the check changes nothing either
            "item_id": item["item_id"], "critic_verdict": "reject", "critic_score": 0.0,
            "critic_actor": "Quality Critic"}, key="late")
        assert grading.critic_agreement(body.journal) == before


# -- the class and target are the engine's, not the submitter's -------------------------------------------------

@pytest.mark.parametrize("spelling", [
    {"target_pattern": "workspace:notes/c.txt"}, {"target_pattern": "wrkspace:*"}, {"action_class": "INTERNAL_WRITE"},
    {"action_class": "observation"},
])
def test_a_misspelled_item_tuple_does_not_shield_the_real_one_from_a_reject(tmp_path, spelling):
    world = World(tmp_path)
    with Body(world.home, clock=world.clock) as body:
        world.graduate(body, **A8)
        world.grade(body, world.item(body, 1, tuple_={**BASE, **spelling}), "reject")
        assert stage(body) == "SHADOW"
        assert set(autonomy.effective_graduations(body.journal)) == {KEY}


def test_an_item_that_names_its_action_takes_the_whole_tuple_from_the_signed_strategy(tmp_path):
    world = World(tmp_path)
    with Body(world.home, clock=world.clock) as body:
        world.standing_approval(body)
        event_id = world.item(body, 1, tuple_={**BASE, "budget_band": "up to $100"}, mission_id="m:std", action_id="w1")
        [item] = [e.payload for e in body.journal.replay("grading.item") if e.event_id == event_id]
        assert item["tuple"] == BASE
        with pytest.raises(ValueError, match="no registered mission"):
            world.item(body, 2, mission_id="m:std", action_id="nope")


@pytest.mark.parametrize("wrong", [{"capability": "no.such.capability"}, {"action_class": "observation"},
                                   {"target_pattern": "workspace:notes/c.txt"}])
def test_an_unknown_or_mismatched_tuple_is_neither_queued_nor_graduated(tmp_path, wrong):
    world = World(tmp_path)
    with Body(world.home, clock=world.clock) as body:
        with pytest.raises(ValueError, match="not known|does not match"):
            world.graduate(body, tuple={**BASE, **wrong})
        if "capability" in wrong:
            with pytest.raises(ValueError, match="not known"):
                world.item(body, 1, tuple_={**BASE, **wrong})


def test_submitting_the_same_item_again_later_returns_the_first_record(tmp_path):
    world = World(tmp_path)
    with Body(world.home, clock=world.clock) as body:
        assert world.item(body, 1) == world.item(body, 1)
        assert len(body.journal.replay("grading.item")) == 1


# -- each organ stands on its own work, counted item by item -----------------------------------------------------

def _organs(body) -> dict:
    return {g["subject"]: (g["stage"], g["status"]) for g in autonomy.graduation_report(body.journal)["effective"]}


def test_a_graduation_raises_only_the_organ_it_names(tmp_path):
    world = World(tmp_path)
    with Body(world.home, clock=world.clock) as body:
        world.graduate(body, target_stage="SUPERVISED_CANARY", target_a_level=5)
        world.graduate(body, subject="organ:wmi", **A8)
        assert _organs(body) == {"organ:daleobanks": ("SUPERVISED_CANARY", "graduated"),
                                 "organ:wmi": ("MANAGE_BY_EXCEPTION", "graduated")}
        assert stage(body) == "SUPERVISED_CANARY"       # the view per tuple shows the lowest


def test_another_organs_clean_work_does_not_clear_an_organs_drift(tmp_path):
    world = World(tmp_path)
    with Body(world.home, clock=world.clock) as body:
        world.graduate(body)
        world.grade(body, world.item(body, "bad"), "reject")
        for n in range(5):
            world.grade(body, world.item(body, n, organ="WMI", producer_actor="organ:wmi"), "accept")
        with pytest.raises(ValueError, match="active grading drift"):
            world.graduate(body)
        for n in range(5, 10):
            world.grade(body, world.item(body, n), "accept")
        world.graduate(body)
        assert stage(body) == "BOUNDED_AUTONOMY"


def test_one_organs_good_grades_do_not_hide_anothers_quality_drift(tmp_path):
    world = World(tmp_path)
    with Body(world.home, clock=world.clock) as body:
        world.graduate(body)
        for n in range(6):
            world.grade(body, world.item(body, n, organ="WMI", producer_actor="organ:wmi"), "accept")
        world.grade(body, world.item(body, 7), "note", EDITS)
        assert stage(body) == "SHADOW"


@pytest.mark.parametrize("again", ["the rejected item", "one new item", "one artifact under five ids"])
def test_drift_is_remedied_by_distinct_new_items_only(tmp_path, again):
    world = World(tmp_path)
    with Body(world.home, clock=world.clock) as body:
        world.graduate(body, **A8)
        rejected = world.item(body, "bad")
        world.grade(body, rejected, "reject")
        one = world.item(body, "one")
        for n in range(5):
            event_id = {"the rejected item": rejected, "one new item": one}.get(again) or world.item(
                body, f"copy {n}", artifact_sha256="sha256:same")
            if (again == "the rejected item") or (again == "one new item" and n > 0):
                with pytest.raises(ValueError, match="already been graded"):
                    world.grade(body, event_id, "accept", f"ok {n}")
            else:
                world.grade(body, event_id, "accept", f"ok {n}")
        with pytest.raises(ValueError, match="active grading drift"):
            world.graduate(body, **A8)
        assert stage(body) == "SHADOW"


def test_a_demotion_never_raises_a_stage(tmp_path):
    world = World(tmp_path)
    with Body(world.home, clock=world.clock) as body:
        with pytest.raises(ValueError, match="ungraduated"):
            autonomy.demote_tuple(body.journal, BASE, reason="odd", evidence={}, now=world.clock(),
                                  target_stage="RECOMMENDER")
        body.journal.record("autonomy.regressed", {
            "tuple": dict(BASE), "target_stage": "RECOMMENDER", "target_a_level": 1,
            "evidence": {}, "why": "raw forged", "at": world.clock().isoformat().replace("+00:00", "Z"),
        }, key="forged-reg")
        assert stage(body) == "SHADOW"


def test_a_wrong_budget_band_does_not_shield_the_real_tuple_from_a_reject(tmp_path):
    world = World(tmp_path)
    with Body(world.home, clock=world.clock) as body:
        world.graduate(body)
        world.grade(body, world.item(body, 1, tuple_={**BASE, "budget_band": "up to $10"}), "reject")
        assert stage(body) == "SHADOW"


@pytest.mark.parametrize("named", [{}, {"action_id": "w1"}, {"mission_id": "m:std"}])
@pytest.mark.parametrize("band", ["up to $1", "over $100"])
@pytest.mark.parametrize("graduated", [False, True])
def test_a_wrong_budget_band_does_not_shield_a_standing_approval_from_a_reject(tmp_path, named, band, graduated):
    world = World(tmp_path)
    with Body(world.home, clock=world.clock) as body:
        world.standing_approval(body)
        if graduated:
            world.graduate(body)
        assert stands(body)
        world.grade(body, world.item(body, 1, tuple_={**BASE, "budget_band": band}, **named), "reject")
        assert not stands(body)
        assert stage(body) == "SHADOW"


@pytest.mark.parametrize("other", [{"tuple_": {**BASE, "capability": "fs.read", "action_class": "observation"}},
                                   {"tuple_": {**BASE, "budget_band": "up to $1"}, "verdict": "accept"}])
def test_an_approval_outlives_a_reject_of_other_work_and_an_accept(tmp_path, other):
    world = World(tmp_path)
    with Body(world.home, clock=world.clock) as body:
        world.standing_approval(body)
        world.grade(body, world.item(body, 1, tuple_=other["tuple_"]), other.get("verdict", "reject"))
        assert stands(body)


# -- the founder can always take a stage away --------------------------------------------------------------------

TAKE_AWAY = {"tuple": dict(BASE), "target_stage": "SHADOW"}


def _failing_run(world, body, mid="m:bad"):
    """A run inside the signed cone (no standing approval) that the engine itself judges ineffective."""
    ws = workspace(world.home, mid)
    body.apply(signed(world.key, world.body_id, "MISSION", mission(
        mid, checks=[note_check("c", ws / "c.txt", "ok")], strategies=[write_strategy("w", "c.txt", "WRONG", ["c"])],
        capabilities=["fs.read", "fs.write"]), now=world.clock()))
    for _ in range(6):
        body.tick()
        world.clock.advance(30)
    assert autonomy.failures(body.journal)


@pytest.mark.parametrize("payload", [
    TAKE_AWAY,
    graduation(target_stage="SHADOW", target_a_level=0),
    graduation(target_stage="SHADOW", target_a_level=0, criteria={c: False for c in a_levels.PROMOTION_CRITERIA},
               held_out_quality_score=0.1, zero_gate_violations=False, founder_intervention_trend="rising"),
])
def test_the_founder_takes_a_stage_away_whatever_the_evidence_says(tmp_path, payload):
    world = World(tmp_path)
    with Body(world.home, clock=world.clock) as body:
        world.standing_approval(body)
        world.graduate(body, **A8)
        body.journal.record("grading.drift_detected", {"tuple": {**BASE, "budget_band": "up to $1"}}, key="other")
        body.apply(world.sign("BODY_PAUSE", {}))
        drop(world.home, world.sign("AUTONOMY_GRADUATE", payload))
        assert [r["status"] for r in body.tick()["commands"]] == ["APPLIED"]
        assert stage(body) == "SHADOW" and not stands(body)


def test_the_founder_takes_a_stage_away_while_its_runs_are_failing(tmp_path):
    world = World(tmp_path)
    with Body(world.home, clock=world.clock) as body:
        world.graduate(body, **A8)
        _failing_run(world, body)
        body.apply(world.sign("AUTONOMY_GRADUATE", TAKE_AWAY))
        assert stage(body) == "SHADOW"


def test_a_lower_stage_needs_no_proof_but_a_higher_one_still_does(tmp_path):
    world = World(tmp_path)
    lower = {"subject": "organ:daleobanks", "tuple": dict(BASE), "target_stage": "RECOMMENDER"}
    with Body(world.home, clock=world.clock) as body:
        with pytest.raises(ValueError, match="keys mismatch"):
            body.apply(world.sign("AUTONOMY_GRADUATE", lower))              # nothing held yet: this would raise it
        world.graduate(body, **A8)
        envelope = world.sign("AUTONOMY_GRADUATE", lower)
        body.apply(envelope)
        assert stage(body) == "RECOMMENDER"
        # the same command after a crash before its acceptance was recorded: finished, not refused
        assert autonomy.apply_graduation(body.journal, lower, autonomy.sha256_json(envelope), envelope=envelope,
                                         now=world.clock(), book=body.engine.book)["target_stage"] == "RECOMMENDER"
        with pytest.raises(ValueError, match="keys mismatch"):
            body.apply(world.sign("AUTONOMY_GRADUATE", {**lower, "target_stage": "BOUNDED_AUTONOMY"}))
        with pytest.raises(ValueError, match="keys mismatch"):              # another organ's stage does not make a
            body.apply(world.sign("AUTONOMY_GRADUATE", {**lower, "subject": "organ:wmi"}))     # grant a narrowing
        assert stage(body) == "RECOMMENDER"


@pytest.mark.parametrize("held, signed_for, ends_after", [("365 days", "1 day", 1), ("2 days", "365 days", 2)])
def test_a_lowered_stage_ends_with_the_shorter_signed_duration(tmp_path, held, signed_for, ends_after):
    world = World(tmp_path)
    with Body(world.home, clock=world.clock) as body:
        world.graduate(body, **A8, duration=held)
        world.graduate(body, target_stage="SUPERVISED_CANARY", target_a_level=5, duration=signed_for)
        assert stage(body) == "SUPERVISED_CANARY"
        world.clock.advance(ends_after * 86400 - 3600)
        autonomy.lower_unearned(body.journal, world.clock(), body.engine.book)
        assert stage(body) == "SUPERVISED_CANARY"
        world.clock.advance(7200)
        autonomy.lower_unearned(body.journal, world.clock(), body.engine.book)
        assert stage(body) == "SHADOW"


def test_taking_one_organs_stage_away_leaves_the_others(tmp_path):
    world = World(tmp_path)
    with Body(world.home, clock=world.clock) as body:
        world.graduate(body)
        world.graduate(body, subject="organ:wmi")
        body.apply(world.sign("AUTONOMY_GRADUATE", {**TAKE_AWAY, "subject": "organ:wmi"}))
        assert {s: v[0] for s, v in _organs(body).items()} == {"organ:daleobanks": "BOUNDED_AUTONOMY",
                                                               "organ:wmi": "SHADOW"}
        body.apply(world.sign("AUTONOMY_GRADUATE", TAKE_AWAY))                 # no organ named: all of them
        assert {v[0] for v in _organs(body).values()} == {"SHADOW"}


def test_a_stage_can_be_taken_away_after_its_capability_is_gone(tmp_path, monkeypatch):
    world = World(tmp_path)
    with Body(world.home, clock=world.clock) as body:
        world.graduate(body)
        monkeypatch.delitem(autonomy.BUILTINS, "fs.write")
        body.apply(world.sign("AUTONOMY_GRADUATE", TAKE_AWAY))
        assert stage(body) == "SHADOW"


# -- the console ---------------------------------------------------------------------------------------------------

def test_the_desk_has_a_button_that_takes_a_stage_away(tmp_path):
    world = World(tmp_path)
    with Body(world.home, clock=world.clock) as body:
        world.graduate(body, criteria={c: True for c in a_levels.PROMOTION_CRITERIA})
    console = Console(world.home, key=world.key)
    page = render_grading_desk(console).decode()
    assert "organ:daleobanks" in page
    [payload] = [html.unescape(p) for p in re.findall(r"name='payload_json' value='([^']*)'", page)]
    _submit_graduate_form(console, {"payload_json": payload})
    with Body(world.home) as body:                      # the console signs with the real clock
        assert [r["status"] for r in body.ingest_inbox()] == ["APPLIED"]
        assert stage(body) == "SHADOW"


def test_a_chosen_stage_that_differs_from_the_payload_is_not_signed(tmp_path):
    world = World(tmp_path)
    console = Console(world.home, key=world.key)
    with pytest.raises(ValueError, match="was chosen"):
        _submit_graduate_form(console, {"target_stage": "SHADOW", "payload_json": json.dumps(graduation(**A8))})
    assert "<select" not in render_grading_desk(console).decode()       # no control that the pasted payload overrides


# -- a stage the evidence, the clock or a restore no longer supports ------------------------------------------------

def test_a_failed_run_of_the_tuple_itself_demotes_it(tmp_path):
    world = World(tmp_path)
    with Body(world.home, clock=world.clock) as body:
        world.graduate(body, **A8)
        _failing_run(world, body)
        body.tick()
        assert stage(body) == "SHADOW"
        demoted = [e for e in body.journal.replay("autonomy.regressed") if e.payload.get("target_stage")]
        assert len(demoted) == 1 and demoted[0].payload["evidence"]["kind"] == "ineffective"


def test_a_stage_ends_with_its_signed_duration_and_leaves_the_approvals_alone(tmp_path):
    world = World(tmp_path)
    with Body(world.home, clock=world.clock) as body:
        world.standing_approval(body)
        world.graduate(body, duration="1 day")
        world.clock.advance(23 * 3600)
        body.tick()
        assert stage(body) == "BOUNDED_AUTONOMY"
        world.clock.advance(2 * 3600)
        body.tick()
        assert stage(body) == "SHADOW" and stands(body)
        with pytest.raises(ValueError, match="so that it can end"):
            world.graduate(body, duration="until further notice")


def test_no_stage_outlives_a_restore_from_backup(tmp_path):
    world = World(tmp_path)
    with Body(world.home, clock=world.clock) as body:
        world.graduate(body, **A8)
    made = seed.make_seed(world.home, tmp_path / "store")
    world.clock.advance(60)
    new = tmp_path / "new" / "body"
    new.parent.mkdir()
    restore_body(tmp_path / "store", made["seed"], new, clock=world.clock)
    with Body(new, clock=world.clock) as body:
        assert stage(body) == "SHADOW"
        world.graduate(body)                        # signed after the restore: it counts again
        assert stage(body) == "BOUNDED_AUTONOMY"


@pytest.mark.parametrize("verifier", ["Alfonso Lopez", "ALFONSO  LOPEZ", "Alfonso Lopez Jr"])
def test_the_authorizer_is_not_the_independent_verifier(verifier):
    with pytest.raises(ValueError, match="independent_verifier may not be the person"):
        autonomy.validate_graduation(graduation(authorized_by="Alfonso Lopez", independent_verifier=verifier))


def test_a_stage_with_nothing_behind_it_in_the_journal_says_so(tmp_path):
    world = World(tmp_path)
    with Body(world.home, clock=world.clock) as body:
        world.graduate(body, **A8)
        [entry] = autonomy.graduation_report(body.journal)["effective"]
        assert entry["journal_evidence"] == {"held_out_items": 0, "verified_runs": 0}
    assert "attested only" in render_grading_desk(Console(world.home, key=world.key)).decode()


# -- a stage is a label --------------------------------------------------------------------------------------------

def test_no_code_but_the_ladder_its_desk_and_its_console_page_reads_a_stage():
    """Connecting a stage to what may run is a founder decision: a new reader of it has to come past this test."""
    root = Path(__file__).resolve().parents[2]
    readers = {str(p.relative_to(root)) for p in root.rglob("*.py")
               if p.relative_to(root).parts[0] != "tests" and re.search(r"\b(effective_graduations|organ_stages|graduation_report)\b|autonomy\.graduated",
                            p.read_text(encoding="utf-8"))}
    assert readers == {"greg/autonomy.py", "greg/grading.py"}
    assert "label with no effect on what the Gate allows" in autonomy.__doc__


@pytest.mark.parametrize("staged", [False, True])
def test_the_highest_stage_asks_for_the_same_approval_as_none(tmp_path, staged):
    world = World(tmp_path)
    ws = workspace(world.home, "m:gate")
    with Body(world.home, clock=world.clock) as body:
        if staged:
            world.graduate(body, **A8)
        body.apply(signed(world.key, world.body_id, "MISSION", mission(
            "m:gate", checks=[note_check("c", ws / "c.txt", "ok")],
            strategies=[write_strategy("w", "c.txt", "ok", ["c"])], capabilities=["fs.read"]), now=world.clock()))
        for _ in range(4):
            body.tick()
            world.clock.advance(1)
        assert [r["kind"] for r in body.engine.book.requests.values()] == ["APPROVAL"]
        assert body.journal.replay("mission.action") == [] and not (ws / "c.txt").exists()
