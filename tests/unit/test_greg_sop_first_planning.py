"""S40.A4: a ratified procedure answers the founder's words before any model is paid to rediscover it.

"Why are we paying intelligence to rediscover this every time?" When the founder's words restate a procedure he
ratified (greg.sop) with new inputs, the planner reads the inputs back from the words and rebuilds the run from the
ratified workflow: zero model calls, no template, the same mission ``greg sop run`` would build, still unsigned.
Words that do not restate a procedure exactly go on to the existing routes unchanged.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from greg import planner, sop, templates
from greg.body import Body, Layout
from tests.greg_fixtures import make_body
from tests.unit.test_greg_sop_compounding import closure, note_mission

WEEKLY = "Write the weekly note: {}"


class NeverPaid:
    """A model route that fails the test if the planner ever pays it."""
    calls = 0

    def complete(self, system: str, user: str) -> str:
        NeverPaid.calls += 1
        raise AssertionError("a model was paid to rediscover a ratified procedure")


def teach_weekly_note(home) -> dict:
    """Three verified runs taught by hand in the founder's words, proposed and ratified; the body then closes."""
    with Body(home) as body:
        j = body.journal
        for n, text in enumerate(("ship the deck", "call the bank", "file the taxes")):
            spec = note_mission(home, f"m:weekly-{n}", text)
            spec["founder_expression"] = WEEKLY.format(text)
            closure(j, spec)
        [proposal] = sop.propose(j)
        return sop.ratify(j, {"procedure_id": proposal["procedure_id"], "pre_approve": ["w"]}, "sha256:ratify")


def word_limit_record(tmp_path) -> dict:
    specs = [templates.word_limit(file=Path(f"/data/drafts/essay-{n}.md"), max_words=300 + 150 * n,
                                  workspace_root=tmp_path) for n in range(3)]
    workflow = {**sop.generalize(specs), "horizon_days": 2.0}
    return {"procedure_id": "sop-00000000000000aa", "command_digest": "sha256:ratify-words", "steps": ["x"],
            "workflow": workflow, "pre_approved_steps": []}


def context(**kw) -> planner.PlannerContext:
    return planner.PlannerContext(read_roots=(), capabilities=[], repositories={}, **kw)


def test_the_bodys_ratified_procedure_answers_the_founders_words_with_zero_model_calls(tmp_path):
    home, *_ = make_body(tmp_path)
    record = teach_weekly_note(home)
    pid = record["procedure_id"]
    # The console builds its context from the body's workspace; the planner finds the body's ratifications there.
    ctx = context(workspace=Layout(home).workspace)
    NeverPaid.calls = 0
    proposal = planner.propose("Write the weekly  note: renew the lease", ctx, transport=NeverPaid())
    assert NeverPaid.calls == 0
    assert proposal["status"] == "PROPOSED" and proposal["origin"] == "sop:" + pid and proposal["model_calls"] == 0
    spec = proposal["spec"]
    assert spec["provenance"]["model_calls"] == 0 and spec["provenance"]["model_cost_usd"] == 0.0
    assert spec["provenance"]["ratification"] == "sha256:ratify"
    # exactly one run of the ratified workflow, as `greg sop run` builds it: the trend will count it
    assert sop.instantiates(record, spec) == {"text": "renew the lease"}
    assert spec["founder_expression"] == "Write the weekly note: renew the lease"
    assert spec["strategies"][0]["params"]["content"] == "renew the lease"
    # nothing widened: the verified runs' cone, and only the step Alfonso pre-approved is named for him to sign
    assert spec["light_cone"]["capabilities"] == ["fs.read"]
    assert spec["light_cone"]["max_consequence_class"] == "read_only"
    assert [s["action_id"] for s in spec["pre_approved_steps"]] == ["w"]
    assert "0 model calls" in proposal["notes"][0]


def test_typed_inputs_are_read_back_from_the_words_and_must_have_their_type(tmp_path):
    record = word_limit_record(tmp_path)
    assert sop.words_template(record) == "Confirm {path} has at most {words} words and file a record."
    ctx = context(workspace=tmp_path / "ws", procedures={record["procedure_id"]: record})
    NeverPaid.calls = 0
    proposal = planner.propose("confirm /data/new/report.md has at most 900 words and file a record.", ctx,
                               transport=NeverPaid())
    assert proposal["status"] == "PROPOSED" and proposal["origin"] == "sop:" + record["procedure_id"]
    assert sop.instantiates(record, proposal["spec"]) == {"path": "/data/new/report.md", "words": 900}
    assert proposal["spec"]["success_checks"][0]["predicate"]["value"] == 900
    assert NeverPaid.calls == 0
    # a value of the wrong type is not this procedure: the words go on to the other routes
    assert sop.answers(record, "Confirm /data/new/report.md has at most nine hundred words and file a record.") is None


@pytest.mark.parametrize("words", [
    "Write the monthly note: renew the lease",          # a different literal is a different request
    "Write the weekly note:",                            # a slot the words leave empty
    "Please write the weekly note: renew the lease",     # anything added outside the taught words
])
def test_words_that_do_not_restate_the_procedure_go_on_to_the_other_routes(tmp_path, words):
    home, *_ = make_body(tmp_path)
    teach_weekly_note(home)
    ctx = context(workspace=Layout(home).workspace)
    assert planner.sop_route(words, ctx) is None
    proposal = planner.propose(words, ctx)
    assert not proposal.get("origin", "").startswith("sop")


