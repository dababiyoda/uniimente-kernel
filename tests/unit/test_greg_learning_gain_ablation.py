"""Mission J, measured gain: a retained change wins on later tasks, and removing it removes the gain.

Acceptance gaps J.G1 and J.G3 (acceptance/missions.json, mission J).

G1, the winning-direction paired counterfactual after retention. Once a change is retained, every later
brief is still compared with the policy it replaced: the replaced acquisition runs as a shadow against the
same independent exhaustive observation, and a replaced attention policy is replayed on the brief's
receipted inputs. Each later case is scored for both arms and the comparison is kept as a read-only
``improvement.monitored`` record, which a restarted Body replays.

G3, the explicit ablation. The GREG home is copied before any learning (A) and after retention (B). The same
founder-signed one-off brief mission (identical envelope, identical fixture inputs, identical brief clock and
body clock) runs on a Body opened from each copy, and on a third copy of B after a founder-signed revert. The
receipted inputs differ only in the learned field; the scored difference equals the retained per-brief gain,
and the revert removes it.

The founder key is a per-test Ed25519 key, not Alfonso's. GitHub is an in-process fixture. Labels are scripted.
"""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil

from greg import briefs, improvement
from greg.body import Body, Layout
from greg.templates import engineering_brief
from tests.greg_fixtures import Clock, drop, signed
from tests.unit.test_greg_briefs import _brief_mission, _run, github, repo  # noqa: F401 (fixtures)
from tests.unit.test_greg_improvement_attacks import Evidence, big_repo, restart
from tests.unit.test_greg_learning_gate import DRAFT, Morning


def _monitored(m, cid=None):
    """The post-retention paired comparisons, read from the ledger itself (not through a helper)."""
    return [e.payload for e in m.body.journal.replay("improvement.monitored")
            if cid is None or e.payload["candidate_id"] == cid]


def _retained(m, lever):
    rows = [d for d in m.events("improvement.retained") if d["lever"] == lever]
    assert len(rows) == 1, rows
    return rows[0]


# -- G1: the paired counterfactual on later tasks, in the winning direction --------------------------------

def test_after_retention_every_later_brief_beats_the_replaced_acquisition_and_the_comparison_is_kept(
        tmp_path, repo, monkeypatch):
    fetch, _ = big_repo()
    monkeypatch.setattr(briefs, "FETCH", fetch)
    m = Evidence(tmp_path, repo)
    action, _ = m.brief()
    m.claim(action, ["acme/big#99"])
    for _ in range(3):                                                      # held out: the change is retained
        m.brief()
    retained = _retained(m, "brief.acquisition")
    cid = retained["candidate_id"]
    assert _monitored(m) == []                                             # nothing later yet

    restart(m)                                                              # the process dies
    later = []
    for _ in range(3):
        action, output = m.brief()
        later.append(action.event_id)
        shadow = output["shadow"]
        assert "replaced:" + cid in shadow["shadows"] and shadow["truth_complete"]
        production = improvement.truth_metrics(output["inputs"]["github"], shadow["truth"])
        replaced = improvement.truth_metrics(shadow["shadows"]["replaced:" + cid], shadow["truth"])
        assert shadow["truth"]["acme/big#99"]["failing"]
        assert production["missed_failing_ready"] == 0 and production["unknown_ready_checks"] == 0   # #99 caught
        assert replaced["missed_failing_ready"] == 1 and replaced["unknown_ready_checks"] == 1       # #99 missed
        assert production["api_calls"] == replaced["api_calls"] == 11       # the gain is not bought with calls
        assert improvement.evidence_score(production) < improvement.evidence_score(replaced)
    m.body.tick()

    kept = _monitored(m, cid)
    assert [k["brief_event_id"] for k in kept] == later                    # one durable record per later brief
    for k in kept:
        assert k["lever"] == "brief.acquisition" and k["read_only"] is True and k["authority_changed"] is False
        assert k["errors"] == {"retained": 0, "restored": 2} and k["gain"] == 2
        assert k["metrics"]["retained"]["api_calls"] == k["metrics"]["restored"]["api_calls"] == 11
    assert not m.events("improvement.reverted")
    assert improvement.active_policy(m.body.journal, "brief.acquisition") == {"check_fetch_order": "ready_first"}

    restart(m)                                                              # replayed from the ledger alone
    assert _monitored(m, cid) == kept
    m.body.tick()
    assert _monitored(m, cid) == kept                                      # idempotent: no duplicate records
    m.body.close()


