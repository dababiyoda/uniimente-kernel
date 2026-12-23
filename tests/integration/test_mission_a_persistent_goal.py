"""Mission A (directive 2026-10-13 section 33) as ONE whole-machine run with three failure injections.

"A founder-authorized goal is registered. GREG backcasts, identifies the active constraint, performs permitted
work, preserves state, generates an evidence-backed result, and presents an appropriate founder decision. The
mission continues correctly after the UI closes and the worker restarts."

Before this file the nine obligations were proven across separate tests (acceptance A.G3). Here one supervised
Body (`greg run` under supervisord, the shipped service definition) carries one founder goal through the whole
chain on one ledger:

    console plain words -> signed MISSION -> console CLOSED
    -> [kill 1: SIGKILL as soon as mission.registered is on the ledger, before the mission's first tick]
    -> restart -> signed GOAL derived from the mission (`greg gravity authorize --from-mission`) -> backcast
    -> active constraint named in `greg status` and equal to the goal's active node -> one APPROVAL ask
    -> [kill 3: SIGSTOP, torn ledger append, SIGKILL while waiting at the decision]
    -> restart quarantines the torn bytes, asks nothing new -> approve from a fresh CLI process
    -> [kill 2: SIGKILL as soon as the approved mission.action is on the ledger]
    -> restart: exactly one delivery, separate-process appraisal VERIFIED and bound to its evidence
    -> backcast and constraint recomputed (the goal's node passed, the mission's constraint cleared)
    -> founder reads and accepts the result in a new console -> VEPMC row -> signed stop.

Tier: BODY_VERIFIED. The founder key is a per-test Ed25519 key with no passphrase, NOT Alfonso's; the machine is
a test container, not his designated body (A.G6), and the only consequence is a local file and local Git reads.
"""
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

import pytest

from greg import service
from greg.body import observe
from tests.integration.test_greg_body_supervised import (ROOT, SUPERVISORD, events, greg, heartbeat,
                                                         supervisor_endpoint, wait_for)
from tests.integration.test_greg_product_path import console, free_port, http

pytestmark = pytest.mark.skipif(SUPERVISORD is None, reason="supervisord (requirements-dev) not installed")

ACTOR = "spiffe://uniimente.internal/greg/mission-a-harness"


def snapshot(home, prefixes):
    """Every payload under each prefix, read in one pass while the body may be writing."""
    with observe(home, actor=ACTOR) as journal:
        return {p: [e.payload for e in journal.replay(p)] for p in prefixes}


def kill_on(home, predicate, *, timeout=60, what):
    """SIGKILL the running body the first moment ``predicate(journal)`` holds; returns (pid, what held then).

    The cognition_process pattern: the harness polls the retained ledger read-only and sends a real signal, with
    no orderly close and no manual tick, so the kill lands wherever the body's turn happens to be."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            pid = heartbeat(home)["pid"]
            with observe(home, actor=ACTOR) as journal:
                held = predicate(journal)
        except (FileNotFoundError, json.JSONDecodeError, ValueError, KeyError):
            held = None
        if held:
            os.kill(pid, signal.SIGKILL)
            return pid, held
        time.sleep(0.005)
    raise AssertionError(f"timed out waiting to kill on {what}")


def restarted(home, dead_pid, what):
    return wait_for(lambda: heartbeat(home)["pid"] != dead_pid and heartbeat(home)["state"] == "RUNNING"
                    and heartbeat(home), what=what, timeout=60)


def goal_row(home):
    goals = json.loads(greg(home, "gravity", "goals").stdout)["goals"]
    return goals[0] if len(goals) == 1 else None


def asks(home, mid):
    """The founder asks this mission raised. The body may also raise its own asks while it runs (a COMPUTE ask when
    measured pressure is high, as under a loaded test machine); those are not this mission's boundary."""
    return [r for r in events(home, "decision.requested") if r.get("mission_id") == mid]


def mission_row(home, mid):
    return next(m for m in json.loads(greg(home, "status").stdout)["missions"] if m["mission_id"] == mid)


