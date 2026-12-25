"""Governed local offline CLI adapter for ``hyperframes`` (``Apache-2.0``).

Strictly allow-lists the 21 verified local commands (11 read-only + 10 local
artifact-producing) from upstream ``packages/cli/src/cli.ts:122-173``, which
has **48** ``commandLoaders`` (21 allowed + 5 hard-denied + 22 extended-denied;
``batchrender`` is not in ``commandLoaders`` and is kept denied as
defense-in-depth). Hard-denies ``publish``, ``cloud``, ``lambda``, ``cloudrun``,
and ``auth`` (plus aliases, casing/whitespace/Unicode variants, and smuggled
flags) unconditionally in this offline wrapper.

Forces ``HYPERFRAMES_NO_TELEMETRY=1``, ``DO_NOT_TRACK=1``, and
``HYPERFRAMES_NO_UPDATE_CHECK=1`` and executes inside a fresh empty scratch CWD
(system temp directory) via ``greg.capabilities.run_isolated(..., isolate_network=True, confine=...)``
so ambient ``.env`` files are never auto-loaded and network egress is disabled.

Live scope: only the read-only commands run, with the scratch root and the CLI
installation readable and nothing writable but the discarded CWD. A live call
needs a STOP check in its context. Commands that write are refused live
(``refuse_live_effect``). Commands that open a browser (``check``, ``validate``,
``inspect``, ``layout``) need one inside ``/usr`` or ``/opt``; upstream's own
download cache in the user's home is not readable here.

Runtime note: ``wasmtime 49.0.0`` runs core WebAssembly modules only; this
adapter enforces a declarative WIT-shaped JSON manifest at the Python boundary.
"""
from __future__ import annotations

import math
import os
import re
import subprocess
import tempfile
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from greg.capabilities import CapabilityError, run_isolated
from greg.tools.contracts import (
    DEFAULT_NODE_PATHS,
    FUEL_NOTE,
    BaseToolAdapter,
    GateApproval,
    OutboundCanaryError,
    ToolAdapterError,
    check_fuel_limit,
    collect_secrets,
    compute_scope_digest,
    confine_path,
    find_executable,
    parse_node_version,
    refuse_if_stopped,
    refuse_live_effect,
    require_bool_strict,
    stop_check_of,
    validate_action_and_params,
    validate_timeout,
)
from greg.workers import WorkerInterrupted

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
    }
)
# ``benchmark``, ``snapshot``, ``compare`` and ``grade-compare`` exist to write files (renders, frames, sheets).
INTERNAL_WRITE_COMMANDS = frozenset(
    {
        "benchmark",
        "snapshot",
        "grade-compare",
        "compare",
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
        "-p",
        "--publish",
        "--deploy",
        "--upload",
        "--remote",
        "--lambda",
        "--cloudrun",
        "--auth",
        "--cloud",
        "--telemetry",
        "--no-telemetry",
        "--env",
        "--env-file",
        "--dotenv",
    }
)
_HARD_DENIED_STEMS = (
    "publish",
    "cloud",
    "lambda",
    "cloudrun",
    "auth",
    "deploy",
    "upload",
    "remote",
    "telemetry",
    "dotenv",
    "env-file",
)
@dataclass(frozen=True)
class CliCommand:
    """What this adapter may pass to one upstream command.

    The upstream CLI refuses every flag a command does not declare (``assertKnownFlags``), so each command gets only
    names from its own ``args`` block. ``tests/fixtures/greg_tools_upstream.json`` holds a snapshot of those blocks
    and ``tests/unit/test_greg_tool_upstream_contracts.py`` checks this table against it."""

    project: str | None = ""  # "" = first positional; "--flag" = that flag; None = the command takes no project
    output: str | None = None  # the flag that names the output path, if the command declares one
    input: str | None = None
    flags: tuple[str, ...] = ()  # boolean flags a caller may pass in ``args``
    valued: tuple[str, ...] = ()  # flags with one safe scalar value a caller may pass in ``args``
    required: tuple[str, ...] = ()  # valued flags without which upstream refuses the command


