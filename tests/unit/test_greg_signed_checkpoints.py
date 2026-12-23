"""Directive S36.A3 (unit D36-A): ledger checkpoints signed by the body and countersigned by a founder device.

A real body (canonical spine, EvidenceLedger, founder verifier) runs in-process. The body signs its ledger head
with its own Ed25519 device key; a founder device, delegated by a founder-signed DEVICE_ENROLL, countersigns.
The attacker holds the body's files AND the body's private key: it may rewrite, re-chain, truncate and re-sign,
and append forged countersignature records. Trust comes only from what the verifier supplies: the body public
key, the countersigner public keys, and the countersigned checkpoints the device retained. Every key here is a
per-test key; none is Alfonso's.
"""
from contextlib import contextmanager
from datetime import timedelta
import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from events.spine import EventError
from greg import anchor
from greg.body import Body, Layout, observe
from greg.founder import generate_founder_key, key_id, load_founder_key, sign_command, stamp
from provenance.ledger import sha256_json
from tests.greg_fixtures import Clock, drop, make_body, mission, note_check, signed, workspace, write_strategy

HASHED = ("seq", "record_type", "payload", "prev_hash", "corrects", "ts_utc", "hash_version")


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def _write_rechained(path: Path, records: list[dict]) -> None:
    """Renumber and re-hash everything after genesis exactly as the ledger does (a complete rewriter)."""
    for i in range(1, len(records)):
        r = records[i]
        r["seq"], r["prev_hash"], r["hash_version"] = i, records[i - 1]["hash"], 2
        r.setdefault("ts_utc", "2026-09-26T00:00:00Z")
        r.setdefault("corrects", None)
        r["hash"] = sha256_json({k: r[k] for k in HASHED})
    path.write_text("".join(json.dumps(r) + "\n" for r in records))


def _public(key) -> str:
    from cryptography.hazmat.primitives import serialization
    return key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()


@pytest.fixture
def world(tmp_path):
    home, founder, body_id, _ = make_body(tmp_path)
    clock = Clock()
    phone_public = generate_founder_key(tmp_path / "phone.pem", None)
    phone = load_founder_key(tmp_path / "phone.pem", None)
    grant = {"public_key": phone_public, "label": "phone", "kinds": ["DECISION"],
             "expires_at": stamp(clock() + timedelta(days=30))}
    with Body(home, clock=clock) as body:
        body.boot()
        body.apply(sign_command(founder, "DEVICE_ENROLL", grant, body_id=body_id, now=clock()))
        body.tick()
    note = workspace(home, "m:note") / "note.txt"
    spec = mission("m:note", checks=[note_check("note", note, "alive")],
                   strategies=[write_strategy("write", "note.txt", "alive", ["note"])],
                   capabilities=["fs.read", "fs.write"])
    drop(home, signed(founder, body_id, "MISSION", spec))
    clock.advance(60)
    with Body(home, clock=clock) as body:
        body.boot()
        body.tick()
    body_key, config_body_id = anchor.body_signing_key(home)
    assert config_body_id == body_id
    return {"home": home, "founder": founder, "body_id": body_id, "clock": clock, "phone": phone,
            "phone_public": phone_public, "body_key": body_key, "body_public": _public(body_key),
            "ledger": Layout(home).ledger}


@contextmanager
def writer(world):
    """The body's own writable journal (``observe`` is read-only)."""
    with Body(world["home"], clock=world["clock"]) as body:
        yield body.journal


def _checkpoint_round(world) -> dict:
    """Body signs its head; the phone countersigns it; the body retains the countersignature."""
    clock = world["clock"]
    with writer(world) as journal:
        checkpoint = anchor.sign_checkpoint(journal, world["body_key"], body_id=world["body_id"], now=clock())
    clock.advance(5)
    countersigned = anchor.countersign_checkpoint(world["phone"], checkpoint, body_public_key=world["body_public"],
                                                  now=clock())
    with writer(world) as journal:
        trusted = anchor.founder_countersigners(journal, now=clock())
        anchor.record_countersignature(journal, countersigned, trusted=trusted)
    return countersigned


