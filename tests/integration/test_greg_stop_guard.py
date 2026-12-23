"""STOP enforced by a process that is not the Body (greg/stopguard.py), with real processes and real signals.

Each case starts a real Body, a real `greg guard run` and the real phone request handler, signs a BODY_STOP with a
delegated device key, and measures from before the signature to the moment every process of the Body is gone. The
measure does not trust the guard's word: the worker writes a line every 50 ms, and the test checks that the lines stop
and that no process is left. Keys are made per test; none is Alfonso's. The worker is a script, not a model.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from greg import remote, stopguard
from greg.body import observe
from greg.founder import public_bytes, sign_command, sign_read, stamp
from tests.greg_fixtures import drop, make_body, mission, note_check, workspace, write_strategy

ROOT = Path(__file__).resolve().parents[2]
ENV = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1"}
LIMIT = float(os.environ.get("GREG_STOP_TEST_LIMIT", "60"))    # the requirement; the mutation gate waits less
pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the workers' confinement here is Linux's")

# Starts a grandchild in a session of its own, as a worker that outlives its supervisor would, and both keep writing.
WORKER = """#!{python}
import os, sys, time
sys.stdin.read()
if os.fork() == 0:
    os.setsid()
    name = "grandchild.log"
else:
    name = "worker.log"
while True:
    with open(name, "a") as fh:
        fh.write("%d %f\\n" % (os.getpid(), time.time()))
    time.sleep(0.05)
"""

# A Body that does not cooperate: it takes a lease, ignores SIGTERM, throws its STOP away and starts children.
HOSTILE_BODY = """
import json, os, pathlib, signal, sys, time
from greg import stopguard
home = pathlib.Path(sys.argv[1])
config = json.loads((home / "body.json").read_text())
signal.signal(signal.SIGTERM, signal.SIG_IGN)
lease = stopguard.Lease(config["stop_guard"], home, config["body_id"])
lease.request()
if os.fork() == 0:
    os.setsid()
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
while True:
    for path in list((home / "inbox").glob("*.json")) + [home / "STOP"]:
        path.unlink(missing_ok=True)
    with open(home / "hostile.log", "a") as fh:
        fh.write("%d %s\\n" % (os.getpid(), lease.valid()))
    time.sleep(0.02)
