"""Mission D (D.G10): the research_post composition runs end to end on the Body, not only as a structure.

One founder-signed mission: a real Chromium session operates a page served on loopback by this test
(``browser.session``) -> ``record-facts`` writes the browser receipt's ``extracted`` object into the mission's
workspace through a typed ``bind`` edge -> a content worker (``worker.commission``, document mode) drafts from
that file -> DALEOBANKS's checks run in their own interpreter (``daleobanks.verify``) and the Task Fabric's
evaluator asks the Mind about every sentence (``worker.appraise``) -> the publish request (``daleobanks.publish``,
external contact) stops at one founder decision -> after a signed approve it meets DALEOBANKS's own disarmed gate,
and the mission closes on the projected outcome (``publish_outcome_known``) with a VERIFIED separate appraisal.

Before this file, tests/unit/test_greg_bindings.py only validated the template's structure; no test ran the chain.

In-process Body with a test clock, a per-test Ed25519 key (not Alfonso's), a scripted worker double that reads its
own inputs, and a DALEOBANKS fixture root: a stand-in ``services`` package run by the bridge in a separate
interpreter, whose kill switch is disarmed, so nothing is ever posted. Where UNIIMENTE_DALEOBANKS_ROOT names a
DALEOBANKS checkout with an installed interpreter, the same chain also runs against the organ's own code (its
EthicsGuard, Critic, PromptFirewall, DecisionLedger and SocialMultiplexer), never armed. The browser and the page are
real. SANDBOX_VERIFIED. No model, credential or outside network.
"""
from __future__ import annotations

from datetime import datetime, timezone
import http.server
import json
import os
from pathlib import Path
import sys
import textwrap
import threading

import pytest

from greg import computer, templates, workers
from greg.body import Body
from greg.capabilities import CapabilityError
from tests.browser_requirement import no_browser, playwright_api
from tests.greg_fixtures import Clock, drop, host_worker_confinement, make_body, signed, workspace

ORDER = "widget-note"
MID = "m:research-widget-note"
PAGE = b"""<html><head><title>widget-lib</title></head><body>
<h1 id=title>widget-lib 4.2.0 released</h1><p id=previous>The previous release was 4.1.0.</p>
<img src="http://third.party.invalid/pixel.gif"></body></html>"""
CLAIMS = [("widget-lib 4.2.0 released.", "widget-lib 4.2.0 released"),
          ("The previous release was 4.1.0.", "The previous release was 4.1.0.")]


@pytest.fixture(scope="module", autouse=True)
def _a_real_browser():
    """A skip without Playwright or Chromium, a failure under GREG_REQUIRE_BROWSER=1 (tests/browser_requirement.py)."""
    if playwright_api() is None:
        no_browser("browser.session needs Python Playwright")
    try:
        computer.chromium()
    except CapabilityError as exc:
        no_browser(f"browser.session found no Chromium: {exc}")


@pytest.fixture
def site():
    hits = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(200 if self.path == "/" else 404)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(PAGE if self.path == "/" else b"not found")

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/", hits
    server.shutdown()


# A DALEOBANKS fixture root. The bridge runs it exactly as it runs the organ: its own interpreter
# (``.venv/bin/python``), PYTHONPATH at the root, LEDGER_PATH in the mission's workspace. Its content checks
# approve; its kill switch is disarmed, so its multiplexer ledgers the request and dry-runs it.
ORGAN = {
    "services/__init__.py": "",
    "services/ethics_guard.py": """
        class _R:
            approved, reasons, uncertainty_score = True, [], 0.0
        class EthicsGuard:
            def validate_text(self, text):
                return _R()
    """,
    "services/critic.py": """
        class _R:
            blocking_issues, quality_score = [], 1.0
        class Critic:
            def analyze_quality(self, text, content_type="reply"):
                return _R()
    """,
    "services/prompt_firewall.py": """
        class PromptFirewall:
            def scan(self, text):
                return {"risk": 0.0, "patterns": []}
    """,
    "services/ledger.py": """
        import hashlib, json, os
        class DecisionLedger:
            def __init__(self):
                self.path = os.environ["LEDGER_PATH"]
            def replay(self):
                if not os.path.exists(self.path):
                    return []
                return [json.loads(line) for line in open(self.path, encoding="utf-8") if line.strip()]
            def record(self, event, payload=None):
                entries = self.replay()
                entry = {"seq": len(entries) + 1, "event": event, "payload": payload,
                         "prev_hash": entries[-1]["hash"] if entries else "0" * 64}
                entry["hash"] = hashlib.sha256(json.dumps(entry, sort_keys=True).encode()).hexdigest()
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(entry) + "\\n")
            def record(self, event, payload=None):
                return self.append(event, payload or {})
            def verify_chain(self):
                prev = "0" * 64
                for e in self.replay():
                    body = {k: v for k, v in e.items() if k != "hash"}
                    if e["prev_hash"] != prev or hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest() != e["hash"]:
                        return False
                    prev = e["hash"]
                return True
        class _Switch:
            armed = False
        def get_kill_switch():
            return _Switch()
    """,
    "services/multiplexer.py": """
        from services.ledger import DecisionLedger, get_kill_switch
        class _Result:
            def __init__(self, post_id, dry_run):
                self.post_id, self.dry_run = post_id, dry_run
        class SocialMultiplexer:
            def enabled_platforms(self):
                return ["x"]
            async def publish(self, text, kind="post", metadata=None):
                ledger = DecisionLedger()
                ledger.record("publish_attempt", {"platform": "x", "chars": len(text), **(metadata or {})})
                live = get_kill_switch().armed
                ledger.record("publish_result", {"platform": "x", "dry_run": not live})
                return {"x": _Result("dry-run-1", not live)}
    """,
}


