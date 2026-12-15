"""Host entry point: what a selected supervisor calls to run the Goal Gravity loop without a human tick.

Founder-loop entry gate G5 (``docs/founder-loop-entry-gate.json``) requires selecting and linking a bounded
trigger/supervision implementation before building a new one, with existing schedulers as first candidates. This
module is therefore not a scheduler, a daemon or a supervisor. It is one bounded invocation (``run_once``) that any of
the candidates calls: a systemd timer and service, cron, an APScheduler job as DALEOBANKS already runs, or a Temporal
activity. ``docs/HOST_ENTRY_POINT.md`` gives the linkage for each and leaves the selection to the gate's owner.

The residual it supplies, which no scheduler provides:

* **An anchor for every crash.** :class:`CheckpointedLedger` writes the head to ``<ledger>.head`` after each durable
  append and before the append returns. A torn tail is therefore always a torn append after the checkpointed head,
  and recovery can be anchored (``expected_head``) without anyone acknowledging ``unanchored``.
* **Restart that reopens canonical history and never acknowledges a risk.** On open the checkpoint is compared with
  the verified chain: equal, or exactly one record behind (the crash window between an append's fsync and its
  checkpoint), is normal. A checkpoint the chain does not contain means acknowledged history is missing (truncation or
  a fork); one further behind means appends bypassed the checkpoint. Both stop for a person. A torn tail is passed to
  :func:`provenance.recovery.recover_torn_tail` anchored on the checkpoint with no acknowledged risk, so only a plain
  ``partial`` append that wrote no stop is repaired unattended. ``complete_record``, ``stop_record``,
  ``partial_unverified``, damage and every refusal become one idempotent escalation file and a distinct exit code; the
  ADR-004 dissent (unattended recovery never acknowledges a risk) is enforced, not configured.
* **Stable trigger identity across restarts.** Each turn is preceded by a durable ``egregore.host_trigger`` record
  (trigger id, clock, the other due entries considered, budget). A trigger with no turn record is replayed under the
  same id and time before anything new runs, so the loop's per-trigger idempotence and open-attempt guard apply.
* **Prepare-only by construction.** ``run_once`` passes no Consequence Gate, executor or grant to ``turn``; no
  consequence can execute through this entry point. Execution stays a separate, founder-granted path.

Zero execution authority. Nothing here installs, enables or starts anything.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
import sys
from datetime import datetime, timezone
from typing import Any, Callable

from provenance.ledger import EvidenceLedger, WriterConflict
from provenance.recovery import RecoveryInterrupted, RecoveryRefused, recover_torn_tail

from .goals import iso, parse_time
from .resources import ResourceGovernor, ResourceMode

HOST_SOURCE = "spiffe://uniimente.internal/egregore/goal-gravity-host"
TRIGGER_RECORD = "egregore.host_trigger"
REOPENED_RECORD = "egregore.host_reopened"

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_NEEDS_PERSON = 3      # systemd: RestartPreventExitStatus=3, so a stopped host does not restart-loop
EXIT_TEMPFAIL = 75         # EX_TEMPFAIL: another writer holds the ledger, or a recovery was interrupted; retry later


class NeedsPerson(Exception):
    """A state this host must not resolve on anyone's behalf."""

    def __init__(self, kind: str, detail: str, **facts: Any):
        super().__init__(f"{kind}: {detail}")
        self.kind, self.detail, self.facts = kind, detail, facts


class HostBusy(Exception):
    """Retry later: another writer holds the ledger, or an interrupted recovery is resumable."""


class CheckpointLost(Exception):
    """The record is durable but the checkpoint could not be written; nothing more is appended by this process."""


def checkpoint_path(ledger_path: str) -> str:
    return ledger_path + ".head"


def escalation_path(ledger_path: str) -> str:
    return ledger_path + ".escalation.json"