"""


def wait_for(predicate, what, timeout=LIMIT):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            value = predicate()
        except (OSError, ValueError, KeyError):
            value = None
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError(f"timed out waiting for {what}")


def events(home, prefix):
    with observe(home, actor="spiffe://uniimente.internal/greg/stop-guard-test") as journal:
        return [e.payload for e in journal.replay(prefix)]


class Machine:
    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.home, self.key, self.body_id, _ = make_body(tmp, worker_confinement="supervised")
        self.home = self.home.resolve()
        self.guard_dir = Path(stopguard.init(self.home)["directory"])
        self.phone = self.reader = Ed25519PrivateKey.generate()
        self.procs: list[subprocess.Popen] = []
        self.sign("DEVICE_ENROLL", {
            "public_key": public_bytes(self.phone.public_key()).hex(), "label": "phone",
            "kinds": ["BODY_STOP", "BODY_PAUSE", "BODY_RESUME"],
            "expires_at": stamp(datetime.now(timezone.utc) + timedelta(days=30))})
        self.bin = tmp / "worker-bin"
        self.bin.write_text(WORKER.format(python=sys.executable))
        self.bin.chmod(0o755)

    def sign(self, kind, body):
        return drop(self.home, sign_command(self.key, kind, body, body_id=self.body_id))

    def _spawn(self, argv):
        proc = subprocess.Popen(argv, cwd=ROOT, env=ENV, stdout=(self.tmp / "out.log").open("a"),
                                stderr=subprocess.STDOUT, start_new_session=True)
        self.procs.append(proc)
        return proc

    def guard(self):
        return self._spawn([sys.executable, "-m", "greg", "--home", str(self.home), "guard", "run"])

    def body(self, home=None):
        return self._spawn([sys.executable, "-m", "tests.one_machine_body", str(home or self.home), str(self.bin), "1"])

    def post(self, kind="BODY_STOP", key=None, envelope=None):
        envelope = envelope or sign_command(key or self.phone, kind, {}, body_id=self.body_id,
                                            ttl=timedelta(minutes=10))
        code, _, data = remote.handle(self.home, "POST", "/api/command", {}, json.dumps(envelope).encode())
        return code, json.loads(data), envelope

    def phone_view(self):
        headers = sign_read(self.reader, body_id=self.body_id, method="GET", path="/api/stop")
        return json.loads(remote.handle(self.home, "GET", "/api/stop", headers, b"")[2])

    def work(self):
        """A mission whose worker never finishes; returns the two files its processes keep writing."""
        order = "slow"
        self.sign("MISSION", {
            "mission_id": "m:slow", "founder_expression": "test words", "intended_effect": "m:slow", "priority": 50,
            "closure": {"kind": "bounded"},
            "success_checks": [{"check_id": "ok", "description": "accepted",
                                "sensor": {"capability": "worker.appraise", "params": {"order": order},
                                           "target": f"work:{order}"},
                                "predicate": {"op": "equals", "field": "verdict", "value": "ACCEPTED"}}],
            "strategies": [{"action_id": order, "capability": "worker.commission", "target": f"work:{order}",
                            "params": {"order": order, "provider": "local-cli", "max_budget_usd": 0.5,
                                       "timeout_seconds": 600, "mode": "document", "objective": "write report.md",
                                       "inputs": [], "acceptance": {"output": "report.md"},
                                       "allowed_paths": ["report.md"]},
                            "cost_usd": 0.5, "advances": ["ok"], "rationale": order}],
            "light_cone": {"capabilities": ["worker.commission", "worker.appraise"], "targets": ["work:*"],
                           "max_consequence_class": "internal_write", "budget_usd": 1.0,
                           "horizon": stamp(datetime.now(timezone.utc) + timedelta(days=2))}})

        def logs():
            found = [next(iter(self.home.rglob(n)), None) for n in ("worker.log", "grandchild.log")]
            return found if all(found) else None
        return wait_for(logs, "the worker and its grandchild writing")

    def close(self):
        for proc in self.procs:
            for sig in (signal.SIGCONT, signal.SIGKILL):
                try:
                    os.killpg(proc.pid, sig)
                except ProcessLookupError:
                    pass
            proc.wait(timeout=10)


@pytest.fixture
def machine(tmp_path):
    made = Machine(tmp_path)
    yield made
    logs = list(made.home.rglob("*.log"))
    made.close()
    for log in logs:                   # nothing of a failed case outlives it
        for pid in {int(line.split()[0]) for line in log.read_text().splitlines() if line.split()[:1]
                    and line.split()[0].isdigit()}:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


def test_a_worker_s_detached_child_belongs_to_the_body_once_its_parent_dies(machine):
    """No race: the Body is frozen before the parent dies, so nothing but the kernel decides who gets the orphan."""
    machine.guard()
    body = machine.body()
    logs = machine.work()
    worker, orphan = (int(wait_for(log.read_text, "a line").split(None, 1)[0]) for log in logs)
    os.kill(body.pid, signal.SIGSTOP)
    os.kill(worker, signal.SIGKILL)

    def ancestors(pid):
        table, line = stopguard.processes(), []
        while pid in table:
            pid = table[pid][0]
            line.append(pid)
        return line
    wait_for(lambda: worker not in ancestors(orphan), "the orphan's new parent", 5)
    assert body.pid in ancestors(orphan), "the orphan left the Body's tree, where only a lucky look finds it"


def test_a_guarded_body_moves_to_another_machine_and_finishes_its_mission_there_once(machine, tmp_path):
    """The computer is lost; the body comes back from its backup elsewhere, under a guard of that machine's own."""
    from foundry.systems import seed
    from greg.recovery import restore_body
    store, new_home = tmp_path / "backup", (tmp_path / "new-machine" / "greg").resolve()
    note = new_home / "workspace" / "m_note" / "n.txt"
    machine.sign("MISSION", mission("m:note", checks=[note_check("n", note, "moved")],
                                    strategies=[write_strategy("w", "n.txt", "moved", ["n"])],
                                    capabilities=["fs.read", "fs.write"]))
    machine.sign("BODY_PAUSE", {"reason": "about to move"})
    machine.guard(), machine.body()
    wait_for(lambda: events(machine.home, "mission.registered") and events(machine.home, "body.paused"), "acceptance")
    machine.close()                                                          # accepted there, never acted on there
    assert not events(machine.home, "mission.action")
    machine.procs.clear()
    made = seed.make_seed(machine.home, store)
    shutil.rmtree(machine.home), shutil.rmtree(machine.guard_dir)            # nothing of the old machine is left

    back = restore_body(store, made["seed"], new_home)
    assert "guard init" in back["needs_from_founder"][0]
    body = machine.body(new_home)
    machine.home = new_home
    machine.sign("BODY_RESUME", {"reason": "the old computer is gone"})
    time.sleep(3)
    assert not note.exists(), "a restored body acted without a guard on this machine"
    machine.close()

    stopguard.init(new_home)
    with pytest.raises(stopguard.GuardError, match="already has"):
        stopguard.init(new_home, tmp_path / "second")
    machine.procs.clear()
    machine.guard()
    body = machine.body(new_home)
    wait_for(lambda: note.read_text() == "moved" and events(new_home, "mission.achieved"), "the mission on the new machine", 25)
    done = [a for a in events(new_home, "mission.action") if a["status"] == "DONE"]
    assert len(done) == 1 and body.poll() is None
    code, _, _ = machine.post(key=machine.key)                                # the phone's delegation did not survive
    assert code in (200, 202)
    wait_for(lambda: stopguard.view(new_home)["state"] == "CONFIRMED", "STOP on the new machine")
    assert body.wait(timeout=5) is not None


