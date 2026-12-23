"""External time anchoring of GREG's ledger (RFC 3161).

The ledger's hash chain proves internal consistency, but whoever holds the ledger
-- including the body itself -- can rewrite history and re-chain it. An independent
Time-Stamp Authority signs the ledger head at a moment in time.

Two verifiers, with different trust:

* ``verify`` reads anchors and TSA roots from the ledger it checks. It catches a
  rewriter who leaves the anchor records alone, and nothing stronger: a complete
  ledger rewriter can delete anchors, roll back, or substitute roots and anchors.
* ``verify_witness`` uses only a witness bundle exported earlier (``export_witness``)
  and kept outside GREG's rewrite domain, plus TSA roots supplied by the verifier.
  It detects rewrite, deletion, rollback, root/anchor substitution and wholesale
  reconstruction *within the witnessed prefix*. Records after the latest witnessed
  head are not covered, and nothing protects a witness the attacker can also edit.

Authority: anchoring is off until Alfonso signs ``ANCHOR_CONFIGURE`` naming the
TSA and pinning its root certificate(s). Only a SHA-256 digest of the ledger
head leaves the machine. A TSA failure is recorded and never blocks a mission.
On a body with confined egress (#26) the query is sent by a component with no
socket of its own, through the body relay allowlisted for the signed TSA origin
alone, and the decision is journaled (``relay_transport``).
Verification uses rfc3161-client (the verifier sigstore-python uses); GREG
implements no timestamp cryptography of its own.
"""
from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
import hashlib
import secrets
import threading
import time
import urllib.request
from urllib.parse import urlparse

from cryptography import x509
from rfc3161_client import (HashAlgorithm, TimestampRequestBuilder, VerifierBuilder, VerificationError,
                            decode_timestamp_response)

from greg import egress

DEFAULT_INTERVAL_MINUTES = 60
MIN_INTERVAL_MINUTES = 5
TIMEOUT_SECONDS = 10
MAX_RESPONSE_BYTES = 64 * 1024


class AnchorError(ValueError):
    """Refused anchor configuration or unusable TSA response."""


def _roots(pem: str) -> list[x509.Certificate]:
    try:
        roots = x509.load_pem_x509_certificates(pem.encode())
    except ValueError as exc:
        raise AnchorError(f"tsa_roots_pem is not PEM certificates: {exc}") from None
    if not roots:
        raise AnchorError("tsa_roots_pem must contain at least one certificate")
    return roots


def validate_config(body: dict) -> dict:
    """Validate a signed ANCHOR_CONFIGURE body. ``tsa_url: null`` disables anchoring."""
    allowed = {"tsa_url", "tsa_roots_pem", "interval_minutes"}
    if not isinstance(body, dict) or set(body) - allowed or "tsa_url" not in body:
        raise AnchorError(f"ANCHOR_CONFIGURE takes {sorted(allowed)} with tsa_url required")
    if body["tsa_url"] is None:
        return {"enabled": False}
    url = urlparse(body["tsa_url"])
    loopback = url.hostname in ("127.0.0.1", "localhost", "::1")
    if url.scheme != "https" and not (url.scheme == "http" and loopback):
        raise AnchorError("tsa_url must be https (plain http only on loopback)")
    pem = body.get("tsa_roots_pem")
    if not isinstance(pem, str):
        raise AnchorError("tsa_roots_pem is required: pin the TSA root certificate(s)")
    _roots(pem)
    interval = body.get("interval_minutes", DEFAULT_INTERVAL_MINUTES)
    if not isinstance(interval, int) or interval < MIN_INTERVAL_MINUTES:
        raise AnchorError(f"interval_minutes must be an integer >= {MIN_INTERVAL_MINUTES}")
    return {"enabled": True, "tsa_url": body["tsa_url"], "tsa_roots_pem": pem,
            "roots_sha256": hashlib.sha256(pem.encode()).hexdigest(), "interval_minutes": interval}


def configure(journal, body: dict, digest: str) -> dict:
    config = validate_config(body)
    journal.record("proof.anchor_configured", {**config, "command_digest": digest}, key=digest)
    return {k: v for k, v in config.items() if k != "tsa_roots_pem"}


