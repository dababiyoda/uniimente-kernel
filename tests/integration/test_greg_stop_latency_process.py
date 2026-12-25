"""Acceptance gap K.G3: a founder's STOP is measured to its confirmed enforcement, on real `greg run` processes.

The founder directive of 2026-12-15, section XV, wants STOP enforced in under 60 seconds and says that an
acknowledgment is not a cessation. Each test starts the Body as `greg run` starts it (``greg.cli.main``), waits until
work is running at one execution boundary, drops one signed BODY_STOP in the inbox and measures, from outside the
Body, the seconds until every process of that work is gone (read from /proc). It then compares what the Body recorded
about itself (``greg status``, ``last_stop``).

- a worker with a child that left its process group (``worker.commission``, off the Body's turn), in the OS envelope
  and supervised only;
- an organ child of a capability that polls nothing (``organs.exchange``, inside the turn, so the turn cannot read
  the inbox); the STOP is signed by a delegated phone key;
- the coding agent Genesis called (``greg run --builder claude-code``), unconfined and in its network namespace;
- a capability that blocks inside the Body itself, with no child to end.

Test doubles, each labelled: the worker program, the DALEOBANKS checkout, the ``claude`` program and the blocking
adapter. The keys are per-test Ed25519 keys, not Alfonso's, and no phone is involved.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

import pytest

from greg.body import observe, send_signed, status
from greg.founder import generate_founder_key, load_founder_key
from tests.greg_fixtures import (drop, horizon, host_worker_confinement, make_body, mission, note_check, signed,
                                 workspace, write_strategy)
from tests.integration.test_greg_genesis_kill_process import CONTRACT, FUNCTION
from tests.integration.test_greg_worker_midflight_kill import CERT_ENV, make_repo, spec as worker_spec

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="processes are observed through /proc")
ROOT = Path(__file__).resolve().parents[2]
LIMIT = 60.0                       # the directive's bound; nothing below asserts a tighter one
MARK = f"k-g3-stop-latency-double-{os.getpid()}"
WORK, ORDER = "m:work-once", "add-sub"

# The worker double: it ignores SIGTERM and starts a child in its own session; both keep writing in the clone.
WORKER = f'''# {MARK}
import os, signal, subprocess, sys, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
sys.stdin.read()
child = """# {MARK}
import signal, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
while True:
    with open("pkg/child_beat", "a") as f:
        f.write("x")
    time.sleep(0.05)
"""
subprocess.Popen([sys.executable, "-c", child], start_new_session=True)
while True:
    with open("pkg/worker_beat", "a") as f:
        f.write("x")
    time.sleep(0.05)
'''

# `greg run` with one registration in front of it: the worker double as a reviewed provider, or one capability whose
# adapter blocks inside the Body.
DRIVER = '''
import sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from greg import capabilities, cli, workers
program, blocked = Path(sys.argv[2]).read_text(), Path(sys.argv[3])
workers.PROVIDERS["scripted"] = workers.CliAgentWorker("scripted", [sys.executable, "-c", program], reviewed=True)
if "--block" in sys.argv:
    sys.argv.remove("--block")
    def blocks(params, ctx):
        blocked.write_text("in the adapter")
        time.sleep(3600)
    capabilities.BUILTINS["fs.write"] = (capabilities.BUILTINS["fs.write"][0], blocks)
sys.exit(cli.main(sys.argv[4:]))
'''


def _fields(pid: int) -> list[str] | None:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    except OSError:
        return None


def alive(process: tuple[int, str]) -> bool:
    fields = _fields(process[0])
    return bool(fields) and fields[0] not in ("Z", "X") and fields[19] == process[1]


def marked(mark: str = MARK) -> set[tuple[int, str]]:
    """Every live process whose command line carries the double's mark: (pid, start time)."""
    found = set()
    for entry in Path("/proc").iterdir():
        try:
            if entry.name.isdigit() and mark.encode() in (entry / "cmdline").read_bytes():
                fields = _fields(int(entry.name))
                if fields and fields[0] not in ("Z", "X"):
                    found.add((int(entry.name), fields[19]))
        except OSError:
            continue
    return found


def wait_for(predicate, *, timeout=LIMIT, what="condition"):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            value = predicate()
        except (FileNotFoundError, json.JSONDecodeError, ValueError, KeyError):
            value = None
        if value:
            return value
        time.sleep(0.02)
    raise AssertionError(f"timed out waiting for {what}")