def _write_atomic_json(path: str, value: Any) -> None:
    directory = os.path.dirname(os.path.abspath(path)) or "."
    tmp = f"{path}.tmp-{os.getpid()}"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(value, sort_keys=True) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def read_checkpoint(ledger_path: str) -> str | None:
    """The checkpointed head, or ``None`` when there is no readable checkpoint (never guessed)."""
    try:
        with open(checkpoint_path(ledger_path), encoding="utf-8") as fh:
            value = json.loads(fh.read())
    except (OSError, ValueError):
        return None
    head = value.get("head") if isinstance(value, dict) else None
    return head if isinstance(head, str) and head.startswith("sha256:") and len(head) == 71 else None


class CheckpointedLedger(EvidenceLedger):
    """An ``EvidenceLedger`` whose head is checkpointed after every durable append, before the append returns.

    The ledger file and its format are unchanged; only this wrapper adds the side file. If the checkpoint cannot be
    written the record stays durable, the ledger refuses further appends in this process (as for any uncertain
    acknowledgment), and the next open reconciles the checkpoint against the verified chain."""

    def write_checkpoint(self) -> None:
        _write_atomic_json(checkpoint_path(self.path), {"head": self.head, "seq": len(self.records) - 1,
                                                        "ledger": os.path.basename(self.path)})

    def _append(self, record_type: str, payload: dict, *, corrects=None):
        record = super()._append(record_type, payload, corrects=corrects)
        try:
            self.write_checkpoint()
        except OSError as exc:
            self._uncertain = True
            raise CheckpointLost("record durable, checkpoint not written; reopen to reconcile") from exc
        return record


def _open(ledger_path: str, constitution_hash: str) -> CheckpointedLedger:
    try:
        return CheckpointedLedger(constitution_hash, path=ledger_path)
    except WriterConflict as exc:
        raise HostBusy("another writer holds the ledger") from exc


def reopen(ledger_path: str, constitution_hash: str, *, host_id: str, adopt: bool = False) -> tuple[CheckpointedLedger, dict]:
    """Open canonical history for writing, repairing only what needs no one's acknowledgment.

    Returns the ledger and a description of what happened at reopen. Raises :class:`NeedsPerson` for anything that
    must not be decided here, and :class:`HostBusy` when retrying later is the right answer."""
    existed = os.path.exists(ledger_path)
    checkpoint = read_checkpoint(ledger_path)
    facts: dict[str, Any] = {"checkpoint": checkpoint, "recovery": None}
    if not existed and checkpoint is not None:   # never start a fresh chain where checkpointed history used to be
        raise NeedsPerson("history_missing", "the ledger file is absent but a checkpoint names its head",
                          checkpoint=checkpoint)
    try:
        ledger = _open(ledger_path, constitution_hash)
    except HostBusy:
        raise
    except Exception as exc:   # torn tail, damage, or anything else _load refuses
        if not existed:
            raise
        if checkpoint is None:
            raise NeedsPerson("ledger_unreadable_without_checkpoint",
                              f"the ledger does not open ({exc}) and there is no checkpoint to anchor a repair",
                              open_error=str(exc))
        try:
            out = recover_torn_tail(ledger_path, constitution_hash, recovered_by=host_id,
                                    reason=f"host restart: the ledger did not open ({exc})",
                                    expected_head=checkpoint, acknowledged_risks=())
        except RecoveryInterrupted as interrupted:
            raise HostBusy(f"recovery interrupted and resumable: {interrupted}") from interrupted
        except RecoveryRefused as refused:
            raise NeedsPerson("recovery_refused", str(refused), open_error=str(exc)) from refused
        q = out["quarantined"]
        facts["recovery"] = {"classification": q.get("classification"), "quarantine_file": q.get("quarantine_file"),
                             "recorded": out.get("recorded"), "resumed": out.get("resumed")}
        ledger = _open(ledger_path, constitution_hash)
    head = ledger.head
    hashes = [r.hash for r in ledger.records]
    if checkpoint is None:
        if existed and len(ledger.records) > 1 and not adopt:
            ledger.close()
            raise NeedsPerson("checkpoint_missing",
                              "existing history has no checkpoint; a person adopts it once with --adopt",
                              head=head)
        facts["anchor"] = "adopted" if existed and len(ledger.records) > 1 else "new_ledger"
    elif checkpoint == head:
        facts["anchor"] = "checkpoint_equals_head"
    elif len(hashes) >= 2 and hashes[-2] == checkpoint:
        facts["anchor"] = "checkpoint_one_behind"   # crash after an append's fsync, before its checkpoint
    elif checkpoint in hashes:
        ledger.close()
        raise NeedsPerson("checkpoint_behind",
                          f"history holds {len(hashes) - 1 - hashes.index(checkpoint)} records past the checkpoint; "
                          "appends bypassed the checkpoint", head=head)
    else:
        ledger.close()
        raise NeedsPerson("history_missing",
                          "the checkpointed head is not in the verified chain: acknowledged history was truncated "
                          "or forked", head=head)
    ledger.write_checkpoint()
    facts["head"] = head
    return ledger, facts


