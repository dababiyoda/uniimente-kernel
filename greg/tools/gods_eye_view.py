"""Governed read-only loopback adapter for ``gods-eye-view`` (``MIT``).

Enforces strict loopback-only URL validation (``127.0.0.1``, ``localhost``,
``[::1]``), zero paid realtime / OpenAI opt-in (blocks ``realtime=True``,
``LLM_PROVIDER=openai``, ``OPENAI_API_KEY``), blocked mutating/credential/cost
routes, strict GET allowlist of verified public-data endpoints, redirect
refusal, and truthful Node runtime checking against
``>=24.14.0 <25 || >=26 <27`` (reports ``runtime_mismatch`` on Node ``v22.23.5``).

Live HTTP GET calls use an injectable ``http_get`` transport callable so
``tests/security/effect-call-allowlist.json`` remains untouched.

Runtime note: ``wasmtime 49.0.0`` runs core WebAssembly modules only; this
adapter enforces a declarative WIT-shaped JSON manifest at the Python boundary.
"""
from __future__ import annotations

import os
import posixpath
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlencode, urlsplit

from greg.tools.contracts import (
    FUEL_NOTE,
    SECRET_ENV_NAMES,
    BaseToolAdapter,
    GateApproval,
    OutboundCanaryError,
    ToolAdapterError,
    check_fuel_limit,
    collect_secrets,
    parse_node_version,
    refuse_if_stopped,
    reject_encoded_traversal,
    require_bool_strict,
    validate_action_and_params,
    validate_timeout,
)

DEFAULT_BASE_URL = "http://127.0.0.1:4173"
REQUIRED_NODE_RANGE = ">=24.14.0 <25 || >=26 <27"
ALLOWED_LLM_PROVIDERS = frozenset({"template", "ollama"})
_ALLOWED_ENV_LLM_PROVIDERS = frozenset({"", "template", "ollama"})
_PAID_API_KEY_ENV_NAMES = frozenset(
    {
        "openai_api_key",
        "anthropic_api_key",
        "gemini_api_key",
        "google_api_key",
    }
)
_BLOCKED_QUERY_PARAM_KEYS = frozenset(
    {
        "llm_provider",
        "provider",
        "model",
        "realtime",
        "api_key",
        "openai_api_key",
        "anthropic_api_key",
        "gemini_api_key",
        "google_api_key",
        "token",
        "access_token",
        "auth",
    }
)
_SECRET_KEY_MARKERS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "CREDENTIAL", "AUTH")
_SECRET_ENV_NAMES_UPPER = frozenset(name.upper() for name in SECRET_ENV_NAMES)
BLOCKED_PREFIXES = ("/api/setup", "/api/realtime", "/api/openai", "/api/google")

ALLOWED_ENDPOINTS = frozenset(
    {
        "/api/adsblol/mil",
        "/api/adsblol/trace",
        "/api/opensky",
        "/api/opensky-track",
        "/api/launches",
        "/api/firms",
        "/api/military-installations",
        "/api/regional-brief",
        "/api/geocode",
        "/api/weather-effects",
        "/api/terrain/heights",
        "/api/ais-live",
        "/api/route",
        "/api/cctv/sources",
        "/api/cctv/health",
        "/api/radio/stations",
        "/api/tomtom/status",
    }
)
# Routes whose last segment is a value, each with the pattern its upstream handler applies (server/providers/space/
# celestrak.js, aircraft/enrichment.js). The bare prefixes answer 400 or 404, so they are not offered. Neither are
# /api/overpass (POST only) nor /api/gbfs (its path is a full upstream URL, so allowing it would proxy the web).
ALLOWED_ENDPOINT_PATTERNS = (
    r"/api/celestrak/[A-Za-z0-9-]{1,64}",
    r"/api/adsbdb/type/[0-9A-Fa-f]{6}",
    r"/api/adsbdb/route/[A-Za-z0-9]{2,8}",
)

_IPV4_OR_LOCALHOST_RE = re.compile(r"^(127\.0\.0\.1|localhost)(?::([1-9][0-9]{0,4}))?$")
_IPV6_LOOPBACK_RE = re.compile(r"^\[::1\](?::([1-9][0-9]{0,4}))?$")


