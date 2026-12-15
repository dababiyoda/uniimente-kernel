"""Unsigned admission is prohibited — the stronger rule superseded the dev mode.

HISTORY, kept because the sequence matters. FOUNDER-RULING-2026-08-22 allowed
legacy HMAC to survive only as "an explicit development compatibility mode,
fail closed, never auto-downgrade". This branch first implemented exactly that:
an opt-in `UNIIMENTE_BRIDGE_DEV_UNSIGNED=1` path, marked `identity_isolated:
"false"` and `dev_compatibility_mode: "true"`.

SR-001 (founder directive 2026-09-08, merged to main as b2f101a9) went further:
transport v2 refuses unsigned admission outright, with no compatibility mode at
all. That is strictly stronger than the dev mode and is a later founder
direction, so it wins. The dev-mode tests that lived here asserted a path that
no longer exists; they are replaced by tests asserting its absence.

What survives unchanged from the original file, because SR-001 kept it too:

- a missing signing key refuses rather than succeeding unsigned;
- `identity_isolated` is "false" on every accepted message, because one shared
  secret both verifies and signs;
- the shared-secret impersonation is demonstrated, and the asymmetric
  replacement in `identity/pki/` is shown refusing the same attack.
"""
from __future__ import annotations

import json

import pytest

from adapters import bridge_transport as bt

LEGACY_OPT_IN = "UNIIMENTE_BRIDGE_DEV_UNSIGNED"


@pytest.fixture(autouse=True)
def _no_ambient_config(monkeypatch):
    monkeypatch.delenv(bt.SIGNING_KEY_ENV, raising=False)
    monkeypatch.delenv(LEGACY_OPT_IN, raising=False)


def _unsigned(identity: str = "daleobanks") -> dict[str, str]:
    return {bt.H_IDENTITY: identity, bt.H_SCHEMA: "1.1"}


# ------------------------------------------------------------- fail closed
def test_a_missing_signing_key_refuses_instead_of_succeeding_unsigned():
    """The original regression: this call used to return a verified-looking dict."""
    with pytest.raises(bt.BridgeSecurityError):
        bt.verify_headers(_unsigned(), b"{}", nonce_cache=bt.NonceCache())


def test_omitting_every_header_is_not_quieter_than_sending_bad_ones():
    with pytest.raises(bt.BridgeSecurityError):
        bt.verify_headers({}, b"{}", nonce_cache=bt.NonceCache())


# ----------------------------------- the dev mode is gone, and stays gone
def test_the_superseded_opt_in_variable_unlocks_nothing(monkeypatch):
    """Setting the old opt-in must change nothing. A dormant escape hatch that
    still worked would be the auto-downgrade with an extra step."""
    monkeypatch.setenv(LEGACY_OPT_IN, "1")
    with pytest.raises(bt.BridgeSecurityError):
        bt.verify_headers(_unsigned(), b"{}", nonce_cache=bt.NonceCache())
    with pytest.raises(bt.BridgeSecurityError):
        bt.verify_headers(_unsigned(), b"{}", nonce_cache=bt.NonceCache(),
                          require_signature=False)


def test_no_unsigned_code_path_remains_in_the_transport():
    """Structural: the constant and the marker are absent, not merely unused."""
    import inspect

    source = inspect.getsource(bt)
    assert LEGACY_OPT_IN not in source
    assert "dev_compatibility_mode" not in source
    assert "unsigned-local" not in source


def test_building_headers_without_a_key_also_refuses():
    """The sending side cannot produce an unsigned message to be waved through."""
    with pytest.raises(bt.BridgeSecurityError):
        bt.build_headers(b"{}", identity="daleobanks", schema_version="1.1")


# ------------------------------------- never mistaken for isolated identity
def test_even_a_valid_signature_is_not_isolated_identity(monkeypatch):
    """A correct HMAC proves possession of the shared secret, not which holder
    sent it — every participant needs that secret to verify and can also sign."""
    monkeypatch.setenv(bt.SIGNING_KEY_ENV, "shared-secret")
    body = json.dumps({"id": "OPP-1"}, sort_keys=True).encode()
    headers = bt.build_headers(body, identity="daleobanks", schema_version="1.1")

    meta = bt.verify_headers(headers, body, nonce_cache=bt.NonceCache())
    assert meta["signed"] == "true"
    assert meta["identity_isolated"] == "false"


def test_any_holder_of_the_shared_secret_can_claim_any_known_identity(monkeypatch):
    """The defect that motivated asymmetric identity, demonstrated on v2."""
    monkeypatch.setenv(bt.SIGNING_KEY_ENV, "shared-secret")
    body = b"{}"
    forged = bt.build_headers(body, identity="kernel", schema_version="1.1",
                              recipient="wealthmachine")
    meta = bt.verify_headers(forged, body, nonce_cache=bt.NonceCache())
    assert meta["identity"] == "kernel"
    assert meta["identity_isolated"] == "false"


def test_the_asymmetric_replacement_refuses_the_same_impersonation():
    from identity.pki import CertificateAuthority, UntrustedIssuer, mutual_tls

    ca = CertificateAuthority()
    kernel, _ = ca.issue("spiffe://uniimente.internal/kernel/action-gateway")
    forged, _ = CertificateAuthority(common_name="Attacker CA").issue(
        "spiffe://uniimente.internal/kernel/action-gateway")
    with pytest.raises(UntrustedIssuer):
        mutual_tls(forged, kernel)


# --------------------------------------------------------- the bridge caller
def test_bridge_a_halts_honestly_when_transport_cannot_be_verified():
    from bridges import signal_to_venture as sv

    run = sv.run({"id": "OPP-TRANSPORT-CHECK", "schema_version": "1.1"}, {})
    assert run.completed is False
    assert run.halted_at is sv.Halt.TRANSPORT_REFUSED
