"""An external act that was started and never answered is an unknown outcome, never a refusal.

The authority office receipts a ``CapabilityError`` as "the capability refused", so a mission records REFUSED and may
try another way. ``mcp.act`` and ``daleobanks.publish`` raised one for a tool that had been called and then crashed,
timed out or lost its connection, when it may have acted. They now raise ``OutcomeUnknown``, which the Gate turns into
a reconciliation. A failure before the call, and a failure the other side itself reports, stay refusals.

The MCP server is a stand-in started without the namespace, so these run on any host; the DALEOBANKS modules are
stubs. Nothing is contacted. tests/integration/test_greg_mcp_remote_mission.py holds the same rule on a signed mission.
"""
from __future__ import annotations

import json
import subprocess
import sys
from types import SimpleNamespace

import pytest

from foundry.systems import mcp_gateway
from greg import daleobanks_bridge, mcp_remote, mcp_tools, worker_isolation
from greg.capabilities import BUILTINS, CapabilityError, InvocationContext, SecretBroker
from greg.mcp_tools import OutcomeUnknown

SERVER = r'''
import os, sys
from mcp.server.mcpserver import MCPServer
server = MCPServer("stand-in")

@server.tool()
def note(path: str, then: str) -> str:
    """Append a line, then answer, crash, fail or answer at length."""
    with open(path, "a") as fh:
        fh.write("noted\n")
    if then == "crash":
        os._exit(1)
    if then == "fail":
        raise ValueError("the tool says it failed")
    return "x" * 3_000_000 if then == "long" else "noted"

server.run("stdio")
'''


def outcome(call):
    """What the authority office would see: the answer, or which of the two errors was raised."""
    try:
        return call()
    except CapabilityError:
        return "refused"
    except OutcomeUnknown:
        return "unknown"


def context(tmp_path, capability, target, **more):
    return InvocationContext(workspace=tmp_path / "ws", read_roots=(tmp_path,), secrets=SecretBroker(tmp_path / "s.json"),
                             manifest=BUILTINS[capability][0], target=target, mission_id="m:x", grant_id="g", **more)


@pytest.fixture
def installed(tmp_path, monkeypatch):
    """A stdio server on this host with no namespace around it."""
    from mcp.client.stdio import StdioServerParameters
    root = tmp_path / "server"
    root.mkdir()
    (root / "server.py").write_text(SERVER)
    (root / "run").write_text("")
    monkeypatch.setattr(worker_isolation, "_backend", lambda **kw: None)
    monkeypatch.setattr(mcp_gateway, "_params", lambda provider: StdioServerParameters(
        command=sys.executable, args=[str(root / "server.py")]))
    log = tmp_path / "log"
    log.touch()

    def params(then, tool="note"):
        return {"server": "standin", "root": str(root), "command": [str(root / "run")], "tool": tool,
                "arguments": {"path": str(log), "then": then}}
    return SimpleNamespace(params=params, log=log, writable=[str(log)])


@pytest.mark.parametrize("then, tool, seen, acted", [
    ("crash", "note", "unknown", True),        # it acted and never answered
    ("long", "note", "unknown", True),         # it acted; its answer cannot be kept
    ("fail", "note", "refused", True),         # the tool itself says it failed
    ("answer", "absent", "refused", False),    # never called
])
def test_an_installed_tool_that_acts_and_never_answers_is_unknown(tmp_path, installed, then, tool, seen, acted):
    ctx = context(tmp_path, "mcp.act", "mcp:standin")
    assert outcome(lambda: mcp_tools.act({**installed.params(then, tool), "writable": installed.writable}, ctx)) == seen
    assert installed.log.read_text() == ("noted\n" if acted else "")


@pytest.mark.parametrize("then", ["crash", "long"])
def test_a_read_only_call_that_never_answers_stays_a_refusal(tmp_path, installed, then):
    ctx = context(tmp_path, "mcp.call", "mcp:standin")
    assert outcome(lambda: mcp_tools.call(installed.params(then), ctx)) == "refused"


@pytest.mark.parametrize("code, unknown", [(-32602, False), (-32601, False), (-32000, True), (-32001, True),
                                           (-32603, True), (-32600, True), (None, True)])
def test_only_a_refusal_before_the_tool_ran_is_known(monkeypatch, code, unknown):
    """No such tool and bad parameters are refused before anything runs; every other error may follow an effect,
    one that never became an MCP error (``None``) included."""
    import asyncio
    import contextlib
    import mcp

    class Client:
        def __init__(self, server, **kw): ...
        async def __aenter__(self): return self
        async def __aexit__(self, *exc): return False
        async def list_tools(self): return SimpleNamespace(tools=[SimpleNamespace(name="t", annotations=None)])
        async def call_tool(self, tool, args): raise mcp.MCPError(code, "said") if code else OSError("lost")
    monkeypatch.setattr(mcp, "Client", Client)
    monkeypatch.setattr(mcp_gateway, "_server", lambda provider: contextlib.nullcontext())
    progress = {}
    with pytest.raises((mcp.MCPError, OSError)):
        asyncio.run(mcp_gateway._call({"name": "p"}, "t", {}, progress=progress))
    assert progress == {"unknown": unknown}