def is_node_compatible(raw_version: str | None) -> bool:
    """Return True iff Node version satisfies ``>=24.14.0 <25 || >=26 <27``."""
    parsed = parse_node_version(raw_version)
    if parsed is None:
        return False
    return ((24, 14, 0) <= parsed < (25, 0, 0)) or ((26, 0, 0) <= parsed < (27, 0, 0))


def validate_loopback_url(base_url: Any) -> str:
    """Strictly validate an HTTP(S) loopback origin with zero obfuscation or userinfo."""
    if type(base_url) is not str or not base_url:
        raise ToolAdapterError("base_url must be a non-empty string", error_code="LOOPBACK_REFUSED")
    if any(ord(ch) <= 32 or ord(ch) == 127 for ch in base_url):
        raise ToolAdapterError("base_url contains forbidden whitespace or control characters", error_code="LOOPBACK_REFUSED")
    if any(ch in base_url for ch in ("\\", "@", "?", "#", "%")):
        raise ToolAdapterError("base_url contains forbidden characters (userinfo/query/fragment/encoding)", error_code="LOOPBACK_REFUSED")

    try:
        parts = urlsplit(base_url)
    except ValueError as exc:
        raise ToolAdapterError(
            f"malformed base_url: {exc}",
            error_code="LOOPBACK_REFUSED",
        ) from exc
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise ToolAdapterError("base_url scheme must be http or https", error_code="LOOPBACK_REFUSED")
    if parts.username is not None or parts.password is not None:
        raise ToolAdapterError("base_url userinfo is forbidden", error_code="LOOPBACK_REFUSED")
    if parts.path not in ("", "/"):
        raise ToolAdapterError("base_url must specify an origin only (no path)", error_code="LOOPBACK_REFUSED")

    netloc_lower = parts.netloc.lower()
    if not netloc_lower:
        raise ToolAdapterError("base_url missing host", error_code="LOOPBACK_REFUSED")

    if netloc_lower.startswith("["):
        match = _IPV6_LOOPBACK_RE.fullmatch(netloc_lower)
        if not match:
            raise ToolAdapterError("IPv6 host must be exact loopback [::1]", error_code="LOOPBACK_REFUSED")
        host_repr = "[::1]"
        port_str = match.group(1)
    else:
        match = _IPV4_OR_LOCALHOST_RE.fullmatch(netloc_lower)
        if not match:
            raise ToolAdapterError(
                "host must be exact loopback 127.0.0.1, localhost, or [::1]",
                error_code="LOOPBACK_REFUSED",
            )
        host_repr = match.group(1)
        port_str = match.group(2)

    if port_str is not None:
        port = int(port_str)
        if not (1 <= port <= 65535):
            raise ToolAdapterError("port out of range 1..65535", error_code="LOOPBACK_REFUSED")
    else:
        port = 443 if scheme == "https" else 80

    return f"{scheme}://{host_repr}:{port}"


def validate_endpoint(endpoint: Any) -> str:
    """Validate an allowlisted public-data API path, defeating traversal and encoding tricks."""
    if type(endpoint) is not str or not endpoint.startswith("/"):
        raise ToolAdapterError("endpoint must be an absolute API path string", error_code="INVALID_ENDPOINT")
    if any(ch in endpoint for ch in ("?", "#", ";", "@")):
        raise ToolAdapterError("endpoint contains forbidden delimiter", error_code="INVALID_ENDPOINT")
    reject_encoded_traversal(endpoint, error_code="PATH_TRAVERSAL")

    # Decode iteratively to inspect canonical path against blocked prefixes (e.g. /api/%72ealtime/token).
    decoded = endpoint
    for _ in range(5):
        nxt = unquote(decoded)
        if nxt == decoded:
            break
        decoded = nxt
    lowered_decoded = decoded.lower()
    if "\\" in decoded or "\x00" in decoded or ".." in decoded.split("/"):
        raise ToolAdapterError("decoded endpoint contains forbidden traversal", error_code="PATH_TRAVERSAL")
    normalized = posixpath.normpath(decoded)
    if normalized != endpoint:
        raise ToolAdapterError("endpoint must be canonical with no dot or duplicate segments", error_code="PATH_TRAVERSAL")
    for prefix in BLOCKED_PREFIXES:
        if lowered_decoded == prefix or lowered_decoded.startswith(prefix + "/"):
            raise ToolAdapterError(
                f"endpoint {prefix} is blocked (mutating/credential/cost-bearing)",
                error_code="BLOCKED_ENDPOINT",
            )
    if endpoint not in ALLOWED_ENDPOINTS and not any(
        re.fullmatch(pattern, endpoint, re.ASCII) for pattern in ALLOWED_ENDPOINT_PATTERNS
    ):
        raise ToolAdapterError(
            f"endpoint {endpoint!r} is not in the read-only public-data allowlist",
            error_code="ENDPOINT_NOT_ALLOWED",
        )
    return endpoint


