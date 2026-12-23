"""Mission H (fault recovery), acceptance gap H.G7, the anchor item: the RFC 3161 anchor call is interrupted.

A real Body process runs the canonical main loop (Body.run, what `greg run` runs) with anchoring configured by a
founder-signed ANCHOR_CONFIGURE (a per-test Ed25519 key, not Alfonso's). Its TSA is a separate process: a plain
HTTP server on loopback (which ANCHOR_CONFIGURE allows) whose tokens come from OpenSSL's real RFC 3161 responder.
The TSA numbers each query and records it before answering, and takes its mode for that query from a plan file:

- ``drip``: a real token, one byte every two seconds, each inside urllib's per-operation timeout;
- ``partial``: half of a real token, after which the test SIGKILLs the TSA process mid-response;
- ``hang``: it reads the query and never answers (the case in which the test SIGKILLs the Body mid-call);
- ``real``: a whole real token at once.

What must hold: the Body keeps ticking and a mission dropped meanwhile is achieved while the TSA drips; an
interrupted query is recorded as one ``proof.anchor_failed`` and never as ``proof.anchored``; the next query
waits ``interval_minutes`` (counted in TSA queries over a counted number of Body ticks, with the Body's clock
moved forward by the test, not by waiting); and every ``proof.anchored`` carries a token that verifies against the
pinned root. A Body SIGKILLed mid-call leaves no anchor record, and its restart anchors with a verified token.

The deadline under test is the real ``anchor.TIMEOUT_SECONDS`` (10 s): the Body process is not patched.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys

import pytest

from greg.body import observe
from tests.greg_fixtures import drop, make_body, mission, note_check, signed, workspace, write_strategy
from tests.integration.test_greg_appraiser_kill_process import kill, more_ticks, move_clock, wait_for
from tests.unit.test_greg_anchor import _make_tsa

pytestmark = pytest.mark.skipif(shutil.which("openssl") is None, reason="needs the openssl CLI as a real TSA")

ROOT = Path(__file__).resolve().parents[2]
INTERVAL_MINUTES = 5

DRIVER = '''
import sys, time
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from greg.body import Body

home, control = Path(sys.argv[2]), Path(sys.argv[3])


def offset():                                       # seconds the test moved this Body's time forward
    try:
        return float((control / "clock").read_text())
    except FileNotFoundError:
        return 0.0


clock = lambda: datetime.now(timezone.utc) + timedelta(seconds=offset())
monotonic = lambda: time.monotonic() + offset()
sys.exit(Body(home, clock=clock, monotonic=monotonic).run(tick_seconds=0.2))
'''

TSA_SERVER = '''
import http.server, os, subprocess, sys, time
from pathlib import Path

control, tsa_dir, port = Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3])


def mark(name, data):
    tmp = control / ("." + name)
    tmp.write_bytes(data)
    tmp.replace(control / name)


def token(n, query):
    (tsa_dir / f"q{n}.tsq").write_bytes(query)
    subprocess.run(["openssl", "ts", "-reply", "-config", "tsa.cnf", "-queryfile", f"q{n}.tsq", "-out", f"r{n}.tsr"],
                   cwd=tsa_dir, check=True, capture_output=True)
    return (tsa_dir / f"r{n}.tsr").read_bytes()


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        query = self.rfile.read(int(self.headers["Content-Length"]))
        n = len(list(control.glob("query-*"))) + 1
        mark(f"query-{n}", query)                    # counted and recorded before any answer
        plan = (control / "plan").read_text().split()
        mode = plan[min(n, len(plan)) - 1]
        if mode == "hang":
            mark(f"hanging-{n}", b"")
            time.sleep(3600)
            return
        reply = token(n, query)
        self.send_response(200)
        self.send_header("Content-Type", "application/timestamp-reply")
        self.send_header("Content-Length", str(len(reply)))
        self.end_headers()
        if mode == "real":
            self.wfile.write(reply)
            return
        if mode == "partial":
            self.wfile.write(reply[: len(reply) // 2])
            self.wfile.flush()
            mark(f"partial-{n}", b"")
            time.sleep(3600)                         # SIGKILLed here by the test
            return
        for i, byte in enumerate(reply):             # drip
            self.wfile.write(bytes([byte]))
            self.wfile.flush()
            if i == 0:
                mark(f"dripping-{n}", b"")
            time.sleep(2)


server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
server.daemon_threads = True
mark("pid", str(os.getpid()).encode())
server.serve_forever()
'''


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def env() -> dict:
    return {**os.environ, "PYTHONPATH": str(ROOT), "no_proxy": "127.0.0.1,localhost", "NO_PROXY": "127.0.0.1,localhost"}


class Rig:
    def __init__(self, tmp_path: Path, plan: list[str]):
        self.tmp = tmp_path
        self.home, self.key, self.body_id, _ = make_body(tmp_path)
        self.control = tmp_path / "control"
        self.control.mkdir()
        self.tsa_dir = _make_tsa(tmp_path / "tsa", "GREG test TSA")
        self.port = free_port()
        self.plan(plan)
        (tmp_path / "driver.py").write_text(DRIVER)
        (tmp_path / "tsa_server.py").write_text(TSA_SERVER)
        self.tsa = self.body = None
        self.start_tsa()
        drop(self.home, signed(self.key, self.body_id, "ANCHOR_CONFIGURE", {
            "tsa_url": f"http://127.0.0.1:{self.port}/", "interval_minutes": INTERVAL_MINUTES,
            "tsa_roots_pem": (self.tsa_dir / "root.crt").read_text()}))

    def plan(self, modes: list[str]) -> None:
        (self.control / "plan").write_text(" ".join(modes))

    def start_tsa(self) -> None:
        (self.control / "pid").unlink(missing_ok=True)
        self.tsa = subprocess.Popen([sys.executable, str(self.tmp / "tsa_server.py"), str(self.control),
                                     str(self.tsa_dir), str(self.port)], cwd=ROOT, env=env(),
                                    stdout=subprocess.DEVNULL, stderr=(self.tmp / "tsa.log").open("a"))
        wait_for(lambda: (self.control / "pid").exists(), what="the TSA to listen")

    def kill_tsa(self) -> None:
        kill(self.tsa.pid)
        self.tsa.wait(timeout=30)

    def start_body(self) -> None:
        self.body = subprocess.Popen([sys.executable, str(self.tmp / "driver.py"), str(ROOT), str(self.home),
                                      str(self.control)], cwd=ROOT, env=env(),
                                     stdout=(self.tmp / "body.log").open("a"), stderr=subprocess.STDOUT)

    def stop(self) -> None:
        for proc in (self.body, self.tsa):
            if proc is not None and proc.poll() is None:
                proc.send_signal(signal.SIGTERM)
                try:
                    proc.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    proc.kill()

    def queries(self) -> int:
        return len(list(self.control.glob("query-*")))

    def events(self, prefix: str) -> list[dict]:
        with observe(self.home, actor="spiffe://uniimente.internal/greg/anchor-interrupt-test") as journal:
            return [e.payload for e in journal.replay(prefix)]

    def verified(self) -> dict:
        from greg import anchor
        with observe(self.home, actor="spiffe://uniimente.internal/greg/anchor-interrupt-test") as journal:
            return anchor.verify(journal)

    def drop_mission(self, mission_id: str) -> None:
        note = workspace(self.home, mission_id) / "n.txt"
        drop(self.home, signed(self.key, self.body_id, "MISSION", mission(
            mission_id, checks=[note_check("n", note, "anchored or not")],
            strategies=[write_strategy("w", "n.txt", "anchored or not", ["n"])],
            capabilities=["fs.read", "fs.write"], targets=("fs:*", "workspace:n.txt"))))


def assert_no_query_until_the_interval_passes(rig: Rig, failures: int) -> None:
    """The query after a failure waits interval_minutes: none over counted ticks inside it, one right after."""
    queried = rig.queries()
    move_clock(rig.control, INTERVAL_MINUTES * 60 - 30)
    more_ticks(rig.home, 10)
    assert rig.queries() == queried, "a query was retried inside interval_minutes"
    assert len(rig.events("proof.anchor_failed")) == failures
    move_clock(rig.control, INTERVAL_MINUTES * 60 + 5)
    wait_for(lambda: rig.queries() > queried, what="the query after the interval")


def test_a_dripping_tsa_does_not_hold_the_body_and_records_one_failure(tmp_path):
    rig = Rig(tmp_path, ["drip", "real"])
    rig.start_body()
    try:
        wait_for(lambda: (rig.control / "dripping-1").exists(), what="the TSA to start dripping")
        rig.drop_mission("m:during-drip")
        [failure] = wait_for(lambda: rig.events("proof.anchor_failed"), timeout=60, what="the drip's failure")
        assert "within" in failure["error"], failure
        wait_for(lambda: rig.events("mission.achieved"), timeout=120, what="the mission dropped during the drip")
        more_ticks(rig.home, 5)                          # the TSA is still dripping; the Body is not waiting on it
        assert not rig.events("proof.anchored"), "nothing anchored from a token that never arrived whole"
        assert rig.body.poll() is None
        assert_no_query_until_the_interval_passes(rig, failures=1)
        [anchored] = wait_for(lambda: rig.events("proof.anchored"), what="the anchor after the interval")
        report = rig.verified()
    finally:
        rig.stop()
    assert rig.queries() == 2 and anchored["head"]
    assert report["verified"] == 1 and not report["invalid"] and not report["rewritten"]


def test_a_tsa_killed_mid_response_is_one_failure_and_never_an_anchor(tmp_path):
    rig = Rig(tmp_path, ["partial", "real"])
    rig.start_body()
    try:
        wait_for(lambda: (rig.control / "partial-1").exists(), what="half a real token on the wire")
        rig.kill_tsa()                                   # the TSA dies mid-response
        [failure] = wait_for(lambda: rig.events("proof.anchor_failed"), what="the interrupted query's failure")
        assert not rig.events("proof.anchored"), "half a token is never an anchor"
        rig.start_tsa()
        assert_no_query_until_the_interval_passes(rig, failures=1)
        [anchored] = wait_for(lambda: rig.events("proof.anchored"), what="the anchor after the interval")
        report = rig.verified()
        assert rig.body.poll() is None
    finally:
        rig.stop()
    assert failure["tsa_url"] == anchored["tsa_url"]
    assert report["verified"] == 1 and not report["invalid"]


def test_a_body_killed_mid_call_leaves_no_anchor_and_its_restart_anchors(tmp_path):
    rig = Rig(tmp_path, ["hang", "real"])
    rig.start_body()
    try:
        wait_for(lambda: (rig.control / "hanging-1").exists(), what="the Body's query, unanswered")
        kill(rig.body.pid)                               # the Body dies inside the anchor call
        rig.body.wait(timeout=30)
        assert not rig.events("proof.anchored") and not rig.events("proof.anchor_failed"), \
            "a call the Body never finished leaves no anchor record of either kind"
        rig.start_body()
        [anchored] = wait_for(lambda: rig.events("proof.anchored"), timeout=60, what="the restarted Body's anchor")
        report = rig.verified()
        assert rig.body.poll() is None
    finally:
        rig.stop()
    assert rig.queries() == 2, "one query lost with the killed Body, one from its restart"
    assert report["verified"] == 1 and not report["invalid"] and anchored["record_count"] > 0
