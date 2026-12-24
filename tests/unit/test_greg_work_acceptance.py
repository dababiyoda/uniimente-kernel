"""Acceptance I.G10: tests the worker wrote are never the only proof of its change.

A repository work order that names no founder-frozen test and no held-out cases is asked about once, about the exact
patch, and only the founder's signed answer decides it. Workers here are scripted test doubles; the key is a per-test
key, not Alfonso's.
"""
from __future__ import annotations

import json

import pytest

from greg import asks, blockers, planner, templates, workers
from greg.body import Body, Layout
from greg.capabilities import BUILTINS, CapabilityError, InvocationContext, SecretBroker
from greg.missions import MissionError
from tests.greg_fixtures import (Clock, drop, founder_test, host_worker_confinement, make_body, mission, note_check,
                                 signed, workspace, write_strategy)
from tests.unit.test_greg_teams import MUL, member, team_mission
from tests.unit.test_greg_workers import GOOD, ScriptedWorker, make_repo

MID = "m:work-add-sub"


class Metered(ScriptedWorker):
    METERS_SPEND = True


class Case:
    """One Body over a repository, a scripted worker and a test clock."""

    def __init__(self, tmp_path, monkeypatch, edits=GOOD, *, frozen=None):
        self.data = tmp_path / "data"
        self.data.mkdir()
        self.repo = make_repo(self.data)
        if frozen:
            founder_test(self.repo, frozen, "tests/test_frozen.py")
        self.home, self.key, self.body_id, _ = make_body(tmp_path, read_roots=[self.data],
                                                         worker_confinement=host_worker_confinement())
        self.worker = ScriptedWorker(edits)
        monkeypatch.setitem(workers.PROVIDERS, "scripted", self.worker)
        self.clock = Clock()

    def spec(self, **kw):
        return templates.code_change(**{
            "repo": str(self.repo), "objective": "add sub()", "order": "add-sub", "provider": "scripted",
            "allowed_paths": ["pkg/*", "tests/*"], "budget_usd": 1.0,
            "workspace_root": Layout(self.home).workspace, **kw})

    def sign(self, kind, body, **kw):
        drop(self.home, signed(self.key, self.body_id, kind, body, **kw))

    def run(self, ticks, seconds=60):
        with Body(self.home, clock=self.clock) as body:
            for _ in range(ticks):
                body.tick()
                self.clock.advance(seconds)
            self.blockers = blockers.open_blockers(body.journal, home=self.home)
            self.events = [(e.type.removeprefix("greg."), e.payload) for e in body.journal.replay("")]
            self.outputs = [r.payload["result"]["output"] for r in body.ledger.by_type("receipt")
                            if isinstance(r.payload["result"].get("output"), dict)]
        return self

    def of(self, event, **match):
        return [p for k, p in self.events if k == event and all(p.get(a) == v for a, v in match.items())]

    def verdicts(self):
        return [o for o in self.outputs if o.get("verdict") not in (None, "ABSENT") and "acceptance_basis" in o]

    def questions(self):
        return self.of("decision.requested", kind="WORK_ACCEPTANCE")

    def answer(self, answer, question=None):
        self.sign("DECISION", {"request_id": (question or self.questions()[0])["request_id"], "answer": answer})


def test_a_change_only_its_own_worker_tested_waits_for_one_founder_question(tmp_path, monkeypatch):
    case = Case(tmp_path, monkeypatch)
    case.sign("MISSION", case.spec())
    case.run(6)
    [ask] = case.questions()
    verdict = case.verdicts()[-1]
    assert verdict["verdict"] == "NEEDS_FOUNDER_DECISION"
    assert verdict["founder_question"]["scope_digest"] == ask["scope_digest"]
    assert not case.of("mission.achieved") and case.worker.calls == 1
    assert "the worker's own" in ask["why_now"] and ask["authority_requested"]["patch_sha256"] == verdict["patch_sha256"]
    assert (workspace(case.home, MID) / "work-orders" / "add-sub" / "change.patch").as_posix() == ask["evidence"]["patch"]
    assert not (workspace(case.home, MID) / "handoff-add-sub.md").exists()
    # undecided is not failed: nobody is blamed and no failure closure is certified
    assert not case.of("routing.outcome") and not case.of("mission.unmet")
    assert not case.of("decision.requested", kind="NO_STRATEGY")
    [typed] = case.blockers
    assert "your key only" in typed["required_authority"] and "phone" not in typed["next_move"]

    # waiting costs nothing and stalls nothing: a day of ticks re-runs no worker, no appraisal and asks nothing again
    before = len(case.verdicts())
    note = workspace(case.home, "m:note") / "note.txt"
    case.sign("MISSION", mission("m:note", checks=[note_check("note", note, "hello")],
                                 strategies=[write_strategy("w", "note.txt", "hello", ["note"])],
                                 capabilities=["fs.read", "fs.write"]))
    case.run(24, seconds=3600)
    assert [p["mission_id"] for p in case.of("mission.achieved")] == ["m:note"]
    assert len(case.verdicts()) == before and case.worker.calls == 1 and len(case.questions()) == 1


