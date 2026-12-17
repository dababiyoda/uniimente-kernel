"""Mission J, gaps G1 and G3: retained learning is measured against what it replaced, on later and identical tasks.

G1. Before: once a change was retained, GREG compared it with the policy it replaced only when it lost, and wrote
nothing otherwise, so a winning change left no durable per-task record of its gain. Now every later case is
recorded as ``improvement.monitored`` with both arms' errors, win or lose, and the record replays after a restart.

G3. An ablation of the IDENTICAL task: the GREG home is copied before any learning (A) and after retention (B), and
the same founder-signed one-off brief runs on a Body opened from each copy, with the same fixture inputs and the
same clock. The receipted inputs differ only in the learned field; the score difference equals the retained gain;
a founder-signed revert on B removes the gain.

The founder key is a per-test key (real Ed25519, not Alfonso's); GitHub is an in-process fixture.
"""
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

from greg import briefs, improvement
from greg.body import Body, Layout
from greg.templates import engineering_brief
from tests.greg_fixtures import Clock, drop, signed
from tests.unit.test_greg_briefs import _run, github, repo  # noqa: F401 (fixtures)
from tests.unit.test_greg_improvement_attacks import Evidence, big_repo, restart
from tests.unit.test_greg_learning_gate import DRAFT, Morning

FIXED_NOW = datetime(2026, 12, 15, 9, 0, tzinfo=UTC)


def monitored(m, candidate_id):
    return [e for e in m.body.journal.replay("improvement.monitored") if e.payload["candidate_id"] == candidate_id]


# -- G1: the winning-direction paired counterfactual, recorded on every later case ---------------------------------

def test_a_retained_attention_change_is_recorded_beating_what_it_replaced_on_every_later_brief(tmp_path, repo, github):
    m = Morning(tmp_path, repo)
    action, _ = m.brief()
    m.label(action, noise=[DRAFT])
    for _ in range(3):
        action, _ = m.brief()
        m.label(action, noise=[DRAFT])
    retained = m.events("improvement.retained")[0]
    since = retained["decided_after_seq"]

    for _ in range(3):                                       # later briefs, after the change was kept
        action, output = m.brief()
        assert output["inputs"]["attention_policy"] == retained["policy"]
        m.label(action, noise=[DRAFT])
    later = [c for c in improvement.labelled_cases(m.body.journal, m.body.ledger) if c["brief_seq"] > since]
    assert len(later) == 3
    for case in later:
        assert improvement.errors(retained["policy"], case) == 0 < improvement.errors(retained["replaces"], case) == 1
    assert not m.events("improvement.reverted")

    records = monitored(m, retained["candidate_id"])
    assert sorted(e.payload["case_id"] for e in records) == sorted(c["case_id"] for c in later)
    assert all(e.payload["errors"] == {"retained": 0, "restored": 1} for e in records)
    ids = sorted(e.event_id for e in records)

    m.body.close()                                           # the record survives the process
    m.body = Body(m.home, clock=m.clock).open()
    m.body.boot()
    m.body.tick()
    assert sorted(e.event_id for e in monitored(m, retained["candidate_id"])) == ids
    m.body.close()


def test_a_retained_ready_first_order_is_recorded_beating_api_order_on_every_later_brief(tmp_path, repo, monkeypatch):
    fetch, _ = big_repo()
    monkeypatch.setattr(briefs, "FETCH", fetch)
    m = Evidence(tmp_path, repo)
    action, _ = m.brief()
    m.claim(action, ["acme/big#99"], regression="the brief hid a failing ready pull request")
    for _ in range(3):
        m.brief()
    retained = [d for d in m.events("improvement.retained") if d["lever"] == "brief.acquisition"][0]
    restart(m)

    replaced_id = "replaced:" + retained["candidate_id"]
    for _ in range(3):
        _, output = m.brief()
        github_in, shadow = output["inputs"]["github"], output["shadow"]
        assert shadow["truth_complete"] and replaced_id in shadow["shadows"]
        kept = improvement.truth_metrics(github_in, shadow["truth"])
        replaced = improvement.truth_metrics(shadow["shadows"][replaced_id], shadow["truth"])
        assert kept["missed_failing_ready"] == 0                           # #99 is caught
        assert replaced["missed_failing_ready"] + replaced["unknown_ready_checks"] >= 1   # missed or never read
        assert kept["api_calls"] == replaced["api_calls"] == 11            # no gain bought with calls
        assert improvement.evidence_score(kept) < improvement.evidence_score(replaced)
    m.body.tick()                                                          # learning reads the third brief
    assert not [d for d in m.events("improvement.reverted") if d["lever"] == "brief.acquisition"]

    records = monitored(m, retained["candidate_id"])
    assert len(records) == 3
    for e in records:
        assert e.payload["errors"]["retained"] < e.payload["errors"]["restored"]
        assert e.payload["api_calls"] == {"retained": 11, "restored": 11}
    ids = sorted(e.event_id for e in records)
    restart(m)
    assert sorted(e.event_id for e in monitored(m, retained["candidate_id"])) == ids
    m.body.close()


