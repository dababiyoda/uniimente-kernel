"""Message-level asymmetric identity: sign bytes with a workload key, verify
them against the CA — with no channel at all.

Why this exists beside `mutual_tls`. The ruling asked for isolated asymmetric
identity *and* mTLS. mTLS authenticates a channel; the founder's standing
constraint forbids opening one. A message signature authenticates the message
itself, so it can be adopted on the live in-process bridge path today, and it
survives being relayed, queued or replayed-for-audit in a way a channel
property does not. When a network surface is authorised, mTLS authenticates
the channel and this continues to authenticate the message.

Same rule as the rest of the package: what verifies is WHO signed. Nothing
returned here says what the signer may do.
"""
from __future__ import annotations

import datetime

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from identity.pki.errors import (
    CertificateExpired,
    CertificateRevoked,
    IdentityError,
    UntrustedIssuer,
)
from identity.pki.handshake import PeerIdentity
from identity.pki.revocation import RevocationList
from identity.pki.workload import WorkloadIdentity


def sign_message(identity: WorkloadIdentity, message: bytes) -> bytes:
    """ECDSA-P256/SHA-256 over `message` with the workload's private key."""
    key = serialization.load_pem_private_key(identity.private_key_pem, password=None)
    if not isinstance(key, ec.EllipticCurvePrivateKey):
        raise IdentityError("workload key is not an EC key")
    return key.sign(message, ec.ECDSA(hashes.SHA256()))


def _spiffe_id(cert: x509.Certificate) -> str:
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName)
    except x509.ExtensionNotFound:
        raise IdentityError("certificate carries no SPIFFE identity") from None
    uris = san.value.get_values_for_type(x509.UniformResourceIdentifier)
    if len(uris) != 1 or not uris[0].startswith("spiffe://"):
        raise IdentityError("certificate must carry exactly one SPIFFE URI")
    return uris[0]


def verify_message(certificate_pem: bytes, signature: bytes, message: bytes, *,
                   trust_bundle_pem: bytes,
                   revocations: RevocationList | None = None,
                   now: datetime.datetime | None = None) -> PeerIdentity:
    """Return who signed `message`, or raise. Never returns a partial answer.

    Checks, in order: the leaf is issued by the trusted root (signature over
    the TBS bytes, issuer name), it is a leaf not a CA, it is inside its
    validity window, it is not revoked, and the message signature verifies
    under the leaf's public key.
    """
    now = now or datetime.datetime.now(datetime.timezone.utc)
    try:
        leaf = x509.load_pem_x509_certificate(certificate_pem)
        root = x509.load_pem_x509_certificate(trust_bundle_pem)
    except ValueError as exc:
        raise IdentityError(f"unparseable certificate material: {exc}") from None

    if leaf.issuer != root.subject:
        raise UntrustedIssuer("certificate was not issued by the trusted root")
    root_key = root.public_key()
    if not isinstance(root_key, ec.EllipticCurvePublicKey):
        raise UntrustedIssuer("trusted root key is not an EC key")
    try:
        root_key.verify(leaf.signature, leaf.tbs_certificate_bytes,
                        ec.ECDSA(leaf.signature_hash_algorithm))
    except InvalidSignature:
        raise UntrustedIssuer("certificate signature does not chain to the trusted root") from None

    basic = leaf.extensions.get_extension_for_class(x509.BasicConstraints).value
    if basic.ca:
        raise IdentityError("a CA certificate cannot speak as a workload")
    if not (leaf.not_valid_before_utc <= now <= leaf.not_valid_after_utc):
        raise CertificateExpired("certificate is outside its validity window")
    if revocations is not None and revocations.is_revoked(leaf.serial_number):
        raise CertificateRevoked(
            f"certificate serial {leaf.serial_number} is revoked: "
            f"{revocations.reason(leaf.serial_number)}")

    leaf_key = leaf.public_key()
    if not isinstance(leaf_key, ec.EllipticCurvePublicKey):
        raise IdentityError("workload key is not an EC key")
    try:
        leaf_key.verify(signature, message, ec.ECDSA(hashes.SHA256()))
    except InvalidSignature:
        raise IdentityError("message signature does not verify under the presented certificate") from None

    return PeerIdentity(spiffe_id=_spiffe_id(leaf), serial=leaf.serial_number,
                        not_before=leaf.not_valid_before_utc,
                        not_after=leaf.not_valid_after_utc,
                        issuer=root.subject.rfc4514_string())
