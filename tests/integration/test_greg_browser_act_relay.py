"""browser.act on a body with confined egress: the approved request crosses the relay, and the relay names it (D31-C)."""
from __future__ import annotations

import json

import pytest

from greg.body import Body
from tests.browser_requirement import no_browser, playwright_api
from tests.greg_fixtures import drop, mission, signed
from tests.integration.test_greg_confined_egress import body_with_confined_egress
from tests.unit.test_greg_browser_act import order, site  # noqa: F401 (fixture)


def test_the_approved_request_crosses_only_the_relay_and_is_journaled_as_browser_act(tmp_path, site):  # noqa: F811
    from greg.capabilities import CapabilityError
    from greg.computer import chromium
    from greg.worker_isolation import WorkerIsolationError, _backend
    if playwright_api() is None:
        no_browser("browser.act needs Python Playwright")
    try:
        chromium()
    except CapabilityError as exc:
        no_browser(str(exc))
    try:
        _backend(require_bubblewrap=True)
    except WorkerIsolationError as exc:
        pytest.skip(f"no bubblewrap network namespaces here: {exc}")
    home, key, body_id = body_with_confined_egress(tmp_path)
    check = {"check_id": "answered", "description": "the shop answered the order", "sensor": {
        "capability": "browser.trace", "params": {"session": "order"}, "target": "web:127.0.0.1"},
        "predicate": {"op": "equals", "field": "act.http_status", "value": 200}}
    drop(home, signed(key, body_id, "MISSION", mission(
        "m:relay-order", checks=[check], capabilities=["browser.trace"], targets=("web:127.0.0.1",),
        strategies=[{"action_id": "buy", "capability": "browser.act", "params": order(site), "target": "web:127.0.0.1",
                     "advances": ["answered"], "rationale": "place the order"}])))
    with Body(home) as body:
        body.boot()
        body.tick()
        [ask] = [e.payload for e in body.journal.replay("decision.requested")]
        assert site.seen == []
        drop(home, signed(key, body_id, "DECISION", {"request_id": ask["request_id"], "answer": "approve"}))
        for _ in range(5):
            out = body.tick()["missions"][0]
            if out["state"] == "ACHIEVED":
                break
    assert out["state"] == "ACHIEVED", out
    assert site.writes() == [("POST", "/order")]
    rows = [json.loads(line) for line in (home / "egress-journal.jsonl").read_text().splitlines()]
    port = int(site.base.rsplit(":", 1)[1])
    assert {(e["identity"], e["host"], e["port"]) for e in rows if e["verdict"] == "ALLOWED"} == {
        ("browser.act", "127.0.0.1", port)}
