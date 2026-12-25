"""Shared declarative WIT-shaped interface contracts and security boundary helpers for ``greg.tools``.

Runtime disclosure: ``wasmtime 49.0.0`` runs core WebAssembly modules only
(``foundry/systems/wasm.py`` lacks Wasm Component Model / WIT compilation).
Manifests in ``greg/tools/manifests/*.json`` are declarative WIT-shaped JSON
interface manifests enforced at the Python Gate/adapter boundary, NOT native
Wasm Component Model artifacts.

Every adapter in ``greg.tools`` defaults to ``dry_run=True``, validates actions
and parameters strictly with JSON Schema, confines filesystem paths against
traversal/encoding/prefix/symlink escapes, refuses every live effect until the
action is a registered Kernel capability (``refuse_live_effect``), scrubs
credentials from keys, values, errors, and digests, and wraps outputs under
``trust: "untrusted-external-data"``.
"""
from __future__ import annotations

import copy
import hashlib
import hmac
import json
import math
import os
import re
import stat
import tempfile
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import quote, quote_plus, unquote

from jsonschema import Draft202012Validator
from jsonschema import exceptions as jsonschema_exceptions

from greg.capabilities import CapabilityError, run_isolated
from greg.mcp_tools import MAX_RESULT_BYTES as MCP_MAX_RESULT_BYTES

RUNTIME_NOTE = (
    "wasmtime 49.0.0 runs core WebAssembly modules only "
    "(foundry/systems/wasm.py lacks Wasm Component Model / WIT compilation); "
    "these are declarative WIT-shaped JSON interface manifests enforced at the "
    "Python Gate/adapter boundary, NOT native Wasm Component Model artifacts."
)
TRUST_LABEL = "untrusted-external-data"
MAX_RESULT_BYTES = MCP_MAX_RESULT_BYTES  # 256 * 1024

CONSEQUENCE_CLASSES = (
    "read_only",
    "internal_write",
    "external_contact",
    "financial",
    "irreversible",
)
CONSEQUENCE_RANK = {name: idx for idx, name in enumerate(CONSEQUENCE_CLASSES)}

DEFAULT_NODE_PATHS = (
    "/usr/bin/node",
    "/usr/local/bin/node",
    "/opt/homebrew/bin/node",
    "/opt/nvm/current/bin/node",
)
DEFAULT_BWRAP_PATHS = ("/usr/bin/bwrap", "/bin/bwrap", "/usr/local/bin/bwrap")

SECRET_ENV_NAMES = (
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "GOOGLE_MAPS_API_KEY",
    "CESIUM_ION_TOKEN",
    "GITHUB_TOKEN",
    "GH_TOKEN",
    "HF_TOKEN",
    "OMNIVOICE_API_KEY",
    "TWILIO_AUTH_TOKEN",
    "AWS_SECRET_ACCESS_KEY",
)

TOKEN_PREFIX_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9_-]{12,}"),
    re.compile(r"ghp_[A-Za-z0-9]{12,}"),
    re.compile(r"gho_[A-Za-z0-9]{12,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{12,}"),
    re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"hf_[A-Za-z0-9]{12,}"),
    re.compile(r"AIza[A-Za-z0-9_-]{12,}"),
    re.compile(r"\bBearer(?:%20|\s+)[A-Za-z0-9._~+/=-]{8,}", re.IGNORECASE),
    re.compile(r"AKIA[0-9A-Z]{16}"),
)
_TRUNCATED_SUFFIX = "...[truncated]"
_MAX_ACTION_BYTES = 512
_MIN_SECRET_LEN = 4
_PCT_LOWER_RE = re.compile(r"%(?:25)?[0-9A-Fa-f]{2}")
_SCRUB_DELIM_RE = re.compile(r"[\s\"',:;=(){}\[\]<>]+")
_MIXED_TOKEN_RE = re.compile(r"[^\s\"',]{16,}")
_HAS_DIGIT_RE = re.compile(r"\d")
_HAS_ALPHA_RE = re.compile(r"[A-Za-z]")

_ACTION_SPEC_SCHEMA = {
    "type": "object",
    "required": [
        "description",
        "consequence_class",
        "requires_consent",
        "inputs_schema",
        "outputs_schema",
    ],
    "properties": {
        "description": {"type": "string", "minLength": 1},
        "consequence_class": {"type": "string", "enum": list(CONSEQUENCE_CLASSES)},
        "requires_consent": {"type": "boolean"},
        "inputs_schema": {"type": "object"},
        "outputs_schema": {"type": "object"},
    },
    "additionalProperties": False,
}

MANIFEST_SCHEMA = {
    "type": "object",
    "required": [
        "tool_id",
        "version",
        "license_boundary",
        "consequence_class",
        "allowed_hosts",
        "read_roots",
        "write_roots",
        "dry_run_default",
        "fuel_limit",
        "timeout_s",
        "required_host_runtime",
        "runtime_note",
        "inputs_schema",
        "outputs_schema",
        "actions",
    ],
    "properties": {
        "tool_id": {"type": "string", "pattern": r"^[a-z][a-z0-9_-]{1,63}$"},
        "version": {"type": "string", "minLength": 1},
        "license_boundary": {"type": "string", "minLength": 1},
        "source_repo": {"type": "string", "minLength": 1},
        "source_commit": {"type": "string", "pattern": r"^[0-9a-f]{40}$"},
        "consequence_class": {"type": "string", "enum": list(CONSEQUENCE_CLASSES)},
        "allowed_hosts": {
            "type": "array",
            "items": {"type": "string", "minLength": 1},
            "uniqueItems": True,
        },
        "read_roots": {"type": "array", "items": {"type": "string", "minLength": 1}},
        "write_roots": {"type": "array", "items": {"type": "string", "minLength": 1}},
        "dry_run_default": {"const": True},
        "fuel_limit": {"type": "integer", "minimum": 1},
        "timeout_s": {"type": "number", "exclusiveMinimum": 0},
        "required_host_runtime": {"type": "string", "minLength": 1},
        "runtime_note": {"type": "string", "minLength": 1},
        "resources": {"type": "array", "items": {"type": "string", "minLength": 1}},
        "security_notice": {"type": "string", "minLength": 1},
        "metadata": {"type": "object"},
        "inputs_schema": {"type": "object"},
        "outputs_schema": {"type": "object"},
        "actions": {
            "type": "object",
            "minProperties": 1,
            "additionalProperties": _ACTION_SPEC_SCHEMA,
        },
    },
    "additionalProperties": False,
}

_MANIFEST_VALIDATOR = Draft202012Validator(MANIFEST_SCHEMA)
_MANIFEST_DIR = Path(__file__).resolve().parent / "manifests"
_ENCODED_TRAVERSAL_MARKERS = ("%2e", "%2f", "%5c")
_NODE_VERSION_RE = re.compile(
    r"^v?([0-9]+)\.([0-9]+)\.([0-9]+)(?:\+[0-9A-Za-z.-]+)?$",
    re.ASCII,
)


