"""Mission H gap G7: the founder's own supervisors, interrupted while a supervised Body runs a delegated worker.

tests/integration/test_greg_supervisor_kill_process.py kills supervisord. The founder's bodies do not run under
supervisord: the Chromebook installer enables a systemd *user* unit and a Mac uses a launchd agent. These tests use
those supervisors, with the files ``greg service install`` writes and the commands it prints:

* systemd (Linux): the user manager is SIGKILLed; the unit's main process is SIGKILLed; a Body started by hand holds
  the ledger when the unit starts, then dies.
* launchd (macOS): the agent is unloaded and loaded again; the agent's process is SIGKILLed. launchd is PID 1 on
  macOS and cannot be killed, so unloading the agent is the interruption that exists there.

In each, the Body is inside ``worker.commission`` (not retry-safe): the `codex` test double of
tests/integration/test_greg_codex_stub_supervised.py hangs in its WorkOrder. Each asserts that one Body at a time
writes the ledger, that the restarted Body records ``body.recovered`` and continues the ledger from its last record,
that the commission is UNCERTAIN with one RECONCILIATION ask and is not dispatched again, and that a signed
``reconcile_not_executed`` allows exactly one re-commission before the mission closes (on macOS: before its result is
held for the founder, because that host cannot confine the acceptance re-run).

They load a service under GREG's real label into the current user's supervisor, so they run only where
GREG_TEST_USER_SUPERVISOR=1 (a disposable host: .github/workflows/user-supervisor.yml) and refuse to start when that
service file already exists. With the variable set, a missing supervisor fails; it never skips.

The only change to a shipped service file is PATH, so the Body finds the test double. The founder key is a per-test
key, not Alfonso's; a CI runner is not his Chromebook or his Mac.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import plistlib
import re
import signal
import subprocess
import sys
import time

import pytest

from greg import isolation, service, templates
from tests.integration.test_greg_codex_stub_supervised import (OBSERVER, Supervised, actions, dispatches, make_repo, observe,
                                                               wait_for)

ROOT = Path(__file__).resolve().parents[2]
REQUIRED = os.environ.get("GREG_TEST_USER_SUPERVISOR") == "1"
pytestmark = pytest.mark.skipif(not REQUIRED, reason="loads a service into the current user's supervisor; set "
                                                     "GREG_TEST_USER_SUPERVISOR=1 on a disposable host")
linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="systemd user units are Linux")
macos = pytest.mark.skipif(sys.platform != "darwin", reason="launchd agents are macOS")
UNIT = "greg-body.service"


def out(*argv: str, check: bool = True) -> str:
    done = subprocess.run(argv, capture_output=True, text=True, timeout=90)
    assert not check or done.returncode == 0, f"{argv}: {done.stdout}{done.stderr}"
    return done.stdout.strip()


def running(pid: int) -> bool:
    state = out("ps", "-o", "stat=", "-p", str(pid), check=False)
    return bool(state) and not state.startswith("Z")


def stubs(sv: Supervised) -> list[int]:
    """Running processes of this test's `codex` double (its own directory is on their command line)."""
    found = []
    for line in out("ps", "-axww", "-o", "pid=,command=").splitlines():
        pid, _, command = line.strip().partition(" ")
        if f"{sv.bin}/codex" in command and Path(command.split()[0]).name != "bwrap" and running(int(pid)):
            found.append(int(pid))
    return found


