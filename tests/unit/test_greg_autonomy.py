"""Graduated 8w-8m autonomy (AUTONOMY_GRADUATE) bridged with autonomy/levels.py A0-A8 (WO-0009)."""
from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone
import hashlib
import math
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from autonomy import levels as a_levels
from greg import autonomy, founder, grading
from greg.body import Body, NONCE_CONSUMED_ON_REJECT
from greg.founder import DEVICE_KINDS, COMMAND_KINDS, FounderAuthError, FounderVerifier, sign_command
from tests.greg_fixtures import (
    Clock,
    drop,
    make_body,
    mission,
    note_check,
    signed,
    workspace,
    write_strategy,
)

BASE_TUPLE = {
    "capability": "fs.write",
    "action_class": "internal_write",
    "target_pattern": "workspace:*",
    "budget_band": "$0",
}


def all_criteria_true() -> dict[str, bool]:
    return {name: True for name in a_levels.PROMOTION_CRITERIA}


def valid_graduation(**overrides) -> dict:
    payload = {
        "subject": "organ:daleobanks",
        "authorized_by": "Founder Human Reviewer",
        "tuple": dict(BASE_TUPLE),
        "target_stage": "BOUNDED_AUTONOMY",
        "target_a_level": 6,
        "held_out_quality_score": 0.92,
        "quality_floor": 0.85,
        "zero_gate_violations": True,
        "criteria": all_criteria_true(),
        "independent_verifier": "External Audit Team",
        "missing_outcome_records": 0,
        "founder_intervention_trend": "declining",
        "duration": "30 days",
        "domain": "digital_operations",
        "environment": "dry_run",
        "reason": "Held-out dry-run evidence met quality floor with zero gate violations.",
    }
    payload.update(overrides)
    return payload


def _signed_grade(body: Body, key, body_id: str, clock: Clock, item_id: str, verdict: str,
                  *, reason: str = "ok", edits=None) -> dict:
    item_ev = next(e for e in body.journal.replay("grading.item") if e.payload["item_id"] == item_id)
    if verdict == "approve":
        crit_verdict, text = "accept", reason
    elif verdict == "reject":
        crit_verdict, text = "reject", reason
    elif verdict == "approve_with_edits":
        crit_verdict = "note"
        import json as _json
        text = grading.APPROVE_WITH_EDITS_PREFIX + _json.dumps({"reason": reason, "edits": edits})
    else:
        raise AssertionError(f"unexpected verdict {verdict!r}")
    return body.apply(sign_command(key, "CRITIQUE", {
        "target_event_id": item_ev.event_id,
        "verdict": crit_verdict,
        "evidence_type": "founder_judgment",
        "text": text,
    }, body_id=body_id, now=clock()))


def _enroll_device(home: Path, founder_key, body_id: str, clock: Clock, kinds=("DECISION", "CRITIQUE")):
    dev_key = Ed25519PrivateKey.generate()
    pub_hex = dev_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    ).hex()
    expires = (clock() + timedelta(days=30)).isoformat().replace("+00:00", "Z")
    drop(home, sign_command(founder_key, "DEVICE_ENROLL", {
        "public_key": pub_hex,
        "label": "test-phone",
        "kinds": list(kinds),
        "expires_at": expires,
    }, body_id=body_id, now=clock()))
    with Body(home, clock=clock) as body:
        outcomes = body.ingest_inbox()
        assert outcomes and outcomes[0]["status"] == "APPLIED", outcomes
    return dev_key, pub_hex


def _gate_sha256() -> str:
    gate_path = Path(__file__).resolve().parents[2] / "policy" / "consequence_gate.py"
    return hashlib.sha256(gate_path.read_bytes()).hexdigest()


def test_command_kinds_and_device_exclusion():
    assert "AUTONOMY_GRADUATE" in COMMAND_KINDS
    assert "AUTONOMY_GRADUATE" not in DEVICE_KINDS
    assert "AUTONOMY_GRADUATE" in NONCE_CONSUMED_ON_REJECT


def test_stage_and_a_level_bridge_parity():
    assert autonomy.A_LEVELS is a_levels.LEVELS
    assert autonomy.A_MAX_GRANTABLE == a_levels.MAX_GRANTABLE == 8
    assert autonomy.A_PROMOTION_CRITERIA == a_levels.PROMOTION_CRITERIA
    assert autonomy.A_SEVERE_FAILURES == a_levels.SEVERE_FAILURES
    for level in range(9):
        stage = autonomy.stage_for_a_level(level)
        lo, hi = autonomy.a_level_range(stage)
        assert lo <= level <= hi
    assert autonomy.stage_for_a_level(0) == "SHADOW"
    assert autonomy.stage_for_a_level(1) == "SHADOW"
    assert autonomy.stage_for_a_level(2) == "RECOMMENDER"
    assert autonomy.stage_for_a_level(4) == "RECOMMENDER"
    assert autonomy.stage_for_a_level(5) == "SUPERVISED_CANARY"
    assert autonomy.stage_for_a_level(6) == "BOUNDED_AUTONOMY"
    assert autonomy.stage_for_a_level(7) == "BOUNDED_AUTONOMY"
    assert autonomy.stage_for_a_level(8) == "MANAGE_BY_EXCEPTION"
    for bad in (9, -1, 10, True, False, 5.0, "5"):
        with pytest.raises(ValueError):
            autonomy.stage_for_a_level(bad)

    mapped = autonomy.map_to_license_tuple(
        BASE_TUPLE, domain="sales", resource="funnel", environment="dry_run", budget_usd=0.0, duration="30 days"
    )
    assert isinstance(mapped, a_levels.AutonomyTuple)
    assert mapped.capability == "fs.write"
    assert mapped.action == "internal_write"
    assert mapped.target == "workspace:*"
    assert mapped.consequence_class == "internal_write"
    assert mapped.budget_usd == 0.0