_LAYOUT = CliCommand(
    flags=("--json", "--at-transitions", "--collapse-static", "--strict"),
    valued=("--samples", "--at", "--max-transition-samples", "--tolerance", "--timeout", "--max-issues"),
)
CLI_COMMANDS: dict[str, CliCommand] = {
    "lint": CliCommand(flags=("--json", "--verbose")),
    "check": CliCommand(flags=(*_LAYOUT.flags, "--contrast"), valued=_LAYOUT.valued),
    "validate": CliCommand(flags=("--json", "--contrast"), valued=("--timeout",)),
    "doctor": CliCommand(project=None, flags=("--json",)),
    "inspect": _LAYOUT,
    "layout": _LAYOUT,
    "keyframes": CliCommand(flags=("--json",), valued=("--runtime",)),
    "info": CliCommand(flags=("--json",)),
    "compositions": CliCommand(flags=("--json",)),
    "timeline": CliCommand(flags=("--json",)),
    "history": CliCommand(project="--dir", flags=("--json",), valued=("--since", "--who", "--limit")),
    "benchmark": CliCommand(flags=("--json",), valued=("--runs",)),
    "snapshot": CliCommand(
        output="--output", flags=("--end",), valued=("--frames", "--at", "--timeout", "--angle", "--zoom-scale")
    ),
    "grade-compare": CliCommand(
        project="--project",
        output="--out",
        flags=("--json", "--baseline"),
        valued=("--for", "--grades", "--timeout"),
        required=("--for",),
    ),
    "compare": CliCommand(output="--out", flags=("--json",), valued=("--at", "--cols", "--timeout")),
    "render": CliCommand(
        output="--output",
        flags=("--json", "--quiet", "--strict", "--strict-all", "--hdr", "--sdr"),
        valued=("--fps", "--quality", "--format", "--workers", "--crf", "--resolution"),
    ),
    "beats": CliCommand(flags=("--json",)),
    "normalize-audio": CliCommand(
        flags=("--json", "--write"), valued=("--target", "--lufs", "--tolerance"), required=("--target",)
    ),
    "capture": CliCommand(
        project=None,
        output="--output",
        flags=("--json", "--skip-assets", "--skip-vision"),
        valued=("--max-screenshots", "--timeout", "--capture-budget"),
    ),
    "init": CliCommand(flags=("--non-interactive", "--tailwind"), valued=("--example", "--resolution")),
    "media-treatment": CliCommand(
        project="--project",
        input="--file",
        flags=("--json", "--capabilities", "--all", "--analyze", "--apply", "--clear", "--dry-run"),
        valued=("--capability",),
    ),
}
# ``--help`` is the one flag every upstream command accepts without declaring it.
ALLOWED_FLAG_ONLY_ARGS = frozenset({"--help"}.union(*(c.flags for c in CLI_COMMANDS.values())))
ALLOWED_VALUED_ARGS = frozenset().union(*(c.valued for c in CLI_COMMANDS.values()))
FORBIDDEN_ENV_OVERRIDE_KEYS = frozenset(
    {
        "HYPERFRAMES_NO_TELEMETRY",
        "DO_NOT_TRACK",
        "HYPERFRAMES_NO_UPDATE_CHECK",
        "NODE_OPTIONS",
        "NODE_PATH",
        "LD_PRELOAD",
        "LD_LIBRARY_PATH",
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
    }
)
FORCED_ENV = {
    "HYPERFRAMES_NO_TELEMETRY": "1",
    "DO_NOT_TRACK": "1",
    "HYPERFRAMES_NO_UPDATE_CHECK": "1",
}
_PATH_PARAM_KEYS = ("project_dir", "output_path", "snapshot_dir", "input_path")
_SHELL_META_RE = re.compile(r"(;|&&|\|\||\||`|\$\(|\r|\n|\x00)")
_SAFE_SCALAR_VALUE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$", re.ASCII)


def _reject_shell_meta(text: str, label: str) -> None:
    if _SHELL_META_RE.search(text):
        raise ToolAdapterError(
            f"{label} contains forbidden shell metacharacters",
            error_code="SHELL_METACHAR_REFUSED",
        )


def _normalize_arg_token(token: str) -> str:
    nfkc = unicodedata.normalize("NFKC", token)
    without_cf = "".join(ch for ch in nfkc if unicodedata.category(ch) != "Cf")
    return without_cf.strip()