def test_the_founders_signed_approve_accepts_exactly_that_change(tmp_path, monkeypatch):
    case = Case(tmp_path, monkeypatch)
    case.sign("MISSION", case.spec())
    case.run(4)
    case.answer("approve")
    case.run(4)
    assert case.of("mission.achieved", mission_id=MID) and case.worker.calls == 1 and len(case.questions()) == 1
    verdict = case.verdicts()[-1]
    assert verdict["verdict"] == "ACCEPTED" and "founder_question" not in verdict
    assert "not an independent evaluation" in verdict["acceptance_basis"]
    assert case.questions()[0]["request_id"] in verdict["acceptance_basis"]
    assert "greg/add-sub" in (workspace(case.home, MID) / "handoff-add-sub.md").read_text()
    with Body(case.home, clock=case.clock) as body:           # the separate process reads the same signed answer
        appraisal = body.appraise(MID)
    assert appraisal["verdict"] == "VERIFIED", appraisal["findings"]


def test_the_founders_signed_reject_ends_it_without_a_loop(tmp_path, monkeypatch):
    case = Case(tmp_path, monkeypatch)
    case.sign("MISSION", case.spec())
    case.run(4)
    case.answer("reject")
    case.run(12, seconds=600)
    assert case.verdicts()[-1]["verdict"] == "REJECTED" and not case.of("mission.achieved")
    assert case.worker.calls == 1 and len(case.questions()) == 1
    assert len(case.of("decision.requested", kind="NO_STRATEGY")) == 1          # the mission then needs a new strategy
    assert [p["verdict"] for p in case.of("routing.outcome")] == ["ineffective"]
    assert len(case.of("mission.blocked")) == 2 and not (workspace(case.home, MID) / "handoff-add-sub.md").exists()


def test_a_founder_named_test_closes_the_mission_with_no_question(tmp_path, monkeypatch):
    case = Case(tmp_path, monkeypatch,
                frozen="from pkg.calc import sub\n\n\ndef test_the_founders_case():\n    assert sub(9, 4) == 5\n")
    case.sign("MISSION", case.spec(tests=[templates.frozen_pytest("tests/test_frozen.py")]))
    case.run(6)
    assert case.of("mission.achieved") and not case.of("decision.requested")
    verdict = case.verdicts()[-1]
    assert [r["outcome"] for r in verdict["held_tests"]] == ["VERIFIED"]
    assert "founder judgment" not in verdict["acceptance_basis"]


def test_an_appraisal_the_body_stopped_is_no_rejection(tmp_path, monkeypatch):
    """A stopping body ends the acceptance commands; that failure is typed as the host's, never the change's."""
    case = Case(tmp_path, monkeypatch,
                frozen="from pkg.calc import sub\n\n\ndef test_the_founders_case():\n    assert sub(9, 4) == 5\n")
    case.sign("MISSION", case.spec(tests=[templates.frozen_pytest("tests/test_frozen.py")]))
    case.run(6)
    with Body(case.home, clock=case.clock) as body:
        def appraise(stopping):
            return workers.appraise({"order": "add-sub"}, InvocationContext(
                workspace=Layout(case.home).workspace / MID.replace(":", "_"), read_roots=(case.data,),
                secrets=SecretBroker(tmp_path / "s.json"), manifest=BUILTINS["worker.appraise"][0],
                journal=body.journal, stop_check=lambda: stopping, worker_confinement=host_worker_confinement()))
        assert appraise(False)["verdict"] == "ACCEPTED"
        with pytest.raises(CapabilityError, match="the body was stopped while") as stopped:
            appraise(True)
        assert stopped.value.failure_class == "transient"


