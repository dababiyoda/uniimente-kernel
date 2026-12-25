"""What ``greg.tools`` does live (``WO-0011``): no effect without the Kernel, honest refusals, STOP and timeouts."""
from __future__ import annotations

import os
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from greg import isolation
from greg.capabilities import CapabilityManifest, InvocationContext, SecretBroker, run_isolated
from greg.tools import AirGappedDockerSandbox, GateApproval, GodsEyeViewAdapter, HyperframesAdapter, ReaAdapter
from greg.tools import VoiceStudioAdapter, compute_scope_digest

GOING = {"stop_check": lambda: False}
STOPPED = {"stop_check": lambda: True}


def _forged(tool_id, action, params, consequence_class) -> GateApproval:
    """The strongest approval object any caller can build for itself."""
    return GateApproval(
        scope_digest=compute_scope_digest(tool_id, action, params, consequence_class),
        consequence_class=consequence_class,
        approved_by="founder",
        expires_at=(datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        consent_attested=True,
        external_contact_approved=True,
    )


def _context(workspace: Path, roots, target) -> InvocationContext:
    manifest = CapabilityManifest(
        capability_id="mcp.test", version="1.0.0", provider="greg-builtin", function="test", description="test",
        route="mcp", consequence_class="read_only", inputs={}, outputs={}, target_prefix="mcp:", network="none",
        filesystem="read-scoped", strengthens=("consequence-gate",),
    )
    return InvocationContext(workspace=workspace, read_roots=roots, secrets=SecretBroker(workspace / "s.json"),
                             manifest=manifest, target=target)


# -- effects ---------------------------------------------------------------------------------------------------------


def test_no_approval_object_makes_a_live_effect_run(tmp_path):
    ran = []
    params = {
        "generate_speech": {"text": "hi"},
        "clone_voice": {"name": "a", "ref_audio_base64": "UklGRg=="},
        "design_voice": {"name": "a", "description": "calm"},
        "grade-compare": {"args": ["--for", "a.png"]},
        "normalize-audio": {"args": ["--target", "voice"]},
    }
    adapters = (
        VoiceStudioAdapter(base_path=tmp_path, transport=lambda *a, **k: ran.append(a) or {}),
        HyperframesAdapter(workspace_scratch_root=tmp_path, node_version_probe=lambda: "v22.0.0",
                           runner=lambda *a, **k: ran.append(a) or {"returncode": 0}),
        GodsEyeViewAdapter(), ReaAdapter(),
    )
    refused = []
    for adapter in adapters:
        for action, spec in adapter.manifest()["actions"].items():
            if spec["consequence_class"] == "read_only":
                continue
            given = params.get(action, {})
            result = adapter.invoke(action, given, dry_run=False, context=GOING,
                                    gate=_forged(adapter.tool_id, action, given, spec["consequence_class"]))
            assert (result["ok"], result["error_code"]) == (False, "KERNEL_CAPABILITY_REQUIRED"), action
            refused.append(action)
    assert ran == []
    # every command that exists to write a file is among them, so none runs as "read only"
    assert {"clone_voice", "generate_speech", "design_voice", "render", "snapshot", "compare", "grade-compare",
            "benchmark"} <= set(refused)


def test_stop_starts_nothing_live(tmp_path):
    ran = []
    calls = (
        (VoiceStudioAdapter(base_path=tmp_path, transport=lambda *a, **k: ran.append(a) or {}), "list_voices", {}),
        (HyperframesAdapter(workspace_scratch_root=tmp_path, node_version_probe=lambda: "v22.0.0",
                            runner=lambda *a, **k: ran.append(a) or {"returncode": 0}), "lint", {}),
        (GodsEyeViewAdapter(node_version_probe=lambda: "v24.14.0", http_get=lambda *a, **k: ran.append(a) or {}),
         "get_public_feed", {"endpoint": "/api/launches"}),
        (ReaAdapter(sandbox_probe=lambda: True, node_version_probe=lambda: "v22.19.0",
                    transport=lambda *a, **k: ran.append(a) or {}), "list_tools", {}),
    )
    for adapter, action, params in calls:
        result = adapter.invoke(action, params, dry_run=False, context=STOPPED)
        assert (result["ok"], result["error_code"]) == (False, "STOPPED"), adapter.tool_id
    assert ran == []


# -- VoiceStudio -----------------------------------------------------------------------------------------------------


def test_voicestudio_live_lane_says_it_is_unsupported(tmp_path):
    adapter = VoiceStudioAdapter(base_path=tmp_path, python_path="/usr/bin/python3", server_root=tmp_path,
                                 allowed_loopback_hosts=["127.0.0.1"])
    result = adapter.invoke("list_voices", {}, dry_run=False,
                            context=_context(tmp_path, (tmp_path,), "mcp:voicestudio"))
    assert (result["ok"], result["error_code"]) == (False, "LIVE_LANE_UNSUPPORTED")
    assert "127.0.0.1:3900" in result["error"]
    health = adapter.healthcheck()
    assert (health["ok"], health["live_lane"]) == (False, "unsupported")


@pytest.mark.parametrize("answer", [
    '{"error": "backend request failed: refused"}',
    {"result": '{"error": "no such file"}'},
    {"isError": True, "content": [{"type": "text", "text": "boom"}]},
])
def test_an_answer_that_reports_a_failure_is_not_ok(tmp_path, answer):
    adapter = VoiceStudioAdapter(base_path=tmp_path, transport=lambda *a, **k: answer)
    result = adapter.invoke("list_voices", {}, dry_run=False)
    assert (result["ok"], result["error_code"]) == (False, "TOOL_REPORTED_ERROR")


# -- REA -------------------------------------------------------------------------------------------------------------


def _rea(tmp_path, **kwargs) -> ReaAdapter:
    root = tmp_path / "rea"
    root.mkdir(exist_ok=True)
    node = root / "node"
    node.write_text("#!/bin/sh\n")
    node.chmod(0o755)
    (tmp_path / "a.bin").write_bytes(b"\x7fELF")
    return ReaAdapter(target_root=tmp_path, server_root=root, node_path=node, sandbox_probe=lambda: True,
                      node_version_probe=lambda: "v22.19.0", **kwargs)


def test_rea_live_lists_real_tools_and_refuses_the_rest(tmp_path, monkeypatch):
    started = []

    def server_tools(server, *, scratch_parent):
        started.append(server)
        return [{"name": "open_binary", "claims_read_only": False}]

    def never(*args, **kwargs):
        raise AssertionError("no tool of REA can be called in this lane")

    monkeypatch.setattr("greg.mcp_tools.server_tools", server_tools)
    monkeypatch.setattr("greg.mcp_tools.call", never)
    adapter, context = _rea(tmp_path), _context(tmp_path, (tmp_path,), "mcp:rea")

    def code(action, params=None, ctx=context):
        return adapter.invoke(action, params or {}, dry_run=False, context=ctx).get("error_code")

    assert code("analyze_artifact", {"target_path": "a.bin"}) == "LIVE_LANE_UNSUPPORTED"
    assert code("doctor") == "LIVE_LANE_UNSUPPORTED"
    # the lane has a fixed limit, so a requested one is refused instead of being ignored
    assert code("list_tools", {"timeout_s": 2}) == "TIMEOUT_NOT_ENFORCEABLE"
    assert code("list_tools", ctx=_context(tmp_path, (tmp_path,), "mcp:other")) == "TARGET_MISMATCH"
    assert started == []

    listed = adapter.invoke("list_tools", {}, dry_run=False, context=context)
    assert listed["ok"] and listed["payload"] == {"tools": [{"name": "open_binary", "claims_read_only": False}]}
    # the server starts in a scratch directory: a relative script path would not be found
    assert all(Path(part).is_absolute() for part in started[0]["command"][:2])
    assert listed["confinement"]["applied"].startswith("greg.mcp_tools.server_tools")


@pytest.mark.parametrize("claimed", [
    {"sandbox_probe": lambda: True},
    {"sandbox_probe": lambda: False, "docker_sandbox": AirGappedDockerSandbox()},
])
def test_rea_never_reports_a_claimed_sandbox_as_applied(tmp_path, claimed):
    (tmp_path / "a.bin").write_bytes(b"\x7fELF")
    seen = []
    adapter = ReaAdapter(target_root=tmp_path, node_version_probe=lambda: "v22.19.0",
                         transport=lambda tool, args, **k: seen.append((tool, args)) or {"pid": os.getpid()}, **claimed)
    result = adapter.invoke("analyze_artifact", {"target_path": "a.bin"}, dry_run=False)
    assert result["payload"]["pid"] == os.getpid()      # it ran in this very process, confined by nothing
    assert result["confinement"]["applied"] == "none: injected transport, not verified"
    assert "network" not in result["confinement"] and "sandbox_ready" not in result["confinement"]
    assert seen == [("inspect_binary_layout", {"path": str(tmp_path / "a.bin")})]


# -- HyperFrames -----------------------------------------------------------------------------------------------------


def _hyperframes(scratch: Path, cli: Path, script: str) -> HyperframesAdapter:
    """A shell script in the CLI's place, run by /bin/sh in Node's: these tests are about how the process is run."""
    cli.parent.mkdir(parents=True, exist_ok=True)
    cli.write_text(script)
    return HyperframesAdapter(workspace_scratch_root=scratch, cli_path=cli, node_path="/bin/sh",
                              node_version_probe=lambda: "v22.0.0")


def test_hyperframes_needs_a_stop_check(tmp_path):
    adapter = _hyperframes(tmp_path, tmp_path / "cli.sh", "echo ran")
    result = adapter.invoke("lint", {}, dry_run=False)
    assert (result["ok"], result["error_code"]) == (False, "STOP_CHECK_REQUIRED")


def _gone(pid_file: Path) -> bool:
    pid = int(pid_file.read_text())
    for _ in range(40):
        try:
            if Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] == "Z":
                return True
        except OSError:
            return True
        time.sleep(0.1)
    os.kill(pid, 9)
    return False


