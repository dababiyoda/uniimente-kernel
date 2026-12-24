"""Governed external process/MCP adapter for ``VoiceStudio`` (``AGPL-3.0-only``).

License boundary: zero ``VoiceStudio`` source code is vendored into Kernel.
All interaction crosses an external process / MCP stdio (``backend.mcp_server``)
or loopback ``:3900`` boundary. Arbitrary HTTP route forwarding (especially
``telephony_twilio``, ``calls``, ``auth``, and ``marketplace``) is forbidden.

Covers all 9 verified ``@mcp.tool()`` tools (``generate_speech``,
``list_voices``, ``list_personalities``, ``list_languages``, ``transcribe``,
``check_health``, ``clone_voice``, ``describe_voice``, ``design_voice``) and
documents the 2 MCP resources (``voice://{profile_id}``, ``history://recent``).

Runtime note: ``wasmtime 49.0.0`` runs core WebAssembly modules only; this
adapter enforces a declarative WIT-shaped JSON manifest at the Python boundary.
"""
from __future__ import annotations

import base64
import os
import re
import stat
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from greg.capabilities import CapabilityError, InvocationContext
from greg.tools.contracts import (
    DEFAULT_BWRAP_PATHS,
    BaseToolAdapter,
    GateApproval,
    ToolAdapterError,
    check_fuel_limit,
    collect_secrets,
    compute_scope_digest,
    confine_path,
    find_executable,
    require_bool_strict,
    validate_action_and_params,
    validate_timeout,
    verify_gate_approval,
)