def daleobanks_root(root: Path) -> Path:
    for rel, text in ORGAN.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(textwrap.dedent(text))
    (root / ".venv" / "bin").mkdir(parents=True)
    os.symlink(sys.executable, root / ".venv" / "bin" / "python")
    return root


class ReadingWorker:
    """Test double, never presented as a frontier worker: it drafts only from the input files GREG gave it."""
    name = "scripted-test-double"

    def __init__(self):
        self.calls, self.read = 0, {}

    def available(self):
        return True, ""

    def run(self, order, cwd):
        self.calls += 1
        self.read = {p.name: p.read_text() for p in sorted((Path(cwd) / "inputs").iterdir())}
        source = self.read["facts.json"]
        claims = [{"text": text, "quotes": [{"input": "facts.json", "quote": quote}]}
                  for text, quote in CLAIMS if quote in source]
        (Path(cwd) / "post.txt").write_text(" ".join(c["text"] for c in claims))
        (Path(cwd) / "post.claims.json").write_text(json.dumps(claims))
        return workers.WorkerReport(self.name, self.name, 0, 0.1, 0.0, claim={"confidence": 1.0})


# The organ itself, where a checkout with an installed interpreter is named (as tests/unit/test_greg_daleobanks_bridge.py
# reads it); without one that run skips and the fixture root above still runs the whole chain.
REAL_ROOT = os.environ.get("UNIIMENTE_DALEOBANKS_ROOT")
REAL_PYTHON = os.environ.get("UNIIMENTE_DALEOBANKS_PYTHON") or (REAL_ROOT and str(Path(REAL_ROOT) / ".venv/bin/python"))


@pytest.fixture(params=["fixture-root", "daleobanks-organ"])
def organ(request, tmp_path):
    """(DALEOBANKS root, its interpreter or None for the root's own .venv)."""
    if request.param == "fixture-root":
        return daleobanks_root(tmp_path / "daleobanks"), None
    if not (REAL_ROOT and REAL_PYTHON and os.access(REAL_PYTHON, os.X_OK)):
        pytest.skip("set UNIIMENTE_DALEOBANKS_ROOT (and UNIIMENTE_DALEOBANKS_PYTHON) to a DALEOBANKS checkout")
    return Path(REAL_ROOT).resolve(), REAL_PYTHON


def _spec(url, organ, home, python=None):
    spec = templates.research_post(
        url=url, session="widget", order=ORDER, brief="Note the widget-lib release.",
        steps=[{"op": "extract", "selector": "#title", "as": "title"},
               {"op": "extract", "selector": "#previous", "as": "previous"}],
        expect={"op": "exists", "field": "extracted.title"}, daleobanks_root=str(organ),
        workspace_root=Path(home) / "workspace", budget_usd=1.0)
    next(s for s in spec["strategies"] if s["action_id"] == "draft-post")["params"]["provider"] = "scripted"
    if python:          # the organ's own interpreter, signed into both DALEOBANKS steps as daleobanks_post allows
        next(c for c in spec["success_checks"] if c["check_id"] == "draft_verified")["sensor"]["params"]["python"] = python
        next(s for s in spec["strategies"] if s["action_id"] == "request-publish")["params"]["python"] = python
    return spec


def _ticks(body, clock, n, until=()):
    for _ in range(n):
        clock.advance(30)
        state = body.tick()["missions"][0]["state"]
        if state in until:
            return state
    return state


def _payloads(body, kind, **match):
    return [e.payload for e in body.journal.replay(kind)
            if all(e.payload.get(k) == v for k, v in match.items())]