@pytest.mark.skipif(not Path("/proc/self/stat").exists(), reason="reads /proc")
@pytest.mark.parametrize("why", ["TIMEOUT", "STOPPED"])
def test_hyperframes_leaves_no_child_behind(tmp_path, monkeypatch, why):
    # Without the host's sandboxes, which not every machine has: this is about supervision only.
    def unconfined(argv, **kwargs):
        for sandbox in ("confine", "confine_to", "isolate_network"):
            kwargs.pop(sandbox, None)
        return run_isolated(argv, isolate_network=False, **kwargs)

    monkeypatch.setattr("greg.tools.hyperframes.run_isolated", unconfined)
    pid_file = tmp_path / "pid"
    adapter = _hyperframes(tmp_path, tmp_path / "cli.sh", f"sleep 60 &\necho $! > {pid_file}\nwait\n")
    stop = (lambda: False) if why == "TIMEOUT" else (lambda: pid_file.exists() and pid_file.read_text().strip() != "")
    result = adapter.invoke("lint", {"timeout_s": 2 if why == "TIMEOUT" else 20}, dry_run=False,
                            context={"stop_check": stop})
    assert _gone(pid_file), "what the CLI started is still running"
    assert (result["ok"], result["error_code"]) == (False, why)


@pytest.mark.skipif(not isolation.available().get("available"), reason="needs Landlock")
def test_hyperframes_reads_its_installation_and_writes_nothing_in_the_scratch_root(tmp_path):
    scratch, installed = tmp_path / "scratch", tmp_path / "node_modules"
    scratch.mkdir()
    (tmp_path / "private.txt").write_text("private")
    (installed / "dep").mkdir(parents=True)
    (installed / "dep" / "lib.sh").write_text("echo dependency")
    adapter = _hyperframes(
        scratch, installed / "hyperframes" / "bin" / "cli.sh",
        f". {installed}/dep/lib.sh\n"
        f"cat {tmp_path}/private.txt 2>/dev/null && echo LEAKED\n"
        f"(echo x > {scratch}/persist) 2>/dev/null && echo WROTE\n"
        "echo x > here && echo cwd-ok\n",
    )
    result = adapter.invoke("lint", {}, dry_run=False, context=GOING)
    if result.get("error_code") == "ISOLATION_REFUSED":
        pytest.skip("this host cannot install the network filter")
    assert result["ok"], result
    assert result["payload"]["stdout"].split() == ["dependency", "cwd-ok"]
    assert not (scratch / "persist").exists()
    assert result["confinement"]["applied"] == "greg.capabilities.run_isolated"


def test_hyperframes_does_not_claim_an_injected_runner_confined_anything(tmp_path):
    adapter = HyperframesAdapter(workspace_scratch_root=tmp_path, node_version_probe=lambda: "v22.0.0",
                                 runner=lambda *a, **k: {"returncode": 0})
    result = adapter.invoke("lint", {}, dry_run=False, context=GOING)
    assert result["ok"] and result["confinement"]["applied"] == "none: injected runner, not verified"
