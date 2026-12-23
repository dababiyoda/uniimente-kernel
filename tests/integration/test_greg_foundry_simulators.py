"""Foundry's fault emulator (#20) and strategy tribunal (#22) run on a signed mission and stay labelled simulation.

The behaviour #145's foundry fault-simulation tests covered, checked against this line's own bridge. The key is a
per-test key.
"""
from __future__ import annotations

import pytest

from greg.body import Body
from tests.greg_fixtures import Clock, drop, make_body, mission, signed

STEADY = {"platform_share": {}, "regulatory_exposure": 0, "runway_months": 24, "founder_hours_per_week": 0,
          "single_provider_share": 0, "outcome_differentiation": 1}


@pytest.mark.parametrize("system, op, args, field, value", [
    # a client that retries under a fresh key: harmless when nothing was charged, a second charge when only the reply
    # was lost
    (20, "replay", {"script": ["timeout", "ok"], "amount": 900}, "truth.charges", 1),
    (20, "replay", {"script": ["partial_write", "ok"], "amount": 900}, "truth.charges", 2),
    (22, "tribunal", {"strategies": {"steady": STEADY}, "runs": 64}, "table.steady.platform_loss.survival", 1),
])
def test_a_simulator_answers_a_signed_read_only_mission(tmp_path, system, op, args, field, value):
    home, key, body_id, _ = make_body(tmp_path)
    step = {"capability": "foundry.query", "target": f"foundry:{system}",
            "params": {"system": system, "op": op, "args": args}}
    drop(home, signed(key, body_id, "MISSION", mission(
        "m:sim", checks=[{"check_id": "simulated", "description": "the declared simulation gives this result",
                          "sensor": step, "predicate": {"op": "equals", "field": f"result.{field}", "value": value}}],
        strategies=[{"action_id": "run", **step, "advances": ["simulated"], "rationale": "bounded simulation"}],
        capabilities=["foundry.query"], targets=("foundry:*",), ceiling="read_only")))
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        for _ in range(4):
            body.tick()
            clock.advance(31)
        assert body.engine.book.missions["m:sim"].status == "ACHIEVED", [
            e.payload for e in body.journal.replay("mission.observed")]
        assert not body.journal.replay("cognition.realization")          # a simulation reports no world outcome