MAX_INPUT_BYTES = 200 * 1024 * 1024  # 200 MiB exact
MAX_ENCODED_BASE64_BYTES = ((MAX_INPUT_BYTES + 2) // 3) * 4
DEFAULT_PORT = 3900
RECOMMENDED_OUTPUT_MODE = "files"
FORBIDDEN_HTTP_ROUTES = ("telephony_twilio", "calls", "auth", "marketplace")
SPEECH_FORMATS = ("wav", "ogg", "opus")
VERIFIED_TOOLS = (
    "generate_speech",
    "list_voices",
    "list_personalities",
    "list_languages",
    "transcribe",
    "check_health",
    "clone_voice",
    "describe_voice",
    "design_voice",
)
MCP_RESOURCES = ("voice://{profile_id}", "history://recent")

_BASE64_RE = re.compile(r"^[A-Za-z0-9+/]*={0,2}$")
_DECODE_VALIDATE_THRESHOLD = 16 * 1024 * 1024  # Validate padding bits directly above 16 MiB


def _validate_base64_audio(encoded: Any, field_name: str) -> dict[str, Any]:
    """Validate base64 audio input without decoding oversized payloads into memory."""
    if type(encoded) is not str or not encoded.strip():
        raise ToolAdapterError(
            f"{field_name} must be a non-empty base64 string",
            error_code="INVALID_BASE64",
        )
    if "\x00" in encoded:
        raise ToolAdapterError(
            f"{field_name} contains forbidden NUL byte",
            error_code="INVALID_BASE64",
        )
    compact = "".join(encoded.split())
    if not compact or len(compact) % 4 != 0 or not _BASE64_RE.fullmatch(compact):
        raise ToolAdapterError(
            f"{field_name} is not valid RFC 4648 base64",
            error_code="INVALID_BASE64",
        )
    if len(compact) > MAX_ENCODED_BASE64_BYTES:
        raise ToolAdapterError(
            f"{field_name} exceeds MAX_INPUT_BYTES ({MAX_INPUT_BYTES} bytes)",
            error_code="INPUT_TOO_LARGE",
        )
    padding = 2 if compact.endswith("==") else (1 if compact.endswith("=") else 0)
    decoded_len = (len(compact) // 4) * 3 - padding
    if decoded_len <= 0:
        raise ToolAdapterError(
            f"{field_name} decoded payload is empty",
            error_code="INVALID_BASE64",
        )
    if decoded_len > MAX_INPUT_BYTES:
        raise ToolAdapterError(
            f"{field_name} decoded size {decoded_len} exceeds MAX_INPUT_BYTES ({MAX_INPUT_BYTES} bytes)",
            error_code="INPUT_TOO_LARGE",
        )
    if decoded_len <= _DECODE_VALIDATE_THRESHOLD:
        try:
            decoded = base64.b64decode(compact, validate=True)
        except Exception as exc:
            raise ToolAdapterError(
                f"{field_name} failed strict base64 decoding",
                error_code="INVALID_BASE64",
            ) from exc
        if len(decoded) > MAX_INPUT_BYTES:
            raise ToolAdapterError(
                f"{field_name} exceeds MAX_INPUT_BYTES ({MAX_INPUT_BYTES} bytes)",
                error_code="INPUT_TOO_LARGE",
            )
        decoded_len = len(decoded)
    else:
        # Verify canonical non-zero padding bits strictly without allocating 200+ MiB.
        if padding == 1:
            alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
            if alphabet.index(compact[-2]) & 0x03:
                raise ToolAdapterError(
                    f"{field_name} has invalid base64 padding bits",
                    error_code="INVALID_BASE64",
                )
        elif padding == 2:
            alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
            if alphabet.index(compact[-3]) & 0x0F:
                raise ToolAdapterError(
                    f"{field_name} has invalid base64 padding bits",
                    error_code="INVALID_BASE64",
                )
    return {"lane": "base64", "decoded_bytes": decoded_len}


def _check_regular_file_size(path: Path) -> int:
    """Open an existing file with ``O_NOFOLLOW`` and confirm regular file <= ``MAX_INPUT_BYTES``."""
    flags = os.O_RDONLY | os.O_CLOEXEC | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        raise ToolAdapterError(
            f"cannot safely open audio file: {exc.strerror or type(exc).__name__}",
            error_code="PATH_OPEN_REFUSED",
        ) from exc
    try:
        st = os.fstat(fd)
    finally:
        os.close(fd)
    if not stat.S_ISREG(st.st_mode):
        raise ToolAdapterError(
            "audio path must refer to a regular file",
            error_code="PATH_NOT_REGULAR_FILE",
        )
    if st.st_size > MAX_INPUT_BYTES:
        raise ToolAdapterError(
            f"audio file size {st.st_size} exceeds MAX_INPUT_BYTES ({MAX_INPUT_BYTES} bytes)",
            error_code="INPUT_TOO_LARGE",
        )
    return st.st_size


class VoiceStudioAdapter(BaseToolAdapter):
    """Governed adapter over external ``VoiceStudio`` MCP stdio / loopback boundary."""

    manifest_name = "voicestudio"

    def __init__(
        self,
        *,
        base_path: str | Path | None = None,
        transport: Callable[..., Any] | None = None,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        super().__init__()
        self._base_path = str(base_path) if base_path is not None else None
        self._transport = transport
        self._now_fn = now_fn

    def _effective_base_path(self) -> str | None:
        if self._base_path is not None:
            return self._base_path
        raw = os.environ.get("OMNIVOICE_MCP_BASE_PATH")
        return raw if raw else None

    def _base_path_status(self) -> tuple[bool, bool, str | None]:
        raw = self._effective_base_path()
        if not raw:
            return (False, False, "OMNIVOICE_MCP_BASE_PATH is not set")
        candidate = Path(raw)
        if not candidate.is_absolute():
            return (True, False, "OMNIVOICE_MCP_BASE_PATH must be an absolute directory")
        real = Path(os.path.realpath(candidate))
        if not real.is_dir():
            return (True, False, "OMNIVOICE_MCP_BASE_PATH does not exist or is not a directory")
        return (True, True, None)

    def _validate_audio_path(self, raw_path: Any, *, must_exist: bool) -> dict[str, Any]:
        base = self._effective_base_path()
        if not base:
            raise ToolAdapterError(
                "OMNIVOICE_MCP_BASE_PATH must be set for audio file path inputs",
                error_code="BASE_PATH_UNSET",
            )
        if not Path(base).is_absolute():
            raise ToolAdapterError(
                "OMNIVOICE_MCP_BASE_PATH must be an absolute directory path",
                error_code="BASE_PATH_INVALID",
            )
        resolved = confine_path(raw_path, base, must_exist=must_exist)
        size_bytes: int | None = None
        if resolved.exists():
            size_bytes = _check_regular_file_size(resolved)
        return {"lane": "path", "resolved_path": str(resolved), "file_bytes": size_bytes}

    def _validate_single_audio_lane(
        self,
        params: dict[str, Any],
        *,
        b64_key: str,
        path_key: str,
        must_exist: bool,
    ) -> dict[str, Any]:
        has_b64 = params.get(b64_key) is not None
        has_path = params.get(path_key) is not None
        if has_b64 == has_path:
            raise ToolAdapterError(
                f"exactly one of {b64_key} or {path_key} must be provided",
                error_code="AUDIO_LANE_INVALID",
            )
        if has_b64:
            return _validate_base64_audio(params[b64_key], b64_key)
        return self._validate_audio_path(params[path_key], must_exist=must_exist)

    def healthcheck(self) -> dict[str, Any]:
        configured, valid, reason = self._base_path_status()
        bwrap_path = find_executable(DEFAULT_BWRAP_PATHS)
        return {
            "ok": bool(configured and valid and (self._transport is not None or bwrap_path is not None)),
            "status": "ready" if (configured and valid and (self._transport is not None or bwrap_path is not None)) else "degraded",
            "tool_id": self.tool_id,
            "version": self._manifest["version"],
            "license_boundary": self.license_boundary,
            "vendored_code": False,
            "default_port": DEFAULT_PORT,
            "recommended_output_mode": RECOMMENDED_OUTPUT_MODE,
            "base_path_configured": configured,
            "base_path_valid": valid,
            "base_path_reason": reason,
            "bwrap_present": bwrap_path is not None,
            "transport_configured": self._transport is not None,
            "verified_tools": list(VERIFIED_TOOLS),
            "resources": list(MCP_RESOURCES),
            "forbidden_http_routes": list(FORBIDDEN_HTTP_ROUTES),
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
            if type(action) is str:
                norm_action = action.strip().casefold()
                for forbidden in FORBIDDEN_HTTP_ROUTES:
                    if forbidden in norm_action:
                        raise ToolAdapterError(
                            f"arbitrary HTTP route forwarding is forbidden: {forbidden}",
                            error_code="FORBIDDEN_ROUTE",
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

            audio_meta: dict[str, Any] | None = None
            if action == "transcribe":
                audio_meta = self._validate_single_audio_lane(
                    actual_params,
                    b64_key="audio_base64",
                    path_key="audio_path",
                    must_exist=not run_dry,
                )
            elif action == "clone_voice":
                audio_meta = self._validate_single_audio_lane(
                    actual_params,
                    b64_key="ref_audio_base64",
                    path_key="ref_audio_path",
                    must_exist=not run_dry,
                )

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

            # clone_voice ALWAYS requires explicit Gate approval + consent attestation,
            # even when dry_run=True.
            if action == "clone_voice":
                verify_gate_approval(
                    gate,
                    expected_scope=scope_digest,
                    consequence_class="external_contact",
                    requires_consent=True,
                    now=now,
                )
            elif not run_dry and consequence_class != "read_only":
                verify_gate_approval(
                    gate,
                    expected_scope=scope_digest,
                    consequence_class=consequence_class,
                    requires_consent=bool(action_spec["requires_consent"]),
                    now=now,
                )

            confinement_info = {
                "boundary": "external-process-agpl3",
                "output_mode_recommendation": RECOMMENDED_OUTPUT_MODE,
                "max_input_bytes": MAX_INPUT_BYTES,
                "base_path_configured": self._effective_base_path() is not None,
            }

            if run_dry:
                stub_payload: dict[str, Any] = {
                    "mode": "dry_run_stub",
                    "action": action,
                    "consequence_class": consequence_class,
                    "scope_digest": scope_digest,
                    "recommended_output_mode": RECOMMENDED_OUTPUT_MODE,
                    "timeout_s": effective_timeout,
                    "fuel_limit": effective_fuel,
                }
                if audio_meta is not None:
                    stub_payload["audio"] = audio_meta
                if action == "generate_speech":
                    stub_payload["format"] = actual_params.get("format", "wav")
                return self._ok_envelope(
                    action=action,
                    dry_run=True,
                    payload=stub_payload,
                    secrets=secrets,
                    confinement=confinement_info,
                )

            call_params = {
                k: v for k, v in actual_params.items() if k not in ("timeout_s", "fuel_limit")
            }
            if self._transport is not None:
                raw_result = self._transport(
                    action,
                    call_params,
                    timeout_s=effective_timeout,
                    env={"OMNIVOICE_MCP_OUTPUT_MODE": RECOMMENDED_OUTPUT_MODE},
                )
                return self._ok_envelope(
                    action=action,
                    dry_run=False,
                    payload=raw_result,
                    secrets=secrets,
                    confinement=confinement_info,
                )

            if not isinstance(context, InvocationContext):
                return self._error_envelope(
                    action=action,
                    dry_run=False,
                    error="no VoiceStudio transport injected and no greg.capabilities.InvocationContext supplied",
                    error_code="TRANSPORT_NOT_CONFIGURED",
                    failure_class="transient",
                    secrets=secrets,
                    confinement=confinement_info,
                )

            from greg import mcp_tools

            mcp_params = {
                "server": "voicestudio",
                "tool": action,
                "root": str(context.read_roots[0]) if context.read_roots else str(context.workspace),
                "command": ["/usr/bin/python3", "-m", "backend.mcp_server"],
                "arguments": call_params,
            }
            if consequence_class == "read_only":
                raw_result = mcp_tools.call(mcp_params, context)
            else:
                raw_result = mcp_tools.act(mcp_params, context)
            return self._ok_envelope(
                action=action,
                dry_run=False,
                payload=raw_result,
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
                error_code="MCP_CAPABILITY_REFUSED",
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
