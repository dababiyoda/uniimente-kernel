"""`greg rehearse --path --process`: N3, then N4, then N7 on one throwaway body that runs as its own process.

The in-process `--path` (tests/unit/test_greg_rehearse_path.py) is sandbox evidence: its body lives inside the
test. Here the body is ``Body.run``, the loop ``greg run`` starts, in a separate process (the
``python -m greg.rehearsal --body`` driver). The rehearsal reaches it only through signed command files in
``inbox/`` and reads it only through ``greg.body.observe``. Between N4 and N7 the process is SIGKILLed and a new
one is started on the same home; the treasury requirements that make N7 are taken by the second process.

The driver's one difference from ``greg run`` is its clock: the real wall and monotonic clocks plus an offset the
rehearsal moves 4000 s per step, so the hourly re-checks of the business cases pass in seconds. The driver refuses
a body that is not marked as a rehearsal body, so it cannot move a real body's clock. The test starts the first
driver itself (``DRIVER``, the same loop as ``greg.rehearsal._body_main``) and the rehearsal starts the second
through the same function. The key is a throwaway REHEARSAL key, not Alfonso's; nothing here counts toward VEPMC
or the founder's path.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from greg import rehearsal
from greg.body import Body, init_body, observe
from greg.metrics import vepmc

ROOT = Path(__file__).resolve().parents[2]
PATH_NODES = ["N3", "N4", "N7"]

DRIVER = """
import sys, time
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from greg.body import Body
from greg.rehearsal import clock_offset, require_rehearsal_body

home, offset, tick = Path(sys.argv[2]), Path(sys.argv[3]), float(sys.argv[4])
require_rehearsal_body(home)
clock = lambda: datetime.now(timezone.utc) + timedelta(seconds=clock_offset(offset))
monotonic = lambda: time.monotonic() + clock_offset(offset)
sys.exit(Body(home, clock=clock, monotonic=monotonic).run(tick_seconds=tick))
"""


def start(home: Path, offset: Path, log: Path, tick_seconds: float) -> subprocess.Popen:
    """One Body.run process on ``home``: the driver above, as its own Python process."""
    driver = Path(home).parent / "driver.py"
    driver.write_text(DRIVER)
    return subprocess.Popen([sys.executable, str(driver), str(ROOT), str(home), str(offset), str(tick_seconds)],
                            cwd=ROOT, stdout=Path(log).open("a"), stderr=subprocess.STDOUT,
                            env={**os.environ, "PYTHONPATH": str(ROOT)})


def _rows(home: Path) -> list[dict]:
    return [json.loads(line) for line in (home / "ledger.jsonl").read_text().splitlines()]


def _index(rows: list[dict], head: str) -> int:
    return next(i for i, row in enumerate(rows) if row.get("hash") == head)


def test_the_path_runs_on_one_body_process_killed_and_restarted_between_n4_and_n7(tmp_path):
    prepared = rehearsal.prepare_path(directory=tmp_path / "proc")
    first_process = start(prepared["home"], rehearsal.offset_file(prepared["home"]), tmp_path / "body.log", 0.2)
    result = rehearsal.rehearse_path(prepared=prepared, body_process=True, spawn=start, started=first_process)
    home = Path(result["home"])
    assert result["body_process"] is True and result["one_body"] is True
    assert result["sequence"] == PATH_NODES and result["ledger_chain_verified"] is True
    assert result["founder_tier"] is False and result["counts_toward_vepmc"] is False

    # Two separate Body.run processes, neither of them this test, and the first ended by SIGKILL.
    first, second = result["body_pids"]
    assert first == first_process.pid and first_process.returncode == -9
    assert len({first, second, os.getpid()}) == 3
    restart = result["restart"]
    assert restart["killed_pid"] == first and restart["restarted_pid"] == second
    assert restart["signal"] == "SIGKILL" and restart["exit_code"] == -9
    assert restart["counts_after"] == restart["counts_before"] and restart["repeated"] is False
    assert restart["counts_before"]["mission.achieved"] == 6

    with observe(home) as journal:
        boots = [event.payload for event in journal.replay("body.booted")]
        recovered = [event.payload for event in journal.replay("body.recovered")]
        stopped = [event.payload for event in journal.replay("body.stopped")]
        accepted = journal.replay("command.accepted")
        achieved = journal.replay("mission.achieved")
        report = vepmc(journal)
    assert [b["pid"] for b in boots] == [first, second]
    assert all(b.get("main_loop") is True for b in boots), "each boot is the Body.run main loop"
    assert [r["previous_unfinished_boots"] for r in recovered] == [[boots[0]["boot_id"]]]
    assert [s["boot_id"] for s in stopped] == [boots[1]["boot_id"]], "only the second process stopped cleanly"

    # Every command and every closure was taken by one of the two body processes, never by this test.
    actors = {event.actor for event in journal_events(home, "body.booted")}
    assert len(actors) == 2
    assert accepted and {event.actor for event in accepted} <= actors
    assert len(achieved) == 6 and {event.actor for event in achieved} <= actors
    second_actor = next(e.actor for e in journal_events(home, "body.booted") if e.payload["pid"] == second)

    # N3 and N4 were met before the kill, N7 after it, by the second process.
    rows = _rows(home)
    kill_at = _index(rows, restart["ledger_head_at_kill"])
    n3, n4, n7 = (_index(rows, row["ledger_head"]) for row in result["order"])
    assert n3 < n4 <= kill_at < n7
    treasury = [event for event in accepted if event.payload["envelope"]["kind"] == "TREASURY_REQUIREMENTS"]
    assert len(treasury) == 1 and treasury[0].actor == second_actor

    # The rehearsal stays off the founder tier: the throwaway key never counts.
    assert report["founder_tier_count"] == 0 and report["structural_candidate_count"] == 0
    for node in PATH_NODES:
        assert result["nodes"][node]["structurally_met"] is True and result["nodes"][node]["met"] is False


def journal_events(home: Path, prefix: str) -> list:
    with observe(home) as journal:
        return journal.replay(prefix)


def test_the_driver_refuses_a_body_that_is_not_a_rehearsal_body(tmp_path):
    home = tmp_path / "real"
    init_body(home, read_roots=[str(ROOT)])
    before = (home / "ledger.jsonl").read_bytes() if (home / "ledger.jsonl").exists() else b""
    offset = tmp_path / "offset"
    offset.write_text("100000")
    out = subprocess.run([sys.executable, "-m", "greg.rehearsal", "--body", str(home), str(offset)],
                         check=False, capture_output=True, text=True, cwd=ROOT, timeout=60,
                         env={**os.environ, "PYTHONPATH": str(ROOT)})
    assert out.returncode == 2 and "not a rehearsal body" in out.stdout
    after = (home / "ledger.jsonl").read_bytes() if (home / "ledger.jsonl").exists() else b""
    assert after == before and not (home / "heartbeat.json").exists()
    with Body(home) as body:
        assert body.journal.replay("body.booted") == []


def test_the_command_is_greg_rehearse_path_process(tmp_path):
    out = subprocess.run([sys.executable, "-m", "greg", "rehearse", "--path", "--process",
                          "--dir", str(tmp_path / "cmd")],
                         check=False, capture_output=True, text=True, cwd=ROOT, timeout=600,
                         env={**os.environ, "PYTHONPATH": str(ROOT)})
    assert out.returncode == 0, out.stderr + out.stdout
    result = json.loads(out.stdout)
    assert result["sequence"] == PATH_NODES and result["body_process"] is True
    assert result["restart"]["exit_code"] == -9 and result["restart"]["repeated"] is False