def test_happy_path_signed_graduation_end_to_end_and_gate_untouched(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    before_gate_hash = _gate_sha256()

    body_payload = valid_graduation(target_stage="MANAGE_BY_EXCEPTION", target_a_level=8)
    env = sign_command(key, "AUTONOMY_GRADUATE", body_payload, body_id=body_id, now=clock())
    drop(home, env)

    with Body(home, clock=clock) as body:
        res = body.tick()
        assert res["commands"][0]["status"] == "APPLIED"
        events = body.journal.replay("autonomy.graduated")
        assert len(events) == 1
        rec = events[0].payload
        assert rec["stage"] == "MANAGE_BY_EXCEPTION"
        assert rec["a_level"] == 8
        assert rec["gate_bypass"] is False
        assert rec["founder_key_id"] == env["founder_key_id"]
        assert rec["nonce"] == env["nonce"]
        assert rec["envelope_sha256"]

        tkey = autonomy.tuple_key(BASE_TUPLE)
        eff = autonomy.effective_graduations(body.journal)
        assert eff[tkey]["stage"] == "MANAGE_BY_EXCEPTION"
        assert eff[tkey]["a_level"] == 8
        assert eff[tkey]["status"] == "graduated"
        assert eff[tkey]["gate_bypass"] is False

        # Earned report stays strictly capped at SUPERVISED_CANARY and unchanged schema
        rep = autonomy.report(body.journal)
        assert rep["earned_ceiling"] == "SUPERVISED_CANARY"
        assert "NEEDS_FOUNDER_DECISION" in rep["thresholds"]["BOUNDED_AUTONOMY"]

        # Read-only graduation report exposes effective graduations without mutating ledger
        head = body.ledger.head
        grad_rep = autonomy.graduation_report(body.journal)
        assert body.ledger.head == head
        assert grad_rep["reserved_a_level"] == 9
        assert grad_rep["gate_bypass"] is False
        assert len(grad_rep["effective"]) == 1

        ok, _ = body.ledger.verify_chain()
        assert ok

    assert _gate_sha256() == before_gate_hash


def test_tampered_wrong_key_device_key_expired_future_wrong_body_id_rejected(tmp_path, monkeypatch):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    other_key = Ed25519PrivateKey.generate()
    dev_key, _ = _enroll_device(home, key, body_id, clock, kinds=("DECISION", "CRITIQUE"))
    payload = valid_graduation()

    # Tampered body
    tampered = sign_command(key, "AUTONOMY_GRADUATE", payload, body_id=body_id, now=clock())
    tampered["body"] = copy.deepcopy(tampered["body"])
    tampered["body"]["target_a_level"] = 8
    # Wrong signing key
    wrong_signer = sign_command(other_key, "AUTONOMY_GRADUATE", payload, body_id=body_id, now=clock())
    # Device key (excluded from DEVICE_KINDS)
    device_env = sign_command(dev_key, "AUTONOMY_GRADUATE", payload, body_id=body_id, now=clock())
    # Expired envelope
    expired = sign_command(key, "AUTONOMY_GRADUATE", payload, body_id=body_id,
                           now=clock() - timedelta(days=2), ttl=timedelta(hours=1))
    # Future envelope beyond CLOCK_SKEW
    future = sign_command(key, "AUTONOMY_GRADUATE", payload, body_id=body_id,
                          now=clock() + timedelta(hours=1))
    # Wrong body_id
    wrong_body = sign_command(key, "AUTONOMY_GRADUATE", payload, body_id="body:wrong", now=clock())

    with Body(home, clock=clock) as body:
        for bad_env in (tampered, wrong_signer, device_env, expired, future, wrong_body):
            with pytest.raises(FounderAuthError):
                body.apply(bad_env)
        assert body.journal.replay("autonomy.graduated") == []

    # Defence-in-depth in Body._dispatch even if DEVICE_KINDS were monkeypatched to include AUTONOMY_GRADUATE
    monkeypatch.setattr(founder, "DEVICE_KINDS", (*founder.DEVICE_KINDS, "AUTONOMY_GRADUATE"))
    # Re-enroll a second device whose delegation explicitly lists AUTONOMY_GRADUATE
    dev_key2 = Ed25519PrivateKey.generate()
    pub_hex2 = dev_key2.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    ).hex()
    expires = (clock() + timedelta(days=30)).isoformat().replace("+00:00", "Z")
    drop(home, sign_command(key, "DEVICE_ENROLL", {
        "public_key": pub_hex2,
        "label": "test-phone-2",
        "kinds": ["AUTONOMY_GRADUATE"],
        "expires_at": expires,
    }, body_id=body_id, now=clock()))
    with Body(home, clock=clock) as body:
        outcomes = body.ingest_inbox()
        assert outcomes and outcomes[0]["status"] == "APPLIED", outcomes
        dev_env2 = sign_command(dev_key2, "AUTONOMY_GRADUATE", payload, body_id=body_id, now=clock())
        with pytest.raises(FounderAuthError, match="founder key itself"):
            body.apply(dev_env2)
        assert body.journal.replay("autonomy.graduated") == []


