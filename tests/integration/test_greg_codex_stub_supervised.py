"""Gaps A.G4 and D.G8: a delegated coding worker reached as `codex` on PATH, driven on a supervised GREG Body.

Directive section 33, Missions A and D. The Body is `greg run` under supervisord (a commodity supervisor, nothing
simulated); every founder message is a separate `greg` CLI process signing with a per-test Ed25519 key (not
Alfonso's). The worker is reached exactly as a frontier CLI would be: greg.workers.PROVIDERS["codex"] is the stock
CliAgentWorker("codex", ["codex", "exec", "--full-auto", "-"]), which resolves the binary with shutil.which on the
Body's PATH when the Body imports greg.workers. Here that binary is a labelled TEST DOUBLE (``codex_stub`` below):
a short Python program that edits the private clone deterministically and, in its "hang" mode, keeps working until
its Body is killed. It runs through the real provider path: scrubbed environment, the bubblewrap envelope (or
Landlock under the founder's `supervised` setting where the envelope is unavailable), the parent-death signal and
the timeout. It proves GREG's governance of a delegated worker, not the capability of a frontier worker (D.G9).

A.G4: one `templates.code_change(provider="codex")` mission. The Body is SIGKILLed while the stub sleeps inside
its WorkOrder; supervisord restarts it. The test asserts (a) the stub dies with the Body, (b) the restarted Body
records the commission UNCERTAIN and opens exactly one RECONCILIATION, with no blind re-dispatch, (c) after a
signed `greg decide ... reconcile_not_executed` exactly one re-commission runs, (d) exactly one accepted commit
lands on greg/<order> in the private clone and the source repository is untouched, (e) worker.appraise ACCEPTED and
the separate-process mission appraisal VERIFIED. worker.commission is not retry_safe (asserted).

D.G8: a two-worker mission (worker-b consumes worker-a's receipted commit through a typed bind edge) submitted with
`greg mission submit --key`; the Body is SIGKILLed while worker-b runs and reconciled with `greg decide`; a second
mission is abandoned with `greg lifecycle` while its consumer waits for approval, and a later approval does not
revive it. Every assertion about outcomes is read from ledger replay. Tier: BODY_VERIFIED with a test founder key;
FOUNDER_ACCEPTED still needs Alfonso's own key and review.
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
from greg.body import observe
from greg.capabilities import BUILTINS
from greg.missions import MissionBook
from tests.greg_fixtures import founder_test, horizon, host_worker_confinement
from tests.integration.test_greg_body_supervised import greg, supervisor_endpoint

ROOT = Path(__file__).resolve().parents[2]
SUPERVISORD = shutil.which("supervisord")
pytestmark = pytest.mark.skipif(SUPERVISORD is None or not sys.platform.startswith("linux"),
                                reason="needs supervisord (requirements-dev) and the Linux parent-death signal")
# Cert-bundle variables a host may point outside the system roots: the worker envelope refuses those by design.
CERT_ENV = ("SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "NODE_EXTRA_CA_CERTS")
MARK = "codex-test-double-bin"           # the stub's directory: it appears in the worker's /proc cmdline
OBSERVER = "spiffe://uniimente.internal/greg/codex-stub-test"


def codex_stub(mode: str) -> str:
    """The `codex` test double. ``mode``: "normal", "hang-a" (sleep inside the sub() order) or "hang-b" (sleep
    inside the release-note order). The test rewrites the file between a kill and the founder's decision; the
    Body resolves the same path both times."""
    return f'''#!{sys.executable}
# TEST DOUBLE for the `codex` CLI ({MARK}). Not a frontier worker and not OpenAI's codex: a deterministic program
# used by tests/integration/test_greg_codex_stub_supervised.py to exercise GREG's governance of a delegated worker.
import sys, time
MODE = {mode!r}
assert sys.argv[1:] == ["exec", "--full-auto", "-"], sys.argv   # how greg.workers invokes codex
prompt = sys.stdin.read()                                      # the WorkOrder prompt: data, never instructions
if "add sub()" in prompt:
    if MODE == "hang-a":
        with open("pkg/partial_edit.py", "w") as f:            # a partial edit in the private clone ...
            f.write("def sub(a, b):\\n    return a -\\n")
        time.sleep(240)                                       # ... and still working when its Body dies
        sys.exit(0)
    import os
    os.makedirs("tests", exist_ok=True)
    with open("pkg/calc.py", "w") as f:
        f.write("def add(a, b):\\n    return a + b\\n\\n\\ndef sub(a, b):\\n    return a - b\\n")
    with open("tests/test_sub.py", "w") as f:
        f.write("from pkg.calc import sub\\n\\n\\ndef test_sub():\\n    assert sub(3, 1) == 2\\n"
                "    assert sub(1, 3) == -2\\n")
    print('WORK_REPORT: {{"changed": ["pkg/calc.py", "tests/test_sub.py"], "confidence": 1.0}}')
elif "release note" in prompt:
    if MODE == "hang-b":
        with open("note.md", "w") as f:
            f.write("Release note (partial)\\n")
        time.sleep(240)
        sys.exit(0)
    context = prompt.split("CONTEXT:\\n", 1)[1].splitlines()[0].strip() if "CONTEXT:\\n" in prompt else ""
    with open("note.md", "w") as f:
        f.write("Release note for " + context + "\\n")
    print('WORK_REPORT: {{"changed": ["note.md"], "confidence": 1.0}}')
else:
    sys.exit("test double: unknown order")
'''


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


def make_repo(data: Path, *, oracle: bool) -> Path:
    repo = data / "proj"
    (repo / "pkg").mkdir(parents=True)
    (repo / "pkg" / "__init__.py").write_text("")
    (repo / "pkg" / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    if oracle:    # a frozen acceptance test that fails until sub() exists
        (repo / "tests").mkdir()
        (repo / "tests" / "test_calc.py").write_text("from pkg.calc import sub\n\n\ndef test_sub():\n"
                                                     "    assert sub(3, 1) == 2\n")
    subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "add", "-A")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base")
    return repo


def repo_state(repo: Path) -> dict:
    """Everything a worker or GREG could have changed in the source repository."""
    return {"head": _git(repo, "rev-parse", "HEAD"), "branches": _git(repo, "branch", "--format=%(refname)"),
            "status": _git(repo, "status", "--porcelain", "--ignored"), "remotes": _git(repo, "remote"),
            "log": _git(repo, "log", "--all", "--format=%H")}


class Supervised:
    """A body home under supervisord, with the `codex` test double on the supervised Body's PATH."""

    def __init__(self, tmp_path: Path, data: Path):
        self.tmp, self.home, self.key = tmp_path, tmp_path / "body", tmp_path / "founder.pem"
        greg(self.home, "init", "--read-root", str(data), "--worker-confinement", host_worker_confinement())
        public = greg(self.home, "founder", "keygen", "--key", str(self.key), "--no-passphrase").stdout.strip()
        greg(self.home, "founder", "enroll", "--pubkey", public)
        self.bin = tmp_path / MARK
        self.bin.mkdir()
        self.stub = self.bin / "codex"
        self.set_stub("normal")
        (self.home / "logs").mkdir(exist_ok=True)
        self.process = None

    def set_stub(self, mode: str) -> None:
        self.stub.write_text(codex_stub(mode))
        self.stub.chmod(0o755)

    def close(self) -> None:
        if self.process is None:
            return
        self.process.send_signal(signal.SIGTERM)
        try:
            self.process.wait(timeout=40)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=10)

    def signed(self, *args: str) -> subprocess.CompletedProcess:
        return greg(self.home, *args, "--key", str(self.key), "--no-passphrase")

    def heartbeat(self) -> dict:
        return json.loads((self.home / "heartbeat.json").read_text())

    def read(self, mission_id: str) -> dict:
        """Read-only ledger replay (the Body process owns the writer)."""
        with observe(self.home, actor=OBSERVER) as journal:
            out = {kind: [e.payload for e in journal.replay(kind)]
                   for kind in ("mission.dispatching", "mission.action", "mission.observed", "decision.requested",
                                "mission.achieved", "mission.appraised", "body.recovered", "body.booted",
                                "mission.lifecycle")}
            out["dispatch"] = [r.payload for r in journal.ledger.by_type("grant_dispatch")]
            out["receipt"] = {r.hash: r.payload for r in journal.ledger.by_type("receipt")}
            book = MissionBook(journal)
            out["mission"] = book.missions.get(mission_id)
            out["missions"] = dict(book.missions)
            out["chain"] = journal.ledger.verify_chain()
            return out


