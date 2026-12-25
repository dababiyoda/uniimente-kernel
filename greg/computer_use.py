"""Governed Computer Use Fabric for UNIIMENTE / GREG (WO-0012 Phase 4).

Enforces the Founder's structured-first dispatch hierarchy on dedicated GREG
accounts (NEVER overwrites ``greg/computer.py``, which owns Playwright's
``browser.session`` capability):

    TYPED_ORGAN_API_MCP  ->  CLI  ->  PLAYWRIGHT_BROWSER  ->  NATIVE_OS  ->  VISUAL_COMPUTER_USE

Invariants:
- Always prefers the highest structured tier available; refuses downgrading to
  visual/native automation when an API/MCP, CLI, or browser adapter exists.
- Enforces dedicated-account scope: refuses personal accounts, CAPTCHAs,
  unauthorized hosts, wildcard host grants, and missing/expired leases.
- Strictly ``LIVE=false`` dry-run by default: emits deterministic DOM and
  screenshot receipt stubs without performing external side effects.
- Pure policy/routing module with injectable transports (zero ambient network,
  subprocess, or Playwright imports).
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import re
from typing import Any

from greg.journal import sha256_json

TRUST_LABEL = "untrusted-external-data"
_HOST_RE = re.compile(r"^[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?(?::[1-9][0-9]{0,4})?$")


class DispatchTier(str, Enum):
    """Structured-first computer-use dispatch order (lowest rank wins)."""

    TYPED_ORGAN_API_MCP = "typed_organ_api_mcp"
    CLI = "cli"
    PLAYWRIGHT_BROWSER = "playwright_browser"
    NATIVE_OS = "native_os"
    VISUAL_COMPUTER_USE = "visual_computer_use"


TIER_ORDER: tuple[DispatchTier, ...] = (
    DispatchTier.TYPED_ORGAN_API_MCP,
    DispatchTier.CLI,
    DispatchTier.PLAYWRIGHT_BROWSER,
    DispatchTier.NATIVE_OS,
    DispatchTier.VISUAL_COMPUTER_USE,
)
_TIER_RANK = {tier: idx for idx, tier in enumerate(TIER_ORDER)}
_VISUAL_OR_UI_TIERS = frozenset(
    {DispatchTier.PLAYWRIGHT_BROWSER, DispatchTier.NATIVE_OS, DispatchTier.VISUAL_COMPUTER_USE}
)


class ComputerUseRefusal(ValueError):
    """Structured policy refusal from the governed Computer Use fabric."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class DedicatedAccountScope:
    """Bounded lease authorizing computer use on a dedicated GREG account only."""

    account_id: str
    account_owner: str
    is_dedicated: bool
    allowed_hosts: tuple[str, ...]
    lease_id: str
    lease_expires_at: str


@dataclass(frozen=True)
class ActionRequest:
    """One governed computer-use action request."""

    request_id: str
    target_host: str
    operation: str
    available_tiers: tuple[DispatchTier, ...]
    params: Mapping[str, Any] = field(default_factory=dict)
    requested_tier: DispatchTier | None = None
    captcha_present: bool = False
    uses_personal_account: bool = False
    dry_run: bool = True
    dom_excerpt: str = ""


def _parse_utc(ts: str) -> datetime:
    raw = str(ts or "").strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is None:
        raise ComputerUseRefusal("INVALID_LEASE", "lease_expires_at must include timezone")
    return dt.astimezone(timezone.utc)


def _split_host_port(norm: str) -> tuple[str, int | None]:
    if ":" not in norm:
        return norm, None
    host, port_str = norm.rsplit(":", 1)
    try:
        port = int(port_str)
    except ValueError as exc:
        raise ComputerUseRefusal("UNAUTHORIZED_HOST", f"invalid port in host: {norm!r}") from exc
    if not 1 <= port <= 65535:
        raise ComputerUseRefusal("UNAUTHORIZED_HOST", f"port out of range in host: {norm!r}")
    return host, port


def _normalize_host(host: str) -> str:
    h = str(host or "").strip().lower()
    if not h or "*" in h or "/" in h or "@" in h or not _HOST_RE.fullmatch(h):
        raise ComputerUseRefusal("UNAUTHORIZED_HOST", f"invalid or disallowed host: {host!r}")
    _split_host_port(h)
    return h