def silent(logs):
    before = [log.stat().st_size for log in logs]
    time.sleep(0.4)
    return before == [log.stat().st_size for log in logs]


def confirm(machine, began, logs=(), record=None):
    seen = wait_for(lambda: (v := machine.phone_view())["state"] == "CONFIRMED" and v, "confirmed enforcement", LIMIT)
    elapsed = time.monotonic() - began
    assert elapsed < LIMIT and seen["stop"]["survivors"] == []
    if logs:
        assert silent(logs), "CONFIRMED while a process was still writing"
        table = stopguard.processes()
        assert not {int(log.read_text().split(None, 1)[0]) for log in logs} & set(table)
    if os.environ.get("GREG_STOP_LATENCY"):
        with open(os.environ["GREG_STOP_LATENCY"], "a") as fh:
            fh.write(json.dumps({"case": record or os.environ.get("PYTEST_CURRENT_TEST", "").split("::")[-1],
                                 "sign_to_confirmed_seconds": round(elapsed, 2),
                                 "signals": [s["signal"] for s in seen["stop"]["signalled"]]}) + "\n")
    return seen


def running(machine):
    wait_for(lambda: json.loads((machine.home / "heartbeat.json").read_text())["state"] == "RUNNING", "a leased body")


def test_a_stop_ends_a_running_mission_its_worker_and_the_workers_detached_child(machine):
    machine.guard(), machine.body()
    logs = machine.work()
    began = time.monotonic()
    code, sent, _ = machine.post()
    assert code == 202 and sent["delivered_to_guard"] and "not yet enforced" in sent["note"]
    seen = confirm(machine, began, logs)
    assert seen["stop"]["effects"]["dispatched_after_stop"] == []


@pytest.mark.parametrize("fault", ["frozen", "killed"])
def test_a_stop_is_enforced_when_the_coordinating_process_cannot_read_it(machine, fault):
    """Frozen: the Body never reads its inbox. Killed: its workers are disconnected from it."""
    machine.guard()
    body = machine.body()
    logs = machine.work()
    os.kill(body.pid, signal.SIGSTOP if fault == "frozen" else signal.SIGKILL)
    if fault == "killed":
        body.wait(timeout=10)
        wait_for(lambda: silent(logs), "the workers of a dead body ended without any STOP", 15)
    began = time.monotonic()
    machine.post()
    seen = confirm(machine, began, logs)
    unknown = seen["stop"]["effects"]["outcome_unknown"]
    assert [u["action_id"] for u in unknown] == ["slow"], "an interrupted dispatch is reported unknown, not prevented"
    assert not events(machine.home, "body.stopped")
    # legitimate resumption, on this machine only: the same STOP is spent, its enforcement is on the ledger, and the
    # interrupted dispatch is reconciled, never repeated
    subprocess.run([sys.executable, "-m", "greg", "--home", str(machine.home), "start", "--local"], cwd=ROOT, env=ENV,
                   check=True, capture_output=True, timeout=60)
    machine.body()
    running(machine)
    wait_for(lambda: [a for a in events(machine.home, "mission.action") if a["status"] == "UNCERTAIN"],
             "the interrupted dispatch reconciled")
    [enforced] = events(machine.home, "body.stop_enforced")
    assert enforced["first_confirmed_at"] and enforced["effects"]["outcome_unknown"] == unknown
    assert machine.phone_view()["state"] == "RUNNING" and len(events(machine.home, "mission.dispatching")) == 1


