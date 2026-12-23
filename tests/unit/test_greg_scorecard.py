"""The scorecard reads records only: what nothing supports is unmeasured, and a rehearsal never moves founder measures."""
from __future__ import annotations

import json

from greg import cli
from greg.body import Body, observe
from greg.scorecard import LESSONS, scorecard
from tests.greg_fixtures import Clock, drop, make_body, mission, note_check, signed, workspace, write_strategy


def _read(home):
    with observe(home, actor="spiffe://uniimente.internal/greg/test-reader") as journal:
        before = len(journal.replay())
        card = scorecard(journal, home)
        assert len(journal.replay()) == before
        return card


def test_a_new_body_reports_what_it_cannot_measure_instead_of_zero(tmp_path):
    home, *_ = make_body(tmp_path)
    card = _read(home)
    for name in ("developmental_closures_per_week", "founder_interventions_per_outcome", "founder_minutes_per_outcome",
                 "model_cost_usd_per_outcome", "stop_seconds_worst", "verified_collected_value"):
        assert card["measures"][name]["value"] is None and card["measures"][name]["unmeasured_because"], name
    assert card["measures"]["verified_founder_device_closures"]["value"] == 0
    assert card["lessons"]["experiences"] == 0


def test_a_rehearsed_outcome_counts_as_an_outcome_and_never_as_the_founders(tmp_path, capsys):
    home, key, body_id, _ = make_body(tmp_path)
    text = "done"
    drop(home, signed(key, body_id, "MISSION", mission(
        "m:note", checks=[note_check("n", workspace(home, "m:note") / "n.txt", text)],
        strategies=[write_strategy("w", "n.txt", text, ["n"])], capabilities=["fs.read", "fs.write"])))
    clock = Clock()
    with Body(home, clock=clock) as body:
        for _ in range(4):
            body.tick()
            clock.advance(1)
        done = next(e for e in body.journal.replay("mission.action") if e.payload["status"] == "DONE")
        # a critique with a test nobody has closed is a lesson not yet learned
        drop(home, signed(key, body_id, "CRITIQUE", {"target_event_id": done.event_id, "verdict": "reject",
                                                     "evidence_type": "founder_judgment", "text": "wrong words",
                                                     "regression": "the note says what was asked"}))
        body.tick()
        rejected = [e.payload for e in body.journal.replay("command.rejected")]
        assert not rejected, rejected
    card = _read(home)
    m = card["measures"]
    assert m["verified_outcomes"]["value"] == 1 and m["verified_founder_device_closures"]["value"] == 0
    assert m["attempts_done_twice"]["value"] == 0 and m["model_cost_usd_per_outcome"]["value"] == 0
    assert card["lessons"]["by_kind"]["unconverted"] == 1 and card["lessons"]["converted"] == 0
    with Body(home, clock=clock) as body:
        critique = body.journal.replay("critique.recorded")[-1].payload
        body.journal.record("critique.regression_closed", {"regression_id": critique["regression"]["regression_id"]},
                            key=["closed"])
    assert _read(home)["lessons"]["by_kind"]["regression_test"] == 1
    assert set(card["lessons"]["by_kind"]) == set(LESSONS)
    assert cli.main(["--home", str(home), "scorecard"]) == 0
    assert json.loads(capsys.readouterr().out)["measures"]["verified_outcomes"]["value"] == 1