def _verifier_keys(world) -> dict:
    return {"body_public_key": world["body_public"],
            "countersigners": {key_id(world["phone_public"]): world["phone_public"]}}


def test_the_body_signs_its_head_with_its_own_asymmetric_key(world):
    with writer(world) as journal:
        head, count = journal.ledger.head, len(journal.ledger.records)
        checkpoint = anchor.sign_checkpoint(journal, world["body_key"], body_id=world["body_id"],
                                            now=world["clock"]())
        [retained] = [e.payload for e in journal.replay("proof.checkpoint_signed")]
    assert checkpoint["head"] == head and checkpoint["record_count"] == count
    assert retained == checkpoint
    config = json.loads(Layout(world["home"]).config.read_text())
    assert checkpoint["body_public_key"] == config["device_public_key"]
    # verifiable with the public key alone: no shared secret
    assert anchor._verifies(config["device_public_key"], checkpoint["signature"],
                            anchor._checkpoint_bytes(anchor._statement(checkpoint)))
    assert not anchor._verifies(config["device_public_key"], checkpoint["signature"],
                                anchor._checkpoint_bytes({**anchor._statement(checkpoint), "record_count": 1}))


def test_a_founder_device_countersignature_verifies_the_ledger_prefix(world):
    countersigned = _checkpoint_round(world)
    with observe(world["home"]) as journal:
        from_ledger = anchor.verify_checkpoints(journal, **_verifier_keys(world))
        retained = anchor.verify_checkpoints(journal, retained=[countersigned], **_verifier_keys(world))
    for report in (from_ledger, retained):
        assert report["verdict"] == "VERIFIED", report
        assert report["countersigned_records"] == countersigned["record_count"]
        assert report["uncountersigned_tail_records"] >= 1  # the countersignature record itself lands after
    assert from_ledger["source"] == "ledger-internal" and retained["source"] == "retained outside the ledger"


def test_a_body_signature_alone_is_not_a_verified_checkpoint(world):
    with writer(world) as journal:
        checkpoint = anchor.sign_checkpoint(journal, world["body_key"], body_id=world["body_id"],
                                            now=world["clock"]())
        report = anchor.verify_checkpoints(journal, **_verifier_keys(world))
    assert report["verdict"] == "NO_CHECKPOINT"
    assert report["body_signed_only"] == [checkpoint["head"]]
    assert report["countersigned_records"] == 0


def test_a_rewriter_holding_the_body_key_is_detected_by_the_retained_countersignature(world):
    countersigned = _checkpoint_round(world)
    ledger = world["ledger"]
    records = _read(ledger)
    # rewrite an early fact, re-chain the whole ledger, then re-sign the new head with the stolen body key
    target = next(i for i, r in enumerate(records) if r["payload"].get("type") == "greg.device.enrolled")
    records[target]["payload"]["payload"]["label"] = "attacker"
    records = [r for r in records if not r["payload"].get("type", "").startswith("greg.proof.checkpoint")]
    _write_rechained(ledger, records)
    with writer(world) as journal:
        assert journal.ledger.verify_chain()[0]  # internally consistent: the hash chain alone sees nothing
        forged = anchor.sign_checkpoint(journal, world["body_key"], body_id=world["body_id"], now=world["clock"]())
        # the attacker countersigns with its own key and plants the record directly
        attacker = Ed25519PrivateKey.generate()
        fake = anchor.countersign_checkpoint(attacker, forged, body_public_key=world["body_public"],
                                             now=world["clock"]())
        with pytest.raises(anchor.CheckpointError, match="countersigner is not a key"):
            anchor.record_countersignature(journal, fake, trusted=anchor.founder_countersigners(
                journal, now=world["clock"]()))
        journal.record("proof.checkpoint_countersigned", fake, key=["forged"])
        internal = anchor.verify_checkpoints(journal, **_verifier_keys(world))
        outside = anchor.verify_checkpoints(journal, retained=[countersigned], **_verifier_keys(world))
    # the ledger-internal view: the genuine countersignature was deleted, the forged one fails the verifier's keys
    assert internal["verdict"] == "FAILED"
    assert [r["status"] for r in internal["checkpoints"]] == ["INVALID_SIGNATURE"]
    # the device's retained copy: the rewritten prefix no longer holds the countersigned head
    assert outside["verdict"] == "FAILED"
    [row] = outside["checkpoints"]
    assert row["status"] == "DIVERGED" and row["presented"] != countersigned["head"]


