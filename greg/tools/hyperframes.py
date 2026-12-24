"""Governed local offline CLI adapter for ``hyperframes`` (``Apache-2.0``).

Strictly allow-lists the 21 verified local commands (15 read-only + 6 local
artifact-producing) from ``packages/cli/src/cli.ts:122-173``. Hard-denies
``publish``, ``cloud``, ``lambda``, ``cloudrun``, and ``auth`` (plus aliases,
casing/whitespace variants, and smuggled flags) unconditionally in this offline
wrapper.

Forces ``HYPERFRAMES_NO_TELEMETRY=1``, ``DO_NOT_TRACK=1``, and
``HYPERFRAMES_NO_UPDATE_CHECK=1`` and executes inside a fresh empty scratch CWD
via ``greg.capabilities.run_isolated(..., isolate_network=True, ...)`` so
ambient ``.env`` files are never auto-loaded and network egress is disabled.

Runtime note: ``wasmtime 49.0.0`` runs core WebAssembly modules only; this
adapter enforces a declarative WIT-shaped JSON manifest at the Python boundary.
"""
from __future__ import annotations

import math
import os
import re
import tempfile
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from greg.capabilities import CapabilityError, run_isolated
from greg.tools.contracts import (
    DEFAULT_NODE_PATHS,
    BaseToolAdapter,
    GateApproval,
    ToolAdapterError,
    check_fuel_limit,
    collect_secrets,
    compute_scope_digest,
    confine_path,
    find_executable,
    parse_node_version,
    probe_node_version,
    require_bool_strict,
    validate_action_and_params,
    validate_timeout,
    verify_gate_approval,
)

READ_ONLY_COMMANDS = frozenset(
    {
        "lint",
        "check",
        "validate",
        "doctor",
        "inspect",
        "keyframes",
        "layout",
        "info",
        "compositions",
        "timeline",
        "history",
        "benchmark",
        "snapshot",
        "grade-compare",
        "compare",
    }
)
INTERNAL_WRITE_COMMANDS = frozenset(
    {
        "render",
        "beats",
        "normalize-audio",
        "capture",
        "init",
        "media-treatment",
    }
)
ALLOWED_COMMANDS = READ_ONLY_COMMANDS | INTERNAL_WRITE_COMMANDS

HARD_DENIED_COMMANDS = frozenset({"publish", "cloud", "lambda", "cloudrun", "auth"})
EXTENDED_DENIED_COMMANDS = frozenset(
    {
        "upgrade",
        "feedback",
        "telemetry",
        "events",
        "figma",
        "tts",
        "add",
        "skills",
        "browser",
        "open",
        "play",
        "present",
        "preview",
        "catch-up",
        "clean",
        "catalog",
        "media-use",
        "models",
        "transcribe",
        "remove-background",
        "usage",
        "docs",
        "batchrender",
    }
)
DENIED_ARG_TOKENS = frozenset(
    {
        "publish",
        "cloud",
        "lambda",
        "cloudrun",
        "auth",
        "--publish",
        "--deploy",
        "--upload",
        "--remote",
        "--lambda",
        "--cloudrun",
        "--auth",
        "--cloud",
        "--env",
        "--env-file",
    }
)
FORCED_ENV = {
    "HYPERFRAMES_NO_TELEMETRY": "1",
    "DO_NOT_TRACK": "1",
    "HYPERFRAMES_NO_UPDATE_CHECK": "1",
}
_PATH_PARAM_KEYS = ("project_dir", "output_path", "snapshot_dir", "input_path")
_SHELL_META_RE = re.compile(r"(;|&&|\|\||\||`|\$\(|\r|\n|\x00)")


def _reject_shell_meta(text: str, label: str) -> None:
    if _SHELL_META_RE.search(text):
        raise ToolAdapterError(
            f"{label} contains forbidden shell metacharacters",
            error_code="SHELL_METACHAR_REFUSED",
        )


def _validate_extra_args(args: list[str]) -> list[str]:
    cleaned: list[str] = []
    for idx, arg in enumerate(args):
        if type(arg) is not str:
            raise ToolAdapterError(f"args[{idx}] must be a string", error_code="INVALID_PARAMS")
        _reject_shell_meta(arg, f"args[{idx}]")
        norm = arg.strip().casefold()
        head = norm.split("=", 1)[0].strip()
        if norm in DENIED_ARG_TOKENS or head in DENIED_ARG_TOKENS:
            raise ToolAdapterError(
                f"argument token is hard-denied in local offline adapter: {head}",
                error_code="HARD_DENIED_EXTERNAL_ACTION",
            )
        cleaned.append(arg)
    return cleaned


def is_node_compatible(raw_version: str | None) -> bool:
    """Return True iff Node version satisfies ``>=22``."""
    parsed = parse_node_version(raw_version)
    return parsed is not None and parsed[0] >= 22


