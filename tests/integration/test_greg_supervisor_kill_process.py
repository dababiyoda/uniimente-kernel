"""Mission H gap G7, the supervisor: supervisord is SIGKILLed while its Body is inside a delegated worker's run.

A commodity supervisor does not take its children with it. Kill supervisord and the Body it started (`greg run`)
keeps running as an orphan, holding the ledger's writer lock. A supervisor started again (by the founder, by init or
by an installer) then starts a second `greg run` on the same home. The writer lock refuses that second Body, so
nothing is written twice. Before this change, though, the second Body exited at once. supervisord backed off and,
after ``startretries`` (about 84 minutes at the shipped 100), left the program FATAL, so nothing restarted the
Body when the orphan later died.

`greg run` now stands by. While another process holds the writer lock it waits (polling ``Body.open`` once a
second) and boots the moment the lock is free. Here, in real processes:

* supervisord runs the shipped program (``service.supervisord_program``, `greg run`) with the `codex` test double of
  tests/integration/test_greg_codex_stub_supervised.py on its PATH; a signed code_change mission commissions it and
  the stub hangs inside its WorkOrder (worker.commission, not retry-safe);
* supervisord is SIGKILLed: the orphaned Body keeps running, keeps its worker and its writer lock, and keeps beating;
* supervisord is started again: its program is RUNNING, a standby, and the Body still has booted once;
* the orphan is SIGKILLed (its worker dies with it): the standby boots, records ``body.recovered`` for the orphan's
  boot, continues the ledger from the orphan's last record with an intact chain and takes over the heartbeat;
* the in-flight commission is not repeated: it is UNCERTAIN, one RECONCILIATION is asked and nothing is dispatched
  while it is open; a signed ``reconcile_not_executed`` allows exactly one re-commission.

The founder key is a per-test Ed25519 key, not Alfonso's. The worker is a labelled test double, not a frontier CLI.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time

import pytest

from greg import service, templates
from tests.integration.test_greg_codex_stub_supervised import (
    CERT_ENV, Supervised, _stat, actions, alive, dispatches, make_repo, stub_processes, wait_for)
from tests.integration.test_greg_body_supervised import supervisor_endpoint

ROOT = Path(__file__).resolve().parents[2]
SUPERVISORD = shutil.which("supervisord")
SUPERVISORCTL = shutil.which("supervisorctl")
pytestmark = [pytest.mark.usefixtures("signed_checkout"),
              pytest.mark.skipif(SUPERVISORD is None or SUPERVISORCTL is None or not sys.platform.startswith("linux"),
                                reason="needs supervisord and supervisorctl (requirements-dev) and the Linux "
                                       "parent-death signal; no substitute supervisor is used")]


def supervise(sv: Supervised) -> subprocess.Popen:
    """Start supervisord on the shipped program (`greg run`), with the stub's directory leading its PATH."""
    server, ctl = supervisor_endpoint(sv.tmp)
    conf = sv.tmp / "supervisord.conf"
    conf.write_text(
        f"[supervisord]\nnodaemon=true\nlogfile={sv.tmp / 'supervisord.log'}\npidfile={sv.tmp / 'sd.pid'}\n"
        + server + "[rpcinterface:supervisor]\n"
        "supervisor.rpcinterface_factory = supervisor.rpcinterface:make_main_rpcinterface\n"
        + ctl + service.supervisord_program(sv.home, tick_seconds=0.3))
    env = {k: v for k, v in os.environ.items() if k not in CERT_ENV}
    env["PATH"] = f"{sv.bin}:{env.get('PATH', '/usr/bin:/bin')}"
    sv.process = subprocess.Popen([SUPERVISORD, "-c", str(conf)], cwd=ROOT, env=env,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return sv.process


def program(sv: Supervised) -> tuple[str, int | None]:
    """supervisorctl's view of the Body program: (state, pid)."""
    out = subprocess.run([SUPERVISORCTL, "-c", str(sv.tmp / "supervisord.conf"), "status", "greg-body"],
                         capture_output=True, text=True, timeout=30).stdout.split()
    state = out[1] if len(out) > 1 else "UNKNOWN"
    return state, (int(out[3].rstrip(",")) if state == "RUNNING" and len(out) > 3 else None)


def writer_held(home: Path) -> bool:
    """Whether some process holds the Body ledger's writer lock (probed, released at once)."""
    import fcntl
    with open(home / "ledger.jsonl.lock", "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return True
        fcntl.flock(lock, fcntl.LOCK_UN)
        return False


def boot_record(home: Path, boot_id: str):
    """The ledger record that holds the body.booted event of ``boot_id`` (read-only)."""
    from provenance.ledger import EvidenceLedger
    config = json.loads((home / "body.json").read_text())
    ledger = EvidenceLedger(config["constitution_hash"], str(home / "ledger.jsonl"), read_only=True, tail="ignore")
    try:
        [record] = [r for r in ledger.records if "body.booted" in json.dumps(r.payload)
                    and boot_id in json.dumps(r.payload)]
        return record
    finally:
        ledger.close()


def test_a_killed_supervisor_leaves_a_standby_that_takes_over_without_repeating_the_workers_run(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    repo = make_repo(data, oracle=True)
    sv = Supervised(tmp_path, data)
    order, cap = "add-sub", 0.5
    spec = templates.code_change(
        repo=str(repo), objective="add sub()", order=order, allowed_paths=["pkg/*", "tests/*"],
        tests=[["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_calc.py"]], budget_usd=cap,
        provider="codex", timeout_seconds=600, workspace_root=sv.home.resolve() / "workspace")
    spec["light_cone"]["budget_usd"] = 2 * cap     # the interrupted run is booked at its cap; one re-run still fits
    mid = spec["mission_id"]
    (tmp_path / "mission.json").write_text(json.dumps(spec))
    order_dir = sv.home.resolve() / "workspace" / mid.replace(":", "_") / "work-orders" / order
    partial = order_dir / "repo" / "pkg" / "partial_edit.py"

    sv.set_stub("hang-a")
    first = supervise(sv)
    orphan = standby = stub = None
    try:
        # 1. The supervised Body is inside the worker's run: the commission is claimed, the stub is still working.
        wait_for(lambda: sv.heartbeat()["state"] == "RUNNING", what="body start")
        sv.signed("mission", "submit", str(tmp_path / "mission.json"))
        orphan = wait_for(lambda: program(sv)[1], what="the supervised Body's pid")
        [stub] = wait_for(lambda: stub_processes(orphan), what="the codex test double under the Body")
        stub_started = _stat(stub)[19]
        wait_for(partial.exists, what="the stub's partial edit")
        [killed] = [d["grant_id"] for d in dispatches(sv.read(mid), mid, "commission-worker")]

        # 2. The supervisor dies. Its Body does not: it keeps its worker, its writer lock and its heartbeat.
        first.send_signal(signal.SIGKILL)
        first.wait(timeout=20)
        beat = sv.heartbeat()["at"]
        wait_for(lambda: sv.heartbeat()["at"] != beat, what="the orphan's next heartbeat")
        assert sv.heartbeat()["pid"] == orphan and alive(stub, stub_started) and writer_held(sv.home)

        # 3. A supervisor starts again. Its `greg run` stands by: RUNNING to the supervisor, writing nothing.
        supervise(sv)
        standby = wait_for(lambda: program(sv)[1], timeout=30, what="the restarted supervisor's program RUNNING "
                                                                    "(it backs off if its Body exits instead)")
        assert standby != orphan
        deadline = time.time() + 6.0
        while time.time() < deadline:            # several start windows (startsecs=1): a crash loop shows here
            assert program(sv) == ("RUNNING", standby), "the restarted supervisor's Body exits instead of standing by"
            time.sleep(0.5)
        held = sv.read(mid)
        assert len(held["body.booted"]) == 1, "the standby boots nothing while the orphan holds the ledger"
        assert sv.heartbeat()["pid"] == orphan and alive(stub, stub_started)
        sv.set_stub("normal")                    # the stub's next run, if the founder allows one, does the work

        # 4. The orphan dies, and its worker with it. The standby takes the ledger over.
        os.kill(orphan, signal.SIGKILL)
        deadline = time.time() + 10
        while alive(stub, stub_started) and time.time() < deadline:
            time.sleep(0.05)
        assert not alive(stub, stub_started), "the worker outlived its Body"
        wait_for(lambda: len(sv.read(mid)["body.booted"]) == 2, timeout=30, what="the standby's boot")
        [request] = wait_for(lambda: [r for r in sv.read(mid)["decision.requested"] if r["kind"] == "RECONCILIATION"],
                             what="the reconciliation request")
        beat = wait_for(lambda: sv.heartbeat()["pid"] == standby and sv.heartbeat(), what="the standby's heartbeat")
        time.sleep(2.0)                          # several ticks with the founder silent
        waiting = sv.read(mid)
        boot = waiting["body.booted"][1]
        assert boot["pid"] == standby and beat["boot_id"] == boot["boot_id"] and program(sv) == ("RUNNING", standby)
        [recovered] = waiting["body.recovered"]
        assert recovered["boot_id"] == boot["boot_id"]
        assert recovered["previous_unfinished_boots"] == [waiting["body.booted"][0]["boot_id"]]
        assert boot["ledger_head_at_boot"] == boot_record(sv.home, boot["boot_id"]).prev_hash, \
            "the standby's first record continues from the orphan's last"
        assert waiting["chain"][0]
        assert [d["grant_id"] for d in dispatches(waiting, mid, "commission-worker")] == [killed], \
            "the in-flight commission is not dispatched again"
        assert [(a["status"], a["grant_id"]) for a in actions(waiting, mid, "commission-worker")] == \
            [("UNCERTAIN", killed)]
        assert [r["kind"] for r in waiting["decision.requested"]] == ["RECONCILIATION"]
        assert request["authority_requested"]["grant_id"] == killed

        # 5. The founder's signed answer allows exactly one re-commission.
        sv.signed("decide", request["request_id"], "reconcile_not_executed",
                  "--reason", "the worker died with its orphaned body; nothing was collected")
        wait_for(lambda: sv.read(mid)["mission.achieved"], timeout=180, what="mission closure")
        final = sv.read(mid)
    finally:
        sv.close()
        if first.poll() is None:
            first.kill()
        for pid in (orphan, standby, stub):
            fields = _stat(pid) if pid else None
            if fields and fields[0] not in ("Z", "X"):
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass

    commissions = dispatches(final, mid, "commission-worker")
    assert len(commissions) == 2 and commissions[0]["grant_id"] == killed, "exactly one re-commission"
    grants = [d["grant_id"] for d in final["dispatch"]]
    assert len(grants) == len(set(grants)) and final["chain"][0]
    assert [r["boot_id"] for r in final["body.recovered"]] == [boot["boot_id"]]
    err = sv.home / "logs" / "body.err.log"
    assert "WriterConflict" not in (err.read_text() if err.exists() else "")