def current_config(journal) -> dict | None:
    configured = journal.replay("proof.anchor_configured")
    if not configured or not configured[-1].payload["enabled"]:
        return None
    return configured[-1].payload


def _exchange(url: str, request: bytes, deadline: float, abandoned: threading.Event) -> bytes:
    req = urllib.request.Request(url, data=request, method="POST",
                                 headers={"Content-Type": "application/timestamp-query"})
    body = b""
    with egress.send(req, TIMEOUT_SECONDS) as response:
        while len(body) <= MAX_RESPONSE_BYTES:
            if abandoned.is_set() or time.monotonic() > deadline:
                raise AnchorError("TSA response abandoned at the deadline")
            chunk = response.read1(MAX_RESPONSE_BYTES + 1 - len(body))
            if not chunk:
                break
            body += chunk
    if len(body) > MAX_RESPONSE_BYTES:
        raise AnchorError("TSA response too large")
    return body


def _post(url: str, request: bytes) -> bytes:
    """POST to the founder-configured TSA only: a redirect is surfaced as an error, never
    followed, so the request is not re-sent (or turned into a GET) elsewhere.

    The whole exchange gets ``TIMEOUT_SECONDS`` of wall-clock time, as the confined path's
    subprocess does. urllib's ``timeout`` bounds each socket operation only, so a TSA that
    sends a byte every few seconds would otherwise hold the Body's main loop (acceptance
    H.G7). The exchange runs on a daemon thread; at the deadline the call raises and the
    failure is recorded. The abandoned thread stops at its next chunk; while the TSA is
    still sending headers it lives until http.client's own header limits end it."""
    deadline = time.monotonic() + TIMEOUT_SECONDS
    abandoned = threading.Event()
    outcome: dict = {}

    def run():
        try:
            outcome["body"] = _exchange(url, request, deadline, abandoned)
        except BaseException as exc:  # handed to the caller below
            outcome["error"] = exc

    worker = threading.Thread(target=run, name="greg-anchor-post", daemon=True)
    worker.start()
    worker.join(TIMEOUT_SECONDS)
    if worker.is_alive():
        abandoned.set()
        raise AnchorError(f"TSA gave no complete answer within {TIMEOUT_SECONDS} s")
    if "error" in outcome:
        raise outcome["error"]
    return outcome["body"]


def relay_transport(relay, cwd):
    """#26: the TSA query leaves through the body relay, from a confined component (no socket of its own), to the
    signed TSA origin alone; every decision is journaled. Without the kernel filter the query is refused and the
    failure recorded like any TSA outage; it is never sent around the relay."""
    from pathlib import Path
    from foundry.systems.segmentation import Relay, _loopback, confined_request

    def post(url: str, request: bytes) -> bytes:
        parts = urlparse(url)
        port = parts.port or (443 if parts.scheme == "https" else 80)
        scoped = Relay({"proof.anchor": {"allow": [[parts.hostname, port]], "external": not _loopback(parts.hostname)}},
                       relay.journal, connect=relay.connect, proxy=relay.proxy)
        Path(cwd).mkdir(parents=True, exist_ok=True)
        answer = confined_request(url, identity="proof.anchor", relay=scoped, cwd=Path(cwd), method="POST",
                                  body=request, headers={"Content-Type": "application/timestamp-query"},
                                  max_bytes=MAX_RESPONSE_BYTES, timeout=TIMEOUT_SECONDS)
        if answer["status"] != 200:
            raise AnchorError(f"TSA answered HTTP {answer['status']}")
        if len(answer["body"]) > MAX_RESPONSE_BYTES:
            raise AnchorError("TSA response too large")
        return answer["body"]
    return post


def _message(head: str) -> bytes:
    """The bytes the TSA timestamps: the raw SHA-256 of the ledger head (``sha256:<hex>``)."""
    algorithm, _, digest = head.partition(":")
    if algorithm != "sha256" or len(digest) != 64:
        raise AnchorError(f"unexpected ledger head format {head[:20]!r}")
    return bytes.fromhex(digest)


