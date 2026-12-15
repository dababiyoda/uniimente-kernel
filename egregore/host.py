"""Host entry point: what a selected supervisor calls to run the Goal Gravity loop without a human tick.

Founder-loop entry gate G5 (``docs/founder-loop-entry-gate.json``) requires selecting and linking a bounded
trigger/supervision implementation before building a new one, with existing schedulers as first candidates. This
module is therefore not a scheduler, a daemon or a supervisor. It is one bounded invocation (``run_once``) that any of
the candidates calls: a systemd timer and service, cron, an APScheduler job as DALEOBANKS already runs, or a Temporal
activity. ``docs/HOST_ENTRY_POINT.md`` gives the linkage for each and leaves the selection to the gate's owner.

The residual it supplies, which no scheduler provides:

* **An anchor for every crash, and an owner for every torn record.** :class:`CheckpointedLedger` brackets each append
  with ``<ledger>.head``: before the write it names the current head and the position about to be written
  (``in_flight``); after the record is durable it names the new head with nothing in flight. A torn tail is repaired
  unattended only when the checkpoint names it in flight at exactly that position (this host's interrupted append),
  and the repair is anchored (``expected_head``) without anyone acknowledging ``unanchored``.
* **Restart that reopens canonical history and never acknowledges a risk.** On open the checkpoint, read under the
  writer lock, is compared with the verified chain: equal, or one record past it, is accepted, and a record past it is
  written into history as a restart. A checkpoint the chain does not contain means acknowledged history is missing
  (truncation or a fork); one further behind means appends bypassed the checkpoint; a torn record no checkpoint names
  is someone else's. All three stop for a person, as do an unreadable checkpoint and a recovery that may have
  quarantined a stop, until that stop is re-issued or a person records a review (:func:`record_recovery_review`).
  A torn tail is passed to :func:`provenance.recovery.recover_torn_tail` with no acknowledged risk, so only a plain
  ``partial`` append that wrote no stop is repaired unattended. ``complete_record``, ``stop_record``,
  ``partial_unverified``, damage and every refusal become one idempotent escalation file and a distinct exit code; the
  ADR-004 dissent (unattended recovery never acknowledges a risk) is enforced, not configured.
* **A seal ends the host's writing.** A sealed ledger gets no append and no turn from this host.
* **Stable trigger identity across restarts.** Each turn is preceded by a durable ``egregore.host_trigger`` record
  (trigger id, clock, the other due entries considered, budget). A trigger with no turn record is replayed under the
  same id and time before anything new runs, so the loop's per-trigger idempotence and open-attempt guard apply.
* **A replay writes only what the interrupted attempt did not.** While an unfinished trigger is replayed, an append
  whose record type, payload and correction target equal a record the interrupted attempt already made durable
  (after that trigger's record) is answered by that durable record and not written again; each durable record answers
  one append. A replay that takes another path leaves the interrupted attempt's other records as history.
* **Prepare-only by construction.** ``run_once`` passes no Consequence Gate, executor or grant to ``turn``; no
  consequence can execute through this entry point. Execution stays a separate, founder-granted path.

Zero execution authority. Nothing here installs, enables or starts anything.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import importlib
import json
import math
import os
import re
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterator

from provenance.ledger import EvidenceLedger, WriterConflict, sha256_json
from provenance.recovery import RecoveryInterrupted, RecoveryRefused, recover_torn_tail

from .goals import iso, parse_time
from .resources import ResourceGovernor, ResourceMode

HOST_SOURCE = "spiffe://uniimente.internal/egregore/goal-gravity-host"
TRIGGER_RECORD = "egregore.host_trigger"
REOPENED_RECORD = "egregore.host_reopened"
REVIEW_EVENT = "ledger.recovery_reviewed"   # a person's review of a recovery that may have quarantined a stop
MAX_REPLAY_ATTEMPTS = 3            # a trigger whose replay never completes escalates instead of growing the ledger
HOST_ID = re.compile(r"^host:[A-Za-z0-9._:-]{1,128}$")   # declared, unverified; never a person's namespace
FINGERPRINT = re.compile(r"^sha256:[0-9a-f]{64}$")
CLOCK_SKEW = timedelta(minutes=5)  # an injected clock may not run ahead of the host's wall clock by more than this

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


def checkpoint_state(ledger_path: str) -> tuple[str, dict | None]:
    """``("missing", None)``, ``("unreadable", None)`` or ``("ok", {"head", "in_flight"})``. Never guessed."""
    path = checkpoint_path(ledger_path)
    if not os.path.lexists(path):
        return "missing", None
    try:
        with open(path, encoding="utf-8") as fh:
            value = json.loads(fh.read())
    except (OSError, ValueError):
        return "unreadable", None
    head = value.get("head") if isinstance(value, dict) else None
    in_flight = value.get("in_flight") if isinstance(value, dict) else None
    if not (isinstance(head, str) and FINGERPRINT.match(head)):
        return "unreadable", None
    if in_flight is not None and (isinstance(in_flight, bool) or not isinstance(in_flight, int) or in_flight < 1):
        return "unreadable", None
    return "ok", {"head": head, "in_flight": in_flight}


def read_checkpoint(ledger_path: str) -> str | None:
    """The checkpointed head, or ``None`` when there is no readable checkpoint (never guessed)."""
    status, value = checkpoint_state(ledger_path)
    return value["head"] if status == "ok" else None


class CheckpointedLedger(EvidenceLedger):
    """An ``EvidenceLedger`` that brackets every append with a write-ahead checkpoint.

    Before an append the checkpoint names the current head and the sequence number about to be written
    (``in_flight``); after the append is durable it names the new head with nothing in flight. A torn tail can
    therefore be attributed: it is this host's interrupted append only when the checkpoint names it in flight at
    exactly that position. A torn record no checkpoint names (another writer's append, or an acknowledged record cut
    back later) is never repaired unattended. The ledger file and its format are unchanged; every writer of a
    host-managed ledger must use this class, or its appends read as foreign. If a checkpoint cannot be written the
    host stops: before the append nothing was written; after it the record is durable, the ledger refuses further
    appends in this process, and the next open reconciles the checkpoint against the verified chain."""

    _replay_pool: dict | None = None

    @staticmethod
    def _identity(record_type: str, payload: Any, corrects: Any) -> str:
        return sha256_json({"record_type": record_type, "payload": json.loads(json.dumps(payload, allow_nan=False)),
                            "corrects": corrects})

    @contextmanager
    def replaying(self, after_seq: int) -> Iterator[dict]:
        """Within the block, an append identical to a durable record after ``after_seq`` returns that record.

        The interrupted attempt of a replayed trigger made some records durable before it died. Replaying the turn
        recomputes them; writing them again would double-count preparation evidence (asks, deficits, classifications)
        for one trigger. Each durable record answers at most one append, so a payload the clean turn writes twice is
        still written twice in all. Host records are never reused. The returned dict counts the records reused."""
        pool: dict[str, list] = {}
        for record in self.records[after_seq + 1:]:
            if record.payload.get("source") == HOST_SOURCE:
                continue
            pool.setdefault(self._identity(record.record_type, record.payload, record.corrects), []).append(record)
        stats = {"reused": 0}
        self._replay_pool, self._replay_stats = pool, stats
        try:
            yield stats
        finally:
            self._replay_pool = None

    def _write_state(self, in_flight: int | None) -> None:
        _write_atomic_json(checkpoint_path(self.path), {"head": self.head, "seq": len(self.records) - 1,
                                                        "in_flight": in_flight,
                                                        "ledger": os.path.basename(self.path)})

    def write_checkpoint(self) -> None:
        self._write_state(None)

    def _append(self, record_type: str, payload: dict, *, corrects=None):
        if self.read_only or self._closed or self._uncertain or os.getpid() != self._pid:
            return super()._append(record_type, payload, corrects=corrects)   # refuses; there is nothing to bracket
        if self._replay_pool is not None:
            durable = self._replay_pool.get(self._identity(record_type, payload, corrects))
            if durable:
                self._replay_stats["reused"] += 1
                return copy.deepcopy(durable.pop(0))
        try:
            self._write_state(len(self.records))
        except OSError as exc:
            raise CheckpointLost("the write-ahead checkpoint could not be written; nothing was appended") from exc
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


def _complete_lines(ledger_path: str) -> tuple[int, bytes]:
    with open(ledger_path, "rb") as fh:
        data = fh.read()
    cut = data.rfind(b"\n") + 1
    return data[:cut].count(b"\n"), data[cut:]


def _possible_stop_recovery(ledger: EvidenceLedger) -> dict | None:
    """The last record, when it is a recovery event that may have quarantined a stop or acknowledged one: nobody has
    re-issued the stop or recorded a review since, so the body must not restart."""
    from provenance.recovery import EVENT_TYPE
    last = ledger.records[-1]
    payload = last.payload
    if (last.record_type == "event" and payload.get("type") == EVENT_TYPE
            and (payload.get("may_have_been_a_stop") or "stop_record" in (payload.get("acknowledged_risks") or []))):
        return {"recovery_event": last.hash, "torn_record_type": payload.get("torn_record_type"),
                "recovered_by": payload.get("recovered_by")}
    return None


def reopen(ledger_path: str, constitution_hash: str, *, host_id: str,
           adopt_head: str | None = None) -> tuple[CheckpointedLedger, dict]:
    """Open canonical history for writing, repairing only what needs no one's acknowledgment.

    Returns the ledger and a description of what happened at reopen. Raises :class:`NeedsPerson` for anything that
    must not be decided here, and :class:`HostBusy` when retrying later is the right answer."""
    existed = os.path.exists(ledger_path)
    status, _ = checkpoint_state(ledger_path)
    if status == "unreadable":   # the last evidence of the head is kept untouched for the person who decides
        raise NeedsPerson("checkpoint_unreadable", "the checkpoint file exists but does not parse as a head")
    if not existed and status == "ok":   # never start a fresh chain where checkpointed history used to be
        raise NeedsPerson("history_missing", "the ledger file is absent but a checkpoint names its head",
                          checkpoint=read_checkpoint(ledger_path))
    facts: dict[str, Any] = {"recovery": None}
    try:
        ledger = _open(ledger_path, constitution_hash)
    except HostBusy:
        raise
    except Exception as exc:   # torn tail, damage, or anything else _load refuses
        if not existed:
            raise
        status, state = checkpoint_state(ledger_path)   # re-read: nobody can append to a ledger that does not open
        if state is None:
            raise NeedsPerson("ledger_unreadable_without_checkpoint",
                              f"the ledger does not open ({exc}) and there is no checkpoint to anchor a repair",
                              open_error=str(exc))
        complete, tail = _complete_lines(ledger_path)
        if tail and state["in_flight"] != complete:
            raise NeedsPerson("torn_append_not_by_this_host",
                              "the torn record is not the append this host's checkpoint names in flight: another "
                              "writer's append, or an acknowledged record cut back later; a person decides",
                              checkpoint=state, complete_records=complete, open_error=str(exc))
        out = None
        for attempt in (1, 2):
            try:
                out = recover_torn_tail(ledger_path, constitution_hash, recovered_by=host_id,
                                        reason=f"host restart: the ledger did not open ({exc})",
                                        expected_head=state["head"], acknowledged_risks=())
                break
            except RecoveryInterrupted as interrupted:
                if attempt == 2:   # a plan that keeps failing to apply (a failing device) is not a retry-later state
                    raise NeedsPerson("recovery_apply_failing", str(interrupted)) from interrupted
            except WriterConflict as conflict:   # another writer took the lock between the failed open and now
                raise HostBusy(f"another writer holds the ledger: {conflict}") from conflict
            except RecoveryRefused as refused:
                raise NeedsPerson("recovery_refused", str(refused), open_error=str(exc)) from refused
        q = out.get("quarantined") if out else None
        if q:   # None when another process completed the recovery first; it is then an ordinary reopen
            facts["recovery"] = {"classification": q.get("classification"),
                                 "quarantine_file": q.get("quarantine_file"),
                                 "recorded": out.get("recorded"), "resumed": out.get("resumed"),
                                 "may_have_been_a_stop": bool(q.get("may_have_been_a_stop"))}
        ledger = _open(ledger_path, constitution_hash)
    try:
        return ledger, _anchor(ledger, ledger_path, facts, host_id=host_id, adopt_head=adopt_head, existed=existed)
    except BaseException:
        ledger.close()
        raise


def _anchor(ledger: CheckpointedLedger, ledger_path: str, facts: dict, *, host_id: str, adopt_head: str | None,
            existed: bool) -> dict:
    """Compare the checkpoint, read under the writer lock, with the verified chain."""
    status, state = checkpoint_state(ledger_path)
    if status == "unreadable":
        raise NeedsPerson("checkpoint_unreadable", "the checkpoint file exists but does not parse as a head")
    head = ledger.head
    hashes = [r.hash for r in ledger.records]
    facts["checkpoint"] = state
    stopped = _possible_stop_recovery(ledger)
    if stopped is not None:
        raise NeedsPerson("possible_stop_recovered",
                          "a recovery quarantined a record that may have been a stop (or acknowledged one); whoever "
                          "issued it re-issues it, or a person records a review (record_recovery_review), before the "
                          "body restarts", **stopped)
    if state is None:
        if existed and len(ledger.records) > 1:
            if adopt_head != head:
                raise NeedsPerson("checkpoint_missing" if adopt_head is None else "adopt_head_mismatch",
                                  "existing history has no checkpoint; a person who reviewed it adopts it once with "
                                  "--adopt-head set to its verified head", head=head, adopt_head=adopt_head)
            facts["anchor"] = "adopted"
            if not any(r.record_type == "seal" for r in ledger.records):
                # The adoption is evidence: which head was adopted, by which declared host, over how many records.
                # Appending it also writes the checkpoint, so every later run is anchored on it.
                ledger.append(REOPENED_RECORD, {
                    "source": HOST_SOURCE, "host_id": host_id, "event": "adopted", "adopted_head": head,
                    "records_adopted": len(ledger.records),
                    "authority_note": "a person adopted existing history without a checkpoint by naming its verified "
                                      "head; the host grants nothing and acknowledges no recovery risk"})
        else:
            facts["anchor"] = "new_ledger"
    else:
        if adopt_head is not None and adopt_head != state["head"]:
            facts["adopt_head_ignored"] = "a checkpoint exists; adoption applies only to history without one"
        if state["head"] == head:
            facts["anchor"] = "checkpoint_equals_head"
        elif len(hashes) >= 2 and hashes[-2] == state["head"]:
            # One record past the checkpoint: this host's append killed after its fsync and before its checkpoint
            # (in flight at exactly that position), or one acknowledged append by another writer.
            facts["anchor"] = ("checkpoint_one_behind" if state["in_flight"] == len(hashes) - 1
                               else "checkpoint_one_behind_foreign_append")
        elif state["head"] in hashes:
            raise NeedsPerson("checkpoint_behind",
                              f"history holds {len(hashes) - 1 - hashes.index(state['head'])} records past the "
                              "checkpoint; appends bypassed the checkpoint", head=head)
        else:
            raise NeedsPerson("history_missing",
                              "the checkpointed head is not in the verified chain: acknowledged history was truncated "
                              "or forked", head=head)
    try:
        ledger.write_checkpoint()
    except OSError as exc:
        raise NeedsPerson("checkpoint_unwritable", f"the checkpoint could not be written: {exc}") from exc
    facts["head"] = ledger.head
    return facts


def record_recovery_review(ledger_path: str, constitution_hash: str, *, reviewed_by: str, note: str) -> str:
    """A person records that a recovery which may have quarantined a stop was reviewed (the stop was re-issued, or
    was never a stop). Returns the review record's hash. This is a person's act: the host never calls it."""
    ledger = CheckpointedLedger(constitution_hash, path=ledger_path)
    try:
        stopped = _possible_stop_recovery(ledger)
        if stopped is None:
            raise ValueError("the last record is not a recovery that may have quarantined a stop")
        status, state = checkpoint_state(ledger_path)
        hashes = [r.hash for r in ledger.records]
        if status == "ok" and state["head"] not in hashes[-2:]:
            # The review answers one question only; it must not overwrite a checkpoint that shows another one.
            raise ValueError("the checkpoint does not name the recovery or the record before it; history needs a "
                             "person's decision first (missing history or appends that bypassed the checkpoint)")
        if status == "unreadable":
            raise ValueError("the checkpoint is unreadable; it is evidence and is not overwritten by a review")
        record = ledger.append("event", {"type": REVIEW_EVENT, "recovery_event": stopped["recovery_event"],
                                         "reviewed_by": reviewed_by, "note": note,
                                         "authority_note": "a person's review of a recovery; it grants nothing"})
        return record.hash
    finally:
        ledger.close()


def _fingerprint(kind: str, detail: str, facts: dict) -> str:
    return "sha256:" + hashlib.sha256(json.dumps({"kind": kind, "detail": detail, "facts": facts},
                                                 sort_keys=True).encode()).hexdigest()


def _verified_escalation(path: str) -> dict | None:
    """The previous escalation file, only if it is one this host could have written: the expected shape, and a
    fingerprint that recomputes from its own kind, detail and facts. Anything else is not trusted as input."""
    try:
        with open(path, encoding="utf-8") as fh:
            value = json.loads(fh.read())
    except (OSError, ValueError):
        return None
    if not isinstance(value, dict):
        return None
    kind, detail, facts, fp = value.get("kind"), value.get("detail"), value.get("facts"), value.get("fingerprint")
    observations, first = value.get("observations"), value.get("first_observed_at")
    if not (isinstance(kind, str) and isinstance(detail, str) and isinstance(facts, dict) and isinstance(fp, str)
            and FINGERPRINT.match(fp) and isinstance(observations, int) and not isinstance(observations, bool)
            and observations >= 1 and isinstance(first, str)):
        return None
    try:
        if _fingerprint(kind, detail, facts) != fp:
            return None
    except (TypeError, ValueError):
        return None
    return value


def _summary_of(value: dict) -> dict:
    return {k: value.get(k) for k in ("kind", "fingerprint", "first_observed_at", "last_observed_at", "observations")}


def _escalate(ledger_path: str, error: NeedsPerson, *, host_id: str, at: str) -> dict:
    """Write or refresh one escalation file; an unchanged state is the same escalation, counted, never duplicated.

    The file is an output. It is rebuilt from the current error every time; only a previous file that verifies
    (:func:`_verified_escalation`) contributes its first-observation time, its count and its supersession list."""
    facts = json.loads(json.dumps(error.facts, sort_keys=True, default=str))
    fingerprint = _fingerprint(error.kind, error.detail, facts)
    path = escalation_path(ledger_path)
    previous = _verified_escalation(path)
    same = previous is not None and previous["fingerprint"] == fingerprint
    superseded: list = []
    if previous is not None:
        carried = [_summary_of(v) for v in previous.get("superseded", []) if isinstance(v, dict)]
        superseded = carried if same else [_summary_of(previous)] + carried
    value = {"status": "needs_person", "kind": error.kind, "detail": error.detail, "facts": facts,
             "fingerprint": fingerprint, "ledger": os.path.abspath(ledger_path), "host_id": host_id,
             "first_observed_at": previous["first_observed_at"] if same else at, "last_observed_at": at,
             "observations": previous["observations"] + 1 if same else 1, "superseded": superseded,
             "note": "this host acknowledges no recovery risk and resolves no history question; a person decides "
                     "(provenance.recovery.recover_torn_tail with named risks, or restoring history), then the "
                     "next run reopens and files this escalation as resolved"}
    _write_atomic_json(path, value)
    return value


def _move_aside(path: str, target_stem: str) -> str:
    """Move ``path`` to ``<target_stem>.json`` without ever replacing an existing file (link, then unlink)."""
    n = 0
    while True:
        target = f"{target_stem}.json" if n == 0 else f"{target_stem}-{n}.json"
        try:
            os.link(path, target)
            break
        except FileExistsError:
            n += 1
    os.unlink(path)
    return target


def _resolve_escalation(ledger: EvidenceLedger, ledger_path: str, *, host_id: str, at: str) -> str | None:
    """After a run that completed cleanly, record a standing escalation as resolved in history, then move its file.

    Only a file that verifies is named in history; any other file is moved aside unread. The record is written
    before the file moves, so a crash between the two leaves the file in place and the next run moves it without
    recording the same resolution twice."""
    path = escalation_path(ledger_path)
    if not os.path.exists(path):
        return None
    verified = _verified_escalation(path)
    if verified is None:
        try:
            with open(path, "rb") as fh:
                digest = hashlib.sha256(fh.read()).hexdigest()
        except OSError:
            return None
        return _move_aside(path, f"{ledger_path}.escalation-unverified-{digest[:16]}")
    incident = {"escalation_resolved": verified["fingerprint"], "first_observed_at": verified["first_observed_at"]}
    recorded = any(r.payload.get("event") == "escalation_resolved"
                   and {k: r.payload.get(k) for k in incident} == incident for r in ledger.by_type(REOPENED_RECORD))
    if not recorded:
        ledger.append(REOPENED_RECORD, {
            "source": HOST_SOURCE, "host_id": host_id, "at": at, "event": "escalation_resolved", **incident,
            "kind": verified["kind"], "observations": verified["observations"],
            "last_observed_at": verified.get("last_observed_at"),
            "authority_note": "a host record that the escalated state no longer stops this run; it grants nothing"})
    stamp = hashlib.sha256(json.dumps(incident, sort_keys=True).encode()).hexdigest()[:16]
    try:
        _move_aside(path, f"{ledger_path}.escalation-resolved-{verified['fingerprint'][7:23]}-{stamp}")
    except OSError:   # the resolution is in history; the next clean run moves the file without recording it again
        pass
    return None


def _needs_person(ledger_path: str, error: NeedsPerson, *, host_id: str, at: str) -> dict:
    out = {"exit": EXIT_NEEDS_PERSON, "status": "needs_person", "kind": error.kind,
           "escalation": escalation_path(ledger_path), "at": at}
    try:
        out["observations"] = _escalate(ledger_path, error, host_id=host_id, at=at)["observations"]
    except OSError as exc:   # still exit 3: a supervisor must not restart into the same state
        out.update(observations=None, escalation_error=f"{type(exc).__name__}: {exc}", detail=error.detail)
    return out


def _finished_triggers(ledger: EvidenceLedger, loop: Any) -> set:
    return {(r.payload.get("turn") or {}).get("trigger_id") for r in ledger.by_type(loop.TURN_RECORD)} - {None}


def _summary(entry: dict) -> dict:
    return {k: entry[k] for k in ("kind", "goal_id", "item_id", "due_at", "overdue", "priority") if k in entry}


def _budget(max_model_calls: Any, max_estimated_cost_usd: Any) -> dict:
    if isinstance(max_model_calls, bool) or not isinstance(max_model_calls, int) or max_model_calls < 0:
        raise ValueError("max_model_calls must be a non-negative integer")
    if (isinstance(max_estimated_cost_usd, bool) or not isinstance(max_estimated_cost_usd, (int, float))
            or not math.isfinite(max_estimated_cost_usd) or max_estimated_cost_usd < 0):
        raise ValueError("max_estimated_cost_usd must be a finite non-negative number")
    return {"max_model_calls": int(max_model_calls), "max_estimated_cost_usd": float(max_estimated_cost_usd)}


def _hibernates(budget: dict) -> bool:
    return ResourceGovernor(max_model_calls=budget["max_model_calls"],
                            max_estimated_cost_usd=budget["max_estimated_cost_usd"]).mode is ResourceMode.HIBERNATE


def _replayable(payload: dict, at: str, ceiling: dict) -> dict:
    """A recorded trigger is replayed only if it is one this host wrote, was discovered no later than now, and its
    budget is lowered to this invocation's ceilings: ledger content never raises a budget or moves a clock forward."""
    if payload.get("source") != HOST_SOURCE or not isinstance(payload.get("trigger_id"), str) or not payload["trigger_id"]:
        raise NeedsPerson("trigger_record_invalid", "an unfinished trigger record was not written by this host",
                          trigger_id=payload.get("trigger_id"))
    try:
        discovered = parse_time(payload.get("discovered_at"))
        recorded = _budget((payload.get("budget") or {}).get("max_model_calls"),
                           (payload.get("budget") or {}).get("max_estimated_cost_usd"))
    except Exception as exc:
        raise NeedsPerson("trigger_record_invalid", f"an unfinished trigger record does not replay: {exc}",
                          trigger_id=payload["trigger_id"]) from exc
    if discovered > parse_time(at):
        raise NeedsPerson("trigger_record_invalid", "an unfinished trigger was discovered later than now",
                          trigger_id=payload["trigger_id"], discovered_at=payload.get("discovered_at"))
    budget = {k: min(recorded[k], ceiling[k]) for k in recorded}
    return {"trigger_id": payload["trigger_id"], "discovered_at": iso(discovered), "budget": budget,
            "recorded_budget": recorded}