class ToolAdapterError(ValueError):
    """Structured refusal raised internally by tool adapter validation and boundary checks."""

    def __init__(
        self,
        message: str,
        *,
        error_code: str = "POLICY_REFUSED",
        failure_class: str = "policy",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.failure_class = failure_class
        self.details = dict(details or {})


@dataclass(frozen=True)
class GateApproval:
    """The shape of an approval for one scoped invocation. It is NOT an authority.

    Anyone can construct one, it is not signed, it can be used many times and it may never expire. It is checked
    only as a preview requirement (``clone_voice`` asks for attested consent even in a dry run). It never lets a
    live effect run: see ``refuse_live_effect``.
    """

    scope_digest: str
    consequence_class: str
    approved_by: str
    verdict: str = "approved"
    expires_at: str | None = None
    consent_attested: bool = False
    external_contact_approved: bool = False


class ToolAdapter(Protocol):
    """Common interface implemented by every governed external tool adapter."""

    def manifest(self) -> dict[str, Any]: ...

    def healthcheck(self) -> dict[str, Any]: ...

    def invoke(
        self,
        action: str,
        params: dict[str, Any] | None = None,
        *,
        dry_run: bool = True,
        context: Any = None,
        gate: GateApproval | None = None,
    ) -> dict[str, Any]: ...


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            raise ToolAdapterError(f"duplicate JSON key: {key}", error_code="INVALID_MANIFEST")
        obj[key] = value
    return obj


def _reject_non_finite_constant(token: str) -> Any:
    raise ToolAdapterError(f"non-finite JSON constant: {token}", error_code="INVALID_NUMBER")


def _assert_finite(value: Any, path: str = "$") -> None:
    if isinstance(value, float) and not math.isfinite(value):
        raise ToolAdapterError(
            f"non-finite float at {path}",
            error_code="INVALID_NUMBER",
        )
    if isinstance(value, dict):
        for k, v in value.items():
            _assert_finite(v, f"{path}.{k}")
    elif isinstance(value, (list, tuple)):
        for idx, item in enumerate(value):
            _assert_finite(item, f"{path}[{idx}]")


def canonical_json(value: Any) -> str:
    """Serialize ``value`` deterministically for digests and byte-size checks."""
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    )


def _validate_scope_value(value: Any, path: str = "$") -> None:
    if value is None or type(value) in (bool, int, str):
        return
    if type(value) is float:
        if not math.isfinite(value):
            raise ToolAdapterError(f"non-finite float at {path}", error_code="INVALID_NUMBER")
        return
    if type(value) is dict:
        for k, v in value.items():
            if type(k) is not str:
                raise ToolAdapterError(
                    f"scope dict key at {path} must be strictly a str, got {type(k).__name__}",
                    error_code="INVALID_SCOPE",
                )
            _validate_scope_value(v, f"{path}.{k}")
        return
    if type(value) in (list, tuple):
        for idx, item in enumerate(value):
            _validate_scope_value(item, f"{path}[{idx}]")
        return
    raise ToolAdapterError(
        f"non-JSON-serializable value at {path}: {type(value).__name__}",
        error_code="INVALID_SCOPE",
    )


def compute_scope_digest(
    tool_id: str,
    action: str,
    params: dict[str, Any],
    consequence_class: str,
    mission_id: str = "",
) -> str:
    """Return deterministic ``sha256:...`` digest binding a Gate approval to one exact action scope."""
    if type(tool_id) is not str or not tool_id:
        raise ToolAdapterError("tool_id must be a non-empty string", error_code="INVALID_SCOPE")
    if type(action) is not str or not action:
        raise ToolAdapterError("action must be a non-empty string", error_code="INVALID_SCOPE")
    if type(params) is not dict:
        raise ToolAdapterError("params must be a dict", error_code="INVALID_SCOPE")
    if type(consequence_class) is not str or consequence_class not in CONSEQUENCE_CLASSES:
        raise ToolAdapterError("invalid consequence_class", error_code="INVALID_SCOPE")
    if type(mission_id) is not str:
        raise ToolAdapterError("mission_id must be a string", error_code="INVALID_SCOPE")
    _validate_scope_value(params)
    try:
        canonical = canonical_json(
            {
                "action": action,
                "consequence_class": consequence_class,
                "mission_id": mission_id,
                "params": params,
                "tool_id": tool_id,
            }
        )
    except ToolAdapterError:
        raise
    except (TypeError, ValueError) as exc:
        raise ToolAdapterError(
            f"scope payload is not JSON-serializable: {exc}",
            error_code="INVALID_SCOPE",
        ) from exc
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _parse_aware_iso8601(raw: str, label: str) -> datetime:
    if type(raw) is not str or not raw.strip():
        raise ToolAdapterError(f"{label} must be an ISO-8601 timestamp", error_code="GATE_INVALID_EXPIRY")
    candidate = raw.strip()
    if candidate.endswith("Z"):
        candidate = candidate[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise ToolAdapterError(
            f"{label} is not valid ISO-8601",
            error_code="GATE_INVALID_EXPIRY",
        ) from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ToolAdapterError(
            f"{label} must include a timezone offset",
            error_code="GATE_INVALID_EXPIRY",
        )
    return parsed.astimezone(UTC)


def verify_gate_approval(
    gate: Any,
    *,
    expected_scope: str,
    consequence_class: str,
    requires_consent: bool = False,
    requires_external_contact: bool = False,
    now: datetime | None = None,
) -> None:
    """Strictly validate a ``GateApproval`` proof for one scoped action."""
    if not isinstance(gate, GateApproval):
        raise ToolAdapterError(
            "explicit GateApproval instance is required",
            error_code="GATE_APPROVAL_REQUIRED",
        )
    if type(gate.verdict) is not str or gate.verdict != "approved":
        raise ToolAdapterError(
            "Gate approval verdict must equal 'approved'",
            error_code="GATE_NOT_APPROVED",
        )
    if type(gate.approved_by) is not str or not gate.approved_by.strip():
        raise ToolAdapterError(
            "Gate approval requires a non-empty approved_by identity",
            error_code="GATE_MISSING_APPROVER",
        )
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in gate.approved_by):
        raise ToolAdapterError(
            "Gate approval approved_by must not contain control characters",
            error_code="GATE_INVALID_APPROVER",
        )
    if type(gate.consequence_class) is not str or gate.consequence_class not in CONSEQUENCE_CLASSES:
        raise ToolAdapterError(
            "Gate approval has invalid consequence_class",
            error_code="GATE_INVALID_CONSEQUENCE",
        )
    if type(consequence_class) is not str or consequence_class not in CONSEQUENCE_CLASSES:
        raise ToolAdapterError(
            "required consequence_class is invalid",
            error_code="GATE_INVALID_CONSEQUENCE",
        )
    if CONSEQUENCE_RANK[gate.consequence_class] < CONSEQUENCE_RANK[consequence_class]:
        raise ToolAdapterError(
            f"Gate approval consequence_class '{gate.consequence_class}' is below required '{consequence_class}'",
            error_code="GATE_INSUFFICIENT_CLASS",
        )
    if (
        type(gate.scope_digest) is not str
        or not gate.scope_digest
        or type(expected_scope) is not str
        or not expected_scope
        or not hmac.compare_digest(
            gate.scope_digest.encode("utf-8"),
            expected_scope.encode("utf-8"),
        )
    ):
        raise ToolAdapterError(
            "Gate approval scope_digest does not match this action scope",
            error_code="GATE_SCOPE_MISMATCH",
        )
    if gate.expires_at is not None:
        expires_utc = _parse_aware_iso8601(gate.expires_at, "expires_at")
        if now is None:
            ref_now = datetime.now(UTC)
        elif isinstance(now, datetime) and now.tzinfo is not None and now.utcoffset() is not None:
            ref_now = now.astimezone(UTC)
        else:
            raise ToolAdapterError("now must be timezone-aware", error_code="GATE_INVALID_EXPIRY")
        if expires_utc <= ref_now:
            raise ToolAdapterError("Gate approval has expired", error_code="GATE_EXPIRED")
    if requires_consent and gate.consent_attested is not True:
        raise ToolAdapterError(
            "Gate approval requires explicit consent_attested=True",
            error_code="GATE_CONSENT_REQUIRED",
        )
    if requires_external_contact and gate.external_contact_approved is not True:
        raise ToolAdapterError(
            "Gate approval requires explicit external_contact_approved=True",
            error_code="GATE_EXTERNAL_CONTACT_REQUIRED",
        )


