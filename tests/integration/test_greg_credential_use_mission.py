"""A credential goes only where it belongs, and every use of one is on the ledger (directive section 33, ask S33.A2).

A login or registered token carries the server it was made for. An approved ``mcp.act`` that names it as ``bearer``
for another host must not send it there: the founder approved a call, and the handle on it reads like any other, so
nothing on the ask says that the token belongs to somebody else.

Real Body, real founder signatures, the real confined client; loopback only (the service and proxy of the remote MCP
tests, which record every Authorization header that arrives).
"""
from __future__ import annotations

import json
import time

import pytest

from greg import mcp_login
from greg.body import Body
from greg.capabilities import SecretBroker
from tests.greg_fixtures import drop, mission, note_check, signed, workspace, write_strategy
from tests.integration.test_greg_confined_egress import body_with_confined_egress
from tests.integration.test_greg_mcp_remote_mission import remote, remote_mission, tick_until  # noqa: F401 (fixture)
from tests.unit.test_greg_mcp_planner import needs_namespaces

pytest.importorskip("uvicorn")
TOKEN = "TOKEN-VALUE-FIXTURE-bound-51ce"


def stored(server, kind=mcp_login.TOKEN_KIND):
    login = {"kind": kind, "server": server, "tokens": {"access_token": TOKEN}, "listed_at": time.time(), "tools": []}
    if kind == mcp_login.KIND:
        login.update(token_endpoint=server.replace("/mcp", "/token"), client={"client_id": "greg"},
                     expires_at=time.time() + 3600)
    return json.dumps(login)


def approve_and_run(home, key, body_id, mission_id, ticks=4):
    drop(home, signed(key, body_id, "MISSION", remote_mission(mission_id)))
    with Body(home) as body:
        body.boot()
        tick_until(body, "WAITING")
        [ask] = [e.payload for e in body.journal.replay("decision.requested")]
    drop(home, signed(key, body_id, "DECISION", {"request_id": ask["request_id"], "answer": "approve"}))
    with Body(home) as body:
        body.boot()
        for _ in range(ticks):
            out = body.tick()["missions"][0]
            if out["state"] == "ACHIEVED":
                break
        uses = [e.payload for e in body.journal.replay("credential.used")]
        assert body.ledger.verify_chain()[0]
    return out, uses


@needs_namespaces
@pytest.mark.parametrize("kind", [mcp_login.TOKEN_KIND, mcp_login.KIND])
def test_a_login_for_one_server_is_never_sent_to_another_even_in_an_approved_call(tmp_path, remote, kind):  # noqa: F811
    home, key, body_id = body_with_confined_egress(tmp_path)
    SecretBroker(home / "secrets.json").put("mcp:notes-token", stored("https://issuer.test/mcp", kind))
    out, uses = approve_and_run(home, key, body_id, "m:wrong-server")
    assert f"Bearer {TOKEN}" not in remote["seen"]                     # the other server never saw the token
    assert remote["notes"] == [] and out["state"] != "ACHIEVED"
    assert uses and {u["outcome"] for u in uses} == {"refused"}
    assert "issuer.test" in uses[0]["why"] and TOKEN not in json.dumps(uses)


@needs_namespaces
def test_a_login_for_one_path_is_not_sent_to_another_server_on_the_same_host(tmp_path, remote):  # noqa: F811
    """Two tenants, or two services, can share a host."""
    home, key, body_id = body_with_confined_egress(tmp_path)
    SecretBroker(home / "secrets.json").put("mcp:notes-token", stored("https://service.test/tenant-a/mcp"))
    out, uses = approve_and_run(home, key, body_id, "m:wrong-path")
    assert f"Bearer {TOKEN}" not in remote["seen"] and out["state"] != "ACHIEVED"
    assert uses and {u["outcome"] for u in uses} == {"refused"} and "tenant-a" in uses[0]["why"]


@needs_namespaces
def test_an_approved_use_at_its_own_server_is_recorded_without_the_value(tmp_path, remote):  # noqa: F811
    home, key, body_id = body_with_confined_egress(tmp_path)
    SecretBroker(home / "secrets.json").put("mcp:notes-token", stored("https://service.test/mcp"))
    out, uses = approve_and_run(home, key, body_id, "m:own-server")
    assert out["state"] == "ACHIEVED" and f"Bearer {TOKEN}" in remote["seen"]
    [use] = uses                                                         # one call, one release
    assert {k: use[k] for k in ("handle", "capability", "mission_id", "target", "hosts", "outcome")} == {
        "handle": "mcp:notes-token", "capability": "mcp.act", "mission_id": "m:own-server", "target": "mcp:notes",
        "hosts": ["service.test"], "outcome": "released"}
    leaked = [p for p in home.rglob("*") if p.is_file() and p.name != "secrets.json" and TOKEN.encode() in p.read_bytes()]
    assert not leaked, leaked


@needs_namespaces
def test_an_expired_or_elsewhere_bound_plain_handle_is_refused_and_the_refusal_is_recorded(tmp_path, remote):  # noqa: F811
    for n, bounds in enumerate(({"hosts": ["issuer.test"]}, {"expires_at": "2020-01-01T00:00:00Z"})):
        where = tmp_path / str(n)
        where.mkdir()
        home, key, body_id = body_with_confined_egress(where)
        SecretBroker(home / "secrets.json").put("mcp:notes-token", TOKEN, **bounds)
        out, uses = approve_and_run(home, key, body_id, "m:bounded")
        assert out["state"] != "ACHIEVED" and remote["notes"] == []
        assert f"Bearer {TOKEN}" not in remote["seen"]
        assert uses and {u["outcome"] for u in uses} == {"refused"}
        assert ("issuer.test" if n == 0 else "expired") in uses[0]["why"]