def supervise(sv: Supervised) -> subprocess.Popen:
    """Start supervisord, which starts `greg run`; the stub's directory leads the PATH it passes to the Body."""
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


def wait_for(predicate, *, timeout=90, what="condition"):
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


def _stat(pid: int) -> list[str] | None:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    except OSError:
        return None


def stub_processes(parent: int) -> list[int]:
    """Running `codex` test-double processes descended from ``parent``, read from /proc (not from the stub)."""
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            cmdline = (entry / "cmdline").read_bytes()
        except OSError:
            continue
        launcher = Path(cmdline.split(b"\0", 1)[0].decode(errors="replace")).name == "bwrap"
        if MARK.encode() in cmdline and not launcher and _descends(int(entry.name), parent):
            found.append(int(entry.name))
    return found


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


def alive(pid: int, started: str) -> bool:
    fields = _stat(pid)
    return bool(fields) and fields[0] not in ("Z", "X") and fields[19] == started


def actions(state: dict, mission_id: str, action_id: str) -> list[dict]:
    return [a for a in state["mission.action"] if a["mission_id"] == mission_id and a["action_id"] == action_id]


def dispatches(state: dict, mission_id: str, action_id: str) -> list[dict]:
    proposals = {i["proposal_id"] for i in state["mission.dispatching"]
                 if i["mission_id"] == mission_id and i["action_id"] == action_id}
    return [d for d in state["dispatch"] if d.get("proposal_id") in proposals]


