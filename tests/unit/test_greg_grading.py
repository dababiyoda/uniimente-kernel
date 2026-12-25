"""Founder Grading Desk tests: Journal-only storage, anti-self-grading, critic agreement, drift demotion, and HTTP Console (WO-0009)."""
from __future__ import annotations

from datetime import timedelta
from http.cookiejar import CookieJar
import json
from pathlib import Path
import re
import threading
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener, urlopen

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from autonomy import levels as a_levels
from greg import autonomy, grading
from greg.body import Body, Layout, observe
from greg.console import Console, serve
from greg.founder import sign_command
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


def _grad_payload(**overrides) -> dict:
    payload = {
        "subject": "organ:daleobanks",
        "authorized_by": "Founder Human Reviewer",
        "tuple": dict(BASE_TUPLE),
        "target_stage": "BOUNDED_AUTONOMY",
        "target_a_level": 6,
        "held_out_quality_score": 0.95,
        "quality_floor": 0.85,
        "zero_gate_violations": True,
        "criteria": {name: True for name in a_levels.PROMOTION_CRITERIA},
        "independent_verifier": "External Audit Team",
        "missing_outcome_records": 0,
        "founder_intervention_trend": "declining",
        "duration": "30 days",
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
        text = grading.APPROVE_WITH_EDITS_PREFIX + json.dumps({"reason": reason, "edits": edits})
    else:
        raise AssertionError(f"unexpected verdict {verdict!r}")
    return body.apply(sign_command(key, "CRITIQUE", {
        "target_event_id": item_ev.event_id,
        "verdict": crit_verdict,
        "evidence_type": "founder_judgment",
        "text": text,
    }, body_id=body_id, now=clock()))


def _start_console(home: Path, key):
    console = Console(home, key=key)
    server = serve(console, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    opener = build_opener(HTTPCookieProcessor(CookieJar()))
    opener.open(console.owner_url(port), timeout=30).read()
    return console, server, port, opener


def _req_get(port: int, owner_path: str, path: str, opener, *, host=None, session=True) -> str:
    full = owner_path + path.lstrip("/") if session else path
    headers = {"Host": host} if host else {}
    req = Request(f"http://127.0.0.1:{port}{full}", headers=headers)
    with (opener.open if session else urlopen)(req, timeout=30) as resp:
        return resp.read().decode()


def _req_post(port: int, owner_path: str, path: str, fields: dict, opener, *,
              host=None, origin=None, session=True):
    full = owner_path + path.lstrip("/") if session else path
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    if host:
        headers["Host"] = host
    if origin:
        headers["Origin"] = origin
    req = Request(f"http://127.0.0.1:{port}{full}", data=urlencode(fields).encode(), headers=headers)
    with (opener.open if session else urlopen)(req, timeout=30) as resp:
        return resp.geturl(), resp.read().decode()


def test_journal_only_persistence_and_replay_parity(tmp_path):
    home, _, _, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        item = grading.submit_item(
            body.journal,
            organ="DALEOBANKS",
            tuple_=BASE_TUPLE,
            summary="Dry-run email draft",
            artifact_sha256="sha256:" + "1" * 64,
            producer_actor="organ:daleobanks",
            held_out=True,
            critic_score=0.9,
            critic_verdict="approve",
            critic_actor="Independent Critic",
            now=clock(),
        )
        grading.record_grade(
            body.journal, item["item_id"], "approve", reason="crisp and accurate",
            actor="founder", now=clock(),
        )
        snap1 = grading.desk_snapshot(body.journal)
        head = body.ledger.head
        # Pure read-only snapshot never mutates ledger
        assert grading.desk_snapshot(body.journal) == snap1
        assert body.ledger.head == head

    # Verify NO SQLite or secondary grading files created anywhere in tmp_path
    forbidden_files = [
        p for p in tmp_path.rglob("*")
        if p.is_file() and (p.suffix in (".db", ".sqlite", ".sqlite3") or "grading" in p.name.lower())
    ]
    assert forbidden_files == []

    # Fresh read-only Journal replay reproduces identical snapshot
    with observe(home) as reader:
        snap2 = grading.desk_snapshot(reader)
    assert snap2 == snap1


def test_anti_self_grading_blocks_producer_critic_uniimente_homoglyph_and_uri(tmp_path):
    home, _, _, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        # Critic cannot match producer at submit_item
        with pytest.raises(ValueError, match="critic_actor"):
            grading.submit_item(
                body.journal,
                organ="WMI",
                tuple_=BASE_TUPLE,
                summary="Draft",
                artifact_sha256="sha256:" + "2" * 64,
                producer_actor="agent-alpha",
                critic_score=0.99,
                critic_verdict="approve",
                critic_actor="Agent\u200b Alpha",
                now=clock(),
            )
        item = grading.submit_item(
            body.journal,
            organ="WMI",
            tuple_=BASE_TUPLE,
            summary="Draft",
            artifact_sha256="sha256:" + "2" * 64,
            producer_actor="agent-alpha",
            now=clock(),
        )
        # Critic cannot match producer via record_critic_score
        with pytest.raises(ValueError, match="critic_actor"):
            grading.record_critic_score(
                body.journal, item["item_id"],
                critic_verdict="approve", critic_score=0.9, critic_actor="AGENT-ALPHA", now=clock(),
            )
        # Record independent critic score
        grading.record_critic_score(
            body.journal, item["item_id"],
            critic_verdict="approve", critic_score=0.9, critic_actor="External Critic", now=clock(),
        )
        # Neither producer, nor critic, nor uniimente/homoglyph, nor URI may record founder grade
        for bad_actor in (
            "agent-alpha",
            "Agent-Alpha",
            "External Critic",
            "uniimente",
            "U.N.I.I.M.E.N.T.E\u200b Kernel",
            "spiffe://uniimente.internal/greg",
            "   ",
        ):
            with pytest.raises(ValueError):
                grading.record_grade(
                    body.journal, item["item_id"], "approve", reason="ok", actor=bad_actor, now=clock(),
                )
        # Non-empty reason required on reject
        with pytest.raises(ValueError, match="reason"):
            grading.record_grade(
                body.journal, item["item_id"], "reject", reason="   ", actor="founder", now=clock(),
            )
        # Valid founder grade sets deterministic quality_score strictly from verdict
        g = grading.record_grade(
            body.journal, item["item_id"], "approve_with_edits",
            reason="needs shorter intro", edits={"line1": "shorter"}, actor="founder", now=clock(),
        )
        assert g["quality_score"] == grading.VERDICT_SCORES["approve_with_edits"] == 0.7


def test_critic_agreement_held_out_only_and_monotonic_calibration(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        # 3 non-held-out items where critic agrees perfectly (excluded by default!)
        for idx in range(3):
            it = grading.submit_item(
                body.journal, organ="RAILSCOUT", tuple_=BASE_TUPLE,
                summary=f"train {idx}", artifact_sha256=f"sha256:t{idx}" + "0" * 60,
                producer_actor="organ:railscout", held_out=False,
                critic_score=0.95, critic_verdict="approve", critic_actor="Quality Critic", now=clock(),
            )
            _signed_grade(body, key, body_id, clock, it["item_id"], "approve")

        assert grading.critic_agreement(body.journal, organ="RAILSCOUT")["paired"] == 0
        assert grading.critic_agreement(body.journal, organ="RAILSCOUT", held_out_only=False)["paired"] == 3

        # 5 held-out items: 4 agree, 1 false approve (critic approve, founder reject)
        for idx in range(4):
            it = grading.submit_item(
                body.journal, organ="RAILSCOUT", tuple_=BASE_TUPLE,
                summary=f"ho-ok {idx}", artifact_sha256=f"sha256:h{idx}" + "0" * 60,
                producer_actor="organ:railscout", held_out=True,
                critic_score=0.9, critic_verdict="approve", critic_actor="Quality Critic", now=clock(),
            )
            _signed_grade(body, key, body_id, clock, it["item_id"], "approve")
        bad = grading.submit_item(
            body.journal, organ="RAILSCOUT", tuple_=BASE_TUPLE,
            summary="ho-bad", artifact_sha256="sha256:hb" + "0" * 60,
            producer_actor="organ:railscout", held_out=True,
            critic_score=0.99, critic_verdict="approve", critic_actor="Quality Critic", now=clock(),
        )
        _signed_grade(body, key, body_id, clock, bad["item_id"], "reject", reason="hallucinated metric")

        agree = grading.critic_agreement(body.journal, organ="RAILSCOUT", held_out_only=True)
        assert agree["paired"] == 5
        assert agree["agreed"] == 4
        assert agree["agreement_rate"] == 0.8
        assert agree["false_approves"] == 1
        assert agree["false_rejects"] == 0
        assert agree["ready_for_calibration"] is False

        # Monotonic floor NEVER drops below default_floor (0.85), tightens on false approve
        cal = grading.calibrate_floor(body.journal, "RAILSCOUT", default_floor=0.85, min_samples=5)
        assert cal["calibrated"] is True
        assert cal["calibrated_floor"] >= 0.85
        assert cal["calibrated_floor"] == 0.95


def test_drift_demotes_instantly_and_withdraws_standing_approval(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    ws = workspace(home, "m:stand")
    spec = mission(
        "m:stand",
        checks=[note_check("c", ws / "c.txt", "ok")],
        strategies=[write_strategy("w1", "c.txt", "draft", ["c"])],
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
        body.engine.book.rebuild()
        assert rid not in body.engine.book.withdrawn
        assert body.engine.book.missions["m:stand"].approved_scopes

        # Graduate the tuple to BOUNDED_AUTONOMY (A6)
        body.apply(sign_command(key, "AUTONOMY_GRADUATE", _grad_payload(), body_id=body_id, now=clock()))
        tk = autonomy.tuple_key(BASE_TUPLE)
        assert autonomy.effective_graduations(body.journal)[tk]["stage"] == "BOUNDED_AUTONOMY"

        # Now reject a grading item for the same tuple -> instant drift + demotion + withdrawal
        it = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="regressed output", artifact_sha256="sha256:" + "9" * 64,
            producer_actor="organ:daleobanks", held_out=True,
            critic_score=0.95, critic_verdict="approve", critic_actor="Quality Critic", now=clock(),
        )
        _signed_grade(body, key, body_id, clock, it["item_id"], "reject", reason="bad output")
        assert len(body.journal.replay("grading.drift_detected")) == 1
        eff = autonomy.effective_graduations(body.journal)[tk]
        assert eff["stage"] == "SHADOW" and eff["a_level"] == 0
        assert rid in body.engine.book.withdrawn
        assert not body.engine.book.missions["m:stand"].approved_scopes


def test_drift_triggers_on_rolling_quality_and_critic_disagreement(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        # Case 1: approve_with_edits (0.70 < 0.85) auto-triggers drift immediately via signed CRITIQUE
        it = grading.submit_item(
            body.journal, organ="PUMPSTATION", tuple_=BASE_TUPLE,
            summary="edit 0", artifact_sha256="sha256:e0" + "0" * 62,
            producer_actor="organ:pumpstation", held_out=True,
            critic_score=0.7, critic_verdict="approve_with_edits", critic_actor="Critic", now=clock(),
        )
        _signed_grade(body, key, body_id, clock, it["item_id"], "approve_with_edits")
        auto_alerts = [e.payload for e in body.journal.replay("grading.drift_detected")]
        assert len(auto_alerts) == 1
        assert "rolling quality" in auto_alerts[0]["reason"]
        # Subsequent explicit check_drift() is idempotent (no duplicate alert)
        assert grading.check_drift(body.journal, now=clock(), organ="PUMPSTATION") == []

    # Case 2: rolling quality is 1.0 (all founder approves), but critic predicted reject on all 5 held-out items
    disagree_dir = tmp_path / "disagree"
    disagree_dir.mkdir()
    home2, key2, body_id2, _ = make_body(disagree_dir)
    clock2 = Clock()
    with Body(home2, clock=clock2) as body2:
        for idx in range(5):
            it = grading.submit_item(
                body2.journal, organ="RESEARCHIN", tuple_=BASE_TUPLE,
                summary=f"ok {idx}", artifact_sha256=f"sha256:d{idx}" + "0" * 60,
                producer_actor="organ:researchin", held_out=True,
                critic_score=0.1, critic_verdict="reject", critic_actor="Critic", now=clock2(),
            )
            _signed_grade(body2, key2, body_id2, clock2, it["item_id"], "approve")
        auto_alerts2 = [e.payload for e in body2.journal.replay("grading.drift_detected")]
        assert len(auto_alerts2) == 1
        assert "critic agreement" in auto_alerts2[0]["reason"]
        assert grading.check_drift(body2.journal, now=clock2(), organ="RESEARCHIN") == []


def test_apply_signed_critique_preserves_device_principal_and_handles_notes(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    dev_key = Ed25519PrivateKey.generate()
    pub_hex = dev_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    ).hex()
    expires = (clock() + timedelta(days=30)).isoformat().replace("+00:00", "Z")
    drop(home, sign_command(key, "DEVICE_ENROLL", {
        "public_key": pub_hex, "label": "phone-1", "kinds": ["CRITIQUE"], "expires_at": expires,
    }, body_id=body_id, now=clock()))
    with Body(home, clock=clock) as body:
        outcomes = body.ingest_inbox()
        assert outcomes and outcomes[0]["status"] == "APPLIED", outcomes
        item = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="Item for device critique", artifact_sha256="sha256:" + "5" * 64,
            producer_actor="organ:daleobanks", now=clock(),
        )
        ev_id = body.journal.replay("grading.item")[0].event_id
        # Plain note is ignored (does not write grading.graded)
        body.apply(sign_command(dev_key, "CRITIQUE", {
            "target_event_id": ev_id, "verdict": "note",
            "evidence_type": "founder_judgment", "text": "just reading this later",
        }, body_id=body_id, now=clock()))
        assert body.journal.replay("grading.graded") == []
        # Malformed approve_with_edits note fails closed
        with pytest.raises(ValueError, match="malformed"):
            body.apply(sign_command(dev_key, "CRITIQUE", {
                "target_event_id": ev_id, "verdict": "note",
                "evidence_type": "founder_judgment", "text": "approve_with_edits: {not-json",
            }, body_id=body_id, now=clock()))
        # Valid approve_with_edits critique records truthful principal "device:phone-1"
        body.apply(sign_command(dev_key, "CRITIQUE", {
            "target_event_id": ev_id, "verdict": "note",
            "evidence_type": "founder_judgment",
            "text": 'approve_with_edits: {"reason": "minor trim", "edits": "cut paragraph 2"}',
        }, body_id=body_id, now=clock()))
        graded = body.journal.replay("grading.graded")
        assert len(graded) == 1
        assert graded[0].payload["actor"] == "device:phone-1"
        assert graded[0].payload["verdict"] == "approve_with_edits"
        assert graded[0].payload["quality_score"] == 0.7


def test_console_grading_desk_routes_xss_security_and_end_to_end_tick(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    xss = "<script>alert('xss')</script>"
    with Body(home, clock=clock) as body:
        item = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary=f"Review {xss}", artifact_sha256="sha256:" + "a" * 64,
            producer_actor="organ:daleobanks", held_out=True,
            critic_score=0.95, critic_verdict="approve", critic_actor="Quality Critic", now=clock(),
        )
        item2 = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="Second item", artifact_sha256="sha256:" + "b" * 64,
            producer_actor="organ:daleobanks", held_out=True, now=clock(),
        )
        item3 = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="Third item", artifact_sha256="sha256:" + "c" * 64,
            producer_actor="organ:daleobanks", held_out=True, now=clock(),
        )

    console, server, port, opener = _start_console(home, key)
    try:
        # Nav link present on main console page
        mc_page = _req_get(port, console.owner_path, "/", opener)
        assert "/grading" in mc_page

        # GET /grading escapes XSS and shows pending items
        desk_html = _req_get(port, console.owner_path, "/grading", opener)
        assert "&lt;script&gt;alert" in desk_html
        assert "<script>alert" not in desk_html
        assert item["item_id"] in desk_html

        # GET /api/grading returns JSON snapshot
        snap = json.loads(_req_get(port, console.owner_path, "/api/grading", opener))
        assert snap["summary"]["pending"] == 3
        assert snap["quality_floor"] == 0.85

        # CSRF / foreign Origin / foreign Host / missing session refused (403)
        for call in (
            lambda: _req_get(port, console.owner_path, "/grading", opener, host="evil.example"),
            lambda: _req_get(port, console.owner_path, "/api/grading", opener, session=False),
            lambda: _req_post(port, console.owner_path, "/grading/grade",
                              {"csrf": console.csrf, "item_id": item["item_id"], "verdict": "approve"},
                              opener, host="evil.example"),
            lambda: _req_post(port, console.owner_path, "/grading/grade",
                              {"csrf": console.csrf, "item_id": item["item_id"], "verdict": "approve"},
                              opener, origin="https://evil.example"),
            lambda: _req_post(port, console.owner_path, "/grading/grade",
                              {"csrf": "forged", "item_id": item["item_id"], "verdict": "approve"}, opener),
            lambda: _req_post(port, console.owner_path, "/grading/grade",
                              {"csrf": console.csrf, "item_id": item["item_id"], "verdict": "approve"},
                              opener, session=False),
            lambda: _req_post(port, console.owner_path, "/grading/graduate",
                              {"csrf": "forged", "payload_json": json.dumps(_grad_payload())}, opener),
        ):
            with pytest.raises(HTTPError) as err:
                call()
            assert err.value.code == 403

        # Reject without reason -> 400
        with pytest.raises(HTTPError) as err:
            _req_post(port, console.owner_path, "/grading/grade", {
                "csrf": console.csrf, "item_id": item["item_id"], "verdict": "reject", "reason": "  ",
            }, opener)
        assert err.value.code == 400

        # Unknown item_id -> 400
        with pytest.raises(HTTPError) as err:
            _req_post(port, console.owner_path, "/grading/grade", {
                "csrf": console.csrf, "item_id": "grd-missing", "verdict": "approve",
            }, opener)
        assert err.value.code == 400

        # Invalid graduation payload (A9) -> 400
        with pytest.raises(HTTPError) as err:
            _req_post(port, console.owner_path, "/grading/graduate", {
                "csrf": console.csrf,
                "payload_json": json.dumps(_grad_payload(target_a_level=9, target_stage="MANAGE_BY_EXCEPTION")),
            }, opener)
        assert err.value.code == 400

        # Valid POST /grading/graduate drops signed AUTONOMY_GRADUATE envelope into inbox
        _req_post(port, console.owner_path, "/grading/graduate", {
            "csrf": console.csrf, "payload_json": json.dumps(_grad_payload()),
        }, opener)
        assert len(list(Layout(home).inbox.glob("*-autonomy_graduate-*.json"))) == 1

        # Valid approve, approve_with_edits, and reject POST /grading/grade drop signed CRITIQUE envelopes
        _req_post(port, console.owner_path, "/grading/grade", {
            "csrf": console.csrf, "item_id": item["item_id"], "verdict": "approve", "reason": "looks great",
        }, opener)
        _req_post(port, console.owner_path, "/grading/grade", {
            "csrf": console.csrf, "item_id": item2["item_id"], "verdict": "approve_with_edits",
            "reason": "tone tweak", "edits": "shorten opening",
        }, opener)
        _req_post(port, console.owner_path, "/grading/grade", {
            "csrf": console.csrf, "item_id": item3["item_id"], "verdict": "reject", "reason": "wrong claim",
        }, opener)
        assert len(list(Layout(home).inbox.glob("*-critique-*.json"))) == 3
    finally:
        server.shutdown()
        server.server_close()

    # Body.tick() ingests all 4 signed envelopes: graduation -> approve -> approve_with_edits -> reject (drift demotion!)
    with Body(home, clock=clock) as body:
        res = body.tick()
        assert all(c["status"] == "APPLIED" for c in res["commands"])
        assert len(body.journal.replay("autonomy.graduated")) == 1
        graded = body.journal.replay("grading.graded")
        assert [g.payload["verdict"] for g in graded] == ["approve", "approve_with_edits", "reject"]
        assert len(body.journal.replay("grading.drift_detected")) == 1
        tk = autonomy.tuple_key(BASE_TUPLE)
        assert autonomy.effective_graduations(body.journal)[tk]["stage"] == "SHADOW"
        assert autonomy.effective_graduations(body.journal)[tk]["a_level"] == 0

    # Read-only console without key returns 403 on POSTs
    ro_console, ro_server, ro_port, ro_opener = _start_console(home, key=None)
    try:
        assert _req_get(ro_port, ro_console.owner_path, "/grading", ro_opener)
        for path, fields in (
            ("/grading/grade", {"csrf": ro_console.csrf, "item_id": item["item_id"], "verdict": "approve"}),
            ("/grading/graduate", {"csrf": ro_console.csrf, "payload_json": json.dumps(_grad_payload())}),
        ):
            with pytest.raises(HTTPError) as err:
                _req_post(ro_port, ro_console.owner_path, path, fields, ro_opener)
            assert err.value.code == 403
    finally:
        ro_server.shutdown()
        ro_server.server_close()


def test_immutable_first_grade_and_command_digest_crash_recovery(tmp_path):
    home, _, _, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        it = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="one item", artifact_sha256="sha256:" + "1" * 64,
            producer_actor="organ:daleobanks", held_out=True, now=clock(),
        )
        it2 = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="second item", artifact_sha256="sha256:" + "2" * 64,
            producer_actor="organ:daleobanks", held_out=True, now=clock(),
        )
        first = grading.record_grade(
            body.journal, it["item_id"], "approve", reason="initial",
            actor="founder", now=clock(), command_digest="sha256:" + "a" * 64,
        )
        # Crash-recovery retry with same command_digest at a LATER clock tick returns stored payload
        clock.advance(120.0)
        replayed = grading.record_grade(
            body.journal, it["item_id"], "approve", reason="retry",
            actor="founder", now=clock(), command_digest="sha256:" + "a" * 64,
        )
        assert replayed == first
        # Re-grading same item with a different digest or None is refused
        with pytest.raises(ValueError, match="already been graded"):
            grading.record_grade(
                body.journal, it["item_id"], "reject", reason="changed mind",
                actor="founder", now=clock(), command_digest="sha256:" + "b" * 64,
            )
        with pytest.raises(ValueError, match="already been graded"):
            grading.record_grade(
                body.journal, it["item_id"], "approve", reason="second",
                actor="founder", now=clock(),
            )
        # Cross-item command_digest reuse refused
        with pytest.raises(ValueError, match="different item"):
            grading.record_grade(
                body.journal, it2["item_id"], "approve", reason="hijack",
                actor="founder", now=clock(), command_digest="sha256:" + "a" * 64,
            )