def refuse_live_effect(tool_id: str, action: str, consequence_class: str) -> None:
    """Refuse every live action above ``read_only``, whatever approval object the caller holds.

    Only the Kernel's Consequence Gate may authorise an effect: it issues a signed single-use grant with an expiry,
    journals the dispatch and honours STOP. No action of these adapters is a registered Kernel capability yet, so
    no such grant can reach this code, and an object the caller built itself must not stand in for one.
    """
    if consequence_class != "read_only":
        raise ToolAdapterError(
            f"live {tool_id}.{action} is {consequence_class} and is refused: it is not registered as a Kernel "
            "capability, so no signed single-use Gate grant exists for it (a GateApproval is not an authority)",
            error_code="KERNEL_CAPABILITY_REQUIRED",
        )


def stop_check_of(context: Any) -> Any:
    """The founder's STOP check carried by an invocation context (object or dict), or ``None``."""
    check = context.get("stop_check") if isinstance(context, dict) else getattr(context, "stop_check", None)
    return check if callable(check) else None


def refuse_if_stopped(context: Any) -> None:
    """Start nothing live while STOP is in force."""
    check = stop_check_of(context)
    if check is not None and check():
        raise ToolAdapterError("founder STOP is in force; nothing was started", error_code="STOPPED")


def reported_failure(result: Any) -> str | None:
    """The failure an MCP server reported inside an answer that arrived normally, or ``None``.

    MCP marks a failed tool call with ``isError``. The caller must not report such an answer as ``ok``."""
    if isinstance(result, dict) and (result.get("isError") is True or result.get("is_error") is True):
        return "the tool reported a failure (isError)"
    return None


def require_bool_strict(val: Any, name: str = "dry_run") -> bool:
    """Require an exact ``bool`` instance (reject strings, integers, and ``None``)."""
    if type(val) is not bool:
        raise ToolAdapterError(
            f"{name} must be strictly a bool, got {type(val).__name__}",
            error_code="INVALID_BOOLEAN",
        )
    return val


def validate_timeout(timeout_s: Any, max_timeout_s: float) -> float:
    """Validate a positive finite timeout capped by ``max_timeout_s``."""
    if type(timeout_s) is bool or not isinstance(timeout_s, (int, float)):
        raise ToolAdapterError("timeout_s must be a finite positive number", error_code="INVALID_TIMEOUT")
    value = float(timeout_s)
    if not math.isfinite(value) or value <= 0.0:
        raise ToolAdapterError("timeout_s must be finite and > 0", error_code="INVALID_TIMEOUT")
    if value > float(max_timeout_s):
        raise ToolAdapterError(
            f"timeout_s {value} exceeds manifest cap {max_timeout_s}",
            error_code="TIMEOUT_EXCEEDS_CAP",
        )
    return value


# Fuel is only checked against the manifest cap and echoed. No runtime here meters it, so results say so.
FUEL_NOTE = "validated, not metered"


def check_fuel_limit(requested_fuel: Any, max_fuel_limit: int) -> int:
    """Validate an integer fuel budget capped by the manifest's ``fuel_limit``."""
    if type(requested_fuel) is not int:
        raise ToolAdapterError("fuel_limit must be strictly an int", error_code="INVALID_FUEL_LIMIT")
    if requested_fuel <= 0:
        raise ToolAdapterError("fuel_limit must be > 0", error_code="INVALID_FUEL_LIMIT")
    if requested_fuel > max_fuel_limit:
        raise ToolAdapterError(
            f"fuel_limit {requested_fuel} exceeds manifest cap {max_fuel_limit}",
            error_code="FUEL_EXCEEDS_CAP",
        )
    return requested_fuel


