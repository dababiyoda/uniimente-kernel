"""The resume rule of greg/resumption.py on a Body in its own OS process, killed and forged against.

Founder decision 2026-12-23, the cases that need a real process: the body dies while it reconciles; a dispatch whose
completion is unknown is not repeated by the resume; a stranger's resume lifts nothing; reports dropped into the
running body's intake during the pause are the evidence. The keys are per-test Ed25519 keys, not Alfonso's.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from tests.greg_fixtures import drop, make_body, mission, note_check, signed, workspace, write_strategy
from tests.integration import test_greg_body_midflight_kill as midflight
from tests.integration.test_greg_body_pause_process import events, stop, wait_for

ROOT = Path(__file__).resolve().parents[2]
MID = "m:watch"

# Body.run, with one forced point: the process waits to be killed just before or just after it records the resumption.
DIES_RECONCILING = '''
import sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from greg import resumption
from greg.body import Body
home, mark, when, real = Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4], resumption.weigh_resume


def reconcile(engine, m, now):
    if when == "after":
        real(engine, m, now)
    mark.touch()
    time.sleep(3600)


resumption.weigh_resume = reconcile
sys.exit(Body(home).run(tick_seconds=0.1))
'''


def run(home: Path, log: Path) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-m", "greg", "--home", str(home), "run", "--tick-seconds", "0.1"],
                            cwd=ROOT, env={**os.environ, "PYTHONPATH": str(ROOT)}, stdout=log.open("a"),
                            stderr=subprocess.STDOUT)


def report(home: Path, name: str, content: str) -> None:
    """One untrusted item for the running body, written whole (greg intake does the same)."""
    folder = home / "intake"
    folder.mkdir(exist_ok=True)
    part = folder / f"{name}.part"
    part.write_text(json.dumps({"source": "feed://ops", "channel": "ops", "content": content}))
    part.rename(folder / f"{name}.json")


def writes_done(home: Path) -> int:
    return len([a for a in events(home, "mission.action") if a["status"] == "DONE"])


@pytest.mark.parametrize("when", ["before", "after"])
def test_a_body_killed_while_it_reconciles_looks_once_and_repairs_once(tmp_path, when):
    home, key, body_id, _ = make_body(tmp_path)
    ws, log, mark = workspace(home, MID), tmp_path / "body.log", tmp_path / "reconciling"
    spec = mission(MID, checks=[note_check("c", ws / "c.txt", "ok")],
                   strategies=[write_strategy("w", "c.txt", "ok", ["c"])], capabilities=["fs.read", "fs.write"],
                   closure={"kind": "infinite", "cadence_seconds": 86400})

    def lifecycle(state, name, signer=key):
        drop(home, signed(signer, body_id, "LIFECYCLE", {"mission_id": MID, "state": state, "reason": "test"}), name)

    drop(home, signed(key, body_id, "MISSION", spec), "a.json")
    body = run(home, log)
    try:
        wait_for(lambda: any(o["passed"] for o in events(home, "mission.observed")), what="the first repair")
        lifecycle("PAUSED", "b.json")
        wait_for(lambda: events(home, "mission.lifecycle"), what="the pause")
        (ws / "c.txt").write_text("damaged")
        report(home, "one", "c.txt looks broken")
        wait_for(lambda: events(home, "external.ingested"), what="the report, read while the mission is paused")
        lifecycle("ACTIVE", "c-forged.json", Ed25519PrivateKey.generate())
        wait_for(lambda: events(home, "command.rejected"), what="the stranger's resume refused")
        time.sleep(1.0)                                              # ~10 turns
        assert (ws / "c.txt").read_text() == "damaged" and events(home, "mission.resumption") == []
    finally:
        stop(body)
    lifecycle("ACTIVE", "d.json")
    driver = tmp_path / "driver.py"
    driver.write_text(DIES_RECONCILING)
    dying = subprocess.Popen([sys.executable, str(driver), str(ROOT), str(home), str(mark), when], cwd=ROOT,
                             env={**os.environ, "PYTHONPATH": str(ROOT)}, stdout=log.open("a"),
                             stderr=subprocess.STDOUT)
    try:
        wait_for(mark.exists, what="the reconciliation")
    finally:
        stop(dying, signal.SIGKILL)
    assert len(events(home, "mission.resumption")) == (when == "after") and writes_done(home) == 1
    body = run(home, log)
    try:
        wait_for(lambda: (ws / "c.txt").read_text() == "ok", what="the repair after the crash")
        wait_for(lambda: events(home, "mission.observed")[-1]["passed"], what="its verification")
        time.sleep(1.0)
    finally:
        stop(body)
    [record] = events(home, "mission.resumption")
    assert record["decision"] == "REASSESS_NOW" and record["evidence"]["counts"]["counted"] == 1
    assert writes_done(home) == 2


def test_a_resume_never_repeats_a_dispatch_whose_outcome_is_unknown(tmp_path):
    """The body dies after the effect and before its receipt; the mission is paused, reported on, and resumed."""
    home, key, body_id, data = make_body(tmp_path)
    effects, mode = data / "effects.log", tmp_path / "mode"
    mode.write_text("hang-after")
    spec = mission(MID, checks=[note_check("posted", effects, "confirmed by the founder")],
                   strategies=[{"action_id": "post", "capability": "test.ledger_post", "params": {"entry": "one"},
                                "target": "probe:log", "advances": ["posted"], "rationale": "post it"}],
                   capabilities=["fs.read", "test.ledger_post"], targets=("fs:*", "probe:*"))
    drop(home, signed(key, body_id, "MISSION", spec), "a.json")
    body = midflight.start(tmp_path, home, effects, mode)
    try:
        wait_for(lambda: effects.exists() and effects.read_text(), what="the effect")
    finally:
        stop(body, signal.SIGKILL)
    mode.write_text("normal")
    for n, state in enumerate(("PAUSED", "ACTIVE")):
        drop(home, signed(key, body_id, "LIFECYCLE", {"mission_id": MID, "state": state, "reason": "t"}), f"b{n}.json")
        if state == "PAUSED":
            report(home, "one", "effects.log may be missing an entry")
            body = midflight.start(tmp_path, home, effects, mode)
            wait_for(lambda: events(home, "external.ingested"), what="the report")
            stop(body)
    body = midflight.start(tmp_path, home, effects, mode)
    try:
        [record] = wait_for(lambda: events(home, "mission.resumption"), what="the resumption")
        time.sleep(2.0)                                              # ~10 turns
    finally:
        stop(body)
    assert record["authority"]["unsettled_dispatches"] == ["post"] and record["waiting_on"] == "reconciliation"
    assert [r["kind"] for r in events(home, "decision.requested")] == ["RECONCILIATION"]
    assert len(effects.read_text().splitlines()) == 1, "the effect happened once and is not repeated"