def test_retroactive_critic_score_refused_and_post_grade_ignored(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        it = grading.submit_item(
            body.journal, organ="WMI", tuple_=BASE_TUPLE,
            summary="false approve", artifact_sha256="sha256:" + "3" * 64,
            producer_actor="organ:wmi", held_out=True,
            critic_score=0.99, critic_verdict="approve", critic_actor="Critic", now=clock(),
        )
        _signed_grade(body, key, body_id, clock, it["item_id"], "reject", reason="wrong")
        assert grading.critic_agreement(body.journal, organ="WMI")["false_approves"] == 1
        with pytest.raises(ValueError, match="after item .* is graded"):
            grading.record_critic_score(
                body.journal, it["item_id"],
                critic_verdict="reject", critic_score=0.0, critic_actor="Critic", now=clock(),
            )
        # Direct journal injection of post-grade critic score is still ignored by critic_agreement
        body.journal.record("grading.critic_scored", {
            "score_id": "late-crt", "item_id": it["item_id"], "organ": "WMI",
            "tuple": dict(BASE_TUPLE), "critic_verdict": "reject", "critic_score": 0.0,
            "critic_actor": "Critic", "at": clock().isoformat().replace("+00:00", "Z"),
        }, key="late-crt")
        agree = grading.critic_agreement(body.journal, organ="WMI")
        assert agree["false_approves"] == 1
        assert agree["agreed"] == 0


def test_recovery_after_false_approve_remediation_and_regraduation(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    tk = autonomy.tuple_key(BASE_TUPLE)
    with Body(home, clock=clock) as body:
        body.apply(sign_command(key, "AUTONOMY_GRADUATE", _grad_payload(), body_id=body_id, now=clock()))
        assert autonomy.effective_graduations(body.journal)[tk]["stage"] == "BOUNDED_AUTONOMY"
        clock.advance(1.0)
        bad = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="false approve", artifact_sha256="sha256:fa" + "0" * 62,
            producer_actor="organ:daleobanks", held_out=True,
            critic_score=0.95, critic_verdict="approve", critic_actor="Critic", now=clock(),
        )
        _signed_grade(body, key, body_id, clock, bad["item_id"], "reject", reason="bad")
        assert autonomy.effective_graduations(body.journal)[tk]["stage"] == "SHADOW"

        # 5 clean founder held-out remediations (critic agrees)
        for i in range(5):
            clock.advance(1.0)
            it = grading.submit_item(
                body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
                summary=f"remed {i}", artifact_sha256=f"sha256:r{i}" + "0" * 62,
                producer_actor="organ:daleobanks", held_out=True,
                critic_score=0.95, critic_verdict="approve", critic_actor="Critic", now=clock(),
            )
            _signed_grade(body, key, body_id, clock, it["item_id"], "approve", reason="good")
        clock.advance(1.0)
        body.apply(sign_command(key, "AUTONOMY_GRADUATE", _grad_payload(), body_id=body_id, now=clock()))
        assert autonomy.effective_graduations(body.journal)[tk]["stage"] == "BOUNDED_AUTONOMY"

        # 1 new clean agreed held-out item MUST stay BOUNDED_AUTONOMY (no permanent drift loop!)
        clock.advance(1.0)
        nxt = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="post-regrad clean", artifact_sha256="sha256:ok" + "0" * 62,
            producer_actor="organ:daleobanks", held_out=True,
            critic_score=0.95, critic_verdict="approve", critic_actor="Critic", now=clock(),
        )
        _signed_grade(body, key, body_id, clock, nxt["item_id"], "approve", reason="great")
        assert grading.check_drift(body.journal, now=clock(), tuple_=BASE_TUPLE) == []
        assert autonomy.effective_graduations(body.journal)[tk]["stage"] == "BOUNDED_AUTONOMY"