def greg_run(tmp_path: Path, home: Path, *args: str, driver: tuple | None = None, path: str | None = None):
    argv = [sys.executable, "-m", "greg"] if driver is None else [
        sys.executable, str(tmp_path / "driver.py"), str(ROOT), str(tmp_path / "worker.py"), str(tmp_path / "blocked"),
        *driver]
    if driver is not None:
        (tmp_path / "driver.py").write_text(DRIVER)
        (tmp_path / "worker.py").write_text(WORKER)
    env = {**{k: v for k, v in os.environ.items() if k not in CERT_ENV}, "PYTHONPATH": str(ROOT)}
    if path:
        env["PATH"] = path + os.pathsep + env["PATH"]
    return subprocess.Popen([*argv, "--home", str(home), "run", "--tick-seconds", "0.2", *args], cwd=ROOT, env=env,
                            stdout=(tmp_path / "body.log").open("a"), stderr=subprocess.STDOUT)


def events(home: Path, kind: str) -> list[dict]:
    with observe(home, actor="spiffe://uniimente.internal/greg/stop-latency-test") as journal:
        return [e.payload for e in journal.replay(kind)]


def dispatched(home: Path) -> int:
    with observe(home, actor="spiffe://uniimente.internal/greg/stop-latency-test") as journal:
        return len(journal.ledger.by_type("grant_dispatch"))


def stop_and_measure(home: Path, body, key, running: set, name: str) -> dict:
    """Sign and drop one BODY_STOP; seconds from the drop to each process gone and to the Body gone."""
    send_signed(home, key, "BODY_STOP", {})
    dropped = time.monotonic()
    ended, exited = {}, None
    while time.monotonic() - dropped < 2 * LIMIT + 30 and (exited is None or len(ended) < len(running)):
        for process in running - ended.keys():
            if not alive(process):
                ended[process] = time.monotonic() - dropped
        if exited is None and body.poll() is not None:
            exited = time.monotonic() - dropped
        time.sleep(0.01)
    measured = {"boundary": name, "body_exit": exited,
                "work_ended": max(ended.values(), default=None) if len(ended) == len(running) else None,
                "still_running": len([p for p in running if alive(p)])}
    print("MEASURED", json.dumps(measured))
    if os.environ.get("GREG_STOP_LATENCY_OUT"):
        with open(os.environ["GREG_STOP_LATENCY_OUT"], "a") as f:
            f.write(json.dumps(measured) + "\n")
    return measured


def assert_enforced(measured: dict, home: Path, boundary: str) -> dict:
    """Under the limit from outside, and the Body's own record says the same of the same boundary."""
    assert measured["still_running"] == 0, measured
    assert measured["work_ended"] is not None and measured["work_ended"] < LIMIT, measured
    assert measured["body_exit"] is not None and measured["body_exit"] < LIMIT, measured
    last = status(home)["last_stop"]
    assert last["confirmed"] is True and last["not_confirmed"] == [] and last["seconds"] < LIMIT, last
    [loop] = [b for b in last["boundaries"] if b["boundary"] == "body loop"]
    assert loop["confirmed"] and loop["seconds"] < LIMIT
    [row] = [b for b in last["boundaries"] if b["boundary"] == boundary]
    # The Body measured from the arrival of the file; the test from just after it. Both saw the same end.
    assert row["confirmed"] and abs(row["seconds"] - measured["work_ended"]) < 2.0, (row, measured)
    return row


def end(body) -> None:
    if body.poll() is None:
        body.kill()
        body.wait(timeout=20)
    for pid, _ in marked():
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