def _plain_loop(loop: Any, ledger: EvidenceLedger) -> None:
    from .gravity import GoalGravityLoop
    if type(loop) is not GoalGravityLoop or "turn" in vars(loop):
        raise NeedsPerson("factory_wiring", "the factory must return a plain GoalGravityLoop; a subclass or a patched "
                                            "turn could add a Gate, an executor or grants")
    if loop.ledger is not ledger:
        raise NeedsPerson("factory_wiring", "the factory must build the loop over the ledger it was given")


def _wall_clock() -> datetime:
    """The host's own clock. An injected ``now`` may lag it (a replay, a late firing) but never lead it."""
    return datetime.now(timezone.utc)


def run_once(*, ledger_path: str, constitution_hash: str, factory: Callable[[EvidenceLedger], Any], host_id: str,
             now: datetime | str | None = None, max_model_calls: int = 0, max_estimated_cost_usd: float = 0.0,
             supervisor: str = "unspecified", adopt_head: str | None = None) -> dict:
    """One bounded invocation: reopen history, replay an unfinished trigger, run at most one due turn, exit.

    ``factory(ledger)`` builds the ``GoalGravityLoop`` over the ledger it is given (deployment wiring: identity,
    constitution, genomes); the host never builds identity. Returns a summary with an ``exit`` code."""
    wall = _wall_clock()
    try:
        if not isinstance(host_id, str) or not HOST_ID.match(host_id):
            raise ValueError("host_id must be a declared host identity of the form host:<name>")
        budget = _budget(max_model_calls, max_estimated_cost_usd)
        current = parse_time(now) if now is not None else wall
        if current > wall + CLOCK_SKEW:
            raise ValueError(f"the injected clock {iso(current)} is ahead of the host's wall clock")
        if adopt_head is not None and not (isinstance(adopt_head, str) and FINGERPRINT.match(adopt_head)):
            raise ValueError("adopt_head must be a ledger head sha256:<64 hex>")
    except Exception as exc:
        return {"exit": EXIT_USAGE, "status": "configuration_error", "detail": str(exc)}
    host_clock = "injected" if now is not None else "host_wall_clock"
    at = iso(current)
    try:
        ledger, reopened = reopen(ledger_path, constitution_hash, host_id=host_id, adopt_head=adopt_head)
    except HostBusy as busy:
        return {"exit": EXIT_TEMPFAIL, "status": "busy", "detail": str(busy), "at": at}
    except NeedsPerson as error:
        return _needs_person(ledger_path, error, host_id=host_id, at=at)
    except CheckpointLost as lost:
        return _needs_person(ledger_path, NeedsPerson("checkpoint_unwritable", str(lost)), host_id=host_id, at=at)
    except Exception as exc:   # anything else at reopen is not a retry-later state
        return _needs_person(ledger_path, NeedsPerson("reopen_failed", f"{type(exc).__name__}: {exc}"),
                             host_id=host_id, at=at)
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
        _plain_loop(loop, ledger)
        done = _finished_triggers(ledger, loop)
        unfinished = [r.payload for r in ledger.by_type(TRIGGER_RECORD) if r.payload.get("trigger_id") not in done]
        replay = _replayable(unfinished[-1], at, budget) if unfinished else None
        turns = []
        if replay is not None:
            if _hibernates(replay["budget"]):
                # This invocation's ceiling does not allow the replay; it stays unfinished and nothing is appended.
                return {"exit": EXIT_OK, "status": "hibernating_by_budget", "turns": [], "at": at,
                        "pending_replay": replay["trigger_id"], "reopened": reopened}
            attempts = sum(1 for r in ledger.by_type(REOPENED_RECORD)
                           if r.payload.get("replayed_trigger_id") == replay["trigger_id"])
            if attempts >= MAX_REPLAY_ATTEMPTS:
                raise NeedsPerson("replay_not_completing",
                                  f"trigger {replay['trigger_id']} was replayed {attempts} times without a turn record",
                                  trigger_id=replay["trigger_id"], attempts=attempts)
        unusual_anchor = reopened.get("anchor") in ("checkpoint_one_behind", "checkpoint_one_behind_foreign_append")
        if reopened.get("recovery") or replay or unusual_anchor:
            ledger.append(REOPENED_RECORD, {
                "source": HOST_SOURCE, "host_id": host_id, "at": at, "event": "restart",
                "anchor": reopened.get("anchor"), "checkpoint": reopened.get("checkpoint"),
                "head_at_open": reopened.get("head"), "recovery": reopened.get("recovery"),
                "replayed_trigger_id": replay["trigger_id"] if replay else None,
                "replay_budget": replay["budget"] if replay else None,
                "authority_note": "a host restart record; it grants nothing and acknowledges no recovery risk"})
        if replay is not None:
            turns.append(_turn(loop, replay["trigger_id"], replay["discovered_at"], replay["budget"], replayed=True))
            done = _finished_triggers(ledger, loop)
        schedule = loop.wake_schedule(now=at)
        due = schedule["next_due_at"]
        is_due = due is not None and parse_time(due) <= parse_time(at) and schedule["suggested_trigger_id"] not in done
        if is_due and _hibernates(budget) and not turns:
            # A turn under a zero budget wakes nothing and leaves the goal due: every later firing would repeat it.
            return {"exit": EXIT_OK, "status": "hibernating_by_budget", "turns": [], "at": at,
                    "next_due_at": due, "reopened": reopened}
        if is_due and not turns:   # at most one turn per invocation; a replay is this invocation's turn
            trigger_id = schedule["suggested_trigger_id"]
            if trigger_id not in {r.payload.get("trigger_id") for r in ledger.by_type(TRIGGER_RECORD)}:
                ledger.append(TRIGGER_RECORD, {
                    "source": HOST_SOURCE, "host_id": host_id, "supervisor": str(supervisor)[:64],
                    "trigger_id": trigger_id, "clock": schedule["next_kind"], "host_clock": host_clock,
                    "discovered_at": at, "due_at": due, "alternatives": [_summary(e) for e in schedule["entries"]],
                    "budget": budget,
                    "execution": "prepare_only: the host passes no Consequence Gate, executor or grant",
                    "authority_note": "a host-owned trigger discovered due work from durable state; it grants nothing"})
                turns.append(_turn(loop, trigger_id, at, budget, replayed=False))
        aside = _resolve_escalation(ledger, ledger_path, host_id=host_id, at=at)
        out = {"exit": EXIT_OK, "status": "ran" if turns else "nothing_due", "turns": turns, "at": at,
               "next_due_at": loop.wake_schedule(now=at)["next_due_at"], "reopened": reopened}
        if aside:
            out["unverified_escalation_moved_aside"] = aside
        return out
    except NeedsPerson as error:
        return _needs_person(ledger_path, error, host_id=host_id, at=at)
    except CheckpointLost as lost:
        return _needs_person(ledger_path, NeedsPerson("checkpoint_unwritable", str(lost)), host_id=host_id, at=at)
    except Exception as exc:   # a failing turn is not retried in a loop: one counted escalation per unchanged state
        return _needs_person(ledger_path, NeedsPerson("turn_failed", f"{type(exc).__name__}: {exc}"),
                             host_id=host_id, at=at)
    finally:
        ledger.close()


