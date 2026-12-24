"""End-to-end and unit tests for WO-0012 (Turnkey GREG App, Sleep-Time Compute, Morphogenesis, Lab)."""
from __future__ import annotations

from datetime import datetime, timezone
from http.client import HTTPConnection
import json
from pathlib import Path
import shutil
import subprocess
import threading

import pytest

from capital.metabolism import OrganMetrics
from greg import funnel_morphogenesis, lab, sleep_compute
from greg.app import create_app_server
from greg.body import Body, init_body

ROOT = Path(__file__).resolve().parents[2]
FIXED_NOW = datetime(2026, 12, 24, 20, 0, 0, tzinfo=timezone.utc)


def _open_body(path: Path) -> Body:
    from greg.body import Layout
    if not Layout(path).config.exists():
        init_body(path, read_roots=[str(path)])
    return Body(path, clock=lambda: FIXED_NOW)


def test_sleep_compute_refuses_live_and_off_scope_organs(tmp_path: Path):
    with pytest.raises(ValueError, match="refuses live=True"):
        sleep_compute.run_sleep_cycle(live=True, now=FIXED_NOW)

    bad_metrics = [
        OrganMetrics(
            organ_id="PERSONAL-OFFLINE-VENDOR",
            settled_revenue_usd="0.00",
            burn_usd="1.00",
            budget_cap_usd="10.00",
            runway_months="12.0",
            payment_proven=False,
        )
    ]
    with pytest.raises(ValueError, match="outside the 5 UNIIMENTE enterprise organs"):
        sleep_compute.run_sleep_cycle(organ_metrics=bad_metrics, now=FIXED_NOW)


def test_sleep_compute_queries_alchemy_and_queues_briefs(tmp_path: Path):
    with _open_body(tmp_path / "body") as body:
        res = sleep_compute.run_sleep_cycle(
            journal=body.journal,
            query="witness",
            queue_briefs=True,
            max_briefs=2,
            now=FIXED_NOW,
            live=False,
        )
    assert res.live is False
    assert res.cycle_id.startswith("sleep-")
    assert len(res.organ_decisions) == 5
    assert len(res.queued_briefs) == 2
    assert len(res.alchemy_hits) >= 1


def test_morphogenesis_proposes_digital_cell_and_blocks_offline_or_negative_margin(tmp_path: Path):
    good = funnel_morphogenesis.build_signal_from_dict({
        "signal_id": "sig-good-1",
        "organ_id": "DALEOBANKS",
        "title": "Digital research digest",
        "digital_channel": "newsletter_funnel",
        "audience_size": 1500,
        "conversion_estimate": 0.05,
        "estimated_monthly_revenue_usd": "300.00",
        "estimated_monthly_cost_usd": "40.00",
        "evidence_summary": "Bounded dry-run test signal",
    })
    with _open_body(tmp_path / "body") as body:
        prop = funnel_morphogenesis.propose_venture_cell(good, journal=body.journal, now=FIXED_NOW, live=False)
    assert prop["live"] is False
    assert prop["status"] == "PROPOSED_DRY_RUN"
    assert prop["autonomy_stage"] == "SHADOW"
    assert prop["projected_margin_usd"] == "260.00"
    assert prop["grading_item_id"]

    with pytest.raises(ValueError, match="refuses live=True"):
        funnel_morphogenesis.propose_venture_cell(good, live=True, now=FIXED_NOW)

    offline = funnel_morphogenesis.build_signal_from_dict({
        "signal_id": "sig-off-1",
        "organ_id": "DALEOBANKS",
        "title": "Brick and mortar store",
        "digital_channel": "brick_and_mortar",
        "audience_size": 100,
        "conversion_estimate": 0.1,
        "estimated_monthly_revenue_usd": "100.00",
        "estimated_monthly_cost_usd": "10.00",
        "evidence_summary": "Should be rejected",
    })
    with pytest.raises(ValueError, match="100% digital enterprise scope"):
        funnel_morphogenesis.propose_venture_cell(offline, now=FIXED_NOW)

    loss = funnel_morphogenesis.build_signal_from_dict({
        "signal_id": "sig-loss-1",
        "organ_id": "DALEOBANKS",
        "title": "Loss-making funnel",
        "digital_channel": "newsletter_funnel",
        "audience_size": 50,
        "conversion_estimate": 0.01,
        "estimated_monthly_revenue_usd": "10.00",
        "estimated_monthly_cost_usd": "50.00",
        "evidence_summary": "Should be held",
    })
    held = funnel_morphogenesis.propose_venture_cell(loss, now=FIXED_NOW)
    assert held["status"] == "HELD_FOR_EVIDENCE"
    assert any("non-positive" in r for r in held["hold_reasons"])