def test_invalid_grading_critique_leaves_zero_critique_recorded(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="atomic item", artifact_sha256="sha256:" + "4" * 64,
            producer_actor="founder", now=clock(),
        )
        self_eid = body.journal.replay("grading.item")[0].event_id
        grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="other item", artifact_sha256="sha256:" + "5" * 64,
            producer_actor="organ:daleobanks", now=clock(),
        )
        other_eid = body.journal.replay("grading.item")[1].event_id

        bad_cases = [
            # Malformed approve_with_edits JSON
            {"target_event_id": other_eid, "verdict": "note", "evidence_type": "founder_judgment",
             "text": "approve_with_edits: {bad"},
            # Oversized approve_with_edits JSON
            {"target_event_id": other_eid, "verdict": "note", "evidence_type": "founder_judgment",
             "text": grading.APPROVE_WITH_EDITS_PREFIX + json.dumps({"edits": "x" * (grading.MAX_EDIT_TEXT_LEN + 50)})},
            # NaN in approve_with_edits JSON
            {"target_event_id": other_eid, "verdict": "note", "evidence_type": "founder_judgment",
             "text": 'approve_with_edits: {"reason": "ok", "edits": {"v": NaN}}'},
            # Unknown evidence_type refused
            {"target_event_id": other_eid, "verdict": "accept", "evidence_type": "bogus", "text": "looks good"},
        ]
        for payload in bad_cases:
            with pytest.raises(ValueError):
                body.apply(sign_command(key, "CRITIQUE", payload, body_id=body_id, now=clock()))
        # Non-founder delegated caller still cannot grade an item whose producer matches its principal
        with pytest.raises(ValueError, match="producer"):
            grading.validate_signed_critique(
                body.journal, target_event_id=other_eid, verdict="accept",
                evidence_type="founder_judgment", text="self", principal="organ:daleobanks",
            )
        assert len(body.journal.replay("critique.recorded")) == 0
        assert len(body.journal.replay("grading.graded")) == 0

        # Valid accept succeeds, then duplicate non-reject CRITIQUE leaves critique.recorded delta == 0
        body.apply(sign_command(key, "CRITIQUE", {
            "target_event_id": other_eid, "verdict": "accept",
            "evidence_type": "founder_judgment", "text": "good",
        }, body_id=body_id, now=clock()))
        assert len(body.journal.replay("critique.recorded")) == 1
        with pytest.raises(ValueError, match="already been graded"):
            body.apply(sign_command(key, "CRITIQUE", {
                "target_event_id": other_eid, "verdict": "accept",
                "evidence_type": "founder_judgment", "text": "duplicate accept",
            }, body_id=body_id, now=clock()))
        assert len(body.journal.replay("critique.recorded")) == 1
        # A founder-signed reject is always accepted even after a prior approve (Must-fix #2)
        body.apply(sign_command(key, "CRITIQUE", {
            "target_event_id": other_eid, "verdict": "reject",
            "evidence_type": "founder_judgment", "text": "founder veto",
        }, body_id=body_id, now=clock()))
        assert len(body.journal.replay("critique.recorded")) == 2


def test_nfkd_combining_marks_and_uri_anti_self_grading(tmp_path):
    home, _, _, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        it = grading.submit_item(
            body.journal, organ="WMI", tuple_=BASE_TUPLE,
            summary="homoglyph test", artifact_sha256="sha256:" + "6" * 64,
            producer_actor="agent-alpha", now=clock(),
        )
        for bad_actor in (
            "a\u0301gent-alpha",
            "agent-alpha\u0300",
            "\u0227gent-alpha",
            "mailto:reviewer@example.com",
            "urn:workload:greg-1",
        ):
            with pytest.raises(ValueError):
                grading.record_grade(
                    body.journal, it["item_id"], "approve", reason="ok", actor=bad_actor, now=clock(),
                )