def validate_manifest(manifest: dict[str, Any]) -> dict[str, Any]:
    """Validate a declarative WIT-shaped tool manifest strictly against ``MANIFEST_SCHEMA``."""
    if type(manifest) is not dict:
        raise ToolAdapterError("manifest must be a JSON object", error_code="INVALID_MANIFEST")
    _assert_finite(manifest)
    errors = sorted(_MANIFEST_VALIDATOR.iter_errors(manifest), key=lambda err: list(err.path))
    if errors:
        first = errors[0]
        where = ".".join(str(p) for p in first.path) or "$"
        raise ToolAdapterError(
            f"invalid manifest at {where}: {first.message}",
            error_code="INVALID_MANIFEST",
        )
    if manifest["dry_run_default"] is not True:
        raise ToolAdapterError("dry_run_default must be strictly true", error_code="INVALID_MANIFEST")
    if type(manifest["fuel_limit"]) is not int:
        raise ToolAdapterError("fuel_limit must be strictly an integer", error_code="INVALID_MANIFEST")
    if type(manifest["timeout_s"]) is bool or not math.isfinite(float(manifest["timeout_s"])):
        raise ToolAdapterError("timeout_s must be a finite positive number", error_code="INVALID_MANIFEST")
    note = manifest["runtime_note"]
    if "core WebAssembly" not in note or "wasmtime" not in note or "WIT" not in note:
        raise ToolAdapterError(
            "runtime_note must truthfully disclose wasmtime core WebAssembly / non-WIT limitation",
            error_code="INVALID_MANIFEST",
        )
    schemas_to_check: list[tuple[str, dict[str, Any]]] = [
        ("inputs_schema", manifest["inputs_schema"]),
        ("outputs_schema", manifest["outputs_schema"]),
    ]
    for action_name, action_spec in manifest["actions"].items():
        if type(action_spec["requires_consent"]) is not bool:
            raise ToolAdapterError(
                f"action {action_name}.requires_consent must be bool",
                error_code="INVALID_MANIFEST",
            )
        schemas_to_check.append((f"actions.{action_name}.inputs_schema", action_spec["inputs_schema"]))
        schemas_to_check.append((f"actions.{action_name}.outputs_schema", action_spec["outputs_schema"]))
    for label, schema in schemas_to_check:
        try:
            Draft202012Validator.check_schema(schema)
        except jsonschema_exceptions.SchemaError as exc:
            raise ToolAdapterError(
                f"invalid JSON Schema at {label}: {exc.message}",
                error_code="INVALID_MANIFEST",
            ) from exc
    return manifest


def load_manifest(name: str) -> dict[str, Any]:
    """Load and validate ``greg/tools/manifests/<name>.json`` strictly."""
    if not re.fullmatch(r"[a-z][a-z0-9_-]{1,63}", name):
        raise ToolAdapterError(f"invalid manifest name: {name!r}", error_code="INVALID_MANIFEST")
    path = _MANIFEST_DIR / f"{name}.json"
    raw = path.read_text(encoding="utf-8")
    parsed = json.loads(
        raw,
        object_pairs_hook=_reject_duplicate_keys,
        parse_constant=_reject_non_finite_constant,
    )
    validate_manifest(parsed)
    return parsed


def _safe_repr(val: Any) -> str:
    """Return ``repr(val)`` without crashing or leaking text from pathological ``__repr__``."""
    if type(val) is str:
        return repr(val)
    try:
        return repr(val)
    except Exception:  # noqa: BLE001 - pathological __repr__ must not crash or leak text
        return "<unrepresentable>"


def validate_action_and_params(
    manifest: dict[str, Any],
    action: Any,
    params: Any,
) -> dict[str, Any]:
    """Validate exact action name and JSON-Schema-validate ``params`` against that action."""
    if type(action) is not str or action not in manifest["actions"]:
        raise ToolAdapterError(
            f"unknown or disallowed action: {_safe_repr(action)}",
            error_code="UNKNOWN_ACTION",
        )
    if type(params) is not dict:
        raise ToolAdapterError(
            "params must be a dict",
            error_code="INVALID_PARAMS",
        )
    _assert_finite(params)
    action_spec = manifest["actions"][action]
    validator = Draft202012Validator(action_spec["inputs_schema"])
    errors = sorted(validator.iter_errors(params), key=lambda err: list(err.path))
    if errors:
        first = errors[0]
        where = ".".join(str(p) for p in first.path) or "$"
        raise ToolAdapterError(
            f"invalid params at {where}: {first.message}",
            error_code="INVALID_PARAMS",
        )
    return action_spec


def reject_encoded_traversal(raw_text: str, *, error_code: str = "PATH_TRAVERSAL") -> None:
    """Reject NUL bytes, backslashes, URL-encoded traversal markers, and ``..`` segments."""
    if type(raw_text) is not str or not raw_text:
        raise ToolAdapterError("path must be a non-empty string", error_code=error_code)
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw_text):
        raise ToolAdapterError("path contains forbidden control characters", error_code=error_code)
    current = raw_text
    for _ in range(5):
        lowered = current.lower()
        if "\x00" in current or "\\" in current:
            raise ToolAdapterError("path contains forbidden NUL or backslash", error_code=error_code)
        if any(marker in lowered for marker in _ENCODED_TRAVERSAL_MARKERS):
            raise ToolAdapterError("path contains forbidden URL-encoded traversal", error_code=error_code)
        segments = current.split("/")
        if ".." in segments:
            raise ToolAdapterError("path contains forbidden parent traversal segment", error_code=error_code)
        decoded = unquote(current)
        if decoded == current:
            break
        current = decoded
    else:
        raise ToolAdapterError("path contains excessive percent encoding", error_code=error_code)


def confine_path(
    raw_path: Any,
    root: str | Path,
    *,
    must_exist: bool = False,
    allow_root: bool = False,
    allow_symlinks: bool = False,
) -> Path:
    """Confine ``raw_path`` strictly inside existing absolute directory ``root``.

    Rejects non-strings, empty/whitespace-only paths, control characters, NUL,
    backslashes, single/double URL-encoded traversal (``%2e``, ``%2f``, ``%5c``),
    ``..`` segments, prefix confusion (``/tmp/base`` vs ``/tmp/base2``), and
    symlink escapes along both intermediate directories and leaf entries.
    """
    if type(raw_path) is not str or not raw_path.strip():
        raise ToolAdapterError("path must be a non-empty string", error_code="PATH_INVALID")
    reject_encoded_traversal(raw_path, error_code="PATH_TRAVERSAL")
    if not isinstance(root, (str, Path)):
        raise ToolAdapterError("confinement root must be a path", error_code="ROOT_INVALID")
    root_path = Path(root)
    if not root_path.is_absolute():
        raise ToolAdapterError("confinement root must be an absolute directory", error_code="ROOT_INVALID")
    root_real = Path(os.path.realpath(root_path))
    if not root_real.is_dir():
        raise ToolAdapterError("confinement root does not exist or is not a directory", error_code="ROOT_INVALID")

    root_norm = Path(os.path.normpath(str(root_path)))
    path_obj = Path(raw_path)
    if path_obj.is_absolute():
        norm_candidate = Path(os.path.normpath(str(path_obj)))
        if norm_candidate.is_relative_to(root_real):
            rel_parts = norm_candidate.relative_to(root_real).parts
        elif root_norm != root_real and norm_candidate.is_relative_to(root_norm):
            rel_parts = norm_candidate.relative_to(root_norm).parts
        else:
            raise ToolAdapterError("path escapes confinement root", error_code="PATH_ESCAPE")
    else:
        norm_candidate = Path(os.path.normpath(str(root_real / path_obj)))
        if not norm_candidate.is_relative_to(root_real):
            raise ToolAdapterError("path escapes confinement root", error_code="PATH_ESCAPE")
        rel_parts = norm_candidate.relative_to(root_real).parts

    # Walk every existing component beneath root_real using lstat so parent-dir and
    # leaf symlinks inside the root are detected before realpath resolves them away.
    cursor = root_real
    for part in rel_parts:
        cursor = cursor / part
        try:
            st = os.lstat(cursor)
        except FileNotFoundError:
            break
        if stat.S_ISLNK(st.st_mode):
            target_real = Path(os.path.realpath(cursor))
            if not target_real.is_relative_to(root_real):
                raise ToolAdapterError("symlink escapes confinement root", error_code="PATH_SYMLINK_ESCAPE")
            if not allow_symlinks:
                raise ToolAdapterError("symlinks are refused inside confinement root", error_code="PATH_SYMLINK_REFUSED")

    resolved = Path(os.path.realpath(root_real.joinpath(*rel_parts)))
    if not resolved.is_relative_to(root_real):
        raise ToolAdapterError("resolved path escapes confinement root", error_code="PATH_ESCAPE")
    if not allow_root and resolved == root_real:
        raise ToolAdapterError("path must point beneath confinement root, not the root itself", error_code="PATH_IS_ROOT")
    if must_exist and not resolved.exists():
        raise ToolAdapterError("path does not exist inside confinement root", error_code="PATH_NOT_FOUND")
    return resolved