# -- G3: the identical task with and without the retained mechanism ------------------------------------------------

def _clear_briefs(home):
    """Move earlier briefs out of the delivery folder, so the one-off brief is due and is written afresh."""
    folder = Layout(home).home / "deliveries" / "briefs"
    kept = Layout(home).home / "earlier-briefs"
    kept.mkdir(exist_ok=True)
    for path in sorted(folder.glob("*.md")) if folder.exists() else []:
        path.rename(kept / path.name)


def _one_off(home, key, body_id, clock, repo_path, mission_id):
    """The same founder-signed one-off brief, on whichever home it is given; returns its receipted output."""
    spec = {**engineering_brief(local={"kernel": str(repo_path)}, github=["acme/kernel", "acme/organ"],
                                horizon_days=10), "mission_id": mission_id}
    with Body(home, clock=clock) as body:
        body.boot()
        _run(body, clock, 4)                               # the standing daily mission settles first
        _clear_briefs(home)                                  # the one-off brief is due
        drop(home, signed(key, body_id, "MISSION", spec, now=clock.now))
        _run(body, clock)
        body.engine.book.rebuild()
        request = next(r for r in body.engine.book.open_requests() if r["mission_id"] == mission_id)
        drop(home, signed(key, body_id, "DECISION", {"request_id": request["request_id"], "answer": "approve"},
                          now=clock.now))
        _run(body, clock, 4)
        assert [e for e in body.journal.replay("mission.achieved") if e.payload["mission_id"] == mission_id]
        action = [e for e in body.journal.replay("mission.action")
                  if e.payload["mission_id"] == mission_id and e.payload["status"] == "DONE"][-1]
        return body.ledger.find(action.payload["receipt"]).payload["result"]["output"]


def _snapshot(m, path):
    """A self-contained copy of the home: its delivery root is rebased so the two arms never share a folder."""
    shutil.copytree(m.home, path, symlinks=True)
    config = path / "body.json"
    data = json.loads(config.read_text())
    assert data["deliver_root"] == str(Path(m.home) / "deliveries")
    data["deliver_root"] = str(path / "deliveries")
    config.write_text(json.dumps(data, indent=2))
    return path


def test_the_identical_brief_with_and_without_the_retained_attention_change_and_after_a_revert(
        tmp_path, repo, github, monkeypatch):
    m = Morning(tmp_path, repo)
    snapshot_a = _snapshot(m, tmp_path / "A")                          # before any brief or label
    action, _ = m.brief()
    m.label(action, noise=[DRAFT])
    for _ in range(3):
        action, _ = m.brief()
        m.label(action, noise=[DRAFT])
    retained_event = m.body.journal.replay("improvement.retained")[0]
    retained = retained_event.payload
    gain_per_case = (retained["errors"]["current"] - retained["errors"]["candidate"]) / 3
    m.body.close()
    snapshot_b = _snapshot(m, tmp_path / "B")

    monkeypatch.setattr(briefs, "NOW", lambda: FIXED_NOW)              # the same clock for both arms
    a = _one_off(snapshot_a, m.key, m.body_id, Clock(), repo, "m:ablation")
    b = _one_off(snapshot_b, m.key, m.body_id, Clock(), repo, "m:ablation")

    assert "attention_policy" not in a["inputs"] and b["inputs"]["attention_policy"] == retained["policy"]
    assert {k: v for k, v in b["inputs"].items() if k != "attention_policy"} == a["inputs"]   # only that differs

    truth = sorted(briefs.flagged_keys(a["inputs"]) - {DRAFT})             # the founder's label: drafts are noise
    def score(output):
        return improvement.errors(briefs.attention_policy(output["inputs"]), {"inputs": output["inputs"], "truth": truth})
    assert score(a) - score(b) == gain_per_case == 1

    # A founder-signed revert on B, then the identical task again: the gain is gone.
    with Body(snapshot_b, clock=Clock()) as body:
        body.boot()
        drop(snapshot_b, signed(m.key, m.body_id, "CRITIQUE", {
            "target_event_id": retained_event.event_id, "verdict": "reject", "evidence_type": "founder_judgment",
            "text": "revert: drafts matter to me again"}, now=Clock().now))
        body.tick()
        assert [e.payload["candidate_id"] for e in body.journal.replay("improvement.reverted")] == \
            [retained["candidate_id"]]
    reverted = _one_off(snapshot_b, m.key, m.body_id, Clock(), repo, "m:ablation-after-revert")
    assert "attention_policy" not in reverted["inputs"] and reverted["inputs"] == a["inputs"]
    assert score(reverted) - score(a) == 0