def test_device_grades_excluded_from_positive_metrics_and_reject_still_drifts(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    tk = autonomy.tuple_key(BASE_TUPLE)
    with Body(home, clock=clock) as body:
        body.apply(sign_command(key, "AUTONOMY_GRADUATE", _grad_payload(), body_id=body_id, now=clock()))
        for i in range(5):
            clock.advance(1.0)
            it = grading.submit_item(
                body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
                summary=f"dev-{i}", artifact_sha256=f"sha256:dv{i}" + "0" * 61,
                producer_actor="organ:daleobanks", held_out=True,
                critic_score=0.95, critic_verdict="approve", critic_actor="Critic", now=clock(),
            )
            grading.record_grade(body.journal, it["item_id"], "approve", actor="device:phone-1", now=clock())
        assert grading.critic_agreement(body.journal, organ="DALEOBANKS")["paired"] == 0
        assert grading.calibrate_floor(body.journal, "DALEOBANKS")["held_out_samples"] == 0
        # Unsigned device reject is ignored (cannot spoof drift or demote a founder graduation)
        clock.advance(1.0)
        rej = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="dev-rej", artifact_sha256="sha256:drj" + "0" * 61,
            producer_actor="organ:daleobanks", held_out=True, now=clock(),
        )
        grading.record_grade(body.journal, rej["item_id"], "reject", reason="unsafe", actor="device:phone-1", now=clock())
        assert body.journal.replay("grading.drift_detected") == []
        assert autonomy.effective_graduations(body.journal)[tk]["stage"] == "BOUNDED_AUTONOMY"
        # A real founder-signed reject triggers drift and demotes immediately to SHADOW
        clock.advance(1.0)
        frej = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="fnd-rej", artifact_sha256="sha256:frj" + "0" * 61,
            producer_actor="organ:daleobanks", held_out=True, now=clock(),
        )
        _signed_grade(body, key, body_id, clock, frej["item_id"], "reject", reason="unsafe")
        assert len(body.journal.replay("grading.drift_detected")) == 1
        assert autonomy.effective_graduations(body.journal)[tk]["stage"] == "SHADOW"


def test_desk_snapshot_organ_filter_and_distinct_graded_count(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    other_tuple = {**BASE_TUPLE, "capability": "fs.read", "action_class": "internal_read"}
    with Body(home, clock=clock) as body:
        body.apply(sign_command(key, "AUTONOMY_GRADUATE", _grad_payload(), body_id=body_id, now=clock()))
        it1 = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="dale item", artifact_sha256="sha256:" + "7" * 64,
            producer_actor="organ:daleobanks", held_out=True, now=clock(),
        )
        grading.submit_item(
            body.journal, organ="WMI", tuple_=other_tuple,
            summary="wmi item", artifact_sha256="sha256:" + "8" * 64,
            producer_actor="organ:wmi", held_out=True, now=clock(),
        )
        # Direct duplicate graded event for same item_id
        for i in range(2):
            body.journal.record("grading.graded", {
                "grade_id": f"dg-{i}", "item_id": it1["item_id"], "tuple": dict(BASE_TUPLE),
                "organ": "DALEOBANKS", "verdict": "approve", "reason": "ok", "edits": None,
                "actor": "founder", "held_out": True, "quality_score": 1.0,
                "at": clock().isoformat().replace("+00:00", "Z"),
            }, key=f"dg-{i}")
        snap_dale = grading.desk_snapshot(body.journal, organ="DALEOBANKS")
        snap_wmi = grading.desk_snapshot(body.journal, organ="WMI")
        assert len(snap_dale["graduations"]) == 1
        assert snap_wmi["graduations"] == []
        assert snap_dale["summary"]["graded"] == 1


def test_console_round2_hardening(tmp_path):
    import http.client

    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        it = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="ok item", artifact_sha256="sha256:c1" + "0" * 62,
            producer_actor="organ:daleobanks", held_out=True, now=clock(),
        )
        it_self = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="self item", artifact_sha256="sha256:c2" + "0" * 62,
            producer_actor="founder", held_out=True, now=clock(),
        )
        it_done = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="already graded", artifact_sha256="sha256:c3" + "0" * 62,
            producer_actor="organ:daleobanks", held_out=True, now=clock(),
        )
        _signed_grade(body, key, body_id, clock, it_done["item_id"], "approve", reason="done")

    console, server, port, opener = _start_console(home, key)
    try:
        desk_html = _req_get(port, console.owner_path, "/grading", opener)
        assert "<select" not in desk_html

        # Console sends Referrer-Policy: same-origin so Chromium sends same-origin Origin (not null)
        resp_hdr = opener.open(f"http://127.0.0.1:{port}{console.owner_path}grading", timeout=10)
        assert resp_hdr.headers.get("Referrer-Policy") == "same-origin"
        resp_hdr.read()

        # Origin: null -> 403
        with pytest.raises(HTTPError) as err:
            _req_post(port, console.owner_path, "/grading/grade", {
                "csrf": console.csrf, "item_id": it["item_id"], "verdict": "approve",
            }, opener, origin="null")
        assert err.value.code == 403

        # Content-Length: abc -> 400 (clean response, no aborted socket)
        from greg.console import OWNER_COOKIE
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        cookie_hdr = f"{OWNER_COOKIE}={console._session}"
        conn.putrequest("POST", console.owner_path + "grading/grade")
        conn.putheader("Host", f"127.0.0.1:{port}")
        conn.putheader("Cookie", cookie_hdr)
        conn.putheader("Content-Length", "abc")
        conn.endheaders()
        resp = conn.getresponse()
        resp.read()
        conn.close()
        assert resp.status == 400

        # JSON-escaped approve_with_edits exceeding grading.MAX_EDIT_TEXT_LEN -> 400
        with pytest.raises(HTTPError) as err:
            _req_post(port, console.owner_path, "/grading/grade", {
                "csrf": console.csrf, "item_id": it["item_id"], "verdict": "approve_with_edits",
                "reason": '"' * 1000, "edits": '"' * 1500,
            }, opener)
        assert err.value.code == 400

        # Unknown item and re-approving already-graded item -> 400
        # (submitter-supplied producer_actor='founder' never blocks the verified founder; see Major #4)
        for bad_id in ("grd-does-not-exist", it_done["item_id"]):
            with pytest.raises(HTTPError) as err:
                _req_post(port, console.owner_path, "/grading/grade", {
                    "csrf": console.csrf, "item_id": bad_id, "verdict": "approve",
                }, opener)
            assert err.value.code == 400
        resp_hdr = opener.open(f"http://127.0.0.1:{port}{console.owner_path}grading", timeout=10)
        assert resp_hdr.headers.get("Referrer-Policy") == "same-origin"
        resp_hdr.read()

        # target_stage conflicting with payload_json -> 400
        with pytest.raises(HTTPError) as err:
            _req_post(port, console.owner_path, "/grading/graduate", {
                "csrf": console.csrf, "target_stage": "SHADOW",
                "payload_json": json.dumps(_grad_payload(target_stage="BOUNDED_AUTONOMY")),
            }, opener)
        assert err.value.code == 400

        assert list(Layout(home).inbox.glob("*.json")) == []

        # Blank target_stage with payload_json succeeds (303 -> redirected GET 200)
        url, _ = _req_post(port, console.owner_path, "/grading/graduate", {
            "csrf": console.csrf, "target_stage": "",
            "payload_json": json.dumps(_grad_payload(target_stage="BOUNDED_AUTONOMY")),
        }, opener)
        assert url.endswith("/grading")
        assert len(list(Layout(home).inbox.glob("*-autonomy_graduate-*.json"))) == 1
    finally:
        server.shutdown()
        server.server_close()


def test_console_same_origin_post_and_approve_then_reject_inbox_race(tmp_path):
    """Must-fix #1/#2 & Major #6: same-origin POST works; approve then reject queued before ingest applies reject."""
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    tk = autonomy.tuple_key(BASE_TUPLE)
    with Body(home, clock=clock) as body:
        res = body.apply(sign_command(key, "AUTONOMY_GRADUATE", _grad_payload(), body_id=body_id, now=clock()))
        assert res["status"] == "APPLIED"
        it = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="race item", artifact_sha256="sha256:rc" + "0" * 62,
            producer_actor="organ:daleobanks", held_out=True, now=clock(),
        )

    console, server, port, opener = _start_console(home, key)
    try:
        origin = f"http://127.0.0.1:{port}"
        url1, _ = _req_post(port, console.owner_path, "/grading/grade", {
            "csrf": console.csrf, "item_id": it["item_id"], "verdict": "approve", "reason": "looks good",
        }, opener, origin=origin)
        assert url1.endswith("/grading")
        url2, _ = _req_post(port, console.owner_path, "/grading/grade", {
            "csrf": console.csrf, "item_id": it["item_id"], "verdict": "reject", "reason": "wait, bad",
        }, opener, origin=origin)
        assert url2.endswith("/grading")
        assert len(list(Layout(home).inbox.glob("*.json"))) == 2
    finally:
        server.shutdown()
        server.server_close()

    with Body(home, clock=clock) as body:
        body.ingest_inbox()
        assert autonomy.effective_graduations(body.journal)[tk]["stage"] == "SHADOW"
        verdicts = [e.payload["verdict"] for e in body.journal.replay(grading.GRADED_EVENT)
                    if e.payload["item_id"] == it["item_id"]]
        assert verdicts == ["approve", "reject"]


