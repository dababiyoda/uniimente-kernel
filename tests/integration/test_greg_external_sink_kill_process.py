"""Mission H, gap G8 stand-in: a POST that GREG cannot take back, under SIGKILL at every point of its dispatch.

An append-only HTTP sink on 127.0.0.1 records every POST it accepts, never removes one and never deduplicates: it
only writes down the idempotency key it was given. It runs in the test process, so it outlives the Body. A test
``external_contact`` capability POSTs to it from a real Body process (Body.run, what ``greg run`` runs). The signed
mission's ceiling is ``internal_write``, so nothing is sent until the founder signs an approval of the exact scope.

The property: at most one POST per founder-signed scope. The Body is killed before the Gate's dispatch claim, between
the claim and the POST, while the POST is in flight, after the answer and before the receipt, and after the receipt.
Where the retained record settles it (no claim, or a receipt) the restarted Body carries on without asking. Where it
does not, the dispatch is UNCERTAIN, one RECONCILIATION names it, and nothing is sent until the founder answers. A
sink that accepts the POST and drops the connection is the same unknown outcome with no kill at all.

The sink is a stand-in for an endpoint GREG does not control. It contacts no one, and nothing here is an irreversible
real-world consequence. The founder key is a per-test Ed25519 key, not Alfonso's.
"""
from __future__ import annotations

from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import signal
import subprocess
import sys
import threading

import pytest

from tests.greg_fixtures import mission, note_check
from tests.integration.test_greg_body_midflight_kill import ROOT, greg, read, wait_for

DRIVER = '''
import hashlib, http.client, json, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from greg.body import Body
from greg.capabilities import CapabilityManifest

home, control, port = Path(sys.argv[2]), Path(sys.argv[3]), int(sys.argv[4])
MANIFEST = CapabilityManifest(
    capability_id="test.sink_post", version="1.0.0", provider="test-double", function="test.sink_post",
    description="POSTs one entry to a loopback append-only sink", route="api",
    consequence_class="external_contact", inputs={"entry": "str"}, outputs={"accepted": "bool"},
    network="egress-allowlist", egress_allowlist=("127.0.0.1",), strengthens=("proof",),
    target_prefix="sink:", retry_safe=False)


def hang_at(point):
    if (control / "kill_at").read_text() == point:
        (control / "reached").write_text(point)
        time.sleep(3600)                       # the test kills the process here


def post(params, ctx):
    hang_at("after-claim")
    with (control / "calls").open("a") as f:
        f.write(ctx.grant_id + "\\n")
    # One key for the signed work, the same on every attempt: a second attempt would show as a second POST of it.
    key = hashlib.sha256(json.dumps([ctx.mission_id, ctx.target, params], sort_keys=True).encode()).hexdigest()
    link = http.client.HTTPConnection("127.0.0.1", port, timeout=3600)
    link.request("POST", "/", json.dumps({"entry": params["entry"], "grant": ctx.grant_id}),
                 {"Idempotency-Key": key})
    return {"accepted": link.getresponse().status == 201}


class SinkBody(Body):
    def open(self):
        super().open()
        self.registry.register(MANIFEST, post, state="ATTACHED")
        append, proposals, grants = self.ledger.append, set(), set()

        def watched(kind, payload, *args, **kwargs):
            if kind == "event" and payload.get("type") == "greg.mission.dispatching":
                proposals.add(payload["payload"]["proposal_id"])        # the action's dispatch, not a sensor's
            ours = kind == "grant_dispatch" and payload["proposal_id"] in proposals
            if ours:
                grants.add(payload["grant_id"])
                hang_at("before-claim")
            receipt = kind == "receipt" and payload["grant_id"] in grants
            if receipt:
                hang_at("before-receipt")
            record = append(kind, payload, *args, **kwargs)
            if receipt:
                hang_at("after-receipt")
            return record
        self.ledger.append = watched
        return self

    def tick(self):
        result = super().tick()
        with (control / "ticks").open("a") as f:
            f.write(".")
        return result


sys.exit(SinkBody(home).run(tick_seconds=0.2))
'''