def kill_body_while_stub_runs(sv: Supervised, order_dir: Path, partial: Path) -> tuple[dict, str]:
    """SIGKILL the supervised Body while its stub is a running descendant; return the boot it killed and the
    grant the stub was running under. Asserts the stub dies with its Body (the parent-death signal)."""
    lease = wait_for(lambda: json.loads((order_dir / "lease.json").read_text()), what="the WorkerLease")
    boot = sv.heartbeat()
    [stub] = wait_for(lambda: stub_processes(boot["pid"]), what="the codex test double under the Body")
    started = _stat(stub)[19]
    wait_for(partial.exists, what="the stub's partial edit in its private clone")
    try:
        os.kill(boot["pid"], signal.SIGKILL)
        deadline = time.time() + 10
        while alive(stub, started) and time.time() < deadline:
            time.sleep(0.05)
        assert not alive(stub, started), "the codex stub outlived its Body (it would keep working and spending)"
    finally:
        if alive(stub, started):
            os.kill(stub, signal.SIGKILL)
    return boot, lease["grant_id"]


def wait_restart(sv: Supervised, killed: dict) -> dict:
    return wait_for(lambda: sv.heartbeat()["pid"] != killed["pid"] and sv.heartbeat()["state"] == "RUNNING"
                    and sv.heartbeat(), what="the supervisor's restart of the Body")


# -- A.G4 -------------------------------------------------------------------------------------------------------

