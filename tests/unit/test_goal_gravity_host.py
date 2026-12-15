"""Host entry point (sixth increment): reopen canonical history, recover only what needs no acknowledgment, replay
unfinished triggers under the same id, run due turns prepare-only, and stop for a person with one counted escalation.
"""
from __future__ import annotations

import fcntl
import glob
import json
import os

import pytest

import egregore.host as host
from egregore.host import (EXIT_NEEDS_PERSON, EXIT_OK, EXIT_TEMPFAIL, REOPENED_RECORD, TRIGGER_RECORD,
                           CheckpointedLedger, CheckpointLost, read_checkpoint, run_once)
from provenance.ledger import EvidenceLedger
from provenance.recovery import EVENT_TYPE, recover_torn_tail
from tests.integration.host_factory import build, compiled
from tests.unit.test_goal_gravity import robotics_goal

T0 = "2026-12-01T00:00:00Z"
EARLY = "2026-12-02T00:00:00Z"   # the obligation is durable, not yet due
T1 = "2026-12-08T00:00:00Z"      # authorization counts as a review: the seven-day cadence falls due here
T2 = "2026-12-09T00:00:00Z"
HASH = None
WALL = "2027-01-01T00:00:00Z"     # the host's wall clock in these tests: later than every injected time above


@pytest.fixture(autouse=True)
def _pinned_wall_clock(monkeypatch):
    """The skew guard compares an injected time with the host's wall clock. Pinning that clock keeps these tests
    independent of the date they run on (a runner whose clock is earlier than T2 would otherwise refuse them)."""
    monkeypatch.setattr(host, "_wall_clock", lambda: host.parse_time(WALL))


def _hash():
    return compiled().constitution_hash


def _setup(tmp_path, *, goal=True):
    path = str(tmp_path / "ledger.jsonl")
    ledger = CheckpointedLedger(_hash(), path=path)
    ledger.write_checkpoint()
    goal_id = None
    if goal:
        goal_id = build(ledger).registry.authorize(robotics_goal(second_node=False), now=T0)
    ledger.close()
    return path, goal_id


def _run(path, now, **kw):
    return run_once(ledger_path=path, constitution_hash=_hash(), factory=build, host_id="host:test", now=now,
                    max_model_calls=kw.pop("max_model_calls", 2), max_estimated_cost_usd=kw.pop("cost", 0.5), **kw)


def _ledger(path):
    return EvidenceLedger(_hash(), path=path, read_only=True)


def _bytes(path):
    with open(path, "rb") as fh:
        return fh.read()


class _Interrupted(CheckpointedLedger):
    """A host append killed after its record's fsync and before its closing checkpoint: the checkpoint still names
    the record in flight at its position."""

    def write_checkpoint(self):
        pass


def _host_append(path, record_type="egregore.gps_fix", payload=None, *, corrects=None):
    """Default: a record type the host's loop writes and recovery classifies as never a stop."""
    ledger = _Interrupted(_hash(), path=path)
    try:
        if record_type == "seal":
            ledger.seal(sealed_by="founder:alfonso", reason="stop everything")
        else:
            ledger.append(record_type, payload or {"probe": True}, corrects=corrects)
    finally:
        ledger.close()


def _tear_last(path, keep):
    data = _bytes(path)
    body, line = data[:-1].rsplit(b"\n", 1)
    with open(path, "wb") as fh:
        fh.write(body + b"\n" + keep(line))


def test_a_due_goal_is_discovered_and_run_prepare_only_with_its_trigger_clock_alternatives_and_budget(tmp_path):
    path, goal_id = _setup(tmp_path)
    out = _run(path, T1)
    assert out["exit"] == EXIT_OK and out["status"] == "ran", out
    [turn] = out["turns"]
    assert turn["executed"] == 0 and not turn["replayed"]
    ledger = _ledger(path)
    [trigger] = [r.payload for r in ledger.by_type(TRIGGER_RECORD)]
    assert trigger["trigger_id"] == turn["trigger_id"] and trigger["clock"] in ("review_cadence", "awake_now")
    assert trigger["host_clock"] == "injected" and trigger["discovered_at"] == T1
    assert trigger["budget"] == {"max_model_calls": 2, "max_estimated_cost_usd": 0.5}
    assert any(a["goal_id"] == goal_id and "priority" in a for a in trigger["alternatives"])
    assert trigger["execution"].startswith("prepare_only")
    assert [r.payload["turn"]["trigger_id"] for r in ledger.by_type("egregore.gravity_turn")] == [turn["trigger_id"]]
    assert read_checkpoint(path) == ledger.head


def test_the_host_never_hands_turn_a_gate_executor_or_grant(tmp_path, monkeypatch):
    from egregore.gravity import GoalGravityLoop
    path, _ = _setup(tmp_path)
    seen = []
    real = GoalGravityLoop.turn

    def spy(self, **kwargs):
        seen.append(sorted(kwargs))
        return real(self, **kwargs)
    monkeypatch.setattr(GoalGravityLoop, "turn", spy)
    out = run_once(ledger_path=path, constitution_hash=_hash(), factory=build, host_id="host:test", now=T1,
                   max_model_calls=2, max_estimated_cost_usd=0.5)
    assert out["exit"] == EXIT_OK and seen == [["now", "resources", "trigger_id"]]


