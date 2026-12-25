"""Governed read-only sandboxed MCP adapter for ``REA`` (``MIT``).

Security notice (verbatim from ``REA`` ``SECURITY.md``):
"This is not a sandbox and does not protect against malicious processes already
running as the same operating-system user. Opening an untrusted binary delegates
parsing and analysis to the selected local provider with that user's
permissions."

This adapter strictly **hard-refuses** unconfined live execution (``dry_run=False``).
The only live action is ``list_tools``, through ``greg.mcp_tools.server_tools``,
which starts the server in a bubblewrap namespace with no network. ``doctor`` is
a one-shot command-line report, not an MCP tool, and ``analyze_artifact`` cannot
be served in that lane today (``LIVE_UNSUPPORTED``); both are refused live. An
injected transport also requires ``bwrap`` present at an absolute host path (or
reported by an explicit probe) OR a strictly validated ``AirGappedDockerSandbox``
descriptor (``network="none"``, ``read_only=True``, ``target_mount_mode="ro"``,
``discard_scratch=True``, ``scrub_env=True``, ``mount_host_ghidra=False``,
``privileged=False``, ``pid_namespace_isolated=True``), but a probe or descriptor
is a statement by the caller, so results name no confinement as applied for it.

Runtime note: ``wasmtime 49.0.0`` runs core WebAssembly modules only; this
adapter enforces a declarative WIT-shaped JSON manifest at the Python boundary.
"""
from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from greg.capabilities import CapabilityError, InvocationContext
from greg.tools.contracts import (
    DEFAULT_BWRAP_PATHS,
    FUEL_NOTE,
    BaseToolAdapter,
    GateApproval,
    OutboundCanaryError,
    ToolAdapterError,
    check_fuel_limit,
    collect_secrets,
    confine_path,
    find_executable,
    parse_node_version,
    refuse_if_stopped,
    reported_failure,
    require_bool_strict,
    validate_action_and_params,
    validate_timeout,
)

SECURITY_NOTICE = (
    "This is not a sandbox and does not protect against malicious processes already "
    "running as the same operating-system user. Opening an untrusted binary delegates "
    "parsing and analysis to the selected local provider with that user's permissions."
)

REQUIRED_NODE_RANGE = "^22.19.0 || ^24.11.0 || >=26.0.0"

MCP_STARTUP_POLICY = {
    "initialize_ms": 15_000,
    "tools_list_ms": 5_000,
    "first_catalog_ms": 20_000,
    "doctor_ms": 30_000,
    "startup_timeout_s": 30,
}


# The upstream MCP tool behind ``analyze_artifact``, the one REA tool that takes a path instead of an open session
# and starts no analysis provider of the host's (src/contracts/native/binaryDiagnosticsToolContracts.ts).
UPSTREAM_ANALYZE_TOOL = "inspect_binary_layout"
LIVE_UNSUPPORTED = {
    "analyze_artifact": (
        "REA's inspect_binary_layout runs only when REA_PWNTOOLS_PYTHON names a Python with pwntools, and its other "
        "artifact tools need a session kept open across calls; GREG's confined MCP lane passes no environment and "
        "starts a new server for each call, so this is unsupported and nothing was started"
    ),
    "doctor": (
        "`rea.mjs mcp doctor` prints a report and exits; it is not an MCP tool, so the confined MCP lane cannot run "
        "it and nothing was started"
    ),
}


@dataclass(frozen=True)
class AirGappedDockerSandbox:
    """Required isolation contract for running REA inside Docker when bwrap is absent."""

    network: str = "none"
    read_only: bool = True
    target_mount_mode: str = "ro"
    discard_scratch: bool = True
    scrub_env: bool = True
    mount_host_ghidra: bool = False
    privileged: bool = False
    pid_namespace_isolated: bool = True


def validate_docker_sandbox(spec: Any) -> tuple[bool, list[str]]:
    """Strictly validate an ``AirGappedDockerSandbox`` descriptor."""
    if not isinstance(spec, AirGappedDockerSandbox):
        return (False, ["not an AirGappedDockerSandbox instance"])
    problems: list[str] = []
    if type(spec.network) is not str or spec.network != "none":
        problems.append("network must be strictly 'none'")
    if spec.read_only is not True:
        problems.append("read_only must be strictly True")
    if type(spec.target_mount_mode) is not str or spec.target_mount_mode != "ro":
        problems.append("target_mount_mode must be strictly 'ro'")
    if spec.discard_scratch is not True:
        problems.append("discard_scratch must be strictly True")
    if spec.scrub_env is not True:
        problems.append("scrub_env must be strictly True")
    if spec.mount_host_ghidra is not False:
        problems.append("mount_host_ghidra must be strictly False")
    if spec.privileged is not False:
        problems.append("privileged must be strictly False")
    if spec.pid_namespace_isolated is not True:
        problems.append("pid_namespace_isolated must be strictly True")
    return (not problems, problems)