def test_founder_signed_reject_overrides_prior_unsigned_or_phone_grade(tmp_path):
    """Must-fix #2: founder-signed reject applies even after unsigned or delegated-key grade; scoring keeps first grade."""
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    tk = autonomy.tuple_key(BASE_TUPLE)
    with Body(home, clock=clock) as body:
        assert body.apply(sign_command(key, "AUTONOMY_GRADUATE", _grad_payload(), body_id=body_id, now=clock()))["status"] == "APPLIED"
        it1 = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="unsigned first", artifact_sha256="sha256:u1" + "0" * 62,
            producer_actor="organ:daleobanks", held_out=True, now=clock(),
        )
        # Unsigned approve
        grading.record_grade(body.journal, it1["item_id"], "approve", reason="unsigned", actor="founder", now=clock())
        assert autonomy.effective_graduations(body.journal)[tk]["stage"] == "BOUNDED_AUTONOMY"
        # Founder-signed reject MUST apply and demote
        _signed_grade(body, key, body_id, clock, it1["item_id"], "reject", reason="founder veto")
        assert autonomy.effective_graduations(body.journal)[tk]["stage"] == "SHADOW"

        # Now test delegated/phone-key approve followed by founder-signed reject
        it2 = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="phone first", artifact_sha256="sha256:p1" + "0" * 62,
            producer_actor="organ:daleobanks", held_out=True, now=clock(),
        )
        grading.record_grade(body.journal, it2["item_id"], "approve", reason="phone ok", actor="phone:alpha", now=clock())
        it2_ev = next(e.event_id for e in body.journal.replay(grading.ITEM_EVENT) if e.payload["item_id"] == it2["item_id"])
        grading.validate_signed_critique(
            body.journal, target_event_id=it2_ev, verdict="reject",
            evidence_type="founder_judgment", text="veto after phone", principal="founder",
        )
        _signed_grade(body, key, body_id, clock, it2["item_id"], "reject", reason="veto after phone")
        verdicts = [e.payload["verdict"] for e in body.journal.replay(grading.GRADED_EVENT)
                    if e.payload["item_id"] == it2["item_id"]]
        assert verdicts == ["approve", "reject"]

        # Console also lets founder submit reject on an already-graded item
        console, server, port, opener = _start_console(home, key)
        try:
            url, _ = _req_post(port, console.owner_path, "/grading/grade", {
                "csrf": console.csrf, "item_id": it2["item_id"], "verdict": "reject", "reason": "double-check veto",
            }, opener)
            assert url.endswith("/grading")
        finally:
            server.shutdown()
            server.server_close()


def test_calibrate_floor_ignores_unsigned_grades_and_desk_tags_verified(tmp_path):
    """Major #3 residual: 5 unsigned actor='founder' grades never calibrate floor."""
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        for i in range(5):
            it = grading.submit_item(
                body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
                summary=f"u-{i}", artifact_sha256=f"sha256:uf{i}" + "0" * 61,
                producer_actor="organ:daleobanks", held_out=True,
                critic_score=0.95, critic_verdict="approve", critic_actor="Quality Critic", now=clock(),
            )
            grading.record_grade(body.journal, it["item_id"], "approve", reason="forged", actor="founder", now=clock())
        cal = grading.calibrate_floor(body.journal, "DALEOBANKS")
        assert cal["calibrated"] is False
        assert cal["held_out_samples"] == 0
        assert cal["calibrated_floor"] == cal["default_floor"] == grading.DEFAULT_QUALITY_FLOOR
        snap = grading.desk_snapshot(body.journal, organ="DALEOBANKS")
        assert len(snap["graded"]) == 5
        assert all(g["verified"] is False for g in snap["graded"])
        # R2-RESIDUAL-1: unsigned grades must never hide items from pending on the Grading Desk.
        unsigned_ids = {g["item_id"] for g in snap["graded"]}
        assert {p["item_id"] for p in snap["pending"]} == unsigned_ids

        # One real signed grade is tagged verified=True and leaves pending; unsigned items stay pending.
        it_real = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="signed", artifact_sha256="sha256:sr" + "0" * 62,
            producer_actor="organ:daleobanks", held_out=True, now=clock(),
        )
        # Also test a forged non-existent command_digest.
        it_forged = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="forged digest", artifact_sha256="sha256:fd" + "0" * 62,
            producer_actor="organ:daleobanks", held_out=True, now=clock(),
        )
        grading.record_grade(
            body.journal, it_forged["item_id"], "approve", reason="forged digest",
            actor="founder", command_digest="sha256:" + "f" * 64, now=clock(),
        )
        _signed_grade(body, key, body_id, clock, it_real["item_id"], "approve")
        snap2 = grading.desk_snapshot(body.journal, organ="DALEOBANKS")
        by_id = {g["item_id"]: g["verified"] for g in snap2["graded"]}
        assert by_id[it_real["item_id"]] is True
        assert by_id[it_forged["item_id"]] is False
        pending_ids2 = {p["item_id"] for p in snap2["pending"]}
        assert it_real["item_id"] not in pending_ids2
        assert it_forged["item_id"] in pending_ids2
        assert unsigned_ids <= pending_ids2

        # Signing a real critique on an unsigned-graded item removes it from pending.
        target_unsigned = next(iter(unsigned_ids))
        _signed_grade(body, key, body_id, clock, target_unsigned, "approve")
        snap3 = grading.desk_snapshot(body.journal, organ="DALEOBANKS")
        assert target_unsigned not in {p["item_id"] for p in snap3["pending"]}


def test_founder_can_approve_founder_named_producer_and_critic(tmp_path):
    """Major #4: principal=='founder' can approve/approve_with_edits items from founder-outreach / founder-critic."""
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        it1 = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="founder-named 1", artifact_sha256="sha256:fn1" + "0" * 61,
            producer_actor="founder-outreach", held_out=True, now=clock(),
        )
        it2 = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="founder-named 2", artifact_sha256="sha256:fn2" + "0" * 61,
            producer_actor="organ:daleobanks",
            critic_score=0.9, critic_verdict="approve", critic_actor="founder-critic",
            held_out=True, now=clock(),
        )
        it1_ev = next(e.event_id for e in body.journal.replay(grading.ITEM_EVENT) if e.payload["item_id"] == it1["item_id"])
        assert grading.validate_signed_critique(
            body.journal, target_event_id=it1_ev, verdict="accept",
            evidence_type="founder_judgment", text="ok", principal="founder",
        )["actor"] == "founder"
        with pytest.raises(ValueError, match="producer"):
            grading.validate_signed_critique(
                body.journal, target_event_id=it1_ev, verdict="accept",
                evidence_type="founder_judgment", text="ok", principal="founder-outreach",
            )
        _signed_grade(body, key, body_id, clock, it1["item_id"], "approve")
        _signed_grade(body, key, body_id, clock, it2["item_id"], "approve_with_edits", reason="trim")
        verdicts = {e.payload["item_id"]: e.payload["verdict"] for e in body.journal.replay(grading.GRADED_EVENT)}
        assert verdicts[it1["item_id"]] == "approve"
        assert verdicts[it2["item_id"]] == "approve_with_edits"


def test_settle_recovers_reject_after_crash_between_command_accepted_and_critique_recorded(tmp_path):
    """Minor (a): accepted reject missing both critique.recorded and grading.graded is recovered by settle()."""
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    tk = autonomy.tuple_key(BASE_TUPLE)
    with Body(home, clock=clock) as body:
        assert body.apply(sign_command(key, "AUTONOMY_GRADUATE", _grad_payload(), body_id=body_id, now=clock()))["status"] == "APPLIED"
        it = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="crash item", artifact_sha256="sha256:cr" + "0" * 62,
            producer_actor="organ:daleobanks", held_out=True, now=clock(),
        )
        ev_id = next(e.event_id for e in body.journal.replay(grading.ITEM_EVENT) if e.payload["item_id"] == it["item_id"])
        env = sign_command(key, "CRITIQUE", {
            "target_event_id": ev_id, "verdict": "reject",
            "evidence_type": "founder_judgment", "text": "crashed before critique.recorded",
        }, body_id=body_id, now=clock())
        digest = autonomy.sha256_json(env)
        body.journal.record("command.accepted", {
            "kind": "CRITIQUE", "digest": digest, "nonce": env["nonce"],
            "founder_key_id": env["founder_key_id"], "signer": "founder",
            "issued_at": env["issued_at"], "accepted_at": clock().isoformat().replace("+00:00", "Z"),
            "envelope": env, "channel": "inbox", "result": {},
        }, key=digest)
        assert body.journal.replay("critique.recorded") == []
        assert body.journal.replay(grading.GRADED_EVENT) == []
        grading.settle(body.journal, now=clock(), book=body.engine.book)
        assert len(body.journal.replay(grading.GRADED_EVENT)) == 1
        assert autonomy.effective_graduations(body.journal)[tk]["stage"] == "SHADOW"


def test_drift_on_one_organ_does_not_block_other_organs_graduation_on_same_tuple(tmp_path):
    """C1 F4: signed reject/drift on organ:wmi must not block organ:daleobanks on the same tuple."""
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    tk = autonomy.tuple_key(BASE_TUPLE)
    with Body(home, clock=clock) as body:
        for i in range(5):
            it_w = grading.submit_item(
                body.journal, organ="WMI", tuple_=BASE_TUPLE,
                summary=f"wmi ok {i}", artifact_sha256=f"sha256:w{i}" + "0" * 61,
                producer_actor="organ:wmi", held_out=True, now=clock(),
            )
            _signed_grade(body, key, body_id, clock, it_w["item_id"], "approve")
            it_d = grading.submit_item(
                body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
                summary=f"daleo ok {i}", artifact_sha256=f"sha256:d{i}" + "0" * 61,
                producer_actor="organ:daleobanks", held_out=True, now=clock(),
            )
            _signed_grade(body, key, body_id, clock, it_d["item_id"], "approve")

        # Pre-reject graduation on both organs succeeds.
        assert body.apply(sign_command(
            key, "AUTONOMY_GRADUATE", _grad_payload(subject="organ:daleobanks"), body_id=body_id, now=clock()
        ))["status"] == "APPLIED"
        assert body.apply(sign_command(
            key, "AUTONOMY_GRADUATE", _grad_payload(subject="organ:wmi"), body_id=body_id, now=clock()
        ))["status"] == "APPLIED"

        # One signed reject on organ:wmi emits subject-scoped autonomy.regressed and demotes ONLY wmi.
        bad_w = grading.submit_item(
            body.journal, organ="WMI", tuple_=BASE_TUPLE,
            summary="wmi bad", artifact_sha256="sha256:wb" + "0" * 62,
            producer_actor="organ:wmi", held_out=True, now=clock(),
        )
        _signed_grade(body, key, body_id, clock, bad_w["item_id"], "reject", reason="wmi defect")
        regressed = body.journal.replay("autonomy.regressed")[-1].payload
        assert regressed.get("subject") == "organ:wmi"
        stages = autonomy.organ_stages(body.journal)
        assert stages[("wmi", tk)]["stage"] == "SHADOW"
        assert stages[("daleobanks", tk)]["stage"] == "BOUNDED_AUTONOMY"

        # organ:wmi cannot re-graduate yet, while organ:daleobanks CAN apply a signed graduation on the same tuple.
        with pytest.raises(ValueError, match="active grading drift"):
            body.apply(sign_command(
                key, "AUTONOMY_GRADUATE", _grad_payload(subject="organ:wmi"), body_id=body_id, now=clock()
            ))
        # A fresh graduation for organ:daleobanks signed AFTER WMI's reject still applies on the same tuple.
        clock.advance(1.0)
        res_d = body.apply(sign_command(
            key, "AUTONOMY_GRADUATE",
            _grad_payload(subject="organ:daleobanks", target_stage="SUPERVISED_CANARY", target_a_level=5),
            body_id=body_id, now=clock(),
        ))
        assert res_d["status"] == "APPLIED"


