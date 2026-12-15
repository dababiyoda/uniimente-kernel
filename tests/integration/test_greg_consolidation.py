"""SG-A40 offline consolidation: replay settled outcomes, write nothing, propose unsigned drafts that close once signed."""
import json

import pytest

pytest.importorskip("z3")
pytest.importorskip("ortools")

from greg.body import Body  # noqa: E402
from greg.cognition import family_bench as fb  # noqa: E402
from greg.cognition.consolidate import consolidate, wilson  # noqa: E402
from tests.greg_fixtures import Clock, drop, make_body, mission, signed  # noqa: E402

EXPR = {"problem_id": "c:add", "operation": "calculate", "data": {"expression": "2+3"}}


def _calc_mission(mid, value):
    step = {"capability": "cognition.solve", "target": "cognition:c", "params": EXPR}
    return mission(mid, checks=[{"check_id": "sum", "description": "the sum", "sensor": step,
                                 "predicate": {"op": "equals", "field": "output", "value": value}}],
                   strategies=[{"action_id": "solve", **step, "advances": ["sum"], "rationale": "add"}],
                   capabilities=["cognition.solve"], targets=("cognition:*",), ceiling="read_only")


def _run(home, ticks=6):
    clock = Clock()
    body = Body(home, clock=clock).open()
    body.boot()
    for _ in range(ticks):
        body.tick()
        clock.advance(31)
    return body


def _journal_bytes(home):
    return {p.name: p.read_bytes() for p in sorted(home.rglob("*")) if p.is_file()}


def test_wilson_interval_widens_with_less_evidence():
    assert wilson(3, 3)[0] < wilson(30, 30)[0] and wilson(0, 0) == (0.0, 1.0)


def test_consolidation_reports_cells_and_writes_nothing(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    from greg.cognition.cortex import reason, registry_view
    value = reason(EXPR, registry=registry_view())["output"]
    drop(home, signed(key, body_id, "MISSION", _calc_mission("m:sum", value)))
    body = _run(home)
    before = _journal_bytes(home)
    from datetime import datetime, timezone
    at = datetime(2026, 12, 15, tzinfo=timezone.utc)
    out = consolidate(body.journal, now=at)
    assert _journal_bytes(home) == before and out["writes"] == "none" and out["authority_created"] is False
    cell = next(c for c in out["cells"] if c["method"] == "cognition.exact")
    assert cell["n"] == 1 and cell["correct"] == 1 and cell["under_evidenced"] is True and cell["wilson95"][0] < 0.5
    assert out["contradictions"] == []
    assert "exact" in out["under_evidenced_families"] and "graph" in out["unexercised_families"]
    assert out == consolidate(body.journal, now=at)                # replayable: same journal, same result
    assert all(d["state"] == "UNSIGNED_DRAFT" for d in out["drafts"])
    body.close()


def test_a_draft_is_inert_until_signed_and_then_closes_the_gap(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    body = _run(home, ticks=1)
    drafts = consolidate(body.journal, max_drafts=len(fb.FAMILIES))["drafts"]
    body.close()
    assert {d["family"] for d in drafts} == set(fb.FAMILIES)
    with Body(home, clock=Clock()) as idle:                         # drafts alone register nothing
        assert not idle.journal.replay("mission.registered")
    draft = next(d for d in drafts if d["family"] == "graph")
    spec = draft["spec"]
    spec["light_cone"]["targets"] = ["cognition:*"]
    drop(home, signed(key, body_id, "MISSION", spec))              # the founder's signature is the only activation
    body = _run(home)
    after = consolidate(body.journal)
    assert "graph" not in after["unexercised_families"] and any(c["method"] == "cognition.graph" for c in after["cells"])
    body.close()


def test_a_method_that_settles_both_ways_on_one_input_is_a_contradiction():
    from greg.cognition.consolidate import consolidate_outcomes
    base = {"method": "cognition.exact", "method_version": "1", "geometry_key": "g", "input_digest": "sha256:x"}
    out = consolidate_outcomes([dict(base, mission_id="m:a", correct=True, observation_event="e1"),
                                dict(base, mission_id="m:b", correct=False, observation_event="e2"),
                                dict(base, input_digest="sha256:y", mission_id="m:c", correct=True, observation_event="e3")])
    assert out["contradictions"] == [{"method": "cognition.exact", "version": "1", "input_digest": "sha256:x",
                                      "correct_in": ["m:a"], "incorrect_in": ["m:b"]}]
    assert out["cells"][0]["n"] == 3 and out["cells"][0]["correct"] == 2
