"""Acceptance H.G7, the anchor item: a TSA cannot hold the Body's main loop past the anchor's deadline.

urllib's ``timeout`` bounds each socket operation, not a request. A TSA that answers one byte at a time, each
inside that per-operation timeout, used to keep ``anchor._post`` (the unconfined path) blocked for as long as it
kept sending. ``_post`` now gives the whole exchange ``TIMEOUT_SECONDS`` of wall-clock time, as the confined
path's subprocess already had. The TSAs here are local plain-HTTP servers on loopback, which ANCHOR_CONFIGURE
allows; the timestamp tokens come from OpenSSL's real RFC 3161 responder.
"""
from __future__ import annotations

import http.server
import threading
import time

import pytest

from greg import anchor
from greg.body import Body
from tests.greg_fixtures import Clock, drop, make_body, signed
from tests.unit.test_greg_anchor import OpenSSLTSA, _make_tsa, pytestmark  # noqa: F401  (needs the openssl CLI)

DEADLINE = 1.5          # the tests shorten TIMEOUT_SECONDS; the rule is the same at the real 10 s
DRIP_PAUSE = 0.4        # well inside the per-operation timeout, so only a whole-request deadline can stop it


class TSA(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, mode: str, responder=None):
        self.mode, self.responder, self.requests = mode, responder, 0
        self.stop = threading.Event()
        super().__init__(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}/"

    def close(self):
        self.stop.set()
        self.shutdown()
        self.server_close()


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        server = self.server
        server.requests += 1
        query = self.rfile.read(int(self.headers["Content-Length"]))
        if server.mode == "hang":                       # accepts the query and never answers
            server.stop.wait(60)
            return
        token = server.responder(self.path, query) if server.responder else b"x" * 2000
        self.send_response(200)
        self.send_header("Content-Type", "application/timestamp-reply")
        self.send_header("Content-Length", str(len(token)))
        self.end_headers()
        if server.mode == "drip":                       # one byte at a time, each inside the socket timeout
            for byte in token:
                if server.stop.wait(DRIP_PAUSE):
                    return
                try:
                    self.wfile.write(bytes([byte]))
                    self.wfile.flush()
                except OSError:
                    return
            return
        self.wfile.write(token)


@pytest.fixture(autouse=True)
def short_deadline(monkeypatch):
    monkeypatch.setattr(anchor, "TIMEOUT_SECONDS", DEADLINE)
    for name in ("no_proxy", "NO_PROXY"):
        monkeypatch.setenv(name, "127.0.0.1,localhost")


@pytest.fixture
def served():
    servers = []

    def serve(mode, responder=None):
        servers.append(TSA(mode, responder))
        return servers[-1]
    yield serve
    for server in servers:
        server.close()


CAP = DEADLINE + 6.0     # how long a test waits before it calls the call held


def _timed(call):
    """(what the call raised or None, seconds it took); a call still running at CAP is reported as held."""
    outcome = {}

    def run():
        start = time.monotonic()
        try:
            call()
        except Exception as exc:  # what the call raised, and how long it took to raise it
            outcome["raised"] = exc
        outcome["took"] = time.monotonic() - start
    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(CAP)
    assert not worker.is_alive(), f"the call was still blocked after {CAP} s (deadline {DEADLINE} s)"
    return outcome.get("raised"), outcome["took"]


def test_a_dripping_tsa_is_abandoned_at_the_deadline(served):
    tsa = served("drip")
    raised, took = _timed(lambda: anchor._post(tsa.url, b"timestamp-query"))
    assert isinstance(raised, anchor.AnchorError) and "within" in str(raised)
    assert took < DEADLINE + 1.0, f"the drip held the call {took:.1f} s past a {DEADLINE} s deadline"


def test_the_abandoned_exchange_stops_at_its_next_chunk(served):
    """The call returns at the deadline; the thread it leaves behind does not keep reading the drip."""
    tsa = served("drip")
    raised, _ = _timed(lambda: anchor._post(tsa.url, b"timestamp-query"))
    assert isinstance(raised, anchor.AnchorError)
    lingering = lambda: [t for t in threading.enumerate() if t.name == "greg-anchor-post"]
    end = time.monotonic() + DRIP_PAUSE * 5
    while lingering() and time.monotonic() < end:
        time.sleep(0.05)
    assert not lingering(), "the abandoned exchange kept reading the TSA"


def test_a_tsa_that_never_answers_is_abandoned_at_the_deadline(served):
    tsa = served("hang")
    raised, took = _timed(lambda: anchor._post(tsa.url, b"timestamp-query"))
    assert raised is not None and took < DEADLINE + 1.0


def test_a_prompt_answer_is_returned_whole(served):
    tsa = served("prompt")
    assert anchor._post(tsa.url, b"timestamp-query") == b"x" * 2000


def test_an_oversized_answer_is_still_refused(served, monkeypatch):
    monkeypatch.setattr(anchor, "MAX_RESPONSE_BYTES", 1000)
    tsa = served("prompt")
    with pytest.raises(anchor.AnchorError, match="too large"):
        anchor._post(tsa.url, b"timestamp-query")


def _configure(home, key, body_id, tsa_dir, url):
    drop(home, signed(key, body_id, "ANCHOR_CONFIGURE",
                      {"tsa_url": url, "tsa_roots_pem": (tsa_dir / "root.crt").read_text()}))


def test_the_bodys_tick_records_a_failure_and_returns_when_the_tsa_drips(tmp_path, served):
    """The Body's own tick: the drip costs it at most the deadline, the failure is recorded, and no anchor is
    recorded without a verified token. A prompt real TSA then anchors once the interval has passed."""
    home, key, body_id, _ = make_body(tmp_path)
    responder = OpenSSLTSA(_make_tsa(tmp_path / "tsa", "GREG test TSA"))
    drip = served("drip", responder)
    _configure(home, key, body_id, responder.directory, drip.url)
    clock = Clock()
    body = Body(home, clock=clock).__enter__()
    raised, took = _timed(lambda: body.tick())       # a held tick fails here, and the Body is left unclosed:
    try:                                             # closing would wait on the tick that is still blocked
        assert raised is None and took < DEADLINE + 5.0, f"one tick took {took:.1f} s against a dripping TSA"
        [failure] = [e.payload for e in body.journal.replay("proof.anchor_failed")]
        assert "within" in failure["error"] and not body.journal.replay("proof.anchored")
        prompt = served("prompt", responder)
        _configure(home, key, body_id, responder.directory, prompt.url)
        body.tick()                                  # the interval since the failure has not passed
        assert prompt.requests == 0
        clock.advance(anchor.DEFAULT_INTERVAL_MINUTES * 60 + 1)
        body.tick()
        [anchored] = [e.payload for e in body.journal.replay("proof.anchored")]
        assert prompt.requests == 1 and anchored["tsa_url"] == prompt.url
        report = anchor.verify(body.journal)
        assert report["verified"] == 1 and not report["invalid"] and not report["rewritten"]
    finally:
        body.__exit__(None, None, None)