class Systemd:
    """The current user's systemd manager, running the unit `greg service install --platform linux` writes."""

    def __init__(self, sv: Supervised):
        self.sv, self.system = sv, ([] if os.getuid() == 0 else ["sudo", "-n"])
        self.manager_unit = f"user@{os.getuid()}.service"
        self.path = Path.home() / ".config" / "systemd" / "user" / UNIT
        assert not self.path.exists(), f"{self.path} exists: refusing to replace a real service"
        assert service.install(sv.home, "linux") == self.path
        self.dropin = self.path.with_name(UNIT + ".d")
        self.dropin.mkdir()
        (self.dropin / "test-path.conf").write_text(
            f"[Service]\nEnvironment=PATH={sv.bin}:{os.environ['PATH']}\n")
        out("systemctl", "--user", "daemon-reload")

    def load(self) -> None:
        out("systemctl", "--user", "enable", "--now", UNIT)     # what service.load_instructions prints

    def show(self, name: str) -> str:
        return out("systemctl", "--user", "show", UNIT, "-p", name, "--value", check=False)

    def pid(self) -> int:
        return int(self.show("MainPID") or 0)

    def kill_manager(self) -> None:
        manager = int(out("systemctl", "show", self.manager_unit, "-p", "MainPID", "--value"))
        assert manager > 1
        os.kill(manager, signal.SIGKILL)
        wait_for(lambda: not running(manager), what="the user manager's death")

    def start_manager(self) -> None:
        out(*self.system, "systemctl", "start", self.manager_unit)      # what a login (or lingering) does

    def unload(self) -> None:
        out(*self.system, "systemctl", "start", self.manager_unit, check=False)
        out("systemctl", "--user", "disable", "--now", UNIT, check=False)
        (self.dropin / "test-path.conf").unlink(missing_ok=True)
        self.dropin.rmdir()
        self.path.unlink(missing_ok=True)
        out("systemctl", "--user", "daemon-reload", check=False)


class Launchd:
    """The current user's launchd domain, running the agent `greg service install --platform macos` writes."""

    def __init__(self, sv: Supervised):
        self.sv, self.domain = sv, f"gui/{os.getuid()}"
        self.path = Path.home() / "Library" / "LaunchAgents" / f"{service.LABEL}.plist"
        assert not self.path.exists(), f"{self.path} exists: refusing to replace a real service"
        assert service.install(sv.home, "macos") == self.path
        agent = plistlib.loads(self.path.read_bytes())
        agent["EnvironmentVariables"]["PATH"] = f"{sv.bin}:{os.environ['PATH']}"
        self.path.write_bytes(plistlib.dumps(agent))

    def load(self) -> None:
        for attempt in range(10):       # bootstrap can answer EIO while the previous instance is still leaving
            done = subprocess.run(["launchctl", "bootstrap", self.domain, str(self.path)], capture_output=True,
                                  text=True, timeout=60)
            if done.returncode == 0:
                return
            time.sleep(1)
        raise AssertionError(f"launchctl bootstrap: {done.stderr}")

    def pid(self) -> int:
        found = re.search(r"^\s*pid = (\d+)", out("launchctl", "print", f"{self.domain}/{service.LABEL}",
                                                  check=False), re.M)
        return int(found.group(1)) if found else 0

    def bootout(self) -> None:
        out("launchctl", "bootout", f"{self.domain}/{service.LABEL}", check=False)
        wait_for(lambda: not self.pid(), what="the agent to be unloaded")

    def unload(self) -> None:
        out("launchctl", "bootout", f"{self.domain}/{service.LABEL}", check=False)
        self.path.unlink(missing_ok=True)