def _escalate(ledger_path: str, error: NeedsPerson, *, host_id: str, at: str) -> dict:
    """Write or refresh one escalation file; an unchanged state is the same escalation, counted, never duplicated."""
    fingerprint = "sha256:" + hashlib.sha256(json.dumps(
        {"kind": error.kind, "detail": error.detail, "facts": error.facts}, sort_keys=True, default=str).encode()).hexdigest()
    path = escalation_path(ledger_path)
    previous = None
    try:
        with open(path, encoding="utf-8") as fh:
            previous = json.loads(fh.read())
    except (OSError, ValueError):
        previous = None
    if isinstance(previous, dict) and previous.get("fingerprint") == fingerprint:
        value = dict(previous, last_observed_at=at, observations=int(previous.get("observations", 1)) + 1)
    else:
        value = {"status": "needs_person", "kind": error.kind, "detail": error.detail, "facts": error.facts,
                 "fingerprint": fingerprint, "ledger": os.path.abspath(ledger_path), "host_id": host_id,
                 "first_observed_at": at, "last_observed_at": at, "observations": 1,
                 "superseded": ([{k: previous.get(k) for k in ("kind", "fingerprint", "first_observed_at",
                                                              "last_observed_at", "observations")}]
                                + list(previous.get("superseded", [])) if isinstance(previous, dict) else []),
                 "note": "this host acknowledges no recovery risk and resolves no history question; a person decides "
                         "(provenance.recovery.recover_torn_tail with named risks, or restoring history), then the "
                         "next run reopens and files this escalation as resolved"}
    _write_atomic_json(path, value)
    return value


def _clear_escalation(ledger_path: str) -> str | None:
    path = escalation_path(ledger_path)
    try:
        with open(path, encoding="utf-8") as fh:
            value = json.loads(fh.read())
    except (OSError, ValueError):
        return None
    fingerprint = str(value.get("fingerprint", "unknown"))
    resolved = f"{ledger_path}.escalation-resolved-{fingerprint.split(':')[-1][:16]}.json"
    os.replace(path, resolved)
    return fingerprint


def _finished_triggers(ledger: EvidenceLedger, loop: Any) -> set:
    return {(r.payload.get("turn") or {}).get("trigger_id") for r in ledger.by_type(loop.TURN_RECORD)} - {None}


def _resolve_escalation(ledger: EvidenceLedger, ledger_path: str, *, host_id: str, at: str) -> None:
    """After a run that completed cleanly, file a standing escalation as resolved and say so in history."""
    cleared = _clear_escalation(ledger_path)
    if cleared:
        ledger.append(REOPENED_RECORD, {
            "source": HOST_SOURCE, "host_id": host_id, "at": at, "event": "escalation_resolved",
            "escalation_resolved": cleared,
            "authority_note": "a host record that the escalated state no longer stops this run; it grants nothing"})


def _summary(entry: dict) -> dict:
    return {k: entry[k] for k in ("kind", "goal_id", "item_id", "due_at", "overdue", "priority") if k in entry}


