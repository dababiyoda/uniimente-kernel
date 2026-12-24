"""Decision 2 of 2026-12-15: the lease governs the worker.

Before a worker is cloned, launched or paid, GREG computes the lease's remaining seconds (the single-action grant's
expiry, read against a monotonic clock), the worker's signed timeout and the collection margin, and either runs the
worker inside the lease, clamps its deadline inside it, or abstains with the reason. It never extends a lease. At
the deadline the worker's whole process tree dies, a setsid'd grandchild included; an expired worker cannot commit;
what comes back outside the lease is quarantined evidence, never ACCEPTED; a provider whose remote run cannot be
cancelled is UNCERTAIN and reconciled. The code_change template's default timeout now fits the 900 s grant.

The commission tests call the real worker.commission adapter with a real CliAgentWorker (a labelled Python stand-in
for an agent CLI, supervised on this host's confinement floor) on a real git repository: SANDBOX_VERIFIED.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
import signal
from pathlib import Path
import subprocess
import sys
import time

import pytest

from greg import templates, workers
from greg.capabilities import BUILTINS, InvocationContext, SecretBroker
from tests.greg_fixtures import supervised_floor

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the process-tree kill reads /proc")


def _alive(pid: int) -> bool:
    """The grandchild is still running: its pid exists, is not a zombie, and is still the setsid stand-in (a pid
    reused by another process under load is not it)."""
    try:
        with open(f"/proc/{pid}/stat", "rb") as f:
            stat = f.read()
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            cmdline = f.read()
    except OSError:
        return False
    return stat[stat.rindex(b")") + 2:].split()[0] != b"Z" and b"os.setsid()" in cmdline


# -- the plan, before anything runs ---------------------------------------------------------------------------------

def test_the_plan_runs_inside_clamps_or_abstains_and_never_extends():
    margin = workers.LEASE_COMMIT_MARGIN
    assert workers.lease_plan(600, None)["decision"] == "no_expiry"
    assert workers.lease_plan(600, 900)["decision"] == "within_lease"
    clamped = workers.lease_plan(1200, 900)
    assert clamped["decision"] == "clamped" and clamped["worker_seconds"] == 900 - margin < 1200
    assert clamped["expected_seconds"] == 1200 and clamped["remaining_lease_seconds"] == 900
    abstained = workers.lease_plan(600, margin + workers.MIN_WORKER_SECONDS - 1)
    assert abstained["decision"] == "abstained" and abstained["worker_seconds"] == 0
    assert "decompose" in abstained["why"] and "founder authorizes a longer lease" in abstained["why"]
    for remaining in (0, 50, 900, 3000):
        assert workers.lease_plan(3600, remaining)["worker_seconds"] <= max(0, remaining - margin), "never extended"


def test_a_wall_clock_that_jumps_either_way_cannot_extend_the_lease():
    clock = workers.LeaseClock(NOW + timedelta(seconds=900), NOW, 1000.0)
    assert clock.remaining(NOW, 1000.0) == 900
    # The wall clock jumps back an hour: the monotonic reading still ends the lease on time.
    assert clock.remaining(NOW - timedelta(hours=1), 1500.0) == pytest.approx(400)
    assert clock.expired(NOW - timedelta(hours=1), 1900.0)
    # The wall clock jumps forward past the expiry: the lease ends early (the Gate reads the wall clock too).
    assert clock.expired(NOW + timedelta(hours=1), 1001.0)
    assert not workers.LeaseClock(None, NOW, 0.0).expired(NOW, 10 ** 9), "no expiry, no lease to end"


def test_the_code_change_template_fits_its_worker_inside_the_grant():
    from policy.consequence_gate import GRANT_TTL
    spec = templates.code_change(repo=".", objective="add sub()")
    timeout = spec["strategies"][0]["params"]["timeout_seconds"]
    assert timeout + workers.LEASE_COMMIT_MARGIN <= GRANT_TTL.total_seconds(), "the default fits the lease"
    with pytest.raises(ValueError, match="does not fit the worker's lease.*Decompose"):
        templates.code_change(repo=".", objective="add sub()", timeout_seconds=1200)


# -- the real adapter ------------------------------------------------------------------------------------------------

def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


def _repo(root: Path) -> Path:
    repo = root / "proj"
    (repo / "pkg").mkdir(parents=True)
    (repo / "pkg" / "__init__.py").write_text("")
    (repo / "pkg" / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "add", "-A")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base")
    return repo


# A labelled stand-in for an agent CLI: it edits the clone, starts a grandchild that calls setsid (leaving the
# worker's process group) and keeps writing a heartbeat, then works far longer than any lease here.
SPAWNER = r'''
import os, subprocess, sys, time
from pathlib import Path
Path("pkg/calc.py").write_text("def add(a, b):\n    return a + b\n\n\ndef sub(a, b):\n    return a - b\n")
beat, pids, seconds = sys.argv[1], sys.argv[2], int(sys.argv[3])   # inside the clone: the floor confines writes
child = subprocess.Popen([sys.executable, "-c",
    "import os, time\nos.setsid()\nopen(%r, 'a').write(str(os.getpid()) + '\\n')\n"
    "while True:\n    open(%r, 'a').write('.')\n    time.sleep(0.05)\n" % (pids, beat)],
    )
time.sleep(seconds)
'''


def _commission(tmp_path, monkeypatch, *, lease_seconds, timeout=60, run_seconds=60, provider_cls=None, tests=None):
    monkeypatch.setattr(workers, "LEASE_COMMIT_MARGIN", 1.0)
    monkeypatch.setattr(workers, "MIN_WORKER_SECONDS", 0.5)
    data = tmp_path / "data"
    data.mkdir()
    repo = _repo(data)
    script = tmp_path / "stand_in.py"
    script.write_text(SPAWNER)
    cls = provider_cls or workers.CliAgentWorker
    provider = cls("lease-stand-in", [sys.executable, str(script), "beat.txt", "pids.txt", str(run_seconds)],
                   stdin=True, reviewed=True)
    monkeypatch.setitem(workers.PROVIDERS, "lease-stand-in", provider)
    expires = datetime.now(timezone.utc) + timedelta(seconds=lease_seconds)
    ctx = InvocationContext(workspace=tmp_path / "workspace", read_roots=(data,),
                            secrets=SecretBroker(tmp_path / "secrets.json"),
                            manifest=BUILTINS["worker.commission"][0], mission_id="m:lease",
                            grant_id="g-lease", grant_expires_at=expires.isoformat().replace("+00:00", "Z"),
                            worker_confinement=supervised_floor(monkeypatch))
    params = {"order": "lease", "mode": "repository", "repo": str(repo), "objective": "add sub()",
              "provider": "lease-stand-in", "max_budget_usd": 0.5, "timeout_seconds": timeout,
              "allowed_paths": ["pkg/*"], "acceptance": {"run_changed_tests": True, "max_changed_files": 4,
                                                     **({"tests": tests} if tests else {})}}
    started = time.monotonic()
    try:
        summary = workers.commission(params, ctx)
    except workers.WorkerError as exc:
        return {"error": str(exc), "root": ctx.workspace / "work-orders" / "lease", "repo": repo}
    elapsed = time.monotonic() - started
    root = ctx.workspace / "work-orders" / "lease"
    return {"summary": summary, "elapsed": elapsed, "beat": root / "repo" / "beat.txt", "pids": root / "repo" / "pids.txt", "repo": repo, "ctx": ctx,
            "lease": json.loads((root / "lease.json").read_text()), "root": root}


def test_at_the_lease_deadline_the_whole_tree_dies_and_nothing_is_committed(tmp_path, monkeypatch):
    run = _commission(tmp_path, monkeypatch, lease_seconds=4)
    summary, lease = run["summary"], run["lease"]
    assert lease["plan"]["decision"] == "clamped" and lease["plan"]["expected_seconds"] == 60
    assert lease["worker_deadline_seconds"] == summary["lease"]["worker_seconds"] <= 3
    assert run["elapsed"] < 15, "the worker was stopped at the lease deadline, not at its 60 s timeout"
    pids = [int(p) for p in run["pids"].read_text().split()]
    assert pids, "the stand-in started its setsid grandchild"
    assert not any(_alive(p) for p in pids), "the grandchild that left the process group died with the worker"
    before = run["beat"].stat().st_size
    time.sleep(0.5)
    assert run["beat"].stat().st_size == before, "nothing the worker started is still writing"
    assert summary["lease"]["stopped_by_lease"] is True
    assert summary["commit"] is None and summary["branch"] is None, "an expired worker cannot commit"
    assert "refs/heads/greg/lease" not in _git(run["root"] / "repo", "show-ref") if (run["root"] / "repo").exists() \
        else True
    # A CLI's remote run cannot be proved cancelled: UNCERTAIN, reconciled before further execution.
    assert summary["status"] == "UNCERTAIN" and summary["remote_cancellation"].startswith("not guaranteed")
    assert summary["quarantined"] is True
    verdict = workers.appraise({"order": "lease"}, run["ctx"])
    assert verdict["verdict"] != "ACCEPTED"
    assert _git(run["repo"], "status", "--porcelain") == "" and _git(run["repo"], "branch", "--list", "greg/*") == ""


class InertStandIn(workers.CliAgentWorker):
    """The same stand-in declared consequence-inert, as the founder-signed script worker is: its lease stop is a
    plain LEASE_EXPIRED, no remote run to reconcile."""
    CONSEQUENCE_INERT = True


def test_an_inert_worker_stopped_by_its_lease_is_a_quarantined_lease_expiry(tmp_path, monkeypatch):
    run = _commission(tmp_path, monkeypatch, lease_seconds=4, provider_cls=InertStandIn)
    summary = run["summary"]
    assert summary["status"] == "LEASE_EXPIRED" and summary["remote_cancellation"] is None
    assert summary["quarantined"] is True and summary["commit"] is None
    assert summary["lease"]["within_lease"] is False
    assert workers.appraise({"order": "lease"}, run["ctx"])["verdict"] == "REJECTED"


def test_a_lease_too_short_for_any_work_abstains_before_cloning_or_spending(tmp_path, monkeypatch):
    run = _commission(tmp_path, monkeypatch, lease_seconds=1.2)
    assert "GREG abstains before cloning or spending" in run["error"]
    assert not run["root"].exists(), "nothing was cloned, written or launched"


def test_a_worker_inside_its_lease_commits_as_before(tmp_path, monkeypatch):
    run = _commission(tmp_path, monkeypatch, lease_seconds=120, timeout=30, run_seconds=2)
    summary = run["summary"]
    assert run["lease"]["plan"]["decision"] == "within_lease" and summary["lease"]["within_lease"] is True
    assert summary["status"] == "COMPLETED" and summary["commit"] and summary["quarantined"] is False
    assert not any(_alive(int(p)) for p in run["pids"].read_text().split()), \
        "the grandchild a finished worker left behind is killed too"


def test_a_wall_clock_jump_back_during_the_run_does_not_let_an_expired_worker_commit(tmp_path, monkeypatch):
    """The collector's wall clock says an hour remains; the monotonic reading of the same expiry says the lease ran
    out while the worker ran. GREG does not commit."""
    real = workers._utcnow
    calls = {"n": 0}

    def jumping():
        calls["n"] += 1
        return real() if calls["n"] == 1 else real() - timedelta(hours=1)     # back an hour after the plan
    monkeypatch.setattr(workers, "_utcnow", jumping)

    class Slow(workers.CliAgentWorker):
        def run(self, order, cwd, **kw):
            report = super().run(order, cwd, **kw)
            time.sleep(2.5)                                    # returns after the 2 s lease, worker exited cleanly
            return report
    run = _commission(tmp_path, monkeypatch, lease_seconds=2, timeout=30, run_seconds=0, provider_cls=Slow)
    summary = run["summary"]
    assert summary["commit"] is None and summary["lease"]["within_lease"] is False
    assert summary["status"] == "LEASE_EXPIRED" and summary["quarantined"] is True


def test_a_worker_that_fails_after_its_lease_is_read_as_a_lease_expiry(tmp_path, monkeypatch):
    """A worker that returns an error after its lease ended: nothing reaches the commit check, so the collector's own
    reading at the worker's return is what records the expiry."""
    class FailsLate(workers.CliAgentWorker):
        def run(self, order, cwd, **kw):
            report = super().run(order, cwd, **kw)
            time.sleep(2.5)
            report.error = "the stand-in exited 1"
            return report
    run = _commission(tmp_path, monkeypatch, lease_seconds=2, timeout=30, run_seconds=0, provider_cls=FailsLate)
    summary = run["summary"]
    assert summary["lease"]["within_lease"] is False and summary["status"] == "LEASE_EXPIRED"
    assert summary["commit"] is None and summary["quarantined"] is True


