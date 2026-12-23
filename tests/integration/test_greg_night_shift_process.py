"""S30.A3 on a real `greg run` Body process: night work, issued report, SIGKILL, restart, signed critique, signed review.

The founder side runs through the `greg` CLI in separate processes while the Body runs. The Body is killed with
SIGKILL between the report it issued and the review, and again after the review; a new process finishes the cycle from
the ledger alone. The founder key is a per-test Ed25519 key, not Alfonso's.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from greg.body import Body, observe
from tests.greg_fixtures import drop, make_body, mission, note_check, signed, workspace, write_strategy

ROOT = Path(__file__).resolve().parents[2]
ENV = {**os.environ, "PYTHONPATH": str(ROOT), "GREG_FOUNDER_PASSPHRASE": ""}
MID = "m:night"


def greg(home: Path, *args: str) -> str:
    proc = subprocess.run([sys.executable, "-m", "greg", "--home", str(home), *args], cwd=ROOT, env=ENV,
                          capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr[-2000:]
    return proc.stdout


def start(home: Path, log: Path) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-m", "greg", "--home", str(home), "run", "--tick-seconds", "0.2"],
                            cwd=ROOT, env=ENV, stdout=log.open("a"), stderr=subprocess.STDOUT)


def kill(body: subprocess.Popen) -> None:
    body.send_signal(signal.SIGKILL)
    assert body.wait(timeout=30) == -signal.SIGKILL


def replay(home: Path, prefix: str) -> list:
    with observe(home, actor="spiffe://uniimente.internal/greg/night-shift-test") as journal:
        return journal.replay(prefix)


def wait_for(home: Path, prefix: str, accept=lambda payload: True, *, body=None, timeout=120):
    deadline = time.time() + timeout
    while time.time() < deadline:
        assert body is None or body.poll() is None, "the body process ended"
        found = [e for e in replay(home, prefix) if accept(e.payload)]
        if found:
            return found[-1]
        time.sleep(0.2)
    raise AssertionError(f"timed out waiting for {prefix}")


def test_the_night_shift_closes_on_a_running_body_across_a_sigkill(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    log, sign = tmp_path / "body.log", ("--key", str(tmp_path / "founder.pem"), "--no-passphrase")
    note = workspace(home, MID) / "n.txt"
    drop(home, signed(key, body_id, "MISSION", mission(
        MID, checks=[note_check("n", note, "good")],
        strategies=[write_strategy("sloppy", "n.txt", "bad", ["n"]), write_strategy("careful", "n.txt", "good", ["n"])],
        capabilities=["fs.read", "fs.write"], closure={"kind": "infinite", "cadence_seconds": 60})))     # the contract's shortest standing cadence

    body = start(home, log)                                     # bounded work, evidence, morning report
    try:
        bad = wait_for(home, "mission.action", lambda p: p["action_id"] == "sloppy" and p["status"] == "DONE", body=body)
        wait_for(home, "mission.observed", lambda p: p["passed"], body=body)
        report = json.loads(greg(home, "morning", "--issue"))
    finally:
        kill(body)                                              # the machine dies before the founder has reviewed it
    digest = report["report_digest"]
    assert report["metrics"]["actions_done"] >= 2 and report["review_cycle"]["last_review"] is None
    [issued] = [e.payload for e in replay(home, "tribunal.issued")]
    assert issued["report_digest"] == digest
    assert not replay(home, "tribunal.reported")

    greg(home, "critique", bad.event_id, "--verdict", "reject", "--evidence-type", "founder_judgment", "--text",
         "wrote a placeholder", "--exclude-strategy", "--regression", "no placeholder text", "--check", "n", *sign)
    greg(home, "review", digest[:-4] + "beef", *sign)           # a digest this body never issued
    greg(home, "review", digest, *sign)
    body = start(home, log)                                     # a new process: only the ledger remembers the report
    try:
        reviewed = wait_for(home, "tribunal.reported", body=body).payload
        refused = wait_for(home, "command.rejected", lambda p: "ReviewError" in p["reason"], body=body).payload
        closed = wait_for(home, "critique.regression_closed", body=body).payload
        following = json.loads(greg(home, "morning", "--issue"))
    finally:
        kill(body)                                              # and once more after the review
    assert (reviewed["report_digest"], reviewed["through_event"]) == (digest, issued["through_event"])
    assert reviewed["signer"] == "founder" and reviewed["authority_changed"] is False
    assert "issued no report with that digest" in refused["reason"]
    # the next cycle starts where the reviewed report ended, and carries the critique's effect
    assert following["window"]["after_event"] == issued["through_event"]
    assert following["review_cycle"]["last_review"]["report_digest"] == digest
    assert following["review_cycle"]["last_review"]["signed"] is True
    [check] = following["regression_checks"]
    assert (check["check_id"], check["state"]) == ("n", "PASSED_AFTER") and following["q11_change"] == []
    observed = {e.event_id: e.payload["passed"] for e in replay(home, "mission.observed")}
    assert observed[closed["proof"]["failed_before"]["event_id"]] is False
    assert observed[closed["proof"]["passed_after"]["event_id"]] is True

    with Body(home) as b:                                       # one ledger, one review, the bad result still there
        assert b.ledger.verify_chain()[0]
        assert [e.payload["report_digest"] for e in b.journal.replay("tribunal.reported")] == [digest]
        assert b.journal.event_hash(bad.event_id) and bad.payload["status"] == "DONE"
        accepted = [e.payload for e in b.journal.replay("command.accepted") if e.payload["kind"] == "TRIBUNAL_REVIEWED"]
        assert len(accepted) == 1 and accepted[0]["digest"] == reviewed["command_digest"]
