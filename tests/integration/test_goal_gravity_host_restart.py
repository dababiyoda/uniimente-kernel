"""Entry-gate proofs P1 and P2 across real process boundaries, with a stand-in supervisor.

The stand-in has systemd's ``Restart=on-failure`` with ``RestartPreventExitStatus=3`` semantics: it restarts the
host after a crash or a retryable exit and stops on success or on "needs a person". No human advances it. The host
process is SIGKILLed for real while writing the ledger (``tests/integration/host_factory.py``): after durable
acceptance of its trigger and before the turn closes, in the middle of a record, and with a complete record missing
only its newline. Which supervisor runs in production is the G5 owner's selection (``docs/HOST_ENTRY_POINT.md``).
"""
from __future__ import annotations

import collections
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest

from egregore.goals import iso
from egregore.host import EXIT_NEEDS_PERSON, REOPENED_RECORD, TRIGGER_RECORD, CheckpointedLedger, escalation_path
from provenance.ledger import EvidenceLedger
from provenance.recovery import EVENT_TYPE
from tests.integration.host_factory import ROOT, build, compiled
from tests.unit.test_goal_gravity import robotics_goal

# The host refuses an injected time ahead of its wall clock, and these runs are real processes with the real clock,
# so every time here is a fixed offset into the past: the tests do not depend on the date they run on.
_BASE = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=30)


def _at(**offset):
    return iso(_BASE + timedelta(**offset))


T0 = _at()
EARLY = _at(days=1)
DUE = _at(days=7)                  # authorization counts as a review: the seven-day cadence falls due here
NEXT_FIRING = _at(days=7, hours=1)
LATER = [_at(days=7, minutes=m) for m in range(4)]


def _setup(tmp_path):
    path = str(tmp_path / "ledger.jsonl")
    ledger = CheckpointedLedger(compiled().constitution_hash, path=path)
    ledger.write_checkpoint()
    build(ledger).registry.authorize(robotics_goal(second_node=False), now=T0)
    ledger.close()
    return path


