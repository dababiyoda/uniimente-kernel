"""greg/practice.py and the two practice tools: what the founder signs, and what the interrupter may stop.

The whole page runs in tests/integration/test_greg_practice_runs.py; these are the parts it cannot show by passing.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import signal
import subprocess
import sys

import pytest

from greg import practice
from greg.cli import _short_asks
from greg.lightcone import LightCone
from greg.missions import validate_mission
from tests.greg_fixtures import make_body
from tests.unit.test_greg_runbook_commands import greg_cli

INTERRUPT = Path(__file__).resolve().parents[2] / "greg/chromebook/practice/interrupt-greg"


def built(name, tmp_path):
    return practice.build(name, text="Run One", folder=str(tmp_path), workspace_root=tmp_path / "ws")


@pytest.mark.parametrize("name", ["practice-goal", "practice-post", "practice-worker"])
def test_a_practice_mission_is_an_ordinary_one_that_costs_nothing_it_does_not_name(name, tmp_path):
    spec = built(name, tmp_path)
    validate_mission(spec)
    assert spec["mission_id"] == f"m:{name}-run-one"
    assert spec["light_cone"]["budget_usd"] <= 0.02 and "http" not in json.dumps(spec)


def test_only_the_draft_is_inside_the_goals_cone_and_a_post_always_asks(tmp_path):
    goal, post = built("practice-goal", tmp_path), built("practice-post", tmp_path)
    cone = LightCone.from_dict(goal["light_cone"])
    outside = {s["action_id"]: cone.admits(capability=s["capability"], target=s["target"], cost_usd=0.0,
                                           consequence_class="internal_write") for s in goal["strategies"]}
    assert outside["write-draft"] == [] and outside["write-notice"]
    [act] = post["strategies"]
    assert post["light_cone"]["max_consequence_class"] == "read_only"       # so external_contact stops for him
    assert act["params"]["writable"] == [str(tmp_path / "outbox")] and "door" not in json.dumps(act)


def test_a_practice_mission_without_its_name_or_folder_is_refused_before_any_signature(tmp_path):
    body, *_ = make_body(tmp_path)
    for args in (("practice-goal",), ("practice-worker",), ("practice-post", "--text", "a line")):
        out = greg_cli(tmp_path, body, "mission", "new", *args, "--key", str(tmp_path / "founder.pem"))
        assert out.returncode == 2 and "needs --text" in out.stderr and "Traceback" not in out.stderr
    assert not list((body / "inbox").glob("*.json"))


def test_the_short_list_shows_every_question_and_the_exact_authority_it_asks_for():
    ask = {"request_id": "req-1", "kind": "APPROVAL", "mission_id": "m:x", "recommendation": "approve it",
           "authority_requested": {"may_write": ["/a"], "may_reach": "no network"}}
    text = _short_asks([ask, {"request_id": "req-2", "kind": "COMPUTE", "mission_id": None, "why_now": "busy"}])
    assert text.splitlines()[:3] == ["APPROVAL  req-1  m:x", "    approve it",
                                     '    asks for: {"may_reach": "no network", "may_write": ["/a"]}']
    assert "COMPUTE  req-2  this computer\n    busy" in text and text.endswith("2 waiting. The full record: greg decisions")
    assert _short_asks([]) == "No question is waiting."


def interrupt(home: Path, *args):
    return subprocess.run([sys.executable, str(INTERRUPT), *args], env={**os.environ, "GREG_HOME": str(home)},
                          capture_output=True, text=True, timeout=60)


def test_the_interrupter_never_stops_a_process_that_is_not_this_body(tmp_path):
    """A heartbeat outlives its process, and the system reuses process numbers."""
    (tmp_path / "body").mkdir()
    for argv in (["-c", "import time; time.sleep(60)"],
                 ["-c", "import time; time.sleep(60)", "greg", "--home", str(tmp_path / "other"), "run"],
                 ["-c", "import time; time.sleep(60)", "greg", "--home", str(tmp_path / "body"), "status"]):
        stranger = subprocess.Popen([sys.executable, *argv])
        try:
            (tmp_path / "body/heartbeat.json").write_text(json.dumps({"pid": stranger.pid}))
            out = interrupt(tmp_path / "body")
            assert out.returncode == 1 and "GREG is not running, so nothing was interrupted." in out.stderr
            assert stranger.poll() is None
        finally:
            stranger.kill()
            stranger.wait()


def test_a_refused_command_or_an_old_file_interrupts_nothing(tmp_path):
    body, brief = tmp_path / "body", tmp_path / "brief.md"
    body.mkdir()
    fake = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", "greg", "--home", str(body), "run"])
    try:
        (body / "heartbeat.json").write_text(json.dumps({"pid": fake.pid}))
        brief.write_text("yesterday's")
        refused = interrupt(body, str(brief), "--", "false")
        assert refused.returncode == 1 and "nothing was interrupted" in refused.stderr and fake.poll() is None
        assert interrupt(body, str(brief)).returncode == 1 and fake.poll() is None        # no command: refused
        waiting = subprocess.Popen([sys.executable, str(INTERRUPT), str(brief), "--", "true"], text=True,
                                   env={**os.environ, "GREG_HOME": str(body)}, stdout=subprocess.PIPE)
        assert waiting.stdout.readline().startswith("Waiting for the right moment")
        with pytest.raises(subprocess.TimeoutExpired):       # the old file is not the moment
            fake.wait(1.5)
        brief.write_text("today's brief")
        assert fake.wait(30) == -signal.SIGKILL
        waiting.kill()                                       # nothing restarts this stand-in
        waiting.wait()
    finally:
        fake.kill()
        fake.wait()