def find_executable(candidates: Iterable[str]) -> str | None:
    """Return the first absolute executable path from ``candidates`` without PATH lookups."""
    for candidate in candidates:
        path = Path(candidate)
        if path.is_absolute() and os.path.isfile(path) and os.access(path, os.X_OK):
            return str(path)
    return None


def parse_node_version(raw: str | None) -> tuple[int, int, int] | None:
    """Parse ``vX.Y.Z`` or ``X.Y.Z`` into a 3-tuple of ints, or ``None`` if invalid."""
    if type(raw) is not str:
        return None
    match = _NODE_VERSION_RE.fullmatch(raw.strip())
    if not match:
        return None
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def probe_node_version(node_path: str | Path | None = None) -> str | None:
    """Probe the local Node binary version inside an isolated no-network command.

    When ``node_path`` is explicitly supplied (non-``None``), never falls back
    to ``DEFAULT_NODE_PATHS``.
    """
    node_bin = str(node_path) if node_path is not None else find_executable(DEFAULT_NODE_PATHS)
    if not node_bin:
        return None
    if not (Path(node_bin).is_absolute() and os.path.isfile(node_bin) and os.access(node_bin, os.X_OK)):
        return None
    try:
        with tempfile.TemporaryDirectory(prefix="greg-node-probe-") as scratch:
            proc = run_isolated(
                [node_bin, "-v"],
                cwd=Path(scratch),
                isolate_network=True,
                timeout=5,
            )
    except (CapabilityError, OSError, TimeoutError, ValueError):
        return None
    except Exception as exc:
        if type(exc).__name__ == "TimeoutExpired":
            return None
        raise
    if proc.returncode != 0:
        return None
    raw_out = proc.stdout or b""
    text = raw_out.decode("utf-8", errors="replace") if isinstance(raw_out, (bytes, bytearray)) else str(raw_out)
    return text.strip() or None


def _truncate_utf8(text: str, max_bytes: int) -> str:
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text
    suffix_bytes = _TRUNCATED_SUFFIX.encode("utf-8")
    budget = max(0, max_bytes - len(suffix_bytes))
    return encoded[:budget].decode("utf-8", errors="ignore") + _TRUNCATED_SUFFIX


def collect_secrets(context: Any = None, extra_secrets: Iterable[str] = ()) -> tuple[str, ...]:
    """Collect candidate secret values solely as in-memory redaction needles.

    Note: ``greg.capabilities.SecretBroker`` instances on ``InvocationContext.secrets``
    are intentionally not bulk-resolved here (each handle requires audited ``resolve()``);
    callers passing resolved values must include them via ``extra_secrets`` or match
    ``TOKEN_PREFIX_PATTERNS``.
    """
    found: list[str] = []
    seen: set[str] = set()

    def _add(item: Any) -> None:
        if type(item) is str:
            stripped = item.strip()
            if len(stripped) >= _MIN_SECRET_LEN and stripped not in seen:
                seen.add(stripped)
                found.append(stripped)

    for value in extra_secrets:
        _add(value)

    if context is not None:
        raw_secrets = context.get("secrets") if isinstance(context, dict) else getattr(context, "secrets", None)
        if isinstance(raw_secrets, dict):
            for val in raw_secrets.values():
                _add(val)
        elif isinstance(raw_secrets, (list, tuple, set, frozenset)):
            for val in raw_secrets:
                _add(val)

    for env_name in SECRET_ENV_NAMES:
        val = os.environ.get(env_name)
        if val:
            _add(val)

    return tuple(found)


def _lower_pct(text: str) -> str:
    """Index-preserving ASCII lowercase for ``%XX`` and ``%25XX`` percent-encoded sequences."""
    return _PCT_LOWER_RE.sub(lambda m: m.group(0).lower(), text) if "%" in text else text


def _expand_secret_needles(
    secrets: Iterable[str],
    *,
    include_delimiter_tokens: bool = True,
) -> list[str]:
    """Build order-preserving deduplicated redaction needles (len >= 4) including variants.

    Single source of truth used by both ``scrub_text()`` and ``scrub_value()``.
    All emitted needles pass through ``_lower_pct()`` (1:1 index-preserving) so
    single and double percent-encoded sequences match case-insensitively across
    mixed-case escapes (e.g. ``%252F`` and ``%252b``).
    """
    needles: dict[str, None] = {}

    def _add_if_long(text: str) -> None:
        if len(text) >= _MIN_SECRET_LEN:
            needles[_lower_pct(text)] = None

    def _add_with_variants(candidate: str) -> None:
        if len(candidate) < _MIN_SECRET_LEN:
            return
        q_full_upper = quote(candidate, safe="")
        q_full_lower = _lower_pct(q_full_upper)
        q_def_upper = quote(candidate)
        q_def_lower = _lower_pct(q_def_upper)
        qp_upper = quote_plus(candidate)
        qp_lower = _lower_pct(qp_upper)
        for url_var in (
            candidate,
            q_full_upper,
            q_full_lower,
            q_def_upper,
            q_def_lower,
            qp_upper,
            qp_lower,
            quote(q_full_upper, safe=""),
            quote(q_full_lower, safe=""),
            quote(q_def_upper, safe=""),
            quote(q_def_lower, safe=""),
            quote(q_def_upper),
            quote(q_def_lower),
            quote(qp_upper, safe=""),
            quote(qp_lower, safe=""),
        ):
            _add_if_long(url_var)

        j_ascii = json.dumps(candidate, ensure_ascii=True)[1:-1]
        j_utf8 = json.dumps(candidate, ensure_ascii=False)[1:-1]
        py_repr = repr(candidate)[1:-1]
        bytes_repr = repr(candidate.encode("utf-8"))[2:-1]
        for base in dict.fromkeys((candidate, j_ascii, j_utf8, py_repr, bytes_repr)):
            _add_if_long(base)
            _add_if_long(base.replace("/", r"\/"))
            go_low = base.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
            go_up = base.replace("<", r"\u003C").replace(">", r"\u003E").replace("&", r"\u0026")
            for go_var in (
                go_low,
                go_low.replace("'", r"\u0027"),
                go_up,
                go_up.replace("'", r"\u0027"),
            ):
                _add_if_long(go_var)
                _add_if_long(go_var.replace("/", r"\/"))

    for secret in secrets:
        if type(secret) is not str:
            continue
        stripped = secret.strip()
        if len(stripped) < _MIN_SECRET_LEN:
            continue
        _add_with_variants(stripped)
        collapsed = " ".join(secret.split())
        if len(collapsed) >= _MIN_SECRET_LEN:
            _add_with_variants(collapsed)
        for line in secret.splitlines():
            line_stripped = line.strip()
            if len(line_stripped) >= _MIN_SECRET_LEN:
                _add_with_variants(line_stripped)
        for token in _MIXED_TOKEN_RE.findall(secret):
            if _HAS_DIGIT_RE.search(token) and _HAS_ALPHA_RE.search(token):
                _add_if_long(token)
        if include_delimiter_tokens:
            for token in _SCRUB_DELIM_RE.split(secret):
                if len(token) >= 8:
                    _add_if_long(token)

    return [needle for needle in needles if len(needle) >= _MIN_SECRET_LEN]