def test_nonce_consumed_on_both_accepted_and_rejected_graduation(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()

    # 1) Rejected envelope consumes its nonce permanently via ingest_inbox
    bad_payload = valid_graduation(held_out_quality_score=0.50, quality_floor=0.85)
    bad_env = sign_command(key, "AUTONOMY_GRADUATE", bad_payload, body_id=body_id, now=clock())
    drop(home, bad_env, name="001-bad-grad.json")
    with Body(home, clock=clock) as body:
        outcomes = body.ingest_inbox()
        assert outcomes[0]["status"] == "REJECTED"
        assert bad_env["nonce"] in body.journal.replay("command.rejected")[0].payload["consumed"]["nonce"]

    # Re-dropping the same rejected envelope fails as nonce replay
    drop(home, bad_env, name="002-bad-grad-replay.json")
    with Body(home, clock=clock) as body:
        outcomes = body.ingest_inbox()
        assert outcomes[0]["status"] == "REJECTED"
        assert "nonce" in outcomes[0]["reason"].lower()

    # 2) Valid envelope accepted once; re-signed with same nonce is refused
    good_env = sign_command(key, "AUTONOMY_GRADUATE", valid_graduation(), body_id=body_id, now=clock())
    drop(home, good_env, name="003-good-grad.json")
    with Body(home, clock=clock) as body:
        assert body.ingest_inbox()[0]["status"] == "APPLIED"
        reused = sign_command(
            key, "AUTONOMY_GRADUATE", valid_graduation(reason="different reason"),
            body_id=body_id, now=clock(), nonce=good_env["nonce"],
        )
        with pytest.raises(FounderAuthError, match="nonce"):
            body.apply(reused)


@pytest.mark.parametrize("mutator", [
    lambda p: p.update(target_a_level=9, target_stage="MANAGE_BY_EXCEPTION"),
    lambda p: p.update(target_a_level=-1),
    lambda p: p.update(target_a_level=True),
    lambda p: p.update(target_a_level=5.0),
    lambda p: p.update(target_stage="RECOMMENDER", target_a_level=6),
    lambda p: p.update(target_stage="UNKNOWN_STAGE"),
    lambda p: p.update(zero_gate_violations=False),
    lambda p: p.update(zero_gate_violations=1),
    lambda p: p.update(held_out_quality_score=0.84, quality_floor=0.85),
    lambda p: p.update(held_out_quality_score=float("nan")),
    lambda p: p.update(held_out_quality_score=float("inf")),
    lambda p: p.update(held_out_quality_score=True),
    lambda p: p.update(quality_floor=-0.1),
    lambda p: p.update(quality_floor=1.1),
    lambda p: p.update(missing_outcome_records=1),
    lambda p: p.update(missing_outcome_records=False),
    lambda p: p.update(founder_intervention_trend="rising"),
    lambda p: p.update(founder_intervention_trend="unknown"),
    lambda p: p.update(authorized_by="uniimente"),
    lambda p: p.update(authorized_by="U.N.I.I.M.E.N.T.E\u200b Kernel"),
    lambda p: p.update(authorized_by="spiffe://uniimente.internal/greg"),
    lambda p: p.update(authorized_by="organ:daleobanks"),
    lambda p: p.update(authorized_by="   "),
    lambda p: p.update(independent_verifier="organ:daleobanks"),
    lambda p: p.update(independent_verifier="uniimente verifier"),
    lambda p: p.update(independent_verifier="https://verifier.example/bot"),
    lambda p: p.update(duration=""),
    lambda p: p.update(extra_unlisted_field="sneaky"),
    lambda p: p.__setitem__("tuple", {**BASE_TUPLE, "budget_band": "unlimited"}),
    lambda p: p.__setitem__("tuple", {**BASE_TUPLE, "extra": "x"}),
    lambda p: p.__setitem__("tuple", {"capability": "fs.write"}),
    lambda p: p.__setitem__("criteria", {k: True for k in a_levels.PROMOTION_CRITERIA[:-1]}),
    lambda p: p.__setitem__("criteria", {**all_criteria_true(), "extra_criterion": True}),
])
def test_validate_graduation_refuses_invalid_inputs(mutator):
    payload = valid_graduation()
    mutator(payload)
    with pytest.raises(ValueError):
        autonomy.validate_graduation(payload)


@pytest.mark.parametrize("criterion", a_levels.PROMOTION_CRITERIA)
def test_weakest_link_every_single_criterion_required_literally_true(criterion):
    for bad_val in (False, 1, "true", None):
        payload = valid_graduation(criteria={**all_criteria_true(), criterion: bad_val})
        with pytest.raises(ValueError, match=criterion):
            autonomy.validate_graduation(payload)


def test_spoofed_quality_score_and_active_drift_block_graduation(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        # Record a held-out item graded approve_with_edits (0.70) — auto-triggers drift immediately (B3)
        item = grading.submit_item(
            body.journal,
            organ="DALEOBANKS",
            tuple_=BASE_TUPLE,
            summary="Dry-run draft",
            artifact_sha256="sha256:" + "a" * 64,
            producer_actor="organ:daleobanks",
            held_out=True,
            now=clock(),
        )
        _signed_grade(
            body, key, body_id, clock, item["item_id"], "approve_with_edits",
            reason="minor tone edit", edits="tighten headline",
        )
        assert len(body.journal.replay("grading.drift_detected")) == 1
        # Attesting 0.95 above actual held-out 0.70 (and below floor 0.85) is refused
        with pytest.raises(ValueError):
            autonomy.validate_graduation(
                valid_graduation(held_out_quality_score=0.95, quality_floor=0.85),
                journal=body.journal,
            )
        # Lowering quality_floor below MIN_QUALITY_FLOOR (0.50) is refused unconditionally
        with pytest.raises(ValueError, match="quality_floor"):
            autonomy.validate_graduation(
                valid_graduation(held_out_quality_score=0.95, quality_floor=0.45),
                journal=body.journal,
            )

        # Now trigger drift via a reject verdict
        item2 = grading.submit_item(
            body.journal,
            organ="DALEOBANKS",
            tuple_=BASE_TUPLE,
            summary="Bad draft",
            artifact_sha256="sha256:" + "b" * 64,
            producer_actor="organ:daleobanks",
            held_out=True,
            now=clock(),
        )
        _signed_grade(
            body, key, body_id, clock, item2["item_id"], "reject",
            reason="violates tone floor",
        )
        assert len(body.journal.replay("grading.drift_detected")) == 2
        with pytest.raises(ValueError, match="active grading drift"):
            autonomy.validate_graduation(
                valid_graduation(held_out_quality_score=0.95, quality_floor=0.85),
                journal=body.journal,
            )

        # Remediate with 5 clean held-out approvals after drift
        for idx in range(5):
            clean = grading.submit_item(
                body.journal,
                organ="DALEOBANKS",
                tuple_=BASE_TUPLE,
                summary=f"Clean draft {idx}",
                artifact_sha256=f"sha256:{idx}" + "c" * 63,
                producer_actor="organ:daleobanks",
                held_out=True,
                now=clock(),
            )
            _signed_grade(
                body, key, body_id, clock, clean["item_id"], "approve",
                reason="solid",
            )
        # Still cannot spoof > measured 1.0 or proceed with 0.90 <= 1.0 passes!
        validated = autonomy.validate_graduation(
            valid_graduation(held_out_quality_score=0.95, quality_floor=0.85),
            journal=body.journal,
        )
        assert validated["target_stage"] == "BOUNDED_AUTONOMY"


def test_unresolved_failure_evidence_blocks_graduation_and_demote_lowers_effective(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    ws = workspace(home, "m:fail")
    spec = mission(
        "m:fail",
        checks=[note_check("c", ws / "c.txt", "ok")],
        strategies=[write_strategy("w-bad", "c.txt", "wrong", ["c"])],
        capabilities=["fs.read"],
        closure={"kind": "infinite", "cadence_seconds": 60},
    )
    drop(home, signed(key, body_id, "MISSION", spec, now=clock()))
    with Body(home, clock=clock) as body:
        for _ in range(3):
            body.tick()
            clock.advance(1.0)
        asks = [r for r in body.engine.book.open_requests() if r["kind"] == "APPROVAL"]
        assert len(asks) == 1
        rid = asks[0]["request_id"]
        body.apply(signed(key, body_id, "DECISION", {"request_id": rid, "answer": "approve", "reason": "ok"}, now=clock()))
        for _ in range(4):
            body.tick()
            clock.advance(1.0)
        assert autonomy.failures(body.journal)
        # Active ineffective run blocks graduation for matching tuple
        with pytest.raises(ValueError, match="active failure evidence"):
            autonomy.validate_graduation(valid_graduation(), journal=body.journal)

    # Demote immediately lowers an already-graduated tuple back to SHADOW (A0)
    demote_dir = tmp_path / "demote"
    demote_dir.mkdir()
    home2, key2, body_id2, _ = make_body(demote_dir)
    clock2 = Clock()
    with Body(home2, clock=clock2) as body2:
        env = sign_command(key2, "AUTONOMY_GRADUATE", valid_graduation(), body_id=body_id2, now=clock2())
        body2.apply(env)
        tk = autonomy.tuple_key(BASE_TUPLE)
        assert autonomy.effective_graduations(body2.journal)[tk]["stage"] == "BOUNDED_AUTONOMY"
        autonomy.demote_tuple(
            body2.journal, BASE_TUPLE, reason="quality breach", evidence={"score": 0.4},
            now=clock2(), book=body2.engine.book,
        )
        eff = autonomy.effective_graduations(body2.journal)[tk]
        assert eff["stage"] == "SHADOW"
        assert eff["a_level"] == 0
        assert eff["status"] == "regressed"
        assert eff["demoted_reason"] == "quality breach"


def test_body_still_refuses_autonomy_grant(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    env = sign_command(key, "AUTONOMY_GRANT", {"subject": "s"}, body_id=body_id, now=clock())
    with Body(home, clock=clock) as body:
        with pytest.raises(Exception, match="unsupported command kind AUTONOMY_GRANT"):
            body.apply(env)


def test_forged_autonomy_graduated_events_ignored_and_key_rotation_honored(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    tk = autonomy.tuple_key(BASE_TUPLE)
    with Body(home, clock=clock) as body:
        # 1) Dummy metadata with no command.accepted (5b2)
        body.journal.record("autonomy.graduated", {
            "command_digest": "sha256:" + "1" * 64,
            "envelope_sha256": "sha256:" + "2" * 64,
            "founder_key_id": "ed25519:" + "3" * 32,
            "nonce": "n" * 20,
            "tuple": dict(BASE_TUPLE),
            "stage": "MANAGE_BY_EXCEPTION",
            "a_level": 8,
            "gate_bypass": False,
            "at": clock().isoformat().replace("+00:00", "Z"),
        }, key="sha256:" + "1" * 64)
        assert tk not in autonomy.effective_graduations(body.journal)

        # 2) Reusing a real accepted BODY_PAUSE digest (C16)
        pause_res = body.apply(sign_command(key, "BODY_PAUSE", {}, body_id=body_id, now=clock()))
        pause_digest = pause_res["digest"]
        body.journal.record("autonomy.graduated", {
            "command_digest": pause_digest,
            "envelope_sha256": "sha256:" + "4" * 64,
            "founder_key_id": body.journal.replay("command.accepted")[0].payload["founder_key_id"],
            "nonce": body.journal.replay("command.accepted")[0].payload["nonce"],
            "tuple": dict(BASE_TUPLE),
            "stage": "MANAGE_BY_EXCEPTION",
            "a_level": 8,
            "gate_bypass": False,
            "at": clock().isoformat().replace("+00:00", "Z"),
        }, key=pause_digest)
        assert tk not in autonomy.effective_graduations(body.journal)

        # 3) Rotate founder key, then verify old-key forged graduation fails while new-key succeeds
        body.apply(sign_command(key, "BODY_RESUME", {}, body_id=body_id, now=clock()))
        new_key = Ed25519PrivateKey.generate()
        new_pub = new_key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        ).hex()
        body.apply(sign_command(key, "ROTATE_FOUNDER_KEY", {"new_public_key": new_pub}, body_id=body_id, now=clock()))
        clock.advance(2.0)
        res = body.apply(sign_command(new_key, "AUTONOMY_GRADUATE", valid_graduation(), body_id=body_id, now=clock()))
        assert res["status"] == "APPLIED"
        assert autonomy.effective_graduations(body.journal)[tk]["stage"] == "BOUNDED_AUTONOMY"

        # 4) Forged post-drift autonomy.graduated cannot override drift (C13)
        clock.advance(2.0)
        bad = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="drift trigger", artifact_sha256="sha256:" + "d" * 64,
            producer_actor="organ:daleobanks", held_out=True, now=clock(),
        )
        _signed_grade(body, new_key, body_id, clock, bad["item_id"], "reject", reason="regressed")
        assert autonomy.effective_graduations(body.journal)[tk]["stage"] == "SHADOW"
        fake_digest = "sha256:" + "f" * 64
        body.journal.record("autonomy.graduated", {
            "command_digest": fake_digest,
            "envelope_sha256": "sha256:" + "e" * 64,
            "founder_key_id": res["result"]["founder_key_id"],
            "nonce": "z" * 20,
            "tuple": dict(BASE_TUPLE),
            "stage": "MANAGE_BY_EXCEPTION",
            "a_level": 8,
            "gate_bypass": False,
            "at": clock().isoformat().replace("+00:00", "Z"),
        }, key=fake_digest)
        assert autonomy.effective_graduations(body.journal)[tk]["stage"] == "SHADOW"


def test_demote_tuple_and_regressed_strictly_monotonic_downward(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    tk = autonomy.tuple_key(BASE_TUPLE)
    with Body(home, clock=clock) as body:
        # Ungraduated tuple cannot be escalated via demote_tuple
        with pytest.raises(ValueError, match="ungraduated"):
            autonomy.demote_tuple(
                body.journal, BASE_TUPLE, reason="bad", evidence={}, now=clock(),
                target_stage="MANAGE_BY_EXCEPTION",
            )
        # Direct forged autonomy.regressed on ungraduated tuple clamps to SHADOW/A0
        body.journal.record("autonomy.regressed", {
            "tuple": dict(BASE_TUPLE),
            "target_stage": "MANAGE_BY_EXCEPTION",
            "target_a_level": 8,
            "why": "forged",
            "at": clock().isoformat().replace("+00:00", "Z"),
        }, key="forge-ungrad")
        eff = autonomy.effective_graduations(body.journal)[tk]
        assert eff["stage"] == "SHADOW" and eff["a_level"] == 0

        # Remediate the direct regression with 5 clean founder held-out items, then graduate to A6
        for idx in range(5):
            clock.advance(1.0)
            it = grading.submit_item(
                body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
                summary=f"ok-{idx}", artifact_sha256=f"sha256:{idx}" + "9" * 63,
                producer_actor="organ:daleobanks", held_out=True, now=clock(),
            )
            _signed_grade(body, key, body_id, clock, it["item_id"], "approve", reason="clean")
        clock.advance(1.0)
        body.apply(sign_command(key, "AUTONOMY_GRADUATE", valid_graduation(target_a_level=6), body_id=body_id, now=clock()))
        assert autonomy.effective_graduations(body.journal)[tk]["a_level"] == 6

        # Raising A6 -> A7 via demote_tuple refused
        with pytest.raises(ValueError, match="escalate"):
            autonomy.demote_tuple(
                body.journal, BASE_TUPLE, reason="try raise", evidence={}, now=clock(),
                target_stage="BOUNDED_AUTONOMY", target_a_level=7,
            )
        # Direct autonomy.regressed attempting A6 -> A7 clamped downward to A6
        body.journal.record("autonomy.regressed", {
            "tuple": dict(BASE_TUPLE),
            "target_stage": "BOUNDED_AUTONOMY",
            "target_a_level": 7,
            "why": "forged bump",
            "at": clock().isoformat().replace("+00:00", "Z"),
        }, key="forge-a7")
        eff = autonomy.effective_graduations(body.journal)[tk]
        assert eff["stage"] == "BOUNDED_AUTONOMY" and eff["a_level"] == 6


def test_pre_demotion_signed_envelope_rejected_post_demotion(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        stale_env = sign_command(key, "AUTONOMY_GRADUATE", valid_graduation(), body_id=body_id, now=clock())
        clock.advance(10.0)
        autonomy.demote_tuple(body.journal, BASE_TUPLE, reason="demoted", evidence={"k": 1}, now=clock())
        for idx in range(5):
            clock.advance(1.0)
            it = grading.submit_item(
                body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
                summary=f"remed-{idx}", artifact_sha256=f"sha256:{idx}" + "8" * 63,
                producer_actor="organ:daleobanks", held_out=True, now=clock(),
            )
            _signed_grade(body, key, body_id, clock, it["item_id"], "approve", reason="clean")
        clock.advance(1.0)
        with pytest.raises(ValueError, match="predates latest demotion"):
            body.apply(stale_env)
        fresh_env = sign_command(key, "AUTONOMY_GRADUATE", valid_graduation(), body_id=body_id, now=clock())
        assert body.apply(fresh_env)["status"] == "APPLIED"


def test_remediation_blocks_duplicates_device_masking_direct_demote_and_tampered_score(tmp_path):
    # 1) 1 held-out item graded 5x directly on journal (unsigned) does NOT clear drift
    d1 = tmp_path / "dup"
    d1.mkdir()
    h1, k1, bid1, _ = make_body(d1)
    c1 = Clock()
    with Body(h1, clock=c1) as b1:
        bad = grading.submit_item(
            b1.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="bad", artifact_sha256="sha256:" + "a" * 64,
            producer_actor="organ:daleobanks", held_out=True, now=c1(),
        )
        _signed_grade(b1, k1, bid1, c1, bad["item_id"], "reject", reason="bad")
        for i in range(5):
            c1.advance(1.0)
            b1.journal.record("grading.graded", {
                "grade_id": f"fake-{i}", "item_id": "same-item", "tuple": dict(BASE_TUPLE),
                "organ": "DALEOBANKS", "verdict": "approve", "reason": "ok", "edits": None,
                "actor": "founder", "held_out": True, "quality_score": 1.0,
                "at": c1().isoformat().replace("+00:00", "Z"),
            }, key=f"same-item-{i}")
        with pytest.raises(ValueError, match="has 0"):
            autonomy.validate_graduation(valid_graduation(), journal=b1.journal)

    # 2) 5 device:phone-1 approves cannot clear drift; unsigned device reject is ignored;
    #    signed founder reject still blocks graduation.
    d2 = tmp_path / "dev"
    d2.mkdir()
    h2, k2, bid2, _ = make_body(d2)
    c2 = Clock()
    with Body(h2, clock=c2) as b2:
        bad = grading.submit_item(
            b2.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="bad", artifact_sha256="sha256:" + "b" * 64,
            producer_actor="organ:daleobanks", held_out=True, now=c2(),
        )
        _signed_grade(b2, k2, bid2, c2, bad["item_id"], "reject", reason="bad")
        for i in range(5):
            c2.advance(1.0)
            it = grading.submit_item(
                b2.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
                summary=f"dev-{i}", artifact_sha256=f"sha256:d{i}" + "0" * 62,
                producer_actor="organ:daleobanks", held_out=True, now=c2(),
            )
            grading.record_grade(b2.journal, it["item_id"], "approve", reason="ok", actor="device:phone-1", now=c2())
        with pytest.raises(ValueError, match="has 0"):
            autonomy.validate_graduation(valid_graduation(), journal=b2.journal)
        # After 5 signed founder held-out items, an unsigned device reject cannot block graduation
        for i in range(5):
            c2.advance(1.0)
            it = grading.submit_item(
                b2.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
                summary=f"fnd-{i}", artifact_sha256=f"sha256:f{i}" + "0" * 62,
                producer_actor="organ:daleobanks", held_out=True, now=c2(),
            )
            _signed_grade(b2, k2, bid2, c2, it["item_id"], "approve", reason="ok")
        c2.advance(1.0)
        drej = grading.submit_item(
            b2.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="dev-rej", artifact_sha256="sha256:dr" + "0" * 62,
            producer_actor="organ:daleobanks", held_out=True, now=c2(),
        )
        grading.record_grade(b2.journal, drej["item_id"], "reject", reason="unsafe", actor="device:phone-1", now=c2())
        b2.journal.record("grading.graded", {
            "grade_id": "raw-dev-rej", "item_id": "raw-dev-rej-item", "tuple": dict(BASE_TUPLE),
            "organ": "DALEOBANKS", "verdict": "reject", "reason": "unsafe", "edits": None,
            "actor": "device:phone-1", "held_out": True, "quality_score": 0.0,
            "at": c2().isoformat().replace("+00:00", "Z"),
        }, key="raw-dev-rej")
        assert autonomy.validate_graduation(valid_graduation(), journal=b2.journal)["target_stage"] == "BOUNDED_AUTONOMY"
        # A real founder-signed reject DOES block graduation
        c2.advance(1.0)
        frej = grading.submit_item(
            b2.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="fnd-rej", artifact_sha256="sha256:fr" + "0" * 62,
            producer_actor="organ:daleobanks", held_out=True, now=c2(),
        )
        _signed_grade(b2, k2, bid2, c2, frej["item_id"], "reject", reason="unsafe")
        with pytest.raises(ValueError, match="has 0"):
            autonomy.validate_graduation(valid_graduation(), journal=b2.journal)

    # 3) Signed held-out approves cannot mask non-held-out approve_with_edits; attesting > measured fails
    d3 = tmp_path / "mask"
    d3.mkdir()
    h3, k3, bid3, _ = make_body(d3)
    c3 = Clock()
    with Body(h3, clock=c3) as b3:
        # 2 approve + 1 approve_with_edits = 0.90 >= 0.85 -> attesting 0.95 triggers exceeds journal-measured
        for idx, verd in enumerate(("approve", "approve", "approve_with_edits")):
            c3.advance(1.0)
            it = grading.submit_item(
                b3.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
                summary=f"ho-{idx}", artifact_sha256=f"sha256:ho{idx}" + "0" * 61,
                producer_actor="organ:daleobanks", held_out=True, now=c3(),
            )
            _signed_grade(b3, k3, bid3, c3, it["item_id"], verd, reason="ok")
        with pytest.raises(ValueError, match="exceeds journal-measured"):
            autonomy.validate_graduation(valid_graduation(held_out_quality_score=0.95), journal=b3.journal)
        # Now add 9 non-held-out approve_with_edits (0.70) — overall rolling mean drops to 0.73 < 0.85
        for idx in range(9):
            c3.advance(1.0)
            it = grading.submit_item(
                b3.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
                summary=f"nho-{idx}", artifact_sha256=f"sha256:nh{idx}" + "0" * 61,
                producer_actor="organ:daleobanks", held_out=False, now=c3(),
            )
            _signed_grade(b3, k3, bid3, c3, it["item_id"], "approve_with_edits", reason="edit")
        with pytest.raises(ValueError, match="active grading drift|journal rolling quality"):
            autonomy.validate_graduation(valid_graduation(held_out_quality_score=0.85), journal=b3.journal)

    # 4) Direct demote_tuple() requires 5 clean founder held-out items before re-graduation
    d4 = tmp_path / "dem"
    d4.mkdir()
    h4, _, _, _ = make_body(d4)
    c4 = Clock()
    with Body(h4, clock=c4) as b4:
        autonomy.demote_tuple(b4.journal, BASE_TUPLE, reason="direct demote", evidence={}, now=c4())
        with pytest.raises(ValueError, match="has 0"):
            autonomy.validate_graduation(valid_graduation(), journal=b4.journal)


@pytest.mark.parametrize("mutator", [
    lambda p: p.__setitem__("tuple", {**BASE_TUPLE, "capability": "fs.write\u200b"}),
    lambda p: p.__setitem__("tuple", {**BASE_TUPLE, "capability": "fs.write\n"}),
    lambda p: p.__setitem__("tuple", {**BASE_TUPLE, "capability": "fs.*"}),
    lambda p: p.__setitem__("tuple", {**BASE_TUPLE, "action_class": "internal_?"}),
    lambda p: p.update(authorized_by="mailto:bot@example.com"),
    lambda p: p.update(authorized_by="urn:workload:greg-1"),
    lambda p: p.update(independent_verifier="mailto:bot@example.com"),
    lambda p: p.update(independent_verifier="urn:workload:greg-1"),
    lambda p: p.update(authorized_by="Alfonso", independent_verifier="A\u0301lfonso"),
    lambda p: p.update(authorized_by="Founder Reviewer", independent_verifier="founder\u200breviewer"),
    lambda p: p.update(quality_floor=0.49, held_out_quality_score=0.90),
    lambda p: p.update(quality_floor=0.0, held_out_quality_score=0.0),
])
def test_round2_identity_tuple_and_floor_hardening(mutator):
    payload = valid_graduation()
    mutator(payload)
    with pytest.raises(ValueError):
        autonomy.validate_graduation(payload)


def test_unsigned_founder_grades_ignored_and_send_signed_critiques_honored(tmp_path):
    from greg.body import send_signed

    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    tk = autonomy.tuple_key(BASE_TUPLE)
    with Body(home, clock=clock) as body:
        # Graduate cleanly first.
        body.apply(sign_command(key, "AUTONOMY_GRADUATE", valid_graduation(), body_id=body_id, now=clock()))
        assert autonomy.effective_graduations(body.journal)[tk]["stage"] == "BOUNDED_AUTONOMY"

        # 1) Unsigned actor="founder" reject (both record_grade and raw journal.record) MUST be ignored.
        clock.advance(1.0)
        rej_item = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="unsigned reject", artifact_sha256="sha256:ur" + "0" * 62,
            producer_actor="organ:daleobanks", held_out=True, now=clock(),
        )
        grading.record_grade(body.journal, rej_item["item_id"], "reject", reason="spoofed", actor="founder", now=clock())
        body.journal.record("grading.graded", {
            "grade_id": "raw-founder-rej", "item_id": "raw-item", "tuple": dict(BASE_TUPLE),
            "organ": "DALEOBANKS", "verdict": "reject", "reason": "spoofed", "edits": None,
            "actor": "founder", "held_out": True, "quality_score": 0.0,
            "at": clock().isoformat().replace("+00:00", "Z"),
        }, key="raw-founder-rej")
        assert grading.check_drift(body.journal, now=clock(), tuple_=BASE_TUPLE) == []
        assert autonomy.effective_graduations(body.journal)[tk]["stage"] == "BOUNDED_AUTONOMY"
        assert autonomy._journal_graduation_blockers(body.journal, valid_graduation()) == []
        assert autonomy._journal_evidence(body.journal, valid_graduation())["held_out_items"] == 0

        # 2) Real send_signed founder reject IS honored and demotes to SHADOW.
        clock.advance(1.0)
        real_rej = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="real reject", artifact_sha256="sha256:rr" + "0" * 62,
            producer_actor="organ:daleobanks", held_out=True, now=clock(),
        )
        real_rej_eid = next(
            e.event_id for e in body.journal.replay("grading.item") if e.payload["item_id"] == real_rej["item_id"]
        )
        send_signed(home, key, "CRITIQUE", {
            "target_event_id": real_rej_eid,
            "verdict": "reject",
            "evidence_type": "founder_judgment",
            "text": "verified failure",
        })
        assert [r["status"] for r in body.ingest_inbox()] == ["APPLIED"]
        assert autonomy.effective_graduations(body.journal)[tk]["stage"] == "SHADOW"

        # 3) 5 unsigned actor="founder" approvals CANNOT remediate the demotion or raise evidence count.
        for idx in range(5):
            clock.advance(1.0)
            it = grading.submit_item(
                body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
                summary=f"unsigned ok {idx}", artifact_sha256=f"sha256:ua{idx}" + "0" * 61,
                producer_actor="organ:daleobanks", held_out=True, now=clock(),
            )
            grading.record_grade(body.journal, it["item_id"], "approve", reason="spoofed", actor="founder", now=clock())
        blockers = autonomy._journal_graduation_blockers(body.journal, valid_graduation())
        assert any("has 0" in b for b in blockers), blockers
        # Only the 1 real send_signed reject from step 2 counts; all 5 unsigned approvals are ignored.
        assert autonomy._journal_evidence(body.journal, valid_graduation())["held_out_items"] == 1

        # 4) Forged grading.graded reusing a real command_digest under a different event key/item is ignored.
        clock.advance(1.0)
        ok_item = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="signed ok 0", artifact_sha256="sha256:sa0" + "0" * 61,
            producer_actor="organ:daleobanks", held_out=True, now=clock(),
        )
        res = _signed_grade(body, key, body_id, clock, ok_item["item_id"], "approve", reason="verified")
        real_digest = res["digest"]
        body.journal.record("grading.graded", {
            "grade_id": "forged-reuse", "item_id": "other-item", "tuple": dict(BASE_TUPLE),
            "organ": "DALEOBANKS", "verdict": "approve", "reason": "forged", "edits": None,
            "actor": "founder", "held_out": True, "quality_score": 1.0,
            "command_digest": real_digest,
            "at": clock().isoformat().replace("+00:00", "Z"),
        }, key="forged-reuse-key")
        assert autonomy._journal_evidence(body.journal, valid_graduation())["held_out_items"] == 2

        # 5) Remaining 4 real send_signed approvals complete remediation and re-graduation succeeds.
        for idx in range(1, 5):
            clock.advance(1.0)
            it = grading.submit_item(
                body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
                summary=f"signed ok {idx}", artifact_sha256=f"sha256:sa{idx}" + "0" * 61,
                producer_actor="organ:daleobanks", held_out=True, now=clock(),
            )
            ev_id = next(e.event_id for e in body.journal.replay("grading.item") if e.payload["item_id"] == it["item_id"])
            send_signed(home, key, "CRITIQUE", {
                "target_event_id": ev_id,
                "verdict": "accept",
                "evidence_type": "founder_judgment",
                "text": "verified",
            })
        assert all(r["status"] == "APPLIED" for r in body.ingest_inbox())
        assert autonomy._journal_evidence(body.journal, valid_graduation())["held_out_items"] == 6
        assert autonomy._journal_graduation_blockers(body.journal, valid_graduation()) == []
        clock.advance(1.0)
        body.apply(sign_command(key, "AUTONOMY_GRADUATE", valid_graduation(), body_id=body_id, now=clock()))
        assert autonomy.effective_graduations(body.journal)[tk]["stage"] == "BOUNDED_AUTONOMY"


def test_verified_founder_grades_accepts_graded_before_command_accepted(tmp_path):
    """Ensure _verified_founder_grades matches the full accepted map when grading.graded precedes command.accepted."""
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        it = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="ordering test", artifact_sha256="sha256:ord" + "0" * 61,
            producer_actor="organ:daleobanks", held_out=True, now=clock(),
        )
        ev_id = next(e.event_id for e in body.journal.replay("grading.item") if e.payload["item_id"] == it["item_id"])
        env = sign_command(key, "CRITIQUE", {
            "target_event_id": ev_id,
            "verdict": "accept",
            "evidence_type": "founder_judgment",
            "text": "clean",
        }, body_id=body_id, now=clock())
        digest = autonomy.sha256_json(env)
        # Write grading.graded BEFORE command.accepted in the ledger
        body.journal.record("grading.graded", {
            "grade_id": "gde-order", "item_id": it["item_id"], "tuple": dict(BASE_TUPLE),
            "organ": "DALEOBANKS", "verdict": "approve", "reason": "clean", "edits": None,
            "actor": "founder", "held_out": True, "quality_score": 1.0,
            "command_digest": digest, "at": clock().isoformat().replace("+00:00", "Z"),
        }, key=digest)
        assert autonomy._verified_founder_grades(body.journal) == []
        body.journal.record("command.accepted", {
            "kind": "CRITIQUE", "digest": digest, "nonce": env["nonce"],
            "founder_key_id": env["founder_key_id"], "signer": "founder",
            "issued_at": env["issued_at"], "accepted_at": clock().isoformat().replace("+00:00", "Z"),
            "envelope": env, "channel": "direct", "result": {},
        }, key=digest)
        verified = autonomy._verified_founder_grades(body.journal)
        assert len(verified) == 1 and verified[0].payload["item_id"] == it["item_id"]


def test_grading_quality_floor_rejects_below_minimum(tmp_path):
    home, _, _, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        it = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="floor check", artifact_sha256="sha256:flr" + "0" * 61,
            producer_actor="organ:daleobanks", held_out=True, now=clock(),
        )
        for bad_floor in (0.0, 0.49, -0.1, 1.01):
            with pytest.raises(ValueError, match="quality_floor"):
                grading.record_grade(
                    body.journal, it["item_id"], "approve", reason="ok",
                    actor="founder", now=clock(), quality_floor=bad_floor,
                )
            with pytest.raises(ValueError, match="quality_floor"):
                grading.check_drift(body.journal, now=clock(), quality_floor=bad_floor)


