"""Founder mode over real HTTP (directive 26.A3, 32.A2; MU-B): capabilities by KNOWN..VERIFIED readiness, computed
from what a real body retained, with typed blockers, beside models, compute, security, evidence, decisions,
authority and health.

The body runs in-process on the canonical ledger and Gate with a per-test Ed25519 key standing in for the founder;
the console serves on loopback. A signed mission writes and reads a note, the separate appraiser verifies its
closure, and the ladder must move exactly as far as that evidence goes.
"""
import re
import threading

import pytest

from greg.body import Body, Layout
from greg.capabilities import SecretBroker
from greg.console import Console, serve
from greg.mission_control import projection
from tests.greg_fixtures import drop, make_body, mission, note_check, signed, workspace, write_strategy
from tests.integration.test_greg_mission_control import SESSIONS, http, owner_session

SECRET = "ghp_readiness-test-value-never-shown"


@pytest.fixture
def founder(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    console = Console(home, key=key)
    server = serve(console, port=0)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    owner_session(console, port)
    yield home, key, body_id, console, port
    SESSIONS.pop(port, None)
    server.shutdown()
    server.server_close()


def run_until(home, state, ticks=12):
    with Body(home) as body:
        body.boot()
        out = None
        for _ in range(ticks):
            missions = body.tick()["missions"]
            out = missions[0] if missions else None
            if out and out["state"] == state:
                return out
    return out


def row(page, capability_id):
    found = re.search(r"<tr><td><code>" + re.escape(capability_id) + r"</code></td>(.*?)</tr>", page, re.S)
    assert found, capability_id
    return found.group(1)


def test_founder_mode_shows_readiness_computed_from_a_real_body(founder):
    home, key, body_id, console, port = founder
    before = {c["capability_id"]: c for c in projection(console)["capabilities"]}
    assert before["fs.write"]["readiness"] == "CREDENTIALLED"            # attached by the catalog, never granted
    assert before["fs.write"]["readiness_blocker"]["kind"] == "NOT_GRANTED"
    assert before["github.pulls"]["readiness_blocker"]["kind"] == "MISSING_CREDENTIAL"

    ws = workspace(home, "m:note")
    drop(home, signed(key, body_id, "MISSION", mission(
        "m:note", checks=[note_check("n", ws / "n.txt", "kept")],
        strategies=[write_strategy("w", "n.txt", "kept", ["n"])], capabilities=["fs.read", "fs.write"])))
    assert run_until(home, "ACHIEVED")["state"] == "ACHIEVED"
    SecretBroker(Layout(home).secrets).put("github_token", SECRET)

    p = projection(console)
    caps = {c["capability_id"]: c for c in p["capabilities"]}
    for cid in ("fs.write", "fs.read"):                                  # action receipt / sensor receipt, appraised
        assert caps[cid]["readiness"] == "VERIFIED" and caps[cid]["readiness_blocker"] is None, caps[cid]
        assert caps[cid]["contract"]["failure_state"]["state"] == "NONE"
    assert caps["github.pulls"]["readiness"] == "CREDENTIALLED"          # the handle is held now; no grant yet
    assert caps["github.pulls"]["contract"]["credentials"] == [{"handle": "github_token", "held": True}]
    assert caps["http.get"]["readiness_blocker"]["kind"] == "NOT_GRANTED"
    summary = p["readiness"]
    assert summary["success"] == 2 and summary["at"]["VERIFIED"] == 2
    assert summary["at_least"]["KNOWN"] == len([c for c in p["capabilities"] if c.get("readiness")])

    _, page = http(port, "/mc/readiness")
    assert "Capabilities by readiness" in page and "Success here is <b>2</b> capabilities VERIFIED" in page
    assert "<span class='cls VERIFIED'>VERIFIED</span>" in row(page, "fs.write")
    assert "NOT_GRANTED" in row(page, "http.get") and "founder" in row(page, "http.get")
    assert "CREDENTIALLED" in row(page, "github.pulls")
    for fact in ("Models", "Compute", "Security", "Evidence", "Decisions required", "Authority", "System health"):
        assert f"<td>{fact}</td>" in page, fact
    assert "ledger chain verified" in page and "1 signed mission envelope(s)" in page
    assert "<th>Live grant in</th>" in page and "<td>m:note</td>" in row(page, "fs.write")
    assert SECRET not in page

    # Detaching withdraws the grant: the ladder falls back, and the exercise and verification stay on record.
    drop(home, signed(key, body_id, "CAPABILITY_DETACH", {"capability_id": "fs.write"}), "detach.json")
    with Body(home) as body:
        body.boot()
        body.tick()
    after = {c["capability_id"]: c for c in projection(console)["capabilities"]}["fs.write"]
    assert after["readiness"] == "CREDENTIALLED" and after["readiness_blocker"]["kind"] == "NOT_GRANTED"
    rungs = {r["rung"]: r for r in after["rungs"]}
    assert rungs["VERIFIED"]["evidence_present"] and not rungs["VERIFIED"]["counted"]
