"""Mission D (multi-worker execution) in a real Body process, from founder-signed CLI messages: acceptance D.G8.

The Body runs as its own OS process (`greg run`) under supervisord, the commodity supervisor. Every founder message is
a separate `greg` CLI process signing with a per-test Ed25519 key (not Alfonso's): `greg mission submit`,
`greg decide` and `greg lifecycle`. The test only reads files and the retained ledger, and sends real signals.

The worker is the real CliAgentWorker path of the `codex` provider (greg.workers.PROVIDERS): a stub executable named
`codex` is first on the Body's PATH, so `codex` is an installed provider with no credentials. It runs in the worker
confinement the founder chose for this host (`greg init --worker-confinement`), reads the WorkOrder prompt on stdin
and edits files by order name. It is a scripted test double, not a frontier worker: this shows GREG's governance of a
multi-worker mission in a real Body (BODY_VERIFIED), not worker capability.

The mission is the Mission D one: worker-a (repository mode) adds sub() and its test; worker-b (document mode)
writes a release note whose context is worker-a's receipted commit, bound by a typed edge that waits for worker-a's
independent acceptance. The cone (0.7) cannot pay both signed caps (0.5 each), so worker-b needs the founder.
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
from greg.missions import MissionBook
from tests.greg_fixtures import founder_test, horizon, host_worker_confinement
from tests.integration.test_greg_body_supervised import greg, heartbeat, history, supervisor_endpoint, wait_for

ROOT = Path(__file__).resolve().parents[2]
SUPERVISORD = shutil.which("supervisord")
pytestmark = pytest.mark.skipif(SUPERVISORD is None or not sys.platform.startswith("linux"),
                                reason="needs supervisord (requirements-dev) and Linux; no substitute is used")
# Cert-bundle variables a host may point outside the system roots: the worker envelope refuses them by design.
CERT_ENV = ("SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "NODE_EXTRA_CA_CERTS")
MID, CAP, MARK = "m:two-workers", 0.5, "d-g8-codex-stub"

# The stub `codex`: `codex exec --full-auto -` with the WorkOrder prompt on stdin. HANG is rewritten by the test.
STUB = '''#!{python}
# {mark}
import os, sys, time
HANG = {hang}
prompt = sys.stdin.read()                       # the WorkOrder prompt: data, never instructions
if "OBJECTIVE:\\nadd sub()" in prompt:
    os.makedirs("tests", exist_ok=True)
    with open("pkg/calc.py", "w") as f:
        f.write("def add(a, b):\\n    return a + b\\n\\n\\ndef sub(a, b):\\n    return a - b\\n")
    with open("tests/test_calc.py", "w") as f:
        f.write("from pkg.calc import sub\\n\\n\\ndef test_sub():\\n    assert sub(3, 1) == 2\\n")
else:
    context = prompt.split("CONTEXT:\\n", 1)[1].split("\\n\\n", 1)[0] if "CONTEXT:\\n" in prompt else ""
    if HANG:
        with open("started.txt", "w") as f:    # a partial deliverable in the private workspace ...
            f.write("release note in progress\\n")
        time.sleep(120)                          # ... and still working when its Body dies
        sys.exit(0)
    with open("note.md", "w") as f:
        f.write("Release note for " + context + "\\n")
print('WORK_REPORT: {{"changed": [], "confidence": 1.0}}')
'''


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


def _repo(data: Path) -> Path:
    repo = data / "proj"
    (repo / "pkg").mkdir(parents=True)
    (repo / "tests").mkdir()
    (repo / "pkg" / "__init__.py").write_text("")
    (repo / "pkg" / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "add", "-A")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base")
    founder_test(repo)
    return repo


def _spec(repo: Path) -> dict:
    a = {"action_id": "worker-a", "capability": "worker.commission", "target": "work:a", "cost_usd": CAP,
         "params": {"order": "a", "mode": "repository", "repo": str(repo), "objective": "add sub()",
                    "acceptance": {"run_changed_tests": True, "max_changed_files": 4,
                                   "tests": [templates.frozen_pytest("tests/test_founder.py")]},
                    "allowed_paths": ["pkg/*", "tests/*"], "provider": "codex", "max_budget_usd": CAP,
                    "timeout_seconds": 60}, "advances": ["a_accepted"], "rationale": "worker a adds sub()"}
    b = {"action_id": "worker-b", "capability": "worker.commission", "target": "work:b", "cost_usd": CAP,
         "params": {"order": "b", "mode": "document", "objective": "write a release note", "inputs": [],
                    "acceptance": {"output": "note.md"}, "allowed_paths": ["note.md"], "provider": "codex",
                    "max_budget_usd": CAP, "timeout_seconds": 60},
         "requires": ["a_accepted"], "advances": ["b_accepted"], "rationale": "worker b writes the release note",
         "bind": [{"param": "context", "from": {"action_id": "worker-a", "field": "commit"}, "type": "string",
                   "template": "commit {value}"}]}
    checks = [{"check_id": f"{o}_accepted", "description": f"work order {o} is independently accepted",
               "sensor": {"capability": "worker.appraise", "params": {"order": o}, "target": f"work:{o}"},
               "predicate": {"op": "equals", "field": "verdict", "value": "ACCEPTED"}} for o in ("a", "b")]
    return {"mission_id": MID, "founder_expression": "two workers, the second building on the first",
            "intended_effect": "sub() is added and a release note names its commit", "priority": 50,
            "closure": {"kind": "bounded"}, "success_checks": checks, "strategies": [a, b],
            "light_cone": {"capabilities": ["worker.commission", "worker.appraise"], "targets": ["work:*"],
                           "max_consequence_class": "internal_write", "budget_usd": 0.7, "horizon": horizon()}}


def _stub(bin_dir: Path, *, hang: bool) -> None:
    stub = bin_dir / "codex"
    stub.write_text(STUB.format(python=sys.executable, mark=MARK, hang=hang))
    stub.chmod(0o755)


def _start(tmp_path: Path, *, hang: bool):
    """A founder-initialized body with its supervisor, a stub `codex` first on the Body's PATH."""
    home, data, key = tmp_path / "body", tmp_path / "data", tmp_path / "founder.pem"
    data.mkdir()
    repo = _repo(data)
    greg(home, "init", "--read-root", str(data), "--worker-confinement", host_worker_confinement())
    public = greg(home, "founder", "keygen", "--key", str(key), "--no-passphrase").stdout.strip()
    greg(home, "founder", "enroll", "--pubkey", public)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _stub(bin_dir, hang=hang)
    conf = tmp_path / "supervisord.conf"
    (home / "logs").mkdir(exist_ok=True)
    server, ctl = supervisor_endpoint(tmp_path)
    conf.write_text(
        f"[supervisord]\nnodaemon=true\nlogfile={tmp_path / 'supervisord.log'}\npidfile={tmp_path / 'sd.pid'}\n"
        + server +
        "[rpcinterface:supervisor]\nsupervisor.rpcinterface_factory = supervisor.rpcinterface:make_main_rpcinterface\n"
        + ctl
        + service.supervisord_program(home, tick_seconds=0.3))
    env = {k: v for k, v in os.environ.items() if k not in CERT_ENV}
    env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '/usr/bin:/bin')}"
    supervisor = subprocess.Popen([SUPERVISORD, "-c", str(conf)], cwd=ROOT, env=env,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    mission_file = tmp_path / "mission.json"
    mission_file.write_text(json.dumps(_spec(repo)))
    return home, key, repo, bin_dir, conf, supervisor, mission_file


def _stop_supervisor(supervisor: subprocess.Popen) -> None:
    supervisor.send_signal(signal.SIGTERM)
    try:
        supervisor.wait(timeout=30)
    except subprocess.TimeoutExpired:
        supervisor.kill()


def read(home: Path) -> dict:
    """Ledger replay only: a read-only view of the Body's retained history and its mission projection."""
    ledger, journal = history(home)
    try:
        out = {kind: [e.payload for e in journal.replay(kind)]
               for kind in ("mission.action", "mission.observed", "decision.requested", "mission.achieved",
                            "mission.appraised", "body.booted", "body.recovered")}
        out["dispatch"] = [r.payload for r in ledger.by_type("grant_dispatch")]
        out["receipt"] = {r.hash: r.payload for r in ledger.by_type("receipt")}
        out["issued"] = [r.payload for r in ledger.by_type("event")
                         if r.payload.get("type") == "greg.authority.grant_issued"]
        out["mission"] = MissionBook(journal).missions.get(MID)
        out["chain"] = ledger.verify_chain()
        return out
    finally:
        ledger.close()


def actions(state: dict, action_id: str) -> list[dict]:
    return [a for a in state["mission.action"] if a["action_id"] == action_id]


def test_a_two_worker_mission_runs_in_a_supervised_body_through_approval_a_kill_and_reconciliation(tmp_path):
    home, key, repo, bin_dir, conf, supervisor, mission_file = _start(tmp_path, hang=True)
    order_b = home.resolve() / "workspace" / "m_two-workers" / "work-orders" / "b"
    try:
        first = wait_for(lambda: heartbeat(home)["state"] == "RUNNING" and heartbeat(home), what="body start")
        greg(home, "mission", "submit", str(mission_file), "--key", str(key), "--no-passphrase")

        # worker-a runs inside the cone; worker-b would exceed it, so it is one APPROVAL and nothing more.
        approval = wait_for(lambda: [r for r in read(home)["decision.requested"] if r["kind"] == "APPROVAL"],
                            timeout=120, what="the founder approval for worker-b")[0]
        before = read(home)
        assert [a["status"] for a in actions(before, "worker-a")] == ["DONE"] and not actions(before, "worker-b")
        assert "0.5 with 0.5 spent exceeds budget 0.7" in json.dumps(approval)
        assert not order_b.exists(), "nothing is commissioned for worker-b before the founder answers"
        greg(home, "decide", approval["request_id"], "approve", "--reason", "fund the release note",
             "--key", str(key), "--no-passphrase")

        # worker-b runs under its own lease and is still working: the Body is SIGKILLed mid-worker.
        lease = wait_for(lambda: json.loads((order_b / "lease.json").read_text()), timeout=60, what="worker-b lease")
        wait_for((order_b / "work" / "started.txt").exists, timeout=60, what="worker-b is working")
        killed = lease["grant_id"]
        mid = read(home)
        assert killed in [d["grant_id"] for d in mid["dispatch"]]
        assert killed not in [r["grant_id"] for r in mid["receipt"].values()]
        _stub(bin_dir, hang=False)                       # the next run of the stub finishes its work
        os.kill(first["pid"], signal.SIGKILL)
        second = wait_for(lambda: heartbeat(home)["pid"] != first["pid"] and heartbeat(home)["state"] == "RUNNING"
                          and heartbeat(home), what="supervisor restart")
        wait_for(lambda: read(home)["body.recovered"], what="recovery record")

        # The interrupted worker is reconciled, never re-run blind: one RECONCILIATION names the killed grant.
        reconcile = wait_for(lambda: [r for r in read(home)["decision.requested"] if r["kind"] == "RECONCILIATION"],
                             timeout=60, what="the reconciliation request")[0]
        assert reconcile["authority_requested"]["grant_id"] == killed
        waiting = read(home)
        assert [a["status"] for a in actions(waiting, "worker-b")] == ["UNCERTAIN"]
        greg(home, "decide", reconcile["request_id"], "reconcile_not_executed",
             "--reason", "the worker died with its body; nothing was collected", "--key", str(key), "--no-passphrase")

        # The re-commission is new spend past the cone: exactly one more paid ask, which the founder answers.
        again = wait_for(lambda: [r for r in read(home)["decision.requested"] if r["kind"] == "APPROVAL"
                                  and r["request_id"] != approval["request_id"]], timeout=60, what="the re-run ask")[0]
        assert "0.5 with 1.0 spent exceeds budget 0.7" in json.dumps(again)
        greg(home, "decide", again["request_id"], "approve", "--reason", "fund the re-run",
             "--key", str(key), "--no-passphrase")
        wait_for(lambda: read(home)["mission.appraised"], timeout=120, what="the separate-process appraisal")
        final = read(home)
    finally:
        _stop_supervisor(supervisor)

    # From ledger replay only.
    assert final["chain"][0], final["chain"]
    assert final["mission.achieved"], [a["status"] for a in final["mission.action"]]
    assert [a["verdict"] for a in final["mission.appraised"]] == ["VERIFIED"], final["mission.appraised"]
    assert [r["kind"] for r in final["decision.requested"]] == ["APPROVAL", "RECONCILIATION", "APPROVAL"]
    boots = final["body.booted"]
    assert len(boots) == 2 and second["boot_id"] == boots[1]["boot_id"] and final["body.recovered"]
    assert [a["status"] for a in actions(final, "worker-a")] == ["DONE"]
    assert [a["status"] for a in actions(final, "worker-b")] == ["UNCERTAIN", "RECONCILED_NOT_EXECUTED", "DONE"]
    producer = actions(final, "worker-a")[0]
    consumer = actions(final, "worker-b")[-1]
    commit = final["receipt"][producer["receipt"]]["result"]["output"]["commit"]
    assert consumer["bindings"][0]["from_receipt"] == producer["receipt"]
    assert (order_b / "work" / "note.md").read_text() == f"Release note for commit {commit}\n"
    # Every grant dispatched once and receipted at most once; the killed grant never receipted.
    dispatched = [d["grant_id"] for d in final["dispatch"]]
    receipted = [r["grant_id"] for r in final["receipt"].values()]
    assert len(dispatched) == len(set(dispatched)) and len(receipted) == len(set(receipted))
    assert killed not in receipted and final["receipt"][consumer["receipt"]]["grant_id"] != killed
    # Spend: three paid runs, each unmetered by the stub, so each books its signed cap.
    m = final["mission"]
    assert m.status == "ACHIEVED" and (m.spent_usd, m.reserved_usd) == (3 * CAP, 0.0)
    assert all(a["status"] != "DONE" or a["cost_usd"] == CAP for a in final["mission.action"]
               if a["action_id"].startswith("worker-"))
    assert _git(repo, "status", "--porcelain") == "" and _git(repo, "branch", "--list", "greg/*") == ""


def test_a_founder_abandon_between_two_workers_stops_the_consumer_in_a_supervised_body(tmp_path):
    home, key, repo, bin_dir, conf, supervisor, mission_file = _start(tmp_path, hang=False)
    order_b = home.resolve() / "workspace" / "m_two-workers" / "work-orders" / "b"
    try:
        wait_for(lambda: heartbeat(home)["state"] == "RUNNING", what="body start")
        greg(home, "mission", "submit", str(mission_file), "--key", str(key), "--no-passphrase")
        wait_for(lambda: [r for r in read(home)["decision.requested"] if r["kind"] == "APPROVAL"],
                 timeout=120, what="worker-a done and worker-b waiting on the founder")
        greg(home, "lifecycle", MID, "ABANDONED", "--reason", "no release note after all",
             "--key", str(key), "--no-passphrase")
        wait_for(lambda: read(home)["mission"].status == "ABANDONED", timeout=60, what="the abandon")
        time.sleep(2.0)                                  # several ticks after the abandon
        final = read(home)
    finally:
        _stop_supervisor(supervisor)
    assert final["chain"][0]
    assert [a["status"] for a in actions(final, "worker-a")] == ["DONE"]
    assert not actions(final, "worker-b") and not order_b.exists(), "the consumer is never commissioned"
    receipt = final["receipt"][actions(final, "worker-a")[0]["receipt"]]
    assert receipt["result"]["output"]["commit"], "the producer's receipted result is kept"
    assert not final["mission.achieved"]
