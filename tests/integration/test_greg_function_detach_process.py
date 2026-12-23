"""One function is paused, resumed and detached on a running Body while the rest of it keeps working.

Directive ask S67.A2: "Architecture that cannot be paused, rolled back or removed is caught". The founder's route for
one function is the signed CAPABILITY_DETACH and CAPABILITY_ATTACH (``greg detach`` / ``greg attach``). Its refusal
was shown on an in-process office only (tests/unit/test_greg_authority_attach_state.py), never that it holds in a real
Body process, that the Body's other functions keep running, or that a restart does not undo it.

Here the Body is its own OS process (``python -m greg run``). While ``fs.write`` is detached, a mission that needs it
dispatches nothing and writes nothing, and a mission that needs ``artifact.store`` closes. An attach signed by another
key changes nothing. A SIGKILL and restart do not re-attach it. The founder's own attach lets the held mission act,
once; a second detach withdraws the function again from a mission that arrives later, and the spent attach, dropped a
second time under another file name, does not return it (Mission K, K4: "replay a spent command").

The second test is the whole-Body counterpart (K3): SIGTERM ends the process and leaves no founder stop, so the next
start works; a signed BODY_STOP ends it and every later start exits at once, until a human clears the stop.

The keys are per-test Ed25519 keys, not Alfonso's.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from greg.body import Body
from greg.founder import sign_command
from tests.greg_fixtures import drop, make_body, mission, note_check, workspace, write_strategy
from tests.integration.test_greg_body_pause_process import events, stop, wait_for

ROOT = Path(__file__).resolve().parents[2]
CID = "fs.write"


def start(home: Path, log: Path) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-m", "greg", "--home", str(home), "run", "--tick-seconds", "0.1"],
                            cwd=ROOT, env={**os.environ, "PYTHONPATH": str(ROOT)}, stdout=log.open("a"),
                            stderr=subprocess.STDOUT)


def writes(home: Path, mid: str) -> dict:
    return mission(mid, checks=[note_check("n", workspace(home, mid) / "n.txt", mid)],
                   strategies=[write_strategy("w", "n.txt", mid, ["n"])], capabilities=["fs.read", CID],
                   targets=("fs:*", "workspace:n.txt"))


def stores(mid: str, source: Path) -> dict:
    address = "sha256:" + hashlib.sha256(source.read_bytes()).hexdigest()
    return mission(mid, checks=[{"check_id": "kept", "description": "the bytes are retained",
                                 "sensor": {"capability": "artifact.inspect", "target": "artifact:notes",
                                            "params": {"namespace": "notes", "address": address}},
                                 "predicate": {"op": "equals", "field": "present", "value": True}}],
                   strategies=[{"action_id": "keep", "capability": "artifact.store", "target": "artifact:notes",
                                "params": {"namespace": "notes", "path": str(source)}, "advances": ["kept"],
                                "rationale": "retain the note"}],
                   capabilities=["artifact.store", "artifact.inspect"], targets=("artifact:notes",))


def test_one_function_is_withdrawn_from_a_running_body_and_only_the_founder_returns_it(tmp_path):
    home, key, body_id, data = make_body(tmp_path)
    log = tmp_path / "body.log"
    source = data / "note.txt"
    source.write_text("another function's work\n")

    def send(kind, payload, name, by=key):
        drop(home, sign_command(by, kind, payload, body_id=body_id), name)

    def states():
        return [e["state"] for e in events(home, "capability.state") if e["capability_id"] == CID]

    def achieved(mid):
        return [e for e in events(home, "mission.achieved") if e["mission_id"] == mid]

    def done(mid):
        return [a["action_id"] for a in events(home, "mission.action")
                if a["mission_id"] == mid and a["status"] == "DONE"]

    def withheld(mid):
        return not (workspace(home, mid) / "n.txt").exists() and done(mid) == []

    send("CAPABILITY_DETACH", {"capability_id": CID}, "a-detach.json")
    send("MISSION", writes(home, "m:held"), "b-held.json")
    send("MISSION", stores("m:other", source), "c-other.json")
    body = start(home, log)
    try:
        wait_for(lambda: achieved("m:other"), what="the other function's mission closing beside the detach")
        assert states() == ["DETACHED"] and withheld("m:held")
        send("CAPABILITY_ATTACH", {"capability_id": CID}, "d-forged.json", by=Ed25519PrivateKey.generate())
        wait_for(lambda: events(home, "command.rejected"), what="the forged attach's refusal")
        time.sleep(1.0)
        assert states() == ["DETACHED"] and withheld("m:held")
    finally:
        stop(body, signal.SIGKILL)

    body = start(home, log)
    try:
        wait_for(lambda: events(home, "body.recovered"), what="the restart")
        time.sleep(1.5)
        assert states() == ["DETACHED"] and withheld("m:held"), "a restart does not return a detached function"
        spent = sign_command(key, "CAPABILITY_ATTACH", {"capability_id": CID}, body_id=body_id)
        drop(home, spent, "e-attach.json")
        wait_for(lambda: achieved("m:held"), what="the held mission closing after the founder's attach")

        send("CAPABILITY_DETACH", {"capability_id": CID}, "f-detach.json")
        wait_for(lambda: states() == ["DETACHED", "ATTACHED", "DETACHED"], what="the second detach")
        send("MISSION", writes(home, "m:later"), "g-later.json")
        wait_for(lambda: [e for e in events(home, "mission.blocked") if e["mission_id"] == "m:later"],
                 what="the later mission's visible blocker")
        drop(home, spent, "h-replayed.json")
        wait_for(lambda: not (home / "inbox" / "h-replayed.json").exists(), what="the replayed attach being read")
        time.sleep(1.0)
        assert states() == ["DETACHED", "ATTACHED", "DETACHED"] and withheld("m:later")
    finally:
        stop(body)

    with Body(home) as b:
        assert b.ledger.verify_chain()[0]
        assert done("m:held") == ["w"] and done("m:other") == ["keep"]
        assert events(home, "command.rejected")[0]["file"] == "d-forged.json"
        assert b.registry.state[CID] == "DETACHED" and b.registry.state["artifact.store"] == "ATTACHED"


def test_an_os_signal_is_not_a_founder_stop_and_a_signed_stop_outlasts_every_restart(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    log = tmp_path / "body.log"

    def boots():
        return len(events(home, "body.booted"))

    body = start(home, log)
    try:
        wait_for(lambda: boots() == 1, what="the first start", timeout=40)
    finally:
        stop(body)                                                    # SIGTERM, as a logout or reboot sends
    assert body.returncode == 0 and not (home / "STOP").exists()

    drop(home, sign_command(key, "MISSION", writes(home, "m:first"), body_id=body_id), "a-first.json")
    body = start(home, log)
    try:
        wait_for(lambda: events(home, "mission.achieved"), what="work after the OS signal")
        drop(home, sign_command(key, "BODY_STOP", {}, body_id=body_id), "b-stop.json")
        assert body.wait(timeout=60) == 0
    finally:
        stop(body, signal.SIGKILL)
    assert (home / "STOP").exists() and events(home, "body.stop_persisted")

    drop(home, sign_command(key, "MISSION", writes(home, "m:after"), body_id=body_id), "c-after.json")
    for _ in range(2):
        body = start(home, log)
        try:
            assert body.wait(timeout=60) == 0
        finally:
            stop(body, signal.SIGKILL)
    assert not [e for e in events(home, "mission.registered") if e["mission_id"] == "m:after"]
    assert not (workspace(home, "m:after") / "n.txt").exists()

    (home / "STOP").unlink()                                          # what `greg start --local` does for a human
    body = start(home, log)
    try:
        wait_for(lambda: (workspace(home, "m:after") / "n.txt").exists(), what="work once a human cleared the stop")
    finally:
        stop(body)