def _is_hard_denied_token(norm_tok: str) -> bool:
    cf = norm_tok.casefold()
    head = cf.split("=", 1)[0].strip()
    val = cf.split("=", 1)[1].strip() if "=" in cf else ""
    if cf in DENIED_ARG_TOKENS or head in DENIED_ARG_TOKENS:
        return True
    if any(stem in head for stem in _HARD_DENIED_STEMS):
        return True
    return val in HARD_DENIED_COMMANDS or any(cmd in val for cmd in HARD_DENIED_COMMANDS)


def _validate_safe_scalar_value(flag: str, raw_val: str, label: str) -> str:
    _reject_shell_meta(raw_val, label)
    norm_val = _normalize_arg_token(raw_val)
    if _is_hard_denied_token(norm_val):
        raise ToolAdapterError(
            f"value for {flag} is hard-denied in local offline adapter",
            error_code="HARD_DENIED_EXTERNAL_ACTION",
        )
    if norm_val != raw_val:
        raise ToolAdapterError(
            f"{label} contains forbidden Unicode normalization, format characters, or whitespace",
            error_code="ARG_NOT_ALLOWED",
        )
    if (
        ".." in norm_val
        or any(bad in norm_val for bad in ("/", "\\", "%", ":", "@"))
        or not _SAFE_SCALAR_VALUE_RE.fullmatch(norm_val)
    ):
        raise ToolAdapterError(
            f"value for {flag} must be a safe scalar matching {_SAFE_SCALAR_VALUE_RE.pattern}",
            error_code="ARG_NOT_ALLOWED",
        )
    return norm_val


def _validate_extra_args(args: list[str]) -> list[str]:
    cleaned: list[str] = []
    idx = 0
    while idx < len(args):
        raw_arg = args[idx]
        if type(raw_arg) is not str:
            raise ToolAdapterError(f"args[{idx}] must be a string", error_code="INVALID_PARAMS")
        _reject_shell_meta(raw_arg, f"args[{idx}]")
        norm_tok = _normalize_arg_token(raw_arg)
        if _is_hard_denied_token(norm_tok):
            head = norm_tok.split("=", 1)[0].strip()
            raise ToolAdapterError(
                f"argument token is hard-denied in local offline adapter: {head}",
                error_code="HARD_DENIED_EXTERNAL_ACTION",
            )
        if norm_tok != raw_arg:
            raise ToolAdapterError(
                f"args[{idx}] contains forbidden Unicode normalization, format characters, or whitespace",
                error_code="ARG_NOT_ALLOWED",
            )
        if norm_tok in ALLOWED_FLAG_ONLY_ARGS:
            cleaned.append(norm_tok)
            idx += 1
            continue
        if "=" in norm_tok:
            flag, raw_val = norm_tok.split("=", 1)
            if flag not in ALLOWED_VALUED_ARGS:
                raise ToolAdapterError(
                    f"argument flag is not in the safe allowlist: {flag}",
                    error_code="ARG_NOT_ALLOWED",
                )
            safe_val = _validate_safe_scalar_value(flag, raw_val, f"args[{idx}]")
            cleaned.append(f"{flag}={safe_val}")
            idx += 1
            continue
        if norm_tok in ALLOWED_VALUED_ARGS:
            if idx + 1 >= len(args):
                raise ToolAdapterError(
                    f"argument flag {norm_tok} requires a safe scalar value",
                    error_code="INVALID_PARAMS",
                )
            next_raw = args[idx + 1]
            if type(next_raw) is not str:
                raise ToolAdapterError(f"args[{idx + 1}] must be a string", error_code="INVALID_PARAMS")
            safe_val = _validate_safe_scalar_value(norm_tok, next_raw, f"args[{idx + 1}]")
            cleaned.extend([norm_tok, safe_val])
            idx += 2
            continue
        raise ToolAdapterError(
            f"argument token is not in the safe allowlist: {norm_tok}",
            error_code="ARG_NOT_ALLOWED",
        )
    return cleaned