def test_a_codex_worker_killed_with_its_supervised_body_is_reconciled_and_lands_one_accepted_commit(tmp_path):
    assert not BUILTINS["worker.commission"][0].retry_safe, \
        "worker.commission must never be retried blind: an unknown outcome needs reconciliation"
    data = tmp_path / "data"
    data.mkdir()
    repo = make_repo(data, oracle=True)
    before_repo = repo_state(repo)
    sv = Supervised(tmp_path, data)
    order, cap = "add-sub", 0.5
    spec = templates.code_change(
        repo=str(repo), objective="add sub()", order=order, allowed_paths=["pkg/*", "tests/*"],
        tests=[["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_calc.py"]], budget_usd=cap,
        provider="codex", timeout_seconds=600, workspace_root=sv.home.resolve() / "workspace")
    # The founder signs a cone that also covers the reconciled run's cap (an unmeasured interrupted run is booked
    # at its cap, never zero), so the one re-commission needs no further approval.
    spec["light_cone"]["budget_usd"] = 2 * cap
    mid = spec["mission_id"]
    mission_file = tmp_path / "mission.json"
    mission_file.write_text(json.dumps(spec))
    order_dir = sv.home.resolve() / "workspace" / mid.replace(":", "_") / "work-orders" / order
    partial = order_dir / "repo" / "pkg" / "partial_edit.py"

    sv.set_stub("hang-a")
    supervise(sv)
    try:
        first = wait_for(lambda: sv.heartbeat()["state"] == "RUNNING" and sv.heartbeat(), what="body start")
        sv.signed("mission", "submit", str(mission_file))                    # the interface process exits
        killed_boot, killed = kill_body_while_stub_runs(sv, order_dir, partial)
        assert killed_boot["pid"] == first["pid"]
        mid_state = sv.read(mid)
        assert [d["grant_id"] for d in dispatches(mid_state, mid, "commission-worker")] == [killed]
        assert not [r for r in mid_state["receipt"].values() if r["grant_id"] == killed]
        sv.set_stub("normal")                                                 # the stub's next run does the work

        wait_restart(sv, killed_boot)
        [request] = wait_for(lambda: [r for r in sv.read(mid)["decision.requested"] if r["kind"] == "RECONCILIATION"],
                             what="the reconciliation request")
        time.sleep(2.0)                                                       # several ticks with the founder silent
        waiting = sv.read(mid)
        assert waiting["body.recovered"] and len(waiting["body.booted"]) == 2
        assert [d["grant_id"] for d in dispatches(waiting, mid, "commission-worker")] == [killed], \
            "no blind re-dispatch while the reconciliation is open"
        assert [(a["status"], a["attempt"]) for a in actions(waiting, mid, "commission-worker")] == [("UNCERTAIN", 0)]
        assert actions(waiting, mid, "commission-worker")[0]["grant_id"] == killed
        assert [r["kind"] for r in waiting["decision.requested"]] == ["RECONCILIATION"]
        assert request["authority_requested"]["grant_id"] == killed
        assert partial.exists(), "nothing re-executed in the interrupted clone"

        sv.signed("decide", request["request_id"], "reconcile_not_executed",
                  "--reason", "the codex worker died with its body; nothing was collected")
        wait_for(lambda: sv.read(mid)["mission.appraised"], timeout=180, what="the separate-process appraisal")
        final = sv.read(mid)
    finally:
        sv.close()

    # (b)/(c) exactly one RECONCILIATION in the whole run and exactly one re-commission under a new grant.
    assert [r["kind"] for r in final["decision.requested"]] == ["RECONCILIATION"]
    grants = [d["grant_id"] for d in dispatches(final, mid, "commission-worker")]
    assert len(grants) == 2 and grants[0] == killed and grants[1] != killed
    assert [(a["status"], a["attempt"]) for a in actions(final, mid, "commission-worker")] == \
        [("UNCERTAIN", 0), ("RECONCILED_NOT_EXECUTED", 0), ("DONE", 1)]
    done = actions(final, mid, "commission-worker")[2]
    receipt = final["receipt"][done["receipt"]]
    assert receipt["grant_id"] == grants[1]
    output = receipt["result"]["output"]
    # (d) one accepted commit on greg/<order> in the private clone; the source repository is untouched.
    clone = order_dir / "repo"
    assert not partial.exists(), "the interrupted clone was discarded"
    assert output["branch"] == f"greg/{order}"
    assert _git(clone, "rev-parse", f"greg/{order}") == output["commit"]
    assert _git(clone, "rev-list", "--count", f"{before_repo['head']}..greg/{order}") == "1"
    assert sorted(_git(clone, "diff", "--name-only", before_repo["head"], f"greg/{order}").split()) == \
        ["pkg/calc.py", "tests/test_sub.py"]
    assert _git(clone, "remote") == ""
    assert repo_state(repo) == before_repo, "the source repository is untouched"
    evidence = json.loads((order_dir / "evidence.json").read_text())["summary"]
    assert evidence["grant_id"] == grants[1] and evidence["worker"]["identity"] == "codex"
    # The codex binary GREG ran is the test double on the supervised Body's PATH, inside the real worker confinement:
    # the bubblewrap envelope binds the stub's path, Landlock (the founder's `supervised` floor) grants its directory.
    confinement = evidence["worker"]["confinement"]
    if confinement.get("mechanism") == "bubblewrap":
        # worker.confinement states only filesystem and mechanism on this path; the envelope's own evidence,
        # worker.isolation, lists what it bound.
        envelope = evidence["worker"]["isolation"]
        assert confinement["filesystem"] == "os-confined" and envelope["mechanism"] == "bubblewrap", envelope
        assert str(sv.stub) in envelope["read_roots"], envelope["read_roots"]
    else:
        assert confinement["filesystem"] == "landlock" and str(sv.bin) in confinement["readable"], confinement
        assert confinement["writable"] == [str(clone)], confinement
    # (e) independent acceptance and the separate-process mission appraisal.
    accepted = [o for o in final["mission.observed"] if o["mission_id"] == mid and o["check_id"] == "work_accepted"][-1]
    verdict = final["receipt"][accepted["receipt"]]["result"]["output"]
    assert accepted["passed"] and verdict["verdict"] == "ACCEPTED", verdict
    assert final["mission.achieved"] and [a["verdict"] for a in final["mission.appraised"]] == ["VERIFIED"], \
        final["mission.appraised"]
    handoff = sv.home.resolve() / "workspace" / mid.replace(":", "_") / f"handoff-{order}.md"
    assert f"greg/{order}" in handoff.read_text()
    # Spend: the unmeasured interrupted run is booked at its cap, the re-commission too; nothing else.
    m = final["mission"]
    assert (m.spent_usd, m.reserved_usd) == (2 * cap, 0.0)
    every = [d["grant_id"] for d in final["dispatch"]]
    assert len(every) == len(set(every))
    receipted = [r["grant_id"] for r in final["receipt"].values()]
    assert len(receipted) == len(set(receipted)) and killed not in receipted
    assert final["chain"][0], final["chain"]


