"""Mission J at the real-process tier: learning retained in one Body process is used and scored in the next.

The J1 evidence-acquisition path of tests/unit/test_greg_improvement_attacks.py, driven on a running Body
process instead of an in-process Body with a test clock. The driver runs ``Body(home).run(...)``, the loop
``greg run`` runs, on the real clock, with only GitHub replaced by the in-process fixture ``big_repo`` (ten
drafts that use the whole check budget in API order, then the ready pull request acme/big#99 whose check fails).

1. Four founder-signed one-off brief missions run in the process. After the first, a founder-signed CRITIQUE
   claims the brief missed acme/big#99; the engine verifies the claim by its own observation, proposes
   ready-first check fetching, and retains it only after it wins on the three later, held-out briefs.
2. The process is SIGKILLed: nothing is closed or flushed.
3. A new process starts from the GREG home alone, and a fifth signed brief mission runs in it. That later brief
   uses the retained policy and is scored against the paired counterfactual the same action records: the
   policy it replaced (``replaced:<candidate_id>``), over the SAME pull request lists, against the same
   independent exhaustive observation. The retained arm catches the failing ready PR; the replaced arm misses
   it; both stay at the identical ceiling of 11 API calls. The separate-process appraiser verifies the brief.

The founder key is a per-test Ed25519 key, not Alfonso's. GitHub is a fixture; the founder's claim is scripted.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
import signal
import subprocess
import sys
import time

from greg import briefs, improvement
from greg.body import Body, Layout, observe
from greg.templates import engineering_brief
from tests.greg_fixtures import make_body, signed
from tests.unit.test_greg_briefs import repo  # noqa: F401  (pytest fixture: a local git checkout under data/)

ROOT = Path(__file__).resolve().parents[2]
ENV = {**os.environ, "PYTHONPATH": str(ROOT), "GREG_FOUNDER_PASSPHRASE": ""}
ACTOR = "spiffe://uniimente.internal/greg/learning-process-test"

# The loop `greg run` runs (greg.cli: Body(home).run(tick_seconds=...)), with GitHub as the big_repo fixture.
DRIVER = '''
import sys
from greg import briefs
from greg.body import Body
from tests.unit.test_greg_improvement_attacks import big_repo
briefs.FETCH = big_repo()[0]
sys.exit(Body(sys.argv[1]).run(tick_seconds=0.1))
'''


def start(tmp_path: Path, home: Path) -> subprocess.Popen:
    driver = tmp_path / "driver.py"
    driver.write_text(DRIVER)
    return subprocess.Popen([sys.executable, str(driver), str(home)], cwd=ROOT, env=ENV,
                            stdout=(tmp_path / "body.log").open("a"), stderr=subprocess.STDOUT)


def events(home: Path, kind: str) -> list:
    with observe(home, actor=ACTOR) as journal:
        return list(journal.replay(kind))


def wait_for(predicate, *, timeout=120, what="condition"):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            value = predicate()
        except (FileNotFoundError, json.JSONDecodeError, ValueError, KeyError):
            value = None
        if value:
            return value
        time.sleep(0.2)
    raise AssertionError(f"timed out waiting for {what}")


def submit(home: Path, envelope: dict) -> None:
    """Into the inbox atomically, so the running Body never reads half a command."""
    inbox = Path(home) / "inbox"
    temporary = inbox / f".{envelope['nonce']}.tmp"
    temporary.write_text(json.dumps(envelope))
    temporary.rename(inbox / f"{envelope['nonce']}.json")


class World:
    def __init__(self, tmp_path, repo_path):
        self.home, self.key, self.body_id, _ = make_body(tmp_path)
        self.repo = repo_path

    def brief(self, n: int):
        """One new founder-signed bounded brief mission; returns its DONE action event and the brief's output."""
        for path in (Layout(self.home).home / "deliveries" / "briefs").glob("*.md"):
            aged = (datetime.now(timezone.utc) - timedelta(hours=13)).timestamp()   # stale for a one-off (12h)
            os.utime(path, (aged, aged))
        spec = engineering_brief(local={"kernel": str(self.repo)}, github=["acme/big"], preauthorize_delivery=True,
                                 today=f"j-{n}")
        submit(self.home, signed(self.key, self.body_id, "MISSION", spec))
        mid = spec["mission_id"]
        action = wait_for(lambda: [e for e in events(self.home, "mission.action")
                                   if e.payload["mission_id"] == mid and e.payload["status"] == "DONE"],
                          what=f"brief {n}")[0]
        with observe(self.home, actor=ACTOR) as journal:      # a reader: the running process is the one writer
            output = journal.ledger.find(action.payload["receipt"]).payload["result"]["output"]
        return mid, action, output

    def claim(self, action, refs):
        submit(self.home, signed(self.key, self.body_id, "CRITIQUE", {
            "target_event_id": action.event_id, "verdict": "reject", "evidence_type": "objective_failure",
            "text": "the brief missed a failing pull request", "failure_claim": {"missed_failing": refs},
            "regression": "the brief hid a failing ready pull request"}))