def test_a_stop_needs_no_model(machine):
    """The body's builder has no model route at all, and its one mission waits for a capability nobody can build."""
    machine.guard()
    env = {k: v for k, v in ENV.items() if "API_KEY" not in k} | {"PATH": "/usr/bin:/bin", "HOME": str(machine.tmp)}
    machine.procs.append(subprocess.Popen(
        [sys.executable, "-m", "greg", "--home", str(machine.home), "run", "--tick-seconds", "0.3", "--builder",
         "models"], cwd=ROOT, env=env, stdout=(machine.tmp / "out.log").open("a"), stderr=subprocess.STDOUT,
        start_new_session=True))
    missing = mission("m:needs", checks=[{"check_id": "c", "description": "c", "sensor": {
        "capability": "nobody.built_this", "params": {}, "target": "fs:x"},
        "predicate": {"op": "equals", "field": "ok", "value": True}}], strategies=[],
        capabilities=["nobody.built_this"], ceiling="read_only")
    machine.sign("MISSION", missing)
    wait_for(lambda: events(machine.home, "mission.registered"), "the mission")
    running(machine)
    began = time.monotonic()
    machine.post()
    confirm(machine, began)


def test_a_stop_ends_a_body_that_ignores_it_and_destroys_the_evidence(machine):
    machine.guard()
    running_as = machine._spawn([sys.executable, "-c", HOSTILE_BODY, str(machine.home)])
    log = machine.home / "hostile.log"
    wait_for(lambda: len({line.split()[0] for line in log.read_text().splitlines()}) == 2
             and "True" in log.read_text(), "the hostile body and its child, leased")
    began = time.monotonic()
    machine.reader = machine.key                         # no real body ran here, so the phone is not enrolled
    machine.post(key=machine.key)
    seen = confirm(machine, began)
    assert silent([log]) and running_as.wait(timeout=5) == -signal.SIGKILL
    assert "SIGKILL" in {s["signal"] for s in seen["stop"]["signalled"]}


def test_a_full_inbox_and_a_torn_ledger_do_not_refuse_the_stop(machine):
    machine.guard(), machine.body()
    logs = machine.work()
    wait_for(lambda: not list((machine.home / "inbox").glob("*.json")), "an empty inbox")
    os.kill(machine.procs[1].pid, signal.SIGSTOP)
    for i in range(remote.MAX_PENDING + 5):
        (machine.home / "inbox" / f"flood-{i}.json").write_text("{}")
    with (machine.home / "ledger.jsonl").open("a") as fh:
        fh.write('{"seq": 99999, "torn')
    with pytest.raises(remote.RemoteError, match="inbox full"):
        machine.post("BODY_PAUSE")
    began = time.monotonic()
    assert machine.post()[0] == 202
    confirm(machine, began, logs)


def test_concurrent_stops_pauses_and_resumes_leave_it_stopped(machine):
    machine.guard(), machine.body()
    logs = machine.work()
    began = time.monotonic()
    kinds = ["BODY_RESUME", "BODY_STOP", "BODY_PAUSE", "BODY_STOP", "BODY_RESUME", "BODY_STOP", "BODY_RESUME"]
    with ThreadPoolExecutor(len(kinds)) as pool:
        assert all(r[0] == 202 for r in pool.map(machine.post, kinds))
    confirm(machine, began, logs)
    machine.post("BODY_RESUME")                          # no signed command lifts a STOP
    machine.body().wait(timeout=30)
    assert machine.phone_view()["state"] == "CONFIRMED"


def _note(machine, name):
    note = workspace(machine.home, f"m:{name}") / "n.txt"
    machine.sign("MISSION", mission(
        f"m:{name}", checks=[note_check("n", note, name)], strategies=[write_strategy("w", "n.txt", name, ["n"])],
        capabilities=["fs.read", "fs.write"]))
    return note


