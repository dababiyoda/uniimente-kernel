"""Founder authentication for GREG: real Ed25519 signatures, not shared secrets.

The synthetic GoalChase envelope (HMAC over a public demo key, identity pinned to
``sandbox:alfonso``) stays a sealed experiment. This module is its production
successor for the founder *authentication* seam only:

* Alfonso's private key is generated on a device he controls and never enters
  the body. The body stores only the enrolled public key.
* Every founder command is a signed envelope bound to one kind, one body, one
  issue/expiry window and one nonce. Nonces are retained in the canonical
  EvidenceLedger, so a replay is refused across process and machine restarts.
* Enrollment is trust-on-first-use by whoever controls the body's filesystem
  (the person installing GREG on hardware they own). Key rotation after that
  requires a signature from the currently enrolled key. Stronger ceremonies
  (Secure Enclave attestation, phone pairing) are future work and are not
  claimed here.

A valid signature proves possession of the enrolled key. It does not prove the
command is wise, lawful or inside the Constitution: every command is still
evaluated by the mission engine, the authority office and the Consequence Gate.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import os
from pathlib import Path
import secrets
import stat

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from egregore.contracts import canonical_json

COMMAND_KINDS = (
    "MISSION",            # register a persistent mission (its body carries the authority envelope)
    "DECISION",           # answer one pending decision request, bound to its exact scope
    "LIFECYCLE",          # pause / resume / supersede / abandon one mission
    "CRITIQUE",           # morning-tribunal critique of retained evidence
    "CAPABILITY_ATTACH",  # attach a verified capability under a stated ceiling
    "CAPABILITY_DETACH",
    "CAPABILITY_GRANT",   # attach a reviewed set of read-only methods for a bounded window (greg/method_grant.py)
    "CAPABILITY_GRANT_REVOKE",  # end one such grant at once; founder key only, like the grant
    "BODY_PAUSE", "BODY_RESUME", "BODY_STOP",
    "BODY_DESIGNATE",  # founder names this body as the intended first execution body
    "NODE_ENROLL",        # admit another compute node with its own bounded identity
    "NODE_REVOKE",        # end one node's current enrollment; founder key only, like NODE_ENROLL
    "SOP_RATIFY",         # promote an observed procedure into a reusable capability
    "MODEL_ROUTE_SET",    # replace cognition routes, not authority; founder key only
    "ROTATE_FOUNDER_KEY",
    "DEVICE_ENROLL",      # delegate a narrow, expiring subset of kinds to a phone/remote device key
    "DEVICE_REVOKE",
    "ANCHOR_CONFIGURE",   # enable/disable RFC 3161 anchoring of the ledger head at a pinned TSA
    "GOAL",               # authorize (or supersede) a persistent Goal Gravity goal bound to signed missions
    "GOAL_CONTROL",       # stop/resume/lower/never/mute/ask-before/forget/revoke one admitted goal
    "REALIZATION",        # bind observed values to one retained forecast receipt: evidence only, no consequence
    "TREASURY_REQUIREMENTS",  # per-tier obligation and reserve amounts for one venture's books; moves no money
    "FOUNDER_TIER",       # the signing key attests passphrase custody; grants nothing (greg/metrics.py founder_tier)
    "AUTONOMY_GRANT",     # start one exact autonomy tuple above A0 (autonomy/levels.py); founder key only
)
# FOUNDER_TIER's only body. The CLI signs it only from a passphrase-encrypted key file (``greg founder attest``,
# and ``greg body designate`` when the key is protected), so the supported tools never sign it for a
# --no-passphrase key, a test fixture's key or the ``greg rehearse`` throwaway key. It is the key holder's claim,
# not verified custody: the body cannot see how a key is stored, and any holder of an enrolled key, protected or
# not, can sign this body directly (greg/metrics.py founder_tier states the residual).
FOUNDER_TIER_BODY = {"key_custody": "passphrase"}
MAX_TTL = timedelta(days=7)
# A device key (e.g. Alfonso's phone) is a delegation, never a second founder: it may only
# answer, criticize, pause, resume or stop. Missions, goals, capabilities, nodes (NODE_ENROLL,
# NODE_REVOKE), key rotation and device enrollment always need the founder key itself, and the
# verifier refuses a device any kind outside DEVICE_KINDS whatever its delegation record lists.
# GOAL_CONTROL is delegable only for narrowing controls (greg/goal_gravity.py
# DEVICE_GOAL_CONTROLS): stop, lower, never, mute, ask-before, forget, revoke a capability.
# Resuming, changing or revoking a goal needs the founder key.
DEVICE_KINDS = ("DECISION", "CRITIQUE", "LIFECYCLE", "BODY_PAUSE", "BODY_RESUME", "BODY_STOP", "GOAL_CONTROL")
DEVICE_MAX_LIFETIME = timedelta(days=90)
READ_SKEW = timedelta(seconds=60)
CLOCK_SKEW = timedelta(minutes=5)
REVOKING = "device key revoked: the founder's revocation is waiting for the body to record it"


class FounderAuthError(ValueError):
    """Unauthenticated, replayed, expired or malformed founder interaction."""


def accepted_body(payload):
    """The signed body of one retained ``command.accepted``: its envelope's ``body``, the bytes the founder signed.

    Records written before 2026-10-23 also carry a top-level ``body`` copy beside the envelope; a new record keeps
    only the envelope (a 509 KB request was stored once more per copy). Either shape reads here, the envelope
    first; a bare ``body`` counts only when a record has no envelope. Nothing here verifies a signature."""
    if not isinstance(payload, dict):
        return None
    env = payload.get("envelope")
    if isinstance(env, dict) and "body" in env:
        return env["body"]
    return payload.get("body")


def spent_nonce(event_type: str, payload) -> str | None:
    """The nonce one retained command record spends: the one predicate ``Body`` (replay refusal) and the
    goal tick (``greg.goal_gravity.founder_facts``) share.

    An accepted command spends its own top-level ``nonce``; a verified-then-rejected command spends its
    ``consumed`` nonce. A nonce named anywhere else in a record (an ``envelope`` field, say) spends
    nothing. ``Body`` counts every such record (fail closed: a forged record can only make it refuse a
    command, which the founder sees as REJECTED); the goal tick counts an accepted record's nonce only
    when that record verified at its ledger position, so a forged record can never hide a signed
    command the body applied."""
    if not isinstance(payload, dict):
        return None
    if event_type == "greg.command.accepted":
        nonce = payload.get("nonce")
    elif event_type == "greg.command.rejected":
        consumed = payload.get("consumed")
        nonce = consumed.get("nonce") if isinstance(consumed, dict) else None
    else:
        return None
    return nonce if isinstance(nonce, str) else None


def stamp(value: datetime) -> str:
    if value.tzinfo is None:
        raise FounderAuthError("timezone-aware clock required")
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def instant(value: str) -> datetime:
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise FounderAuthError("timestamp requires timezone")
    return parsed


def public_bytes(key: Ed25519PublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def key_id(public_hex: str) -> str:
    raw = bytes.fromhex(public_hex)
    if len(raw) != 32:
        raise FounderAuthError("Ed25519 public key must be 32 bytes")
    return "ed25519:" + hashlib.sha256(raw).hexdigest()[:32]


def _signing_bytes(envelope: dict) -> bytes:
    unsigned = {k: v for k, v in envelope.items() if k != "signature"}
    return ("uniimente-greg-founder-command-v1\n" + canonical_json(unsigned)).encode("utf-8")


signing_bytes = _signing_bytes   # public: retained envelopes are re-verified from the ledger (greg/goal_gravity.py)


# -- key custody on the founder's own device ------------------------------------

def generate_founder_key(path: str | Path, passphrase: bytes | None) -> str:
    """Create a founder key file (PKCS8, optionally passphrase-encrypted, mode 0600).

    Returns the public key as hex. Run on a device Alfonso controls; only the
    public key is enrolled into a body. Refuses to overwrite an existing key.
    """
    path = Path(path)
    key = Ed25519PrivateKey.generate()
    encryption = (serialization.BestAvailableEncryption(passphrase) if passphrase
                  else serialization.NoEncryption())
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, encryption)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(pem)
    return public_bytes(key.public_key()).hex()


def load_founder_key(path: str | Path, passphrase: bytes | None) -> Ed25519PrivateKey:
    path = Path(path)
    mode = stat.S_IMODE(path.stat().st_mode)
    if mode & 0o077:
        raise FounderAuthError(f"founder key {path} is readable by others (mode {oct(mode)})")
    key = serialization.load_pem_private_key(path.read_bytes(), password=passphrase)
    if not isinstance(key, Ed25519PrivateKey):
        raise FounderAuthError("founder key is not Ed25519")
    return key


def sign_command(key: Ed25519PrivateKey, kind: str, body: dict, *, body_id: str,
                 now: datetime | None = None, ttl: timedelta = timedelta(hours=24),
                 nonce: str | None = None) -> dict:
    """Sign one founder command for exactly one body."""
    if kind not in COMMAND_KINDS:
        raise FounderAuthError(f"unknown command kind {kind!r}")
    if ttl <= timedelta(0) or ttl > MAX_TTL:
        raise FounderAuthError("command lifetime must be positive and at most 7 days")
    now = now or datetime.now(timezone.utc)
    envelope = {
        "version": 1, "kind": kind, "body_id": body_id,
        "founder_key_id": key_id(public_bytes(key.public_key()).hex()),
        "issued_at": stamp(now), "expires_at": stamp(now + ttl),
        "nonce": nonce or secrets.token_hex(16), "body": body,
    }
    envelope["signature"] = key.sign(_signing_bytes(envelope)).hex()
    return envelope


# -- verification inside the body ------------------------------------------------

def validate_device_grant(body: dict, *, now: datetime) -> dict:
    """The founder-signed body of DEVICE_ENROLL: which key, which kinds, until when."""
    if set(body) != {"public_key", "label", "kinds", "expires_at"}:
        raise FounderAuthError("device grant needs exactly public_key, label, kinds, expires_at")
    kid = key_id(body["public_key"])
    label = body["label"]
    if not isinstance(label, str) or not 1 <= len(label) <= 64:
        raise FounderAuthError("device label must be 1..64 characters")
    kinds = body["kinds"]
    if not isinstance(kinds, list) or not kinds or set(kinds) - set(DEVICE_KINDS) or len(set(kinds)) != len(kinds):
        raise FounderAuthError(f"device kinds must be a non-empty subset of {DEVICE_KINDS}")
    expires = instant(body["expires_at"])
    if not now < expires <= now + DEVICE_MAX_LIFETIME:
        raise FounderAuthError("device delegation must expire within 90 days")
    return {"device_key_id": kid, "public_key": body["public_key"], "label": label,
            "kinds": sorted(kinds), "expires_at": stamp(expires)}


def _read_bytes(body_id: str, method: str, path: str, at: str) -> bytes:
    return f"uniimente-greg-read-v1\n{body_id}\n{method}\n{path}\n{at}".encode("utf-8")


def sign_read(key: Ed25519PrivateKey, *, body_id: str, method: str, path: str,
              now: datetime | None = None) -> dict:
    """Headers for one authenticated read of the remote channel (short-lived, body-bound)."""
    at = stamp(now or datetime.now(timezone.utc))
    return {"X-Greg-Key": key_id(public_bytes(key.public_key()).hex()), "X-Greg-Time": at,
            "X-Greg-Signature": key.sign(_read_bytes(body_id, method, path, at)).hex()}


def signed_before_delegation(device: dict, issued: datetime) -> bool:
    """True when ``device`` is a key delegated again after a revocation (it carries ``signed_not_before``) and a
    command issued at ``issued`` predates that re-delegation, or the anchor is unreadable or absent (fail closed):
    an old token never reactivates. One rule for the command path (FounderVerifier) and its re-derivation from the
    ledger (greg.goal_gravity.founder_facts); greg.body.device_delegations says where the anchor comes from."""
    if "signed_not_before" not in device:
        return False
    try:
        return issued < instant(device["signed_not_before"])
    except (TypeError, ValueError):
        return True


class FounderVerifier:
    """Verifies signed founder commands against the body's enrolled keys.

    ``enrolled`` maps key_id -> public key hex for founder keys that are currently valid.
    ``devices`` maps key_id -> founder-signed device delegation (see validate_device_grant).
    ``seen_nonce`` is a callable answering whether a nonce was already accepted;
    the body backs it with retained ledger history.
    ``revoking`` holds device key ids a founder-signed DEVICE_REVOKE still waiting in the body's inbox revokes
    (greg.body.pending_revocations): such a key signs nothing, though the body has not recorded the revocation yet.
    """

    def __init__(self, *, body_id: str, enrolled: dict[str, str], seen_nonce, devices: dict | None = None,
                 revoking=()):
        self.body_id, self.enrolled, self.seen_nonce = body_id, dict(enrolled), seen_nonce
        self.devices = dict(devices or {})
        self.revoking = frozenset(revoking)

    def _public(self, kid: str, *, kind: str | None, now: datetime) -> tuple[str, str]:
        """(public key hex, principal) for a signer allowed to sign ``kind`` now."""
        if kid in self.enrolled:
            return self.enrolled[kid], "founder"
        device = self.devices.get(kid)
        if device is None:
            raise FounderAuthError("founder key not enrolled or revoked")
        if kid in self.revoking:
            raise FounderAuthError(REVOKING)
        if now >= instant(device["expires_at"]):
            raise FounderAuthError("device delegation expired")
        if kind is not None and (kind not in DEVICE_KINDS or kind not in device["kinds"]):
            raise FounderAuthError(f"device key may not sign {kind}; founder key required")
        return device["public_key"], "device:" + device["label"]

    def principal(self, envelope: dict, *, now: datetime | None = None) -> str:
        return self._public(envelope["founder_key_id"], kind=envelope["kind"],
                            now=now or datetime.now(timezone.utc))[1]

    def verify_read(self, headers, *, method: str, path: str, now: datetime | None = None) -> str:
        """Authenticate one read request; returns the principal. Reads never change state."""
        now = now or datetime.now(timezone.utc)
        kid, at, signature = (headers.get("X-Greg-Key"), headers.get("X-Greg-Time"),
                              headers.get("X-Greg-Signature"))
        if not (kid and at and signature):
            raise FounderAuthError("signed read required")
        public_hex, principal = self._public(kid, kind=None, now=now)
        if abs(instant(at) - now) > READ_SKEW:
            raise FounderAuthError("read signature too old or from the future")
        device = self.devices.get(kid) if kid not in self.enrolled else None
        if device and signed_before_delegation(device, instant(at)):
            raise FounderAuthError("read signed before this device key's current delegation: nothing the key "
                                   "signed before it was delegated again ever verifies")
        try:
            Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_hex)).verify(
                bytes.fromhex(signature), _read_bytes(self.body_id, method, path, at))
        except (InvalidSignature, ValueError) as exc:
            raise FounderAuthError("read signature does not verify") from exc
        return principal

    def verify(self, envelope: dict, *, now: datetime | None = None,
               expected_kind: str | None = None) -> dict:
        now = now or datetime.now(timezone.utc)
        if not isinstance(envelope, dict):
            raise FounderAuthError("command must be a JSON object")
        required = {"version", "kind", "body_id", "founder_key_id", "issued_at",
                    "expires_at", "nonce", "body", "signature"}
        if set(envelope) != required:
            raise FounderAuthError("unknown or missing command field")
        if envelope["version"] != 1 or envelope["kind"] not in COMMAND_KINDS:
            raise FounderAuthError("unsupported command version or kind")
        if expected_kind and envelope["kind"] != expected_kind:
            raise FounderAuthError("wrong command kind")
        if envelope["body_id"] != self.body_id:
            raise FounderAuthError("command addressed to a different body")
        public_hex, _ = self._public(envelope["founder_key_id"], kind=envelope["kind"], now=now)
        if not isinstance(envelope["nonce"], str) or len(envelope["nonce"]) < 16:
            raise FounderAuthError("command nonce too short")
        issued, expires = instant(envelope["issued_at"]), instant(envelope["expires_at"])
        if expires - issued > MAX_TTL or expires <= issued:
            raise FounderAuthError("command lifetime invalid")
        if not issued - CLOCK_SKEW <= now < expires:
            raise FounderAuthError("command expired or issued in the future")
        device = self.devices.get(envelope["founder_key_id"]) if envelope["founder_key_id"] not in self.enrolled \
            else None
        if device is not None and signed_before_delegation(device, issued):
            # An old token never reactivates: a key delegated again after a revocation verifies only what it
            # signed after the body recorded the new delegation (greg.body.device_delegations).
            raise FounderAuthError("signed before this device key's current delegation: nothing the key signed "
                                   "before it was delegated again (under the revoked delegation, or while revoked) "
                                   "ever verifies")
        if not isinstance(envelope["body"], dict):
            raise FounderAuthError("command body must be an object")
        try:
            Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_hex)).verify(
                bytes.fromhex(envelope["signature"]), _signing_bytes(envelope))
        except (InvalidSignature, ValueError) as exc:
            raise FounderAuthError("signature does not verify") from exc
        if self.seen_nonce(envelope["nonce"]):
            raise FounderAuthError("replayed command nonce")
        return envelope
