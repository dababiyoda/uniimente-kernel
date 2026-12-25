"""Behavior and security tests for the governed Computer Use fabric (greg/computer_use.py)."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from greg import computer_use

NOW = datetime(2026, 12, 24, 22, 0, 0, tzinfo=timezone.utc)


def _scope(**overrides) -> computer_use.DedicatedAccountScope:
    base = {
        "account_id": "greg-research-bot",
        "account_owner": "greg-autonomous",
        "is_dedicated": True,
        "allowed_hosts": ("127.0.0.1:8080", "api.example.org"),
        "lease_id": "lease-cu-001",
        "lease_expires_at": "2027-01-01T00:00:00Z",
    }
    base.update(overrides)
    return computer_use.DedicatedAccountScope(**base)


def test_structured_first_overrides_visual_request():
    req = computer_use.ActionRequest(
        request_id="req-1",
        target_host="127.0.0.1:8080",
        operation="search_docs",
        available_tiers=(
            computer_use.DispatchTier.VISUAL_COMPUTER_USE,
            computer_use.DispatchTier.PLAYWRIGHT_BROWSER,
            computer_use.DispatchTier.CLI,
            computer_use.DispatchTier.TYPED_ORGAN_API_MCP,
        ),
        requested_tier=computer_use.DispatchTier.VISUAL_COMPUTER_USE,
        params={"q": "autonomy"},
    )
    receipt = computer_use.dispatch(req, _scope(), now=NOW)
    assert receipt["ok"] is True
    assert receipt["live"] is False
    assert receipt["external_effect_performed"] is False
    assert receipt["trust"] == "untrusted-external-data"
    assert receipt["selected_tier"] == "typed_organ_api_mcp"
    assert receipt["structured_first_overrode_request"] is True
    assert receipt["fallback_chain_considered"] == [
        "typed_organ_api_mcp",
        "cli",
        "playwright_browser",
        "visual_computer_use",
    ]
    assert receipt["receipt_sha256"].startswith("sha256:")


def test_browser_and_visual_tiers_emit_dom_and_screenshot_stubs():
    req = computer_use.ActionRequest(
        request_id="req-vis",
        target_host="api.example.org",
        operation="capture_view",
        available_tiers=(computer_use.DispatchTier.PLAYWRIGHT_BROWSER,),
        dom_excerpt="<html><body>digest</body></html>",
    )
    receipt = computer_use.dispatch(req, _scope(), now=NOW)
    assert receipt["selected_tier"] == "playwright_browser"
    stubs = receipt["evidence_stubs"]
    assert stubs["dom_stub_sha256"].startswith("sha256:")
    assert stubs["screenshot_stub_sha256"].startswith("sha256:")


def test_refuses_personal_accounts_captcha_live_hosts_and_leases():
    req_ok = computer_use.ActionRequest(
        request_id="req-2",
        target_host="127.0.0.1:8080",
        operation="read",
        available_tiers=(computer_use.DispatchTier.CLI,),
    )
    # Personal / non-dedicated scopes
    with pytest.raises(computer_use.ComputerUseRefusal) as exc:
        computer_use.dispatch(req_ok, _scope(is_dedicated=False), now=NOW)
    assert exc.value.code == "PERSONAL_ACCOUNT_REFUSED"
    with pytest.raises(computer_use.ComputerUseRefusal) as exc:
        computer_use.dispatch(req_ok, _scope(account_owner="personal-user"), now=NOW)
    assert exc.value.code == "PERSONAL_ACCOUNT_REFUSED"
    with pytest.raises(computer_use.ComputerUseRefusal) as exc:
        computer_use.dispatch(
            computer_use.ActionRequest(
                request_id="req-p",
                target_host="127.0.0.1:8080",
                operation="read",
                available_tiers=(computer_use.DispatchTier.CLI,),
                uses_personal_account=True,
            ),
            _scope(),
            now=NOW,
        )
    assert exc.value.code == "PERSONAL_ACCOUNT_REFUSED"

    # CAPTCHA
    with pytest.raises(computer_use.ComputerUseRefusal) as exc:
        computer_use.dispatch(
            computer_use.ActionRequest(
                request_id="req-cap",
                target_host="127.0.0.1:8080",
                operation="login",
                available_tiers=(computer_use.DispatchTier.PLAYWRIGHT_BROWSER,),
                captcha_present=True,
            ),
            _scope(),
            now=NOW,
        )
    assert exc.value.code == "CAPTCHA_REFUSED"

    # LIVE refused
    with pytest.raises(computer_use.ComputerUseRefusal) as exc:
        computer_use.dispatch(
            computer_use.ActionRequest(
                request_id="req-live",
                target_host="127.0.0.1:8080",
                operation="read",
                available_tiers=(computer_use.DispatchTier.CLI,),
                dry_run=False,
            ),
            _scope(),
            now=NOW,
        )
    assert exc.value.code == "LIVE_REFUSED"

    # Missing/expired lease
    with pytest.raises(computer_use.ComputerUseRefusal) as exc:
        computer_use.dispatch(req_ok, _scope(lease_id=""), now=NOW)
    assert exc.value.code == "MISSING_LEASE"
    with pytest.raises(computer_use.ComputerUseRefusal) as exc:
        computer_use.dispatch(req_ok, _scope(lease_expires_at="2020-01-01T00:00:00Z"), now=NOW)
    assert exc.value.code == "EXPIRED_LEASE"

    # Unauthorized / wildcard host
    with pytest.raises(computer_use.ComputerUseRefusal) as exc:
        computer_use.dispatch(
            computer_use.ActionRequest(
                request_id="req-host",
                target_host="evil.example",
                operation="read",
                available_tiers=(computer_use.DispatchTier.CLI,),
            ),
            _scope(),
            now=NOW,
        )
    assert exc.value.code == "UNAUTHORIZED_HOST"
    with pytest.raises(computer_use.ComputerUseRefusal) as exc:
        computer_use.dispatch(req_ok, _scope(allowed_hosts=("*.example.org",)), now=NOW)
    assert exc.value.code == "UNAUTHORIZED_HOST"


def test_dispatches_injected_transport_without_external_effects():
    seen: list[str] = []

    def fake_mcp(req, scope):
        seen.append(f"{scope.account_id}:{req.operation}")
        return {"status": "stubbed", "items": []}

    req = computer_use.ActionRequest(
        request_id="req-tr",
        target_host="127.0.0.1:8080",
        operation="search",
        available_tiers=(computer_use.DispatchTier.VISUAL_COMPUTER_USE, computer_use.DispatchTier.TYPED_ORGAN_API_MCP),
    )
    receipt = computer_use.dispatch(
        req,
        _scope(),
        now=NOW,
        transports={computer_use.DispatchTier.TYPED_ORGAN_API_MCP: fake_mcp},
    )
    assert seen == ["greg-research-bot:search"]
    assert receipt["payload"] == {"status": "stubbed", "items": []}


def test_refuses_host_port_widening_against_portless_and_ported_allowlist():
    scope = _scope(allowed_hosts=("api.example.org", "127.0.0.1:8080"))
    for bad_host in (
        "api.example.org:9200",
        "api.example.org:8443",
        "api.example.org:443",
        "127.0.0.1",
        "127.0.0.1:9200",
        "api.example.org:0",
        "api.example.org:70000",
    ):
        with pytest.raises(computer_use.ComputerUseRefusal) as exc:
            computer_use.dispatch(
                computer_use.ActionRequest(
                    request_id=f"req-{bad_host}",
                    target_host=bad_host,
                    operation="read",
                    available_tiers=(computer_use.DispatchTier.CLI,),
                ),
                scope,
                now=NOW,
            )
        assert exc.value.code == "UNAUTHORIZED_HOST", bad_host
    ok_portless = computer_use.dispatch(
        computer_use.ActionRequest(
            request_id="req-ok-portless",
            target_host="API.EXAMPLE.ORG",
            operation="read",
            available_tiers=(computer_use.DispatchTier.CLI,),
        ),
        scope,
        now=NOW,
    )
    assert ok_portless["target_host"] == "api.example.org"
    ok_ported = computer_use.dispatch(
        computer_use.ActionRequest(
            request_id="req-ok-ported",
            target_host="127.0.0.1:8080",
            operation="read",
            available_tiers=(computer_use.DispatchTier.CLI,),
        ),
        scope,
        now=NOW,
    )
    assert ok_ported["target_host"] == "127.0.0.1:8080"