@pytest.mark.parametrize("confinement", ["required", "supervised"])
def test_a_running_worker_and_its_whole_tree_are_dead_within_the_limit_and_nothing_is_dispatched_after(
        tmp_path, confinement):
    if confinement == "required" and host_worker_confinement() != "required":
        pytest.skip("no bubblewrap envelope on this host; the supervised case covers it")
    data = tmp_path / "data"
    data.mkdir()
    repo = make_repo(data)
    home, key, body_id, _ = make_body(tmp_path, read_roots=[data], worker_confinement=confinement)
    drop(home, signed(key, body_id, "MISSION", worker_spec(repo)))
    clone = workspace(home, WORK) / "work-orders" / ORDER / "repo" / "pkg"
    body = greg_run(tmp_path, home, driver=())
    try:
        wait_for(lambda: (clone / "worker_beat").stat().st_size and (clone / "child_beat").stat().st_size,
                 what="the worker and its child writing in the clone")
        running = marked()
        assert len(running) >= 2
        before = dispatched(home)
        measured = stop_and_measure(home, body, key, running, f"worker ({confinement})")
        sizes = [(clone / name).stat().st_size for name in ("worker_beat", "child_beat")]
        row = assert_enforced(measured, home, "worker.commission")
        assert row["mission_id"] == WORK and row["processes"] >= 2
        assert body.returncode == 0 and dispatched(home) == before and not marked()
        assert [(clone / name).stat().st_size for name in ("worker_beat", "child_beat")] == sizes

        # The interrupted run is unknown, not done; a deliberate restart asks the founder and dispatches nothing.
        assert [a["status"] for a in events(home, "mission.action")] == ["UNCERTAIN"]
        body = greg_run(tmp_path, home, "--clear-stop", driver=())
        wait_for(lambda: [r for r in events(home, "decision.requested") if r["kind"] == "RECONCILIATION"],
                 what="the reconciliation request")
        assert [a["status"] for a in events(home, "mission.action")] == ["UNCERTAIN"] and not marked()
        send_signed(home, key, "BODY_STOP", {})
        assert body.wait(timeout=LIMIT) == 0
    finally:
        end(body)


def test_an_organ_child_inside_the_turn_is_ended_by_a_phone_signed_stop_the_turn_cannot_read(tmp_path):
    home, key, body_id, data = make_body(tmp_path)
    generate_founder_key(tmp_path / "phone.pem", None)
    phone = load_founder_key(tmp_path / "phone.pem", None)
    drop(home, signed(key, body_id, "DEVICE_ENROLL", {
        "public_key": phone.public_key().public_bytes_raw().hex(), "label": "phone",
        "kinds": ["BODY_STOP"], "expires_at": horizon()}), "a-phone.json")
    dale, wmi = data / "daleobanks", data / "wmi"           # a DALEOBANKS double that never answers
    for path, text in ((dale / "services" / "context_packet.py",
                        f"import subprocess, sys, time\nsubprocess.Popen([sys.executable, '-c', "
                        f"'import time; time.sleep(600)  # {MARK}'])\ntime.sleep(600)\n"),
                       (dale / "services" / "venture_protocol.py", ""),
                       (wmi / "src" / "services" / "opportunity_intake.py", "")):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    (data / "signal.json").write_text(json.dumps({"text": "brokers wait days for proof of delivery"}))
    drop(home, signed(key, body_id, "MISSION", mission(
        "m:organs", checks=[note_check("memo", data / "never.txt", "x")], priority=90,
        strategies=[{"action_id": "exchange", "capability": "organs.exchange", "target": "deliver:memo.md",
                     "params": {"daleobanks_root": str(dale), "wmi_root": str(wmi), "signal": str(data / "signal.json"),
                                "legal_principal": "Alfonso Lopez"},
                     "advances": ["memo"], "rationale": "two organs, one memo"}],
        capabilities=["fs.read", "organs.exchange"], targets=("fs:*", "deliver:*"))), "b-organs.json")
    # A second mission is due in the same turn, after the organ: STOP must admit none of its work.
    drop(home, signed(key, body_id, "MISSION", mission(
        "m:later", checks=[note_check("note", workspace(home, "m:later") / "later.txt", "later")], priority=10,
        strategies=[write_strategy("write-later", "later.txt", "later", ["note"])],
        capabilities=["fs.read", "fs.write"])), "c-later.json")
    body = greg_run(tmp_path, home)
    try:
        child = wait_for(marked, what="the organ's own child")
        fields = _fields(next(iter(child))[0])
        assert [e["kind"] for e in events(home, "command.accepted")] == ["DEVICE_ENROLL", "MISSION", "MISSION"]
        organ = (int(fields[1]), _fields(int(fields[1]))[19])        # the organ process that started it
        before = dispatched(home)
        measured = stop_and_measure(home, body, phone, child | {organ}, "organ child, inside the turn")
        row = assert_enforced(measured, home, "organs.exchange")
        assert row["mission_id"] == "m:organs" and row["how"] in ("terminated", "killed")
        assert body.returncode == 0 and dispatched(home) == before
        assert not (workspace(home, "m:later") / "later.txt").exists()
        assert [a["status"] for a in events(home, "mission.action")] == ["UNCERTAIN"]
        [stop] = [e for e in events(home, "command.accepted") if e["kind"] == "BODY_STOP"]
        assert stop["signer"] == "device:phone"              # accepted once, by the Body's own verification
        assert (home / "STOP").exists() and events(home, "body.stop_persisted")
    finally:
        end(body)