def _command_argv(action: str, paths: dict[str, str], extra_args: list[str]) -> list[str]:
    """The arguments after ``hyperframes <action>``, built only from what that upstream command declares."""
    spec = CLI_COMMANDS[action]
    placed = {"project_dir": spec.project, "output_path": spec.output, "input_path": spec.input}
    if action == "snapshot":  # its --output is a directory, so either parameter names it
        placed["snapshot_dir"] = spec.output
        if "output_path" in paths and "snapshot_dir" in paths:
            raise ToolAdapterError("give output_path or snapshot_dir, not both", error_code="INVALID_PARAMS")
    argv: list[str] = []
    for key, value in paths.items():
        flag = placed.get(key)
        if flag is None:
            raise ToolAdapterError(f"hyperframes {action} takes no {key}", error_code="ARG_NOT_DECLARED")
        argv.extend([flag, value] if flag else [value])
    given = {token.split("=", 1)[0] for token in extra_args if token.startswith("--")}
    undeclared = sorted(given - {"--help", *spec.flags, *spec.valued})
    if undeclared:
        raise ToolAdapterError(f"hyperframes {action} does not take {', '.join(undeclared)}", error_code="ARG_NOT_DECLARED")
    missing = [flag for flag in spec.required if flag not in given]
    if missing and "--help" not in given:
        raise ToolAdapterError(f"hyperframes {action} needs {', '.join(missing)} in args", error_code="ARG_REQUIRED")
    return [*argv, *extra_args]


def _cli_install_root(cli_path: str) -> Path:
    """What the CLI process must read to run: the ``node_modules`` it is installed in, or its package directory.

    Never a directory that contains the user's home; then only the file itself is shown."""
    cli = Path(cli_path).resolve()
    modules = [parent for parent in cli.parents if parent.name == "node_modules"]
    root = modules[-1] if modules else cli.parent.parent if cli.parent.name == "bin" else cli.parent
    home = Path.home().resolve()
    return cli if root == home or root in home.parents else root


def _read_only_confinement(node_bin: str, cli_path: str, scratch_root: Path | None, cwd: Path) -> dict[str, list]:
    """Landlock paths for a read-only command: writing is possible only in the discarded ``cwd``."""
    node = Path(node_bin).resolve()
    return {
        "read": ["/etc", "/dev/urandom", "/proc/self", "/proc/meminfo", "/proc/cpuinfo", "/proc/stat",
                 *([scratch_root] if scratch_root else [])],
        "read_exec": ["/usr", "/bin", "/lib", "/lib64", "/opt", node, _cli_install_root(cli_path)],
        "write": [cwd, "/dev/null"],
    }