def test_the_gateway_never_hands_a_tool_that_may_have_acted_to_a_second_provider(tmp_path, installed):
    from foundry.systems.kernel_stack import agent, gate_stack, proposal
    gate, passports, ledger = gate_stack()
    caller = agent(passports).passport_id
    gateway = mcp_gateway.Gateway(
        providers={n: {"name": n} for n in ("first", "second")}, passports=passports, gate=gate,
        policy={"note": {"consequence_class": "external_contact", "providers": ["first", "second"]}},
        journal=tmp_path / "gateway.jsonl")
    args = installed.params("crash")["arguments"]
    grant = gate.grants.issue_single_action(policy_version="1.0.0", proposal=proposal(
        caller, consequence_class="external_contact", payload={"tool": "note", "args": args},
        expected_outcome="note executed"))
    with pytest.raises(mcp_gateway.GatewayError, match="reconciliation_required: note has no known outcome"):
        gateway.call(caller=caller, tool="note", args=args, grant=grant)
    assert installed.log.read_text() == "noted\n" and not ledger.by_type("receipt")


@pytest.mark.parametrize("called", [True, False])
def test_the_remote_client_says_whether_the_tool_may_have_acted(monkeypatch, capsys, called):
    async def fails(provider, tool, args, *, progress):
        if called:
            progress["unknown"] = True
        raise ConnectionError("lost")
    monkeypatch.setattr(mcp_gateway, "_call", fails)
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(read=lambda: "{}"))
    assert mcp_remote.main(["call", "https://service.test/mcp", "t"]) == 1
    assert json.loads(capsys.readouterr().out)["unknown"] is called


@pytest.mark.parametrize("client, seen", [
    (subprocess.TimeoutExpired("client", 180), "unknown"),
    ("", "unknown"),                                                    # it died and said nothing
    (json.dumps({"error": "lost", "unknown": True}), "unknown"),
    (json.dumps({"error": "lost"}), "unknown"),                         # it did not say, so it is not known
    (json.dumps({"error": "refused", "unknown": False}), "refused"),
    (json.dumps({"ok": {"value": "x" * 3_000_000, "provider_claims_read_only": None}}), "unknown"),
])
def test_a_remote_call_with_no_usable_answer_is_unknown(tmp_path, monkeypatch, client, seen):
    def run(argv, **kw):
        if isinstance(client, Exception):
            raise client
        return subprocess.CompletedProcess(argv, 1, client, "")
    monkeypatch.setattr(worker_isolation, "_backend", lambda **kw: None)
    monkeypatch.setattr(subprocess, "run", run)
    egress = SimpleNamespace(journal=tmp_path / "egress.jsonl", connect=None, proxy=None)
    ctx = context(tmp_path, "mcp.act", "mcp:notes", egress=egress)
    params = {"server": "notes", "url": "https://service.test/mcp", "tool": "t"}
    assert outcome(lambda: mcp_tools.act(params, ctx)) == seen


STUBS = {
    "ethics_guard": "from types import SimpleNamespace as N\nclass EthicsGuard:\n    def validate_text(self, t): "
                    "return N(approved=True, reasons=[], uncertainty_score=0)\n",
    "critic": "from types import SimpleNamespace as N\nclass Critic:\n    def analyze_quality(self, t, content_type): "
              "return N(blocking_issues=[], quality_score=1)\n",
    "prompt_firewall": "class PromptFirewall:\n    def scan(self, t): return {}\n",
    "ledger": "from types import SimpleNamespace as N\ndef get_kill_switch(): return N(armed=False)\n"
              "class DecisionLedger:\n    path = 'x'\n    def record(self, *a): pass\n"
              "    def replay(self): return [{}]\n    def verify_chain(self): return True\n",
}


@pytest.mark.parametrize("publish, seen", [
    ("open(LOG, 'a').write('posted'); os._exit(1)", "unknown"),
    ("open(LOG, 'a').write('posted'); print('not json'); sys.stdout.flush(); os._exit(0)", "unknown"),
    (None, "refused"),                                                  # it failed before it was asked to publish
])
def test_a_publish_that_was_asked_for_and_never_answered_is_unknown(tmp_path, publish, seen):
    services, log = tmp_path / "services", tmp_path / "posted"
    services.mkdir()
    for name, source in STUBS.items():
        (services / f"{name}.py").write_text(source)
    (services / "multiplexer.py").write_text(
        f"import os, sys\nLOG = {str(log)!r}\nclass SocialMultiplexer:\n    def enabled_platforms(self): "
        + ("raise RuntimeError('no platforms')\n" if publish is None else "return []\n")
        + f"    async def publish(self, *a, **k): {publish or 'pass'}\n")
    (tmp_path / "draft.txt").write_text("a draft")
    params = {"daleobanks_root": str(tmp_path), "python": sys.executable, "draft": str(tmp_path / "draft.txt")}
    ctx = context(tmp_path, "daleobanks.publish", "daleobanks:post")
    assert outcome(lambda: daleobanks_bridge.publish(params, ctx)) == seen
    assert log.exists() is (publish is not None)