def test_a_lease_that_ends_during_acceptance_leaves_nothing_committed(tmp_path, monkeypatch):
    """The worker returns in time; GREG's acceptance run is clamped to the lease, but tearing it down takes longer
    than the reserve (modelled by a slow return), so the lease ends between the tests and the commit. The last check
    before the commit is the lease's: nothing is committed."""
    monkeypatch.setattr(workers, "LEASE_COMMIT_RESERVE", 0)
    real = workers.run_tests

    def slow_teardown(*args, **kwargs):
        out = real(*args, **kwargs)
        time.sleep(1.5)
        return out
    monkeypatch.setattr(workers, "run_tests", slow_teardown)
    run = _commission(tmp_path, monkeypatch, lease_seconds=5, timeout=30, run_seconds=0,
                      tests=[[sys.executable, "-c", "import time; time.sleep(60)"]])
    summary = run["summary"]
    assert run["elapsed"] < 20, "the acceptance run was clamped to the lease"
    assert summary["commit"] is None and summary["branch"] is None
    assert summary["status"] == "LEASE_EXPIRED" and summary["lease"]["within_lease"] is False


@pytest.mark.parametrize("last", ["", "os.kill(os.getppid(), 9)\n"], ids=["worker ends", "worker kills its keeper"])
def test_supervised_runs_mark_their_children_and_kill_the_tree(tmp_path, last):
    """The bare runner: a grandchild that setsid's away, and whose parent then exits so it is reparented out of the
    tree, is still found by its lease token and killed when the run ends. A worker that first kills the keeper process
    above it (greg.workers._keep; same user, no envelope) leaves only the token to find that grandchild by."""
    pids = tmp_path / "pids.txt"
    code = ("import os, subprocess, sys, time\n"
            "p = %r\n"
            "subprocess.Popen([sys.executable, '-c', 'import os, time\\nos.setsid()\\n"
            "open(%%r, \"w\").write(str(os.getpid()))\\ntime.sleep(60)' %% p])\n"
            "while not (os.path.exists(p) and open(p).read()):\n    time.sleep(0.02)\n" % str(pids)) + last
    workers.supervised_run([sys.executable, "-c", code], timeout=20, cwd=tmp_path, env=dict(os.environ))
    pid = int(pids.read_text())
    deadline = time.monotonic() + 2
    while _alive(pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not _alive(pid), "an orphaned grandchild carrying the lease token survived its run"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="PR_SET_CHILD_SUBREAPER is Linux-only")