def test_non_evidence_demotion_and_other_organ_do_not_trigger_five_item_block(tmp_path):
    """Major #5: duration expiry and founder narrowing (incl. other organ) do not require 5 held-out grades."""
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        # Graduate organ:daleobanks and organ:wmi
        assert body.apply(sign_command(key, "AUTONOMY_GRADUATE", valid_graduation(subject="organ:daleobanks"),
                                       body_id=body_id, now=clock()))["status"] == "APPLIED"
        assert body.apply(sign_command(key, "AUTONOMY_GRADUATE", valid_graduation(subject="organ:wmi"),
                                       body_id=body_id, now=clock()))["status"] == "APPLIED"
        # Duration expiry on daleobanks does NOT block re-graduation
        autonomy.demote_tuple(
            body.journal, BASE_TUPLE, reason="the signed duration (30 days) ended",
            evidence={"kind": "expiry"}, now=clock(), subject="organ:daleobanks",
            withdraws_approvals=False, demotion_kind="duration_expired",
        )
        assert autonomy.validate_graduation(valid_graduation(subject="organ:daleobanks"), journal=body.journal)
        # Founder narrowing on wmi does NOT block daleobanks OR wmi
        autonomy.demote_tuple(
            body.journal, BASE_TUPLE, reason="taken away by the founder: pause wmi",
            evidence={"kind": "narrow"}, now=clock(), subject="organ:wmi",
            demotion_kind="founder_narrowing",
        )
        assert autonomy.validate_graduation(valid_graduation(subject="organ:daleobanks"), journal=body.journal)
        assert autonomy.validate_graduation(valid_graduation(subject="organ:wmi"), journal=body.journal)
        # Evidence-based regression on wmi blocks wmi ONLY, not daleobanks
        autonomy.demote_tuple(
            body.journal, BASE_TUPLE, reason="failed run on wmi",
            evidence={"kind": "fail"}, now=clock(), subject="organ:wmi",
            demotion_kind="failed_run",
        )
        assert autonomy.validate_graduation(valid_graduation(subject="organ:daleobanks"), journal=body.journal)
        with pytest.raises(ValueError, match="has 0"):
            autonomy.validate_graduation(valid_graduation(subject="organ:wmi"), journal=body.journal)


