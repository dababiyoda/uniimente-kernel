"""The review cycle on a real running body (S30.A2, S30.A3).

A ``greg run`` process works while the founder, from separate ``greg`` processes: reads the morning report, signs a
critique whose check the body then observes failing, loses the body to SIGKILL, fixes the criticized file, sees the
restarted body observe the pass that closes the regression, and signs the review of the report read. The next report
starts after that report, and what arrived in between is still in it.

Every key is a per-test Ed25519 key, not Alfonso's.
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


def start(home: Path, log: Path) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-m", "greg", "--home", str(home), "run", "--tick-seconds", "0.1"],
                            cwd=ROOT, env=ENV, stdout=log.open("a"), stderr=subprocess.STDOUT)


def stop(body: subprocess.Popen, sig=signal.SIGTERM) -> None:
    body.send_signal(sig)
    try:
        body.wait(timeout=30)
    except subprocess.TimeoutExpired:
        body.kill()
        body.wait(timeout=10)


def greg(home: Path, *args: str) -> str:
    done = subprocess.run([sys.executable, "-m", "greg", "--home", str(home), *args], cwd=ROOT, env=ENV,
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-2000:]
    return done.stdout


def events(home: Path, prefix: str) -> list:
    with observe(home, actor="spiffe://uniimente.internal/greg/review-process-test") as journal:
        return list(journal.replay(prefix))


def wait_for(predicate, *, timeout=90, what="condition"):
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


def test_report_critique_fix_and_signed_review_close_the_cycle_on_a_running_body_across_a_kill(tmp_path):
    home, key, body_id, data = make_body(tmp_path)
    log, founder = tmp_path / "body.log", ["--key", str(tmp_path / "founder.pem"), "--no-passphrase"]
    report_file = data / "report.txt"
    report_file.write_text("draft without the total")
    note = workspace(home, "m:note") / "note.txt"
    drop(home, signed(key, body_id, "MISSION", mission(
        "m:note", checks=[note_check("note", note, "alive")],
        strategies=[write_strategy("write", "note.txt", "alive", ["note"])], capabilities=["fs.read", "fs.write"])))

    body = start(home, log)
    try:
        [action] = wait_for(lambda: [e for e in events(home, "mission.action") if e.payload["status"] == "DONE"],
                            what="the mission's action")
        read = json.loads(greg(home, "morning"))
        assert read["window"]["after_event"] is None and read["review"]["digest"]

        check = tmp_path / "check.json"
        check.write_text(json.dumps({
            "sensor": {"capability": "fs.read", "params": {"path": str(report_file)}, "target": "fs:report.txt"},
            "predicate": {"op": "contains", "field": "text", "value": "total: 42"}, "cadence_seconds": 60}))
        greg(home, "critique", action.event_id, "--verdict", "reject", "--evidence-type", "objective_failure",
             "--text", "the report has no total", "--regression", "the report omits the total",
             "--check", str(check), *founder)
        [failed] = wait_for(lambda: events(home, "critique.regression_measured"), what="the observed failure")
        assert failed.payload["reading"] == "FAILED"
        [row] = json.loads(greg(home, "morning"))["q11_change"]
        assert row["check"]["state"] == "FAILING"
    finally:
        stop(body, signal.SIGKILL)
    assert body.returncode == -signal.SIGKILL

    report_file.write_text("the report, total: 42")
    body = start(home, log)
    try:
        [closed] = wait_for(lambda: events(home, "critique.regression_closed"), what="the closing pass")
        assert closed.payload["proof"]["failed_before"]["event_id"] == failed.event_id
        assert closed.payload["proof"]["passed_after"]["reading"] == "PASSED"

        greg(home, "review", read["review"]["digest"], *founder)
        [review] = wait_for(lambda: events(home, "tribunal.reported"), what="the signed review")
        assert review.payload["signed"] is True and review.payload["through_event"] == read["review"]["through_event"]
        accepted = wait_for(lambda: [e.payload for e in events(home, "command.accepted")
                                     if e.payload["kind"] == "TRIBUNAL_REVIEWED"], what="the review's acceptance")
        assert accepted[0]["digest"] == review.payload["command_digest"]

        following = json.loads(greg(home, "morning"))
        assert following["window"]["after_event"] == read["review"]["through_event"]
        assert following["window"]["opened_by"]["signed"] is True
        assert following["q11_change"] == []                       # closed, and the critique is still reported:
        assert following["q9_learned"]["critiques_applied"]        # it arrived after the report that was signed
        greg(home, "review", read["review"]["digest"], *founder)   # the same report, signed again: already behind
        [refused] = wait_for(lambda: events(home, "command.rejected"), what="the stale review's refusal")
        assert "review" in refused.payload["reason"]
        assert len(events(home, "tribunal.reported")) == 1
    finally:
        stop(body)
    with Body(home) as b:
        assert b.ledger.verify_chain()[0]
        assert [e.payload["reading"] for e in b.journal.replay("critique.regression_measured")] == ["FAILED", "PASSED"]