def test_the_identical_brief_with_and_without_the_retained_ready_first_order_and_after_a_revert(
        tmp_path, repo, monkeypatch):
    fetch, _ = big_repo()
    monkeypatch.setattr(briefs, "FETCH", fetch)
    m = Evidence(tmp_path, repo)
    snapshot_a = _snapshot(m, tmp_path / "A")
    action, _ = m.brief()
    m.claim(action, ["acme/big#99"], regression="the brief hid a failing ready pull request")
    for _ in range(3):
        m.brief()
    retained_event = [e for e in m.body.journal.replay("improvement.retained")
                      if e.payload["lever"] == "brief.acquisition"][0]
    retained = retained_event.payload
    gain_per_case = (retained["errors"]["current"] - retained["errors"]["candidate"]) // 3
    m.body.close()
    snapshot_b = _snapshot(m, tmp_path / "B")

    def one_off(home, mid):
        spec = {**engineering_brief(local={"kernel": str(repo)}, github=["acme/big"], horizon_days=10),
                "mission_id": mid}
        clock = Clock()
        with Body(home, clock=clock) as body:
            body.boot()
            _run(body, clock, 4)
            _clear_briefs(home)
            drop(home, signed(m.key, m.body_id, "MISSION", spec, now=clock.now))
            _run(body, clock)
            body.engine.book.rebuild()
            request = next(r for r in body.engine.book.open_requests() if r["mission_id"] == mid)
            drop(home, signed(m.key, m.body_id, "DECISION", {"request_id": request["request_id"],
                                                             "answer": "approve"}, now=clock.now))
            _run(body, clock, 4)
            action = [e for e in body.journal.replay("mission.action")
                      if e.payload["mission_id"] == mid and e.payload["status"] == "DONE"][-1]
            return body.ledger.find(action.payload["receipt"]).payload["result"]["output"]

    monkeypatch.setattr(briefs, "NOW", lambda: FIXED_NOW)
    a, b = one_off(snapshot_a, "m:ablation"), one_off(snapshot_b, "m:ablation")
    gh_a, gh_b = a["inputs"]["github"], b["inputs"]["github"]
    assert "check_order" not in gh_a and gh_b["check_order"] == "ready_first"
    assert {k: v for k, v in a["inputs"].items() if k != "github"} == \
        {k: v for k, v in b["inputs"].items() if k != "github"}
    assert [p["number"] for p in gh_a["repos"]["acme/big"]["pulls"]] == \
        [p["number"] for p in gh_b["repos"]["acme/big"]["pulls"]]               # the same pull requests

    # Ground truth for both arms: an exhaustive, independent read of every ready pull request's checks.
    truth = briefs.shadow_gather(gh_a, [], token=None)["truth"]
    score_a = improvement.evidence_score(improvement.truth_metrics(gh_a, truth))
    score_b = improvement.evidence_score(improvement.truth_metrics(gh_b, truth))
    assert gh_a["api_calls"] == gh_b["api_calls"] == 11
    assert score_a - score_b == gain_per_case == 2

    with Body(snapshot_b, clock=Clock()) as body:
        body.boot()
        drop(snapshot_b, signed(m.key, m.body_id, "CRITIQUE", {
            "target_event_id": retained_event.event_id, "verdict": "reject", "evidence_type": "founder_judgment",
            "text": "revert: fetch in API order again"}, now=Clock().now))
        body.tick()
    reverted = one_off(snapshot_b, "m:ablation-after-revert")
    gh_r = reverted["inputs"]["github"]
    assert "check_order" not in gh_r
    assert improvement.evidence_score(improvement.truth_metrics(gh_r, truth)) == score_a     # the gain is gone
