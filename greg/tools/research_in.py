"""Loopback-only governed client adapter for ``RESEARCH-IN`` API contract v1.

Binds strictly to ``dababiyoda/RESEARCH-IN`` PR ``#26@f9d92eba``:
- ``GET /health``
- ``GET /search?q=<term>&limit=<1..100>``
- ``GET /items/<24-hex|64-hex>``
- optional dry-run-safe ``POST /ingest`` (SSRF-guarded, zero outbound fetches)

Security invariants:
- Defaults to loopback ``http://127.0.0.1:8080``; refuses non-loopback bases,
  redirects, credentials/control chars, and SSRF targets on ``ingest``.
- Uses injectable ``http_request`` transport (no direct socket/urllib imports)
  so ``tests/security/effect-call-allowlist.json`` stays clean.
- Enforces ``LIVE=false`` and wraps every response under
  ``trust: "untrusted-external-data"``.
- Kept intentionally outside ``greg.tools.registry.ADAPTER_FACTORIES`` so the
  4-adapter WO-0011 registry/snapshot contracts remain undisturbed.
"""
from __future__ import annotations

from collections.abc import Callable
import ipaddress
import re
from typing import Any
from urllib.parse import urlencode, urlsplit

from greg.tools.contracts import (
    BaseToolAdapter,
    GateApproval,
    OutboundCanaryError,
    ToolAdapterError,
    check_fuel_limit,
    collect_secrets,
    refuse_if_stopped,
    require_bool_strict,
    validate_action_and_params,
    validate_timeout,
)
from greg.tools.gods_eye_view import _normalize_http_response, validate_loopback_url

DEFAULT_BASE_URL = "http://127.0.0.1:8080"
_ITEM_ID_RE = re.compile(r"^(?:[0-9a-f]{24}|[0-9a-f]{64})$")
_ALLOWED_INGEST_KEYS = frozenset({"url", "title", "summary", "content", "source", "tags"})


def validate_ingest_url(raw_url: Any) -> str:
    """Reject non-http(s), userinfo, whitespace/control chars, and SSRF hosts."""
    if type(raw_url) is not str or not raw_url or len(raw_url) > 2048:
        raise ToolAdapterError("url must be a non-empty string (<= 2048 chars)", error_code="INVALID_URL")
    if any(ord(ch) <= 32 or ord(ch) == 127 for ch in raw_url):
        raise ToolAdapterError("url contains whitespace or control characters", error_code="INVALID_URL")
    parsed = urlsplit(raw_url)
    if parsed.scheme not in ("http", "https"):
        raise ToolAdapterError(f"disallowed URL scheme: {parsed.scheme!r}", error_code="INVALID_URL_SCHEME")
    if parsed.username or parsed.password or "@" in parsed.netloc:
        raise ToolAdapterError("credentials in URL are refused", error_code="INVALID_URL")
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise ToolAdapterError("url is missing hostname", error_code="INVALID_URL")
    if host in ("localhost", "ip6-localhost") or host.endswith(".localhost") or host.endswith(".local"):
        raise ToolAdapterError(f"host {host!r} is blocked by SSRF guard", error_code="SSRF_BLOCKED")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return raw_url
    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    ):
        raise ToolAdapterError(f"IP address {host!r} is blocked by SSRF guard", error_code="SSRF_BLOCKED")
    return raw_url