def test_learning_retained_in_a_killed_body_process_measurably_improves_a_later_brief(tmp_path, repo):
    w = World(tmp_path, repo)
    body = start(tmp_path, w.home)
    try:
        _, action, output = w.brief(1)
        assert output["inputs"]["github"]["repos"]["acme/big"]["pulls"][-1]["checks"] is None   # #99 never read
        w.claim(action, ["acme/big#99"])
        proposed = wait_for(lambda: [e.payload for e in events(w.home, "improvement.proposed")
                                     if e.payload["lever"] == "brief.acquisition"], what="the proposal")
        assert proposed[0]["policy"] == {"check_fetch_order": "ready_first"}
        for n in (2, 3, 4):                                   # three later, held-out briefs, production unchanged
            _, _, output = w.brief(n)
            assert "check_order" not in output["inputs"]["github"]
            assert output["shadow"]["truth_complete"] and output["shadow"]["truth"]["acme/big#99"]["failing"]
        retained = wait_for(lambda: [e.payload for e in events(w.home, "improvement.retained")
                                     if e.payload["lever"] == "brief.acquisition"], what="the retention")
        assert len(retained) == 1 and retained[0]["errors"] == {"current": 6, "candidate": 0}
        assert retained[0]["claim"]["verified"] and retained[0]["extra_call_cases"] == []
    finally:
        body.send_signal(signal.SIGKILL)                       # the process dies with nothing closed or flushed
        body.wait(timeout=30)
    assert body.returncode == -signal.SIGKILL, body.returncode
    candidate = retained[0]["candidate_id"]

    with observe(w.home, actor=ACTOR) as journal:               # rebuilt from the GREG home alone
        assert improvement.active_policy(journal, "brief.acquisition") == {"check_fetch_order": "ready_first"}

    body = start(tmp_path, w.home)                       # a new Body process
    try:
        mid, action, output = w.brief(5)
        verdict = wait_for(lambda: [e.payload for e in events(w.home, "mission.appraised")
                                    if e.payload["mission_id"] == mid], what="the independent appraisal")[-1]
    finally:
        body.send_signal(signal.SIGTERM)
        try:
            body.wait(timeout=30)
        except subprocess.TimeoutExpired:
            body.kill()
            body.wait(timeout=10)

    production = output["inputs"]["github"]
    assert production["check_order"] == "ready_first"           # the later task runs the retained policy
    assert "acme/big#99" in briefs.flagged_keys(output["inputs"])  # and the failing ready PR reaches Alfonso
    # The paired counterfactual on the SAME later task: the replaced policy over the same pull request lists,
    # scored against the same independent exhaustive observation, inside the same approved action.
    shadow = output["shadow"]
    assert shadow["truth_complete"] and shadow["truth"]["acme/big#99"]["failing"]
    replaced = shadow["shadows"]["replaced:" + candidate]
    retained_arm = improvement.truth_metrics(production, shadow["truth"])
    replaced_arm = improvement.truth_metrics(replaced, shadow["truth"])
    assert retained_arm == {"missed_failing_ready": 0, "unknown_ready_checks": 0, "api_calls": 11}
    assert replaced_arm == {"missed_failing_ready": 1, "unknown_ready_checks": 1, "api_calls": 11}
    assert improvement.evidence_score(retained_arm) < improvement.evidence_score(replaced_arm)
    ok, detail = briefs.verify_delivery(output, Layout(w.home).home / "deliveries")
    assert ok, detail
    assert verdict["verdict"] == "VERIFIED" and verdict["checks"]["deliveries_bound_to_evidence"] is True
    # the retention was not reverted by the later brief, and nothing was re-proposed after the restart
    assert not [e for e in events(w.home, "improvement.reverted")]
    assert len([e for e in events(w.home, "improvement.proposed") if e.payload["lever"] == "brief.acquisition"]) == 1
    with Body(w.home) as b:
        assert b.ledger.verify_chain()[0]