def test_unverified_or_forged_grade_does_not_block_founder_signed_accept(tmp_path):
    """C1 F7: unsigned actor='founder' or forged command_digest grade cannot DoS-block signed accept/edits."""
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        it1 = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="dos unsigned", artifact_sha256="sha256:du" + "0" * 62,
            producer_actor="organ:daleobanks", held_out=True, now=clock(),
        )
        it2 = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="dos forged digest", artifact_sha256="sha256:df" + "0" * 62,
            producer_actor="organ:daleobanks", held_out=True, now=clock(),
        )
        grading.record_grade(body.journal, it1["item_id"], "approve", reason="unsigned", actor="founder", now=clock())
        grading.record_grade(
            body.journal, it2["item_id"], "approve", reason="forged", actor="founder",
            command_digest="sha256:" + "f" * 64, now=clock(),
        )
        # Console _submit_grade_form accepts both for signing.
        console, server, port, opener = _start_console(home, key)
        try:
            url1, _ = _req_post(port, console.owner_path, "/grading/grade", {
                "csrf": console.csrf, "item_id": it1["item_id"], "verdict": "approve", "reason": "real signed",
            }, opener)
            assert url1.endswith("/grading")
            url2, _ = _req_post(port, console.owner_path, "/grading/grade", {
                "csrf": console.csrf, "item_id": it2["item_id"], "verdict": "approve_with_edits",
                "reason": "trim", "edits": "tighten",
            }, opener)
            assert url2.endswith("/grading")
        finally:
            server.shutdown()
            server.server_close()

        outcomes = body.ingest_inbox()
        assert [r["status"] for r in outcomes] == ["APPLIED", "APPLIED"]
        verified = autonomy._verified_founder_grades(body.journal)
        verified_by_item = {e.payload["item_id"]: e.payload["verdict"] for e in verified}
        assert verified_by_item == {it1["item_id"]: "approve", it2["item_id"]: "approve_with_edits"}

        # Once a REAL founder-signed grade exists, a second signed accept MUST be refused.
        with pytest.raises(ValueError, match="already been graded"):
            _signed_grade(body, key, body_id, clock, it1["item_id"], "approve", reason="duplicate")


def _enroll_device(body, founder_key, device_key, body_id, clock, *, label="test-phone", kinds=("DECISION", "CRITIQUE"), days=30):
    from datetime import timedelta
    from cryptography.hazmat.primitives import serialization
    from greg.founder import stamp

    pub = device_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    ).hex()
    return body.apply(sign_command(founder_key, "DEVICE_ENROLL", {
        "public_key": pub,
        "label": label,
        "kinds": list(kinds),
        "expires_at": stamp(clock() + timedelta(days=days)),
    }, body_id=body_id, now=clock()))


def _item_eid(journal, item_id: str) -> str:
    return next(e.event_id for e in journal.replay(grading.ITEM_EVENT) if e.payload["item_id"] == item_id)


def _setup_standing_approval(home, key, body_id, clock, body, mid="m:phone-std"):
    from tests.greg_fixtures import mission, note_check, signed, workspace, write_strategy

    ws = workspace(home, mid)
    body.apply(signed(key, body_id, "MISSION", mission(
        mid, checks=[note_check("c", ws / "c.txt", "ok")],
        strategies=[write_strategy("w1", "c.txt", "ok", ["c"])],
        capabilities=["fs.read"], closure={"kind": "infinite", "cadence_seconds": 60},
    ), now=clock()))
    for _ in range(3):
        body.tick()
        clock.advance(1)
    [ask] = [r for r in body.engine.book.open_requests() if r["kind"] == "APPROVAL"]
    body.apply(sign_command(key, "DECISION", {
        "request_id": ask["request_id"], "answer": "approve", "reason": "ok",
    }, body_id=body_id, now=clock()))
    body.engine.book.rebuild()
    assert body.engine.book.missions[mid].approved_scopes
    return mid


