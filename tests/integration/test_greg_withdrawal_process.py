"""Mission K at the real-process tier: authority the founder withdraws while a Body works is not used again.

Directive 2026-10-13 section 33, Mission K: "Suspend, revoke, and terminate within the existing authority contract.
Attempt recovery and replay. Verify that revoked authority is not restored by restart or another worker." These are
the clauses the coverage audit of 2026-10-15 found shown only in process:

* K1: a BODY_STOP that arrives in the middle of a turn admits no further dispatch in that turn;
* K1, K2: a goal never resumes a mission the founder paused, and a revoked goal pulls nothing, after a restart too;
* K2: a grant revoked after its issue acts on nothing;
* K2, K6: a function withdrawn while its worker runs ends that worker, and no other mission's worker gets it, now or
  after a restart;
* K3: a founder stop ends the Body's running worker with the Body.

Each Body is its own OS process running the canonical loop (``greg run``, or a driver around ``Body.run`` that adds
one scripted worker provider, one pause between two missions of a turn, or the revocation of a grant). A grant is
single-action and spent at its dispatch (greg/authority.py), so no founder command names one: the driver revokes it in
the only interval it exists unused, between its issue and the Gate. Keys are per-test Ed25519 keys; the worker is a scripted double.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

import pytest

from greg.body import ingest_external
from tests.greg_fixtures import drop, host_worker_confinement, make_body, mission, note_check, signed, workspace, \
    write_strategy
from tests.integration import test_greg_goal_gravity_process as goals
from tests.integration import test_greg_worker_midflight_kill as work
from tests.integration.test_greg_body_pause_process import events, stop, wait_for
from tests.unit.test_greg_goal_gravity import GOAL, MID

ROOT = Path(__file__).resolve().parents[2]
linux_only = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads worker processes from /proc")

# Body.run with one addition: after the first mission step of the run it says so and waits for the test, so a signed
# STOP can be dropped into the inbox between two missions of one turn (a forced point, not a race).
BETWEEN_STEPS = '''
import sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from greg.missions import MissionEngine
from greg.body import Body
home, marks, step = Path(sys.argv[2]), Path(sys.argv[3]), MissionEngine._step


def step_then_wait(self, m, now):
    result = step(self, m, now)
    if not (marks / "stepped").exists():
        (marks / "stepped").write_text(m.mission_id)
        while not (marks / "go").exists():
            time.sleep(0.02)
    return result


MissionEngine._step = step_then_wait
sys.exit(Body(home).run(tick_seconds=0.1))
'''


def writes(home: Path, mid: str, priority: int) -> dict:
    return mission(mid, checks=[note_check("n", workspace(home, mid) / "n.txt", mid)],
                   strategies=[write_strategy("w", "n.txt", mid, ["n"])], capabilities=["fs.read", "fs.write"],
                   priority=priority)


def test_a_signed_stop_in_the_middle_of_a_turn_admits_no_further_dispatch(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    driver, marks = tmp_path / "driver.py", tmp_path / "marks"
    driver.write_text(BETWEEN_STEPS)
    marks.mkdir()
    for name, mid, priority in (("a", "m:first", 90), ("b", "m:second", 10)):
        drop(home, signed(key, body_id, "MISSION", writes(home, mid, priority)), f"{name}.json")
    body = subprocess.Popen([sys.executable, str(driver), str(ROOT), str(home), str(marks)], cwd=ROOT,
                            env={**os.environ, "PYTHONPATH": str(ROOT)}, stdout=(tmp_path / "log").open("a"),
                            stderr=subprocess.STDOUT)
    try:
        wait_for((marks / "stepped").exists, what="the first mission's step", timeout=40)
        assert (marks / "stepped").read_text() == "m:first"
        drop(home, signed(key, body_id, "BODY_STOP", {}), "c-stop.json")
        (marks / "go").touch()
        assert body.wait(timeout=40) == 0
    finally:
        stop(body, signal.SIGKILL)
    assert [a["mission_id"] for a in events(home, "mission.action") if a["status"] == "DONE"] == ["m:first"]
    assert not (workspace(home, "m:second") / "n.txt").exists()
    assert [e for e in events(home, "mission.dispatching") if e["mission_id"] == "m:second"] == []


# Body.run with one addition: every grant issued for a write of m:first is revoked before the Gate is asked to use it.
REVOKES_GRANTS = '''
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from greg.body import Body
from policy.consequence_gate import ConsequenceGate
run = ConsequenceGate.run


def revoke_then_run(self, proposal, *args, **kw):
    if proposal.objective == "m:first" and proposal.requested_capability == "fs.write":
        self.grants.revoke(kw["standing_grant"]["grant_id"], reason="withdrawn", revoker="test")
    return run(self, proposal, *args, **kw)


ConsequenceGate.run = revoke_then_run
sys.exit(Body(Path(sys.argv[2])).run(tick_seconds=0.1))
'''


def test_a_grant_revoked_after_its_issue_acts_on_nothing(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    driver = tmp_path / "driver.py"
    driver.write_text(REVOKES_GRANTS)
    for name, mid, priority in (("a", "m:first", 90), ("b", "m:second", 10)):
        drop(home, signed(key, body_id, "MISSION", writes(home, mid, priority)), f"{name}.json")
    body = subprocess.Popen([sys.executable, str(driver), str(ROOT), str(home)], cwd=ROOT,
                            env={**os.environ, "PYTHONPATH": str(ROOT)}, stdout=(tmp_path / "log").open("a"),
                            stderr=subprocess.STDOUT)
    acted = lambda mid, status: [a for a in events(home, "mission.action")
                                 if a["mission_id"] == mid and a["status"] == status]
    try:
        wait_for(lambda: acted("m:first", "REFUSED") and acted("m:second", "DONE"), what="both writes", timeout=40)
        goals.settled(home, body, 10, what="ten quiet turns")
    finally:
        stop(body)
    assert acted("m:first", "DONE") == [] and not (workspace(home, "m:first") / "n.txt").exists()
    assert all("revoked" in " ".join(a["reasons"]) for a in acted("m:first", "REFUSED"))
    assert (workspace(home, "m:second") / "n.txt").exists()                      # a grant left alone does act


def test_a_goal_neither_resumes_a_paused_mission_nor_pulls_once_revoked(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    ws, log = workspace(home, MID), tmp_path / "body.log"

    def running(what, until, *commands):
        """One start of the Body: drop the signed commands, wait for ``until``, let ten quiet turns pass, stop."""
        for n, (kind, payload) in enumerate(commands):
            drop(home, signed(key, body_id, kind, payload), f"{time.time_ns()}-{n}.json")
        body = subprocess.Popen([sys.executable, "-m", "greg", "--home", str(home), "run", "--tick-seconds", "0.1"],
                                cwd=ROOT, env={**os.environ, "PYTHONPATH": str(ROOT)}, stdout=log.open("a"),
                                stderr=subprocess.STDOUT)
        try:
            wait_for(until, what=what, timeout=60)
            goals.settled(home, body, 10, what=what)
        finally:
            stop(body)

    def broken():
        """The trigger the goal exists for, while the Body is stopped (one ledger writer)."""
        (ws / "c.txt").write_text("damaged")
        ingest_external(home, source="feed://ops", content=f"c.txt looks broken ({time.time_ns()})", channel="ops")

    running("the first repair", lambda: (ws / "c.txt").read_text() == "ok",
            ("MISSION", goals.mission_spec(ws)), ("GOAL", GOAL()))
    [goal] = [r["goal"] for r in goals.records(home, goals.GoalRegistry.AUTHORIZED_RECORD)]
    broken()
    running("the repair the evidence pulled", lambda: (ws / "c.txt").read_text() == "ok")     # the goal does pull

    pulls, boots = goals.pulls(home), len(events(home, "body.booted"))
    running("the pause", lambda: events(home, "mission.lifecycle"),
            ("LIFECYCLE", {"mission_id": MID, "state": "PAUSED", "reason": "hold"}))
    broken()
    running("a restart with the mission paused", lambda: len(events(home, "body.booted")) == boots + 2)
    assert (ws / "c.txt").read_text() == "damaged" and goals.pulls(home) == pulls

    # A pause also ends the pull that was pending (test_a_founder_pause_of_the_mission_ends_its_pending_pull). When the
    # evidence from the pause itself is weighed is the resume's matter; here it is enough that new evidence pulls again.
    running("the resume", lambda: len(events(home, "mission.lifecycle")) == 2,
            ("LIFECYCLE", {"mission_id": MID, "state": "ACTIVE", "reason": "go on"}))
    broken()
    running("the repair once the founder resumed it", lambda: (ws / "c.txt").read_text() == "ok")
    running("the revoke", lambda: [e for e in events(home, "command.accepted") if e["kind"] == "GOAL_CONTROL"],
            ("GOAL_CONTROL", {"goal_id": goal["goal_id"], "kind": "revoke", "value": True, "reason": "no longer wanted"}))
    pulls, boots = goals.pulls(home), len(events(home, "body.booted"))
    broken()
    running("a restart with the goal revoked", lambda: len(events(home, "body.booted")) == boots + 1)
    assert (ws / "c.txt").read_text() == "damaged" and goals.pulls(home) == pulls
    assert events(home, "command.rejected") == []


def order_for(repo: Path, mid: str, order: str) -> dict:
    """The worker test's mission under another id and WorkOrder."""
    text = json.dumps(work.spec(repo)).replace(work.MID, mid).replace(work.ORDER, order)
    return json.loads(text)


