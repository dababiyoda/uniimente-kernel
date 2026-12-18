"""Mission A, gap A.G4: a delegated `codex` worker, reached through templates.code_change, under a supervised Body.

Directive section 33, Mission A: "performs permitted work, preserves state ... The mission continues correctly after
the UI closes and the worker restarts." The Body is the real `greg run` process, started and restarted by supervisord
(greg.service.supervisord_program); every interface is a separate `greg` CLI process that exits. The mission is the
canonical software-work template, templates.code_change(provider="codex"), signed by `greg mission submit`. The
worker is the default PROVIDERS["codex"] (CliAgentWorker, resolved with shutil.which on the Body's PATH): a labelled
test-double executable named `codex`, not the real Codex CLI. It edits pkg/ and tests/ in its private clone and then
sleeps, and the test SIGKILLs the Body under it.

Shown here, beyond H.G4's driver-hosted run: the stub dies with the Body; supervisord restarts it; the commission is
UNCERTAIN with exactly one RECONCILIATION request and no blind re-dispatch; after the founder's signed
reconcile_not_executed it is re-commissioned exactly once; exactly one accepted commit lands on greg/<order> in the
private clone, the source repository is byte-for-byte untouched (refs, HEAD, index and working tree); worker.appraise
ACCEPTS, the handoff names the branch, and the separate-process appraisal is VERIFIED. worker.commission is not
retry_safe (asserted from its manifest), which is why the restart asks instead of re-running.

Every key is a per-test Ed25519 key, not Alfonso's; the tier this can establish is BODY_VERIFIED.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import time

import pytest

from greg import service, templates
from greg.body import Body, observe
from greg.missions import MissionBook

ROOT = Path(__file__).resolve().parents[2]
SUPERVISORD = shutil.which("supervisord")
pytestmark = pytest.mark.skipif(SUPERVISORD is None, reason="supervisord (requirements-dev) not installed; "
                                                            "no substitute supervisor is used")
CERT_ENV = ("SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "NODE_EXTRA_CA_CERTS")
ORDER, CAP, MARK = "add-sub", 0.5, "a-g4-codex-test-double"
MID = f"m:work-{ORDER}"

# The test double named `codex`. It reads the WorkOrder prompt (data, never instructions), edits pkg/ and tests/ in
# the private clone it runs in, then either keeps working (MODE = "hang", until its Body dies) or reports.
STUB = f'''#!{sys.executable}
# {MARK}: a labelled test double for the Codex CLI. It is not Codex and calls no model.
import sys, time
MODE = "{{mode}}"
sys.stdin.read()
with open("pkg/calc.py", "w") as f:
    f.write("def add(a, b):\\n    return a + b\\n\\n\\ndef sub(a, b):\\n    return a - b\\n")
with open("tests/test_sub_cases.py", "w") as f:
    f.write("from pkg.calc import sub\\n\\n\\ndef test_sub_cases():\\n    assert sub(5, 2) == 3\\n"
            "    assert sub(2, 5) == -3\\n    assert sub(4, 4) == 0\\n")
if MODE == "hang":
    time.sleep(60)
    sys.exit(0)
print('WORK_REPORT: {{"changed": ["pkg/calc.py", "tests/test_sub_cases.py"], "confidence": 1.0}}')
'''


def write_stub(stub: Path, mode: str) -> None:
    stub.write_text(STUB.replace("{mode}", mode))
    stub.chmod(0o755)


def greg(home: Path, path: str, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "GREG_FOUNDER_PASSPHRASE": "", "PYTHONPATH": str(ROOT), "PATH": path}
    proc = subprocess.run([sys.executable, "-m", "greg", "--home", str(home), *args], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr[-2000:]
    return proc


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


def make_repo(data: Path) -> Path:
    """A project whose frozen acceptance test fails until ``sub`` exists."""
    repo = data / "proj"
    (repo / "pkg").mkdir(parents=True)
    (repo / "tests").mkdir()
    (repo / "pkg" / "__init__.py").write_text("")
    (repo / "pkg" / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    (repo / "tests" / "test_calc.py").write_text("from pkg.calc import sub\n\n\ndef test_sub():\n    assert sub(3, 1) == 2\n")
    subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "add", "-A")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base")
    return repo


def snapshot(repo: Path) -> dict:
    """Everything that would show the source repository was touched: refs, HEAD, index, status and every file."""
    files = {}
    for path in sorted(repo.rglob("*")):
        if path.is_file() and not path.is_symlink():
            files[str(path.relative_to(repo))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return {"refs": _git(repo, "for-each-ref", "--format=%(refname) %(objectname)"),
            "head": _git(repo, "rev-parse", "HEAD"), "status": _git(repo, "status", "--porcelain", "--ignored"),
            "files": files}


def supervisor_endpoint(tmp_path: Path) -> tuple[str, str]:
    path = tmp_path / "sd.sock"
    try:
        with socket.socket(socket.AF_UNIX) as probe:
            probe.bind(str(path))
    except OSError:
        pass
    else:
        path.unlink()
        return f"[unix_http_server]\nfile={path}\n", f"[supervisorctl]\nserverurl=unix://{path}\n"
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    return f"[inet_http_server]\nport=127.0.0.1:{port}\n", f"[supervisorctl]\nserverurl=http://127.0.0.1:{port}\n"


def host_confinement() -> str:
    from greg.worker_isolation import WorkerIsolationError, _backend
    try:
        _backend(require_bubblewrap=True)
    except WorkerIsolationError:
        return "supervised"
    return "required"


def read(home: Path) -> dict:
    """Read-only view of the Body's ledger and mission projection (the Body process owns the writer)."""
    with observe(home, actor="spiffe://uniimente.internal/greg/a-g4-observer") as journal:
        out = {kind: [e.payload for e in journal.replay(kind)]
               for kind in ("mission.dispatching", "mission.action", "mission.observed", "decision.requested",
                            "mission.achieved", "mission.appraised", "body.recovered", "body.booted")}
        out["dispatch"] = [r.payload for r in journal.ledger.by_type("grant_dispatch")]
        out["receipt"] = {r.hash: r.payload for r in journal.ledger.by_type("receipt")}
        out["mission"] = MissionBook(journal).missions.get(MID)
        return out