def test_mission_a_one_goal_through_the_whole_machine_with_three_failure_injections(tmp_path):
    home, key, code = tmp_path / "body", tmp_path / "founder.pem", tmp_path / "code"
    repo = code / "kernel"
    repo.mkdir(parents=True)
    git = lambda *a: subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *a],
                                    check=True, capture_output=True)
    git("init", "-q", "-b", "main"); (repo / "a").write_text("a"); git("add", "a"); git("commit", "-q", "-m", "first")
    greg(home, "init", "--read-root", str(code), "--deliver-root", str(tmp_path / "Deliveries"))
    greg(home, "founder", "enroll", "--pubkey",
         greg(home, "founder", "keygen", "--key", str(key), "--no-passphrase").stdout.strip())
    signed = ("--key", str(key), "--no-passphrase")
    conf = tmp_path / "supervisord.conf"
    (home / "logs").mkdir(exist_ok=True)
    endpoint, ctl = supervisor_endpoint(tmp_path)
    conf.write_text(
        f"[supervisord]\nnodaemon=true\nlogfile={tmp_path / 'sd.log'}\npidfile={tmp_path / 'sd.pid'}\n"
        + endpoint +
        "[rpcinterface:supervisor]\nsupervisor.rpcinterface_factory = supervisor.rpcinterface:make_main_rpcinterface\n"
        + ctl + service.supervisord_program(home, tick_seconds=0.3))
    supervisor = subprocess.Popen([SUPERVISORD, "-c", str(conf)], cwd=ROOT,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    port, ui, injections = free_port(), None, {}
    briefs = tmp_path / "Deliveries" / "briefs"
    try:
        wait_for(lambda: heartbeat(home)["state"] == "RUNNING", what="body start")

        # -- Injection 1 is pinned by a signed pause: a body reads its inbox (and registers a signed MISSION) on
        # every turn, but a paused body ticks no mission. Registration and the first mission tick otherwise share
        # one turn, so no outside poll can land a kill between them (a first run of this harness without the pause
        # killed after the first ask was already written).
        greg(home, "pause", *signed)
        wait_for(lambda: heartbeat(home)["state"] == "PAUSED", what="signed pause")

        # -- Registration: plain words in the console, reviewed and signed; then the interface is closed. --------
        ui = console(home, key, port)
        token = re.search(r"name=csrf value='([^']+)'", http(port, "/")[1]).group(1)
        url, review = http(port, "/ask", {"csrf": token, "text": "Brief me on the state of my repositories"})
        assert "Must ask you first" in review and "brief.engineering" in review
        http(port, "/sign", {"csrf": token, "proposal": url.rsplit("/", 1)[1]})
        ui.terminate(); ui.wait(10); ui = None

        # -- Injection 1: SIGKILL the moment the registration is durable, before the mission's first tick. ------
        def registered(journal):
            regs = [e.payload for e in journal.replay("mission.registered")]
            if not regs:
                return None
            mid = regs[0]["mission_id"]
            return {"mission_id": mid,
                    "observed_before_kill": len([e for e in journal.replay("mission.observed")
                                                 if e.payload["mission_id"] == mid]),
                    "asks_before_kill": len([e for e in journal.replay("decision.requested")
                                             if e.payload.get("mission_id") == mid]),
                    "actions_before_kill": len(journal.replay("mission.action"))}
        pid1, at_kill1 = kill_on(home, registered, what="mission.registered")
        injections["1_after_registration_before_first_tick"] = at_kill1
        mid = at_kill1["mission_id"]
        assert at_kill1["observed_before_kill"] == at_kill1["asks_before_kill"] == at_kill1["actions_before_kill"] == 0
        restarted_paused = wait_for(lambda: heartbeat(home)["pid"] != pid1 and heartbeat(home)["state"] == "PAUSED"
                                    and heartbeat(home), what="restart after kill 1 (the pause outlives the death)",
                                    timeout=60)
        assert restarted_paused
        time.sleep(1.0)                                   # several turns: the registered mission waits, untouched
        assert not asks(home, mid) and not events(home, "mission.action")
        assert len(events(home, "mission.registered")) == 1   # the signed MISSION is not re-applied by the restart
        greg(home, "resume", *signed)
        wait_for(lambda: heartbeat(home)["state"] == "RUNNING", what="signed resume")
        request = wait_for(lambda: asks(home, mid), what="approval boundary after kill 1")[0]
        assert request["kind"] == "APPROVAL" and request["authority_requested"]["capability"] == "brief.engineering"
        assert not briefs.exists() or not list(briefs.glob("*.md"))

        # -- Backcast (A.R2): the founder signs a GOAL derived from the signed mission, from a fresh CLI. --------
        greg(home, "gravity", "authorize", "--from-mission", mid, *signed)
        goal = wait_for(lambda: (g := goal_row(home)) and g["admitted"] and g["active_node"] and g,
                        what="the goal's backcast fix")
        assert goal["missions"][0]["mission_id"] == mid and goal["status"] != "completed"
        assert goal["open_requests"] == [request["request_id"]]   # the goal's ask IS the mission's ask, not a second
        assert goal["sbm"]["name"] == f"{mid}.{goal['active_node']}" and goal["sbm"]["satisfied"] is False

        # -- Active constraint (A.R3): named in `greg status`, the same node the backcast puts first. ----------
        constraint = mission_row(home, mid)["active_constraint"]
        assert constraint["check_id"] == goal["active_node"], (constraint, goal)
        assert constraint["blocker"]["request_id"] == request["request_id"]
        assert constraint["blocker"]["kind"] == "APPROVAL"
        assert goal["missions"] and goal["active_gate"]

        # -- Injection 3: power loss while waiting at the decision (freeze, torn append, kill). ----------------
        second = heartbeat(home)
        os.kill(second["pid"], signal.SIGSTOP)
        with open(home / "ledger.jsonl", "ab") as fh:
            fh.write(b'{"seq": 999999, "record_type": "event", "payload": {"type": "greg.mission.act')
        os.kill(second["pid"], signal.SIGKILL)
        restarted(home, second["pid"], "restart after the torn write")
        boots = wait_for(lambda: [b for b in events(home, "body.booted") if b.get("ledger_recovery")],
                         what="torn tail quarantined")
        sidecar = Path(boots[0]["ledger_recovery"]["sidecar"])
        assert sidecar.read_bytes().startswith(b'{"seq": 999999')
        injections["3_torn_write_at_decision"] = boots[0]["ledger_recovery"]
        time.sleep(1.5)                                   # several ticks with the ask open
        assert [r["request_id"] for r in asks(home, mid)] == [request["request_id"]]
        assert mission_row(home, mid)["active_constraint"] == constraint   # recomputed identically after restart
        assert goal_row(home)["active_node"] == goal["active_node"]
        assert not briefs.exists() or not list(briefs.glob("*.md"))

        # -- Approval from a fresh interface process; Injection 2: SIGKILL right after the action is recorded. --
        greg(home, "decide", request["request_id"], "approve", *signed)

        def acted(journal):
            done = [e.payload for e in journal.replay("mission.action")
                    if e.payload.get("capability") == "brief.engineering"]
            return {"actions_at_kill": done} if done else None
        pid2, at_kill2 = kill_on(home, acted, what="the approved mission.action")
        injections["2_after_mission_action"] = {"statuses": [a["status"] for a in at_kill2["actions_at_kill"]]}
        restarted(home, pid2, "restart after kill 2")

        # -- Evidence-backed result (A.R6), exactly once (A.R4). ----------------------------------------------
        appraisal = wait_for(lambda: events(home, "mission.appraised"), what="independent appraisal", timeout=90)[0]
        assert appraisal["verdict"] == "VERIFIED", appraisal["findings"]
        assert appraisal["checks"]["deliveries_bound_to_evidence"] is True
        delivered = list(briefs.glob("*.md"))
        assert len(delivered) == 1 and "## Local checkouts" in delivered[0].read_text()
        actions = events(home, "mission.action")
        done = [a for a in actions if a["status"] == "DONE"]
        assert len(done) == len({a["action_id"] for a in done}) == 1
        assert done[0]["capability"] == "brief.engineering"
        assert [r["request_id"] for r in asks(home, mid)] == [request["request_id"]]   # one ask, across three kills
        assert len(events(home, "mission.registered")) == 1

        # -- Backcast and constraint recomputed from the new evidence. ----------------------------------------
        after = wait_for(lambda: (g := goal_row(home)) and g["status"] == "completed" and g,
                         what="the goal's fix to move past its last node")
        assert after["active_node"] is None and after["open_requests"] == []
        assert mission_row(home, mid)["active_constraint"] is None   # closed: nothing left to wait on

        # -- The founder reads the result in a new console and accepts it there. --------------------------------
        ui = console(home, key, port)
        page = http(port, "/")[1]
        assert "Accept result" in page and delivered[0].name in page
        token = re.search(r"name=csrf value='([^']+)'", page).group(1)
        vepmc = json.loads(greg(home, "vepmc").stdout)
        event_id = vepmc["missions"][0]["closure_event_id"]
        http(port, "/accept", {"csrf": token, "event_id": event_id})
        wait_for(lambda: events(home, "critique.recorded"), what="acceptance")
        vepmc = json.loads(greg(home, "vepmc").stdout)
        row = vepmc["missions"][0]
        assert row["missing"] == ["founder_body"], row       # everything but the founder's designated body
        assert row["interruption_survived"] and row["interface_detached"] and row["founder_accepted"]
        assert vepmc["external_confirmation_required"]
        assert row["evidence_level"] != "FOUNDER_TIER"
        http(port, "/stop", {"csrf": token, "mode": "signed"})
        wait_for(lambda: heartbeat(home)["state"] == "STOPPED", what="signed stop")
        ui.terminate(); ui.wait(10); ui = None

        ledger_ok = json.loads(greg(home, "status").stdout)["security"]["chain_verified"]
        assert ledger_ok
        recoveries = events(home, "body.recovered")
        assert len(recoveries) >= 3                         # one per injected death
        if os.environ.get("GREG_RECORD_EVIDENCE"):
            out = ROOT / "tests" / "evidence" / "mission-a"
            out.mkdir(parents=True, exist_ok=True)
            (out / "mission-a-summary.json").write_text(json.dumps({
                "tier": "BODY_VERIFIED", "founder_key": "per-test Ed25519 key, no passphrase; NOT Alfonso",
                "mission_id": mid, "injections": injections, "goal_before": goal, "goal_after": after,
                "active_constraint_at_decision": constraint, "approval": request, "appraisal": appraisal,
                "actions": actions, "recoveries": recoveries,
                "body_asks_not_this_mission": [r for r in events(home, "decision.requested")
                                               if r.get("mission_id") != mid], "vepmc_row": row, "chain_verified": ledger_ok,
                "brief_excerpt": delivered[0].read_text()[:1500]}, indent=1, default=str))
            (out / "mission-a-ledger.jsonl").write_bytes((home / "ledger.jsonl").read_bytes())
    finally:
        if ui is not None:
            ui.terminate(); ui.wait(10)
        supervisor.send_signal(signal.SIGTERM)
        try:
            supervisor.wait(30)
        except subprocess.TimeoutExpired:
            supervisor.kill()
