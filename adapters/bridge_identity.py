"""Isolated sender identity on the canonical bridge transport (v2).

FOUNDER-RULING-2026-08-22, #7/#26: "The shared HMAC key is no longer
acceptable as the institutional trust boundary." `adapters/bridge_transport.py`
(SR-001, pinned for consumers) stays exactly as it is and keeps doing what HMAC
can do — integrity, freshness, context binding. It cannot do isolation: every
verifier can also sign, so it reports `identity_isolated: "false"` honestly.

This adapter adds the one thing HMAC cannot provide. The sender signs the SAME
canonical v2 context the HMAC covers, with its own workload private key, and
presents its certificate. The receiver accepts the message as isolated only if:

1. the SR-001 transport verification passes first (nothing is relaxed);
2. the certificate chains to the trusted root, is current and not revoked;
3. the certificate's SPIFFE ID is the one the service-identity registry
   assigns to the CLAIMED sender (`X-Service-Identity`) — a valid
   wealthmachine certificate cannot speak as daleobanks;
4. the asymmetric signature verifies over the canonical context.

Only then is `identity_isolated: "true"` reported, with the SPIFFE ID.

Identity is not authority: the result names who spoke and nothing about what
they may do. A verified peer still crosses the Consequence Gate.

Header additions (no existing header changes meaning):
    X-Identity-Certificate  base64 PEM of the sender's leaf certificate
    X-Identity-Signature    base64 ECDSA-P256/SHA-256 over the canonical context
"""
from __future__ import annotations

import base64
import json

import yaml

from adapters import bridge_transport as transport
from identity.pki.errors import IdentityError
from identity.pki.message import sign_message, verify_message
from identity.pki.revocation import RevocationList
from identity.pki.workload import WorkloadIdentity

H_CERTIFICATE = "X-Identity-Certificate"
H_ID_SIGNATURE = "X-Identity-Signature"

#: Transport identity -> service-identity registry key. Read from the registry
#: at call time, never hard-coded SPIFFE strings, so the registry stays the one
#: source of truth for which workload may speak for which organ.
_REGISTRY_KEYS = {"daleobanks": "bridge_daleobanks",
                  "wealthmachine": "bridge_wealthmachine",
                  "kernel": "kernel_gateway"}


def _registry_text() -> str:
    """The one service-identity registry, in-repo or as installed package data.

    Missing registry fails closed: no mapping, no isolated identity."""
    from importlib import resources
    try:
        return resources.files("identity").joinpath(
            "service-identities.yaml").read_text(encoding="utf-8")
    except (FileNotFoundError, ModuleNotFoundError) as exc:
        raise transport.BridgeSecurityError(
            f"service-identity registry unavailable: {exc}") from None


def expected_spiffe_id(transport_identity: str) -> str:
    registry = yaml.safe_load(_registry_text()) or {}
    services = registry.get("services") or registry
    key = _REGISTRY_KEYS.get(transport_identity)
    entry = services.get(key) if key else None
    if not entry or not entry.get("id"):
        raise transport.BridgeSecurityError(
            f"no registered workload identity for {transport_identity!r}")
    return entry["id"]


def _context(headers: dict, body: bytes) -> bytes:
    """The canonical v2 context, rebuilt from headers the HMAC already covers."""
    lower = {k.lower(): v for k, v in headers.items()}
    g = lambda name: lower.get(name.lower(), "")  # noqa: E731
    fields = [g(transport.H_PROTOCOL), g(transport.H_DIRECTION), g(transport.H_IDENTITY),
              g(transport.H_RECIPIENT), g(transport.H_OPERATION), g(transport.H_TIMESTAMP),
              g(transport.H_NONCE), g(transport.H_IDEMPOTENCY), g(transport.H_SCHEMA),
              g(transport.H_REQUEST), g(transport.H_STATUS), g(transport.H_TRACE),
              transport.body_digest(body)]
    return json.dumps(["uniimente-bridge-identity-v1", *fields],
                      ensure_ascii=True, separators=(",", ":")).encode()


def attach_identity(headers: dict, body: bytes, workload: WorkloadIdentity) -> dict:
    """Return headers plus the sender's certificate and asymmetric signature."""
    claimed = headers.get(transport.H_IDENTITY, "")
    if workload.spiffe_id != expected_spiffe_id(claimed):
        raise transport.BridgeSecurityError(
            f"workload {workload.spiffe_id} may not speak as {claimed!r}")
    signed = dict(headers)
    signed[H_CERTIFICATE] = base64.b64encode(workload.certificate_pem).decode()
    signed[H_ID_SIGNATURE] = base64.b64encode(
        sign_message(workload, _context(headers, body))).decode()
    return signed


def verify_isolated(headers: dict, body: bytes, *, nonce_cache,
                    trust_bundle_pem: bytes,
                    revocations: RevocationList | None = None,
                    **transport_kwargs) -> dict:
    """SR-001 verification, then isolated-identity verification. Both or nothing."""
    verified = transport.verify_headers(headers, body, nonce_cache=nonce_cache,
                                        **transport_kwargs)
    lower = {k.lower(): v for k, v in headers.items()}
    cert_b64 = lower.get(H_CERTIFICATE.lower(), "")
    sig_b64 = lower.get(H_ID_SIGNATURE.lower(), "")
    if not cert_b64 or not sig_b64:
        raise transport.BridgeSecurityError(
            "isolated identity required: no certificate or identity signature")
    try:
        peer = verify_message(base64.b64decode(cert_b64, validate=True),
                              base64.b64decode(sig_b64, validate=True),
                              _context(headers, body),
                              trust_bundle_pem=trust_bundle_pem,
                              revocations=revocations)
    except (IdentityError, ValueError) as exc:
        raise transport.BridgeSecurityError(f"isolated identity refused: {exc}") from None
    expected = expected_spiffe_id(verified["identity"])
    if peer.spiffe_id != expected:
        raise transport.BridgeSecurityError(
            f"certificate identity {peer.spiffe_id} may not speak as "
            f"{verified['identity']!r} (registered: {expected})")
    return {**verified, "identity_isolated": "true", "spiffe_id": peer.spiffe_id,
            "certificate_serial": str(peer.serial)}