def test_the_research_post_chain_runs_from_a_real_page_to_one_publish_decision_and_a_known_outcome(
        tmp_path, monkeypatch, site, organ):
    url, hits = site
    root, python = organ
    home, key, body_id, _ = make_body(tmp_path, read_roots=[root], worker_confinement=host_worker_confinement())
    worker = ReadingWorker()
    monkeypatch.setitem(workers.PROVIDERS, "scripted", worker)
    spec = _spec(url, root, home, python)
    drop(home, signed(key, body_id, "MISSION", spec), "mission.json")
    facts = workspace(home, MID) / "facts.json"
    draft = next(s for s in spec["strategies"] if s["action_id"] == "draft-post")
    assert draft["params"]["inputs"] == [str(facts)]                      # the worker reads the mission's own file

    clock = Clock(datetime.now(timezone.utc))
    with Body(home, clock=clock) as body:
        body.boot()
        assert _ticks(body, clock, 10, until=("WAITING", "BLOCKED", "FAILED", "EXHAUSTED")) == "WAITING"
        actions = {p["action_id"]: p for p in _payloads(body, "mission.action", mission_id=MID, status="DONE")}
        assert set(actions) == {"operate-browser", "record-facts", "draft-post"}
        receipts = {r.hash: r.payload["result"]["output"] for r in body.ledger.by_type("receipt")}

        # 1. A real browser operated the page this test served; its receipt holds the extracted values.
        browsed = receipts[actions["operate-browser"]["receipt"]]
        assert browsed["status"] == "COMPLETED" and hits.count("/") >= 1
        assert browsed["extracted"] == {"title": "widget-lib 4.2.0 released",
                                        "previous": "The previous release was 4.1.0."}

        # 2. record-facts bound that receipt's `extracted` field, typed, and wrote it into the mission's workspace.
        binding = actions["record-facts"]["bindings"][0]
        assert binding["from_receipt"] == actions["operate-browser"]["receipt"]
        assert binding["field"] == "extracted" and binding["param"] == "content"
        assert json.loads(facts.read_text()) == browsed["extracted"]

        # 3. The worker's only input is that file, and what it read is exactly what the mission wrote.
        evidence = json.loads((workspace(home, MID) / "work-orders" / ORDER / "evidence.json").read_text())
        assert evidence["order"]["inputs"] == [str(facts)]
        assert worker.calls == 1 and worker.read == {"facts.json": facts.read_text()}

        # 4. DALEOBANKS verified the draft against the facts; the evaluator accepted every sentence.
        observed = {}
        for p in _payloads(body, "mission.observed", mission_id=MID):
            observed[p["check_id"]] = p["passed"]
        assert observed["retrieved"] and observed["facts_recorded"]
        assert observed["draft_verified"] and observed["draft_appraised"]
        assert observed.get("publish_outcome_known") is False

        # 5. The publish request stops at exactly one founder decision, and nothing has been asked of DALEOBANKS.
        requests = _payloads(body, "decision.requested", mission_id=MID)
        assert len(requests) == 1 and requests[0]["kind"] == "APPROVAL"
        assert requests[0]["action_id"] == "request-publish" and "daleobanks.publish" in requests[0]["why_now"]
        assert not (workspace(home, MID) / "daleobanks" / "decision_ledger.jsonl").exists()
        request_id = requests[0]["request_id"]

    drop(home, signed(key, body_id, "DECISION", {"request_id": request_id, "answer": "approve",
                                                 "reason": "per-test key: request the publish"}), "decision.json")
    with Body(home, clock=clock) as body:
        body.boot()
        assert _ticks(body, clock, 8, until=("ACHIEVED", "BLOCKED", "FAILED", "EXHAUSTED")) == "ACHIEVED"
        published = [p for p in _payloads(body, "mission.action", mission_id=MID, status="DONE")
                     if p["action_id"] == "request-publish"]
        assert len(published) == 1
        receipts = {r.hash: r.payload["result"]["output"] for r in body.ledger.by_type("receipt")}
        outcome = receipts[published[0]["receipt"]]
        # DALEOBANKS's own disarmed gate decided: ledgered, dry-run, nothing posted, reported as a block.
        assert outcome["status"] == "BLOCKED_BY_DALEOBANKS" and outcome["published"] == {}
        assert outcome["daleobanks_ledger"]["chain_ok"] is True and outcome["authority_created"] is False
        known = [p for p in _payloads(body, "mission.observed", mission_id=MID)
                 if p["check_id"] == "publish_outcome_known"]
        assert known[-1]["passed"] is True
        assert len(_payloads(body, "decision.requested", mission_id=MID)) == 1     # never re-asked
        verdicts = _payloads(body, "mission.appraised", mission_id=MID)
        assert verdicts and verdicts[-1]["verdict"] == "VERIFIED", verdicts[-1]["findings"]
        assert worker.calls == 1                                                    # no second draft
        assert body.ledger.verify_chain()[0]