def test_a_procedure_whose_words_cannot_carry_its_inputs_never_answers(tmp_path):
    home, *_ = make_body(tmp_path)
    with Body(home) as body:              # the fixture's words vary only by mission id: the slot is not in them
        for n in range(3):
            closure(body.journal, note_mission(home, f"m:note-{n}", f"done {n}"))
        [proposal] = sop.propose(body.journal)
        record = sop.ratify(body.journal, {"procedure_id": proposal["procedure_id"]}, "sha256:r")
    assert record["workflow"]["skeleton"]["founder_expression"] == {"$format": "test founder words for {mission_id}"}
    assert sop.words_template(record) is None
    assert sop.answers(record, "test founder words for m:note-9") is None
    # nor does a procedure whose whole words are one slot: it would answer anything at all
    whole = {**record, "workflow": {**record["workflow"], "skeleton": {
        **record["workflow"]["skeleton"], "founder_expression": {"$slot": "text"}}}}
    assert sop.words_template(whole) is None


def test_two_procedures_restated_by_the_same_words_ask_which_and_pay_no_model(tmp_path):
    record = word_limit_record(tmp_path)
    twin = {**record, "procedure_id": "sop-00000000000000bb"}
    ctx = context(workspace=tmp_path / "ws", procedures={record["procedure_id"]: record, twin["procedure_id"]: twin})
    NeverPaid.calls = 0
    proposal = planner.propose("Confirm /data/x.md has at most 10 words and file a record.", ctx,
                               transport=NeverPaid())
    assert proposal["status"] == "NEEDS_INPUT" and proposal["model_calls"] == 0 and NeverPaid.calls == 0
    assert [p["procedure_id"] for p in proposal["procedures"]] == ["sop-00000000000000aa", "sop-00000000000000bb"]


def test_without_a_body_or_a_ratification_planning_is_unchanged(tmp_path):
    ctx = context(workspace=tmp_path / "ws")              # not a body's workspace: no procedures
    assert ctx.ratified_procedures() == {}
    assert planner.sop_route("Write the weekly note: renew the lease", ctx) is None
    (tmp_path / "fresh").mkdir()
    home, *_ = make_body(tmp_path / "fresh")              # a body with nothing ratified
    assert context(home=home).ratified_procedures() == {}


def test_the_answered_run_is_signed_admitted_by_the_gate_and_counted_as_a_run_of_the_procedure(tmp_path):
    """Review of S40-A: the planner's answer is not only a lookalike spec. On a running body, taught in the
    founder's words through real signed runs, the words are answered while the body runs, the signed proposal
    passes the Gate, closes without a model or an approval stop, and the trend counts it as a run of the SOP."""
    from tests.greg_fixtures import Clock, drop, signed, workspace
    from tests.unit.test_greg_sop_compounding import achieved, asks, tick

    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    body = Body(home, clock=clock).open()
    body.boot()
    try:
        drop(home, signed(key, body_id, "BODY_DESIGNATE", {"purpose": "first_founder_body"}, now=clock.now))
        tick(body, clock, 1)
        for n, text in enumerate(("ship the deck", "call the bank", "file the taxes")):
            mid = f"m:weekly-{n}"
            spec = note_mission(home, mid, text)
            spec["founder_expression"] = WEEKLY.format(text)
            drop(home, signed(key, body_id, "MISSION", spec, now=clock.now))
            tick(body, clock)
            [ask] = asks(body, mid)
            drop(home, signed(key, body_id, "DECISION", {"request_id": ask["request_id"], "answer": "approve"},
                              now=clock.now))
            tick(body, clock, 4)
            assert achieved(body, mid)
        [proposal] = [e.payload for e in body.journal.replay("sop.proposed")]
        drop(home, signed(key, body_id, "SOP_RATIFY", {"procedure_id": proposal["procedure_id"],
                                                       "pre_approve": ["w"]}, now=clock.now))
        tick(body, clock, 1)
        record = sop.ratified(body.journal)[proposal["procedure_id"]]["record"]

        NeverPaid.calls = 0                       # read while the body runs: the planner never takes its lock
        answer = planner.propose("write the weekly note: renew the lease", context(workspace=Layout(home).workspace),
                                 transport=NeverPaid())
        assert answer["status"] == "PROPOSED" and answer["model_calls"] == 0 and NeverPaid.calls == 0
        spec = answer["spec"]
        drop(home, signed(key, body_id, "MISSION", spec, now=clock.now))
        tick(body, clock, 4)
        assert achieved(body, spec["mission_id"]) and asks(body, spec["mission_id"]) == []
        assert (workspace(home, spec["mission_id"]) / "n.txt").read_text() == "renew the lease"
        [measured] = sop.trend(body.journal)["procedures"]
        assert [r["mission_id"] for r in measured["sop_runs"]["missions"]] == [spec["mission_id"]]
        assert measured["sop_runs"]["claimed_but_not_instantiating"] == []
        assert measured["sop_runs"]["model_calls_per_outcome"] == 0.0
        assert record["procedure_id"] == proposal["procedure_id"]
    finally:
        body.close()


def test_a_body_whose_procedures_cannot_be_read_says_so_instead_of_falling_back_silently(tmp_path):
    """Review of S40-A: an unreadable ledger must not let a model be paid without the founder being told that his
    ratified procedures were never consulted."""
    home, *_ = make_body(tmp_path)
    teach_weekly_note(home)
    (Path(home) / "body.json").write_text("{not json")        # the ledger cannot be opened
    ctx = context(workspace=Layout(home).workspace)
    proposal = planner.propose("Write the weekly note: renew the lease", ctx)
    assert ctx.procedures_unreadable and not proposal.get("origin", "").startswith("sop")
    assert any("ratified procedures could not be read" in n for n in proposal["notes"])