_AhoCorasick = tuple[list[dict[str, int]], list[int], list[int]]


def _build_ac(needles: Iterable[str]) -> _AhoCorasick | None:
    """Build an iterative Aho-Corasick automaton (zero recursion, O(sum|p|) build)."""
    children: list[dict[str, int]] = [{}]
    max_len: list[int] = [0]
    has_needle = False
    for needle in needles:
        if not needle:
            continue
        has_needle = True
        state = 0
        for ch in needle:
            nxt = children[state].get(ch)
            if nxt is None:
                nxt = len(children)
                children[state][ch] = nxt
                children.append({})
                max_len.append(0)
            state = nxt
        max_len[state] = max(max_len[state], len(needle))
    if not has_needle:
        return None

    fail = [0] * len(children)
    queue: deque[int] = deque(children[0].values())
    while queue:
        state = queue.popleft()
        state_fail = fail[state]
        for ch, child in children[state].items():
            f = state_fail
            while f and ch not in children[f]:
                f = fail[f]
            target = children[f].get(ch, 0)
            fail[child] = target
            max_len[child] = max(max_len[child], max_len[target])
            queue.append(child)
    return children, fail, max_len


def _ac_spans(norm_text: str, ac: _AhoCorasick) -> list[tuple[int, int]]:
    """Return ``(start, end)`` spans for the longest needle ending at each match position."""
    children, fail, max_len = ac
    spans: list[tuple[int, int]] = []
    state = 0
    root = children[0]
    for idx, ch in enumerate(norm_text):
        if state:
            nxt = children[state].get(ch)
            while nxt is None:
                state = fail[state]
                if not state:
                    nxt = root.get(ch, 0)
                    break
                nxt = children[state].get(ch)
            state = nxt
        else:
            state = root.get(ch, 0)
        ml = max_len[state]
        if ml:
            spans.append((idx + 1 - ml, idx + 1))
    return spans


def _replace_spans(text: str, spans: list[tuple[int, int]]) -> str:
    """Merge strictly overlapping spans and replace each merged span once with ``[credential]``."""
    if not spans:
        return text
    spans.sort(key=lambda pair: (pair[0], -pair[1]))
    parts: list[str] = []
    cursor = 0
    cur_start, cur_end = spans[0]
    for start, end in spans[1:]:
        if start < cur_end:
            cur_end = max(cur_end, end)
        else:
            parts.append(text[cursor:cur_start])
            parts.append("[credential]")
            cursor = cur_end
            cur_start, cur_end = start, end
    parts.append(text[cursor:cur_start])
    parts.append("[credential]")
    parts.append(text[cur_end:])
    return "".join(parts)


def _scrub_with_ac(text: str, ac: _AhoCorasick | None) -> str:
    """Run AC secret matching and case-sensitive token-prefix patterns in one replacement pass."""
    spans = _ac_spans(_lower_pct(text), ac) if ac is not None else []
    for pattern in TOKEN_PREFIX_PATTERNS:
        for match in pattern.finditer(text):
            spans.append((match.start(), match.end()))
    return _replace_spans(text, spans)


def scrub_text(text: Any, secrets: Iterable[str] = ()) -> str:
    """Scrub secret values (len >= 4), lines, encoded variants, and known token prefixes."""
    secret_tuple = tuple(s for s in secrets if type(s) is str and len(s.strip()) >= _MIN_SECRET_LEN)
    ac = _build_ac(_expand_secret_needles(secret_tuple, include_delimiter_tokens=True))
    return _scrub_with_ac(str(text), ac)


def scrub_value(value: Any, secrets: Iterable[str] = ()) -> Any:
    """Recursively scrub credentials from dict keys, values, lists, tuples, bytes, and exceptions."""
    secret_tuple = tuple(s for s in secrets if type(s) is str and len(s.strip()) >= _MIN_SECRET_LEN)
    ac = _build_ac(_expand_secret_needles(secret_tuple, include_delimiter_tokens=False))
    text_ac: _AhoCorasick | None = None

    def _clean(item: Any) -> Any:
        nonlocal text_ac
        if isinstance(item, BaseException):
            if text_ac is None and secret_tuple:
                text_ac = _build_ac(_expand_secret_needles(secret_tuple, include_delimiter_tokens=True))
            return f"{type(item).__name__}: {_scrub_with_ac(str(item), text_ac)}"
        if isinstance(item, (bytes, bytearray, memoryview)):
            raw_bytes = item.tobytes() if isinstance(item, memoryview) else bytes(item)
            return _clean(raw_bytes.decode("utf-8", errors="replace"))
        if isinstance(item, str):
            return _scrub_with_ac(item, ac)
        if isinstance(item, dict):
            cleaned_dict: dict[str, Any] = {}
            for k, v in item.items():
                raw_key: Any = k if isinstance(k, (str, bytes, bytearray, memoryview)) else str(k)
                base_key = str(_clean(raw_key))
                clean_key = base_key
                suffix = 2
                while clean_key in cleaned_dict:
                    clean_key = f"[credential#{suffix}]" if base_key == "[credential]" else f"{base_key}#{suffix}"
                    suffix += 1
                cleaned_dict[clean_key] = _clean(v)
            return cleaned_dict
        if isinstance(item, (list, tuple)):
            return [_clean(elem) for elem in item]
        if isinstance(item, (set, frozenset)):
            return [_clean(elem) for elem in sorted(item, key=str)]
        if item is None or isinstance(item, (bool, int)):
            return item
        if isinstance(item, float):
            return item if math.isfinite(item) else "[non-finite-float]"
        return _clean(str(item))

    return _clean(value)