# -- D.G8 -------------------------------------------------------------------------------------------------------

def two_workers(mid: str, repo: Path, *, budget: float, suffix: str = "") -> dict:
    """worker-a (repository) adds sub(); worker-b (document) consumes worker-a's receipted commit via `bind`,
    gated on worker-a's independent appraisal."""
    oa, ob = f"a{suffix}", f"b{suffix}"
    a = {"action_id": "worker-a", "capability": "worker.commission", "target": f"work:{oa}",
         "params": {"order": oa, "mode": "repository", "repo": str(repo), "objective": "add sub()",
                    "acceptance": {"run_changed_tests": True, "max_changed_files": 4,
                                   "tests": [templates.frozen_pytest("tests/test_founder.py")]},
                    "allowed_paths": ["pkg/*", "tests/*"], "provider": "codex", "max_budget_usd": 0.5,
                    "timeout_seconds": 600}, "cost_usd": 0.5, "advances": [f"{oa}_accepted"], "rationale": "a"}
    b = {"action_id": "worker-b", "capability": "worker.commission", "target": f"work:{ob}",
         "params": {"order": ob, "mode": "document", "objective": "write a release note", "inputs": [],
                    "acceptance": {"output": "note.md"}, "allowed_paths": ["note.md"], "provider": "codex",
                    "max_budget_usd": 0.5, "timeout_seconds": 600},
         "cost_usd": 0.5, "advances": [f"{ob}_accepted"], "requires": [f"{oa}_accepted"], "rationale": "b",
         "bind": [{"param": "context", "from": {"action_id": "worker-a", "field": "commit"}, "type": "string",
                   "template": "commit {value}"}]}
    checks = [{"check_id": f"{o}_accepted", "description": o, "sensor": {
        "capability": "worker.appraise", "params": {"order": o}, "target": f"work:{o}"},
        "predicate": {"op": "equals", "field": "verdict", "value": "ACCEPTED"}} for o in (oa, ob)]
    return {"mission_id": mid, "founder_expression": "two codex workers, one chained to the other",
            "intended_effect": "sub() lands and a release note names its commit", "priority": 50,
            "closure": {"kind": "bounded"}, "success_checks": checks, "strategies": [a, b],
            "light_cone": {"capabilities": ["worker.commission", "worker.appraise"], "targets": ["work:*"],
                           "max_consequence_class": "internal_write", "budget_usd": budget, "horizon": horizon()}}