def test_after_retention_every_later_brief_has_fewer_founder_corrections_than_the_replaced_attention(
        tmp_path, repo, github):
    m = Morning(tmp_path, repo)
    for _ in range(4):
        action, _ = m.brief()
        m.label(action, noise=[DRAFT])
    retained = _retained(m, "brief.attention")
    cid = retained["candidate_id"]

    restart(m)
    later = []
    for _ in range(3):
        action, output = m.brief()
        assert output["inputs"]["attention_policy"] == retained["policy"]
        m.label(action, noise=[DRAFT])                                      # the founder still calls the draft noise
        later.append(action.event_id)
    cases = [c for c in improvement.labelled_cases(m.body.journal, m.body.ledger)
             if c["brief_event_id"] in later]
    assert len(cases) == 3
    for case in cases:
        assert improvement.errors(retained["policy"], case) == 0 < improvement.errors(retained["replaces"], case) == 1
    assert not m.events("improvement.reverted")

    kept = _monitored(m, cid)
    assert [k["brief_event_id"] for k in kept] == later
    assert [k["case_id"] for k in kept] == [c["case_id"] for c in cases]
    assert all(k["errors"] == {"retained": 0, "restored": 1} and k["gain"] == 1 for k in kept)
    assert all(k["lever"] == "brief.attention" and "metrics" not in k for k in kept)

    restart(m)
    assert _monitored(m, cid) == kept
    m.body.close()


def test_a_losing_retained_change_is_monitored_and_still_reverted(tmp_path, repo, github):
    """The new record is read-only: the reversion rule reads the same cases and still fires on a loss."""
    m = Morning(tmp_path, repo)
    for _ in range(4):
        action, _ = m.brief()
        m.label(action, noise=[DRAFT])
    cid = _retained(m, "brief.attention")["candidate_id"]
    for _ in range(3):
        action, _ = m.brief()
        m.label(action, missed=[DRAFT])                                     # the draft mattered after all
    kept = _monitored(m, cid)
    assert [k["errors"] for k in kept] == [{"retained": 1, "restored": 0}] * 3 and all(k["gain"] == -1 for k in kept)
    reverted = m.events("improvement.reverted")
    assert len(reverted) == 1 and reverted[0]["errors"] == {"retained": 3, "restored": 0}
    assert improvement.active_policy(m.body.journal) == briefs.ATTENTION_BASELINE
    m.body.close()


# -- G3: the identical later task with and without the retained mechanism ----------------------------------

def _copy_home(home, dest):
    """Copy a closed Body's whole GREG home. The delivery root is configured as an absolute folder (by default
    ``<home>/deliveries``); the copy gets its own copied folder, so no arm reads or writes another arm's briefs."""
    shutil.copytree(home, dest, symlinks=True)
    config_path = dest / "body.json"
    config = json.loads(config_path.read_text())
    assert config["deliver_root"] == str((Path(home) / "deliveries").resolve())
    config["deliver_root"] = str((dest / "deliveries").resolve())
    config_path.write_text(json.dumps(config, indent=2))
    return dest


def _snapshot(m, dest):
    """Copy the whole GREG home while its Body is closed, then reopen the original."""
    m.body.close()
    _copy_home(m.home, dest)
    m.body = Body(m.home, clock=m.clock).open()
    m.body.boot()
    return dest