class OutboundCanaryError(RuntimeError):
    """Raised when an outbound Zero-Leakage Canary Tripwire blocks emission."""


_OUTBOUND_CANARY_HOOK: Callable[[Any], None] | None = None
_EPISTEMIC_CANARY_CONFIG: tuple[Callable[[], Iterable[str]] | tuple[str, ...], str, bool] | None = None


def set_outbound_canary_hook(hook: Callable[[Any], None] | None) -> None:
    """Register an optional blocking outbound canary tripwire (2A-Sealed-Tripwire slot)."""
    global _OUTBOUND_CANARY_HOOK, _EPISTEMIC_CANARY_CONFIG
    _OUTBOUND_CANARY_HOOK = hook
    _EPISTEMIC_CANARY_CONFIG = (
        getattr(hook, "_epistemic_canary_config", None) if hook is not None else None
    )


def get_outbound_canary_hook() -> Callable[[Any], None] | None:
    """Return the currently registered outbound canary hook, if any."""
    return _OUTBOUND_CANARY_HOOK


def _run_epistemic_canary(
    target: Any,
    secrets_source: Callable[[], Iterable[str]] | tuple[str, ...],
    *,
    context: str,
    include_delimiter_tokens: bool,
) -> None:
    from greg.cognition.epistemic_tom import CanaryLeakError, assert_no_private_leak

    secrets_iter = secrets_source() if callable(secrets_source) else secrets_source
    try:
        assert_no_private_leak(
            target,
            secrets_iter,
            context=context,
            include_delimiter_tokens=include_delimiter_tokens,
        )
    except CanaryLeakError as exc:
        raise OutboundCanaryError(str(exc)) from None


def make_epistemic_canary_hook(
    secrets_provider: Callable[[], Iterable[str]] | Iterable[str],
    *,
    context: str = "tool_adapter",
    include_delimiter_tokens: bool = False,
) -> Callable[[Any], None]:
    """Build a blocking Aho-Corasick outbound canary hook raising ``OutboundCanaryError``."""
    source: Callable[[], Iterable[str]] | tuple[str, ...] = (
        secrets_provider if callable(secrets_provider) else tuple(secrets_provider)
    )

    def _hook(payload: Any) -> None:
        _run_epistemic_canary(
            payload,
            source,
            context=context,
            include_delimiter_tokens=include_delimiter_tokens,
        )

    _hook._epistemic_canary_config = (source, context, include_delimiter_tokens)  # type: ignore[attr-defined]
    return _hook


def install_epistemic_canary_hook(
    secrets_provider: Callable[[], Iterable[str]] | Iterable[str],
    *,
    context: str = "tool_adapter",
    include_delimiter_tokens: bool = False,
) -> Callable[[Any], None]:
    """Wire ``epistemic_tom.assert_no_private_leak`` into ``set_outbound_canary_hook()``."""
    source: Callable[[], Iterable[str]] | tuple[str, ...] = (
        secrets_provider if callable(secrets_provider) else tuple(secrets_provider)
    )
    hook = make_epistemic_canary_hook(
        source,
        context=context,
        include_delimiter_tokens=include_delimiter_tokens,
    )
    set_outbound_canary_hook(hook)
    return hook


def build_envelope(
    *,
    ok: bool,
    dry_run: bool,
    payload: Any,
    tool_id: str,
    action: str,
    error: str | None = None,
    error_code: str | None = None,
    failure_class: str | None = None,
    confinement: dict[str, Any] | None = None,
    secrets: Iterable[str] = (),
    license_boundary: str | None = None,
    max_result_bytes: int = MAX_RESULT_BYTES,
) -> dict[str, Any]:
    """Build a canonical scrubbed result envelope bounded by ``max_result_bytes``."""
    all_secrets = tuple(secrets)
    scrubbed_payload = scrub_value(payload, all_secrets)
    encoded_payload = canonical_json(scrubbed_payload).encode("utf-8")
    final_ok = bool(ok)
    scrubbed_action = _truncate_utf8(scrub_text(action, all_secrets), _MAX_ACTION_BYTES)
    final_error = (
        _truncate_utf8(scrub_text(error, all_secrets), max_result_bytes)
        if error is not None
        else None
    )
    final_error_code = error_code
    final_failure_class = failure_class

    if len(encoded_payload) > max_result_bytes:
        final_ok = False
        final_error_code = "RESULT_TOO_LARGE"
        final_failure_class = "policy"
        final_error = f"result exceeds {max_result_bytes} byte ceiling"
        scrubbed_payload = {
            "actual_bytes": len(encoded_payload),
            "max_result_bytes": max_result_bytes,
        }
        encoded_payload = canonical_json(scrubbed_payload).encode("utf-8")

    envelope: dict[str, Any] = {
        "ok": final_ok,
        "dry_run": dry_run,
        "trust": TRUST_LABEL,
        "result_sha256": "sha256:" + hashlib.sha256(encoded_payload).hexdigest(),
        "payload": scrubbed_payload,
        "tool_id": tool_id,
        "action": scrubbed_action,
    }
    if license_boundary is not None:
        envelope["license_boundary"] = license_boundary
    if final_error is not None:
        envelope["error"] = final_error
    if final_error_code is not None:
        envelope["error_code"] = final_error_code
    if final_failure_class is not None:
        envelope["failure_class"] = final_failure_class
    if confinement is not None:
        scrubbed_confinement = scrub_value(confinement, all_secrets)
        encoded_confinement = canonical_json(scrubbed_confinement).encode("utf-8")
        if len(encoded_confinement) > max_result_bytes:
            scrubbed_confinement = {
                "actual_bytes": len(encoded_confinement),
                "max_result_bytes": max_result_bytes,
                "truncated": True,
            }
        envelope["confinement"] = scrubbed_confinement

    # Keep total serialized envelope bounded against max_result_bytes when error/confinement/metadata inflate it.
    if len(canonical_json(envelope).encode("utf-8")) > max_result_bytes and "confinement" in envelope:
        orig_conf_bytes = len(canonical_json(envelope["confinement"]).encode("utf-8"))
        if orig_conf_bytes > 128:
            envelope["confinement"] = {
                "actual_bytes": orig_conf_bytes,
                "max_result_bytes": max_result_bytes,
                "truncated": True,
            }
    def _shrink_error_to_fit() -> None:
        if "error" not in envelope:
            return
        for _ in range(4):
            total_bytes = len(canonical_json(envelope).encode("utf-8"))
            if total_bytes <= max_result_bytes:
                break
            err_bytes = len(envelope["error"].encode("utf-8"))
            overflow = total_bytes - max_result_bytes
            if err_bytes <= len(_TRUNCATED_SUFFIX):
                break
            envelope["error"] = _truncate_utf8(
                envelope["error"],
                max(len(_TRUNCATED_SUFFIX), err_bytes - overflow - 16),
            )

    _shrink_error_to_fit()
    if len(canonical_json(envelope).encode("utf-8")) > max_result_bytes:
        replacement_payload = {
            "actual_bytes": len(encoded_payload),
            "max_result_bytes": max_result_bytes,
        }
        replacement_bytes = canonical_json(replacement_payload).encode("utf-8")
        envelope["ok"] = False
        envelope["payload"] = replacement_payload
        envelope["result_sha256"] = "sha256:" + hashlib.sha256(replacement_bytes).hexdigest()
        envelope["error_code"] = "RESULT_TOO_LARGE"
        envelope["failure_class"] = "policy"
        envelope["error"] = f"result envelope exceeds {max_result_bytes} byte ceiling"
        _shrink_error_to_fit()
    if _EPISTEMIC_CANARY_CONFIG is not None:
        # Block registered private_state secrets before scrub_value() can silently redact them
        # (via caller-supplied secrets= or TOKEN_PREFIX_PATTERNS).
        ep_source, ep_context, ep_delims = _EPISTEMIC_CANARY_CONFIG
        _run_epistemic_canary(
            {
                "payload": payload,
                "action": action,
                "error": error,
                "error_code": error_code,
                "tool_id": tool_id,
                "license_boundary": license_boundary,
                "failure_class": failure_class,
                "confinement": confinement,
            },
            ep_source,
            context=f"{ep_context}:pre_scrub",
            include_delimiter_tokens=ep_delims,
        )
    if _OUTBOUND_CANARY_HOOK is not None:
        _OUTBOUND_CANARY_HOOK(envelope)
    return envelope


