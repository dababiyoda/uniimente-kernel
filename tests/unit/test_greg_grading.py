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
    home, _, _, _ = make_body(tmp_path)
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
            grading.record_grade(body.journal, it["item_id"], "approve", actor="founder", now=clock())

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
            grading.record_grade(body.journal, it["item_id"], "approve", actor="founder", now=clock())
        bad = grading.submit_item(
            body.journal, organ="RAILSCOUT", tuple_=BASE_TUPLE,
            summary="ho-bad", artifact_sha256="sha256:hb" + "0" * 60,
            producer_actor="organ:railscout", held_out=True,
            critic_score=0.99, critic_verdict="approve", critic_actor="Quality Critic", now=clock(),
        )
        grading.record_grade(
            body.journal, bad["item_id"], "reject", reason="hallucinated metric", actor="founder", now=clock(),
        )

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
        grading.record_grade(
            body.journal, it["item_id"], "reject", reason="bad output",
            actor="founder", now=clock(), book=body.engine.book,
        )
        assert len(body.journal.replay("grading.drift_detected")) == 1
        eff = autonomy.effective_graduations(body.journal)[tk]
        assert eff["stage"] == "SHADOW" and eff["a_level"] == 0
        assert rid in body.engine.book.withdrawn
        assert not body.engine.book.missions["m:stand"].approved_scopes


def test_drift_triggers_on_rolling_quality_and_critic_disagreement(tmp_path):
    home, _, _, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        # Case 1: rolling quality below 0.85 via approve_with_edits (0.70)
        for idx in range(5):
            it = grading.submit_item(
                body.journal, organ="PUMPSTATION", tuple_=BASE_TUPLE,
                summary=f"edit {idx}", artifact_sha256=f"sha256:e{idx}" + "0" * 60,
                producer_actor="organ:pumpstation", held_out=True,
                critic_score=0.7, critic_verdict="approve_with_edits", critic_actor="Critic", now=clock(),
            )
            grading.record_grade(body.journal, it["item_id"], "approve_with_edits", actor="founder", now=clock())
        alerts = grading.check_drift(body.journal, now=clock(), organ="PUMPSTATION")
        assert len(alerts) == 1
        assert "rolling quality" in alerts[0]["reason"]

    # Case 2: rolling quality is 1.0 (all founder approves), but critic predicted reject on all 5 held-out items
    disagree_dir = tmp_path / "disagree"
    disagree_dir.mkdir()
    home2, _, _, _ = make_body(disagree_dir)
    clock2 = Clock()
    with Body(home2, clock=clock2) as body2:
        for idx in range(5):
            it = grading.submit_item(
                body2.journal, organ="RESEARCHIN", tuple_=BASE_TUPLE,
                summary=f"ok {idx}", artifact_sha256=f"sha256:d{idx}" + "0" * 60,
                producer_actor="organ:researchin", held_out=True,
                critic_score=0.1, critic_verdict="reject", critic_actor="Critic", now=clock2(),
            )
            grading.record_grade(body2.journal, it["item_id"], "approve", actor="founder", now=clock2())
        alerts2 = grading.check_drift(body2.journal, now=clock2(), organ="RESEARCHIN")
        assert len(alerts2) == 1
        assert "critic agreement" in alerts2[0]["reason"]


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