def test_a_founder_named_test_that_fails_is_never_put_to_the_founder_as_a_question(tmp_path, monkeypatch):
    case = Case(tmp_path, monkeypatch,
                frozen="from pkg.calc import sub\n\n\ndef test_the_founders_case():\n    assert sub(9, 4) == 6\n")
    case.sign("MISSION", case.spec(tests=[templates.frozen_pytest("tests/test_frozen.py")]))
    case.run(6)
    assert not case.questions() and not case.of("mission.achieved") and case.verdicts()[-1]["verdict"] == "REJECTED"


def test_a_protected_change_is_not_offered_to_the_judgment(tmp_path, monkeypatch):
    case = Case(tmp_path, monkeypatch, {**GOOD, "policy/rules.py": "ALLOW = True\n"})
    case.sign("MISSION", case.spec(allowed_paths=["pkg/*", "tests/*", "policy/*"]))
    case.run(6)
    assert not case.questions() and not case.of("mission.achieved")
    assert case.verdicts()[-1]["verdict"] == "NEEDS_FOUNDER_DECISION" and "founder_question" not in case.verdicts()[-1]


def test_only_a_signed_founder_key_answer_counts(tmp_path, monkeypatch):
    case = Case(tmp_path, monkeypatch)
    case.sign("MISSION", case.spec())
    case.run(4)
    [ask] = case.questions()
    with Body(case.home, clock=case.clock) as body:
        body.journal.record("decision.answered", {"request_id": ask["request_id"], "mission_id": MID, "answer": "approve",
                                                  "command_digest": "sha256:" + "0" * 64, "reason": ""})
        with pytest.raises(MissionError, match="only the founder key"):
            body.engine.answer({"request_id": ask["request_id"], "answer": "approve"}, "sha256:" + "1" * 64,
                               signer="device")
    case.run(4)
    assert not case.of("mission.achieved") and case.verdicts()[-1]["verdict"] == "NEEDS_FOUNDER_DECISION"
    [shown] = asks.for_signer([asks.surface(ask)], "device")
    assert shown["answerable"] is False and "independent evidence" in asks.surface(ask)["answer_effect"]


def test_the_judgment_is_bound_to_the_order_and_the_exact_patch():
    order = {"mission_id": "m:x", "order": "o"}
    summary = {"order_digest": "d", "base_commit": "b", "patch_sha256": "p"}
    scope = workers.judgment_scope(order, summary)
    for changed in ({"order_digest": "e"}, {"base_commit": "c"}, {"patch_sha256": "q"}):
        assert workers.judgment_scope(order, {**summary, **changed}) != scope
    assert workers.judgment_scope({**order, "mission_id": "m:y"}, summary) != scope


def test_every_member_of_a_team_is_judged_alone(tmp_path, monkeypatch):
    case = Case(tmp_path, monkeypatch)
    monkeypatch.setitem(workers.PROVIDERS, "team-a", Metered(GOOD))
    monkeypatch.setitem(workers.PROVIDERS, "team-b", Metered(MUL))
    spec = team_mission(case.repo, members=[member("adder", "add-sub", case.repo, "team-a", 0.4, "add sub()"),
                                            member("multiplier", "add-mul", case.repo, "team-b", 0.4, "add mul()")])
    case.sign("MISSION", spec)
    case.run(5)
    adder, multiplier = sorted(case.questions(), key=lambda q: q["authority_requested"]["order"], reverse=True)
    assert (adder["authority_requested"]["order"], multiplier["authority_requested"]["order"]) == ("add-sub", "add-mul")
    case.answer("approve", adder)
    case.answer("approve", multiplier)
    case.run(5)
    assert case.of("mission.achieved") and len(case.questions()) == 2