class BaseToolAdapter:
    """Base helper providing manifest cloning and uniform scrubbed failure envelopes."""

    manifest_name: str
    _node_version_probe: Callable[[], str | None] | None = None
    _node_path: str | None = None

    def __init__(self) -> None:
        self._manifest = load_manifest(self.manifest_name)

    def _probe_node(self) -> str | None:
        if self._node_version_probe is not None:
            return self._node_version_probe()
        if self._node_path is not None:
            return probe_node_version(self._node_path)
        return probe_node_version(None)

    @property
    def tool_id(self) -> str:
        return str(self._manifest["tool_id"])

    @property
    def license_boundary(self) -> str:
        return str(self._manifest["license_boundary"])

    def manifest(self) -> dict[str, Any]:
        return copy.deepcopy(self._manifest)

    def _error_envelope(
        self,
        *,
        action: Any,
        dry_run: bool,
        error: str,
        error_code: str,
        failure_class: str = "policy",
        secrets: Iterable[str] = (),
        payload: dict[str, Any] | None = None,
        confinement: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        action_text = action if type(action) is str else _safe_repr(action)
        return build_envelope(
            ok=False,
            dry_run=dry_run,
            payload=payload if payload is not None else {},
            tool_id=self.tool_id,
            action=action_text,
            error=error,
            error_code=error_code,
            failure_class=failure_class,
            confinement=confinement,
            secrets=secrets,
            license_boundary=self.license_boundary,
        )

    def _ok_envelope(
        self,
        *,
        action: str,
        dry_run: bool,
        payload: Any,
        secrets: Iterable[str] = (),
        confinement: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return build_envelope(
            ok=True,
            dry_run=dry_run,
            payload=payload,
            tool_id=self.tool_id,
            action=action,
            confinement=confinement,
            secrets=secrets,
            license_boundary=self.license_boundary,
        )

    def _efference_predict(
        self,
        action: str,
        params: dict[str, Any] | None = None,
        *,
        consequence_class: str = "read_only",
        dry_run: bool = True,
        expected_keys: tuple[str, ...] | list[str] | None = None,
        expected_status: int | str | bool | None = None,
        expected_numeric: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        """Compute pre-action efference prediction ``o_hat`` for a tool invocation."""
        from greg.cognition.efference import predict_post_state

        return predict_post_state(
            self.tool_id,
            action,
            params,
            consequence_class=consequence_class,
            dry_run=dry_run,
            expected_keys=expected_keys,
            expected_status=expected_status,
            expected_numeric=expected_numeric,
        )

    def _efference_finalize_envelope(
        self,
        o_hat: dict[str, Any],
        envelope: dict[str, Any],
        *,
        secrets: Iterable[str] = (),
        force_guard: bool = False,
        max_result_bytes: int = MAX_RESULT_BYTES,
    ) -> dict[str, Any]:
        """Verify an adapter's post-action envelope against ``o_hat`` without altering valid payloads.

        On unreadable/missing/contradictory post-state, replaces an ``ok=True`` envelope with a
        latched ``EFFERENCE_UNREADABLE_LATCH`` error envelope (``retry_allowed=False``).
        """
        from greg.cognition.efference import EFFERENCE_UNREADABLE_LATCH, verify_post_state

        observed = envelope.get("payload") if envelope.get("ok") else None
        if not envelope.get("ok"):
            # Error envelopes already describe failure; record verification without masking the original error code.
            summary = {
                "prediction_id": o_hat.get("prediction_id"),
                "latched": envelope.get("error_code") == EFFERENCE_UNREADABLE_LATCH,
                "state": "ERROR_ENVELOPE",
                "residual_norm": None,
                "authority_created": False,
            }
        else:
            res = verify_post_state(o_hat, observed, force_guard=force_guard)
            if res["latched"]:
                latched_env = self._error_envelope(
                    action=str(o_hat.get("action") or ""),
                    dry_run=bool(envelope.get("dry_run", True)),
                    error=f"{EFFERENCE_UNREADABLE_LATCH}: {res['reason']}",
                    error_code=EFFERENCE_UNREADABLE_LATCH,
                    failure_class="policy",
                    payload={
                        "efference_latch": True,
                        "latch_code": EFFERENCE_UNREADABLE_LATCH,
                        "prediction_id": res["prediction_id"],
                        "retry_allowed": False,
                        "reason": res["reason"],
                        "authority_created": False,
                    },
                    secrets=secrets,
                    confinement=envelope.get("confinement"),
                )
                return latched_env
            summary = {
                "prediction_id": res["prediction_id"],
                "latched": False,
                "latch_code": None,
                "state": res["state"],
                "residual_norm": res["residual_norm"],
                "authority_created": False,
            }
        candidate = dict(envelope)
        candidate["efference"] = summary
        if len(canonical_json(candidate).encode("utf-8")) <= max_result_bytes:
            return candidate
        return envelope

