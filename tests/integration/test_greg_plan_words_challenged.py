"""Founder directive of 2026-11-22, Mind item 3: "GREG should turn a plain-English goal into a plan, notice what it
overlooked, recruit the right model or solver, challenge its best answer, and create or acquire a missing tool when
existing ones fail."

Before this change a plan in words closed on its duality certificate alone: the certificate proves the plan optimal
for the numbers given, but nothing asked which of those numbers the decision hinges on, or what the plan's stakes
require that it does not report. With ``challenge=True`` the same words mission also runs the plan through the
cognition compile: each number moved one at a time, and the plan audited against its stakes. A real Body; a per-test
founder key.
"""
from __future__ import annotations

import pytest

pytest.importorskip("scipy")

from greg.body import Body
from greg.templates import plan_in_words
from tests.greg_fixtures import Clock, drop, make_body, signed
from tests.integration.test_greg_plan_words_reads_inputs import _inputs

WORDS = ("Maximize 3 day + 2 night. day + night <= agents. day at most site. day between 0 and 100. "
         "night between 0 and 100.")


def _run(tmp_path, spec, attach=("cognition.basal_kalman", "cognition.queue_erlang", "cognition.collective"),
         ticks=16):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        for cid in attach:
            drop(home, signed(key, body_id, "CAPABILITY_ATTACH", {"capability_id": cid}), name=f"a-{cid}.json")
        drop(home, signed(key, body_id, "MISSION", spec), name="b-words.json")
        for _ in range(ticks):
            body.tick()
            clock.advance(31)
        m = body.engine.book.missions[spec["mission_id"]]
        seen = {}
        for e in body.journal.replay("mission.observed"):
            p = e.payload
            if p.get("mission_id") == m.mission_id and p.get("receipt"):
                seen[p["check_id"]] = body.journal.ledger.find(p["receipt"]).payload["result"]["output"]
        return m, seen


def _objective(receipt):
    result = receipt["result"]                  # the acquired LP engine says objective; CP-SAT, objective_value
    return result.get("objective", result.get("objective_value"))


def test_a_words_plan_is_certified_challenged_and_audited_on_one_mission(tmp_path):
    spec = plan_in_words(text=WORDS, inputs=_inputs(("open", "open", "open", "closed")), auto_attach=True,
                         challenge=True)
    m, seen = _run(tmp_path, spec)
    assert m.status == "ACHIEVED", (m.status, m.blocker)
    plan, challenged = seen["certified-plan"], seen["challenged"]
    assert plan["certified"] is True
    # the challenge reads the same bound plan and reaches the same optimum
    assert _objective(challenged) == pytest.approx(plan["objective"])
    assert challenged["sensitivity"]["decision_hinges_on"], challenged["sensitivity"]
    assert any(d.startswith("challenge:") for d in challenged["dissent"]), challenged["dissent"]
    assert any(o.startswith("tail bound") for o in challenged["overlooked"]), challenged["overlooked"]


def test_a_plan_without_numbers_from_the_world_is_still_challenged(tmp_path):
    spec = plan_in_words(text="Maximize 40 chairs + 30 tables. 2 chairs + 3 tables <= 120. "
                              "4 chairs + 2 tables at most 160. chairs between 0 and 100. tables between 0 and 100.",
                         auto_attach=True, challenge=True)
    m, seen = _run(tmp_path, spec, attach=())
    assert m.status == "ACHIEVED", (m.status, m.blocker)
    assert seen["certified-plan"]["objective"] == pytest.approx(1800)
    assert _objective(seen["challenged"]) == pytest.approx(1800)
    assert seen["challenged"]["sensitivity"]["decision_hinges_on"], seen["challenged"]["sensitivity"]
    assert any(d.startswith("challenge:") for d in seen["challenged"]["dissent"])


def test_a_challenge_needs_each_quantitys_range_and_known_stakes():
    with pytest.raises(ValueError, match="states each quantity's range"):
        plan_in_words(text="Maximize 3 day. day <= 4.", challenge=True)
    with pytest.raises(ValueError, match="stakes"):
        plan_in_words(text="Maximize 3 day. day <= 4. day between 0 and 9.", challenge=True, stakes="huge")
    with pytest.raises(ValueError, match="does not re-run a internal_write plan"):
        plan_in_words(text="Maximize 3 day. day <= 4. day between 0 and 9.", challenge=True, stakes="internal_write")


def test_without_challenge_the_mission_is_unchanged():
    plain = plan_in_words(text="Maximize 3 day. day <= 4.")
    assert [c["check_id"] for c in plain["success_checks"]] == ["certified-plan"]
    assert plain["mission_id"] == plan_in_words(text="Maximize 3 day. day <= 4.", stakes="irreversible")["mission_id"]
    challenged = plan_in_words(text="Maximize 3 day. day <= 4. day between 0 and 9.", challenge=True)
    assert challenged["mission_id"] != plan_in_words(text="Maximize 3 day. day <= 4. day between 0 and 9.")["mission_id"]


def test_a_challenge_that_re_ran_nothing_does_not_close_the_mission(tmp_path, monkeypatch):
    """At a1d12e53 the check asked only that a hinge list exist, and an empty one does: a challenge whose re-runs all
    ran out of time closed the mission as challenged. The compile runs in this process, so its run limit is set here."""
    from greg.cognition import compiler
    monkeypatch.setattr(compiler, "SENSITIVITY_RUNS", 0)
    spec = plan_in_words(text="Maximize 3 day. day <= 4. day between 0 and 9.", auto_attach=True, challenge=True)
    m, seen = _run(tmp_path, spec, attach=(), ticks=8)
    assert seen["certified-plan"]["certified"] is True
    assert seen["challenged"]["sensitivity"]["answered"] == 0
    assert m.status != "ACHIEVED"


def test_the_receipt_counts_what_was_tried_and_names_what_was_not(tmp_path):
    spec = plan_in_words(text="Maximize 40 chairs + 30 tables. 2 chairs + 3 tables <= 120. "
                              "4 chairs + 2 tables at most 160. chairs between 0 and 100. tables between 0 and 100.",
                         auto_attach=True, challenge=True)
    m, seen = _run(tmp_path, spec, attach=())
    sens = seen["challenged"]["sensitivity"]
    assert m.status == "ACHIEVED"
    assert 1 <= sens["answered"] <= len(sens["inputs"])
    assert len(sens["inputs"]) + len(sens["not_run"]) == sens["numeric_inputs"] == 12