def _arm(home, at, envelopes):
    """Open a Body on a copied home at body time ``at``, deliver the signed envelopes, run the one-off brief."""
    for path in (Layout(home).home / "deliveries" / "briefs").glob("*.md"):
        aged = (datetime.now(timezone.utc) - timedelta(hours=13)).timestamp()   # stale for a one-off (12h),
        os.utime(path, (aged, aged))                                            # fresh for the daily (20h)
    clock = Clock(at)
    body = Body(home, clock=clock).open()
    body.boot()
    for envelope in envelopes[:-1]:                                             # a revert, before the mission
        drop(home, envelope)
        body.tick()
    drop(home, envelopes[-1])
    _run(body, clock, 4)
    mid = envelopes[-1]["body"]["mission_id"]
    actions = [e for e in body.journal.replay("mission.action")
               if e.payload["mission_id"] == mid and e.payload["status"] == "DONE"]
    appraisal = [e.payload for e in body.journal.replay("mission.appraised") if e.payload["mission_id"] == mid]
    assert len(actions) == 1 and appraisal and appraisal[-1]["verdict"] == "VERIFIED", (actions, appraisal)
    output = body.ledger.find(actions[0].payload["receipt"]).payload["result"]["output"]
    return body, actions[0], output


def _without(inputs, field):
    return {k: v for k, v in inputs.items() if k != field}


def _without_order(inputs):
    return {**inputs, "github": {k: v for k, v in inputs["github"].items() if k != "check_order"}}


def test_the_identical_later_brief_scores_better_only_with_the_retained_attention_and_a_revert_removes_it(
        tmp_path, repo, github, monkeypatch):
    m = Morning(tmp_path, repo)
    action, _ = m.brief()
    home_a = _snapshot(m, tmp_path / "A")                                      # before any learning
    m.label(action, noise=[DRAFT])
    for _ in range(3):
        action, _ = m.brief()
        m.label(action, noise=[DRAFT])
    retained = _retained(m, "brief.attention")
    per_brief_gain = (retained["errors"]["current"] - retained["errors"]["candidate"]) / len(retained["held_out"])
    assert per_brief_gain == 1
    retained_event = m.body.journal.replay("improvement.retained")[0]
    m.body.close()
    home_b = _copy_home(m.home, tmp_path / "B")                                 # after retention
    home_r = _copy_home(m.home, tmp_path / "B-reverted")

    at = m.clock.now + timedelta(hours=1)
    frozen = datetime.now(timezone.utc)
    monkeypatch.setattr(briefs, "NOW", lambda: frozen)                          # one brief clock for every arm
    spec = _brief_mission(repo, preauthorize_delivery=True, today="ablation", horizon_days=60)
    mission = signed(m.key, m.body_id, "MISSION", spec, now=at)                 # one envelope for every arm
    revert = signed(m.key, m.body_id, "CRITIQUE", {
        "target_event_id": retained_event.event_id, "verdict": "reject", "evidence_type": "founder_judgment",
        "text": "revert: drafts matter to me again"}, now=at)

    arms = {}
    for name, home, envelopes in (("A", home_a, [mission]), ("B", home_b, [mission]),
                                  ("B-reverted", home_r, [revert, mission])):
        body, brief_action, output = _arm(home, at, envelopes)
        drop(home, signed(m.key, m.body_id, "CRITIQUE", {                      # the founder's label for this brief
            "target_event_id": brief_action.event_id, "verdict": "note", "evidence_type": "founder_judgment",
            "text": "morning review", "attention": {"missed": [], "noise": [DRAFT]}}, now=at))
        body.tick()
        case = next(c for c in improvement.labelled_cases(body.journal, body.ledger)
                    if c["brief_event_id"] == brief_action.event_id)
        arms[name] = {"output": output, "errors": improvement.errors(case["delivered_policy"], case),
                      "policy": improvement.active_policy(body.journal)}
        body.close()

    a, b, r = arms["A"]["output"]["inputs"], arms["B"]["output"]["inputs"], arms["B-reverted"]["output"]["inputs"]
    assert "attention_policy" not in a and "attention_policy" not in r
    assert b["attention_policy"] == retained["policy"]
    assert _without(b, "attention_policy") == a == r                            # nothing else differs
    assert DRAFT in briefs.flagged_keys(a) and DRAFT not in briefs.flagged_keys(b) and DRAFT in briefs.flagged_keys(r)
    assert arms["A"]["errors"] == 1 and arms["B"]["errors"] == 0
    assert arms["A"]["errors"] - arms["B"]["errors"] == per_brief_gain         # the gain is the retained gain
    assert arms["B-reverted"]["errors"] == arms["A"]["errors"]                  # and reverting removes it
    assert arms["B-reverted"]["policy"] == briefs.ATTENTION_BASELINE