class Run:
    """One Body home, its supervisor, and a signed mission whose worker hangs inside its WorkOrder."""

    def __init__(self, tmp_path: Path, supervisor):
        data = tmp_path / "data"
        data.mkdir()
        repo = make_repo(data, oracle=True)
        self.sv = Supervised(tmp_path, data)
        self.supervisor = supervisor(self.sv)
        spec = templates.code_change(
            repo=str(repo), objective="add sub()", order="add-sub", allowed_paths=["pkg/*", "tests/*"],
            tests=[["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_calc.py"]], budget_usd=0.5,
            provider="codex", timeout_seconds=600, workspace_root=self.sv.home.resolve() / "workspace")
        spec["light_cone"]["budget_usd"] = 1.0     # the interrupted run is booked at its cap; one re-run still fits
        self.mid = spec["mission_id"]
        self.mission = tmp_path / "mission.json"
        self.mission.write_text(json.dumps(spec))
        self.partial = (self.sv.home.resolve() / "workspace" / self.mid.replace(":", "_") / "work-orders" / "add-sub"
                        / "repo" / "pkg" / "partial_edit.py")

    def read(self) -> dict:
        with observe(self.sv.home, actor=OBSERVER) as journal:
            stopped = [e.payload for e in journal.replay("body.stopped")]
        return {**self.sv.read(self.mid), "body.stopped": stopped}

    def submit_and_hang(self, body: int) -> str:
        """Submit the mission to the running Body ``body``; return the grant its hanging worker runs under."""
        self.sv.set_stub("hang-a")
        wait_for(lambda: self.sv.heartbeat()["pid"] == body and self.sv.heartbeat()["state"] == "RUNNING",
                 what="the Body's heartbeat")
        self.sv.signed("mission", "submit", str(self.mission))
        wait_for(self.partial.exists, what="the worker's partial edit")
        assert stubs(self.sv)
        [grant] = [d["grant_id"] for d in dispatches(self.read(), self.mid, "commission-worker")]
        self.sv.set_stub("normal")               # the double's next run, if the founder allows one, does the work
        return grant

    def assert_recovered_not_repeated(self, body: int, grant: str, *, asked_to_stop: bool = False) -> None:
        """The Body ``body`` took over from the first one; the founder then allows one re-commission. A supervisor that
        asked the first Body to stop (SIGTERM) ended it cleanly: that is a recorded stop, not a crash to recover from."""
        wait_for(lambda: self.sv.heartbeat()["pid"] == body, what="the restarted Body's heartbeat")
        [ask] = wait_for(lambda: [r for r in self.read()["decision.requested"] if r["kind"] == "RECONCILIATION"],
                         what="the reconciliation request")
        beat = self.sv.heartbeat()["at"]
        wait_for(lambda: self.sv.heartbeat()["at"] != beat, what="another turn with the founder silent")
        state = self.read()
        first, second = state["body.booted"]
        assert second["pid"] == body and self.supervisor.pid() == body
        if asked_to_stop:
            assert state["body.recovered"] == [] and [x["boot_id"] for x in state["body.stopped"]] == [first["boot_id"]]
        else:
            [recovered] = state["body.recovered"]
            assert recovered["boot_id"] == second["boot_id"]
            assert recovered["previous_unfinished_boots"] == [first["boot_id"]]
        assert second["ledger_head_at_boot"] != first["ledger_head_at_boot"] and state["chain"][0]
        assert [d["grant_id"] for d in dispatches(state, self.mid, "commission-worker")] == [grant], \
            "the in-flight commission is not dispatched again"
        assert [(a["status"], a["grant_id"]) for a in actions(state, self.mid, "commission-worker")] == \
            [("UNCERTAIN", grant)]
        assert [r["kind"] for r in state["decision.requested"]] == ["RECONCILIATION"]
        assert ask["authority_requested"]["grant_id"] == grant

        self.sv.signed("decide", ask["request_id"], "reconcile_not_executed", "--reason", "its worker is gone")
        # GREG accepts a worker's change by itself only where the OS can confine the re-run of its frozen tests. macOS
        # has no Landlock, so there the finished work is held for the founder: recovery is the same, closure is not.
        held = [] if isolation.available().get("available") else ["'NEEDS_FOUNDER_DECISION' == 'ACCEPTED'"]

        def settled(state):
            asks = [r for r in state["decision.requested"] if r["kind"] == "NO_STRATEGY"]
            return any(held[0] in json.dumps(r["evidence"]) for r in asks) if held else state["mission.achieved"]
        try:
            wait_for(lambda: settled(self.read()), timeout=180, what="mission closure, or its result held for the founder")
        except AssertionError as late:           # a runner is gone afterwards: say what the mission was waiting for
            now = self.read()
            raise AssertionError(f"{late}; still running: {stubs(self.sv)}; asks: {now['decision.requested'][1:]}; "
                                 f"actions: {actions(now, self.mid, 'commission-worker')}"[:6000]) from None
        final = self.read()
        commissions = [d["grant_id"] for d in dispatches(final, self.mid, "commission-worker")]
        assert len(commissions) == 2 and commissions[0] == grant, "exactly one re-commission"
        grants = [d["grant_id"] for d in final["dispatch"]]
        assert len(grants) == len(set(grants)) and final["chain"][0] and len(final["body.booted"]) == 2

    def assert_stop_is_respected(self) -> None:
        """A founder STOP ends the service cleanly: the supervisor does not bring the Body back."""
        body = self.supervisor.pid()
        out(sys.executable, "-m", "greg", "--home", str(self.sv.home), "stop", "--local")
        wait_for(lambda: not running(body), what="the stopped Body's exit")
        time.sleep(12)                           # past RestartSec=5 and ThrottleInterval=10
        assert self.supervisor.pid() == 0 and len(self.read()["body.booted"]) == 2

    def close(self) -> None:
        for pid in stubs(self.sv):
            os.kill(pid, signal.SIGKILL)
        self.supervisor.unload()