def test_a_factory_cannot_smuggle_a_gate_through_a_subclass_or_a_patched_turn(tmp_path):
    """Review host-authority-3: prepare-only was the factory's choice. A subclass or an instance-patched turn that
    adds a Gate, an executor or grants is refused before any turn runs."""
    from egregore.gravity import GoalGravityLoop
    path, _ = _setup(tmp_path)
    executed = []

    class Executing(GoalGravityLoop):
        def turn(self, **kw):
            executed.append(kw)
            return super().turn(**kw)

    def subclassed(ledger):
        loop = build(ledger)
        loop.__class__ = Executing
        return loop

    def patched(ledger):
        loop = build(ledger)
        loop.turn = lambda **kw: executed.append(kw)
        return loop
    before = _bytes(path)
    for factory in (subclassed, patched):
        out = run_once(ledger_path=path, constitution_hash=_hash(), factory=factory, host_id="host:test", now=T1,
                       max_model_calls=2, max_estimated_cost_usd=0.5)
        assert out["exit"] == EXIT_NEEDS_PERSON and out["kind"] == "factory_wiring"
    assert executed == [] and _bytes(path) == before


def test_a_dormant_wait_appends_nothing_and_a_second_run_at_the_same_time_runs_nothing_twice(tmp_path):
    path, _ = _setup(tmp_path)
    before_due = _bytes(path)
    early = _run(path, EARLY)
    assert early["status"] == "nothing_due" and _bytes(path) == before_due and early["next_due_at"] == T1
    assert _run(path, T1)["status"] == "ran"
    before = _bytes(path)
    out = _run(path, T1)
    assert out["status"] == "nothing_due" and _bytes(path) == before
    out = _run(path, T2)   # cadence is seven days: still nothing due
    assert out["status"] == "nothing_due" and _bytes(path) == before and out["next_due_at"] > T2


def test_an_unfinished_trigger_is_replayed_under_the_same_id_and_time_before_anything_new(tmp_path):
    path, _ = _setup(tmp_path)
    ledger = CheckpointedLedger(_hash(), path=path)
    ledger.append(TRIGGER_RECORD, {"source": host.HOST_SOURCE, "host_id": "host:test", "trigger_id": "cadence:X",
                                   "clock": "review_cadence", "discovered_at": T1, "due_at": T1,
                                   "budget": {"max_model_calls": 1, "max_estimated_cost_usd": 0.1}})
    ledger.close()
    out = _run(path, T2)
    assert out["exit"] == EXIT_OK
    assert out["turns"][0] == {**out["turns"][0], "trigger_id": "cadence:X", "replayed": True}
    view = _ledger(path)
    assert [r.payload["turn"]["trigger_id"] for r in view.by_type("egregore.gravity_turn")][0] == "cadence:X"
    assert view.by_type("egregore.gravity_turn")[0].payload["turn"]["at"] == T1
    [reopened] = [r.payload for r in view.by_type(REOPENED_RECORD)]
    assert reopened["replayed_trigger_id"] == "cadence:X" and reopened["recovery"] is None