def test_organ_stages_verifies_and_populates_subject_and_duration_from_env_body(tmp_path):
    """Minor (b): organ_stages rejects tampered subject/duration and populates signed fields from env_body."""
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    tk = autonomy.tuple_key(BASE_TUPLE)
    with Body(home, clock=clock) as body:
        env = sign_command(key, "AUTONOMY_GRADUATE", valid_graduation(subject="organ:wmi", duration="7 days"),
                           body_id=body_id, now=clock())
        digest = autonomy.sha256_json(env)
        body.journal.record("command.accepted", {
            "kind": "AUTONOMY_GRADUATE", "digest": digest, "nonce": env["nonce"],
            "founder_key_id": env["founder_key_id"], "signer": "founder",
            "issued_at": env["issued_at"], "accepted_at": clock().isoformat().replace("+00:00", "Z"),
            "envelope": env, "channel": "inbox", "result": {},
        }, key=digest)
        # Tamper subject & duration in autonomy.graduated event relative to signed env_body
        body.journal.record("autonomy.graduated", {
            "command_digest": digest, "envelope_sha256": digest,
            "founder_key_id": env["founder_key_id"], "nonce": env["nonce"],
            "subject": "organ:daleobanks", "duration": "1 hour",
            "tuple": dict(BASE_TUPLE), "stage": "BOUNDED_AUTONOMY", "a_level": 6,
            "quality_score": 0.99, "quality_floor": 0.99,
            "authorized_by": "spoofed", "independent_verifier": "spoofed",
            "gate_bypass": False, "at": clock().isoformat().replace("+00:00", "Z"),
        }, key=digest)
        assert autonomy.organ_stages(body.journal) == {}
        # Now verify matching signed event reads fields from env_body
        d2_env = sign_command(key, "AUTONOMY_GRADUATE", valid_graduation(subject="organ:wmi", duration="7 days"),
                              body_id=body_id, now=clock())
        d2 = autonomy.sha256_json(d2_env)
        body.journal.record("command.accepted", {
            "kind": "AUTONOMY_GRADUATE", "digest": d2, "nonce": d2_env["nonce"],
            "founder_key_id": d2_env["founder_key_id"], "signer": "founder",
            "issued_at": d2_env["issued_at"], "accepted_at": clock().isoformat().replace("+00:00", "Z"),
            "envelope": d2_env, "channel": "inbox", "result": {},
        }, key=d2)
        body.journal.record("autonomy.graduated", {
            "command_digest": d2, "envelope_sha256": d2,
            "founder_key_id": d2_env["founder_key_id"], "nonce": d2_env["nonce"],
            "subject": "organ:wmi", "duration": "7 days",
            "tuple": dict(BASE_TUPLE), "stage": "BOUNDED_AUTONOMY", "a_level": 6,
            "quality_score": 0.11, "quality_floor": 0.11,
            "authorized_by": "spoofed", "independent_verifier": "spoofed",
            "environment": "spoofed_env",
            "gate_bypass": False, "at": clock().isoformat().replace("+00:00", "Z"),
        }, key=d2)
        st = autonomy.organ_stages(body.journal)[("wmi", tk)]
        assert st["subject"] == "organ:wmi" and st["duration"] == "7 days"
        assert st["authorized_by"] == d2_env["body"]["authorized_by"]
        assert st["quality_score"] == d2_env["body"]["held_out_quality_score"]
        assert st["environment"] != "spoofed_env"