def commissions(state: dict) -> list[dict]:
    return [a for a in state["mission.action"] if a["action_id"] == "commission-worker"]


def commission_dispatches(state: dict) -> list[dict]:
    proposals = {i["proposal_id"] for i in state["mission.dispatching"] if i["action_id"] == "commission-worker"}
    return [d for d in state["dispatch"] if d.get("proposal_id") in proposals]


def heartbeat(home: Path) -> dict:
    return json.loads((home / "heartbeat.json").read_text())


def wait_for(predicate, *, timeout=60, what="condition"):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            value = predicate()
        except (FileNotFoundError, json.JSONDecodeError, ValueError, KeyError):
            value = None
        if value:
            return value
        time.sleep(0.1)
    raise AssertionError(f"timed out waiting for {what}")


def _stat(pid: int) -> list[str] | None:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    except OSError:
        return None


def _descends(pid: int, ancestor: int) -> bool:
    for _ in range(8):
        fields = _stat(pid)
        if not fields:
            return False
        pid = int(fields[1])
        if pid == ancestor:
            return True
        if pid <= 1:
            return False
    return False


def stub_processes(stub: Path, parent: int) -> list[int]:
    """The `codex` test-double processes descended from the Body ``parent``, read from /proc."""
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            argv = (entry / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        launcher = Path(argv[0].decode(errors="replace")).name == "bwrap"
        if not launcher and str(stub).encode() in argv and _descends(int(entry.name), parent):
            found.append(int(entry.name))
    return found


def alive(pid: int, started: str) -> bool:
    fields = _stat(pid)
    return bool(fields) and fields[0] not in ("Z", "X") and fields[19] == started


def test_a_codex_worker_killed_with_its_supervised_body_lands_one_accepted_commit_on_its_branch(tmp_path):
    if not sys.platform.startswith("linux"):
        pytest.skip("the parent-death signal is Linux-only (stated limit in greg/workers.py)")
    from greg.capabilities import BUILTINS
    assert BUILTINS["worker.commission"][0].retry_safe is False, \
        "finding: worker.commission is retry_safe, so a restart could re-run a paid worker blind"

    home, data, key, bin_dir = tmp_path / "body", tmp_path / "data", tmp_path / "founder.pem", tmp_path / "bin"
    data.mkdir()
    bin_dir.mkdir()
    stub = bin_dir / "codex"
    write_stub(stub, "hang")
    path = f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"
    repo = make_repo(data)
    source_before = snapshot(repo)
    base = source_before["head"]

    greg(home, path, "init", "--read-root", str(data), "--worker-confinement", host_confinement())
    public = greg(home, path, "founder", "keygen", "--key", str(key), "--no-passphrase").stdout.strip()
    greg(home, path, "founder", "enroll", "--pubkey", public)
    workspace = home.resolve() / "workspace"
    spec = templates.code_change(
        repo=str(repo), objective="add sub()", order=ORDER, allowed_paths=["pkg/*", "tests/*"],
        tests=[["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_calc.py"]],
        budget_usd=CAP, provider="codex", timeout_seconds=60, workspace_root=workspace)
    assert spec["mission_id"] == MID
    # The template signs a budget of exactly one run. The interrupted run's unmeasured spend is booked at its cap,
    # so with that budget the re-commission would stop for a second founder decision (cost exceeds budget). The
    # founder here signs room for one retry, so the only ask in the run is the reconciliation.
    assert spec["light_cone"]["budget_usd"] == CAP
    spec["light_cone"]["budget_usd"] = 2 * CAP
    mission_file = tmp_path / "mission.json"
    mission_file.write_text(json.dumps(spec))
    order_dir = workspace / MID.replace(":", "_") / "work-orders" / ORDER
    clone = order_dir / "repo"

    conf = tmp_path / "supervisord.conf"
    (home / "logs").mkdir(exist_ok=True)
    server, ctl = supervisor_endpoint(tmp_path)
    conf.write_text(
        f"[supervisord]\nnodaemon=true\nlogfile={tmp_path / 'supervisord.log'}\npidfile={tmp_path / 'sd.pid'}\n"
        + server + "[rpcinterface:supervisor]\n"
        "supervisor.rpcinterface_factory = supervisor.rpcinterface:make_main_rpcinterface\n"
        + ctl + service.supervisord_program(home, tick_seconds=0.2))
    supervisor_env = {**{k: v for k, v in os.environ.items() if k not in CERT_ENV}, "PATH": path}
    supervisor = subprocess.Popen([SUPERVISORD, "-c", str(conf)], cwd=ROOT, env=supervisor_env,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    worker = started = None
    try:
        first = wait_for(lambda: heartbeat(home)["state"] == "RUNNING" and heartbeat(home), what="body start")
        greg(home, path, "mission", "submit", str(mission_file), "--key", str(key), "--no-passphrase")  # UI exits

        # The `codex` the Body resolved on its PATH is running as its child and has edited its private clone.
        lease = wait_for(lambda: json.loads((order_dir / "lease.json").read_text()), what="the WorkerLease")
        [worker] = wait_for(lambda: stub_processes(stub, first["pid"]), what="the codex test double")
        started = _stat(worker)[19]
        wait_for(lambda: "def sub" in (clone / "pkg" / "calc.py").read_text()
                 and (clone / "tests" / "test_sub_cases.py").exists(), what="the worker's edits in its clone")
        before = read(home)
        killed = lease["grant_id"]
        assert [d["grant_id"] for d in commission_dispatches(before)] == [killed]
        assert not [r for r in before["receipt"].values() if r["grant_id"] == killed] and not commissions(before)
        assert lease["authority_created"] is False and lease["push_rights"] is False

        os.kill(first["pid"], signal.SIGKILL)
        deadline = time.time() + 5
        while alive(worker, started) and time.time() < deadline:
            time.sleep(0.05)
        assert not alive(worker, started), "the codex worker outlived its Body"
        write_stub(stub, "report")                         # a re-commission, if any, would now report

        # supervisord restarts the Body; it reconstructs from history and asks instead of re-running.
        wait_for(lambda: heartbeat(home)["pid"] != first["pid"] and heartbeat(home)["state"] == "RUNNING",
                 what="the supervisor's restart")
        wait_for(lambda: [r for r in read(home)["decision.requested"] if r["kind"] == "RECONCILIATION"],
                 what="the reconciliation request")
        beats: set = set()
        wait_for(lambda: beats.add(heartbeat(home)["at"]) or len(beats) >= 10, what="ten ticks while waiting")
        waiting = read(home)
        assert waiting["body.recovered"] and len(waiting["body.booted"]) == 2
        assert [d["grant_id"] for d in commission_dispatches(waiting)] == [killed], "no blind re-dispatch"
        assert [(a["status"], a["attempt"]) for a in commissions(waiting)] == [("UNCERTAIN", 0)]
        [request] = [r for r in waiting["decision.requested"] if r["kind"] == "RECONCILIATION"]
        assert request["authority_requested"]["grant_id"] == killed
        assert not stub_processes(stub, heartbeat(home)["pid"])
        assert snapshot(repo) == source_before, "the source repository changed after the restart"

        greg(home, path, "decide", request["request_id"], "reconcile_not_executed", "--reason",
             "the codex worker died with its body; nothing was collected", "--key", str(key), "--no-passphrase")
        wait_for(lambda: read(home)["mission.appraised"], timeout=120, what="the separate-process appraisal")
        final = read(home)
        greg(home, path, "stop", "--key", str(key), "--no-passphrase")
        wait_for(lambda: heartbeat(home)["state"] == "STOPPED", what="founder stop")
    finally:
        supervisor.send_signal(signal.SIGTERM)
        try:
            supervisor.wait(timeout=30)
        except subprocess.TimeoutExpired:
            supervisor.kill()
            supervisor.wait(timeout=10)
        if worker and started and alive(worker, started):
            os.kill(worker, signal.SIGKILL)

    # Exactly one re-commission, under a new grant, and its receipt.
    grants = [d["grant_id"] for d in commission_dispatches(final)]
    assert len(grants) == 2 and grants[0] == killed and grants[1] != killed
    assert [(a["status"], a["attempt"]) for a in commissions(final)] == \
        [("UNCERTAIN", 0), ("RECONCILED_NOT_EXECUTED", 0), ("DONE", 1)]
    done = commissions(final)[2]
    assert final["receipt"][done["receipt"]]["grant_id"] == grants[1]
    assert [r["kind"] for r in final["decision.requested"]] == ["RECONCILIATION"]

    # Exactly one accepted commit on greg/<order> in the private clone; the source repository is untouched.
    evidence = json.loads((order_dir / "evidence.json").read_text())["summary"]
    assert evidence["grant_id"] == grants[1] and evidence["status"] == "COMPLETED", evidence
    assert evidence["worker"]["provider"] == "codex" and evidence["worker"]["identity"] == "codex"
    confinement = evidence["worker"]["isolation"]
    if confinement.get("mechanism") == "bubblewrap":
        assert confinement["filesystem"] == "os-confined"
    else:                                                 # supervised: the stub on PATH ran on the Landlock floor
        assert confinement["mode"] == "supervised" and str(bin_dir) in confinement["confinement"].get("readable", [
            str(bin_dir)])
    assert evidence["branch"] == f"greg/{ORDER}" and evidence["base_commit"] == base
    assert sorted(evidence["changed_files"]) == ["pkg/calc.py", "tests/test_sub_cases.py"]
    assert _git(clone, "rev-list", f"{base}..greg/{ORDER}").split() == [evidence["commit"]]
    assert _git(clone, "rev-parse", f"greg/{ORDER}") == evidence["commit"]
    assert sorted(_git(clone, "diff", "--name-only", base, evidence["commit"]).split()) == \
        ["pkg/calc.py", "tests/test_sub_cases.py"]
    assert snapshot(repo) == source_before, "the source repository was touched"
    assert f"greg/{ORDER}" not in snapshot(repo)["refs"]

    # The independent appraisal accepts it, the handoff names the branch, the separate process verifies closure.
    accepted = [o for o in final["mission.observed"] if o["check_id"] == "work_accepted"][-1]
    verdict = final["receipt"][accepted["receipt"]]["result"]["output"]
    assert accepted["passed"] and verdict["verdict"] == "ACCEPTED", verdict
    handoff = workspace / MID.replace(":", "_") / f"handoff-{ORDER}.md"
    assert f"greg/{ORDER}" in handoff.read_text()
    assert final["mission.achieved"] and [a["verdict"] for a in final["mission.appraised"]] == ["VERIFIED"], \
        final["mission.appraised"]

    # Spend: the unmeasured interrupted run and the re-commission are each booked at the signed cap.
    m = final["mission"]
    assert (m.spent_usd, m.reserved_usd) == (2 * CAP, 0.0)
    receipted = [r["grant_id"] for r in final["receipt"].values()]
    assert len(receipted) == len(set(receipted)) and killed not in receipted
    with Body(home) as b:
        assert b.ledger.verify_chain()[0]