@pytest.fixture
def systemd(tmp_path):
    run = Run(tmp_path, Systemd)
    yield run
    run.close()


@pytest.fixture
def launchd(tmp_path):
    run = Run(tmp_path, Launchd)
    yield run
    run.close()


def loaded(run: Run) -> int:
    run.supervisor.load()
    return wait_for(run.supervisor.pid, what="the service's process")


@linux
def test_a_killed_systemd_user_manager_takes_its_body_down_and_the_next_one_recovers(systemd):
    body = loaded(systemd)
    grant = systemd.submit_and_hang(body)
    systemd.supervisor.kill_manager()
    wait_for(lambda: not running(body), what="the Body's death with its manager")     # no orphan, unlike supervisord
    wait_for(lambda: not stubs(systemd.sv), what="the worker's death with its Body")
    systemd.supervisor.start_manager()
    again = wait_for(systemd.supervisor.pid, what="the enabled unit's new process")
    assert again != body
    systemd.assert_recovered_not_repeated(again, grant)


@linux
def test_systemd_restarts_a_killed_body_and_leaves_a_stopped_one_down(systemd):
    body = loaded(systemd)
    grant = systemd.submit_and_hang(body)
    os.kill(body, signal.SIGKILL)
    wait_for(lambda: not stubs(systemd.sv), what="the worker's death with its Body")
    again = wait_for(lambda: systemd.supervisor.pid() not in (0, body) and systemd.supervisor.pid(),
                     what="systemd's restart")
    assert systemd.supervisor.show("NRestarts") == "1"
    systemd.assert_recovered_not_repeated(again, grant)
    systemd.assert_stop_is_respected()


@linux
def test_a_unit_that_systemd_stops_mid_work_is_a_clean_stop_and_still_repeats_nothing(systemd):
    """The polite interruption, as unloading a launchd agent is on macOS."""
    body = loaded(systemd)
    grant = systemd.submit_and_hang(body)
    out("systemctl", "--user", "stop", "greg-body.service")
    wait_for(lambda: not running(body), what="the stopped unit's Body to exit")
    again = loaded(systemd)
    systemd.assert_recovered_not_repeated(again, grant, asked_to_stop=True)


@linux
def test_a_systemd_unit_stands_by_for_a_body_started_by_hand_then_takes_over(systemd):
    env = {**os.environ, "PATH": f"{systemd.sv.bin}:{os.environ['PATH']}", "PYTHONPATH": str(ROOT)}
    by_hand = subprocess.Popen([sys.executable, "-m", "greg", "--home", str(systemd.sv.home), "run"], cwd=ROOT,
                               env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        grant = systemd.submit_and_hang(by_hand.pid)
        standby = loaded(systemd)
        time.sleep(8)                            # past RestartSec=5: a Body that exits instead would be restarted
        assert systemd.supervisor.pid() == standby and systemd.supervisor.show("NRestarts") == "0", \
            "the unit's Body exits on the held ledger instead of standing by"
        assert len(systemd.read()["body.booted"]) == 1 and systemd.sv.heartbeat()["pid"] == by_hand.pid
        by_hand.kill()
        by_hand.wait(timeout=20)
        systemd.assert_recovered_not_repeated(standby, grant)
    finally:
        by_hand.kill()


@macos
def test_an_unloaded_launchd_agent_recovers_when_it_is_loaded_again(launchd):
    body = loaded(launchd)
    grant = launchd.submit_and_hang(body)
    launchd.supervisor.bootout()
    wait_for(lambda: not running(body), what="the unloaded Body's exit")
    wait_for(lambda: not stubs(launchd.sv), what="the end of the unloaded Body's worker")
    again = loaded(launchd)
    assert again != body
    launchd.assert_recovered_not_repeated(again, grant, asked_to_stop=True)


@macos
def test_launchd_restarts_a_killed_body_and_leaves_a_stopped_one_down(launchd):
    body = loaded(launchd)
    grant = launchd.submit_and_hang(body)
    os.kill(body, signal.SIGKILL)
    wait_for(lambda: not stubs(launchd.sv), what="the end of the killed Body's worker")
    again = wait_for(lambda: launchd.supervisor.pid() not in (0, body) and launchd.supervisor.pid(),
                     what="launchd's restart")
    launchd.assert_recovered_not_repeated(again, grant)
    launchd.assert_stop_is_respected()