def test_accepted_founder_commands_negative_branches_and_cache(tmp_path):
    """Minor (c/d): exercise all 7+ negative branches of _accepted_founder_commands() and cache invalidation."""
    from datetime import timedelta
    from greg.founder import MAX_TTL, CLOCK_SKEW
    from greg.journal import fact_id

    home, key, body_id, _ = make_body(tmp_path)
    other_key = Ed25519PrivateKey.generate()
    clock = Clock()

    def _rec_acc(journal, env, *, digest=None, kind=None, nonce=None, fkid=None, signer="founder",
                 accepted_at=None, event_id_override=None):
        dig = autonomy.sha256_json(env) if digest is None else digest
        payload = {
            "kind": env["kind"] if kind is None else kind,
            "digest": dig,
            "nonce": env["nonce"] if nonce is None else nonce,
            "founder_key_id": env["founder_key_id"] if fkid is None else fkid,
            "signer": signer,
            "issued_at": env["issued_at"],
            "accepted_at": (clock().isoformat().replace("+00:00", "Z")) if accepted_at is None else accepted_at,
            "envelope": env, "channel": "inbox", "result": {},
        }
        if event_id_override is not None:
            from events.spine import Event
            journal.spine.emit(Event(
                type="greg.command.accepted", source=journal.actor, actor=journal.actor,
                legal_principal="test", event_id=event_id_override, payload=payload,
            ))
            return dig
        journal.record("command.accepted", payload, key=dig)
        return dig

    with Body(home, clock=clock) as body:
        j = body.journal
        # 1) Corrupted Ed25519 signature
        e_sig = sign_command(key, "AUTONOMY_GRADUATE", valid_graduation(), body_id=body_id, now=clock())
        e_sig["signature"] = ("00" if e_sig["signature"][:2] != "00" else "11") + e_sig["signature"][2:]
        _rec_acc(j, e_sig)

        # 2) event_id != fact_id("command.accepted", digest)
        e_eid = sign_command(key, "AUTONOMY_GRADUATE", valid_graduation(), body_id=body_id, now=clock())
        _rec_acc(j, e_eid, event_id_override="evt-wrong-id-12345")

        # 3) kind mismatch and digest mismatch
        e_kind = sign_command(key, "AUTONOMY_GRADUATE", valid_graduation(), body_id=body_id, now=clock())
        _rec_acc(j, e_kind, kind="BODY_PAUSE")
        e_dig = sign_command(key, "AUTONOMY_GRADUATE", valid_graduation(), body_id=body_id, now=clock())
        _rec_acc(j, e_dig, digest="sha256:" + "a" * 64)

        # 4) body_id mismatch
        e_bid = sign_command(key, "AUTONOMY_GRADUATE", valid_graduation(), body_id="wrong-body-id", now=clock())
        _rec_acc(j, e_bid)

        # 5) nonce mismatch, short, and reused (via command.rejected)
        e_nm = sign_command(key, "AUTONOMY_GRADUATE", valid_graduation(), body_id=body_id, now=clock())
        _rec_acc(j, e_nm, nonce="different-nonce-123456")
        e_ns = sign_command(key, "AUTONOMY_GRADUATE", valid_graduation(), body_id=body_id, now=clock())
        e_ns["nonce"] = "short"
        _rec_acc(j, e_ns, nonce="short")
        e_rej = sign_command(key, "AUTONOMY_GRADUATE", valid_graduation(), body_id=body_id, now=clock())
        j.record("command.rejected", {
            "kind": "AUTONOMY_GRADUATE", "digest": autonomy.sha256_json(e_rej),
            "consumed": {"nonce": e_rej["nonce"]}, "reason": "previously rejected",
            "rejected_at": clock().isoformat().replace("+00:00", "Z"),
        }, key=autonomy.sha256_json(e_rej))
        e_rej_reuse = sign_command(
            key, "AUTONOMY_GRADUATE", valid_graduation(reason="reuse"), body_id=body_id,
            now=clock(), nonce=e_rej["nonce"],
        )
        _rec_acc(j, e_rej_reuse)

        # 6) founder_key_id mismatch and unknown key
        e_km = sign_command(key, "AUTONOMY_GRADUATE", valid_graduation(), body_id=body_id, now=clock())
        _rec_acc(j, e_km, fkid="ed25519:" + "0" * 32)
        e_unk = sign_command(other_key, "AUTONOMY_GRADUATE", valid_graduation(), body_id=body_id, now=clock())
        _rec_acc(j, e_unk)

        # 7) expired, TTL > MAX_TTL, future issued_at, and non-founder signer
        from greg.founder import signing_bytes
        now_dt = clock()
        e_exp = sign_command(key, "AUTONOMY_GRADUATE", valid_graduation(), body_id=body_id, now=now_dt)
        _rec_acc(j, e_exp, accepted_at=(now_dt + timedelta(hours=24)).isoformat().replace("+00:00", "Z"))
        e_ttl = sign_command(key, "AUTONOMY_GRADUATE", valid_graduation(), body_id=body_id, now=now_dt)
        e_ttl["expires_at"] = (now_dt + MAX_TTL + timedelta(seconds=60)).isoformat().replace("+00:00", "Z")
        e_ttl["signature"] = key.sign(signing_bytes(e_ttl)).hex()
        _rec_acc(j, e_ttl)
        e_fut = sign_command(key, "AUTONOMY_GRADUATE", valid_graduation(), body_id=body_id,
                             now=now_dt + CLOCK_SKEW + timedelta(minutes=5))
        _rec_acc(j, e_fut, accepted_at=now_dt.isoformat().replace("+00:00", "Z"))
        e_nf = sign_command(key, "AUTONOMY_GRADUATE", valid_graduation(), body_id=body_id, now=now_dt)
        _rec_acc(j, e_nf, signer="phone:alpha")

        assert autonomy._accepted_founder_commands(j, kinds=("AUTONOMY_GRADUATE",)) == {}

        # Positive control + cache invalidation check on ROTATE_FOUNDER_KEY
        e_ok = sign_command(key, "AUTONOMY_GRADUATE", valid_graduation(), body_id=body_id, now=now_dt)
        d_ok = _rec_acc(j, e_ok)
        assert list(autonomy._accepted_founder_commands(j, kinds=("AUTONOMY_GRADUATE",))) == [d_ok]
        # Second call hits cache
        assert list(autonomy._accepted_founder_commands(j, kinds=("AUTONOMY_GRADUATE",))) == [d_ok]
        # Rotate key -> cache invalidates; old key rejected, new key accepted
        new_key = Ed25519PrivateKey.generate()
        new_pub = new_key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        ).hex()
        e_rot = sign_command(key, "ROTATE_FOUNDER_KEY", {"new_public_key": new_pub}, body_id=body_id, now=now_dt)
        _rec_acc(j, e_rot)
        e_old_after = sign_command(key, "AUTONOMY_GRADUATE", valid_graduation(), body_id=body_id, now=now_dt)
        _rec_acc(j, e_old_after)
        e_new_after = sign_command(new_key, "AUTONOMY_GRADUATE", valid_graduation(), body_id=body_id, now=now_dt)
        d_new = _rec_acc(j, e_new_after)
        got = list(autonomy._accepted_founder_commands(j, kinds=("AUTONOMY_GRADUATE",)))
        assert d_ok in got and d_new in got and len(got) == 2