class Sink:
    """Append-only: one line per accepted POST, fsynced before anything is answered. ``then`` says what follows:
    ``answer`` 201, ``hold`` the connection open, or ``drop`` it with no answer."""

    def __init__(self, path):
        self.path, self.then, self.released = path, "answer", threading.Event()
        path.touch()
        lock, sink = threading.Lock(), self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                with lock, sink.path.open("a") as f:
                    f.write(json.dumps({"key": self.headers["Idempotency-Key"], **body}) + "\n")
                    f.flush()
                    os.fsync(f.fileno())
                if sink.then == "hold":
                    sink.released.wait()
                if sink.then != "answer":
                    self.close_connection = True
                    return
                self.send_response(201)
                self.end_headers()

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads, self.server.block_on_close = True, False
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def posts(self):
        return [json.loads(line) for line in self.path.read_text().splitlines()]

    def close(self):
        self.released.set()
        self.server.shutdown()
        self.server.server_close()


class World:
    """One home, one founder key, one sink, one signed mission, and the Body process that pursues it."""

    def __init__(self, tmp_path):
        self.tmp, self.home, self.key = tmp_path, tmp_path / "body", tmp_path / "founder.pem"
        self.control, data = tmp_path / "control", tmp_path / "data"
        self.control.mkdir()
        data.mkdir()
        self.kill_at("never")
        (self.control / "driver.py").write_text(DRIVER)
        self.sink, self.body = Sink(data / "sink.jsonl"), None
        greg(self.home, "init", "--read-root", str(data))
        public = greg(self.home, "founder", "keygen", "--key", str(self.key), "--no-passphrase").stdout.strip()
        greg(self.home, "founder", "enroll", "--pubkey", public)
        spec = mission("m:post-once", checks=[note_check("posted", self.sink.path, "entry-1")],
                       strategies=[{"action_id": "post", "capability": "test.sink_post", "params": {"entry": "entry-1"},
                                    "target": "sink:loopback", "advances": ["posted"], "rationale": "post once"}],
                       capabilities=["fs.read", "test.sink_post"], targets=("fs:*", "sink:*"),
                       ceiling="internal_write")
        (tmp_path / "mission.json").write_text(json.dumps(spec))
        greg(self.home, "mission", "submit", str(tmp_path / "mission.json"), "--key", str(self.key), "--no-passphrase")

    def kill_at(self, point):
        (self.control / "kill_at").write_text(point)

    def start(self):
        with (self.tmp / "body.log").open("a") as log:
            self.body = subprocess.Popen(
                [sys.executable, str(self.control / "driver.py"), str(ROOT), str(self.home), str(self.control),
                 str(self.sink.server.server_address[1])],
                cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, env={**os.environ, "PYTHONPATH": str(ROOT)})

    def sigkill(self):
        assert self.body.poll() is None, (self.tmp / "body.log").read_text()[-3000:]
        self.body.send_signal(signal.SIGKILL)
        self.body.wait(timeout=30)

    def close(self):
        if self.body is not None and self.body.poll() is None:
            self.body.kill()
            self.body.wait(timeout=30)
        self.sink.close()

    def asks(self, kind):
        return [r for r in read(self.home)["decision.requested"] if r["kind"] == kind]

    def asked(self, kind):
        return wait_for(lambda: self.asks(kind), timeout=120, what=f"a {kind} request")[0]

    def decide(self, request, answer):
        greg(self.home, "decide", request["request_id"], answer, "--reason", "read the sink's own log",
             "--key", str(self.key), "--no-passphrase")

    def turns(self, n=10):
        """Wait until the Body has completed ``n`` more turns."""
        ticks = self.control / "ticks"
        done = len(ticks.read_text()) if ticks.exists() else 0
        wait_for(lambda: len(ticks.read_text()) >= done + n, timeout=120, what=f"{n} more turns")

    def approve(self):
        """Run until the exact scope is asked for, check nothing was sent, and sign the approval."""
        self.start()
        request = self.asked("APPROVAL")
        assert request["authority_requested"]["consequence_class"] == "external_contact"
        self.turns(3)
        assert self.sink.posts() == [] and not (self.control / "calls").exists(), "sent before the founder approved"
        self.decide(request, "approve")

    def settled_once(self):
        """The mission closed, its work stopped, and the sink holds one POST for the one scope the founder signed."""
        wait_for(lambda: read(self.home)["mission.achieved"], timeout=120, what="mission closure")
        self.turns()
        final, posts = read(self.home), self.sink.posts()
        assert len(posts) == 1 and Counter(p["key"] for p in posts) == {posts[0]["key"]: 1}, posts
        assert len(self.asks("APPROVAL")) == 1 and len({a["scope_digest"] for a in final["mission.action"]}) == 1
        grants = [d["grant_id"] for d in final["dispatch"]]
        assert len(grants) == len(set(grants)) and final["chain"]
        return final, posts[0]


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    yield w
    w.close()


