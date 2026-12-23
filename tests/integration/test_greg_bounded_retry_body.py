"""Bounded retry (founder Decision 1, 2026-12-15) in a supervised Body, interrupted at four points.

The Body is the real `greg run` process under supervisord (greg.service.supervisord_program); every founder message is
a separate `greg` CLI process signing with a per-test Ed25519 key (not Alfonso's), so the tier is BODY_VERIFIED. The
mission is templates.code_change(provider="codex", retries=1): $0.50 per attempt, one retry, a $1.00 ceiling shown by
`greg mission show` before it is signed. The worker is the default PROVIDERS["codex"] (CliAgentWorker, found on the
Body's PATH): a labelled test double named `codex` that calls no model.

The Body is killed with SIGKILL at four points of the commission:

1. before execution: the Gate has claimed the dispatch (grant_dispatch) and the adapter has not started;
2. during execution: the worker is editing its private clone (the test kills the Body);
3. after execution, before the receipt persists: the commission returned (its evidence and its commit exist on disk)
   and the Gate had not written the receipt;
4. after the receipt persists, before the mission completes.

Points 1, 3 and 4 are reached by a fault launcher written for the test (``LAUNCHER``): it runs `python -m greg` after
wrapping EvidenceLedger.append so the process kills itself once, at the named record. No product code knows about it.

Asserted at each point: no duplicate consequence (each grant dispatched once and receipted at most once, exactly one
commit on greg/<order> in the private clone, the source repository untouched), spend at or under the $1.00 ceiling, and
the founder decisions the run needed. Where the retry is legitimately eligible (1 and 2: GREG's own evidence shows
the attempt collected and committed nothing) it needs none; the single-attempt baseline at point 2 needs three (a
reconciliation, a paid approval for the re-run and an approval for the handoff the re-run pushed past the cone). At 3 the evidence shows a result, so GREG does not retry: it asks the
founder once, and the retry the founder then allows needs no second paid approval. At 4 nothing is retried.
"""
from __future__ import annotations

import hashlib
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
from greg.body import observe
from greg.missions import MissionBook
from tests.greg_fixtures import host_worker_confinement
from tests.integration.test_greg_body_supervised import supervisor_endpoint

ROOT = Path(__file__).resolve().parents[2]
SUPERVISORD = shutil.which("supervisord")
pytestmark = pytest.mark.skipif(SUPERVISORD is None or not sys.platform.startswith("linux"),
                                reason="needs supervisord (requirements-dev) and Linux; no substitute is used")