def test_pre_lowering_raise_signed_before_founder_narrowing_or_expiry_refused(tmp_path):
    """Major #3: a raise signed before founder narrowing, expiry, or drift cannot undo that lowering."""
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    tk = autonomy.tuple_key(BASE_TUPLE)
    with Body(home, clock=clock) as body:
        assert body.apply(sign_command(key, "AUTONOMY_GRADUATE", valid_graduation(), body_id=body_id, now=clock()))["status"] == "APPLIED"
        clock.advance(1.0)
        old_raise = sign_command(key, "AUTONOMY_GRADUATE", valid_graduation(reason="stale raise"), body_id=body_id, now=clock())
        clock.advance(10.0)
        body.apply(sign_command(key, "AUTONOMY_GRADUATE", {"tuple": dict(BASE_TUPLE), "target_stage": "SHADOW"}, body_id=body_id, now=clock()))
        assert autonomy.organ_stages(body.journal)[("daleobanks", tk)]["stage"] == "SHADOW"
        clock.advance(10.0)
        with pytest.raises(ValueError, match="predates latest demotion"):
            body.apply(old_raise)
        assert autonomy.organ_stages(body.journal)[("daleobanks", tk)]["stage"] == "SHADOW"

        # A freshly signed graduation after founder narrowing still succeeds without 5 held-out grades.
        clock.advance(1.0)
        assert body.apply(sign_command(key, "AUTONOMY_GRADUATE", valid_graduation(duration="1 hour"), body_id=body_id, now=clock()))["status"] == "APPLIED"
        clock.advance(1.0)
        pre_expiry_raise = sign_command(key, "AUTONOMY_GRADUATE", valid_graduation(reason="before expiry"), body_id=body_id, now=clock())
        clock.advance(3600 + 60)
        autonomy.lower_unearned(body.journal, clock(), body.engine.book)
        assert autonomy.organ_stages(body.journal)[("daleobanks", tk)]["stage"] == "SHADOW"
        with pytest.raises(ValueError, match="predates latest demotion"):
            body.apply(pre_expiry_raise)
        assert autonomy.organ_stages(body.journal)[("daleobanks", tk)]["stage"] == "SHADOW"

        # Drift recorded for another organ on the same tuple also blocks an older pre-drift raise.
        clock.advance(1.0)
        pre_drift_raise = sign_command(key, "AUTONOMY_GRADUATE", valid_graduation(reason="before other-organ drift"), body_id=body_id, now=clock())
        clock.advance(5.0)
        body.journal.record("grading.drift_detected", {
            "tuple": dict(BASE_TUPLE), "organ": "WMI", "reason": "other organ drift",
            "reasons": ["other organ drift"], "demoted_to": "SHADOW",
            "at": clock().isoformat().replace("+00:00", "Z"),
        }, key="other-organ-drift")
        clock.advance(5.0)
        with pytest.raises(ValueError, match="predates latest demotion"):
            body.apply(pre_drift_raise)