def test_the_identical_later_brief_catches_the_failure_only_with_the_retained_acquisition_and_a_revert_removes_it(
        tmp_path, repo, monkeypatch):
    fetch, _ = big_repo()
    monkeypatch.setattr(briefs, "FETCH", fetch)
    m = Evidence(tmp_path, repo)
    action, _ = m.brief()
    home_a = _snapshot(m, tmp_path / "A")                                      # before any learning
    m.claim(action, ["acme/big#99"])
    for _ in range(3):
        m.brief()
    retained = _retained(m, "brief.acquisition")
    per_brief_gain = (retained["errors"]["current"] - retained["errors"]["candidate"]) / len(retained["held_out"])
    assert per_brief_gain == 2
    retained_event = next(e for e in m.body.journal.replay("improvement.retained")
                          if e.payload["candidate_id"] == retained["candidate_id"])
    m.body.close()
    home_b = _copy_home(m.home, tmp_path / "B")
    home_r = _copy_home(m.home, tmp_path / "B-reverted")

    at = m.clock.now + timedelta(hours=1)
    frozen = datetime.now(timezone.utc)
    monkeypatch.setattr(briefs, "NOW", lambda: frozen)
    spec = engineering_brief(local={"kernel": str(repo)}, github=["acme/big"], preauthorize_delivery=True,
                             today="ablation", horizon_days=60)
    mission = signed(m.key, m.body_id, "MISSION", spec, now=at)
    revert = signed(m.key, m.body_id, "CRITIQUE", {
        "target_event_id": retained_event.event_id, "verdict": "reject", "evidence_type": "founder_judgment",
        "text": "revert: fetch checks in API order again"}, now=at)

    outputs = {}
    for name, home, envelopes in (("A", home_a, [mission]), ("B", home_b, [mission]),
                                  ("B-reverted", home_r, [revert, mission])):
        body, _, output = _arm(home, at, envelopes)
        outputs[name] = output
        if name == "B-reverted":
            assert improvement.active_policy(body.journal, "brief.acquisition") == briefs.ACQUISITION_BASELINE
        body.close()

    # ground truth: B still monitors the replaced policy, so its brief carries the exhaustive observation
    truth = outputs["B"]["shadow"]["truth"]
    assert outputs["B"]["shadow"]["truth_complete"] and truth["acme/big#99"]["failing"]
    a, b, r = (outputs[n]["inputs"] for n in ("A", "B", "B-reverted"))
    assert "check_order" not in a["github"] and "check_order" not in r["github"]
    assert b["github"]["check_order"] == "ready_first"
    # the acquisition itself is the mechanism: B read #99's checks where A and the reverted B did not
    assert a == r and _without_order(b)["generated_at"] == a["generated_at"]
    assert _without(_without_order(b), "github") == _without(a, "github")
    assert set(b["github"]["repos"]) == set(a["github"]["repos"]) == {"acme/big"}
    assert [p["number"] for p in b["github"]["repos"]["acme/big"]["pulls"]] == \
           [p["number"] for p in a["github"]["repos"]["acme/big"]["pulls"]]

    score = {n: improvement.truth_metrics(outputs[n]["inputs"]["github"], truth) for n in outputs}
    assert score["A"]["api_calls"] == score["B"]["api_calls"] == score["B-reverted"]["api_calls"] == 11
    assert improvement.evidence_score(score["A"]) == 2 and improvement.evidence_score(score["B"]) == 0
    assert improvement.evidence_score(score["A"]) - improvement.evidence_score(score["B"]) == per_brief_gain
    assert improvement.evidence_score(score["B-reverted"]) == improvement.evidence_score(score["A"])
    assert "acme/big#99" in briefs.flagged_keys(b) and "acme/big#99" not in briefs.flagged_keys(a)
    assert "acme/big#99" not in briefs.flagged_keys(r)