@pytest.mark.parametrize("keeper", [True, False], ids=["with the keeper", "the leader alone"])
def test_a_detached_child_that_wiped_its_environment_dies_with_the_run(tmp_path, monkeypatch, keeper):
    """It left the session, its parent exited, and it carries no lease token: only a parent link still names it, to the
    worker's leader, which is a subreaper, and after that to the keeper (greg.workers._keeper_spec_for). Each layer alone does."""
    if not keeper:
        monkeypatch.setattr(workers, "_keeper_spec_for", lambda body, preexec_fn: (False, None))
    pids = tmp_path / "pids.txt"
    child = f"import os, time; os.setsid(); open({str(pids)!r}, 'w').write(str(os.getpid())); time.sleep(60)"
    code = ("import os, sys, time\n"
            "if os.fork() == 0:\n    os.setsid()\n    if os.fork():\n        os._exit(0)\n"
            f"    os.execve(sys.executable, [sys.executable, '-c', {child!r}], {{}})\n"
            "os.wait()\ntime.sleep(60)\n")
    with pytest.raises(workers.WorkerInterrupted):
        workers.supervised_run([sys.executable, "-c", code], timeout=20, cwd=tmp_path, env=dict(os.environ),
                               preexec_fn=workers._die_with_body,
                               stop_check=lambda: pids.exists() and bool(pids.read_text()))
    pid = int(pids.read_text())
    deadline = time.monotonic() + 2
    while _alive(pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not _alive(pid), "a detached child with an empty environment survived its run"


def test_the_whole_tree_is_frozen_before_any_of_it_is_killed(monkeypatch):
    """A child forked between the scan and its parent's freeze is found by a second scan, before the leader's death
    would have handed it to init."""
    scans = iter([{900001: 1}, {900001: 1, 900002: 900001}, {900001: 1, 900002: 900001}])
    sent = []
    monkeypatch.setattr(workers, "_proc_table", lambda: next(scans, {}))
    monkeypatch.setattr(workers.os, "kill", lambda pid, sig: sent.append((pid, sig)))
    assert sorted(workers.kill_worker_tree(900001, None)) == [900001, 900002]
    first_kill = [sig for _, sig in sent].index(signal.SIGKILL)
    assert {pid for pid, sig in sent[:first_kill] if sig == signal.SIGSTOP} == {900001, 900002}