def run_once(*, ledger_path: str, constitution_hash: str, factory: Callable[[EvidenceLedger], Any], host_id: str,
             now: datetime | str | None = None, max_model_calls: int = 0, max_estimated_cost_usd: float = 0.0,
             supervisor: str = "unspecified", adopt: bool = False) -> dict:
    """One bounded invocation: reopen history, replay an unfinished trigger, run at most one due turn, exit.

    ``factory(ledger)`` builds the ``GoalGravityLoop`` over the ledger it is given (deployment wiring: identity,
    constitution, genomes); the host never builds identity. Returns a summary with an ``exit`` code."""
    host_clock = "injected" if now is not None else "host_wall_clock"
    at = iso(parse_time(now)) if now is not None else iso(datetime.now(timezone.utc))
    try:
        ledger, reopened = reopen(ledger_path, constitution_hash, host_id=host_id, adopt=adopt)
    except HostBusy as busy:
        return {"exit": EXIT_TEMPFAIL, "status": "busy", "detail": str(busy), "at": at}
    except NeedsPerson as error:
        escalation = _escalate(ledger_path, error, host_id=host_id, at=at)
        return {"exit": EXIT_NEEDS_PERSON, "status": "needs_person", "kind": error.kind,
                "escalation": escalation_path(ledger_path), "observations": escalation["observations"], "at": at}
    try:
        sealed = [r for r in ledger.records if r.record_type == "seal"]
        if sealed:
            # A seal is the shutdown record and is never lifted. Anything this host appended after it (a restart
            # record, a replayed trigger, an escalation filed as resolved) would move the seal off the head and let
            # the next run act as if unsealed, so a sealed ledger gets no append and no turn from this host. A
            # standing escalation stays where a person can read it.
            return {"exit": EXIT_OK, "status": "sealed", "turns": [], "at": at, "reopened": reopened,
                    "sealed_at_seq": sealed[0].seq}
        loop = factory(ledger)
        if getattr(loop, "ledger", None) is not ledger:
            raise NeedsPerson("factory_wiring", "the factory must build the loop over the ledger it was given")
        budget = {"max_model_calls": int(max_model_calls), "max_estimated_cost_usd": float(max_estimated_cost_usd)}
        done = _finished_triggers(ledger, loop)
        unfinished = [r.payload for r in ledger.by_type(TRIGGER_RECORD) if r.payload.get("trigger_id") not in done]
        replay = unfinished[-1] if unfinished else None
        if reopened.get("recovery") or replay:
            ledger.append(REOPENED_RECORD, {
                "source": HOST_SOURCE, "host_id": host_id, "at": at, "event": "restart",
                "anchor": reopened.get("anchor"), "checkpoint": reopened.get("checkpoint"),
                "head_at_open": reopened.get("head"), "recovery": reopened.get("recovery"),
                "replayed_trigger_id": replay["trigger_id"] if replay else None,
                "authority_note": "a host restart record; it grants nothing and acknowledges no recovery risk"})
        turns = []
        if replay is not None:
            turns.append(_turn(loop, replay["trigger_id"], replay["discovered_at"], replay["budget"], replayed=True))
            done = _finished_triggers(ledger, loop)
        schedule = loop.wake_schedule(now=at)
        due = schedule["next_due_at"]
        is_due = due is not None and parse_time(due) <= parse_time(at) and schedule["suggested_trigger_id"] not in done
        hibernating = ResourceGovernor(max_model_calls=budget["max_model_calls"],
                                       max_estimated_cost_usd=budget["max_estimated_cost_usd"]).mode is ResourceMode.HIBERNATE
        if is_due and hibernating and not turns:
            # A turn under a zero budget wakes nothing and leaves the goal due: every later firing would repeat it.
            return {"exit": EXIT_OK, "status": "hibernating_by_budget", "turns": [], "at": at,
                    "next_due_at": due, "reopened": reopened}
        if is_due and not turns:   # at most one turn per invocation; a replay is this invocation's turn
            trigger_id = schedule["suggested_trigger_id"]
            if trigger_id not in {r.payload.get("trigger_id") for r in ledger.by_type(TRIGGER_RECORD)}:
                ledger.append(TRIGGER_RECORD, {
                    "source": HOST_SOURCE, "host_id": host_id, "supervisor": supervisor, "trigger_id": trigger_id,
                    "clock": schedule["next_kind"], "host_clock": host_clock, "discovered_at": at, "due_at": due,
                    "alternatives": [_summary(e) for e in schedule["entries"]], "budget": budget,
                    "execution": "prepare_only: the host passes no Consequence Gate, executor or grant",
                    "authority_note": "a host-owned trigger discovered due work from durable state; it grants nothing"})
                turns.append(_turn(loop, trigger_id, at, budget, replayed=False))
        _resolve_escalation(ledger, ledger_path, host_id=host_id, at=at)
        return {"exit": EXIT_OK, "status": "ran" if turns else "nothing_due", "turns": turns, "at": at,
                "next_due_at": loop.wake_schedule(now=at)["next_due_at"], "reopened": reopened}
    except NeedsPerson as error:
        escalation = _escalate(ledger_path, error, host_id=host_id, at=at)
        return {"exit": EXIT_NEEDS_PERSON, "status": "needs_person", "kind": error.kind,
                "escalation": escalation_path(ledger_path), "observations": escalation["observations"], "at": at}
    except CheckpointLost as lost:
        return {"exit": EXIT_TEMPFAIL, "status": "checkpoint_lost", "detail": str(lost), "at": at}
    except Exception as exc:   # a failing turn is not retried in a loop: one counted escalation per unchanged state
        escalation = _escalate(ledger_path, NeedsPerson("turn_failed", f"{type(exc).__name__}: {exc}"),
                               host_id=host_id, at=at)
        return {"exit": EXIT_NEEDS_PERSON, "status": "needs_person", "kind": "turn_failed",
                "escalation": escalation_path(ledger_path), "observations": escalation["observations"], "at": at}
    finally:
        ledger.close()


