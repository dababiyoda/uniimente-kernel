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
    path, _ = _setup(tmp_path)
    seen = []

    def spy_build(ledger):
        loop = build(ledger)
        real = loop.turn

        def turn(**kwargs):
            seen.append(sorted(kwargs))
            return real(**kwargs)
        loop.turn = turn
        return loop
    out = run_once(ledger_path=path, constitution_hash=_hash(), factory=spy_build, host_id="host:test", now=T1,
                   max_model_calls=2, max_estimated_cost_usd=0.5)
    assert out["exit"] == EXIT_OK and seen == [["now", "resources", "trigger_id"]]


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
    ledger = EvidenceLedger(_hash(), path=path)   # an append that never returned: no checkpoint for it
    ledger.append("event", {"type": "probe"})
    ledger.close()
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
    ledger = EvidenceLedger(_hash(), path=path)
    ledger.append("event", {"type": "correction"}, corrects="free text, not a hash")
    ledger.close()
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
    ledger = EvidenceLedger(_hash(), path=path)
    ledger.seal(sealed_by="founder:alfonso", reason="stop everything")
    ledger.close()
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


def test_one_record_past_the_checkpoint_is_the_crash_window_and_is_accepted(tmp_path):
    path, _ = _setup(tmp_path)
    ledger = EvidenceLedger(_hash(), path=path)
    ledger.append("event", {"type": "probe"})
    ledger.close()
    out = _run(path, T1)
    assert out["exit"] == EXIT_OK and out["reopened"]["anchor"] == "checkpoint_one_behind"
    assert read_checkpoint(path) == _ledger(path).head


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
    out = _run(path, T1, adopt=True)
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
    with pytest.raises(CheckpointLost):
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


def test_a_failing_turn_is_one_counted_escalation_not_a_retry_storm(tmp_path):
    path, _ = _setup(tmp_path)

    def failing(ledger):
        loop = build(ledger)
        loop.turn = lambda **kw: (_ for _ in ()).throw(RuntimeError("boom"))
        return loop
    kwargs = dict(ledger_path=path, constitution_hash=_hash(), factory=failing, host_id="host:test", now=T1,
                  max_model_calls=2, max_estimated_cost_usd=0.5)
    first, second = run_once(**kwargs), run_once(**kwargs)
    assert (first["kind"], first["observations"], second["observations"]) == ("turn_failed", 1, 2)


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