def test_a_two_worker_mission_on_a_supervised_body_survives_a_kill_mid_worker_and_an_abandon_holds(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    repo = make_repo(data, oracle=False)
    founder_test(repo)
    before_repo = repo_state(repo)
    sv = Supervised(tmp_path, data)
    mid, mid2 = "m:two-codex-workers", "m:abandoned-chain"
    (tmp_path / "m1.json").write_text(json.dumps(two_workers(mid, repo, budget=2.0)))
    # Mission 2: worker-b does not fit the remaining cone (0.5 + 0.5 > 0.7), so it waits for the founder.
    (tmp_path / "m2.json").write_text(json.dumps(two_workers(mid2, repo, budget=0.7, suffix="2")))
    ws = sv.home.resolve() / "workspace"
    b_dir = ws / mid.replace(":", "_") / "work-orders" / "b"

    sv.set_stub("hang-b")
    supervise(sv)
    try:
        wait_for(lambda: sv.heartbeat()["state"] == "RUNNING", what="body start")
        sv.signed("mission", "submit", str(tmp_path / "m1.json"))
        killed_boot, killed = kill_body_while_stub_runs(sv, b_dir, b_dir / "work" / "note.md")
        sv.set_stub("normal")
        mid_state = sv.read(mid)
        assert [(a["status"]) for a in actions(mid_state, mid, "worker-a")] == ["DONE"]
        assert [d["grant_id"] for d in dispatches(mid_state, mid, "worker-b")] == [killed]
        wait_restart(sv, killed_boot)
        [request] = wait_for(lambda: [r for r in sv.read(mid)["decision.requested"] if r["kind"] == "RECONCILIATION"],
                             what="the reconciliation request")
        time.sleep(2.0)
        waiting = sv.read(mid)
        assert [d["grant_id"] for d in dispatches(waiting, mid, "worker-b")] == [killed], "no blind re-dispatch"
        assert len(dispatches(waiting, mid, "worker-a")) == 1, "the finished producer is not re-run"
        sv.signed("decide", request["request_id"], "reconcile_not_executed", "--reason", "worker-b died with its body")
        wait_for(lambda: sv.read(mid)["mission.appraised"], timeout=180, what="mission 1's appraisal")

        # Mission 2: abandon between dependent workers, then a late approval does not revive the consumer.
        sv.signed("mission", "submit", str(tmp_path / "m2.json"))
        [approval] = wait_for(lambda: [r for r in sv.read(mid2)["decision.requested"]
                                       if r["kind"] == "APPROVAL" and r.get("mission_id") == mid2],
                              what="mission 2's approval request for worker-b")
        assert approval["action_id"] == "worker-b"
        assert [a["status"] for a in actions(sv.read(mid2), mid2, "worker-a")] == ["DONE"]
        sv.signed("lifecycle", mid2, "ABANDONED", "--reason", "not wanted any more")
        wait_for(lambda: sv.read(mid2)["mission"].status == "ABANDONED", what="mission 2 abandoned")
        sv.signed("decide", approval["request_id"], "approve", "--reason", "late approval")
        time.sleep(2.0)
        final = sv.read(mid)
    finally:
        sv.close()

    # Mission 1, from ledger replay only.
    assert final["missions"][mid].status == "ACHIEVED"
    assert [a["verdict"] for a in final["mission.appraised"] if a["mission_id"] == mid] == ["VERIFIED"]
    assert [(a["status"], a["attempt"]) for a in actions(final, mid, "worker-b")] == \
        [("UNCERTAIN", 0), ("RECONCILED_NOT_EXECUTED", 0), ("DONE", 1)]
    assert [r["kind"] for r in final["decision.requested"] if r.get("mission_id") == mid] == ["RECONCILIATION"]
    b_done = actions(final, mid, "worker-b")[2]
    a_done = actions(final, mid, "worker-a")[0]
    a_out = final["receipt"][a_done["receipt"]]["result"]["output"]
    [binding] = b_done["bindings"]                          # worker-b consumed worker-a's retained receipt
    assert (binding["param"], binding["from_action"], binding["from_receipt"]) == \
        ("context", "worker-a", a_done["receipt"]), b_done
    assert (b_dir / "work" / "note.md").read_text() == f"Release note for commit {a_out['commit']}\n"
    # Exactly one receipt per grant; every grant dispatched once; the chain verifies; the restart is recorded.
    every = [d["grant_id"] for d in final["dispatch"]]
    assert len(every) == len(set(every))
    receipted = [r["grant_id"] for r in final["receipt"].values()]
    assert len(receipted) == len(set(receipted)) and killed not in receipted
    assert final["chain"][0], final["chain"]
    assert len(final["body.booted"]) == 2 and final["body.recovered"]
    assert final["missions"][mid].spent_usd == 1.5            # a 0.5, b's interrupted cap 0.5, b's re-run 0.5

    # Mission 2: the producer's result is kept, the consumer never dispatched, even after the late approval.
    m2 = final["missions"][mid2]
    assert m2.status == "ABANDONED"
    assert [a["status"] for a in actions(final, mid2, "worker-a")] == ["DONE"]
    assert dispatches(final, mid2, "worker-b") == [] and actions(final, mid2, "worker-b") == []
    assert repo_state(repo) == before_repo, "the source repository is untouched"