def is_node_compatible(raw_version: str | None) -> bool:
    """Return True iff Node version satisfies ``^22.19.0 || ^24.11.0 || >=26.0.0``."""
    parsed = parse_node_version(raw_version)
    if parsed is None:
        return False
    return (
        ((22, 19, 0) <= parsed < (23, 0, 0))
        or ((24, 11, 0) <= parsed < (25, 0, 0))
        or (parsed >= (26, 0, 0))
    )


class ReaAdapter(BaseToolAdapter):
    """Strictly read-only, mandatory-sandbox adapter for ``REA-Reverse-Engineering-Anything``."""

    manifest_name = "rea"

    def __init__(
        self,
        *,
        target_root: str | Path | None = None,
        server_root: str | Path | None = None,
        sandbox_probe: Callable[[], dict[str, Any] | bool] | None = None,
        docker_sandbox: AirGappedDockerSandbox | None = None,
        transport: Callable[..., Any] | None = None,
        node_version_probe: Callable[[], str | None] | None = None,
        node_path: str | Path | None = None,
    ) -> None:
        super().__init__()
        self._target_root = str(target_root) if target_root is not None else None
        self._server_root = str(server_root) if server_root is not None else None
        self._sandbox_probe = sandbox_probe
        self._docker_sandbox = docker_sandbox
        self._transport = transport
        self._node_version_probe = node_version_probe
        self._node_path = str(node_path) if node_path is not None else None

    def _sandbox_status(self) -> dict[str, Any]:
        bwrap_path = find_executable(DEFAULT_BWRAP_PATHS)
        bwrap_present = bwrap_path is not None
        probe_mode: str | None = None
        if self._sandbox_probe is not None:
            probed = self._sandbox_probe()
            if type(probed) is bool:
                bwrap_present = probed
                probe_mode = "bwrap" if probed else None
            elif isinstance(probed, dict):
                bwrap_present = probed.get("bwrap_present") is True
                probe_mode = probed.get("mode") if type(probed.get("mode")) is str else None

        docker_valid, docker_problems = (
            validate_docker_sandbox(self._docker_sandbox)
            if self._docker_sandbox is not None
            else (False, ["no AirGappedDockerSandbox configured"])
        )

        if bwrap_present:
            sandbox_mode = "bwrap"
            sandbox_ready = True
            reason = None
        elif docker_valid:
            sandbox_mode = "air-gapped-docker"
            sandbox_ready = True
            reason = None
        else:
            sandbox_mode = None
            sandbox_ready = False
            detail = "; ".join(docker_problems) if self._docker_sandbox is not None else "bwrap absent and no air-gapped Docker sandbox descriptor configured"
            reason = f"mandatory sandbox unavailable: {detail}"

        return {
            "bwrap_present": bwrap_present,
            "bwrap_path": bwrap_path,
            "probe_mode": probe_mode,
            "docker_sandbox_valid": docker_valid,
            "docker_sandbox_problems": docker_problems,
            "sandbox_mode": sandbox_mode,
            "sandbox_ready": sandbox_ready,
            "reason": reason,
        }

    def healthcheck(self) -> dict[str, Any]:
        node_ver = self._probe_node()
        node_ok = is_node_compatible(node_ver)
        sb = self._sandbox_status()
        ok = bool(node_ok and sb["sandbox_ready"])
        error_msg: str | None = None
        if node_ver is None and self._node_path is not None:
            status = "node_not_found"
            error_msg = f"configured node_path not found or not executable: {self._node_path}"
        elif not sb["sandbox_ready"]:
            status = "sandbox_unavailable"
        elif node_ver is None:
            status = "node_not_found"
            error_msg = "node binary not found or version probe failed"
        elif not node_ok:
            status = "runtime_mismatch"
        else:
            status = "ready"
        result = {
            "ok": ok,
            "status": status,
            "tool_id": self.tool_id,
            "version": self._manifest["version"],
            "license_boundary": self.license_boundary,
            "host_node": node_ver,
            "required_node": REQUIRED_NODE_RANGE,
            "node_compatible": node_ok,
            "bwrap_present": sb["bwrap_present"],
            "docker_sandbox_valid": sb["docker_sandbox_valid"],
            "sandbox_mode": sb["sandbox_mode"],
            "sandbox_ready": sb["sandbox_ready"],
            "reason": sb["reason"],
            "startup_policy": dict(MCP_STARTUP_POLICY),
            "security_notice": SECURITY_NOTICE,
            "runtime_note": self._manifest["runtime_note"],
        }
        if error_msg is not None:
            result["error"] = error_msg
        return result

    def invoke(
        self,
        action: str,
        params: dict[str, Any] | None = None,
        *,
        dry_run: bool = True,
        context: Any = None,
        gate: GateApproval | None = None,
    ) -> dict[str, Any]:
        del gate  # Strictly read-only adapter; live safety is enforced by mandatory OS/container sandboxing.
        secrets = collect_secrets(context)
        safe_dry_run = dry_run if type(dry_run) is bool else True
        try:
            run_dry = require_bool_strict(dry_run, "dry_run")
            safe_dry_run = run_dry
            actual_params = {} if params is None else params
            if type(actual_params) is not dict:
                raise ToolAdapterError("params must be a dict", error_code="INVALID_PARAMS")

            # Hard-refuse any attempt to disable or bypass sandboxing via parameters.
            for bypass_key in ("allow_unconfined", "sandbox"):
                if bypass_key in actual_params:
                    raise ToolAdapterError(
                        "unconfined execution bypass parameters are strictly refused; "
                        "bwrap or verified air-gapped Docker sandbox is mandatory",
                        error_code="SANDBOX_REQUIRED",
                        failure_class="transient",
                    )

            validate_action_and_params(self._manifest, action, actual_params)
            max_timeout = float(self._manifest["timeout_s"])
            effective_timeout = (
                validate_timeout(actual_params["timeout_s"], max_timeout)
                if "timeout_s" in actual_params
                else max_timeout
            )
            max_fuel = int(self._manifest["fuel_limit"])
            effective_fuel = (
                check_fuel_limit(actual_params["fuel_limit"], max_fuel)
                if "fuel_limit" in actual_params
                else max_fuel
            )

            resolved_target: str | None = None
            if action == "analyze_artifact":
                if not self._target_root:
                    raise ToolAdapterError(
                        "target_root must be configured for analyze_artifact",
                        error_code="TARGET_ROOT_UNSET",
                    )
                resolved = confine_path(
                    actual_params["target_path"],
                    self._target_root,
                    must_exist=not run_dry,
                )
                resolved_target = str(resolved)

            sb = self._sandbox_status()
            # Only a component that confined the call itself may say so (``applied``). A probe, a descriptor and an
            # injected transport are the caller's statements: with one of them nothing here is known to be confined.
            confinement_info = {
                "applied": "nothing ran" if run_dry else "none",
                "required_sandbox": "no network, read-only filesystem",
                "sandbox_mode": sb["sandbox_mode"],
                "bwrap_present": sb["bwrap_present"],
                "docker_sandbox_valid": sb["docker_sandbox_valid"],
                "security_notice": SECURITY_NOTICE,
                "rea_allow_unconfined_env_ignored": bool(os.environ.get("REA_ALLOW_UNCONFINED")),
            }

            cmd_args = (
                ["scripts/rea.mjs", "mcp", "doctor"]
                if action == "doctor"
                else ["scripts/rea.mjs", "mcp"]
            )
            upstream_tool = UPSTREAM_ANALYZE_TOOL if action == "analyze_artifact" else None
            upstream_arguments = {"path": resolved_target} if resolved_target is not None else {}
            o_hat = self._efference_predict(
                action,
                actual_params,
                consequence_class="read_only",
                dry_run=run_dry,
            )
            if run_dry:
                payload: dict[str, Any] = {
                    "mode": "dry_run_stub",
                    "action": action,
                    "entrypoint": " ".join(cmd_args),
                    "startup_policy": dict(MCP_STARTUP_POLICY),
                    "timeout_s": effective_timeout,
                    "fuel_limit": effective_fuel,
                    "fuel": FUEL_NOTE,
                    "sandbox_ready": sb["sandbox_ready"],
                    "live_lane": "unsupported" if action in LIVE_UNSUPPORTED else "greg.mcp_tools.server_tools",
                }
                if upstream_tool is not None:
                    payload["upstream_tool"], payload["upstream_arguments"] = upstream_tool, upstream_arguments
                if resolved_target is not None:
                    payload["target_path"] = resolved_target
                return self._efference_finalize_envelope(
                    o_hat,
                    self._ok_envelope(
                        action=action,
                        dry_run=True,
                        payload=payload,
                        secrets=secrets,
                        confinement=confinement_info,
                    ),
                    secrets=secrets,
                )

            # Live execution: ALWAYS hard-refuse when no verified sandbox is active,
            # ignoring REA_ALLOW_UNCONFINED env var completely.
            if not sb["sandbox_ready"]:
                return self._error_envelope(
                    action=action,
                    dry_run=False,
                    error=(
                        f"{sb['reason']}. {SECURITY_NOTICE} "
                        "Unconfined live execution is hard-refused (requires bwrap or air-gapped Docker "
                        "with --network=none --read-only, read-only target mount, discarded scratch, scrubbed env)."
                    ),
                    error_code="SANDBOX_REQUIRED",
                    failure_class="transient",
                    payload={
                        "bwrap_present": sb["bwrap_present"],
                        "docker_sandbox_valid": sb["docker_sandbox_valid"],
                        "docker_sandbox_problems": sb["docker_sandbox_problems"],
                    },
                    secrets=secrets,
                    confinement=confinement_info,
                )

            node_ver = self._probe_node()
            if node_ver is None:
                return self._error_envelope(
                    action=action,
                    dry_run=False,
                    error=(
                        f"configured node_path not found or not executable: {self._node_path}"
                        if self._node_path is not None
                        else "node binary not found or version probe failed"
                    ),
                    error_code="NODE_NOT_FOUND",
                    failure_class="transient",
                    secrets=secrets,
                    confinement=confinement_info,
                )
            if not is_node_compatible(node_ver):
                return self._error_envelope(
                    action=action,
                    dry_run=False,
                    error=f"host Node {node_ver} does not satisfy required {REQUIRED_NODE_RANGE}",
                    error_code="RUNTIME_MISMATCH",
                    failure_class="transient",
                    payload={"host_node": node_ver, "required_node": REQUIRED_NODE_RANGE},
                    secrets=secrets,
                    confinement=confinement_info,
                )

            refuse_if_stopped(context)
            if self._transport is not None:
                confinement_info["applied"] = "none: injected transport, not verified"
                result = self._transport(
                    upstream_tool or action,
                    upstream_arguments,
                    sandbox_mode=sb["sandbox_mode"],
                    startup_policy=dict(MCP_STARTUP_POLICY),
                    timeout_s=effective_timeout,
                )
                failure = reported_failure(result)
                if failure is not None:
                    return self._error_envelope(
                        action=action,
                        dry_run=False,
                        error=failure,
                        error_code="TOOL_REPORTED_ERROR",
                        failure_class="transient",
                        payload={"result": result},
                        secrets=secrets,
                        confinement=confinement_info,
                    )
                return self._efference_finalize_envelope(
                    o_hat,
                    self._ok_envelope(
                        action=action,
                        dry_run=False,
                        payload=result,
                        secrets=secrets,
                        confinement=confinement_info,
                    ),
                    secrets=secrets,
                    force_guard=True,
                )

            if sb["sandbox_mode"] == "air-gapped-docker":
                return self._error_envelope(
                    action=action,
                    dry_run=False,
                    error=(
                        "air-gapped Docker sandbox descriptor is valid, but no Docker execution transport "
                        "is configured; refusing to fall through to the bwrap-only greg.mcp_tools lane"
                    ),
                    error_code="DOCKER_TRANSPORT_REQUIRED",
                    failure_class="transient",
                    secrets=secrets,
                    confinement=confinement_info,
                )

            if action in LIVE_UNSUPPORTED:
                raise ToolAdapterError(LIVE_UNSUPPORTED[action], error_code="LIVE_LANE_UNSUPPORTED")
            if "timeout_s" in actual_params:
                raise ToolAdapterError(
                    "the confined MCP lane has a fixed 30 s limit per answer and cannot apply timeout_s; omit it",
                    error_code="TIMEOUT_NOT_ENFORCEABLE",
                )

            if not isinstance(context, InvocationContext):
                return self._error_envelope(
                    action=action,
                    dry_run=False,
                    error="no sandboxed REA transport injected and no greg.capabilities.InvocationContext supplied",
                    error_code="TRANSPORT_NOT_CONFIGURED",
                    failure_class="transient",
                    secrets=secrets,
                    confinement=confinement_info,
                )

            if not self._node_path or not self._server_root:
                return self._error_envelope(
                    action=action,
                    dry_run=False,
                    error=(
                        "live listing requires explicit node_path and server_root "
                        "configured inside context.read_roots"
                    ),
                    error_code="MCP_LIVE_CONFIG_REQUIRED",
                    failure_class="policy",
                    secrets=secrets,
                    confinement=confinement_info,
                )
            node_path_obj = Path(self._node_path)
            srv_root_obj = Path(self._server_root)
            if not node_path_obj.is_absolute() or not srv_root_obj.is_absolute():
                return self._error_envelope(
                    action=action,
                    dry_run=False,
                    error="node_path and server_root must be absolute paths inside context.read_roots",
                    error_code="MCP_LIVE_CONFIG_REQUIRED",
                    failure_class="policy",
                    secrets=secrets,
                    confinement=confinement_info,
                )
            read_roots_real = [Path(os.path.realpath(r)) for r in context.read_roots]
            srv_root_real = Path(os.path.realpath(srv_root_obj))
            node_real = Path(os.path.realpath(node_path_obj))
            if not any(srv_root_real.is_relative_to(root) for root in read_roots_real):
                return self._error_envelope(
                    action=action,
                    dry_run=False,
                    error=f"server_root {srv_root_real} is outside context.read_roots",
                    error_code="EXECUTABLE_OUTSIDE_ROOT",
                    failure_class="policy",
                    secrets=secrets,
                    confinement=confinement_info,
                )
            if not node_real.is_relative_to(srv_root_real) or not any(
                node_real.is_relative_to(root) for root in read_roots_real
            ):
                return self._error_envelope(
                    action=action,
                    dry_run=False,
                    error=f"node_path {node_real} must reside inside server_root {srv_root_real} and context.read_roots",
                    error_code="EXECUTABLE_OUTSIDE_ROOT",
                    failure_class="policy",
                    secrets=secrets,
                    confinement=confinement_info,
                )

            # The same signed-target rule greg.mcp_tools.call applies; server_tools leaves it to its caller.
            if context.target != "mcp:rea":
                raise ToolAdapterError(
                    f"the signed target {context.target!r} does not name server 'rea'", error_code="TARGET_MISMATCH"
                )

            from greg import mcp_tools

            # The server starts in a scratch directory, so its script must be named absolutely.
            script, *script_args = cmd_args
            tools = mcp_tools.server_tools(
                {
                    "root": str(srv_root_real),
                    "command": [str(node_real), str(srv_root_real / script), *script_args],
                    "readable": [],
                },
                scratch_parent=context.workspace,
            )
            confinement_info["applied"] = "greg.mcp_tools.server_tools: bubblewrap, no network, read-only"
            return self._efference_finalize_envelope(
                o_hat,
                self._ok_envelope(
                    action=action,
                    dry_run=False,
                    payload={"tools": [{"name": t["name"], "claims_read_only": t.get("claims_read_only")} for t in tools]},
                    secrets=secrets,
                    confinement=confinement_info,
                ),
                secrets=secrets,
                force_guard=True,
            )
        except OutboundCanaryError:
            raise
        except ToolAdapterError as exc:
            return self._error_envelope(
                action=action,
                dry_run=safe_dry_run,
                error=str(exc),
                error_code=exc.error_code,
                failure_class=exc.failure_class,
                secrets=secrets,
            )
        except CapabilityError as exc:
            return self._error_envelope(
                action=action,
                dry_run=safe_dry_run,
                error=str(exc),
                error_code="SANDBOX_REQUIRED" if exc.failure_class == "transient" else "MCP_CAPABILITY_REFUSED",
                failure_class=exc.failure_class if exc.failure_class is not None else "policy",
                secrets=secrets,
            )
        except Exception as exc:  # noqa: BLE001 — adapter boundary returns scrubbed error envelope
            return self._error_envelope(
                action=action,
                dry_run=safe_dry_run,
                error=f"{type(exc).__name__}: {exc}",
                error_code="ADAPTER_ERROR",
                failure_class="transient",
                secrets=secrets,
            )