@pytest.fixture
def worker_running(tmp_path, monkeypatch):
    """A Body whose one scripted worker is running, seen in /proc: (home, sign, repo, body, calls, worker_is_alive)."""
    # The worker outlives every wait below, so only the withdrawal can end it in time (its order's own limit is 60 s).
    lasting = work.WORKER.replace("time.sleep(30)", "time.sleep(600)")
    assert lasting != work.WORKER
    monkeypatch.setattr(work, "WORKER", lasting)
    data = tmp_path / "data"
    data.mkdir()
    repo = work.make_repo(data)
    home, key, body_id, _ = make_body(tmp_path, read_roots=[data], worker_confinement=host_worker_confinement())
    calls = tmp_path / "calls"

    def sign(kind, payload, name):
        drop(home, signed(key, body_id, kind, payload), name)

    sign("MISSION", order_for(repo, "m:one", "order-one"), "a-one.json")
    body = work.start(tmp_path, home, calls, "hang")
    pid = born = None
    try:
        [pid] = work.wait_for(lambda: work.worker_processes(body.pid), what="the worker process")
        born = work._stat(pid)[19]
        yield home, sign, repo, body, calls, lambda: work.alive(pid, born)
    finally:
        stop(body, signal.SIGKILL)
        if pid and born and work.alive(pid, born):
            os.kill(pid, signal.SIGKILL)