class ResearchInAdapter(BaseToolAdapter):
    """Governed loopback adapter for ``RESEARCH-IN`` read-only API v1."""

    manifest_name = "research_in"
    tool_id = "research_in"

    def __init__(
        self,
        *,
        base_url: str = DEFAULT_BASE_URL,
        http_request: Callable[..., Any] | None = None,
    ) -> None:
        super().__init__()
        self._raw_base_url = base_url
        self._http_request = http_request

    def healthcheck(self) -> dict[str, Any]:
        try:
            normalized_url = validate_loopback_url(self._raw_base_url)
            loopback_ok = True
            loopback_err = None
        except ToolAdapterError as exc:
            normalized_url = None
            loopback_ok = False
            loopback_err = str(exc)
        status = "ready_dry_run" if loopback_ok else "loopback_refused"
        result: dict[str, Any] = {
            "ok": loopback_ok,
            "status": status,
            "tool_id": self.tool_id,
            "version": self._manifest["version"],
            "license_boundary": self.license_boundary,
            "loopback_valid": loopback_ok,
            "loopback_error": loopback_err,
            "base_url": normalized_url,
            "transport_configured": self._http_request is not None,
            "live": False,
            "runtime_note": self._manifest["runtime_note"],
        }
        if loopback_err is not None:
            result["error"] = loopback_err
        return result

    def _dispatch_http(
        self,
        *,
        method: str,
        target_url: str,
        timeout_s: float,
        json_body: dict[str, Any] | None = None,
    ) -> tuple[int, dict[str, str], Any]:
        assert self._http_request is not None
        raw = self._http_request(
            method,
            target_url,
            headers={"Accept": "application/json", **({"Content-Type": "application/json"} if json_body is not None else {})},
            json_body=json_body,
            timeout_s=timeout_s,
        )
        return _normalize_http_response(raw)

    def invoke(
        self,
        action: str,
        params: dict[str, Any] | None = None,
        *,
        dry_run: bool = True,
        context: Any = None,
        gate: GateApproval | None = None,
    ) -> dict[str, Any]:
        del gate
        secrets = collect_secrets(context)
        safe_dry_run = dry_run if type(dry_run) is bool else True
        try:
            run_dry = require_bool_strict(dry_run, "dry_run")
            safe_dry_run = run_dry
            normalized_base = validate_loopback_url(self._raw_base_url)
            actual = {} if params is None else params
            if type(actual) is not dict:
                raise ToolAdapterError("params must be a dict", error_code="INVALID_PARAMS")
            validate_action_and_params(self._manifest, action, actual)

            max_timeout = float(self._manifest["timeout_s"])
            effective_timeout = validate_timeout(actual["timeout_s"], max_timeout) if "timeout_s" in actual else max_timeout
            max_fuel = int(self._manifest["fuel_limit"])
            if "fuel_limit" in actual:
                check_fuel_limit(actual["fuel_limit"], max_fuel)

            if action == "health":
                method = "GET"
                target_url = f"{normalized_base}/health"
                json_body = None
            elif action == "search":
                method = "GET"
                q = actual["q"].strip()
                if not q:
                    raise ToolAdapterError("q must be non-empty", error_code="INVALID_QUERY")
                qs = urlencode({"q": q, "limit": int(actual.get("limit", 10))})
                target_url = f"{normalized_base}/search?{qs}"
                json_body = None
            elif action == "get_item":
                method = "GET"
                item_id = actual["item_id"]
                if not _ITEM_ID_RE.fullmatch(item_id):
                    raise ToolAdapterError("item_id must be 24-hex or 64-hex", error_code="INVALID_ITEM_ID")
                target_url = f"{normalized_base}/items/{item_id}"
                json_body = None
            elif action == "ingest":
                method = "POST"
                safe_url = validate_ingest_url(actual["url"])
                json_body = {k: actual[k] for k in _ALLOWED_INGEST_KEYS if k in actual}
                json_body["url"] = safe_url
                target_url = f"{normalized_base}/ingest"
            else:
                raise ToolAdapterError(f"unknown action: {action!r}", error_code="UNKNOWN_ACTION")

            confinement = {
                "network": "loopback-only",
                "method": method,
                "base_url": normalized_base,
                "redirects": "refused",
                "live": False,
            }
            o_hat = self._efference_predict(
                action,
                actual,
                consequence_class="read_only",
                dry_run=run_dry,
                expected_keys=("status", "body", "live") if not run_dry else None,
            )
            if run_dry:
                return self._efference_finalize_envelope(
                    o_hat,
                    self._ok_envelope(
                        action=action,
                        dry_run=True,
                        payload={
                            "mode": "dry_run_stub",
                            "method": method,
                            "url": target_url,
                            "body": json_body,
                            "timeout_s": effective_timeout,
                            "live": False,
                        },
                        secrets=secrets,
                        confinement=confinement,
                    ),
                    secrets=secrets,
                )

            if self._http_request is None:
                return self._error_envelope(
                    action=action,
                    dry_run=False,
                    error="no loopback http_request transport configured",
                    error_code="TRANSPORT_NOT_CONFIGURED",
                    failure_class="transient",
                    secrets=secrets,
                    confinement=confinement,
                )
            refuse_if_stopped(context)
            status, headers, resp_body = self._dispatch_http(
                method=method,
                target_url=target_url,
                timeout_s=effective_timeout,
                json_body=json_body,
            )
            if 300 <= status < 400 or "location" in headers:
                return self._error_envelope(
                    action=action,
                    dry_run=False,
                    error=f"HTTP redirect refused (status {status})",
                    error_code="REDIRECT_REFUSED",
                    failure_class="policy",
                    secrets=secrets,
                    confinement=confinement,
                )
            if not 200 <= status < 300:
                return self._error_envelope(
                    action=action,
                    dry_run=False,
                    error=f"RESEARCH-IN returned HTTP {status}",
                    error_code="HTTP_ERROR",
                    failure_class="transient",
                    payload={"status": status, "body": resp_body},
                    secrets=secrets,
                    confinement=confinement,
                )
            return self._efference_finalize_envelope(
                o_hat,
                self._ok_envelope(
                    action=action,
                    dry_run=False,
                    payload={"status": status, "body": resp_body, "live": False},
                    secrets=secrets,
                    confinement=confinement,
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
        except Exception as exc:  # noqa: BLE001
            return self._error_envelope(
                action=action,
                dry_run=safe_dry_run,
                error=f"{type(exc).__name__}: {exc}",
                error_code="ADAPTER_ERROR",
                failure_class="transient",
                secrets=secrets,
            )