def _unanchored_records(journal, last_head: str | None) -> bool:
    """True when the ledger holds anything other than anchor bookkeeping past ``last_head``."""
    records = journal.ledger.records
    start = 0
    if last_head is not None:
        found = next((i for i, r in enumerate(records) if r.hash == last_head), None)
        if found is None:
            return True  # anchored head vanished: re-anchor now, verify() reports the rewrite
        start = found + 1
    for record in records[start:]:
        kind = record.payload.get("type", "") if record.record_type == "event" else record.record_type
        if not kind.startswith("greg.proof.anchor"):
            return True
    return False


def due(journal, now: datetime) -> bool:
    config = current_config(journal)
    if config is None:
        return False
    attempts = journal.replay("proof.anchored") + journal.replay("proof.anchor_failed")
    if attempts:
        last = max(datetime.fromisoformat(e.payload["at"].replace("Z", "+00:00")) for e in attempts)
        if now - last < timedelta(minutes=config["interval_minutes"]):
            return False
    anchored = journal.replay("proof.anchored")
    return _unanchored_records(journal, anchored[-1].payload["head"] if anchored else None)


def anchor_once(journal, now: datetime, *, transport=None) -> dict:
    """Timestamp the current ledger head. Records success or failure; never raises."""
    from greg.journal import iso
    config = current_config(journal)
    if config is None:
        return {"anchored": False, "reason": "anchoring not configured"}
    head, count = journal.ledger.head, len(journal.ledger.records)
    try:
        request = (TimestampRequestBuilder().data(_message(head)).hash_algorithm(HashAlgorithm.SHA256).nonce(nonce=True)
                   .cert_request(cert_request=True).build())
        response = decode_timestamp_response((transport or _post)(config["tsa_url"], request.as_bytes()))
        verifier = VerifierBuilder.from_request(request)
        for root in _roots(config["tsa_roots_pem"]):
            verifier = verifier.add_root_certificate(root)
        verifier.build().verify_message(response, _message(head))
    except Exception as exc:  # a TSA outage is a recorded blocker, never a crash loop
        failure = {"head": head, "tsa_url": config["tsa_url"], "error": f"{type(exc).__name__}: {exc}"[:300],
                   "at": iso(now)}
        journal.record("proof.anchor_failed", failure, key=[head, config["tsa_url"], iso(now)])
        return {"anchored": False, **failure}
    info = response.tst_info
    anchor = {"head": head, "record_count": count, "tsa_url": config["tsa_url"],
              "roots_sha256": config["roots_sha256"], "gen_time": iso(info.gen_time),
              "serial_number": str(info.serial_number), "nonce": str(info.nonce),
              "token_b64": base64.b64encode(response.as_bytes()).decode(), "at": iso(now)}
    journal.record("proof.anchored", anchor, key=[head, config["tsa_url"]])
    return {"anchored": True, **{k: v for k, v in anchor.items() if k != "token_b64"}}


def verify(journal) -> dict:
    """Re-verify every anchor against its pinned roots and the current ledger.

    VERIFIED: the TSA signature is valid and the anchored head is still in the chain.
    REWRITTEN: the anchored head is no longer in this ledger -- anchored history changed.
    INVALID: the token does not verify against the roots pinned when it was made.
    """
    configs = {e.payload.get("roots_sha256"): e.payload for e in journal.replay("proof.anchor_configured")
               if e.payload.get("enabled")}
    chain_ok, chain = journal.ledger.verify_chain()
    present = {r.hash for r in journal.ledger.records}
    results = []
    for event in journal.replay("proof.anchored"):
        a = event.payload
        row = {"head": a["head"], "gen_time": a["gen_time"], "tsa_url": a["tsa_url"],
               "record_count": a["record_count"]}
        try:
            response = decode_timestamp_response(base64.b64decode(a["token_b64"]))
            config = configs.get(a["roots_sha256"])
            if config is None:
                raise AnchorError("pinned roots for this anchor are not in the ledger")
            builder = VerifierBuilder(nonce=int(a["nonce"]), roots=_roots(config["tsa_roots_pem"]))
            builder.build().verify_message(response, _message(a["head"]))
            row["status"] = "VERIFIED" if a["head"] in present else "REWRITTEN"
        except (VerificationError, AnchorError, ValueError) as exc:
            row["status"], row["error"] = "INVALID", str(exc)[:300]
        results.append(row)
    verified = [r for r in results if r["status"] == "VERIFIED"]
    return {"scope": "ledger-internal only: anchors and roots are read from the ledger being checked, "
                     "so a complete ledger rewriter can defeat this check; use verify_witness",
            "chain_intact": chain_ok, "chain": chain, "anchors": len(results),
            "verified": len(verified), "rewritten": [r for r in results if r["status"] == "REWRITTEN"],
            "invalid": [r for r in results if r["status"] == "INVALID"],
            "latest": verified[-1] if verified else None,
            "unanchored_tail": _unanchored_records(journal, verified[-1]["head"] if verified else None),
            "configured": current_config(journal) is not None}


