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


def admit_peer(body: bytes, organ: str, *, schema_version: str,
               idempotency_key: str, sender_identity=None,
               trust_bundle_pem: bytes | None = None,
               revocations: RevocationList | None = None,
               allow_shared_key_only: bool = False) -> dict:
    """Admit one in-process peer message from `organ`, or raise.

    The one admission every cross-organ hop uses. Isolated identity is the
    default (FOUNDER-RULING-2026-08-22 #7/#26); shared-key-only is a named
    opt-in and is reported as identity_isolated "false". A fresh nonce cache per
    call: replay protection is real within the call, never shared across runs.
    """
    headers = transport.build_headers(body, identity=organ,
                                      schema_version=schema_version,
                                      idempotency_key=idempotency_key)
    if sender_identity is not None and trust_bundle_pem is not None:
        headers = attach_identity(headers, body, sender_identity)
        return verify_isolated(headers, body, nonce_cache=transport.NonceCache(),
                               trust_bundle_pem=trust_bundle_pem,
                               revocations=revocations, expected_sender=organ)
    if allow_shared_key_only:
        return transport.verify_headers(headers, body, expected_sender=organ,
                                        nonce_cache=transport.NonceCache())
    raise transport.BridgeSecurityError(
        "isolated sender identity required (no workload identity or trust "
        "bundle supplied); shared-key-only admission must be requested "
        "explicitly with allow_shared_key_only=True")


def verify_mutual_identity(mesh, client_service: str, server_service: str, *,
                           schema_version: str = transport.MIN_SCHEMA_VERSION,
                           idempotency_key: str = "",
                           trace_id: str | None = None) -> dict:
    """Channel-level alternative to `admit_peer`: a mutual TLS handshake.

    No live bridge calls this since 2026-12-23. Message signatures bind the
    content and this does not, so they carry the bridges; it is kept, tested,
    for the day a real channel exists.

    Added 2026-08-23 under FOUNDER-RULING-2026-08-23 — the adoption half of
    technologies #7 and #26. `identity/pki/` was built and tested a day earlier
    and deliberately left unused; this is the call site that uses it.

    Returns the same shape `verify_headers` returns, so a caller can move
    between the two paths without reshaping its record. Two fields differ, and
    they are the whole point:

        identity_isolated : "true"   (the HMAC path can only ever say "false")
        peer_spiffe_id    : the workload identity that actually authenticated

    **Why the HMAC path can never say "true".** One shared secret both signs and
    verifies, so every participant able to check a signature is able to forge
    one. `X-Service-Identity` is a *claim* the holder makes about itself. Here
    the SPIFFE ID comes from a chain-validated certificate whose private key
    never leaves its own workload, so no peer can assert another's identity.

    **`identity` stays the organ, not the workload.** The organ is what the
    canonical packet records as `created_by` — the claim belongs to DALEOBANKS,
    not to one of its processes — while `peer_spiffe_id` keeps the narrower fact
    about which workload connected. Both travel; neither is inferred from the
    other.

    Raises `IdentityError` on any handshake failure, and does not fall back.
    A transport that downgraded to the shared secret when the handshake failed
    would make the strong path decorative.
    """
    _server_seen_by_client, client_seen_by_server = mesh.connect(
        client_service, server_service)

    if schema_version < transport.MIN_SCHEMA_VERSION:
        raise transport.BridgeSecurityError(
            f"schema version {schema_version} below minimum "
            f"{transport.MIN_SCHEMA_VERSION} — downgrade rejected")

    peer = client_seen_by_server
    if peer.organ not in transport.KNOWN_IDENTITIES:
        raise transport.BridgeSecurityError(
            f"authenticated workload {peer.spiffe_id!r} maps to organ "
            f"{peer.organ!r}, which is not a known bridge identity. A valid "
            "certificate from the internal CA is proof of identity, never of "
            "membership in this transport's peer set.")

    return {
        "identity": peer.organ,
        "peer_spiffe_id": peer.spiffe_id,
        "peer_serial": str(peer.serial),
        "schema_version": schema_version,
        "signed": "true",
        "identity_isolated": "true",
        "idempotency_key": idempotency_key,
        "trace_id": trace_id or "",
    }