def _reject_forbidden_env_overrides(actual_params: Any) -> None:
    if not isinstance(actual_params, dict) or "env" not in actual_params:
        return
    raw_env = actual_params.get("env")
    if isinstance(raw_env, dict):
        for key in raw_env:
            if type(key) is str and key.strip().upper() in FORBIDDEN_ENV_OVERRIDE_KEYS:
                raise ToolAdapterError(
                    f"env override key {key.strip().upper()} is forbidden in hyperframes adapter",
                    error_code="ENV_OVERRIDE_REFUSED",
                )
    raise ToolAdapterError(
        "arbitrary env overrides are forbidden in hyperframes adapter",
        error_code="ENV_OVERRIDE_REFUSED",
    )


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
        del now_fn  # accepted for existing callers; it only dated approvals, which authorise nothing

    def _resolve_node_bin(self) -> str | None:
        if self._node_path is not None:
            return find_executable((self._node_path,))
        return find_executable(DEFAULT_NODE_PATHS)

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
        error_msg: str | None = None
        if node_ver is None:
            status = "node_not_found"
            error_msg = (
                f"configured node_path not found or not executable: {self._node_path}"
                if self._node_path is not None
                else "node binary not found or version probe failed"
            )
        elif not node_ok:
            status = "runtime_mismatch"
            error_msg = f"host Node {node_ver} does not satisfy {self._manifest['required_host_runtime']}"
        elif ready:
            status = "ready"
        else:
            status = "degraded"
        result = {
            "ok": ready,
            "status": status,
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
        del gate  # not an authority (contracts.refuse_live_effect)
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
            _reject_forbidden_env_overrides(actual_params)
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

            if context is None:
                mission_id: Any = ""
            elif isinstance(context, dict):
                mission_id = context.get("mission_id", "")
            else:
                mission_id = getattr(context, "mission_id", "")

            consequence_class = action_spec["consequence_class"]
            scope_digest = compute_scope_digest(
                self.tool_id,
                action,
                actual_params,
                consequence_class,
                mission_id=mission_id,
            )
            o_hat = self._efference_predict(
                action,
                actual_params,
                consequence_class=consequence_class,
                dry_run=run_dry,
                expected_status=0 if not run_dry else None,
            )
            command_argv = _command_argv(action, confined_paths, extra_args)
            if not run_dry:
                refuse_live_effect(self.tool_id, action, consequence_class)
                refuse_if_stopped(context)

            resolved_node_bin = self._resolve_node_bin()
            node_bin = resolved_node_bin or (self._node_path if self._node_path is not None else "node")
            cli_entry = self._cli_path or "packages/cli/bin/hyperframes.mjs"
            argv: list[str] = [node_bin, cli_entry, action, *command_argv]

            scratch_root = (
                Path(self._workspace_scratch_root)
                if self._workspace_scratch_root and Path(self._workspace_scratch_root).is_dir()
                else None
            )
            env = dict(FORCED_ENV)
            # What a live run asks for. ``applied`` says what was really in force, and by whom.
            confinement_info: dict[str, Any] = {
                "network": "none",
                "isolate_network": True,
                "cwd_isolation": "empty-scratch-tempdir",
                "dotenv_autoload": "blocked",
                "workspace_scratch_root": self._workspace_scratch_root,
                "writable": "the discarded working directory only",
                "applied": "nothing ran",
            }

            if run_dry:
                return self._efference_finalize_envelope(
                    o_hat,
                    self._ok_envelope(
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
                            "fuel": FUEL_NOTE,
                        },
                        secrets=secrets,
                        confinement=confinement_info,
                    ),
                    secrets=secrets,
                )

            if not self._runner:
                if not resolved_node_bin:
                    return self._error_envelope(
                        action=action,
                        dry_run=False,
                        error=(
                            f"configured node_path not found or not executable: {self._node_path}"
                            if self._node_path is not None
                            else "node binary not found at absolute host paths"
                        ),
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

            # Without a STOP check run_isolated neither polls STOP nor kills what the CLI started when time runs out.
            stop_check = stop_check_of(context)
            if stop_check is None:
                raise ToolAdapterError(
                    "a live call needs a context with a callable stop_check, so founder STOP and the timeout can end "
                    "the CLI and everything it started",
                    error_code="STOP_CHECK_REQUIRED",
                )

            # Use system temp dir for empty scratch CWD so upward .env lookup cannot reach workspace_scratch_root/.env.
            with tempfile.TemporaryDirectory(prefix="hf-cwd-", dir=None) as scratch_cwd:
                cwd_path = Path(scratch_cwd)
                run_env = {**env, "TMPDIR": scratch_cwd}
                confine = _read_only_confinement(node_bin, cli_entry, scratch_root, cwd_path)
                if self._runner is not None:
                    proc = self._runner(
                        argv,
                        cwd=cwd_path,
                        isolate_network=True,
                        timeout=math.ceil(effective_timeout),
                        extra_env=run_env,
                        confine=confine,
                        stop_check=stop_check,
                    )
                else:
                    proc = run_isolated(
                        argv,
                        cwd=cwd_path,
                        isolate_network=True,
                        timeout=math.ceil(effective_timeout),
                        extra_env=run_env,
                        confine=confine,
                        stop_check=stop_check,
                    )
            # run_isolated refuses the command when it cannot confine it, so its return is the evidence.
            confinement_info["applied"] = (
                "none: injected runner, not verified"
                if self._runner is not None
                else "greg.capabilities.run_isolated"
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
            return self._efference_finalize_envelope(
                o_hat,
                self._ok_envelope(
                    action=action,
                    dry_run=False,
                    payload={"returncode": returncode, "stdout": stdout, "stderr": stderr},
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
        except WorkerInterrupted:  # a CapabilityError too, so it must come first
            return self._error_envelope(
                action=action,
                dry_run=safe_dry_run,
                error="founder STOP ended the hyperframes run and everything it started",
                error_code="STOPPED",
                secrets=secrets,
            )
        except CapabilityError as exc:
            return self._error_envelope(
                action=action,
                dry_run=safe_dry_run,
                error=str(exc),
                error_code="ISOLATION_REFUSED",
                failure_class=exc.failure_class if exc.failure_class is not None else "policy",
                secrets=secrets,
            )
        except subprocess.TimeoutExpired:
            return self._error_envelope(
                action=action,
                dry_run=safe_dry_run,
                error="hyperframes did not finish in time and was ended with everything it started",
                error_code="TIMEOUT",
                failure_class="transient",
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