WITNESS_FORMAT = "greg-anchor-witness/1"


def _token_covers(entry: dict, roots: list) -> None:
    """Raise unless ``entry``'s token is a valid TSA signature over its head under ``roots``."""
    response = decode_timestamp_response(base64.b64decode(entry["token_b64"]))
    VerifierBuilder(nonce=int(entry["nonce"]), roots=roots).build().verify_message(response, _message(entry["head"]))


def verify_witness(journal, bundle: dict, roots_pem: str) -> dict:
    """Check a presented ledger against witness state retained OUTSIDE GREG.

    Trust comes only from ``bundle`` (exported earlier and kept elsewhere) and ``roots_pem``
    (supplied by the verifier). The ledger's own proof.anchored / proof.anchor_configured
    records are not consulted: a ledger rewriter controls those.

    Per witnessed head:
      VERIFIED       the TSA token is valid under the verifier's roots and the presented
                     ledger holds exactly that head at the witnessed position;
      DIVERGED       the ledger holds a different record there (rewrite, deletion, substitution,
                     reconstruction);
      ROLLED_BACK    the ledger is shorter than the witnessed position;
      INVALID_TOKEN  the witness entry itself does not verify under the verifier's roots.
    """
    if bundle.get("format") != WITNESS_FORMAT:
        raise AnchorError(f"not a {WITNESS_FORMAT} bundle")
    roots = _roots(roots_pem)
    records = journal.ledger.records
    chain_ok, chain = journal.ledger.verify_chain()
    rows = []
    for w in bundle["witnesses"]:
        row = {"head": w["head"], "record_count": w["record_count"], "gen_time": w["gen_time"]}
        try:
            _token_covers(w, roots)
        except (VerificationError, AnchorError, ValueError) as exc:
            row["status"], row["error"] = "INVALID_TOKEN", str(exc)[:300]
            rows.append(row)
            continue
        n = w["record_count"]
        if not isinstance(n, int) or n < 1:
            row["status"], row["error"] = "INVALID_TOKEN", "witness position must be a positive integer"
        elif n > len(records):
            row["status"] = "ROLLED_BACK"
        elif records[n - 1].hash != w["head"]:
            row["status"], row["presented"] = "DIVERGED", records[n - 1].hash
        else:
            row["status"] = "VERIFIED"
        rows.append(row)
    ok = [r for r in rows if r["status"] == "VERIFIED"]
    if not rows:
        verdict = "NO_WITNESS"
    elif chain_ok and len(ok) == len(rows):
        verdict = "VERIFIED"
    else:
        verdict = "FAILED"
    covered = max((r["record_count"] for r in ok), default=0)
    return {"verdict": verdict, "chain_intact": chain_ok, "chain": chain, "witnesses": rows,
            "witnessed_records": covered, "unwitnessed_tail_records": len(records) - covered,
            "scope": "witnessed prefix only; records after the latest witnessed head are not covered"}


