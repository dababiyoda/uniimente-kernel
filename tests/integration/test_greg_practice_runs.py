"""greg/CHROMEBOOK_PRACTICE_RUNS.md, every command box run as written, on a body install.sh creates.

The boxes are read from the page itself (tests/unit/test_greg_runbook_commands.py ``steps``), so the page and the
CLI cannot drift apart: each box runs in bash exactly as printed, each ``<PLACEHOLDER>`` is filled with the value the
page told the reader to copy from the box before, and each promised result must appear. A box that only looks is
repeated until it does, as the page says; a box that signs or acts runs once.

What stands in for the Chromebook: this Linux container, supervisord in place of the systemd user unit, a per-test
founder key, and a one-second tick. It proves the page works; it is not Alfonso's run or judgment.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

import pytest

from greg import doctor, service
from tests.integration.test_greg_body_supervised import events, heartbeat, supervisor_endpoint, wait_for
from tests.supervisor_requirement import require_supervisord
from tests.unit.test_greg_runbook_commands import PRACTICE, section, steps

ROOT = Path(__file__).resolve().parents[2]
TEXT = PRACTICE.read_text()
LOOKS = ("greg status", "greg decisions", "greg vepmc |", "greg morning |", "greg gravity goals", "ls ", "cat ")
QUESTION = re.compile(r"^(?!COMPUTE)[A-Z_]+  (\S+)  \S+$", re.M)
PASSPHRASE = "a practice passphrase"
CERTIFICATES = ("SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "NODE_EXTRA_CA_CERTS")


@pytest.fixture(autouse=True)
def needs():
    require_supervisord("supervisord stands in for the systemd user unit")
    if not doctor.worker_isolation()["workers_can_run_confined"]:
        pytest.skip("the practice tools run confined; bubblewrap namespaces do not work here")


class Reader:
    """Alfonso at the Terminal: runs a box, compares it with the page, copies the values it names."""

    def __init__(self, user: Path):
        self.user, self.seen = user, {}
        self.asked: list[str] = []
        self.env = {k: v for k, v in os.environ.items() if k not in CERTIFICATES and k != "GREG_HOME"}
        self.env |= {"HOME": str(user), "GREG_FOUNDER_PASSPHRASE": PASSPHRASE,
                     "PATH": f"{user / '.local/bin'}:{os.environ['PATH']}"}

    def fill(self, box: str) -> str:
        return re.sub(r"<([A-Z]+)>", lambda m: self.seen[m[1]], box)

    def pattern(self, promised: str) -> re.Pattern:
        """The promised box as a pattern over whole lines: ``...`` alone is any lines, inside a line any text."""
        kept, out = {"HOME": str(self.user), **{k: v for k, v in self.seen.items() if k == "MISSION"}}, ""
        for line in promised.splitlines():
            if line == "...":
                out += r"(?:.*\n)*?"
                continue
            parts = re.split(r"(\.\.\.|<[A-Z]+>)", line)
            for part in parts:
                name = part[1:-1]
                out += (".*" if part == "..." else re.escape(part) if not re.fullmatch(r"<[A-Z]+>", part)
                        else re.escape(kept[name]) if name in kept else rf"(?P<{name}>[^\s\"')]+)")
            out += r"\n"
        return re.compile(out)

    def once(self, box: str) -> str:
        done = subprocess.run(["bash", "-c", "set -eo pipefail\n" + self.fill(box)], env=self.env, cwd=self.user,
                              text=True, capture_output=True, stdin=subprocess.DEVNULL, timeout=300)
        looks = box.startswith(LOOKS)
        assert looks or done.returncode == 0, f"{box}\n{done.stdout[-1500:]}\n{done.stderr[-2500:]}"
        return done.stdout

    def run(self, box: str, promised: str | None) -> str:
        looks, deadline = box.startswith(LOOKS), time.monotonic() + (120 if promised else 0)
        while True:
            out = self.once(box)
            match = self.pattern(promised).fullmatch(out) if promised else None
            if match or not promised:
                break
            assert looks and time.monotonic() < deadline, f"the page promises\n{promised}\nafter\n{box}\nbut it shows\n{out}"
            time.sleep(1)
        if match:
            self.seen |= match.groupdict()
        if box.startswith("greg decisions"):
            self.asked.append(self.seen["REQUEST"])
            assert QUESTION.findall(out) == [self.seen["REQUEST"]], f"the page says one question:\n{out}"
        return out

    def do(self, heading: str) -> None:
        for box, promised in steps(section(TEXT, heading)):
            self.run(box, promised)


@pytest.fixture
def reader(tmp_path):
    user = tmp_path / "home"
    checkout = user / "src/uniimente-kernel"
    shutil.copytree(ROOT / "greg/chromebook/practice", checkout / "greg/chromebook/practice")
    git = lambda *a: subprocess.run(["git", "-C", str(checkout), "-c", "user.name=t", "-c", "user.email=t@t", *a],
                                    check=True, capture_output=True)
    git("init", "-q", "-b", "main"), git("add", "."), git("commit", "-q", "-m", "first")
    alfonso = Reader(user)
    installed = subprocess.run(["bash", str(ROOT / "greg/chromebook/install.sh"), "--allow-other-linux", "--no-service",
                                "--skip-deps", "--python", sys.executable],
                               capture_output=True, text=True, env=alfonso.env, timeout=300)
    assert installed.returncode == 0, installed.stdout[-3000:] + installed.stderr[-3000:]
    home = user / ".uniimente/greg"
    (home / "logs").mkdir(exist_ok=True)
    endpoint, ctl = supervisor_endpoint(tmp_path)
    conf = tmp_path / "supervisord.conf"
    conf.write_text(
        f"[supervisord]\nnodaemon=true\nlogfile={tmp_path / 'sd.log'}\npidfile={tmp_path / 'sd.pid'}\n" + endpoint
        + "[rpcinterface:supervisor]\nsupervisor.rpcinterface_factory = supervisor.rpcinterface:make_main_rpcinterface\n"
        + ctl + service.supervisord_program(home, sys.executable, tick_seconds=1))
    supervisor = subprocess.Popen(["supervisord", "-c", str(conf)], cwd=ROOT, env=alfonso.env,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_for(lambda: heartbeat(home)["state"] == "RUNNING", what="body start")
        wait_for(lambda: events(home, "body.designated"), what="the queued designation")
        alfonso.home = home
        alfonso.do("Before you start")
        yield alfonso
    finally:
        supervisor.terminate()
        supervisor.wait(60)


def judged(home: Path, verdict: str = "accept") -> list[dict]:
    return [c for c in events(home, "critique.recorded") if c["verdict"] == verdict]


def done(home: Path) -> list[str]:
    return [a["action_id"] for a in events(home, "mission.action") if a["status"] == "DONE"]


def test_part_a_one_brief_across_three_interruptions(reader):
    reader.do("Part A")
    assert len(set(reader.asked)) == 1 and len(reader.asked) == 2          # one question, before and after a crash
    assert len(list((reader.user / "GREG/briefs").iterdir())) == 1 and len(done(reader.home)) == 1
    assert len(events(reader.home, "body.recovered")) == 3
    wait_for(lambda: judged(reader.home), what="the signed acceptance")
    assert '"interruption_survived": true' in (reader.user / "GREG/practice-a.json").read_text()

    # How to reject: the same number, the other judgment.
    reader.do("How to reject")
    wait_for(lambda: judged(reader.home, "reject"), what="the signed rejection")


def test_part_f_a_sleeping_goal_wakes_for_the_right_news_only(reader):
    reader.do("Part F")
    assert len(set(reader.asked)) == 1                                     # one question from start to end
    assert done(reader.home) == ["write-draft", "write-draft", "write-notice"]   # first draft, the repair, the notice
    wait_for(lambda: judged(reader.home), what="the signed acceptance")
    wait_for(lambda: [e for e in events(reader.home, "mission.lifecycle") if e["state"] == "ABANDONED"], what="the end")
    assert '"mission_receipts"' in (reader.user / "GREG/practice-f.json").read_text()


def test_part_h_a_half_finished_action_is_asked_about_never_repeated_blindly(reader):
    reader.do("Part H")
    outbox = reader.user / "src/greg-practice/outbox"
    assert sorted(p.name for p in outbox.iterdir()) == ["sold-2-tables.started", "sold-2-tables.txt",
                                                        "sold-3-chairs.started", "sold-3-chairs.txt"]
    assert len(set(reader.asked)) == 5                                     # two approvals, three honest "did it happen?"
    uncertain = [a for a in events(reader.home, "mission.action") if a["status"] == "UNCERTAIN"]
    assert len(uncertain) == 3
    wait_for(lambda: len(judged(reader.home)) == 3, what="three signed acceptances")