def test_rollback_and_tampered_signatures_are_refused(world):
    countersigned = _checkpoint_round(world)
    ledger = world["ledger"]
    keep = countersigned["record_count"] - 1
    ledger.write_text("".join(json.dumps(r) + "\n" for r in _read(ledger)[:keep]))
    with observe(world["home"]) as journal:
        rolled = anchor.verify_checkpoints(journal, retained=[countersigned], **_verifier_keys(world))
        assert [r["status"] for r in rolled["checkpoints"]] == ["ROLLED_BACK"]
        tampered = [
            {**countersigned, "record_count": countersigned["record_count"] - 1},   # statement moved
            {**countersigned, "countersigned_at": "2030-01-01T00:00:00Z"},           # countersign field moved
            {**countersigned, "signature": "00" * 64},                               # body signature replaced
        ]
        report = anchor.verify_checkpoints(journal, retained=tampered, **_verifier_keys(world))
        assert [r["status"] for r in report["checkpoints"]] == ["INVALID_SIGNATURE"] * 3
        # a verifier that does not trust the phone counts nothing
        untrusted = anchor.verify_checkpoints(journal, retained=[countersigned], body_public_key=world["body_public"],
                                              countersigners={})
        assert untrusted["checkpoints"][0]["status"] == "INVALID_SIGNATURE"


def test_the_device_refuses_to_countersign_what_the_pinned_body_did_not_sign(world):
    with writer(world) as journal:
        checkpoint = anchor.sign_checkpoint(journal, world["body_key"], body_id=world["body_id"],
                                            now=world["clock"]())
    impostor = Ed25519PrivateKey.generate()
    with pytest.raises(anchor.CheckpointError, match="other than the one this device pinned"):
        anchor.countersign_checkpoint(world["phone"], checkpoint, body_public_key=_public(impostor),
                                      now=world["clock"]())
    with pytest.raises(anchor.CheckpointError, match="does not verify"):
        anchor.countersign_checkpoint(world["phone"], {**checkpoint, "head": "sha256:" + "0" * 64},
                                      body_public_key=world["body_public"], now=world["clock"]())


def test_the_body_retains_only_countersignatures_of_its_own_checkpoints_by_its_founder_devices(world):
    countersigned = _checkpoint_round(world)
    with writer(world) as journal:
        trusted = anchor.founder_countersigners(journal, now=world["clock"]())
        assert key_id(world["phone_public"]) in trusted                       # the delegated founder device
        assert len(trusted) == 2                                              # and the founder key itself
        # an unknown head
        with pytest.raises(anchor.CheckpointError, match="no body-signed checkpoint"):
            anchor.record_countersignature(journal, {**countersigned, "head": "sha256:" + "1" * 64},
                                           trusted=trusted)
        # an expired delegation no longer counts
        later = world["clock"]() + timedelta(days=31)
        assert key_id(world["phone_public"]) not in anchor.founder_countersigners(journal, now=later)
        # the same countersignature again is idempotent; a different one under the same identity is refused
        assert anchor.record_countersignature(journal, countersigned, trusted=trusted) == countersigned
        again = anchor.countersign_checkpoint(world["phone"], countersigned, body_public_key=world["body_public"],
                                              now=world["clock"]() + timedelta(seconds=9))
        with pytest.raises(EventError):
            anchor.record_countersignature(journal, again, trusted=trusted)


def test_a_countersignature_is_never_a_founder_command(world):
    """Its own signing domain: a countersignature replayed as a command envelope does not verify."""
    countersigned = _checkpoint_round(world)
    with Body(world["home"], clock=world["clock"]) as body:
        envelope = sign_command(world["phone"], "DECISION", {"x": 1}, body_id=world["body_id"],
                                now=world["clock"]())
        envelope["signature"] = countersigned["countersignature"]
        with pytest.raises(Exception, match="signature does not verify"):
            body.verifier().verify(envelope, now=world["clock"]())