def export_witness(journal, roots_pem: str, existing: dict | None = None) -> dict:
    """Build or extend a witness bundle to be stored outside GREG's rewrite domain.

    Only anchors whose tokens verify under the verifier-supplied roots are admitted, so an
    anchor injected under a substituted TSA root never becomes witness state. An existing
    bundle is append-only: if the presented ledger contradicts it, export is refused.
    """
    roots = _roots(roots_pem)
    bundle = existing or {"format": WITNESS_FORMAT, "witnesses": []}
    if bundle["witnesses"]:
        report = verify_witness(journal, bundle, roots_pem)
        if report["verdict"] != "VERIFIED":
            raise AnchorError(f"presented ledger contradicts the retained witness: {report['verdict']}")
    known = {w["head"] for w in bundle["witnesses"]}
    admitted, rejected = [], []
    for event in journal.replay("proof.anchored"):
        a = event.payload
        if a["head"] in known:
            continue
        entry = {k: a[k] for k in ("head", "record_count", "gen_time", "tsa_url", "nonce", "token_b64")}
        try:
            _token_covers(entry, roots)
        except (VerificationError, AnchorError, ValueError) as exc:
            rejected.append({"head": a["head"], "error": str(exc)[:200]})
            continue
        admitted.append(entry)
    bundle = {**bundle, "witnesses": sorted(bundle["witnesses"] + admitted, key=lambda w: w["record_count"])}
    return {"bundle": bundle, "admitted": len(admitted), "rejected": rejected}


def summary(journal) -> dict:
    """Compact projection for status and the morning report."""
    report = verify(journal)
    failures = journal.replay("proof.anchor_failed")
    return {"configured": report["configured"], "anchors": report["anchors"], "verified": report["verified"],
            "rewritten": len(report["rewritten"]), "invalid": len(report["invalid"]),
            "latest_gen_time": report["latest"]["gen_time"] if report["latest"] else None,
            "latest_tsa": report["latest"]["tsa_url"] if report["latest"] else None,
            "last_failure": failures[-1].payload if failures else None}


# -- signed ledger checkpoints (directive S36.A3, unit D36-A) -------------------------------------------------
#
# A checkpoint is the statement "this body's ledger held head H as its record number n". The body signs it with
# its own Ed25519 device key (created by ``init_body``, public half in the body's config): anyone holding that
# public key can check the signature without a shared secret. The body's own signature cannot stop the body (or
# whoever holds its files and key) from rewriting history and re-signing, so a founder device then COUNTERSIGNS
# the body-signed statement with a key the body never holds. Trust is the verifier's: ``verify_checkpoints``
# takes the body public key and the countersigner public keys from the verifier, and the countersigned checkpoints
# from wherever they were retained (the founder device keeps what it signed). It detects rewrite, deletion,
# rollback and substitution of the countersigned prefix; records after the latest countersigned head are not
# covered. A countersignature attests a ledger head and grants nothing: it is not a command, carries no nonce
# into the command space, and uses its own signing domain so it can never be replayed as one.

CHECKPOINT_FORMAT = "greg-ledger-checkpoint/1"
_CHECKPOINT_DOMAIN = "uniimente-greg-ledger-checkpoint-v1\n"
_COUNTERSIGN_DOMAIN = "uniimente-greg-ledger-countersign-v1\n"
_STATEMENT = ("format", "body_id", "head", "record_count", "body_key_id", "signed_at")


class CheckpointError(ValueError):
    """A checkpoint or countersignature that is malformed, unsigned, or signed by a key the caller does not trust."""


def _public_hex(key) -> str:
    from cryptography.hazmat.primitives import serialization
    return key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()


def _statement(checkpoint: dict) -> dict:
    missing = [k for k in _STATEMENT if k not in checkpoint]
    if missing:
        raise CheckpointError(f"checkpoint lacks {missing}")
    statement = {k: checkpoint[k] for k in _STATEMENT}
    if statement["format"] != CHECKPOINT_FORMAT:
        raise CheckpointError(f"not a {CHECKPOINT_FORMAT} checkpoint")
    if not isinstance(statement["record_count"], int) or statement["record_count"] < 1:
        raise CheckpointError("checkpoint record_count must be a positive integer")
    _message(statement["head"])  # sha256:<64 hex>
    return statement


def _checkpoint_bytes(statement: dict) -> bytes:
    from egregore.contracts import canonical_json
    return (_CHECKPOINT_DOMAIN + canonical_json(statement)).encode("utf-8")