def _supervise(path, *, tear=None, clocks=LATER):
    runs = []
    for i, now in enumerate(clocks):
        env = dict(os.environ, PYTHONPATH=ROOT)
        env.pop("HOST_TEST_TEAR", None)
        if i == 0 and tear:
            env["HOST_TEST_TEAR"] = tear
        proc = subprocess.run([sys.executable, "-m", "egregore.host", "run-once", "--ledger", path,
                               "--factory", "tests.integration.host_factory:build", "--host-id", "host:supervised",
                               "--now", now, "--supervisor", "stand-in:restart-on-failure",
                               "--max-model-calls", "2", "--max-cost-usd", "0.5"],
                              cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
        result = json.loads(proc.stdout.strip().splitlines()[-1]) if proc.stdout.strip() else None
        runs.append((proc.returncode, result, proc.stderr[-2000:]))
        if proc.returncode in (0, EXIT_NEEDS_PERSON):
            break
    return runs


def _view(path):
    return EvidenceLedger(compiled().constitution_hash, path=path, read_only=True)


def _turn_ids(view):
    return [r.payload["turn"]["trigger_id"] for r in view.by_type("egregore.gravity_turn")]


def test_p1_a_durable_obligation_is_discovered_by_the_host_trigger_without_a_human_tick(tmp_path):
    path = _setup(tmp_path)
    runs = _supervise(path, clocks=[EARLY])
    assert runs[0][0] == 0 and runs[0][1]["status"] == "nothing_due" and runs[0][1]["next_due_at"] == DUE
    runs = _supervise(path, clocks=[DUE])
    assert runs[0][0] == 0 and runs[0][1]["status"] == "ran", runs
    [trigger] = [r.payload for r in _view(path).by_type(TRIGGER_RECORD)]
    assert trigger["supervisor"] == "stand-in:restart-on-failure" and trigger["due_at"] == DUE
    assert trigger["budget"] == {"max_model_calls": 2, "max_estimated_cost_usd": 0.5} and trigger["alternatives"]
    assert _turn_ids(_view(path)) == [trigger["trigger_id"]]


def _census(view):
    counts = collections.Counter()
    for r in view.records:
        counts[r.record_type if r.record_type != "event" else "event:" + str(r.payload.get("type"))] += 1
    return counts


@pytest.fixture(scope="module")
def clean_census(tmp_path_factory):
    """What one uninterrupted firing writes, record type by record type."""
    path = _setup(tmp_path_factory.mktemp("clean"))
    runs = _supervise(path)
    assert [code for code, _, _ in runs] == [0], runs
    return _census(_view(path))


# Every tear point a turn passes through: torn records, and records made durable just before the kill (the replay
# must not write them again; review increment 6, host-recovery-08 and tests-p2-replay-duplicates).
TEARS = ["egregore.gravity_turn:half", "egregore.intervention:half", "egregore.host_trigger:after_fsync",
         "egregore.experience_integrated:after_fsync", "egregore.goal_transition:after_fsync", "egregore.gps_fix:after_fsync",
         "egregore.intervention_classified:after_fsync", "egregore.intervention:after_fsync",
         "egregore.deficit:after_fsync", "egregore.gravity_turn:after_fsync"]


@pytest.mark.parametrize("tear", TEARS)
def test_p2_a_kill_after_durable_acceptance_is_recovered_and_the_same_trigger_closes_once(tmp_path, tear, clean_census):
    path = _setup(tmp_path)
    runs = _supervise(path, tear=tear)
    assert runs[0][0] == -9, runs[0]                       # the real SIGKILL
    assert [code for code, _, _ in runs[1:]] == [0], runs  # one unattended restart completes
    view = _view(path)
    assert view.verify_chain()[0]
    [trigger] = [r.payload for r in view.by_type(TRIGGER_RECORD)]
    assert _turn_ids(view) == [trigger["trigger_id"]]       # stable identity: the same trigger, closed exactly once
    assert view.by_type("egregore.gravity_turn")[0].payload["turn"]["at"] == trigger["discovered_at"]
    restarts = [r.payload for r in view.by_type(REOPENED_RECORD) if r.payload["event"] == "restart"]
    closed_before_kill = tear == "egregore.gravity_turn:after_fsync"
    assert [r["replayed_trigger_id"] for r in restarts] == [None if closed_before_kill else trigger["trigger_id"]]
    # Exactly what an uninterrupted firing writes, plus the host's restart record and any torn-tail quarantine event.
    extra = collections.Counter({"egregore.host_reopened": 1,
                                 **({"event:ledger.torn_tail_quarantined": 1} if tear.endswith(":half") else {})})
    assert _census(view) == clean_census + extra
    if not closed_before_kill:
        replayed = [t for _, result, _ in runs[1:] for t in result["turns"] if t["replayed"]]
        # How many durable records answer the replay depends on the path; the census above is the property.
        assert len(replayed) == 1 and isinstance(replayed[0]["records_reused_from_interrupted_attempt"], int)
    recoveries = [r.payload for r in view.records if r.record_type == "event" and r.payload.get("type") == EVENT_TYPE]
    if tear.endswith(":half"):
        assert len(recoveries) == 1 and recoveries[0]["acknowledged_risks"] == []
        assert "expected_head matched" in recoveries[0]["anchor"] and restarts[0]["recovery"]["classification"] == "partial"
    else:
        assert recoveries == [] and restarts[0]["anchor"] == "checkpoint_one_behind"
    assert all(len(r.payload["turn"]["executed"]) == 0 for r in view.by_type("egregore.gravity_turn"))
    assert not os.path.exists(escalation_path(path))


def test_p2_a_complete_but_unterminated_record_stops_for_a_person_and_never_restart_loops(tmp_path):
    path = _setup(tmp_path)
    runs = _supervise(path, tear="egregore.gravity_turn:no_newline")
    assert [code for code, _, _ in runs] == [-9, EXIT_NEEDS_PERSON], runs
    with open(path, "rb") as fh:
        torn = fh.read()
    again = _supervise(path, clocks=[NEXT_FIRING])               # the next timer firing
    assert again[0][0] == EXIT_NEEDS_PERSON and again[0][1]["observations"] == 2
    with open(path, "rb") as fh:
        assert fh.read() == torn                                 # nothing decided on anyone's behalf
    escalation = json.loads(open(escalation_path(path)).read())
    assert escalation["kind"] == "recovery_refused" and "complete_record" in escalation["detail"]