@pytest.mark.parametrize("confined", [False, True], ids=["unconfined", "confined"])
def test_the_coding_agent_genesis_called_does_not_outlive_the_stop(tmp_path, confined):
    if confined and host_worker_confinement() != "required":
        pytest.skip("no bubblewrap network namespace on this host; the unconfined case covers it")
    from greg.body import Body, init_body
    data, home = tmp_path / "data", tmp_path / "body"
    data.mkdir()
    body_id = init_body(home, read_roots=[str(data)], confined_egress=confined)["body_id"]
    public = generate_founder_key(tmp_path / "founder.pem", None)
    key = load_founder_key(tmp_path / "founder.pem", None)
    with Body(home) as b:
        b.enroll_founder(public)
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "claude").write_text(f"#!/bin/sh\n# a coding-agent double that never answers\nexec sleep 600.{os.getpid()}\n")
    (tools / "claude").chmod(0o755)
    (data / "RUNBOOK.md").write_text("- [ ] one\n")
    spec = mission("m:runbook", checks=[{
        "check_id": "open-items", "description": "the number of open steps is known",
        "sensor": {"function": FUNCTION, "params": {"path": str(data / "RUNBOOK.md")}, "target": "fs:RUNBOOK.md"},
        "predicate": {"op": "equals", "field": "unchecked", "value": 1}}], strategies=[], ceiling="read_only",
        budget=1.0, capabilities=["fs.read", f"built.{FUNCTION}.*"], auto_attach=True)
    spec["capability_specs"] = [CONTRACT]
    drop(home, signed(key, body_id, "MISSION", spec))
    mark = f"600.{os.getpid()}"
    body = greg_run(tmp_path, home, "--builder", "claude-code", path=str(tools))
    agent = set()
    try:
        agent = wait_for(lambda: marked(mark), what="the coding agent's process")
        measured = stop_and_measure(home, body, key, agent,
                                    f"coding agent ({'confined' if confined else 'unconfined'})")
        row = assert_enforced(measured, home, "genesis.build")
        assert row["mission_id"] == "m:runbook" and body.returncode == 0
        # Its spend is unknown, so its reservation stands and no result of it was ever taken.
        assert len(events(home, "genesis.build_started")) == 1
        assert not events(home, "genesis.built") and not events(home, "genesis.build_failed")
        assert events(home, "body.stopped")[-1]["builds_unfinished"][0]["mission_id"] == "m:runbook"
    finally:
        end(body)
        for pid, _ in marked(mark):
            os.kill(pid, signal.SIGKILL)


def test_a_capability_that_blocks_inside_the_body_cannot_hold_the_body_past_the_stop(tmp_path):
    """No child can be ended here: the Body itself exits, and the restart finds an unknown outcome, not a success."""
    home, key, body_id, data = make_body(tmp_path)
    target = workspace(home, "m:block") / "never.txt"
    drop(home, signed(key, body_id, "MISSION", mission(
        "m:block", checks=[note_check("note", target, "never")],
        strategies=[write_strategy("write", "never.txt", "never", ["note"])], capabilities=["fs.read", "fs.write"])))
    body = greg_run(tmp_path, home, driver=("--block",))
    try:
        wait_for((tmp_path / "blocked").exists, what="the adapter blocking the turn")
        measured = stop_and_measure(home, body, key, set(), "in-process capability")
        assert measured["body_exit"] is not None and measured["body_exit"] < LIMIT, measured
        assert body.returncode == 0                          # deliberate: the supervisor does not restart it
        last = status(home)["last_stop"]
        assert last["forced_exit"] is True and last["confirmed"] is True and last["seconds"] < LIMIT, last
        assert (home / "STOP").exists() and not events(home, "mission.action")
    finally:
        end(body)
