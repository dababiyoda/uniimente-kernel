"""S40.A4 at the planner: words that restate a ratified procedure never reach a paid route, even when they are refused.

tests/unit/test_greg_sop_from_words.py proves the route on a real body (three later requests, zero model calls). This
file adds what the planner does with a paid route at hand when the words fit two procedures, or none.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from greg import planner, sop, templates

PID = "sop-00000000000000aa"


class Paid(Exception):
    pass


class PaidRoute:
    """A model route that shows the planner reached it."""
    name = "paid"

    def complete(self, system: str, user: str) -> str:
        raise Paid


@pytest.fixture
def record(tmp_path) -> dict:
    specs = [templates.word_limit(file=Path(f"/data/drafts/essay-{n}.md"), max_words=300 + 150 * n,
                                  workspace_root=tmp_path) for n in range(3)]
    return {"procedure_id": PID, "command_digest": "sha256:ratify-words", "steps": ["x"],
            "workflow": {**sop.generalize(specs), "horizon_days": 2.0}, "pre_approved_steps": []}


def context(tmp_path, *records) -> planner.PlannerContext:
    return planner.PlannerContext(read_roots=(), capabilities=[], repositories={}, workspace=tmp_path / "ws",
                                  procedures={r["procedure_id"]: r for r in records})


def test_typed_inputs_come_from_the_words_and_no_paid_route_is_reached(tmp_path, record):
    proposal = planner.propose("Confirm /data/new/report.md has at most 900 words and file a record.",
                               context(tmp_path, record), transport=PaidRoute())
    assert proposal["status"] == "PROPOSED" and proposal["origin"] == "sop:" + PID
    assert proposal["spec"]["provenance"]["model_calls"] == 0
    assert proposal["spec"]["success_checks"][0]["predicate"]["value"] == 900


def test_words_that_fit_two_procedures_ask_which_and_reach_no_paid_route(tmp_path, record):
    twin = {**record, "procedure_id": "sop-00000000000000bb"}
    proposal = planner.propose("Confirm /data/x.md has at most 10 words and file a record.",
                               context(tmp_path, record, twin), transport=PaidRoute())
    assert proposal["status"] == "NEEDS_INPUT" and "spec" not in proposal
    assert PID in proposal["questions"][0] and twin["procedure_id"] in proposal["questions"][0]


def test_words_that_restate_no_procedure_go_on_to_the_other_routes(tmp_path, record):
    ctx = context(tmp_path, record)
    words = "Kindly summarise the mood of every essay."
    assert planner.sop_route(words, ctx) is None
    with pytest.raises(Paid):                          # control: this route would have been paid
        planner.propose(words, ctx, transport=PaidRoute())