@linux_only
def test_a_founder_stop_ends_the_running_worker_with_the_body(worker_running, tmp_path):
    home, sign, repo, body, calls, worker_is_alive = worker_running
    assert worker_is_alive()
    sign("BODY_STOP", {}, "b-stop.json")
    assert body.wait(timeout=30) == 0
    wait_for(lambda: not worker_is_alive(), timeout=5, what="the worker ending with its Body")
    assert (home / "STOP").exists()
    sign("MISSION", order_for(repo, "m:two", "order-two"), "c-two.json")
    again = work.start(tmp_path, home, calls, "normal")
    try:
        assert again.wait(timeout=40) == 0
    finally:
        stop(again, signal.SIGKILL)
    assert len(calls.read_text().split()) == 1                       # no worker after the stop, restart included


@linux_only
def test_a_function_withdrawn_from_a_running_worker_reaches_no_other_worker(worker_running, tmp_path):
    home, sign, repo, body, calls, worker_is_alive = worker_running
    assert worker_is_alive()
    sign("CAPABILITY_DETACH", {"capability_id": "worker.commission"}, "b-detach.json")
    wait_for(lambda: not worker_is_alive(), timeout=30, what="the withdrawn worker ending")
    assert body.poll() is None                                        # the Body itself keeps running
    [cut] = wait_for(lambda: events(home, "mission.dispatch_interrupted"), what="the recorded interruption")
    assert cut["mission_id"] == "m:one" and cut["capability"] == "worker.commission"

    sign("MISSION", order_for(repo, "m:two", "order-two"), "c-two.json")
    wait_for(lambda: [e for e in events(home, "mission.blocked") if e["mission_id"] == "m:two"],
             what="the other mission's visible blocker", timeout=40)
    stop(body, signal.SIGKILL)
    again = work.start(tmp_path, home, calls, "normal")
    try:
        wait_for(lambda: events(home, "body.recovered"), what="the restart", timeout=40)
        time.sleep(3.0)                                               # ~15 turns
        assert again.poll() is None
    finally:
        stop(again)
    assert len(calls.read_text().split()) == 1, "no second worker was given the withdrawn function"