def test_a_consumer_runs_only_after_the_judgment_and_unrelated_work_runs_meanwhile(tmp_path, monkeypatch):
    """The consumer requires the producer's acceptance; a strategy waiting on the world is freed by the world alone."""
    case = Case(tmp_path, monkeypatch)
    spec, ready, out = case.spec(), case.data / "ready.txt", workspace(case.home, MID) / "other.txt"
    ready.write_text("not yet")
    spec["success_checks"] += [note_check("ready", ready, "go"), note_check("other", out, "done")]
    spec["strategies"].append(write_strategy("other", "other.txt", "done", ["other"], requires=["ready"]))
    spec["light_cone"]["targets"] += ["fs:ready.txt", "fs:other.txt", "workspace:other.txt"]
    case.sign("MISSION", spec)
    case.run(4)
    [ask] = case.questions()
    assert not out.exists()
    ready.write_text("go")
    case.run(4, seconds=3600)
    assert out.read_text() == "done" and not (workspace(case.home, MID) / "handoff-add-sub.md").exists()
    assert [q["request_id"] for q in case.questions()] == [ask["request_id"]] and not case.of("decision.withdrawn")
    case.answer("approve")
    case.run(4)
    assert case.of("mission.achieved")


# -- the founder's words ------------------------------------------------------------------------

def propose(case, words):
    ctx = planner.PlannerContext(read_roots=(case.data,), capabilities=[], workspace=Layout(case.home).workspace)
    return planner.propose(words, ctx)


def acceptance(proposal):
    return proposal["spec"]["strategies"][0]["params"]["acceptance"]


def test_plain_words_with_no_test_say_the_change_will_need_the_founders_judgment(tmp_path, monkeypatch):
    proposal = propose(Case(tmp_path, monkeypatch), "Improve proj: add sub()")
    assert proposal["status"] == "PROPOSED" and "tests" not in acceptance(proposal)
    assert any("judge the exact patch" in n and "accepted by" in n for n in proposal["notes"])
    assert templates.NO_INDEPENDENT_TEST in proposal["spec"]["constraints"]


@pytest.mark.parametrize("words", ["Improve proj: add sub(), accepted by tests/test_frozen.py",
                                   "Improve proj: add sub(). Accept it when tests/test_frozen.py passes."])
def test_plain_words_name_the_founders_committed_test(tmp_path, monkeypatch, words):
    proposal = propose(Case(tmp_path, monkeypatch, frozen="def test_x():\n    assert True\n"), words)
    assert acceptance(proposal)["tests"] == [templates.frozen_pytest("tests/test_frozen.py")]
    assert proposal["spec"]["strategies"][0]["params"]["objective"] == "add sub()"
    assert templates.NO_INDEPENDENT_TEST not in proposal["spec"]["constraints"]


def test_plain_words_name_held_out_cases(tmp_path, monkeypatch):
    case = Case(tmp_path, monkeypatch)
    cases = case.data / "cases.json"
    cases.write_text(json.dumps({"cases": [{"id": "five-three", "module": "pkg.calc", "function": "sub", "args": [5, 3],
                                            "expect": 2}]}))
    proposal = propose(case, f"Improve proj: add sub(), judged by held-out cases in {cases}")
    assert acceptance(proposal)["held_out"]["path"] == str(cases) and "tests" not in acceptance(proposal)


@pytest.mark.parametrize("words,asked", [
    ("Improve proj: add sub(), accepted by tests/test_missing.py", "Commit your test there first"),
    ("Improve proj: add sub(), accepted by my tests", "Which test decides?"),
    ("Improve proj: add sub(), judged by held-out cases in ~/nowhere/cases.json", "cannot use"),
])
def test_evidence_greg_cannot_use_is_one_precise_question_never_an_invented_test(tmp_path, monkeypatch, words, asked):
    proposal = propose(Case(tmp_path, monkeypatch), words)
    assert proposal["status"] == "NEEDS_INPUT" and len(proposal["questions"]) == 1 and asked in proposal["questions"][0]


def test_an_objective_that_only_talks_about_accepting_is_left_alone(tmp_path, monkeypatch):
    proposal = propose(Case(tmp_path, monkeypatch), "Improve proj: change the form, accept when the field is empty")
    assert proposal["spec"]["strategies"][0]["params"]["objective"] == "change the form, accept when the field is empty"
