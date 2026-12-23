"""Directive ask S30.A3 on a body running as its own OS process (`python -m greg run`): report, critique, repair,
signed review, through the real CLI while the body keeps running.

The founder reads `greg morning`, criticizes a wrong result and names the check that shows it, the file is corrected,
the regression closes on the body's own later reading, and `greg reviewed` closes the cycle. Before this, the only way
to close a review was to stop the body. A review signed by another key moves nothing.

The founder key is a per-test Ed25519 key, not Alfonso's. Reality: BODY_VERIFIED in a container (a real `greg run`
process), not founder-device verified, and no real founder review.
"""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from greg.body import Layout, observe
from greg.founder import sign_command
from tests.greg_fixtures import drop, make_body, mission, note_check, signed
from tests.integration.test_greg_questions_process import ENV, ROOT, kinds, stop, wait_for

MID = "m:watch"


def run_body(home: Path, log: Path) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-m", "greg", "--home", str(home), "run", "--tick-seconds", "0.1"],
                            cwd=ROOT, env=ENV, stdout=log.open("a"), stderr=subprocess.STDOUT)


def cli(home: Path, *args: str) -> str:
    done = subprocess.run([sys.executable, "-m", "greg", "--home", str(home), *args], cwd=ROOT, env=ENV,
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-2000:]
    return done.stdout


def test_the_morning_cycle_closes_on_a_running_body_with_a_signed_review(tmp_path):
    home, key, body_id, data = make_body(tmp_path)
    brief, log = data / "brief.txt", tmp_path / "body.log"
    brief.write_text("the rent is due on the 5th")
    sign = ["--key", str(tmp_path / "founder.pem"), "--no-passphrase"]
    body = run_body(home, log)
    count = lambda kind: len(kinds(home).get("greg." + kind, []))
    try:
        wait_for(Layout(home).heartbeat.exists, what="the body's first turn")
        drop(home, signed(key, body_id, "MISSION", mission(
            MID, checks=[note_check("due", brief, "due on the 1st")], strategies=[], capabilities=["fs.read"],
            ceiling="read_only", closure={"kind": "infinite", "cadence_seconds": 60})))
        wait_for(lambda: count("mission.observed"), what="a reading")
        wrong = kinds(home)["greg.mission.observed"][0]
        assert wrong.payload["passed"] is False

        cli(home, "critique", wrong.event_id, "--verdict", "reject", "--evidence-type", "objective_failure",
            "--text", "the lease says the 1st", "--regression", "the brief gives the lease's due date",
            "--regression-check", MID, "due", *sign)
        wait_for(lambda: count("critique.recorded"), what="the critique")
        report = json.loads(cli(home, "morning"))
        assert [r["check"]["condition"]["check_id"] for r in report["q11_change"]] == ["due"]

        brief.write_text("the rent is due on the 1st")
        wait_for(lambda: count("critique.regression_closed"), what="the regression to close on a later reading")
        report = json.loads(cli(home, "morning"))
        through = report["window"]["through_event"]
        assert report["q11_change"] == [] and report["window"]["after_event"] is None

        with observe(home) as journal:
            forged = {"through_event": through, "through_event_hash": journal.event_hash(through)}
        drop(home, sign_command(Ed25519PrivateKey.generate(), "TRIBUNAL_REVIEWED", forged, body_id=body_id))
        wait_for(lambda: count("command.rejected"), what="the forged review's refusal")
        assert not count("tribunal.reported")

        cli(home, "reviewed", through, "--note", "read over coffee", *sign)
        wait_for(lambda: count("tribunal.reported"), what="the signed review")
        assert body.poll() is None, log.read_text()[-3000:]                # the body never stopped
        [review] = kinds(home)["greg.tribunal.reported"]
        assert review.payload["signed"] is True and review.payload["through_event"] == through
        assert json.loads(cli(home, "morning"))["window"]["after_event"] == through
        with observe(home) as journal:                                     # the criticized result is unchanged
            assert next(e for e in journal.replay("mission.observed")
                        if e.event_id == wrong.event_id).payload == wrong.payload
    finally:
        stop(body)
    with observe(home) as journal:
        assert journal.ledger.verify_chain()[0]