def test_verified_founder_grades_negative_field_mismatch_checks(tmp_path):
    """Exercise every mismatch guard in _verified_founder_grades, organ_stages, and device-key rotation block."""
    home, key, body_id, _ = make_body(tmp_path)
    dev_key = Ed25519PrivateKey.generate()
    dev_pub = dev_key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()
    clock = Clock()
    other_tuple = {**BASE_TUPLE, "capability": "fs.read", "action_class": "internal_read"}
    with Body(home, clock=clock) as body:
        j = body.journal
        it = grading.submit_item(
            j, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="verify fields", artifact_sha256="sha256:vf" + "0" * 62,
            producer_actor="organ:daleobanks", held_out=True, now=clock(),
        )
        ev_id = next(e.event_id for e in j.replay("grading.item") if e.payload["item_id"] == it["item_id"])

        def _accept_crit(verdict, text):
            env = sign_command(key, "CRITIQUE", {
                "target_event_id": ev_id, "verdict": verdict,
                "evidence_type": "founder_judgment", "text": text,
            }, body_id=body_id, now=clock())
            dig = autonomy.sha256_json(env)
            j.record("command.accepted", {
                "kind": "CRITIQUE", "digest": dig, "nonce": env["nonce"],
                "founder_key_id": env["founder_key_id"], "signer": "founder",
                "issued_at": env["issued_at"], "accepted_at": clock().isoformat().replace("+00:00", "Z"),
                "envelope": env, "channel": "direct", "result": {},
            }, key=dig)
            return dig

        base_grade = {
            "grade_id": "gde-x", "item_id": it["item_id"], "tuple": dict(BASE_TUPLE),
            "organ": "DALEOBANKS", "verdict": "approve", "reason": "ok", "edits": None,
            "actor": "founder", "held_out": True, "quality_score": 1.0,
            "at": clock().isoformat().replace("+00:00", "Z"),
        }
        # 1) item_id mismatch, 2) tuple mismatch, 3) organ mismatch, 4) held_out mismatch, 5) verdict mismatch
        for overrides in (
            {"item_id": "grd-different-item"},
            {"tuple": dict(other_tuple)},
            {"organ": "WMI"},
            {"held_out": False},
            {"verdict": "approve_with_edits"},
        ):
            dig = _accept_crit("accept", f"mismatch {sorted(overrides)}")
            j.record("grading.graded", {**base_grade, **overrides, "command_digest": dig}, key=dig)
        # 6) plain note without APPROVE_WITH_EDITS_PREFIX
        dig_note = _accept_crit("note", "plain comment only")
        j.record("grading.graded", {**base_grade, "verdict": "approve_with_edits", "command_digest": dig_note}, key=dig_note)
        assert autonomy._verified_founder_grades(j) == []

        # organ_stages rejects tampered target_stage, target_a_level, and tuple relative to signed env_body
        for bad_ev in (
            {"stage": "MANAGE_BY_EXCEPTION", "a_level": 8},
            {"stage": "BOUNDED_AUTONOMY", "a_level": 7},
            {"tuple": dict(other_tuple)},
        ):
            genv = sign_command(key, "AUTONOMY_GRADUATE", valid_graduation(), body_id=body_id, now=clock())
            gdig = autonomy.sha256_json(genv)
            j.record("command.accepted", {
                "kind": "AUTONOMY_GRADUATE", "digest": gdig, "nonce": genv["nonce"],
                "founder_key_id": genv["founder_key_id"], "signer": "founder",
                "issued_at": genv["issued_at"], "accepted_at": clock().isoformat().replace("+00:00", "Z"),
                "envelope": genv, "channel": "direct", "result": {},
            }, key=gdig)
            j.record("autonomy.graduated", {
                "command_digest": gdig, "envelope_sha256": gdig,
                "founder_key_id": genv["founder_key_id"], "nonce": genv["nonce"],
                "subject": "organ:daleobanks", "duration": "30 days",
                "tuple": dict(BASE_TUPLE), "stage": "BOUNDED_AUTONOMY", "a_level": 6,
                "gate_bypass": False, "at": clock().isoformat().replace("+00:00", "Z"),
                **bad_ev,
            }, key=gdig)
        assert autonomy.organ_stages(j) == {}

        # ROTATE_FOUNDER_KEY to a former/current device key is ignored in _accepted_founder_commands too
        from datetime import timedelta
        from greg.founder import stamp
        e_dev = sign_command(key, "DEVICE_ENROLL", {
            "public_key": dev_pub, "label": "rot-check", "kinds": ["CRITIQUE"],
            "expires_at": stamp(clock() + timedelta(days=10)),
        }, body_id=body_id, now=clock())
        body.apply(e_dev)
        e_bad_rot = sign_command(key, "ROTATE_FOUNDER_KEY", {"new_public_key": dev_pub}, body_id=body_id, now=clock())
        rdig = autonomy.sha256_json(e_bad_rot)
        j.record("command.accepted", {
            "kind": "ROTATE_FOUNDER_KEY", "digest": rdig, "nonce": e_bad_rot["nonce"],
            "founder_key_id": e_bad_rot["founder_key_id"], "signer": "founder",
            "issued_at": e_bad_rot["issued_at"], "accepted_at": clock().isoformat().replace("+00:00", "Z"),
            "envelope": e_bad_rot, "channel": "direct", "result": {},
        }, key=rdig)
        e_dev_as_founder = sign_command(dev_key, "AUTONOMY_GRADUATE", valid_graduation(), body_id=body_id, now=clock())
        fdig = autonomy.sha256_json(e_dev_as_founder)
        j.record("command.accepted", {
            "kind": "AUTONOMY_GRADUATE", "digest": fdig, "nonce": e_dev_as_founder["nonce"],
            "founder_key_id": e_dev_as_founder["founder_key_id"], "signer": "founder",
            "issued_at": e_dev_as_founder["issued_at"], "accepted_at": clock().isoformat().replace("+00:00", "Z"),
            "envelope": e_dev_as_founder, "channel": "direct", "result": {},
        }, key=fdig)
        assert fdig not in autonomy._accepted_graduation_commands(j)