CERT_ENV = ("SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "NODE_EXTRA_CA_CERTS")
ORDER, CAP, CEILING, MARK = "add-sub", 0.5, 1.0, "bounded-retry-codex-test-double"
MID = f"m:work-{ORDER}"
DECISIONS = ("RECONCILIATION", "APPROVAL")

STUB = f'''#!{sys.executable}
# {MARK}: a labelled test double for the Codex CLI. It is not Codex and calls no model.
import sys, time
MODE = "{{mode}}"
sys.stdin.read()
with open("pkg/calc.py", "w") as f:
    f.write("def add(a, b):\\n    return a + b\\n\\n\\ndef sub(a, b):\\n    return a - b\\n")
with open("tests/test_sub_cases.py", "w") as f:
    f.write("from pkg.calc import sub\\n\\n\\ndef test_sub_cases():\\n    assert sub(5, 2) == 3\\n")
if MODE == "hang":
    time.sleep(60)
    sys.exit(0)
print('WORK_REPORT: {{"changed": ["pkg/calc.py", "tests/test_sub_cases.py"], "confidence": 1.0}}')
'''

# Test-only: runs `python -m greg ...` with EvidenceLedger.append wrapped to SIGKILL this process once, at one record.
LAUNCHER = '''import json, os, runpy, signal, sys
from pathlib import Path
from provenance.ledger import EvidenceLedger

FAULT, MARK = os.environ.get("GREG_TEST_FAULT", ""), Path(os.environ.get("GREG_TEST_FAULT_MARK", "/nonexistent"))
original, commissions = EvidenceLedger.append, set()


def die():
    MARK.write_text(FAULT)
    os.kill(os.getpid(), signal.SIGKILL)


def find(value, key):
    if isinstance(value, dict):
        if key in value:
            return value[key]
        for item in value.values():
            found = find(item, key)
            if found is not None:
                return found
    return None


def commission_receipt(payload):
    output = (payload.get("result") or {}).get("output")
    return isinstance(output, dict) and "work_order" in output


def append(self, record_type, payload, **kw):
    armed = bool(FAULT) and not MARK.exists()
    if armed and FAULT == "after_execution" and record_type == "receipt" and commission_receipt(payload):
        die()
    record = original(self, record_type, payload, **kw)
    if armed:
        text = json.dumps(payload, default=str)
        if record_type == "event" and "mission.dispatching" in text and "worker.commission" in text:
            commissions.add(find(payload, "proposal_id"))
        if FAULT == "before_execution" and record_type == "grant_dispatch" and payload.get("proposal_id") in commissions:
            die()
        if FAULT == "after_receipt" and record_type == "receipt" and commission_receipt(payload):
            die()
    return record


EvidenceLedger.append = append
sys.argv = ["greg", *sys.argv[1:]]
runpy.run_module("greg", run_name="__main__", alter_sys=True)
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
    files = {str(p.relative_to(repo)): hashlib.sha256(p.read_bytes()).hexdigest()
             for p in sorted(repo.rglob("*")) if p.is_file() and not p.is_symlink()}
    return {"refs": _git(repo, "for-each-ref", "--format=%(refname) %(objectname)"),
            "status": _git(repo, "status", "--porcelain", "--ignored"), "files": files}


def read(home: Path) -> dict:
    with observe(home, actor="spiffe://uniimente.internal/greg/bounded-retry-observer") as journal:
        out = {kind: [e.payload for e in journal.replay(kind)]
               for kind in ("mission.dispatching", "mission.action", "decision.requested", "mission.achieved",
                            "mission.appraised", "body.booted", "body.recovered")}
        out["dispatch"] = [r.payload for r in journal.spine.ledger.by_type("grant_dispatch")]
        out["receipt"] = {r.hash: r.payload for r in journal.spine.ledger.by_type("receipt")}
        out["issued"] = [r.payload for r in journal.spine.ledger.by_type("event")
                         if r.payload.get("type") == "greg.authority.grant_issued"]
        out["mission"] = MissionBook(journal).missions.get(MID)
        out["chain"] = journal.spine.ledger.verify_chain()
        return out


def commissions(state: dict) -> list[dict]:
    return [a for a in state["mission.action"] if a["action_id"] == "commission-worker"]


def commission_grants(state: dict) -> list[str]:
    proposals = {i["proposal_id"] for i in state["mission.dispatching"] if i["action_id"] == "commission-worker"}
    return [d["grant_id"] for d in state["dispatch"] if d.get("proposal_id") in proposals]


def heartbeat(home: Path) -> dict:
    return json.loads((home / "heartbeat.json").read_text())


def wait_for(predicate, *, timeout=90, what="condition"):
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


def decisions(state: dict) -> list[str]:
    return [r["kind"] for r in state["decision.requested"] if r["kind"] in DECISIONS]


def run(tmp_path: Path, point: str, *, retries: int = 1) -> tuple[dict, dict, Path, Path]:
    """One mission in a supervised Body, the Body killed once at ``point``; the founder answers only what is asked."""
    home, data, key, bin_dir = tmp_path / "body", tmp_path / "data", tmp_path / "founder.pem", tmp_path / "bin"
    data.mkdir()
    bin_dir.mkdir()
    stub = bin_dir / "codex"
    write_stub(stub, "hang" if point == "during_execution" else "report")
    path = f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"
    repo = make_repo(data)
    source = snapshot(repo)
    greg(home, path, "init", "--read-root", str(data), "--worker-confinement", host_worker_confinement())
    public = greg(home, path, "founder", "keygen", "--key", str(key), "--no-passphrase").stdout.strip()
    greg(home, path, "founder", "enroll", "--pubkey", public)
    workspace = home.resolve() / "workspace"
    spec = templates.code_change(
        repo=str(repo), objective="add sub()", order=ORDER, allowed_paths=["pkg/*", "tests/*"],
        tests=[["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_calc.py"]],
        budget_usd=CAP, provider="codex", timeout_seconds=60, workspace_root=workspace, retries=retries)
    mission_file = tmp_path / "mission.json"
    mission_file.write_text(json.dumps(spec))
    shown = json.loads(greg(home, path, "mission", "show", str(mission_file)).stdout)["signing_lets_greg"]
    if retries:                     # the maximum exposure is shown before anything is signed
        assert shown["max_exposure_usd"] == CEILING and shown["bounded_retry"][0]["max_exposure_usd"] == CEILING
    else:
        assert "bounded_retry" not in shown and shown["budget_usd"] == CAP

    launcher, mark = tmp_path / "fault_launch.py", tmp_path / "fault.mark"
    launcher.write_text(LAUNCHER)
    program = service.supervisord_program(home, tick_seconds=0.2)
    program = program.replace(f"{sys.executable} -m greg ", f"{sys.executable} {launcher} ", 1)
    fault = point if point in ("before_execution", "after_execution", "after_receipt") else ""
    program = program.replace('PYTHONDONTWRITEBYTECODE="1"',
                              f'PYTHONDONTWRITEBYTECODE="1",GREG_TEST_FAULT="{fault}",GREG_TEST_FAULT_MARK="{mark}"')
    assert str(launcher) in program and "GREG_TEST_FAULT" in program
    conf = tmp_path / "supervisord.conf"
    (home / "logs").mkdir(exist_ok=True)
    server, ctl = supervisor_endpoint(tmp_path)
    conf.write_text(f"[supervisord]\nnodaemon=true\nlogfile={tmp_path / 'supervisord.log'}\n"
                    f"pidfile={tmp_path / 'sd.pid'}\n" + server + "[rpcinterface:supervisor]\n"
                    "supervisor.rpcinterface_factory = supervisor.rpcinterface:make_main_rpcinterface\n" + ctl + program)
    env = {**{k: v for k, v in os.environ.items() if k not in CERT_ENV}, "PATH": path}
    supervisor = subprocess.Popen([SUPERVISORD, "-c", str(conf)], cwd=ROOT, env=env,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    order_dir = workspace / MID.replace(":", "_") / "work-orders" / ORDER
    try:
        first = wait_for(lambda: heartbeat(home)["state"] == "RUNNING" and heartbeat(home), what="body start")
        greg(home, path, "mission", "submit", str(mission_file), "--key", str(key), "--no-passphrase")
        if point == "during_execution":
            wait_for(lambda: json.loads((order_dir / "lease.json").read_text()), what="the worker's lease")
            wait_for(lambda: (order_dir / "repo" / "tests" / "test_sub_cases.py").exists(), what="the worker editing")
            write_stub(stub, "report")
            os.kill(first["pid"], signal.SIGKILL)
        else:
            wait_for(mark.exists, what=f"the Body killing itself {point}")
        wait_for(lambda: heartbeat(home)["pid"] != first["pid"] and heartbeat(home)["state"] == "RUNNING",
                 what="the supervisor's restart")
        middle = None
        answered: set = set()
        deadline = time.time() + 180
        while time.time() < deadline:
            state = read(home)
            if state["mission.appraised"]:
                break
            for request in state["decision.requested"]:
                if request["kind"] in DECISIONS and request["request_id"] not in answered:
                    if middle is None:
                        # Ten ticks with the question open: nothing is re-dispatched before the founder answers.
                        beats: set = set()
                        wait_for(lambda: beats.add(heartbeat(home)["at"]) or len(beats) >= 10, what="ten ticks")
                        middle = read(home)
                    answer = "approve" if request["kind"] == "APPROVAL" else "reconcile_not_executed"
                    greg(home, path, "decide", request["request_id"], answer, "--reason", "test founder",
                         "--key", str(key), "--no-passphrase")
                    answered.add(request["request_id"])
            time.sleep(0.3)
        final = read(home)
    finally:
        supervisor.send_signal(signal.SIGTERM)
        try:
            supervisor.wait(timeout=30)
        except subprocess.TimeoutExpired:
            supervisor.kill()
            supervisor.wait(timeout=10)
    assert final["mission.appraised"], [(a["status"], a.get("route")) for a in commissions(final)]
    final["middle"] = middle
    clone = order_dir / "repo"
    assert snapshot(repo) == source, "the source repository was touched"
    return final, spec, clone, order_dir


def no_duplicate_consequence(final: dict, clone: Path) -> None:
    assert final["chain"][0], final["chain"]
    grants = commission_grants(final)
    receipted = [r["grant_id"] for r in final["receipt"].values() if r["grant_id"] in grants]
    assert len(grants) == len(set(grants)), "a grant was dispatched twice"
    assert len(receipted) == len(set(receipted)) == 1, "exactly one receipted commission"
    done = [a for a in commissions(final) if a["status"] == "DONE"]
    assert len(done) == 1
    commit = final["receipt"][done[0]["receipt"]]["result"]["output"]["commit"]
    base = _git(clone, "rev-parse", f"greg/{ORDER}^")
    assert _git(clone, "rev-list", f"{base}..greg/{ORDER}").split() == [commit], "exactly one commit on the branch"
    assert final["mission"].status == "ACHIEVED" and final["mission.achieved"]
    assert [a["verdict"] for a in final["mission.appraised"]] == ["VERIFIED"], final["mission.appraised"]


@pytest.mark.parametrize("point", ["before_execution", "during_execution"])
def test_an_attempt_that_left_no_result_is_retried_under_a_new_grant_with_no_founder_decision(tmp_path, point):
    final, spec, clone, _ = run(tmp_path, point)
    no_duplicate_consequence(final, clone)
    statuses = [(a["status"], a["attempt"], a.get("route")) for a in commissions(final)]
    assert statuses[0][:2] == ("UNCERTAIN", 0), statuses
    assert statuses[1] == ("RECONCILED_NOT_EXECUTED", 0, "retry_reconciliation"), statuses
    assert statuses[2][:2] == ("DONE", 1) and len(statuses) == 3, statuses
    assert decisions(final) == [], "the retry is eligible: GREG's own evidence settled it, no founder decision"
    settled = commissions(final)[1]
    grants = commission_grants(final)
    assert len(grants) == 2 and settled["reconciles"]["grant_id"] == grants[0] and grants[1] != grants[0]
    assert all(p in settled["proof"]["predicates"] and settled["proof"]["predicates"][p] for p in
               ("no_collected_result", "no_review_branch", "evidence_of_this_attempt", "within_cumulative_ceiling"))
    m = final["mission"]
    assert (m.spent_usd, m.reserved_usd) == (2 * CAP, 0.0) and m.spent_usd <= CEILING, \
        "the interrupted attempt's cap stays booked, and the total stays within the signed ceiling"


def test_the_single_attempt_baseline_needs_three_founder_decisions_for_the_same_interruption(tmp_path):
    final, spec, clone, _ = run(tmp_path, "during_execution", retries=0)
    # An old-style signature keeps its one-attempt authority: a reconciliation, a paid approval for the re-run, and,
    # because the re-run spent the mission past its $0.50 cone, an approval for the $0 handoff write as well.
    assert decisions(final) == ["RECONCILIATION", "APPROVAL", "APPROVAL"]
    assert [r["authority_requested"]["capability"] for r in final["decision.requested"] if r["kind"] == "APPROVAL"] \
        == ["worker.commission", "fs.write"]
    assert final["middle"] is not None and len(commission_grants(final["middle"])) == 1, "no blind re-dispatch"
    no_duplicate_consequence(final, clone)
    assert final["mission"].spent_usd == 2 * CAP


def test_an_attempt_whose_result_may_exist_is_not_retried_without_the_founder(tmp_path):
    final, spec, clone, order_dir = run(tmp_path, "after_execution")
    middle = final["middle"]
    assert middle is not None and decisions(middle) == ["RECONCILIATION"]
    assert len(commission_grants(middle)) == 1, "GREG did not retry while its evidence showed a result"
    assert [(a["status"], a["attempt"]) for a in commissions(middle)] == [("UNCERTAIN", 0)]
    no_duplicate_consequence(final, clone)
    assert decisions(final) == ["RECONCILIATION"], "the retry the founder allows needs no second paid approval"
    assert commissions(final)[1]["route"] == "founder_reconciliation"
    m = final["mission"]
    assert m.spent_usd == 2 * CAP and m.spent_usd <= CEILING


def test_an_attempt_whose_receipt_persisted_is_never_run_again(tmp_path):
    final, spec, clone, _ = run(tmp_path, "after_receipt")
    no_duplicate_consequence(final, clone)
    assert [(a["status"], a["attempt"]) for a in commissions(final)] == [("DONE", 0)]
    assert len(commission_grants(final)) == 1 and decisions(final) == [] and final["middle"] is None
    assert final["mission"].spent_usd == CAP and len(final["body.booted"]) == 2 and final["body.recovered"]