def _validate_scope(scope: DedicatedAccountScope, target_host: str, now: datetime) -> str:
    if not scope.lease_id.strip():
        raise ComputerUseRefusal("MISSING_LEASE", "a non-empty lease_id is required")
    try:
        expires = _parse_utc(scope.lease_expires_at)
    except ValueError as exc:
        raise ComputerUseRefusal("INVALID_LEASE", f"invalid lease_expires_at: {exc}") from exc
    if expires <= now:
        raise ComputerUseRefusal("EXPIRED_LEASE", f"lease {scope.lease_id!r} expired at {scope.lease_expires_at}")

    acct_low = scope.account_id.strip().lower()
    owner_low = scope.account_owner.strip().lower()
    if not scope.is_dedicated or not acct_low or not owner_low:
        raise ComputerUseRefusal("PERSONAL_ACCOUNT_REFUSED", "only dedicated GREG accounts are allowed")
    if "personal" in acct_low or "personal" in owner_low or not owner_low.startswith("greg"):
        raise ComputerUseRefusal(
            "PERSONAL_ACCOUNT_REFUSED",
            f"account {scope.account_id!r} (owner={scope.account_owner!r}) is not a dedicated GREG account",
        )

    norm_target = _normalize_host(target_host)
    if not scope.allowed_hosts:
        raise ComputerUseRefusal("UNAUTHORIZED_HOST", "scope.allowed_hosts is empty")
    normalized_allowed = {_normalize_host(h) for h in scope.allowed_hosts}
    target_pair = _split_host_port(norm_target)
    allowed_pairs = {_split_host_port(h) for h in normalized_allowed}
    if target_pair not in allowed_pairs:
        raise ComputerUseRefusal(
            "UNAUTHORIZED_HOST",
            f"host {norm_target!r} is not in lease allowed_hosts {sorted(normalized_allowed)}",
        )
    return norm_target


def select_tier(available_tiers: Sequence[DispatchTier], *, requested_tier: DispatchTier | None = None) -> tuple[DispatchTier, list[str]]:
    """Select the highest-priority structured tier available."""
    if not available_tiers:
        raise ComputerUseRefusal("NO_TIER_AVAILABLE", "at least one dispatch tier must be declared")
    deduped = sorted(set(available_tiers), key=lambda t: _TIER_RANK[t])
    chosen = deduped[0]
    if requested_tier is not None and requested_tier not in deduped:
        raise ComputerUseRefusal(
            "TIER_UNAVAILABLE",
            f"requested tier {requested_tier.value!r} is not available",
        )
    return chosen, [t.value for t in deduped]


def dispatch(
    request: ActionRequest,
    scope: DedicatedAccountScope,
    *,
    now: datetime | None = None,
    transports: Mapping[DispatchTier, Callable[[ActionRequest, DedicatedAccountScope], Mapping[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Validate scope, enforce structured-first tiering, and execute/stub one action."""
    if request.dry_run is not True:
        raise ComputerUseRefusal("LIVE_REFUSED", "Computer Use refuses dry_run=False (LIVE=false invariant)")
    if request.uses_personal_account:
        raise ComputerUseRefusal("PERSONAL_ACCOUNT_REFUSED", "personal account access is forbidden")
    if request.captcha_present:
        raise ComputerUseRefusal("CAPTCHA_REFUSED", "CAPTCHA/bot-challenge encountered; escalate to human founder")
    if not request.request_id.strip() or not request.operation.strip():
        raise ComputerUseRefusal("INVALID_REQUEST", "request_id and operation must be non-empty")

    ts = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    norm_host = _validate_scope(scope, request.target_host, ts)
    chosen_tier, considered_chain = select_tier(request.available_tiers, requested_tier=request.requested_tier)
    downgrade_blocked = (
        request.requested_tier is not None and _TIER_RANK[request.requested_tier] > _TIER_RANK[chosen_tier]
    )

    transport = (transports or {}).get(chosen_tier)
    if transport is not None:
        raw_out = dict(transport(request, scope))
        payload: dict[str, Any] = raw_out
    else:
        payload = {
            "mode": "dry_run_stub",
            "operation": request.operation,
            "target_host": norm_host,
            "params": dict(request.params),
        }

    evidence_stubs: dict[str, str | None] = {"dom_stub_sha256": None, "screenshot_stub_sha256": None}
    if chosen_tier in _VISUAL_OR_UI_TIERS:
        dom_text = request.dom_excerpt or f"<!-- dry-run DOM stub for {request.operation} on {norm_host} -->"
        evidence_stubs["dom_stub_sha256"] = sha256_json({"host": norm_host, "op": request.operation, "dom": dom_text})
        evidence_stubs["screenshot_stub_sha256"] = sha256_json(
            {"kind": "screenshot_stub", "tier": chosen_tier.value, "request_id": request.request_id, "host": norm_host}
        )

    receipt = {
        "ok": True,
        "live": False,
        "dry_run": True,
        "external_effect_performed": False,
        "trust": TRUST_LABEL,
        "request_id": request.request_id,
        "lease_id": scope.lease_id,
        "account_id": scope.account_id,
        "target_host": norm_host,
        "operation": request.operation,
        "selected_tier": chosen_tier.value,
        "requested_tier": request.requested_tier.value if request.requested_tier is not None else None,
        "structured_first_overrode_request": downgrade_blocked,
        "fallback_chain_considered": considered_chain,
        "evidence_stubs": evidence_stubs,
        "payload": payload,
        "recorded_at": ts.isoformat().replace("+00:00", "Z"),
    }
    receipt["receipt_sha256"] = sha256_json(receipt)
    return receipt