def _countersign_bytes(statement: dict, body_signature: str, countersigned_at: str) -> bytes:
    from egregore.contracts import canonical_json
    return (_COUNTERSIGN_DOMAIN + canonical_json({"statement": statement, "body_signature": body_signature,
                                                  "countersigned_at": countersigned_at})).encode("utf-8")


def _verifies(public_hex: str, signature_hex: str, message: bytes) -> bool:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_hex)).verify(bytes.fromhex(signature_hex), message)
    except (InvalidSignature, ValueError, TypeError):
        return False
    return True


def body_signing_key(home):
    """The body's own Ed25519 device key (``init_body``), checked against the public key in its config."""
    import json
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from greg.body import Layout
    layout = Layout(home)
    key = serialization.load_pem_private_key(layout.device_key.read_bytes(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise CheckpointError("body device key is not Ed25519")
    config = json.loads(layout.config.read_text())
    if _public_hex(key) != config.get("device_public_key"):
        raise CheckpointError("body device key does not match the public key in the body config")
    return key, config["body_id"]


def sign_checkpoint(journal, body_key, *, body_id: str, now: datetime) -> dict:
    """The body signs its current ledger head and records the signed checkpoint (``proof.checkpoint_signed``).

    The record itself lands after the head it signs, so the checkpoint covers records 1..record_count."""
    from greg.founder import key_id
    from greg.journal import iso
    records = journal.ledger.records
    if not records:
        raise CheckpointError("an empty ledger has no head to checkpoint")
    public = _public_hex(body_key)
    statement = {"format": CHECKPOINT_FORMAT, "body_id": body_id, "head": journal.ledger.head,
                 "record_count": len(records), "body_key_id": key_id(public), "signed_at": iso(now)}
    checkpoint = {**statement, "body_public_key": public,
                  "signature": body_key.sign(_checkpoint_bytes(statement)).hex()}
    journal.record("proof.checkpoint_signed", checkpoint, key=[statement["head"], statement["body_key_id"]])
    return checkpoint


def countersign_checkpoint(device_key, checkpoint: dict, *, body_public_key: str, now: datetime) -> dict:
    """Run on the founder's device: check the body's signature under the body key the DEVICE holds (never the key
    the checkpoint carries), then countersign the signed statement. Returns what the device retains and returns."""
    from greg.founder import key_id
    from greg.journal import iso
    statement = _statement(checkpoint)
    if checkpoint.get("body_public_key") not in (None, body_public_key) \
            or statement["body_key_id"] != key_id(body_public_key):
        raise CheckpointError("checkpoint names a body key other than the one this device pinned")
    if not _verifies(body_public_key, checkpoint.get("signature", ""), _checkpoint_bytes(statement)):
        raise CheckpointError("body signature does not verify under the pinned body key; refusing to countersign")
    at = iso(now)
    public = _public_hex(device_key)
    return {**statement, "signature": checkpoint["signature"], "countersigner_key_id": key_id(public),
            "countersigner_public_key": public, "countersigned_at": at,
            "countersignature": device_key.sign(_countersign_bytes(statement, checkpoint["signature"], at)).hex()}


def founder_countersigners(journal, *, now: datetime) -> dict[str, str]:
    """key_id -> public key hex of the keys this ledger says may countersign: the enrolled founder key(s) and every
    founder-delegated device not expired. Reading these from the ledger is the BODY's admission rule only; a
    verifier supplies its own keys to ``verify_checkpoints``."""
    from greg.body import device_delegations, founder_keys
    from greg.founder import instant
    keys = dict(founder_keys(journal))
    for kid, device in device_delegations(journal).items():
        if now < instant(device["expires_at"]):
            keys[kid] = device["public_key"]
    return keys


def _countersigned(entry: dict, body_public_key: str, countersigners: dict[str, str]) -> str | None:
    """None when ``entry`` is a body-signed, founder-device-countersigned checkpoint under the given keys; else why."""
    from greg.founder import key_id
    try:
        statement = _statement(entry)
    except (CheckpointError, AnchorError, ValueError) as exc:
        return f"malformed: {exc}"
    if statement["body_key_id"] != key_id(body_public_key) \
            or not _verifies(body_public_key, entry.get("signature", ""), _checkpoint_bytes(statement)):
        return "body signature does not verify under the verifier's body key"
    kid = entry.get("countersigner_key_id")
    public = countersigners.get(kid)
    if public is None or entry.get("countersigner_public_key") not in (None, public):
        return "countersigner is not a key the verifier trusts"
    if not _verifies(public, entry.get("countersignature", ""),
                     _countersign_bytes(statement, entry["signature"], entry.get("countersigned_at", ""))):
        return "countersignature does not verify"
    return None


def record_countersignature(journal, countersigned: dict, *, trusted: dict[str, str]) -> dict:
    """Retain a founder device's countersignature in the ledger (``proof.checkpoint_countersigned``).

    Refused unless this body signed that exact checkpoint (a retained ``proof.checkpoint_signed``) and the
    countersigner is one of ``trusted`` (normally ``founder_countersigners``)."""
    statement = _statement(countersigned)
    signed = [e.payload for e in journal.replay("proof.checkpoint_signed")
              if e.payload.get("head") == statement["head"]
              and e.payload.get("signature") == countersigned.get("signature")]
    if not signed:
        raise CheckpointError("this ledger holds no body-signed checkpoint with that head and signature")
    why = _countersigned(countersigned, signed[-1]["body_public_key"], trusted)
    if why:
        raise CheckpointError(f"countersignature refused: {why}")
    journal.record("proof.checkpoint_countersigned", countersigned,
                   key=[statement["head"], countersigned["countersigner_key_id"]])
    return countersigned


def verify_checkpoints(journal, *, body_public_key: str, countersigners: dict[str, str],
                       retained: list[dict] | None = None) -> dict:
    """Check a presented ledger against countersigned checkpoints, with trust only from the verifier's keys.

    ``retained`` is the list the founder device kept (what ``countersign_checkpoint`` returned); without it the
    ledger's own ``proof.checkpoint_countersigned`` records are read, which a complete ledger rewriter can delete
    (the result's ``source`` says which was used). Per checkpoint:
      VERIFIED           both signatures verify under the verifier's keys and the ledger holds exactly that head
                         at that position;
      DIVERGED           the ledger holds a different record there (rewrite, deletion, substitution, re-signing);
      ROLLED_BACK        the ledger is shorter than the checkpointed position;
      INVALID_SIGNATURE  a signature fails, or the countersigner is not a key the verifier trusts.
    """
    source = "retained outside the ledger" if retained is not None else "ledger-internal"
    entries = (retained if retained is not None
               else [e.payload for e in journal.replay("proof.checkpoint_countersigned")])
    records = journal.ledger.records
    chain_ok, chain = journal.ledger.verify_chain()
    rows = []
    for entry in entries:
        row = {"head": entry.get("head"), "record_count": entry.get("record_count"),
               "countersigner_key_id": entry.get("countersigner_key_id")}
        why = _countersigned(entry, body_public_key, countersigners)
        n = entry.get("record_count")
        if why:
            row["status"], row["error"] = "INVALID_SIGNATURE", why
        elif n > len(records):
            row["status"] = "ROLLED_BACK"
        elif records[n - 1].hash != entry["head"]:
            row["status"], row["presented"] = "DIVERGED", records[n - 1].hash
        else:
            row["status"] = "VERIFIED"
        rows.append(row)
    ok = [r for r in rows if r["status"] == "VERIFIED"]
    if not rows:
        verdict = "NO_CHECKPOINT"
    elif chain_ok and len(ok) == len(rows):
        verdict = "VERIFIED"
    else:
        verdict = "FAILED"
    countersigned_heads = {r["head"] for r in ok}
    body_only = [e.payload["head"] for e in journal.replay("proof.checkpoint_signed")
                 if e.payload.get("head") not in countersigned_heads]
    covered = max((r["record_count"] for r in ok), default=0)
    return {"verdict": verdict, "source": source, "chain_intact": chain_ok, "chain": chain, "checkpoints": rows,
            "countersigned_records": covered, "uncountersigned_tail_records": len(records) - covered,
            "body_signed_only": body_only,
            "scope": "countersigned prefix only; a body signature alone is not counted, and records after the "
                     "latest countersigned head are not covered"}
