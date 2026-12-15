"""Mission J, gap G2: a retained attention policy carries over to new inputs.

The learning gate retains ``idle_includes_drafts=False`` after the founder labels ``acme/kernel#5``
noise on four mornings (tests/unit/test_greg_learning_gate.py). The question here is whether that
retained change generalizes or merely memorized one repository: a NEW founder-signed, one-off brief
mission over a DIFFERENT local checkout and a DIFFERENT GitHub repository, with a draft the founder
never labelled, must be briefed under the learned policy. The draft is left out, the brief is
appraised VERIFIED, and against the founder's own label for that brief the learned policy makes 0
errors where the baseline policy makes 1.

The founder key is a per-test key (real Ed25519, not Alfonso's); nothing here is founder use.
"""
import pytest

from greg import briefs, improvement
from greg.templates import engineering_brief
from tests.greg_fixtures import drop, signed
from tests.unit import test_greg_briefs as fixtures
from tests.unit.test_greg_briefs import _open_request, _run, git, github, repo  # noqa: F401 (fixtures)
from tests.unit.test_greg_learning_gate import DRAFT, Morning

OTHER_DRAFT = "acme/other#7"     # idle 30 days, a draft, on a repository the founder never labelled
OTHER_LIVE = "acme/other#9"      # failing checks: still wanted under any attention policy


@pytest.fixture
def other_github(monkeypatch):
    pulls = {**fixtures.PULLS, "acme/other": [
        {"number": 7, "title": "Sketch of a new organ", "draft": True, "user": {"login": "agent"},
         "created_at": fixtures._stamp(45), "updated_at": fixtures._stamp(30),
         "head": {"sha": "d" * 40}, "base": {"ref": "main"}},
        {"number": 9, "title": "Wire the organ", "draft": False, "user": {"login": "agent"},
         "created_at": fixtures._stamp(2), "updated_at": fixtures._stamp(1),
         "head": {"sha": "e" * 40}, "base": {"ref": "main"}}]}
    checks = {**fixtures.CHECKS, "d" * 40: [], "e" * 40: [("tests", "completed", "failure")]}
    monkeypatch.setattr(fixtures, "PULLS", pulls)
    monkeypatch.setattr(fixtures, "CHECKS", checks)


def other_checkout(tmp_path):
    path = tmp_path / "data" / "other"
    path.mkdir(parents=True)
    git(path, "init", "-q", "-b", "main")
    (path / "x.txt").write_text("x")
    git(path, "add", "x.txt")
    git(path, "commit", "-q", "-m", "only commit")
    git(path, "update-ref", "refs/remotes/origin/main", "HEAD")
    return path


def retain_drafts_are_noise(m):
    action, _ = m.brief()
    m.label(action, noise=[DRAFT])
    for _ in range(3):
        action, _ = m.brief()
        m.label(action, noise=[DRAFT])
    retained = m.events("improvement.retained")
    assert len(retained) == 1 and retained[0]["policy"]["idle_includes_drafts"] is False
    return retained[0]


def test_a_retained_attention_policy_carries_over_to_a_new_mission_on_a_different_repository(
        tmp_path, repo, github, other_github):
    m = Morning(tmp_path, repo)
    retained = retain_drafts_are_noise(m)
    other = other_checkout(tmp_path)

    # A new one-off brief over inputs the learning never saw: another checkout, another GitHub repository.
    spec = {**engineering_brief(local={"other": str(other)}, github=["acme/other"], horizon_days=10),
            "mission_id": "m:brief-other"}
    drop(m.home, signed(m.key, m.body_id, "MISSION", spec, now=m.clock.now))      # signed by the body's clock
    _run(m.body, m.clock)
    m.body.engine.book.rebuild()
    request = next(r for r in m.body.engine.book.open_requests() if r["mission_id"] == "m:brief-other")
    assert request["kind"] == "APPROVAL"                       # a new mission: its own scope, its own approval
    drop(m.home, signed(m.key, m.body_id, "DECISION", {"request_id": request["request_id"], "answer": "approve"},
                        now=m.clock.now))
    states = {}
    for tick in _run(m.body, m.clock, 4):
        states.update({s["mission_id"]: s["state"] for s in tick["missions"]})
    assert states["m:brief-other"] == "ACHIEVED", states

    action = [e for e in m.body.journal.replay("mission.action")
              if e.payload["mission_id"] == "m:brief-other" and e.payload["status"] == "DONE"][-1]
    output = m.body.ledger.find(action.payload["receipt"]).payload["result"]["output"]
    inputs = output["inputs"]
    assert set(inputs["github"]["repos"]) == {"acme/other"}               # none of the inputs it was learned on
    assert inputs["attention_policy"] == retained["policy"]               # the learned policy, not the baseline
    flagged = briefs.flagged_keys(inputs)
    assert OTHER_DRAFT not in flagged and OTHER_LIVE in flagged           # the new draft is left out; work is not
    assert OTHER_DRAFT in briefs.flagged_keys(inputs, briefs.ATTENTION_BASELINE)   # the baseline would flag it
    appraised = [e.payload for e in m.body.journal.replay("mission.appraised")
                 if e.payload["mission_id"] == "m:brief-other"]
    assert appraised and appraised[-1]["verdict"] == "VERIFIED", appraised

    # The founder labels this brief: the draft is noise, the failing pull request is wanted.
    m.label(action, noise=[OTHER_DRAFT])
    case = next(c for c in improvement.labelled_cases(m.body.journal, m.body.ledger)
                if c["brief_event_id"] == action.event_id)
    assert set(case["truth"]) == flagged
    assert improvement.errors(retained["policy"], case) == 0
    assert improvement.errors(briefs.ATTENTION_BASELINE, case) == 1
    m.body.close()