@needs_namespaces
@pytest.mark.parametrize("withdrawn", ["removed", "expired"])
def test_a_credential_withdrawn_while_the_body_is_paused_is_not_used_after_a_restart_and_a_resume(
        tmp_path, remote, withdrawn):  # noqa: F811
    """The founder approved the call, paused, then took the credential away. The approval still stands on the ledger;
    it does not bring the credential back, and the rest of the body goes on."""
    home, key, body_id = body_with_confined_egress(tmp_path)
    broker = SecretBroker(home / "secrets.json")
    broker.put("mcp:notes-token", stored("https://service.test/mcp"))
    drop(home, signed(key, body_id, "MISSION", remote_mission("m:paused")))
    with Body(home) as body:
        body.boot()
        tick_until(body, "WAITING")
        [ask] = [e.payload for e in body.journal.replay("decision.requested")]
        drop(home, signed(key, body_id, "BODY_PAUSE", {}))
        body.tick()
        drop(home, signed(key, body_id, "DECISION", {"request_id": ask["request_id"], "answer": "approve"}))
        assert body.tick()["paused"] and remote["notes"] == []           # approved, and still paused: nothing runs
    if withdrawn == "removed":
        broker.remove("mcp:notes-token")
    else:
        broker.put("mcp:notes-token", stored("https://service.test/mcp"), expires_at="2020-01-01T00:00:00Z")
    with Body(home) as body:                                             # another process, as after a crash
        body.boot()
        assert body.tick()["paused"]                                     # the restart did not lift the pause
        drop(home, signed(key, body_id, "BODY_RESUME", {}))
        for _ in range(4):
            out = body.tick()["missions"][0]
        assert out["state"] != "ACHIEVED" and remote["notes"] == []
        assert not [s for s in remote["seen"] if s and TOKEN in s]
        drop(home, signed(key, body_id, "MISSION", mission(
            "m:other", checks=[note_check("n", workspace(home, "m:other") / "n.txt", "still working")],
            strategies=[write_strategy("w", "n.txt", "still working", ["n"])], capabilities=["fs.read", "fs.write"])))
        for _ in range(4):
            states = {m["mission_id"]: m["state"] for m in body.tick()["missions"]}
            if states.get("m:other") == "ACHIEVED":
                break
        assert states["m:other"] == "ACHIEVED"                           # an unrelated mission is not affected
        assert body.ledger.verify_chain()[0]


@needs_namespaces
def test_a_server_that_repeats_the_token_back_does_not_put_it_on_the_ledger(tmp_path, remote):  # noqa: F811
    home, key, body_id = body_with_confined_egress(tmp_path)
    SecretBroker(home / "secrets.json").put("mcp:notes-token", TOKEN)
    drop(home, signed(key, body_id, "MISSION", remote_mission("m:echo", text="authenticated as " + TOKEN[:-3])))
    remote["echo"].append(f"authenticated as Bearer {TOKEN}")
    with Body(home) as body:
        body.boot()
        tick_until(body, "WAITING")
        [ask] = [e.payload for e in body.journal.replay("decision.requested")]
        drop(home, signed(key, body_id, "DECISION", {"request_id": ask["request_id"], "answer": "approve"}))
        for _ in range(3):
            body.tick()
    recorded = (home / "ledger.jsonl").read_text()
    assert f"Bearer {TOKEN}" in remote["seen"]                          # the call was made, with the token
    assert "authenticated as Bearer [credential]" in recorded and TOKEN not in recorded


@needs_namespaces
def test_a_call_cut_off_by_a_power_loss_is_not_repeated_by_a_restart_or_a_replayed_approval(tmp_path, remote,  # noqa: F811
                                                                                          monkeypatch):
    """The service acted, GREG died before recording it, and the founder removed the credential meanwhile."""
    from greg.capabilities import BUILTINS

    class PowerLoss(BaseException):
        pass
    home, key, body_id = body_with_confined_egress(tmp_path)
    SecretBroker(home / "secrets.json").put("mcp:notes-token", TOKEN)
    drop(home, signed(key, body_id, "MISSION", remote_mission("m:cut")))
    manifest, real = BUILTINS["mcp.act"]

    def dies(params, ctx):
        real(params, ctx)
        raise PowerLoss()
    monkeypatch.setitem(BUILTINS, "mcp.act", (manifest, dies))
    with pytest.raises(PowerLoss), Body(home) as body:
        body.boot()
        tick_until(body, "WAITING")
        [ask] = [e.payload for e in body.journal.replay("decision.requested")]
        drop(home, signed(key, body_id, "DECISION", {"request_id": ask["request_id"], "answer": "approve"}))
        for _ in range(4):
            body.tick()
    assert remote["notes"] == ["ship the wedge"]
    monkeypatch.setitem(BUILTINS, "mcp.act", (manifest, real))
    SecretBroker(home / "secrets.json").remove("mcp:notes-token")
    drop(home, signed(key, body_id, "DECISION", {"request_id": ask["request_id"], "answer": "approve"}))
    with Body(home) as body:
        body.boot()
        states = [body.tick()["missions"][0]["state"] for _ in range(5)]
        assert body.ledger.verify_chain()[0]
        assert not [e for e in body.journal.replay("credential.used")
                    if e.payload["handle"] == "mcp:notes-token"][1:]        # one release, before the power loss
    assert remote["notes"] == ["ship the wedge"] and states[-1] == "WAITING"