def test_whole_organism_dry_run_receipt_and_stop(tmp_path: Path):
    receipt = lab.run_whole_organism_dry_run(tmp_path / "dr", quality_floor=0.85, now=FIXED_NOW)
    assert receipt["ok"] is True
    assert receipt["live"] is False
    assert (tmp_path / "dr" / "dry_run_receipt.json").is_file()
    by_name = {s["step"]: s for s in receipt["steps"]}
    assert by_name["metabolic_treasury"]["evidence"]["organs_evaluated"] == 5
    assert by_name["governed_tool_registry"]["evidence"]["adapter_count"] >= 4
    assert by_name["grading_desk_and_autonomy_gate"]["evidence"]["stage_after_grade"] == "SHADOW"
    assert by_name["stop_verification"]["evidence"]["confirmed"] is True


def test_turnkey_app_http_api_csrf_and_workflows(tmp_path: Path):
    server, state = create_app_server(tmp_path / "app_state", host="127.0.0.1", port=0, quality_floor=0.85)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        def get(path: str):
            conn = HTTPConnection("127.0.0.1", port, timeout=10)
            conn.request("GET", path)
            resp = conn.getresponse()
            body = resp.read().decode("utf-8")
            conn.close()
            return resp.status, body

        def post(path: str, payload: dict, *, csrf: str | None, origin: str | None = None):
            conn = HTTPConnection("127.0.0.1", port, timeout=15)
            headers = {"Content-Type": "application/json"}
            if csrf is not None:
                headers["X-GREG-CSRF"] = csrf
            if origin is not None:
                headers["Origin"] = origin
            conn.request("POST", path, body=json.dumps(payload), headers=headers)
            resp = conn.getresponse()
            body = resp.read().decode("utf-8")
            conn.close()
            return resp.status, json.loads(body)

        code, html = get("/")
        assert code == 200 and "LIVE=false" in html

        code, status_raw = get("/api/status")
        assert code == 200
        status = json.loads(status_raw)
        assert status["live"] is False
        csrf = status["csrf_token"]

        # CSRF & cross-origin protection
        code, _ = post("/api/turn-on", {}, csrf=None)
        assert code == 403
        code, _ = post("/api/turn-on", {}, csrf=csrf, origin="https://evil.example")
        assert code == 403

        # Turn On
        code, res = post("/api/turn-on", {"quality_floor": 0.9}, csrf=csrf)
        assert code == 200 and res["running"] is True and res["quality_floor"] == 0.9

        # Metabolism & Tools
        code, met_raw = get("/api/metabolism")
        assert code == 200 and len(json.loads(met_raw)["organs"]) == 5
        code, tools_raw = get("/api/tools")
        assert code == 200 and len(json.loads(tools_raw)["adapters"]) >= 4

        # Propose cell -> shows on Grading Desk -> approve
        code, cell = post(
            "/api/morphogenesis/propose",
            {
                "signal_id": "sig-api-1",
                "organ_id": "DALEOBANKS",
                "title": "API test funnel",
                "digital_channel": "newsletter_funnel",
                "audience_size": 500,
                "conversion_estimate": 0.04,
                "estimated_monthly_revenue_usd": "200.00",
                "estimated_monthly_cost_usd": "25.00",
                "evidence_summary": "Dry-run API test",
            },
            csrf=csrf,
        )
        assert code == 200 and cell["grading_item_id"]

        code, q_raw = get("/api/grading/queue")
        assert code == 200 and json.loads(q_raw)["summary"]["pending"] == 1

        code, g_res = post(
            "/api/grading/verdict",
            {"item_id": cell["grading_item_id"], "verdict": "approve", "reason": "good dry-run"},
            csrf=csrf,
        )
        assert code == 200 and g_res["grade"]["verdict"] == "approve"

        # Sleep cycle + Whole-organism Dry-Run + Master STOP
        code, sleep_res = post("/api/sleep-cycle", {"query": "witness"}, csrf=csrf)
        assert code == 200 and sleep_res["live"] is False
        code, dr_res = post("/api/dry-run", {}, csrf=csrf)
        assert code == 200 and dr_res["ok"] is True
        code, stop_res = post("/api/stop", {}, csrf=csrf)
        assert code == 200 and stop_res["stopped"] is True and stop_res["enforcement"]["confirmed"] is True
    finally:
        server.shutdown()
        server.server_close()
        state.close()


def test_docker_compose_file_valid():
    compose = ROOT / "deploy" / "docker-compose.yml"
    dockerfile = ROOT / "deploy" / "Dockerfile"
    assert compose.is_file() and dockerfile.is_file()
    text = compose.read_text(encoding="utf-8")
    assert 'GREG_LIVE: "false"' in text
    assert "127.0.0.1:8765:8765" in text
    if shutil.which("docker"):
        proc = subprocess.run(
            ["docker", "compose", "-f", str(compose), "config"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