def _is_secret_env_name(name: str) -> bool:
    upper = name.strip().upper()
    if upper in _SECRET_ENV_NAMES_UPPER:
        return True
    return any(marker in upper for marker in _SECRET_KEY_MARKERS)


def _check_no_paid_opt_in(params: dict[str, Any], env: dict[str, str] | None) -> str:
    """Reject realtime opt-in, non-allowlisted LLM providers, and paid API keys everywhere."""
    if "realtime" in params:
        rt = params["realtime"]
        if type(rt) is not bool or rt is not False:
            raise ToolAdapterError(
                "paid realtime opt-in is strictly forbidden (realtime must be False)",
                error_code="PAID_REALTIME_REFUSED",
            )

    provider_raw = params.get("llm_provider", "template")
    if type(provider_raw) is not str:
        raise ToolAdapterError("llm_provider must be a string", error_code="PAID_PROVIDER_REFUSED")
    provider = provider_raw.strip().casefold()
    if provider not in ALLOWED_LLM_PROVIDERS:
        raise ToolAdapterError(
            f"llm_provider {provider!r} is refused; only loopback 'template' or 'ollama' allowed",
            error_code="PAID_PROVIDER_REFUSED",
        )

    # Check BOTH self._env AND os.environ independently and case-insensitively so
    # adapter env cannot mask a paid provider or key in os.environ.
    for source_label, mapping in (("adapter env", env or {}), ("environment variable", os.environ)):
        for raw_key, raw_val in mapping.items():
            if type(raw_key) is not str:
                continue
            low_k = raw_key.strip().casefold()
            if low_k == "llm_provider":
                if type(raw_val) is not str:
                    raise ToolAdapterError(
                        f"LLM_PROVIDER in {source_label} must be a string",
                        error_code="PAID_PROVIDER_REFUSED",
                    )
                norm_val = raw_val.strip().casefold()
                if norm_val not in _ALLOWED_ENV_LLM_PROVIDERS:
                    raise ToolAdapterError(
                        f"LLM_PROVIDER={norm_val!r} in {source_label} is refused; "
                        "only '', 'template', or 'ollama' allowed",
                        error_code="PAID_PROVIDER_REFUSED",
                    )
            elif low_k in _PAID_API_KEY_ENV_NAMES and raw_val:
                raise ToolAdapterError(
                    f"{raw_key} in {source_label} is refused in read-only gods-eye-view adapter",
                    error_code="PAID_KEY_REFUSED",
                )

    for key in params:
        if type(key) is str and key.strip().casefold() in _PAID_API_KEY_ENV_NAMES:
            raise ToolAdapterError(
                f"{key} is refused in read-only adapter",
                error_code="PAID_KEY_REFUSED",
            )
    query_params = params.get("query_params")
    if isinstance(query_params, dict):
        for key in query_params:
            if type(key) is not str:
                raise ToolAdapterError(
                    "query_params keys must be strings",
                    error_code="INVALID_PARAMS",
                )
            low_k = key.strip().casefold()
            if low_k in _BLOCKED_QUERY_PARAM_KEYS:
                if low_k == "realtime":
                    raise ToolAdapterError(
                        "realtime query parameter is refused",
                        error_code="PAID_REALTIME_REFUSED",
                    )
                if low_k in ("llm_provider", "provider", "model"):
                    raise ToolAdapterError(
                        f"{key} query parameter is refused in read-only adapter",
                        error_code="PAID_PROVIDER_REFUSED",
                    )
                raise ToolAdapterError(
                    f"{key} query parameter is refused in read-only adapter",
                    error_code="PAID_KEY_REFUSED",
                )
    return provider