class HyperframesAdapter(BaseToolAdapter):
    """Governed local offline CLI adapter for ``hyperframes``."""

    manifest_name = "hyperframes"

    def __init__(
        self,
        *,
        workspace_scratch_root: str | Path | None = None,
        cli_path: str | Path | None = None,
        node_path: str | Path | None = None,
        runner: Callable[..., Any] | None = None,
        node_version_probe: Callable[[], str | None] | None = None,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        super().__init__()
        self._workspace_scratch_root = (
            str(workspace_scratch_root) if workspace_scratch_root is not None else None
        )
        self._cli_path = str(cli_path) if cli_path is not None else None
        self._node_path = str(node_path) if node_path is not None else None
        self._runner = runner
        self._node_version_probe = node_version_probe
        self._now_fn = now_fn

    def _resolve_node_bin(self) -> str | None:
        if self._node_path is not None:
            return find_executable((self._node_path,))
        return find_executable(DEFAULT_NODE_PATHS)

    def _probe_node(self) -> str | None:
        if self._node_version_probe is not None:
            return self._node_version_probe()
        return probe_node_version(self._resolve_node_bin())

    def _cli_present(self) -> bool:
        if not self._cli_path:
            return False
        path = Path(self._cli_path)
        return path.is_absolute() and os.path.isfile(path)

    def healthcheck(self) -> dict[str, Any]:
        node_ver = self._probe_node()
        node_ok = is_node_compatible(node_ver)
        cli_ok = self._cli_present()
        ready = bool(node_ok and (cli_ok or self._runner is not None))
        return {
            "ok": ready,
            "status": "ready" if ready else "degraded",
            "tool_id": self.tool_id,
            "version": self._manifest["version"],
            "license_boundary": self.license_boundary,
            "host_node": node_ver,
            "required_node": self._manifest["required_host_runtime"],
            "node_compatible": node_ok,
            "cli_path_present": cli_ok,
            "runner_configured": self._runner is not None,
            "allowed_commands_count": len(ALLOWED_COMMANDS),
            "hard_denied_commands": sorted(HARD_DENIED_COMMANDS),
            "forced_env": dict(FORCED_ENV),
            "runtime_note": self._manifest["runtime_note"],
        }

    def invoke(
        self,
        action: str,
        params: dict[str, Any] | None = None,
        *,
        dry_run: bool = True,
        context: Any = None,
        gate: GateApproval | None = None,
    ) -> dict[str, Any]:
        secrets = collect_secrets(context)
        safe_dry_run = dry_run if type(dry_run) is bool else True
        try:
            run_dry = require_bool_strict(dry_run, "dry_run")
            safe_dry_run = run_dry
            if type(action) is not str or not action:
                raise ToolAdapterError("action must be a non-empty string", error_code="UNKNOWN_ACTION")
            _reject_shell_meta(action, "action")
            stripped_action = action.strip()
            if stripped_action.startswith("-"):
                raise ToolAdapterError(
                    "leading-dash flags are not allowed as action",
                    error_code="INVALID_ACTION",
                )
            norm_action = stripped_action.casefold()
            if norm_action in HARD_DENIED_COMMANDS:
                raise ToolAdapterError(
                    f"command '{norm_action}' is hard-denied in this offline local CLI adapter "
                    "(requires separate network-enabled external_contact adapter and Gate approval)",
                    error_code="HARD_DENIED_EXTERNAL_ACTION",
                )
            if norm_action in EXTENDED_DENIED_COMMANDS:
                raise ToolAdapterError(
                    f"command '{norm_action}' is excluded from the local allowlist",
                    error_code="DENIED_COMMAND",
                )

            actual_params = {} if params is None else params
            action_spec = validate_action_and_params(self._manifest, action, actual_params)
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

            extra_args = _validate_extra_args(actual_params.get("args", []))

            confined_paths: dict[str, str] = {}
            for key in _PATH_PARAM_KEYS:
                if key in actual_params:
                    raw_val = actual_params[key]
                    _reject_shell_meta(raw_val, key)
                    if raw_val.strip().startswith("-"):
                        raise ToolAdapterError(
                            f"{key} must not begin with '-'",
                            error_code="INVALID_PATH",
                        )
                    if not self._workspace_scratch_root:
                        raise ToolAdapterError(
                            "workspace_scratch_root must be configured for path parameters",
                            error_code="SCRATCH_ROOT_UNSET",
                        )
                    resolved = confine_path(raw_val, self._workspace_scratch_root, must_exist=False)
                    confined_paths[key] = str(resolved)

            mission_id = ""
            if context is not None and isinstance(context, dict):
                raw_mid = context.get("mission_id", "")
                mission_id = raw_mid if type(raw_mid) is str else ""
            elif context is not None:
                raw_mid = getattr(context, "mission_id", "")
                mission_id = raw_mid if type(raw_mid) is str else ""

            consequence_class = action_spec["consequence_class"]
            scope_digest = compute_scope_digest(
                self.tool_id,
                action,
                actual_params,
                consequence_class,
                mission_id=mission_id,
            )
            now = self._now_fn() if self._now_fn is not None else None
            if not run_dry and consequence_class != "read_only":
                verify_gate_approval(
                    gate,
                    expected_scope=scope_digest,
                    consequence_class=consequence_class,
                    now=now,
                )

            node_bin = self._resolve_node_bin() or "/usr/bin/node"
            cli_entry = self._cli_path or "packages/cli/bin/hyperframes.mjs"
            argv: list[str] = [node_bin, cli_entry, action]
            if "project_dir" in confined_paths:
                argv.extend(["--project-dir", confined_paths["project_dir"]])
            if "input_path" in confined_paths:
                argv.extend(["--input", confined_paths["input_path"]])
            if "output_path" in confined_paths:
                argv.extend(["--output", confined_paths["output_path"]])
            if "snapshot_dir" in confined_paths:
                argv.extend(["--snapshot-dir", confined_paths["snapshot_dir"]])
            argv.extend(extra_args)

            env = dict(FORCED_ENV)
            confinement_info = {
                "network": "none",
                "isolate_network": True,
                "cwd_isolation": "empty-scratch-tempdir",
                "dotenv_autoload": "blocked",
                "workspace_scratch_root": self._workspace_scratch_root,
            }

            if run_dry:
                return self._ok_envelope(
                    action=action,
                    dry_run=True,
                    payload={
                        "mode": "dry_run_stub",
                        "command": action,
                        "consequence_class": consequence_class,
                        "scope_digest": scope_digest,
                        "argv": argv,
                        "env": env,
                        "confined_paths": confined_paths,
                        "isolate_network": True,
                        "cwd_mode": "empty_scratch_dir",
                        "timeout_s": effective_timeout,
                        "fuel_limit": effective_fuel,
                    },
                    secrets=secrets,
                    confinement=confinement_info,
                )

            if not self._runner:
                if not self._resolve_node_bin():
                    return self._error_envelope(
                        action=action,
                        dry_run=False,
                        error="node binary not found at absolute host paths",
                        error_code="NODE_NOT_FOUND",
                        failure_class="transient",
                        secrets=secrets,
                        confinement=confinement_info,
                    )
                if not self._cli_present():
                    return self._error_envelope(
                        action=action,
                        dry_run=False,
                        error="hyperframes CLI absolute path is not configured or missing",
                        error_code="CLI_NOT_FOUND",
                        failure_class="transient",
                        secrets=secrets,
                        confinement=confinement_info,
                    )

            temp_parent = (
                self._workspace_scratch_root
                if self._workspace_scratch_root and Path(self._workspace_scratch_root).is_dir()
                else None
            )
            with tempfile.TemporaryDirectory(prefix="hf-cwd-", dir=temp_parent) as scratch_cwd:
                cwd_path = Path(scratch_cwd)
                if self._runner is not None:
                    proc = self._runner(
                        argv,
                        cwd=cwd_path,
                        isolate_network=True,
                        timeout=math.ceil(effective_timeout),
                        extra_env=env,
                    )
                else:
                    proc = run_isolated(
                        argv,
                        cwd=cwd_path,
                        isolate_network=True,
                        timeout=math.ceil(effective_timeout),
                        extra_env=env,
                    )

            returncode = getattr(proc, "returncode", proc.get("returncode") if isinstance(proc, dict) else 0)
            raw_stdout = getattr(proc, "stdout", proc.get("stdout", "") if isinstance(proc, dict) else "")
            raw_stderr = getattr(proc, "stderr", proc.get("stderr", "") if isinstance(proc, dict) else "")
            stdout = raw_stdout.decode("utf-8", errors="replace") if isinstance(raw_stdout, (bytes, bytearray)) else str(raw_stdout)
            stderr = raw_stderr.decode("utf-8", errors="replace") if isinstance(raw_stderr, (bytes, bytearray)) else str(raw_stderr)
            if returncode != 0:
                return self._error_envelope(
                    action=action,
                    dry_run=False,
                    error=f"hyperframes exited {returncode}: {stderr or stdout}",
                    error_code="CLI_FAILED",
                    failure_class="transient",
                    payload={"returncode": returncode, "stdout": stdout, "stderr": stderr},
                    secrets=secrets,
                    confinement=confinement_info,
                )
            return self._ok_envelope(
                action=action,
                dry_run=False,
                payload={"returncode": returncode, "stdout": stdout, "stderr": stderr},
                secrets=secrets,
                confinement=confinement_info,
            )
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
                error_code="ISOLATION_REFUSED",
                failure_class=exc.failure_class or "transient",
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