def _turn(loop: Any, trigger_id: str, at: str, budget: dict, *, replayed: bool) -> dict:
    resources = ResourceGovernor(max_model_calls=int(budget["max_model_calls"]),
                                 max_estimated_cost_usd=float(budget["max_estimated_cost_usd"]))
    turn = loop.turn(trigger_id=trigger_id, now=at, resources=resources)
    return {"trigger_id": trigger_id, "replayed": replayed, "status": turn.status, "woken": list(turn.woken),
            "prepared": len(turn.prepared), "executed": len(turn.executed), "escalated": len(turn.escalated),
            "resource_snapshot": turn.resource_snapshot}


def _load_factory(spec: str) -> Callable[[EvidenceLedger], Any]:
    module, _, attr = spec.partition(":")
    if not module or not attr:
        raise ValueError("--factory must be module:callable")
    return getattr(importlib.import_module(module), attr)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m egregore.host",
                                     description="One bounded Goal Gravity host invocation (run by a selected supervisor).")
    parser.add_argument("command", choices=["run-once"])
    parser.add_argument("--ledger", required=True)
    parser.add_argument("--factory", required=True, help="module:callable building the loop over a given ledger")
    parser.add_argument("--host-id", required=True, help="declared host identity recorded as recovered_by (unverified)")
    parser.add_argument("--constitution-root", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    parser.add_argument("--now", default=None, help="injected clock (tests); default is the host wall clock")
    parser.add_argument("--max-model-calls", type=int, default=0)
    parser.add_argument("--max-cost-usd", type=float, default=0.0)
    parser.add_argument("--supervisor", default="unspecified", help="declared supervisor label (e.g. systemd-timer, cron)")
    parser.add_argument("--adopt", action="store_true", help="a person adopts existing history that has no checkpoint")
    args = parser.parse_args(argv)
    from compiler.ucl_compiler import compile_constitution
    try:
        factory = _load_factory(args.factory)
        constitution_hash = compile_constitution(args.constitution_root).constitution_hash
    except Exception as exc:
        print(json.dumps({"exit": EXIT_USAGE, "status": "configuration_error", "detail": str(exc)}), flush=True)
        return EXIT_USAGE
    result = run_once(ledger_path=args.ledger, constitution_hash=constitution_hash, factory=factory,
                      host_id=args.host_id, now=args.now, max_model_calls=args.max_model_calls,
                      max_estimated_cost_usd=args.max_cost_usd, supervisor=args.supervisor, adopt=args.adopt)
    print(json.dumps(result, sort_keys=True, default=str), flush=True)
    return int(result["exit"])


if __name__ == "__main__":
    sys.exit(main())