def outcomes(state):
    return [(a["status"], a["attempt"]) for a in state["mission.action"]]


def waits_unsent(world, sent):
    """The restarted (or still running) Body holds one question about one unknown dispatch and sends nothing more."""
    request = world.asked("RECONCILIATION")
    world.turns()
    waiting = read(world.home)
    assert outcomes(waiting) == [("UNCERTAIN", 0)] and not waiting["mission.achieved"]
    assert request["authority_requested"]["grant_id"] == waiting["mission.action"][0]["grant_id"]
    assert len(world.asks("RECONCILIATION")) == 1 and len(world.sink.posts()) == sent, world.sink.posts()
    return request


@pytest.mark.parametrize("point, sent, answer", [
    ("before-claim", 0, None),                          # nothing was claimed: nothing happened, it is sent once
    ("after-claim", 0, "reconcile_not_executed"),       # claimed, never sent: only the founder's word allows the POST
    ("in-flight", 1, "reconcile_executed"),             # the sink has it, the Body never heard back
    ("before-receipt", 1, "reconcile_executed"),        # the Body heard back and died before it wrote that down
    ("after-receipt", 1, None),                         # the Gate's receipt settles it: no question, no second POST
])
def test_a_sigkill_anywhere_in_the_dispatch_leaves_at_most_one_post_per_signed_scope(world, point, sent, answer):
    if point == "in-flight":
        world.sink.then = "hold"
    world.kill_at(point)
    world.approve()
    wait_for(world.sink.posts if point == "in-flight" else (world.control / "reached").exists,
             timeout=120, what=f"the dispatch to reach {point}")
    world.sigkill()
    before = read(world.home)
    claimed = [d["grant_id"] for d in before["dispatch"]]
    receipted = [r["grant_id"] for r in before["receipt"]]
    assert before["mission.action"] == [] and len(world.sink.posts()) == sent
    assert set(claimed) - set(receipted) == (set() if answer is None else {claimed[-1]})

    world.sink.then = "answer"
    world.kill_at("never")
    world.start()
    if answer is not None:
        world.decide(waits_unsent(world, sent), answer)
    final, posted = world.settled_once()
    assert final["body.recovered"]
    assert outcomes(final) == {None: [("DONE", 0)],
                               "reconcile_executed": [("UNCERTAIN", 0), ("DONE", 0)],
                               "reconcile_not_executed": [("UNCERTAIN", 0), ("RECONCILED_NOT_EXECUTED", 0),
                                                          ("DONE", 1)]}[answer]
    assert len(world.asks("RECONCILIATION")) == (answer is not None)
    if sent:                                            # the one POST is the one the killed Body sent
        assert posted["grant"] == claimed[-1]
    else:
        assert posted["grant"] not in claimed


def test_a_sink_that_takes_the_post_and_drops_the_connection_is_asked_about_and_never_resent(world):
    world.sink.then = "drop"
    world.approve()
    request = waits_unsent(world, 1)
    world.sink.then = "answer"                          # a second POST would now succeed: only the record prevents it
    world.sigkill()                                     # and the open question survives a kill as the same question
    world.start()
    assert waits_unsent(world, 1)["request_id"] == request["request_id"]
    world.decide(request, "reconcile_executed")
    final, posted = world.settled_once()
    assert outcomes(final) == [("UNCERTAIN", 0), ("DONE", 0)]
    assert posted["grant"] == final["mission.action"][-1]["reconciles"]["grant_id"]
