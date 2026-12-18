"""The eleven install-to-run steps of directive section 26 as one founder-mode checklist (greg setup).

Every step is walked here the way the founder does it, with the real commands' effects (a founder-signed command the
body accepts, a credential in the broker, an MCP server installed under a read root, the body run in its main loop as
its own process), and the checklist reads each one back from the body's state. It signs and grants nothing.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from greg import setup_journey
from greg.body import Body
from greg.capabilities import SecretBroker
from greg.missions import validate_mission
from greg.templates import workspace_note
from tests.greg_fixtures import drop, make_body, signed

ROOT = Path(__file__).resolve().parents[2]
ENV = {**os.environ, "PYTHONPATH": str(ROOT)}


def status(result) -> dict:
    return {r["step"]: r["status"] for r in result["steps"]}


def tick(home):
    with Body(home) as body:
        body.boot()
        body.tick()


def note_mission(home: Path) -> dict:
    return validate_mission(workspace_note(text="setup journey check", must_contain="setup journey",
                                           workspace_file=Path(home).resolve() / "workspace" / "note.md"))


def test_each_step_turns_done_only_on_its_own_evidence_and_the_next_one_names_its_command(tmp_path):
    home = tmp_path / "body"
    fresh = setup_journey.journey(home)
    assert fresh["next"] == "install" and status(fresh)["download"] == "DONE"
    assert "S26-A" in fresh["gaps"][0] and fresh["steps"][1]["next"].endswith("init --read-root DIR")
    assert [r["status"] for r in fresh["steps"][2:]] == ["WAITING"] * 9

    home, key, body_id, data = make_body(tmp_path)              # greg init, then greg founder enroll
    result = setup_journey.journey(home)
    assert status(result)["founder"] == "DONE" and result["next"] == "enroll_body"
    assert "body designate" in result["steps"][3]["next"]

    drop(home, signed(key, body_id, "BODY_DESIGNATE", {"purpose": "first_founder_body"}))
    tick(home)
    assert setup_journey.journey(home)["next"] == "models"

    drop(home, signed(key, body_id, "MODEL_ROUTE_SET", {"order": []}))
    tick(home)
    result = setup_journey.journey(home)
    assert result["next"] == "tools" and "mcp list" in result["steps"][5]["next"]

    server = data / "mcp-demo" / "bin" / "mcp-server-demo"       # what `pip install mcp-server-demo` into a venv leaves
    server.parent.mkdir(parents=True)
    server.write_text("#!/bin/sh\n")
    server.chmod(0o755)
    result = setup_journey.journey(home)
    assert result["next"] == "accounts" and result["steps"][5]["evidence"]["mcp_servers"] == ["demo"]

    SecretBroker(Path(home) / "secrets.json").put("mcp:demo", "not a real token")
    result = setup_journey.journey(home)
    assert result["next"] == "permissions" and result["steps"][6]["evidence"]["credential_names"] == ["mcp:demo"]
    assert "not a real token" not in json.dumps(result)          # names only, never a value

    drop(home, signed(key, body_id, "CAPABILITY_ATTACH", {"capability_id": "cognition.dp_knapsack"}), "attach.json")
    tick(home)
    result = setup_journey.journey(home)
    assert result["next"] == "authority_budgets"
    assert result["steps"][7]["evidence"]["attached_by_founder"] == ["cognition.dp_knapsack"]

    spec = note_mission(home)
    drop(home, signed(key, body_id, "MISSION", spec), "mission.json")
    tick(home)
    result = setup_journey.journey(home)
    assert result["next"] == "activate"
    [mission] = result["steps"][8]["evidence"]["signed_missions"]
    assert mission["mission_id"] == spec["mission_id"] and mission["budget_usd"] == spec["light_cone"]["budget_usd"]

    body = subprocess.Popen([sys.executable, "-m", "greg", "--home", str(home), "run", "--tick-seconds", "0.5"],
                            cwd=ROOT, env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            result = setup_journey.journey(home)               # read while the body runs, as greg status is
            if result["complete"]:
                break
            time.sleep(0.5)
        assert result["complete"] and result["next"] is None, status(result)
        assert result["steps"][10]["evidence"]["heartbeat"]["state"] == "RUNNING"
    finally:
        body.terminate()
        body.wait(timeout=30)
    stopped = setup_journey.journey(home)
    assert stopped["next"] == "runs" and status(stopped)["activate"] == "DONE"      # a stopped body is not running
    late = setup_journey.journey(home, now=datetime.now(UTC) + setup_journey.RUN_WINDOW + timedelta(seconds=5))
    assert late["next"] == "runs"


def test_a_heartbeat_alone_is_not_a_running_greg_and_an_unreadable_vault_is_not_an_account(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    Path(home, "heartbeat.json").write_text(json.dumps({"state": "RUNNING", "at": datetime.now(UTC).isoformat(),
                                                         "pid": 1}))
    result = setup_journey.journey(home)
    assert status(result)["runs"] == "WAITING"           # no signed mission, so nothing is running for the founder
    drop(home, signed(key, body_id, "MISSION", note_mission(home)), "mission.json")
    tick(home)
    beat = {"state": "RUNNING", "at": datetime.now(UTC).isoformat(), "pid": 1}
    Path(home, "heartbeat.json").write_text(json.dumps(beat))
    assert status(setup_journey.journey(home))["runs"] == "DONE"
    stale = datetime.now(UTC) + setup_journey.RUN_WINDOW + timedelta(seconds=5)
    assert status(setup_journey.journey(home, now=stale))["runs"] != "DONE"      # a heartbeat that stopped coming
    vault = Path(home) / "secrets.json"
    vault.write_text(json.dumps({"x": "y"}))
    vault.chmod(0o644)
    accounts = setup_journey.journey(home)["steps"][6]
    assert accounts["done"] is False and "0600" in accounts["evidence"]["unreadable"]


def test_a_command_that_was_refused_does_not_count(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    drop(home, signed(key, body_id, "BODY_DESIGNATE", {"purpose": "first_founder_body"}))
    tick(home)
    drop(home, signed(key, "another-body", "MODEL_ROUTE_SET", {"order": []}), "wrong-body.json")
    tick(home)
    assert setup_journey.journey(home)["next"] == "models"


def test_greg_setup_prints_the_checklist_and_writes_nothing(tmp_path):
    home, *_ = make_body(tmp_path)
    before = sorted(p.name for p in Path(home).iterdir())
    out = subprocess.run([sys.executable, "-m", "greg", "--home", str(home), "setup"], capture_output=True,
                         text=True, cwd=ROOT, env=ENV, timeout=60, check=False)
    assert out.returncode == 0, out.stderr
    assert "[x]  3. Authenticate as founder" in out.stdout and "[>]  4. Enroll body" in out.stdout
    assert "gap: running from a source tree" in out.stdout and out.stdout.strip().endswith("next: enroll_body")
    parsed = subprocess.run([sys.executable, "-m", "greg", "--home", str(home), "setup", "--json"],
                            capture_output=True, text=True, cwd=ROOT, env=ENV, timeout=60, check=True)
    assert json.loads(parsed.stdout)["next"] == "enroll_body"
    assert sorted(p.name for p in Path(home).iterdir()) == before