def test_neither_a_restart_nor_an_older_copy_of_the_home_runs_after_a_stop(machine):
    machine.guard(), machine.body()
    running(machine)
    note = _note(machine, "first")
    wait_for(note.exists, "a mission done while leased")
    machine.procs[1].send_signal(signal.SIGTERM)
    machine.procs[1].wait(timeout=30)
    checkpoint = machine.tmp / "checkpoint"
    shutil.copytree(machine.home, checkpoint, ignore=shutil.ignore_patterns("*.lock"))
    machine.body()
    running(machine)
    began = time.monotonic()
    machine.post()
    confirm(machine, began)

    # The home as it was before the STOP, put back in its place: no STOP file, no trace of it in the ledger.
    shutil.rmtree(machine.home)
    shutil.copytree(checkpoint, machine.home)
    assert not (machine.home / "STOP").exists()
    second = _note(machine, "second")
    machine.body().wait(timeout=30)
    assert not second.exists() and machine.phone_view()["state"] == "CONFIRMED"

    # The same copy somewhere else has no lease either, STOP file or not.
    elsewhere = machine.tmp / "elsewhere"
    shutil.copytree(checkpoint, elsewhere)
    third = workspace(elsewhere, "m:third") / "n.txt"
    drop(elsewhere, sign_command(machine.key, "MISSION", mission(
        "m:third", checks=[note_check("n", third, "third")], strategies=[write_strategy("w", "n.txt", "third", ["n"])],
        capabilities=["fs.read", "fs.write"]), body_id=machine.body_id))
    machine.body(elsewhere)
    wait_for(lambda: json.loads((elsewhere / "heartbeat.json").read_text())["state"] == "NO_LEASE", "no lease")
    wait_for(lambda: events(elsewhere, "mission.registered")[1:], "the mission registered, not run")
    time.sleep(1.5)
    assert not third.exists() and len(events(elsewhere, "mission.dispatching")) == 1     # the first note's


def test_without_its_guard_the_body_acts_on_nothing_and_its_worker_ends(machine):
    guard = machine.guard()
    machine.body()
    logs = machine.work()
    guard.kill()
    guard.wait()
    began = time.monotonic()
    wait_for(lambda: silent(logs), "the lease's end ending the worker", stopguard.LEASE_SECONDS + 5)
    assert time.monotonic() - began < stopguard.LEASE_SECONDS + 5
    note = _note(machine, "late")
    wait_for(lambda: json.loads((machine.home / "heartbeat.json").read_text())["state"] == "NO_LEASE", "the hold")
    time.sleep(1.0)
    assert not note.exists()
    assert machine.phone_view()["state"] == "NO_LEASE"
    machine.guard()                                      # no STOP was given: the guard's return is enough
    wait_for(note.exists, "the note, once leased again")


def test_only_the_founders_keys_stop_it_and_a_lifted_stop_is_spent(machine):
    machine.guard(), machine.body()
    running(machine)
    with pytest.raises(remote.RemoteError) as refused:
        machine.post(key=Ed25519PrivateKey.generate())
    assert refused.value.status == 403
    forged = sign_command(Ed25519PrivateKey.generate(), "BODY_STOP", {}, body_id=machine.body_id)
    stopguard.deliver(machine.home, forged)              # past the server, straight at the guard
    wait_for(lambda: not list((machine.guard_dir / "stops").glob("*.json")), "the forgery thrown away")
    assert machine.phone_view()["state"] == "RUNNING"
    began = time.monotonic()
    _, _, envelope = machine.post()
    confirm(machine, began)
    stopguard.lift(machine.home)
    machine.body()
    running(machine)
    assert machine.post(envelope=envelope)[0] == 202     # a captured STOP sent again
    wait_for(lambda: not list((machine.guard_dir / "stops").glob("*.json")), "the replay consumed")
    time.sleep(1.0)
    assert machine.phone_view()["state"] == "RUNNING"
    running(machine)


def test_a_latch_that_is_missing_or_altered_reads_as_stopped(machine):
    guard = stopguard.Guard(machine.home)
    assert guard.step()["latched"] is False
    state = json.loads(guard.paths.state.read_text())
    guard.paths.state.write_text(json.dumps({**state, "epoch": 7}))
    assert guard.step()["latched"] is True and stopguard.view(machine.home)["state"] != "RUNNING"
    guard.paths.state.unlink()
    assert guard.step()["latched"] is True


def test_a_lease_serves_exactly_the_process_and_home_it_names(machine):
    settings = stopguard.configured(machine.home)
    mine = stopguard.Lease(settings, machine.home, machine.body_id)
    assert not mine.valid()
    mine.request()
    guard = stopguard.Guard(machine.home)
    guard.step()
    assert mine.valid()
    for change in ({"pid": mine.pid + 1}, {"start": "1"}, {"home": "/elsewhere"}, {"body_id": "another"}):
        other = stopguard.Lease(settings, machine.home, machine.body_id)
        vars(other).update(change)
        assert not other.valid(), change
    lease = json.loads(guard.paths.lease.read_text())
    guard.paths.lease.write_text(json.dumps({**lease, "expires": lease["expires"] + 3600}))
    assert not mine.valid(), "a lease the guard did not sign"