def _turn(loop: Any, trigger_id: str, at: str, budget: dict, *, replayed: bool) -> dict:
    from .gravity import GoalGravityLoop
    resources = ResourceGovernor(max_model_calls=int(budget["max_model_calls"]),
                                 max_estimated_cost_usd=float(budget["max_estimated_cost_usd"]))
    # The unbound method: whatever the instance carries, no Gate, executor or grant reaches the turn.
    reused = None
    if replayed:
        after = max(r.seq for r in loop.ledger.by_type(TRIGGER_RECORD) if r.payload.get("trigger_id") == trigger_id)
        with loop.ledger.replaying(after) as stats:
            turn = GoalGravityLoop.turn(loop, trigger_id=trigger_id, now=at, resources=resources)
        reused = stats["reused"]
    else:
        turn = GoalGravityLoop.turn(loop, trigger_id=trigger_id, now=at, resources=resources)
    if turn.executed:
        raise NeedsPerson("execution_through_host", "a turn run by the host reports an executed move",
                          trigger_id=trigger_id, executed=len(turn.executed))
    return {"trigger_id": trigger_id, "replayed": replayed, "status": turn.status, "woken": list(turn.woken),
            "prepared": len(turn.prepared), "executed": len(turn.executed), "escalated": len(turn.escalated),
            "resource_snapshot": turn.resource_snapshot,
            **({"records_reused_from_interrupted_attempt": reused} if replayed else {})}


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
    parser.add_argument("--adopt-head", default=None,
                        help="a person who reviewed existing history without a checkpoint adopts it by naming its "
                             "verified head (sha256:...); ignored once a checkpoint exists")
    args = parser.parse_args(argv)
    from compiler.ucl_compiler import compile_constitution
    try:
        factory = _load_factory(args.factory)
        constitution_hash = compile_constitution(args.constitution_root).constitution_hash
    except Exception as exc:
        print(json.dumps({"exit": EXIT_USAGE, "status": "configuration_error", "detail": str(exc)}), flush=True)
        return EXIT_USAGE
    try:
        result = run_once(ledger_path=args.ledger, constitution_hash=constitution_hash, factory=factory,
                          host_id=args.host_id, now=args.now, max_model_calls=args.max_model_calls,
                          max_estimated_cost_usd=args.max_cost_usd, supervisor=args.supervisor,
                          adopt_head=args.adopt_head)
    except Exception as exc:   # never leave the documented exit contract (a supervisor would restart on exit 1)
        result = {"exit": EXIT_NEEDS_PERSON, "status": "internal_error", "detail": f"{type(exc).__name__}: {exc}"}
        try:
            _escalate(args.ledger, NeedsPerson("internal_error", result["detail"]), host_id=str(args.host_id),
                      at=iso(datetime.now(timezone.utc)))
        except Exception as escalation_error:
            result["escalation_error"] = f"{type(escalation_error).__name__}: {escalation_error}"
    print(json.dumps(result, sort_keys=True, default=str), flush=True)
    return int(result["exit"])


if __name__ == "__main__":
    sys.exit(main())