def test_a_partial_tail_after_the_checkpoint_is_recovered_unattended_and_anchored(tmp_path):
    path, _ = _setup(tmp_path)
    checkpoint = read_checkpoint(path)
    _host_append(path)   # this host's append, killed mid-write: the checkpoint names it in flight
    _tear_last(path, lambda line: line[: len(line) // 2])
    out = _run(path, T1)
    assert out["exit"] == EXIT_OK, out
    view = _ledger(path)
    [event] = [r for r in view.records if r.record_type == "event" and r.payload.get("type") == EVENT_TYPE]
    assert event.payload["prior_head"] == checkpoint and "expected_head matched" in event.payload["anchor"]
    assert event.payload["acknowledged_risks"] == [] and event.payload["recovered_by"] == "host:test"
    [reopened] = [r.payload for r in view.by_type(REOPENED_RECORD)]
    assert reopened["recovery"]["classification"] == "partial" and reopened["anchor"] == "checkpoint_one_behind"
    assert glob.glob(path + ".torn-*") and not os.path.exists(host.escalation_path(path))


@pytest.mark.parametrize("tear,kind", [
    (lambda line: line, "complete_record"),                               # complete but unterminated
    (lambda line: line[: line.index(b'"hash": "sha256:') + 20], None),   # hash digits visible: may be unverified
])
def test_a_tail_that_needs_an_acknowledgment_stops_for_a_person_once_and_is_counted(tmp_path, tear, kind):
    path, _ = _setup(tmp_path)
    _host_append(path, "egregore.gps_fix", {"probe": True}, corrects="free text, not a hash")
    _tear_last(path, tear)
    torn = _bytes(path)
    out = _run(path, T1)
    if out["exit"] == EXIT_OK:          # the visible digits happened to begin a candidate hash: an ordinary partial
        assert kind is None
        return
    assert out["exit"] == EXIT_NEEDS_PERSON and out["kind"] == "recovery_refused", out
    escalation = json.loads(_bytes(host.escalation_path(path)))
    assert escalation["observations"] == 1 and "acknowledge" in escalation["detail"]
    again = _run(path, T2)
    assert again["exit"] == EXIT_NEEDS_PERSON and again["observations"] == 2
    assert _bytes(path) == torn and glob.glob(path + ".torn-*") == []   # nothing decided on anyone's behalf
    assert sorted(os.path.basename(p) for p in glob.glob(path + ".escalation*")) == ["ledger.jsonl.escalation.json"]
    # A person decides; the next run reopens and files the escalation as resolved.
    recover_torn_tail(path, _hash(), recovered_by="founder:alfonso", reason="reviewed the torn correction",
                      expected_head=read_checkpoint(path), acknowledged_risks=("complete_record",))
    after = _run(path, T2)
    assert after["exit"] == EXIT_OK and not os.path.exists(host.escalation_path(path))
    assert glob.glob(path + ".escalation-resolved-*.json")
    [resolved] = [r.payload for r in _ledger(path).by_type(REOPENED_RECORD)
                  if r.payload["event"] == "escalation_resolved"]
    assert resolved["escalation_resolved"] == escalation["fingerprint"]


def test_a_torn_stop_is_never_recovered_unattended(tmp_path):
    path, _ = _setup(tmp_path)
    _host_append(path, "seal")
    _tear_last(path, lambda line: line[: line.index(b'"payload"') + 3])
    out = _run(path, T1)
    assert out["exit"] == EXIT_NEEDS_PERSON and "stop_record" in json.loads(_bytes(host.escalation_path(path)))["detail"]


def test_history_shorter_than_the_checkpoint_stops_for_a_person(tmp_path):
    path, _ = _setup(tmp_path)
    assert _run(path, T1)["status"] == "ran"
    data = _bytes(path)
    with open(path, "wb") as fh:   # an acknowledged record is lost whole: the file is clean, the checkpoint is not in it
        fh.write(data[:-1].rsplit(b"\n", 1)[0] + b"\n")
    before = _bytes(path)
    out = _run(path, T2)
    assert out["exit"] == EXIT_NEEDS_PERSON and out["kind"] == "history_missing" and _bytes(path) == before


def test_appends_that_bypassed_the_checkpoint_stop_for_a_person(tmp_path):
    path, _ = _setup(tmp_path)
    ledger = EvidenceLedger(_hash(), path=path)
    ledger.append("event", {"type": "probe", "n": 1})
    ledger.append("event", {"type": "probe", "n": 2})
    ledger.close()
    out = _run(path, T1)
    assert out["exit"] == EXIT_NEEDS_PERSON and out["kind"] == "checkpoint_behind"


def test_one_record_past_the_checkpoint_is_the_crash_window_and_is_accepted_and_recorded(tmp_path):
    path, _ = _setup(tmp_path)
    _host_append(path)
    out = _run(path, T1)
    assert out["exit"] == EXIT_OK and out["reopened"]["anchor"] == "checkpoint_one_behind"
    view = _ledger(path)
    assert read_checkpoint(path) == view.head
    [restart] = [r.payload for r in view.by_type(REOPENED_RECORD)]
    assert restart["anchor"] == "checkpoint_one_behind" and restart["recovery"] is None


def test_one_complete_foreign_record_past_the_checkpoint_is_accepted_under_its_own_name_and_recorded(tmp_path):
    """A verified record another writer appended without the checkpoint is chain content, not damage; it is accepted
    only as the single record past the checkpoint, under a distinct anchor, and the acceptance is written down."""
    path, _ = _setup(tmp_path)
    ledger = EvidenceLedger(_hash(), path=path)
    ledger.append("event", {"type": "probe"})
    ledger.close()
    out = _run(path, T1)
    assert out["exit"] == EXIT_OK and out["reopened"]["anchor"] == "checkpoint_one_behind_foreign_append"
    restarts = [r.payload for r in _ledger(path).by_type(REOPENED_RECORD)]
    assert [r["anchor"] for r in restarts] == ["checkpoint_one_behind_foreign_append"]


def test_a_missing_ledger_with_a_checkpoint_is_not_restarted_as_a_fresh_chain(tmp_path):
    path, _ = _setup(tmp_path)
    os.unlink(path)
    out = _run(path, T1)
    assert out["exit"] == EXIT_NEEDS_PERSON and out["kind"] == "history_missing" and not os.path.exists(path)


def test_existing_history_without_a_checkpoint_needs_a_person_to_adopt_it_once(tmp_path):
    path, _ = _setup(tmp_path)
    os.unlink(host.checkpoint_path(path))
    out = _run(path, T1)
    assert out["exit"] == EXIT_NEEDS_PERSON and out["kind"] == "checkpoint_missing"
    out = _run(path, T1, adopt_head=_ledger(path).head)
    assert out["exit"] == EXIT_OK and out["reopened"]["anchor"] == "adopted"


def test_a_torn_ledger_without_a_checkpoint_is_not_repaired(tmp_path):
    path, _ = _setup(tmp_path)
    os.unlink(host.checkpoint_path(path))
    _tear_last(path, lambda line: line[:10])
    out = _run(path, T1)
    assert out["exit"] == EXIT_NEEDS_PERSON and out["kind"] == "ledger_unreadable_without_checkpoint"


def test_another_writer_means_retry_later_not_an_escalation(tmp_path):
    path, _ = _setup(tmp_path)
    holder = EvidenceLedger(_hash(), path=path)
    try:
        out = _run(path, T1)
    finally:
        holder.close()
    assert out["exit"] == EXIT_TEMPFAIL and not os.path.exists(host.escalation_path(path))


def test_a_lost_checkpoint_write_stops_this_process_and_the_next_open_reconciles(tmp_path, monkeypatch):
    path, _ = _setup(tmp_path)
    ledger = CheckpointedLedger(_hash(), path=path)
    monkeypatch.setattr(host, "_write_atomic_json", lambda *a, **k: (_ for _ in ()).throw(OSError("disk")))
    before = _bytes(path)
    with pytest.raises(CheckpointLost, match="nothing was appended"):   # the write-ahead marker failed first
        ledger.append("event", {"type": "probe"})
    assert _bytes(path) == before
    monkeypatch.undo()
    real = host._write_atomic_json
    calls = []

    def second_fails(*a, **k):   # the write-ahead marker lands; the closing checkpoint does not
        calls.append(a[0])
        if len(calls) == 2:
            raise OSError("disk")
        return real(*a, **k)
    monkeypatch.setattr(host, "_write_atomic_json", second_fails)
    with pytest.raises(CheckpointLost, match="record durable"):
        ledger.append("event", {"type": "probe"})
    with pytest.raises(Exception):
        ledger.append("event", {"type": "probe", "n": 2})
    ledger.close()
    monkeypatch.undo()
    out = _run(path, T1)
    assert out["exit"] == EXIT_OK and out["reopened"]["anchor"] == "checkpoint_one_behind"


def test_a_factory_that_builds_over_another_ledger_is_refused(tmp_path):
    path, _ = _setup(tmp_path)
    other = str(tmp_path / "other.jsonl")
    out = run_once(ledger_path=path, constitution_hash=_hash(), host_id="host:test", now=T1,
                   factory=lambda ledger: build(EvidenceLedger(_hash(), path=other)))
    assert out["exit"] == EXIT_NEEDS_PERSON and out["kind"] == "factory_wiring"


def test_a_failing_turn_is_one_counted_escalation_not_a_retry_storm(tmp_path, monkeypatch):
    """Review host-authority-4: a replay that never completes appended a restart record on every run. Replays are
    now bounded; after MAX_REPLAY_ATTEMPTS the state escalates and the ledger stops growing."""
    from egregore.gravity import GoalGravityLoop
    path, _ = _setup(tmp_path)

    def boom(self, **kw):
        raise RuntimeError("boom")
    monkeypatch.setattr(GoalGravityLoop, "turn", boom)
    kwargs = dict(ledger_path=path, constitution_hash=_hash(), factory=build, host_id="host:test", now=T1,
                  max_model_calls=2, max_estimated_cost_usd=0.5)
    first, second = run_once(**kwargs), run_once(**kwargs)
    assert (first["kind"], first["observations"], second["observations"]) == ("turn_failed", 1, 2)
    outs = [run_once(**kwargs) for _ in range(host.MAX_REPLAY_ATTEMPTS + 2)]
    assert outs[-1]["kind"] == outs[-2]["kind"] == "replay_not_completing"
    restarts = [r for r in _ledger(path).by_type(REOPENED_RECORD) if r.payload.get("replayed_trigger_id")]
    assert len(restarts) == host.MAX_REPLAY_ATTEMPTS
    settled = _bytes(path)
    again = run_once(**kwargs)
    assert again["kind"] == "replay_not_completing" and again["observations"] == outs[-1]["observations"] + 1
    assert _bytes(path) == settled   # an unchanged blocked state appends nothing (P5)


def test_the_host_holds_no_execution_authority_in_its_records(tmp_path):
    path, _ = _setup(tmp_path)
    _run(path, T1)
    for record in _ledger(path).records:
        if record.record_type in (TRIGGER_RECORD, REOPENED_RECORD):
            assert "grants nothing" in record.payload["authority_note"]


def test_the_cli_runs_once_and_reports_its_exit_code(tmp_path, capsys):
    path, _ = _setup(tmp_path)
    code = host.main(["run-once", "--ledger", path, "--factory", "tests.integration.host_factory:build",
                      "--host-id", "host:cli", "--now", T1, "--supervisor", "cron", "--max-model-calls", "2",
                      "--max-cost-usd", "0.5"])
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == EXIT_OK == out["exit"] and out["status"] == "ran"
    assert _ledger(path).by_type(TRIGGER_RECORD)[0].payload["supervisor"] == "cron"


def test_a_zero_budget_writes_no_trigger_because_its_turn_would_wake_nothing_and_repeat(tmp_path):
    path, _ = _setup(tmp_path)
    before = _bytes(path)
    for at in (T1, T2):
        out = _run(path, at, max_model_calls=0)
        assert out["exit"] == EXIT_OK and out["status"] == "hibernating_by_budget" and out["next_due_at"] == at
    assert _bytes(path) == before


def test_a_replay_is_the_invocations_only_turn(tmp_path):
    path, _ = _setup(tmp_path)
    ledger = CheckpointedLedger(_hash(), path=path)
    ledger.append(TRIGGER_RECORD, {"source": host.HOST_SOURCE, "host_id": "host:test", "trigger_id": "cadence:Y",
                                   "clock": "review_cadence", "discovered_at": EARLY, "due_at": EARLY,
                                   "budget": {"max_model_calls": 2, "max_estimated_cost_usd": 0.5}})
    ledger.close()
    out = _run(path, T1)   # the cadence is also due at T1, but only the replay runs now
    assert [t["trigger_id"] for t in out["turns"]] == ["cadence:Y"]
    assert len(_ledger(path).by_type(TRIGGER_RECORD)) == 1


# ------------------------------------------------------------------ a seal is a stop the host never moves off the head

def _seal(path):
    ledger = CheckpointedLedger(_hash(), path=path)
    ledger.seal(sealed_by="alfonso_lopez", reason="stop everything")
    ledger.close()


def test_a_seal_after_an_unfinished_trigger_is_never_followed_by_a_replay_or_any_record(tmp_path):
    """Self-found in the sixth increment: the host appended a restart record and replayed the trigger after a seal,
    and every later run then treated the ledger as unsealed because the seal was no longer the last record."""
    path, _ = _setup(tmp_path)
    ledger = CheckpointedLedger(_hash(), path=path)
    ledger.append(TRIGGER_RECORD, {"source": host.HOST_SOURCE, "host_id": "host:test", "trigger_id": "cadence:X",
                                   "clock": "review_cadence", "discovered_at": T1, "due_at": T1,
                                   "budget": {"max_model_calls": 1, "max_estimated_cost_usd": 0.1}})
    ledger.close()
    _seal(path)
    before = _bytes(path)
    outs = [_run(path, T2) for _ in range(3)]
    assert [(o["exit"], o["status"], o["turns"]) for o in outs] == [(EXIT_OK, "sealed", [])] * 3
    assert _bytes(path) == before


def test_a_standing_escalation_is_never_filed_as_resolved_onto_a_sealed_ledger(tmp_path):
    path, _ = _setup(tmp_path)
    with open(host.escalation_path(path), "w", encoding="utf-8") as fh:   # a standing escalation from an earlier run
        json.dump({"status": "needs_person", "kind": "turn_failed", "fingerprint": "sha256:" + "0" * 64}, fh)
    _seal(path)
    before = _bytes(path)
    for _ in range(2):
        out = _run(path, T2)
        assert (out["exit"], out["status"]) == (EXIT_OK, "sealed")
    assert _bytes(path) == before
    assert os.path.exists(host.escalation_path(path))   # it stays where a person reads it


# ------------------------------------------------------------------ sixth-increment review: host authority and P5

def _unfinished(path, **fields):
    ledger = CheckpointedLedger(_hash(), path=path)
    payload = {"source": host.HOST_SOURCE, "host_id": "host:test", "trigger_id": "cadence:X", "clock": "review_cadence",
               "discovered_at": T1, "due_at": T1, "budget": {"max_model_calls": 1, "max_estimated_cost_usd": 0.1}}
    payload.update(fields)
    ledger.append(TRIGGER_RECORD, payload)
    ledger.close()


def test_a_replay_never_runs_above_this_invocations_budget(tmp_path):
    """host-authority-2 (C1): the recorded budget is lowered to the current ceiling, and a zero ceiling replays nothing."""
    path, _ = _setup(tmp_path)
    _unfinished(path, budget={"max_model_calls": 1_000_000, "max_estimated_cost_usd": 1e6})
    before = _bytes(path)
    out = _run(path, T2, max_model_calls=0, cost=0.0)
    assert (out["exit"], out["status"], out["pending_replay"]) == (EXIT_OK, "hibernating_by_budget", "cadence:X")
    assert _bytes(path) == before
    out = _run(path, T2, max_model_calls=2, cost=0.5)
    assert out["turns"][0]["replayed"] is True
    snapshot = out["turns"][0]["resource_snapshot"]
    assert json.dumps(snapshot).count("1000000") == 0   # the replay ran under min(recorded, ceiling)
    [restart] = [r.payload for r in _ledger(path).by_type(REOPENED_RECORD)]
    assert restart["replay_budget"] == {"max_model_calls": 2, "max_estimated_cost_usd": 0.5}


@pytest.mark.parametrize("fields, why", [
    ({"discovered_at": "2099-01-01T00:00:00Z"}, "discovered later than now"),
    ({"source": "spiffe://elsewhere"}, "not written by this host"),
    ({"budget": None}, "does not replay"),
])
def test_a_trigger_record_that_this_host_could_not_have_written_is_not_replayed(tmp_path, fields, why):
    """host-authority-2 (C2) and -4 (D2): a forged or malformed trigger escalates; nothing is appended."""
    path, _ = _setup(tmp_path)
    _unfinished(path, **fields)
    before = _bytes(path)
    for n in (1, 2):
        out = _run(path, T2)
        assert (out["exit"], out["kind"], out["observations"]) == (EXIT_NEEDS_PERSON, "trigger_record_invalid", n)
        assert why in json.load(open(host.escalation_path(path)))["detail"]
    assert _bytes(path) == before


def test_an_injected_clock_ahead_of_the_wall_clock_is_a_configuration_error(tmp_path):
    path, _ = _setup(tmp_path)
    before = _bytes(path)
    out = _run(path, "2099-01-01T00:00:00Z")
    assert out["exit"] == host.EXIT_USAGE and "ahead of the host's wall clock" in out["detail"]
    assert _bytes(path) == before


def test_a_forged_escalation_file_is_never_chained_or_carried_forward(tmp_path):
    """host-authority-6: the escalation file is an output. A file that does not verify is moved aside unread; it never
    reaches canonical history, and its fields never survive into the next escalation."""
    path, _ = _setup(tmp_path)
    with open(host.escalation_path(path), "w", encoding="utf-8") as fh:
        json.dump({"fingerprint": "sha256:FOUNDER-APPROVED-GRANT-0001", "observations": "many"}, fh)
    out = _run(path, EARLY)
    assert out["exit"] == EXIT_OK and "unverified_escalation_moved_aside" in out
    assert not [r for r in _ledger(path).by_type(REOPENED_RECORD) if r.payload.get("event") == "escalation_resolved"]
    assert glob.glob(path + ".escalation-unverified-*.json")
    # A real escalation edited by hand keeps none of the edited fields.
    os.unlink(host.checkpoint_path(path))
    first = _run(path, EARLY)
    assert first["kind"] == "checkpoint_missing"
    forged = json.load(open(host.escalation_path(path)))
    forged.update({"status": "resolved_by_founder", "host_id": "founder:alfonso", "note": "founder approved"})
    json.dump(forged, open(host.escalation_path(path), "w"))
    second = _run(path, EARLY)
    current = json.load(open(host.escalation_path(path)))
    assert (current["status"], current["host_id"]) == ("needs_person", "host:test")
    assert "founder approved" not in current["note"] and second["observations"] == 2
    for garbage in ("[1, 2]", "not json"):
        open(host.escalation_path(path), "w").write(garbage)
        out = _run(path, EARLY)
        assert out["exit"] == EXIT_NEEDS_PERSON and out["observations"] == 1


def test_adoption_is_bound_to_the_reviewed_head_and_recorded(tmp_path):
    """host-authority-7: --adopt was a bare flag that adopted truncated history once the checkpoint was deleted."""
    path, _ = _setup(tmp_path)
    reviewed = _ledger(path).head
    os.unlink(host.checkpoint_path(path))
    wrong = _run(path, EARLY, adopt_head="sha256:" + "0" * 64)
    assert (wrong["exit"], wrong["kind"]) == (EXIT_NEEDS_PERSON, "adopt_head_mismatch")
    out = _run(path, EARLY, adopt_head=reviewed)
    assert out["exit"] == EXIT_OK and out["reopened"]["anchor"] == "adopted"
    [adopted] = [r.payload for r in _ledger(path).by_type(REOPENED_RECORD) if r.payload.get("event") == "adopted"]
    assert adopted["adopted_head"] == reviewed and adopted["host_id"] == "host:test"
    # A flag left in a unit file cannot adopt a later, truncated history: its head differs from the reviewed one.
    _run(path, T1)
    lines = _bytes(path).split(b"\n")
    with open(path, "wb") as fh:
        fh.write(b"\n".join(lines[:3]) + b"\n")
    os.unlink(host.checkpoint_path(path))
    out = _run(path, T2, adopt_head=reviewed)
    assert (out["exit"], out["kind"]) == (EXIT_NEEDS_PERSON, "adopt_head_mismatch")


@pytest.mark.parametrize("kw, word", [
    ({"max_model_calls": -1}, "max_model_calls"),
    ({"cost": float("nan")}, "max_estimated_cost_usd"),
    ({"host_id": "founder:alfonso"}, "host:"),
    ({"host_id": "alfonso_lopez"}, "host:"),
    ({"adopt_head": "yes"}, "adopt_head"),
])
def test_bad_configuration_is_exit_2_and_touches_nothing(tmp_path, kw, word):
    """host-authority-8 and -9: configuration mistakes stay inside the exit contract; a host cannot name itself a person."""
    path, _ = _setup(tmp_path)
    before = _bytes(path)
    host_id = kw.pop("host_id", "host:test")
    out = run_once(ledger_path=path, constitution_hash=_hash(), factory=build, host_id=host_id, now=T1,
                   max_model_calls=kw.pop("max_model_calls", 2), max_estimated_cost_usd=kw.pop("cost", 0.5), **kw)
    assert out["exit"] == host.EXIT_USAGE and word in out["detail"]
    assert _bytes(path) == before and not os.path.exists(host.escalation_path(path))


def test_the_cli_maps_an_unparseable_clock_and_an_unexpected_error_into_the_contract(tmp_path, capsys, monkeypatch):
    path, _ = _setup(tmp_path)
    args = ["run-once", "--ledger", path, "--factory", "tests.integration.host_factory:build", "--host-id", "host:cli"]
    assert host.main(args + ["--now", "next tuesday"]) == host.EXIT_USAGE
    monkeypatch.setattr(host, "reopen", lambda *a, **k: (_ for _ in ()).throw(MemoryError("probe")))
    assert host.main(args + ["--now", T1]) == EXIT_NEEDS_PERSON   # an unexpected error at reopen is not retry-later
    last = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert (last["status"], last["kind"]) == ("needs_person", "reopen_failed")
    monkeypatch.setattr(host, "run_once", lambda **k: (_ for _ in ()).throw(MemoryError("probe")))
    assert host.main(args + ["--now", T1]) == EXIT_NEEDS_PERSON
    last = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert last["status"] == "internal_error" and "MemoryError" in last["detail"]


def test_a_writer_that_wins_the_race_before_recovery_is_retry_later(tmp_path, monkeypatch):
    from provenance.ledger import WriterConflict
    path, _ = _setup(tmp_path)
    _host_append(path)
    _tear_last(path, lambda line: line[:20])
    monkeypatch.setattr(host, "recover_torn_tail", lambda *a, **k: (_ for _ in ()).throw(WriterConflict("raced")))
    out = _run(path, T1)
    assert (out["exit"], out["status"]) == (EXIT_TEMPFAIL, "busy")


def test_a_resurfaced_deferred_ask_does_not_make_every_firing_a_new_turn(tmp_path):
    """host-authority-5: a deferred ask that no later turn re-asks stayed overdue forever; at a 15-minute timer each
    firing ran a new turn. Once a wake at or after the resurface time has happened, the ask is no longer due work."""
    from tests.unit.test_goal_gravity import governor, obs, robotics_goal, signal
    path, _ = _setup(tmp_path, goal=False)
    ledger = CheckpointedLedger(_hash(), path=path)
    loop = build(ledger)
    loop.registry.authorize(robotics_goal(second_node=True), now=T0)
    turn = loop.turn(trigger_id="t1", now="2026-12-01T01:00:00Z", resources=governor(), evidence_confidence=0.9,
                     signals=[signal("e1", domain="hardware", tags=["robotics"],
                                     observations=[obs("actuator", "cost_usd", 420)])])
    item = (turn.routing["immediate"] + turn.routing["batched"])[0]
    loop.founder_answer(item["item_id"], decision="defer", actor="alfonso_lopez", note="later",
                        now="2026-12-01T02:00:00Z")
    ledger.close()
    firings = ["2026-12-09T00:00:00Z", "2026-12-09T00:15:00Z", "2026-12-09T00:30:00Z", "2026-12-09T00:45:00Z"]
    statuses = []
    for at in firings:
        before = len(_ledger(path).records)
        out = _run(path, at)
        statuses.append((out["status"], len(_ledger(path).records) - before))
    assert statuses[0][0] == "ran"
    assert statuses[1:] == [("nothing_due", 0)] * 3


# ------------------------------------------------------------------ sixth-increment review: host recovery

def test_a_torn_record_no_checkpoint_names_is_someone_elses_and_is_never_repaired_unattended(tmp_path):
    """host-recovery-14: the checkpoint alone could not tell this host's torn append from another writer's (or from an
    acknowledged record cut back later), and both were recovered unattended. Only the append the write-ahead marker
    names in flight at exactly that position is this host's."""
    path, _ = _setup(tmp_path)
    ledger = EvidenceLedger(_hash(), path=path)   # a writer that bypasses the checkpoint
    ledger.append("event", {"type": "probe"})
    ledger.close()
    _tear_last(path, lambda line: line[: len(line) // 2])
    torn = _bytes(path)
    out = _run(path, T1)
    assert (out["exit"], out["kind"]) == (EXIT_NEEDS_PERSON, "torn_append_not_by_this_host")
    assert _bytes(path) == torn and glob.glob(path + ".torn-*") == []


def test_an_acknowledged_record_cut_back_is_not_mistaken_for_an_interrupted_append(tmp_path):
    path, _ = _setup(tmp_path)
    assert _run(path, T1)["status"] == "ran"   # every record is acknowledged and checkpointed
    _tear_last(path, lambda line: line[: len(line) // 2])
    torn = _bytes(path)
    out = _run(path, T2)
    assert (out["exit"], out["kind"]) == (EXIT_NEEDS_PERSON, "torn_append_not_by_this_host")
    assert _bytes(path) == torn


def test_a_recovery_that_may_have_quarantined_a_stop_holds_the_body_until_a_person_reviews_it(tmp_path):
    """host-recovery-02: a torn append whose type was never written may have been a stop. Recovery may proceed (it is
    warned, not refused), but the body does not restart on it: the stop is re-issued or a person records a review."""
    path, _ = _setup(tmp_path)
    _host_append(path)
    _tear_last(path, lambda line: line[: line.index(b'"record_type"')])
    out = _run(path, T1)
    assert (out["exit"], out["kind"]) == (EXIT_NEEDS_PERSON, "possible_stop_recovered"), out
    view = _ledger(path)
    assert view.records[-1].payload.get("type") == EVENT_TYPE and view.records[-1].payload["may_have_been_a_stop"]
    assert not view.by_type(TRIGGER_RECORD) and not view.by_type("egregore.gravity_turn")
    held = _bytes(path)
    again = _run(path, T2)
    assert (again["kind"], again["observations"]) == ("possible_stop_recovered", 2) and _bytes(path) == held
    with pytest.raises(ValueError):   # a review answers this question only; the host never calls it
        host.record_recovery_review(str(tmp_path / "other.jsonl"), _hash(), reviewed_by="founder:alfonso", note="x")
    review = host.record_recovery_review(path, _hash(), reviewed_by="founder:alfonso",
                                         note="the torn append was a probe, not a stop")
    after = _run(path, T2)
    assert after["exit"] == EXIT_OK and after["status"] == "ran", after
    view = _ledger(path)
    [reviewed] = [r for r in view.records if r.payload.get("type") == host.REVIEW_EVENT]
    assert reviewed.hash == review and reviewed.payload["reviewed_by"] == "founder:alfonso"
    with pytest.raises(ValueError):   # nothing left to review
        host.record_recovery_review(path, _hash(), reviewed_by="founder:alfonso", note="again")


def test_a_review_does_not_overwrite_a_checkpoint_that_shows_another_question(tmp_path):
    path, _ = _setup(tmp_path)
    _host_append(path)
    _tear_last(path, lambda line: line[: line.index(b'"record_type"')])
    assert _run(path, T1)["kind"] == "possible_stop_recovered"
    ledger = CheckpointedLedger(_hash(), path=path)
    stale = ledger.records[0].hash
    ledger.close()
    host._write_atomic_json(host.checkpoint_path(path), {"head": stale, "in_flight": None})
    with pytest.raises(ValueError, match="checkpoint"):
        host.record_recovery_review(path, _hash(), reviewed_by="founder:alfonso", note="x")
    assert read_checkpoint(path) == stale


@pytest.mark.parametrize("ledger_present", [True, False])
def test_an_unreadable_checkpoint_is_evidence_kept_for_a_person_not_a_missing_one(tmp_path, ledger_present):
    """host-recovery-03: an unreadable checkpoint was treated as absent, so the next run could adopt or start over."""
    path, _ = _setup(tmp_path)
    with open(host.checkpoint_path(path), "w") as fh:
        fh.write("{not json")
    if not ledger_present:
        os.unlink(path)
    out = _run(path, T1, adopt_head="sha256:" + "0" * 64)
    assert (out["exit"], out["kind"]) == (EXIT_NEEDS_PERSON, "checkpoint_unreadable")
    assert _bytes(host.checkpoint_path(path)) == b"{not json" and os.path.exists(path) == ledger_present


def test_a_recovery_another_process_completed_first_is_an_ordinary_reopen(tmp_path, monkeypatch):
    """host-recovery-13: recover_torn_tail returns quarantined None when the file is no longer torn."""
    path, _ = _setup(tmp_path)
    _host_append(path)
    _tear_last(path, lambda line: line[: len(line) // 2])
    real = host.recover_torn_tail

    def raced(*a, **k):
        real(*a, **k)            # the other process
        return real(*a, **k)     # ours: nothing torn any more
    monkeypatch.setattr(host, "recover_torn_tail", raced)
    out = _run(path, T1)
    assert out["exit"] == EXIT_OK and out["reopened"]["recovery"] is None, out
    assert out["reopened"]["anchor"] == "checkpoint_one_behind"


def test_a_recovery_that_keeps_failing_to_apply_stops_for_a_person_not_a_retry_loop(tmp_path, monkeypatch):
    from provenance.recovery import RecoveryInterrupted
    path, _ = _setup(tmp_path)
    _host_append(path)
    _tear_last(path, lambda line: line[: len(line) // 2])
    calls = []
    real = host.recover_torn_tail

    def flaky(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise RecoveryInterrupted("device hiccup")
        return real(*a, **k)
    monkeypatch.setattr(host, "recover_torn_tail", flaky)
    assert _run(path, T1)["exit"] == EXIT_OK and len(calls) == 2   # one interruption is retried once in-process
    path2, _ = _setup(tmp_path / "b") if (tmp_path / "b").mkdir() is None else (None, None)
    _host_append(path2)
    _tear_last(path2, lambda line: line[: len(line) // 2])
    monkeypatch.setattr(host, "recover_torn_tail",
                        lambda *a, **k: (_ for _ in ()).throw(RecoveryInterrupted("failing device")))
    out = _run(path2, T1)
    assert (out["exit"], out["kind"]) == (EXIT_NEEDS_PERSON, "recovery_apply_failing")


def test_an_unwritable_checkpoint_stops_for_a_person_instead_of_restarting_forever(tmp_path, monkeypatch):
    """host-recovery-05: CheckpointLost and a failing checkpoint write were retry-later (75); a supervisor restarts
    into the same failure. They are exit 3 with one counted escalation."""
    path, _ = _setup(tmp_path)
    real = host._write_atomic_json

    def no_checkpoint(p, value):
        if p == host.checkpoint_path(path):
            raise OSError("read-only checkpoint directory")
        return real(p, value)
    monkeypatch.setattr(host, "_write_atomic_json", no_checkpoint)
    before = _bytes(path)
    out = _run(path, T1)
    assert (out["exit"], out["kind"]) == (EXIT_NEEDS_PERSON, "checkpoint_unwritable") and _bytes(path) == before
    assert _run(path, T1)["observations"] == 2


def test_a_resolved_escalation_is_recorded_before_its_file_moves_and_never_twice(tmp_path, monkeypatch):
    """host-recovery-10/11: the file was renamed before the resolution was recorded (a crash between lost it) and the
    resolved file name could overwrite an earlier one."""
    path, _ = _setup(tmp_path)
    os.unlink(host.checkpoint_path(path))
    assert _run(path, T1)["kind"] == "checkpoint_missing"
    escalation = json.loads(_bytes(host.escalation_path(path)))
    monkeypatch.setattr(host, "_move_aside", lambda *a, **k: (_ for _ in ()).throw(OSError("killed")))
    out = _run(path, EARLY, adopt_head=_ledger(path).head)
    assert out["exit"] == EXIT_OK and os.path.exists(host.escalation_path(path))   # recorded, not yet moved
    monkeypatch.undo()
    stem = "ledger.jsonl.escalation-resolved-"
    occupied = [p for p in glob.glob(path + ".escalation-resolved-*")]
    assert occupied == []
    assert _run(path, EARLY)["exit"] == EXIT_OK and not os.path.exists(host.escalation_path(path))
    resolved = [r.payload for r in _ledger(path).by_type(REOPENED_RECORD) if r.payload["event"] == "escalation_resolved"]
    assert len(resolved) == 1 and resolved[0]["escalation_resolved"] == escalation["fingerprint"]
    assert resolved[0]["observations"] == 1 and resolved[0]["first_observed_at"] == T1
    [moved] = glob.glob(path + ".escalation-resolved-*.json")
    assert os.path.basename(moved).startswith(stem)
    # A second, identical file resolved later never overwrites the first.
    host._write_atomic_json(host.escalation_path(path), escalation)
    with open(moved, "rb") as fh:
        first = fh.read()
    target_stem = moved[: -len(".json")]
    assert host._move_aside(host.escalation_path(path), target_stem) == target_stem + "-1.json"
    with open(moved, "rb") as fh:
        assert fh.read() == first


def test_a_replay_reuses_each_durable_record_once_and_writes_only_what_is_missing(tmp_path):
    """Review increment 6 (host-recovery-08): records the interrupted attempt made durable are not written again,
    a payload the turn writes twice is still written twice in all, other payloads append, and the host's own
    records and anything before the trigger record are never reused."""
    path = str(tmp_path / "ledger.jsonl")
    ledger = CheckpointedLedger(_hash(), path=path)
    ledger.append("egregore.deficit", {"goal_id": "g", "detail": "before the trigger"})
    trigger = ledger.append(TRIGGER_RECORD, {"source": host.HOST_SOURCE, "trigger_id": "t"})
    first = ledger.append("egregore.deficit", {"goal_id": "g", "detail": "x"})
    ledger.append(REOPENED_RECORD, {"source": host.HOST_SOURCE, "event": "restart"})
    count = len(ledger.records)
    with ledger.replaying(trigger.seq) as stats:
        again = ledger.append("egregore.deficit", {"goal_id": "g", "detail": "x"})          # reused
        twice = ledger.append("egregore.deficit", {"goal_id": "g", "detail": "x"})          # the clean turn's second
        other = ledger.append("egregore.deficit", {"goal_id": "g", "detail": "y"})          # new
        early = ledger.append("egregore.deficit", {"goal_id": "g", "detail": "before the trigger"})   # not reused
        restart = ledger.append(REOPENED_RECORD, {"source": host.HOST_SOURCE, "event": "restart"})    # not reused
        corrected = ledger.append("egregore.deficit", {"goal_id": "g", "detail": "x"}, corrects=first.hash)
    assert again.seq == first.seq and again.hash == first.hash
    assert [r.seq for r in (twice, other, early, restart, corrected)] == list(range(count, count + 5))
    assert stats == {"reused": 1}
    after = ledger.append("egregore.deficit", {"goal_id": "g", "detail": "x"})              # outside: always appends
    assert after.seq == count + 5
    ledger.close()
    assert EvidenceLedger(_hash(), path=path, read_only=True).verify_chain()[0]



def test_the_checkpoint_is_compared_only_after_the_writer_lock_is_held(tmp_path, monkeypatch):
    """host-recovery-12: an invocation that read the checkpoint before taking the writer lock compared a stale head
    with the chain when an overlapping invocation finished appends in between, and stopped for a person
    (checkpoint_behind). The comparison now happens under the lock."""
    path, _ = _setup(tmp_path)
    real_open = host._open

    def overlapping_then_open(ledger_path, constitution_hash):
        other = CheckpointedLedger(_hash(), path=ledger_path)   # another host's run finishes first
        other.append("egregore.gps_fix", {"goal_id": "g", "fix": 1})
        other.append("egregore.gps_fix", {"goal_id": "g", "fix": 2})
        other.close()
        return real_open(ledger_path, constitution_hash)

    monkeypatch.setattr(host, "_open", overlapping_then_open)
    out = _run(path, EARLY)
    assert out["exit"] == EXIT_OK and out["reopened"]["anchor"] == "checkpoint_equals_head", out