def test_enrolled_phone_key_reject_lowers_stage_revokes_approval_and_cannot_raise(tmp_path):
    """Must-fix #1: active enrolled device:* CRITIQUE reject lowers stage & revokes approvals; never raises."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from greg.founder import FounderAuthError, key_id
    from cryptography.hazmat.primitives import serialization

    home, key, body_id, _ = make_body(tmp_path)
    phone = Ed25519PrivateKey.generate()
    phone_no_crit = Ed25519PrivateKey.generate()
    clock = Clock()
    tk = autonomy.tuple_key(BASE_TUPLE)

    with Body(home, clock=clock) as body:
        mid = _setup_standing_approval(home, key, body_id, clock, body)
        assert _enroll_device(body, key, phone, body_id, clock)["status"] == "APPLIED"
        assert _enroll_device(body, key, phone_no_crit, body_id, clock, label="dec-only", kinds=("DECISION",))["status"] == "APPLIED"
        assert body.apply(sign_command(key, "AUTONOMY_GRADUATE", _grad_payload(), body_id=body_id, now=clock()))["status"] == "APPLIED"
        assert autonomy.organ_stages(body.journal)[("daleobanks", tk)]["stage"] == "BOUNDED_AUTONOMY"

        # 5 phone-signed approvals NEVER count toward positive metrics, calibration, or evidence count.
        for i in range(5):
            clock.advance(1.0)
            it = grading.submit_item(
                body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
                summary=f"phone ok {i}", artifact_sha256=f"sha256:po{i}" + "0" * 61,
                producer_actor="organ:daleobanks", held_out=True,
                critic_score=0.95, critic_verdict="approve", critic_actor="Quality Critic", now=clock(),
            )
            res = body.apply(sign_command(phone, "CRITIQUE", {
                "target_event_id": _item_eid(body.journal, it["item_id"]),
                "verdict": "accept", "evidence_type": "founder_judgment", "text": "phone ok",
            }, body_id=body_id, now=clock()))
            assert res["status"] == "APPLIED"
        assert grading.critic_agreement(body.journal, organ="DALEOBANKS")["paired"] == 0
        assert grading.calibrate_floor(body.journal, "DALEOBANKS")["held_out_samples"] == 0
        assert autonomy._journal_evidence(body.journal, _grad_payload())["held_out_items"] == 0

        # Unsigned device reject is still ignored.
        unsigned_it = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="unsigned phone", artifact_sha256="sha256:up" + "0" * 62,
            producer_actor="organ:daleobanks", held_out=True, now=clock(),
        )
        grading.record_grade(body.journal, unsigned_it["item_id"], "reject", reason="spoofed", actor="device:test-phone", now=clock())
        assert autonomy.organ_stages(body.journal)[("daleobanks", tk)]["stage"] == "BOUNDED_AUTONOMY"

        # Device without CRITIQUE delegation cannot sign CRITIQUE reject.
        with pytest.raises(FounderAuthError, match="may not sign CRITIQUE"):
            body.apply(sign_command(phone_no_crit, "CRITIQUE", {
                "target_event_id": _item_eid(body.journal, unsigned_it["item_id"]),
                "verdict": "reject", "evidence_type": "founder_judgment", "text": "no crit grant",
            }, body_id=body_id, now=clock()))

        # Enrolled phone-key signed reject (even with producer_actor matching device label!) lowers stage & revokes approval.
        rej_it = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="bad phone item", artifact_sha256="sha256:bp" + "0" * 62,
            producer_actor="device:test-phone", held_out=True, now=clock(),
        )
        r_ph = body.apply(sign_command(phone, "CRITIQUE", {
            "target_event_id": _item_eid(body.journal, rej_it["item_id"]),
            "verdict": "reject", "evidence_type": "founder_judgment", "text": "unsafe output",
        }, body_id=body_id, now=clock()))
        assert r_ph["status"] == "APPLIED"
        assert autonomy.organ_stages(body.journal)[("daleobanks", tk)]["stage"] == "SHADOW"
        body.engine.book.rebuild()
        assert not body.engine.book.missions[mid].approved_scopes
        assert len(body.journal.replay(grading.DRIFT_EVENT)) == 1

        # 5 phone-signed approvals cannot remediate the drift.
        for i in range(5):
            clock.advance(1.0)
            it = grading.submit_item(
                body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
                summary=f"phone rem {i}", artifact_sha256=f"sha256:pr{i}" + "0" * 61,
                producer_actor="organ:daleobanks", held_out=True, now=clock(),
            )
            body.apply(sign_command(phone, "CRITIQUE", {
                "target_event_id": _item_eid(body.journal, it["item_id"]),
                "verdict": "accept", "evidence_type": "founder_judgment", "text": "ok",
            }, body_id=body_id, now=clock()))
        with pytest.raises(ValueError, match="has 0"):
            autonomy.validate_graduation(_grad_payload(), journal=body.journal)

        # Phone reject on an already founder-approved item also succeeds & lowers stage after founder remediation.
        for i in range(5):
            clock.advance(1.0)
            it = grading.submit_item(
                body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
                summary=f"fnd rem {i}", artifact_sha256=f"sha256:fr{i}" + "0" * 61,
                producer_actor="organ:daleobanks", held_out=True, now=clock(),
            )
            _signed_grade(body, key, body_id, clock, it["item_id"], "approve", reason="verified")
        last_item_id = body.journal.replay(grading.ITEM_EVENT)[-1].payload["item_id"]
        clock.advance(1.0)
        assert body.apply(sign_command(key, "AUTONOMY_GRADUATE", _grad_payload(), body_id=body_id, now=clock()))["status"] == "APPLIED"
        assert autonomy.organ_stages(body.journal)[("daleobanks", tk)]["stage"] == "BOUNDED_AUTONOMY"
        clock.advance(1.0)
        body.apply(sign_command(phone, "CRITIQUE", {
            "target_event_id": _item_eid(body.journal, last_item_id),
            "verdict": "reject", "evidence_type": "founder_judgment", "text": "phone veto on approved item",
        }, body_id=body_id, now=clock()))
        assert autonomy.organ_stages(body.journal)[("daleobanks", tk)]["stage"] == "SHADOW"

        # Revoking device and re-enrolling it blocks tokens signed before re-delegation (signed_not_before).
        clock.advance(1.0)
        stale_phone_reject = sign_command(phone, "CRITIQUE", {
            "target_event_id": _item_eid(body.journal, last_item_id),
            "verdict": "reject", "evidence_type": "founder_judgment", "text": "stale before revoke",
        }, body_id=body_id, now=clock())
        phone_kid = key_id(phone.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex())
        clock.advance(5.0)
        body.apply(sign_command(key, "DEVICE_REVOKE", {"device_key_id": phone_kid}, body_id=body_id, now=clock()))
        with pytest.raises(FounderAuthError):
            body.apply(stale_phone_reject)
        clock.advance(5.0)
        assert _enroll_device(body, key, phone, body_id, clock)["status"] == "APPLIED"
        with pytest.raises(FounderAuthError, match="signed before this device key's current delegation"):
            body.apply(stale_phone_reject)
        # Fresh phone reject after re-enrollment works; also cache reflects revoke/re-enroll.
        clock.advance(1.0)
        fresh_rej = body.apply(sign_command(phone, "CRITIQUE", {
            "target_event_id": _item_eid(body.journal, last_item_id),
            "verdict": "reject", "evidence_type": "founder_judgment", "text": "fresh after re-enroll",
        }, body_id=body_id, now=clock()))
        assert fresh_rej["status"] == "APPLIED"
        # Tampered injected command.accepted for stale_phone_reject is rejected by _accepted_founder_commands too.
        sd = autonomy.sha256_json(stale_phone_reject)
        body.journal.record("command.accepted", {
            "kind": "CRITIQUE", "digest": sd, "nonce": stale_phone_reject["nonce"],
            "founder_key_id": stale_phone_reject["founder_key_id"], "signer": "device:test-phone",
            "issued_at": stale_phone_reject["issued_at"], "accepted_at": clock().isoformat().replace("+00:00", "Z"),
            "envelope": stale_phone_reject, "channel": "direct", "result": {},
        }, key=sd)
        assert sd not in autonomy._accepted_founder_commands(body.journal, kinds=("CRITIQUE",), allow_devices=True)


def test_exclude_strategy_precondition_and_settle_never_bricks_on_kept_records(tmp_path):
    """Must-fix #2: exclude_strategy validates before recording; settle() skips broken kept records idempotently."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from greg.tribunal import CritiqueError

    home, key, body_id, _ = make_body(tmp_path)
    phone = Ed25519PrivateKey.generate()
    clock = Clock()
    tk = autonomy.tuple_key(BASE_TUPLE)
    with Body(home, clock=clock) as body:
        assert _enroll_device(body, key, phone, body_id, clock)["status"] == "APPLIED"
        it = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="exclude repro", artifact_sha256="sha256:ex" + "0" * 62,
            producer_actor="organ:daleobanks", held_out=True, now=clock(),
        )
        ev = _item_eid(body.journal, it["item_id"])
        for idx in (1, 2):
            with pytest.raises(CritiqueError, match="mission-bound"):
                body.apply(sign_command(phone, "CRITIQUE", {
                    "target_event_id": ev, "verdict": "reject",
                    "evidence_type": "founder_judgment", "text": f"bad {idx}", "exclude_strategy": True,
                }, body_id=body_id, now=clock()))
        assert body.journal.replay("critique.recorded") == []
        grading.settle(body.journal, now=clock(), book=body.engine.book)
        assert not body.tick().get("paused")

        # Simulate two pre-fix append-only bad critique.recorded records (invalid approve_with_edits JSON)
        # under verified command.accepted entries: settle() must record grading.settle_skipped once each and never raise.
        for idx in (1, 2):
            bad_env = sign_command(phone, "CRITIQUE", {
                "target_event_id": ev, "verdict": "note",
                "evidence_type": "founder_judgment", "text": f"approve_with_edits: {{broken-{idx}",
            }, body_id=body_id, now=clock())
            dig = autonomy.sha256_json(bad_env)
            body.journal.record("command.accepted", {
                "kind": "CRITIQUE", "digest": dig, "nonce": bad_env["nonce"],
                "founder_key_id": bad_env["founder_key_id"], "signer": "device:test-phone",
                "issued_at": bad_env["issued_at"], "accepted_at": clock().isoformat().replace("+00:00", "Z"),
                "envelope": bad_env, "channel": "inbox", "result": {},
            }, key=dig)
            body.journal.record("critique.recorded", {
                "critique_id": "crit-" + dig[7:31], "target_event_id": ev,
                "target_event_hash": body.journal.event_hash(ev), "target_type": "greg.grading.item",
                "verdict": "note", "evidence_type": "founder_judgment",
                "text": f"approve_with_edits: {{broken-{idx}", "command_digest": dig,
                "history_rewritten": False, "signer": "device:test-phone",
            }, key="crit-" + dig[7:31])

        grading.settle(body.journal, now=clock(), book=body.engine.book)
        skip_count_1 = len(body.journal.replay(grading.SETTLE_SKIP_EVENT))
        assert skip_count_1 == 2
        # Repeating settle() and paused ticks does not raise or flood skip markers
        grading.settle(body.journal, now=clock(), book=body.engine.book)
        body.apply(sign_command(key, "BODY_PAUSE", {}, body_id=body_id, now=clock()))
        assert body.tick()["paused"] is True
        assert len(body.journal.replay(grading.SETTLE_SKIP_EVENT)) == 2

    # Restarting the Body also succeeds cleanly
    with Body(home, clock=clock) as body:
        assert body.tick()["paused"] is True
        assert len(body.journal.replay(grading.SETTLE_SKIP_EVENT)) == 2
        # And a valid subsequent reject still lowers stage cleanly
        body.apply(sign_command(key, "AUTONOMY_GRADUATE", _grad_payload(), body_id=body_id, now=clock()))
        assert autonomy.organ_stages(body.journal)[("daleobanks", tk)]["stage"] == "BOUNDED_AUTONOMY"
        body.apply(sign_command(phone, "CRITIQUE", {
            "target_event_id": ev, "verdict": "reject",
            "evidence_type": "founder_judgment", "text": "real veto still works",
        }, body_id=body_id, now=clock()))
        assert autonomy.organ_stages(body.journal)[("daleobanks", tk)]["stage"] == "SHADOW"


@pytest.mark.parametrize("stop_step", ["critique.recorded", "grading.graded", "grading.drift_detected", "autonomy.regressed"])
@pytest.mark.parametrize("signer", ["founder", "device:test-phone"])
def test_legacy_08135898_interrupted_reject_survives_upgrade(tmp_path, stop_step, signer):
    """Major #4: pre-upgrade interrupted rejects (no command.accepted) lower stage & revoke approval on settle()."""
    from greg import tribunal

    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    tk = autonomy.tuple_key(BASE_TUPLE)
    with Body(home, clock=clock) as body:
        mid = _setup_standing_approval(home, key, body_id, clock, body)
        assert body.apply(sign_command(key, "AUTONOMY_GRADUATE", _grad_payload(), body_id=body_id, now=clock()))["status"] == "APPLIED"
        it = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="legacy crash item", artifact_sha256="sha256:lg" + "0" * 62,
            producer_actor="organ:daleobanks", held_out=True, now=clock(),
        )
        ev = _item_eid(body.journal, it["item_id"])
        legacy_digest = "sha256:" + "c" * 64
        # Step 1: critique.recorded (NO command.accepted — exact 08135898 layout!)
        tribunal.critique(body.journal, body.engine, {
            "target_event_id": ev, "verdict": "reject",
            "evidence_type": "founder_judgment", "text": "legacy interrupted reject",
        }, legacy_digest, signer=signer)
        if stop_step in ("grading.graded", "grading.drift_detected", "autonomy.regressed"):
            # Step 2: grading.graded
            body.journal.record(grading.GRADED_EVENT, {
                "grade_id": "gde-legacy", "item_id": it["item_id"], "tuple": dict(BASE_TUPLE),
                "organ": "DALEOBANKS", "verdict": "reject", "reason": "legacy interrupted reject",
                "edits": None, "actor": signer, "held_out": True, "quality_score": 0.0,
                "command_digest": legacy_digest, "at": clock().isoformat().replace("+00:00", "Z"),
            }, key=legacy_digest)
        if stop_step in ("grading.drift_detected", "autonomy.regressed"):
            # Step 3: grading.drift_detected (without autonomy.regressed yet if stop_step == drift_detected)
            g_eid = body.journal.replay(grading.GRADED_EVENT)[-1].event_id
            body.journal.record(grading.DRIFT_EVENT, {
                "tuple": dict(BASE_TUPLE), "organ": "DALEOBANKS",
                "reasons": ["founder reject verdict recorded"], "reason": "founder reject verdict recorded",
                "trigger_event_id": g_eid, "evidence": {"trigger_event_id": g_eid},
                "demoted_to": "SHADOW", "at": clock().isoformat().replace("+00:00", "Z"),
            }, key=[list(tk), g_eid, "legacy"])
        if stop_step == "autonomy.regressed":
            # Step 4: autonomy.regressed (without decision.withdrawn yet)
            autonomy.demote_tuple(
                body.journal, BASE_TUPLE, reason="legacy regression",
                evidence={"command_digest": legacy_digest}, now=clock(), book=None,
                target_stage="SHADOW", key=["legacy-reg", legacy_digest], demotion_kind="drift",
            )
        assert body.journal.replay("command.accepted")[-1].payload.get("digest") != legacy_digest

    # Upgrade / restart 30 days later while paused -> settle() MUST finish demotion & withdraw approval.
    clock.advance(30 * 86400)
    with Body(home, clock=clock) as body:
        body.apply(sign_command(key, "BODY_PAUSE", {}, body_id=body_id, now=clock()))
        assert body.tick()["paused"] is True
        assert autonomy.organ_stages(body.journal)[("daleobanks", tk)]["stage"] == "SHADOW"
        body.engine.book.rebuild()
        assert not body.engine.book.missions[mid].approved_scopes
        assert len(body.journal.replay(grading.GRADED_EVENT)) == 1


