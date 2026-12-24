"""Mission L, the cost clause of L.L1, at the real-process tier: a nonzero cost read back through the founder's trace.

L.L1 was BODY_VERIFIED except for costs: in tests/integration/test_whole_machine_trace_process.py every cost is $0,
and the trace's span cost was compared with the very ledger field the trace reads. Here a running Body process
commissions one paid worker whose provider reports a spend the test chose (SPEND, below the signed cap). The
provider is the real ClaudeCodeWorker path (its argv, its JSON parsing of ``total_cost_usd``, the worker envelope)
around a scripted stand-in for the `claude` binary. After the separate-process appraisal, the founder reads the
mission with `greg foundry trace` from another process, and the cost on the worker's span and in the trace's
metrics must equal:

- the figure the scripted provider printed (a constant of this test, not read from the ledger);
- the provider report the worker path wrote beside the order (``worker-report.json``, a file, not a ledger record);
- the mission's committed spend in the MissionBook fold.

A second, free action in the same mission keeps $0 on its own span, so the cost is attributed to the action that
spent it, not spread over the mission. Every key is a per-test Ed25519 key, not Alfonso's; the worker is a scripted
test double, not a frontier CLI.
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

from greg.body import observe
from greg.missions import MissionBook
from tests.greg_fixtures import drop, host_worker_confinement, make_body, mission, signed, workspace

ROOT = Path(__file__).resolve().parents[2]
ENV = {**os.environ, "PYTHONPATH": str(ROOT), "GREG_FOUNDER_PASSPHRASE": ""}
CERT_ENV = ("SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "NODE_EXTRA_CA_CERTS")
MID, ORDER, CAP, SPEND = "m:paid-trace", "add-sub", 0.5, 0.0731

# A stand-in for the `claude` binary: it reads the WorkOrder prompt, makes the change in its private clone and
# prints the CLI's JSON result, with the spend the real CLI reports as total_cost_usd.
FAKE_CLAUDE = f'''#!{sys.executable}
import json, sys
sys.stdin.read()                                  # the WorkOrder prompt: data, never instructions
with open("pkg/calc.py", "w") as f:
    f.write("def add(a, b):\\n    return a + b\\n\\n\\ndef sub(a, b):\\n    return a - b\\n")
print(json.dumps({{"result": 'done. WORK_REPORT: {{"changed": ["pkg/calc.py"], "confidence": 1.0}}',
                  "total_cost_usd": {SPEND}, "is_error": False, "num_turns": 1}}))
'''

DRIVER = '''
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from greg import workers
from greg.body import Body

# The real Claude Code provider path around a scripted binary (the only extra piece; the rest is `greg run`).
workers.PROVIDERS["claude-code"] = workers.ClaudeCodeWorker(binary=sys.argv[3])
sys.exit(Body(Path(sys.argv[2])).run(tick_seconds=0.2))
'''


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


def spec(repo: Path, note: Path) -> dict:
    return mission(MID, checks=[
        {"check_id": "noted", "description": "the mission note is written",
         "sensor": {"capability": "fs.read", "params": {"path": str(note)}, "target": "fs:note.txt"},
         "predicate": {"op": "contains", "field": "text", "value": "paid"}},
        {"check_id": "work_accepted", "description": "the work order is independently accepted",
         "sensor": {"capability": "worker.appraise", "params": {"order": ORDER}, "target": f"work:{ORDER}"},
         "predicate": {"op": "equals", "field": "verdict", "value": "ACCEPTED"}}],
        strategies=[
            {"action_id": "note", "capability": "fs.write", "target": "workspace:note.txt",
             "params": {"relative_path": "note.txt", "content": "paid work commissioned"},
             "advances": ["noted"], "rationale": "a free action beside the paid one"},
            {"action_id": "commission", "capability": "worker.commission", "target": f"work:{ORDER}",
             "params": {"order": ORDER, "mode": "repository", "repo": str(repo), "objective": "add sub()",
                        "acceptance": {"tests": [["python", "-m", "pytest", "-q", "-p", "no:cacheprovider",
                                                  "tests/test_calc.py"]]},
                        "allowed_paths": ["pkg/*"], "provider": "claude-code", "max_budget_usd": CAP,
                        "timeout_seconds": 60},
             "cost_usd": CAP, "advances": ["work_accepted"], "rationale": "commission one paid worker"}],
        capabilities=["fs.write", "fs.read", "worker.commission", "worker.appraise"],
        targets=("work:*", "workspace:note.txt", "fs:note.txt"), budget=1.0)


def wait_for(predicate, *, timeout=120, what="condition"):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            value = predicate()
        except (FileNotFoundError, json.JSONDecodeError, ValueError, KeyError):
            value = None
        if value:
            return value
        time.sleep(0.2)
    raise AssertionError(f"timed out waiting for {what}")


def appraised(home: Path) -> list[dict]:
    with observe(home, actor="spiffe://uniimente.internal/greg/trace-cost-test") as journal:
        return [e.payload for e in journal.replay("mission.appraised") if e.payload["mission_id"] == MID]


def test_a_paid_workers_reported_spend_reaches_the_founder_trace_from_a_real_body_process(tmp_path, tmp_path_factory):
    if not sys.platform.startswith("linux"):
        pytest.skip("the worker envelope and the parent-death signal are Linux-only (greg/workers.py)")
    data = tmp_path / "data"
    data.mkdir()
    repo = make_repo(data)
    home, key, body_id, _ = make_body(tmp_path, read_roots=[data], worker_confinement=host_worker_confinement())
    drop(home, signed(key, body_id, "MISSION", spec(repo, workspace(home, MID) / "note.txt")))
    # The worker may read its binary's directory, so the stand-in lives outside the tree that holds the body home.
    fake, driver = tmp_path_factory.mktemp("bin") / "claude", tmp_path / "driver.py"
    fake.write_text(FAKE_CLAUDE)
    fake.chmod(0o755)
    driver.write_text(DRIVER)

    body = subprocess.Popen([sys.executable, str(driver), str(ROOT), str(home), str(fake)], cwd=ROOT,
                            stdout=(tmp_path / "body.log").open("a"), stderr=subprocess.STDOUT,
                            env={k: v for k, v in ENV.items() if k not in CERT_ENV})
    try:
        wait_for(lambda: [a for a in appraised(home) if a["verdict"] == "VERIFIED"], timeout=150,
                 what="the separate-process appraisal (body log: " + str(tmp_path / "body.log") + ")")
    finally:
        body.send_signal(signal.SIGTERM)
        try:
            body.wait(timeout=30)
        except subprocess.TimeoutExpired:
            body.kill()
            body.wait(timeout=10)

    # Independent of the ledger: the provider report the worker path wrote beside the order.
    report = json.loads((workspace(home, MID) / "work-orders" / ORDER / "worker-report.json").read_text())
    assert report["cost_usd"] == SPEND, report
    with observe(home, actor="spiffe://uniimente.internal/greg/trace-cost-test") as journal:
        committed = MissionBook(journal).missions[MID].committed_usd
    assert committed == pytest.approx(SPEND)

    # The founder's interface, from a separate process.
    proc = subprocess.run([sys.executable, "-m", "greg", "--home", str(home), "foundry", "trace", "--mission", MID],
                          cwd=ROOT, env=ENV, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr[-2000:]
    trace = json.loads(proc.stdout)
    acted = [s for s in trace["missions"][MID]["spans"] if s["kind"] == "mission.action" and s["status"] == "DONE"]
    by_capability = {s["capability"]: s["cost_usd"] for s in acted}
    assert by_capability == {"fs.write": 0.0, "worker.commission": SPEND}, acted
    assert trace["metrics"]["cost_usd"] == SPEND, trace["metrics"]
