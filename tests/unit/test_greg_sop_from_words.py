"""J.G6: a ratified SOP is consumed. The founder's later words for the same procedure are drafted from it.

Three weekly-note missions are asked for in words through Mission Control (the console). With no procedure, the
planner drafts each with a model call, the founder signs it, and the write asks his approval. The body proposes
the procedure from those three verified closures; the founder signs SOP_RATIFY with the write pre-approved. Three
later requests in the same words-shape are then drafted from the ratified workflow: the counted model transport is
never called, and the runs close without asking. Per verified outcome, the planner's measured model calls, founder
decisions and founder commands (sign, then approve) fall; the engine's own
actions stay at one write per outcome, the same work done once. Ablations: a proposed but unratified procedure, and a ratified one whose
taught run the founder rejected, give no reduction (the later requests go back to the model and ask again).

Authority: a ratification grants nothing. Each later run is its own founder-signed MISSION, registered only after
the founder signs it; its cone equals the taught runs' cone; every step it takes has its own Gate grant citing that
run's own MISSION digest; the ledger closure finds no borrowed authority.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json

import pytest

from greg import sop
from greg.body import Body
from greg.console import Console
from greg.goal_gravity import ledger_closure
from tests.greg_fixtures import Clock, make_body, mission, note_check, signed, drop, workspace, write_strategy

WORDS = "Log this week's entry saying {}"
TAUGHT = ("shipped the wedge", "closed two invoices", "met the broker")
LATER = ("drafted the proposal", "renewed the domain", "paid the contractor")


class CountingModel:
    """A model transport the planner can call: it drafts the note mission it is given and counts every call."""
    name = "fake:model"

    def __init__(self, home):
        self.home, self.calls, self.pending = home, 0, []

    def complete(self, system, user):
        self.calls += 1
        self.last = {"cost_usd": 0.004}                               # what this route reports it spent
        n, text = self.pending.pop(0)
        today = datetime.now(timezone.utc).date().isoformat()       # the planner names the mission by today
        final = f"m:plan-weekly-note-{n}-{today}"
        spec = mission(f"m:weekly-note-{n}", checks=[note_check("n", workspace(self.home, final) / "n.txt", text)],
                       strategies=[write_strategy("w", "n.txt", text, ["n"])], capabilities=["fs.read"],
                       ceiling="read_only")
        spec["intended_effect"] = "this week's note is written in the mission workspace"
        return json.dumps(spec)


def tick(body, clock, ticks=1):
    for _ in range(ticks):
        body.tick()
        clock.advance(1)


def asks(body, mid):
    return [e.payload for e in body.journal.replay("decision.requested") if e.payload["mission_id"] == mid]


def achieved(body, mid):
    return any(e.payload["mission_id"] == mid for e in body.journal.replay("mission.achieved"))


def registered(body, mid):
    return any(e.payload["mission_id"] == mid for e in body.journal.replay("mission.registered"))


def ask_and_run(body, clock, console, model, key, body_id, home, n, text):
    """The founder types the words, reads the draft, signs it; approves the write if GREG asks. -> (mid, draft)."""
    model.pending.append((n, text))
    pid = console.ask(WORDS.format(text))
    proposal = console.proposals[pid]["proposal"]
    assert proposal["status"] == "PROPOSED", proposal
    mid = proposal["spec"]["mission_id"]
    tick(body, clock, 2)
    assert not registered(body, mid)                    # a draft is not a mission until the founder signs it
    console.sign_proposal(pid)
    tick(body, clock, 3)
    for ask in asks(body, mid):
        assert ask["kind"] == "APPROVAL" and ask["action_id"] == "w"
        drop(home, signed(key, body_id, "DECISION", {"request_id": ask["request_id"], "answer": "approve"},
                          now=clock.now))
        tick(body, clock, 4)
    assert achieved(body, mid), mid
    assert (workspace(home, mid) / "n.txt").read_text() == text
    model.pending.clear()
    return mid, proposal


@pytest.mark.parametrize("case", ["ratified", "unratified", "refuted", "reappraised"])
def test_a_ratified_sop_drafts_later_requests_without_a_model_and_cuts_cost_per_outcome(tmp_path, case):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    body = Body(home, clock=clock).open()
    body.boot()
    model = CountingModel(home)
    console = Console(home, key=key, transport=model)
    try:
        tick(body, clock)
        taught = []
        for n, text in enumerate(TAUGHT):
            mid, proposal = ask_and_run(body, clock, console, model, key, body_id, home, n, text)
            assert proposal["origin"] == "model:fake:model" and proposal["spec"]["provenance"]["model_calls"] == 1
            taught.append(mid)
        assert model.calls == 3
        [proposal] = [e.payload for e in body.journal.replay("sop.proposed")]
        assert sorted(proposal["missions"]) == sorted(taught)
        assert list(proposal["workflow"]["slots"]) == ["text"]           # the words carry the one varying input
        assert proposal["workflow"]["skeleton"]["founder_expression"] == {"$format": WORDS.format("{text}")}

        if case != "unratified":
            drop(home, signed(key, body_id, "SOP_RATIFY", {"procedure_id": proposal["procedure_id"],
                                                           "pre_approve": ["w"]}, now=clock.now))
            tick(body, clock)
            assert sop.ratified(body.journal)[proposal["procedure_id"]]["record"]["authority_inherited"] is False
        if case == "refuted":                           # the founder rejects one taught run after ratifying
            [closed] = [e for e in body.journal.replay("mission.achieved") if e.payload["mission_id"] == taught[0]]
            drop(home, signed(key, body_id, "CRITIQUE", {"target_event_id": closed.event_id, "verdict": "reject",
                                                         "evidence_type": "founder_judgment",
                                                         "text": "that note was wrong"}, now=clock.now))
            tick(body, clock)
        if case == "reappraised":                       # a later appraisal of a taught run refutes it (crafted row)
            body.journal.record("mission.appraised", {"mission_id": taught[0], "verdict": "REFUTED", "checks": {},
                                                      "findings": ["the note was found changed"]})
        state = sop.runnable(body.journal)
        if case == "ratified":
            assert state[proposal["procedure_id"]]["withheld"] is None
        elif case == "refuted":
            assert state[proposal["procedure_id"]]["withheld"] == "you rejected a run it was taught from"
        elif case == "reappraised":
            assert state[proposal["procedure_id"]]["withheld"] == \
                "a run it was taught from is no longer appraised VERIFIED"
        else:
            assert state == {}                          # proposed is not ratified: nothing to run from

        later, drafts = [], []
        for n, text in enumerate(LATER, start=len(TAUGHT)):
            mid, draft = ask_and_run(body, clock, console, model, key, body_id, home, n, text)
            later.append(mid)
            drafts.append(draft)

        before = sop.compounding_metrics(body.journal, taught)
        after = sop.compounding_metrics(body.journal, later)
        assert before["verified_outcomes"] == (2 if case == "reappraised" else 3) and after["verified_outcomes"] == 3
        assert before["model_calls_per_outcome"] == 1.0 and before["founder_decisions_per_outcome"] == 1.0
        assert before["founder_commands_per_outcome"] == 2.0 and before["actions_per_outcome"] == 1.0
        if case != "ratified":                          # ablation: no reduction at all
            assert model.calls == 6
            assert all(d["origin"] == "model:fake:model" for d in drafts)
            for metric in ("model_calls_per_outcome", "founder_decisions_per_outcome", "actions_per_outcome",
                           "founder_commands_per_outcome"):
                assert after[metric] == before[metric], (metric, before, after)
            return

        # The SOP was consumed: three later requests, no model call, no approval stop.
        assert model.calls == 3
        assert all(d["origin"] == "sop:" + proposal["procedure_id"] for d in drafts)
        assert all(d["spec"]["provenance"]["model_calls"] == 0 for d in drafts)
        assert after["model_calls_per_outcome"] == 0.0 < before["model_calls_per_outcome"]
        assert after["founder_decisions_per_outcome"] == 0.0 < before["founder_decisions_per_outcome"]
        assert after["founder_commands_per_outcome"] == 1.0 < before["founder_commands_per_outcome"] == 2.0
        # Negative evidence, kept: the engine's own actions do not fall. The work is the same one write, done once.
        assert after["actions_per_outcome"] == before["actions_per_outcome"] == 1.0
        [entry] = sop.trend(body.journal)["procedures"]
        assert entry["compounding"] is True, (entry.get("why_not"), entry["sop_runs"])
        assert sorted(m["mission_id"] for m in entry["sop_runs"]["missions"]) == sorted(later)

        # Authority: a ratified SOP is a founder-signed artifact, never a grant.
        regs = {e.payload["mission_id"]: e.payload for e in body.journal.replay("mission.registered")}
        taught_cone = {k: v for k, v in regs[taught[0]]["spec"]["light_cone"].items() if k != "horizon"}
        issued = [r.payload for r in body.journal.ledger.by_type("event")
                  if r.payload.get("type") == "greg.authority.grant_issued"]
        for mid in later:
            spec = regs[mid]["spec"]
            assert {k: v for k, v in spec["light_cone"].items() if k != "horizon"} == taught_cone   # never widened
            assert spec["light_cone"]["max_consequence_class"] == "read_only"
            assert [p["action_id"] for p in spec["pre_approved_steps"]] == ["w"]
            own = [g for g in issued if g["authority_ref"] == regs[mid]["command_digest"]]
            done = [e for e in body.journal.replay("mission.action")
                    if e.payload["mission_id"] == mid and e.payload["status"] == "DONE"]
            assert done and len(own) >= len(done)        # each step under a grant citing this run's own signature
            assert not any(g["founder_approved_scope"] for g in own)          # nobody was asked, nobody answered
            assert any(g.get("pre_approved_in_signed_mission") for g in own)  # the write: this run's own signature
        assert ledger_closure(body.journal)["ok"] is True
    finally:
        body.close()


def test_words_fit_a_procedure_only_exactly_and_never_two_ways():
    record = {"procedure_id": "sop-x", "command_digest": "sha256:r", "steps": ["fs.write"], "workflow": {
        "horizon_days": 1.0, "slots": {"who": {"type": "string"}, "amount": {"type": "integer"}},
        "skeleton": {"founder_expression": {"$format": "Pay {who} {amount} dollars"}}}}
    assert sop.slots_from_words(record, "Pay  the broker   250 dollars") == {"who": "the broker", "amount": 250}
    assert sop.slots_from_words(record, "Pay the broker 250 euros") is None
    assert sop.slots_from_words(record, "Pay the broker two dollars") is None          # an integer slot
    two = {**record, "workflow": {**record["workflow"], "slots": {"a": {"type": "string"}, "b": {"type": "string"}},
                                  "skeleton": {"founder_expression": {"$format": "Copy {a} into {b} now"}}}}
    assert sop.slots_from_words(two, "Copy x into y now") == {"a": "x", "b": "y"}
    with pytest.raises(sop.SopError, match="more than one way"):
        sop.slots_from_words(two, "Copy x into y into z now")
    whole = {**record, "workflow": {**record["workflow"], "slots": {"founder_expression": {"type": "string"}},
                                    "skeleton": {"founder_expression": {"$slot": "founder_expression"}}}}
    assert sop.slots_from_words(whole, "anything at all") is None      # a bare slot would match every sentence
    bare = {**record, "workflow": {**record["workflow"], "slots": {"t": {"type": "string"}},
                                   "skeleton": {"founder_expression": {"$format": "do {t}"}}}}
    assert sop.slots_from_words(bare, "do it") is None                  # too few literal words to tell it apart
    named = {**record, "workflow": {**record["workflow"], "slots": {},
                                    "skeleton": {"founder_expression": {"$format": "Run note for {mission_id} today"}}}}
    assert sop.slots_from_words(named, "Run note for m:x today") is None  # a mission id is never the founder's to say
