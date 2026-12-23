"""Signed organ manifests (FBO §4.10: "every organ publishes a signed manifest").

The signature proves which organ's workload published the bytes. It does not
make the claims true or grant anything. Nothing is published anywhere; an
envelope is a dict the caller moves.
"""
from __future__ import annotations

import base64
import os
import tempfile

from identity.pki.errors import IdentityError
from identity.pki.message import sign_message, verify_message
from linker.manifest import OrganManifest, load_manifest

__all__ = ["sign_manifest", "open_manifest"]

_CONTEXT = b"uniimente/organ-manifest/v1\n"     # keeps other signatures out


def sign_manifest(identity, manifest_bytes: bytes) -> dict:
    return {"manifest": base64.b64encode(manifest_bytes).decode(),
            "certificate": identity.certificate_pem.decode(),
            "signature": base64.b64encode(
                sign_message(identity, _CONTEXT + manifest_bytes)).decode()}


def open_manifest(envelope: dict, *, trust_bundle_pem: bytes,
                  revocations=None) -> OrganManifest:
    """The manifest, if a workload of the organ it describes signed it."""
    data = base64.b64decode(envelope["manifest"], validate=True)
    peer = verify_message(envelope["certificate"].encode(),
                          base64.b64decode(envelope["signature"], validate=True),
                          _CONTEXT + data, trust_bundle_pem=trust_bundle_pem,
                          revocations=revocations)
    fd, path = tempfile.mkstemp(suffix=".manifest.yaml")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        manifest = load_manifest(path)
    finally:
        os.unlink(path)
    if not (peer.spiffe_id == manifest.organ_id
            or peer.spiffe_id.startswith(manifest.organ_id + "/")):
        raise IdentityError(f"{peer.spiffe_id} may not publish for {manifest.organ_id}")
    return manifest