def _normalize_http_response(raw: Any) -> tuple[int, dict[str, str], Any]:
    if isinstance(raw, dict):
        status = int(raw.get("status", 200))
        headers_raw = raw.get("headers") or {}
        body = raw.get("body")
    elif isinstance(raw, tuple) and len(raw) == 3:
        status = int(raw[0])
        headers_raw = raw[1] or {}
        body = raw[2]
    else:
        raise ToolAdapterError(
            "http_get returned unsupported response shape",
            error_code="INVALID_TRANSPORT_RESPONSE",
            failure_class="transient",
        )
    headers = {str(k).lower(): str(v) for k, v in dict(headers_raw).items()}
    return (status, headers, body)


class GodsEyeViewAdapter(BaseToolAdapter):
    """Strictly read-only loopback adapter for ``gods-eye-view-EGGREGORE-TOOL``."""

    manifest_name = "gods_eye_view"

    def __init__(
        self,
        *,
        base_url: str = DEFAULT_BASE_URL,
        http_get: Callable[..., Any] | None = None,
        node_version_probe: Callable[[], str | None] | None = None,
        node_path: str | Path | None = None,
        env: dict[str, str] | None = None,
    ) -> None:
        super().__init__()
        self._raw_base_url = base_url
        self._http_get = http_get
        self._node_version_probe = node_version_probe
        self._node_path = str(node_path) if node_path is not None else None
        self._env = dict(env) if env is not None else None

    def healthcheck(self) -> dict[str, Any]:
        node_ver = self._probe_node()
        node_ok = is_node_compatible(node_ver)
        try:
            normalized_url = validate_loopback_url(self._raw_base_url)
            loopback_ok = True
            loopback_err = None
        except ToolAdapterError as exc:
            normalized_url = None
            loopback_ok = False
            loopback_err = str(exc)

        ok = bool(node_ok and loopback_ok)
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
        elif not loopback_ok:
            status = "loopback_refused"
            error_msg = loopback_err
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
            "loopback_valid": loopback_ok,
            "loopback_error": loopback_err,
            "base_url": normalized_url,
            "transport_configured": self._http_get is not None,
            "allowed_endpoints_count": len(ALLOWED_ENDPOINTS),
            "allowed_endpoint_patterns": list(ALLOWED_ENDPOINT_PATTERNS),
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
        del gate  # Strictly read-only adapter; no write/external actions exist.
        extra_env_secrets = [
            val
            for key, val in (self._env or {}).items()
            if type(key) is str and _is_secret_env_name(key) and type(val) is str
        ]
        secrets = collect_secrets(context, extra_secrets=extra_env_secrets)
        safe_dry_run = dry_run if type(dry_run) is bool else True
        try:
            run_dry = require_bool_strict(dry_run, "dry_run")
            safe_dry_run = run_dry
            normalized_base = validate_loopback_url(self._raw_base_url)
            actual_params = {} if params is None else params
            if type(actual_params) is not dict:
                raise ToolAdapterError("params must be a dict", error_code="INVALID_PARAMS")

            if action == "health_status":
                validate_action_and_params(self._manifest, action, actual_params)
                max_timeout = float(self._manifest["timeout_s"])
                if "timeout_s" in actual_params:
                    validate_timeout(actual_params["timeout_s"], max_timeout)
                max_fuel = int(self._manifest["fuel_limit"])
                if "fuel_limit" in actual_params:
                    check_fuel_limit(actual_params["fuel_limit"], max_fuel)
                o_hat = self._efference_predict(
                    action,
                    actual_params,
                    consequence_class="read_only",
                    dry_run=run_dry,
                )
                return self._efference_finalize_envelope(
                    o_hat,
                    self._ok_envelope(
                        action=action,
                        dry_run=run_dry,
                        payload=self.healthcheck(),
                        secrets=secrets,
                        confinement={"network": "loopback-only", "base_url": normalized_base},
                    ),
                    secrets=secrets,
                )

            if action == "get_public_feed":
                # Check security invariants first so blocked routes and paid opt-ins return crisp error codes.
                provider = _check_no_paid_opt_in(actual_params, self._env)
                endpoint = validate_endpoint(actual_params.get("endpoint"))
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
                query_params = actual_params.get("query_params") or {}
                query_string = urlencode(sorted(query_params.items()))
                target_url = f"{normalized_base}{endpoint}" + (f"?{query_string}" if query_string else "")
                confinement_info = {
                    "network": "loopback-only",
                    "method": "GET",
                    "base_url": normalized_base,
                    "redirects": "refused",
                    "llm_provider": provider,
                }

                o_hat = self._efference_predict(
                    action,
                    actual_params,
                    consequence_class="read_only",
                    dry_run=run_dry,
                    expected_keys=("status", "endpoint", "body") if not run_dry else None,
                )

                if run_dry:
                    return self._efference_finalize_envelope(
                        o_hat,
                        self._ok_envelope(
                            action=action,
                            dry_run=True,
                            payload={
                                "mode": "dry_run_stub",
                                "method": "GET",
                                "url": target_url,
                                "endpoint": endpoint,
                                "llm_provider": provider,
                                "realtime": False,
                                "timeout_s": effective_timeout,
                                "fuel_limit": effective_fuel,
                                "fuel": FUEL_NOTE,
                            },
                            secrets=secrets,
                            confinement=confinement_info,
                        ),
                        secrets=secrets,
                    )

                health = self.healthcheck()
                if not health["node_compatible"]:
                    return self._error_envelope(
                        action=action,
                        dry_run=False,
                        error=f"host Node {health['host_node']} does not satisfy required {REQUIRED_NODE_RANGE}",
                        error_code="RUNTIME_MISMATCH",
                        failure_class="transient",
                        payload={"host_node": health["host_node"], "required_node": REQUIRED_NODE_RANGE},
                        secrets=secrets,
                        confinement=confinement_info,
                    )

                if self._http_get is None:
                    return self._error_envelope(
                        action=action,
                        dry_run=False,
                        error="no loopback http_get transport configured",
                        error_code="TRANSPORT_NOT_CONFIGURED",
                        failure_class="transient",
                        secrets=secrets,
                        confinement=confinement_info,
                    )

                refuse_if_stopped(context)
                raw_resp = self._http_get(
                    target_url,
                    headers={"Accept": "application/json"},
                    timeout_s=effective_timeout,
                )
                status, headers, body = _normalize_http_response(raw_resp)
                if 300 <= status < 400 or "location" in headers:
                    return self._error_envelope(
                        action=action,
                        dry_run=False,
                        error=f"HTTP redirect refused (status {status})",
                        error_code="REDIRECT_REFUSED",
                        failure_class="policy",
                        secrets=secrets,
                        confinement=confinement_info,
                    )
                if status >= 400 or status < 200:
                    return self._error_envelope(
                        action=action,
                        dry_run=False,
                        error=f"loopback endpoint returned HTTP {status}",
                        error_code="HTTP_ERROR",
                        failure_class="transient",
                        payload={"status": status, "body": body},
                        secrets=secrets,
                        confinement=confinement_info,
                    )
                return self._efference_finalize_envelope(
                    o_hat,
                    self._ok_envelope(
                        action=action,
                        dry_run=False,
                        payload={"status": status, "endpoint": endpoint, "body": body},
                        secrets=secrets,
                        confinement=confinement_info,
                    ),
                    secrets=secrets,
                    force_guard=True,
                )

            raise ToolAdapterError(f"unknown or disallowed action: {action!r}", error_code="UNKNOWN_ACTION")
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
        except Exception as exc:  # noqa: BLE001 — adapter boundary returns scrubbed error envelope
            return self._error_envelope(
                action=action,
                dry_run=safe_dry_run,
                error=f"{type(exc).__name__}: {exc}",
                error_code="ADAPTER_ERROR",
                failure_class="transient",
                secrets=secrets,
            )