def test_legacy_fallback_refuses_rejected_or_tampered_critique_records(tmp_path):
    """A critique.recorded whose digest has command.rejected or wrong hash never triggers legacy fallback."""
    from greg import tribunal

    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    tk = autonomy.tuple_key(BASE_TUPLE)
    with Body(home, clock=clock) as body:
        assert body.apply(sign_command(key, "AUTONOMY_GRADUATE", _grad_payload(), body_id=body_id, now=clock()))["status"] == "APPLIED"
        it = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="neg legacy", artifact_sha256="sha256:nl" + "0" * 62,
            producer_actor="organ:daleobanks", held_out=True, now=clock(),
        )
        ev = _item_eid(body.journal, it["item_id"])
        # 1) command.rejected exists for same digest
        rej_dig = "sha256:" + "e" * 64
        tribunal.critique(body.journal, body.engine, {
            "target_event_id": ev, "verdict": "reject",
            "evidence_type": "founder_judgment", "text": "rejected cmd",
        }, rej_dig, signer="founder")
        body.journal.record("command.rejected", {
            "kind": "CRITIQUE", "digest": rej_dig, "reason": "denied",
            "at": clock().isoformat().replace("+00:00", "Z"),
        }, key=rej_dig)
        # 2) tampered target_event_hash
        bad_hash_dig = "sha256:" + "f" * 64
        body.journal.record("critique.recorded", {
            "critique_id": "crit-" + bad_hash_dig[7:31], "target_event_id": ev,
            "target_event_hash": "sha256:" + "0" * 64, "target_type": "greg.grading.item",
            "verdict": "reject", "evidence_type": "founder_judgment",
            "text": "tampered hash", "command_digest": bad_hash_dig,
            "history_rewritten": False, "signer": "founder",
        }, key="crit-" + bad_hash_dig[7:31])
        grading.settle(body.journal, now=clock(), book=body.engine.book)
        assert body.journal.replay(grading.GRADED_EVENT) == []
        assert autonomy.organ_stages(body.journal)[("daleobanks", tk)]["stage"] == "BOUNDED_AUTONOMY"


def test_settle_recovers_verified_approve_and_edits_and_desk_renders_graded_reject(tmp_path):
    """Minor: crash after critique.recorded recovers verified approve/edits (never unaccepted); desk renders Reject on graded."""
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        it_ok = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="approve crash", artifact_sha256="sha256:ac" + "0" * 62,
            producer_actor="organ:daleobanks", held_out=True, now=clock(),
        )
        it_ed = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="edits crash", artifact_sha256="sha256:ec" + "0" * 62,
            producer_actor="organ:daleobanks", held_out=True, now=clock(),
        )
        it_unacc = grading.submit_item(
            body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
            summary="unaccepted approve", artifact_sha256="sha256:ua" + "0" * 62,
            producer_actor="organ:daleobanks", held_out=True, now=clock(),
        )
        for it, verd, text in (
            (it_ok, "accept", "good <script>alert(1)</script>"),
            (it_ed, "note", 'approve_with_edits: {"reason": "minor", "edits": "trim"}'),
        ):
            ev = _item_eid(body.journal, it["item_id"])
            env = sign_command(key, "CRITIQUE", {
                "target_event_id": ev, "verdict": verd,
                "evidence_type": "founder_judgment", "text": text,
            }, body_id=body_id, now=clock())
            dig = autonomy.sha256_json(env)
            body.journal.record("command.accepted", {
                "kind": "CRITIQUE", "digest": dig, "nonce": env["nonce"],
                "founder_key_id": env["founder_key_id"], "signer": "founder",
                "issued_at": env["issued_at"], "accepted_at": clock().isoformat().replace("+00:00", "Z"),
                "envelope": env, "channel": "inbox", "result": {},
            }, key=dig)
            body.journal.record("critique.recorded", {
                "critique_id": "crit-" + dig[7:31], "target_event_id": ev,
                "target_event_hash": body.journal.event_hash(ev), "target_type": "greg.grading.item",
                "verdict": verd, "evidence_type": "founder_judgment",
                "text": text, "command_digest": dig, "history_rewritten": False, "signer": "founder",
            }, key="crit-" + dig[7:31])
        # Unaccepted approve critique.recorded MUST NOT fabricate a grade
        unacc_ev = _item_eid(body.journal, it_unacc["item_id"])
        unacc_dig = "sha256:" + "9" * 64
        body.journal.record("critique.recorded", {
            "critique_id": "crit-" + unacc_dig[7:31], "target_event_id": unacc_ev,
            "target_event_hash": body.journal.event_hash(unacc_ev), "target_type": "greg.grading.item",
            "verdict": "accept", "evidence_type": "founder_judgment",
            "text": "forged approve", "command_digest": unacc_dig, "history_rewritten": False, "signer": "founder",
        }, key="crit-" + unacc_dig[7:31])

        grading.settle(body.journal, now=clock(), book=body.engine.book)
        by_item = {e.payload["item_id"]: e.payload["verdict"] for e in body.journal.replay(grading.GRADED_EVENT)}
        assert by_item == {it_ok["item_id"]: "approve", it_ed["item_id"]: "approve_with_edits"}

    # Console renders Reject form on already-graded items with XSS escaped and submits cleanly.
    console, server, port, opener = _start_console(home, key)
    try:
        desk_html = _req_get(port, console.owner_path, "/grading", opener)
        assert "<h2>Grades on the record</h2>" in desk_html
        assert it_ok["item_id"] in desk_html
        assert "name=verdict value=reject" in desk_html
        assert "<script>alert(1)</script>" not in desk_html
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in desk_html
        url, _ = _req_post(port, console.owner_path, "/grading/grade", {
            "csrf": console.csrf, "item_id": it_ok["item_id"], "verdict": "reject", "reason": "veto from desk",
        }, opener)
        assert url.endswith("/grading")
    finally:
        server.shutdown()
        server.server_close()


def test_wrong_organ_name_on_reject_demotes_real_producer(tmp_path):
    """R7 Major #2: founder reject on DALEOBANKS2 produced by organ:daleobanks MUST demote organ:daleobanks."""
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    tk = autonomy.tuple_key(BASE_TUPLE)
    with Body(home, clock=clock) as body:
        for i in range(5):
            it_d = grading.submit_item(
                body.journal, organ="DALEOBANKS", tuple_=BASE_TUPLE,
                summary=f"daleo ok {i}", artifact_sha256=f"sha256:r2d{i}" + "0" * 59,
                producer_actor="organ:daleobanks", held_out=True, now=clock(),
            )
            _signed_grade(body, key, body_id, clock, it_d["item_id"], "approve")
            it_w = grading.submit_item(
                body.journal, organ="WMI", tuple_=BASE_TUPLE,
                summary=f"wmi ok {i}", artifact_sha256=f"sha256:r2w{i}" + "0" * 59,
                producer_actor="organ:wmi", held_out=True, now=clock(),
            )
            _signed_grade(body, key, body_id, clock, it_w["item_id"], "approve")

        assert body.apply(sign_command(
            key, "AUTONOMY_GRADUATE", _grad_payload(subject="organ:daleobanks"), body_id=body_id, now=clock()
        ))["status"] == "APPLIED"
        assert body.apply(sign_command(
            key, "AUTONOMY_GRADUATE", _grad_payload(subject="organ:wmi"), body_id=body_id, now=clock()
        ))["status"] == "APPLIED"

        # Case A: item lies with organ="DALEOBANKS2" while real producer is organ:daleobanks -> MUST demote daleobanks ONLY.
        bad_d = grading.submit_item(
            body.journal, organ="DALEOBANKS2", tuple_=BASE_TUPLE,
            summary="mislabeled daleobanks artifact", artifact_sha256="sha256:r2bad" + "0" * 59,
            producer_actor="organ:daleobanks", held_out=True, now=clock(),
        )
        _signed_grade(body, key, body_id, clock, bad_d["item_id"], "reject", reason="wrong organ label attack")
        stages = autonomy.organ_stages(body.journal)
        assert stages[("daleobanks", tk)]["stage"] == "SHADOW"
        assert stages[("wmi", tk)]["stage"] == "BOUNDED_AUTONOMY"

        # Case B: anonymous producer with bogus organ="WMI_TYPO" -> fails closed (demotes wmi too!).
        bad_anon = grading.submit_item(
            body.journal, organ="WMI_TYPO", tuple_=BASE_TUPLE,
            summary="anon typo artifact", artifact_sha256="sha256:r2ano" + "0" * 59,
            producer_actor="worker-anon", held_out=True, now=clock(),
        )
        _signed_grade(body, key, body_id, clock, bad_anon["item_id"], "reject", reason="unmatched organ fallback")
        stages2 = autonomy.organ_stages(body.journal)
        assert stages2[("wmi", tk)]["stage"] == "SHADOW"
